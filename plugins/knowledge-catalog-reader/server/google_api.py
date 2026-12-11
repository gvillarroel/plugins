"""Authenticated, read-only Google REST calls using the active gcloud configuration."""

import asyncio
from contextvars import ContextVar
from email.utils import parsedate_to_datetime
import os
from pathlib import Path
import random
import re
import shutil
import signal
import subprocess
import sys
import time
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
import anyio


SERVICES = {"dataplex.googleapis.com", "bigquery.googleapis.com", "cloudresourcemanager.googleapis.com"}
PROJECT = re.compile(r"(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})")
TRANSIENT_STATUS = {408, 429, 500, 502, 503, 504}
MAX_RETRIES = 2
MAX_RETRY_DELAY = 10
QUERY_TIMEOUT = 120
GCLOUD_TIMEOUT = 35


class GoogleAPIError(RuntimeError):
    def __init__(self, service, status, reason, message):
        self.service, self.status, self.reason = service, status, reason
        label = f"{service} HTTP {status}" if status else service
        super().__init__(f"{label} ({reason}): {message}")


class _ReadCredential:
    def __init__(self, rejected=None):
        self.lock = asyncio.Lock()
        self.current = None
        self.rejected = rejected
        self.failure = None
        self.closed = False


class _RefreshRead(Exception):
    def __init__(self, error):
        super().__init__(str(error))
        self.error = error


_active_read = ContextVar("catalog_google_read", default=None)


async def with_current_gcloud(handler, *args, **kwargs):
    """Obtain credentials once per MCP read; discard partial results before changing tokens."""
    rejected = None
    for attempt in range(2):
        state = _ReadCredential(rejected)
        reset = _active_read.set(state)
        try:
            return await handler(*args, **kwargs)
        except _RefreshRead as exc:
            if attempt:
                raise exc.error from None
            rejected = (state.current[0], exc.error)
        finally:
            state.closed = True
            state.current = state.rejected = state.failure = None
            _active_read.reset(reset)


async def _gcloud(*args):
    override = os.environ.get("KC_READER_DESKTOP_GCLOUD_PATH", "").strip() or os.environ.get("KC_GCLOUD_PATH")
    if override and (not Path(override).is_absolute() or not shutil.which(override)):
        raise GoogleAPIError("gcloud", None, "CLI_NOT_FOUND", "Set Google Cloud CLI executable or KC_GCLOUD_PATH to the absolute path of gcloud.")
    command = override or shutil.which("gcloud")
    if not command and os.name == "nt":
        for name in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
            directory = os.environ.get(name)
            if directory:
                path = Path(directory, "Google", "Cloud SDK", "google-cloud-sdk", "bin", "gcloud.cmd")
                if path.is_file():
                    command = str(path)
                    break
    if not command and sys.platform == "darwin":
        # Finder-launched apps can have a smaller PATH than the user's shell.
        directories = [Path.home() / "google-cloud-sdk/bin", "/opt/homebrew/bin", "/usr/local/bin"]
        command = shutil.which("gcloud", path=os.pathsep.join(map(str, directories)))
    if not command:
        raise GoogleAPIError("gcloud", None, "CLI_NOT_FOUND", "Install Google Cloud CLI and add gcloud to the reader's PATH.")
    # gcloud.cmd delegates to Python. The MCP SDK's Windows Job Object owns both
    # the wrapper and its children; an isolated process group serves the same role on POSIX.
    env = {key: value for key, value in os.environ.items() if key.upper() not in {"PYTHONPATH", "PYTHONHOME"}}
    with open(os.devnull, "wb") as errors:
        try:
            if os.name == "nt":
                from mcp.os.win32.utilities import create_windows_process, terminate_windows_process_tree
                proc = await create_windows_process(command, [*args, "--quiet"], env=env, errlog=errors)
            else:
                proc = await anyio.open_process([command, *args, "--quiet"], env=env, stdin=subprocess.DEVNULL,
                                               stderr=errors, start_new_session=True)
        except OSError:
            raise GoogleAPIError("gcloud", None, "CLI_UNAVAILABLE", "Check the gcloud installation and KC_GCLOUD_PATH.") from None
        async with proc:
            try:
                async with asyncio.timeout(GCLOUD_TIMEOUT):
                    if proc.stdin is not None:
                        await proc.stdin.aclose()
                    stdout = b"".join([part async for part in proc.stdout])
                    exit_code = await proc.wait()
            except (TimeoutError, asyncio.CancelledError) as exc:
                if os.name != "nt":
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if isinstance(exc, asyncio.CancelledError):
                    raise
                raise GoogleAPIError("gcloud", None, "CLI_TIMEOUT", "Check the active gcloud configuration and network.") from None
            finally:
                if os.name == "nt":
                    await terminate_windows_process_tree(proc)
    if exit_code:
        raise GoogleAPIError("gcloud", None, "CLI_AUTHENTICATION", "Run gcloud auth list and authenticate the active configuration.")
    return stdout.decode("utf-8").strip()


def _reason(detail, fallback):
    value = next((d.get("reason") for d in detail.get("details", []) if isinstance(d, dict) and d.get("reason")), None)
    if not value:
        value = next((d.get("reason") for d in detail.get("errors", []) if isinstance(d, dict) and d.get("reason")), None)
    return str(value or detail.get("status") or fallback)[:100]


def _message(detail):
    # Do not surface request bodies, headers or arbitrary multiline service diagnostics.
    value = str(detail.get("message") or "The service rejected this read.").splitlines()[0][:450]
    return re.sub(r"(?i)(Bearer\s+\S+|ya29\.[\w.-]+)", "[credential]", value)


def _retry_delay(header, retries):
    if header:
        value = header.strip()
        if re.fullmatch("[0-9]+", value):
            # A delay exceeding the read window is returned to the caller instead of sleeping.
            digits = value.lstrip("0") or "0"
            return int(digits) if len(digits) <= 9 else MAX_RETRY_DELAY + 1
        try:
            date = parsedate_to_datetime(value)
            if date.tzinfo is not None:
                return max(0, date.timestamp() - time.time())
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    return 0.5 * 2 ** retries + random.uniform(0, 0.25)


class GoogleAPIClient:
    def __init__(self, http, *, cli=_gcloud, sleep=asyncio.sleep):
        self.http = http
        self.cli = cli
        self.sleep = sleep
        self._client_credential = _ReadCredential()

    async def current_project(self):
        value = await self.cli("config", "get-value", "core/project")
        if not PROJECT.fullmatch(value):
            raise GoogleAPIError("gcloud", None, "PROJECT_UNSET", "Set a gcloud project or configure KC_READER_PROJECTS.")
        return value

    async def _credential(self, rejected=None):
        state = _active_read.get() or self._client_credential
        async with state.lock:
            if state.closed:
                raise RuntimeError("The catalog read has already ended.")
            if state.failure:
                raise state.failure
            cached = state.current
            if cached is not None and cached is not rejected and (state is not self._client_credential or time.monotonic() < cached[1]):
                return cached
            try:
                token = await self.cli("auth", "print-access-token")
                if len(token) > 65536 or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
                    raise GoogleAPIError("gcloud", None, "INVALID_CREDENTIAL", "gcloud returned no usable access token.")
                if state.rejected and token == state.rejected[0]:
                    raise state.rejected[1]
            except GoogleAPIError as exc:
                if state is not self._client_credential:
                    state.failure = exc
                raise
            # Concurrent 401s from the old generation share this refresh even when gcloud returns the same token.
            state.current = (token, time.monotonic() + 45 * 60)
            return state.current

    async def get(self, url, *, params=None):
        return await self._request("GET", url, params=params, replay=True)

    async def post(self, url, *, json, params=None):
        """Submit once. Only query() constructs a replayable, request-ID-pinned job."""
        return await self._request("POST", url, params=params, body=json)

    async def _request(self, method, url, *, params=None, body=None, replay=False):
        parts = urlsplit(url)
        if (parts.scheme != "https" or parts.netloc not in SERVICES or parts.fragment or parts.query
                or not parts.path.startswith("/") or "\\" in url):
            raise ValueError("Choose a supported Google Cloud REST resource.")
        if method == "POST" and not (parts.netloc == "bigquery.googleapis.com"
                and re.fullmatch(r"/bigquery/v2/projects/[a-zA-Z0-9-]+/queries", parts.path)
                and isinstance(body, dict) and re.match(r"\s*(SELECT|WITH)\b", body.get("query", ""), re.I)
                and ";" not in body["query"] and body.get("useLegacySql") is False):
            raise ValueError("Only read-only GoogleSQL queries can be submitted.")
        quota = os.environ.get("GOOGLE_CLOUD_QUOTA_PROJECT")
        if quota and not PROJECT.fullmatch(quota):
            raise ValueError("Choose a valid GOOGLE_CLOUD_QUOTA_PROJECT.")
        credential = await self._credential()
        active = _active_read.get()
        refreshed, retries = False, 0
        while True:
            if active and active.closed:
                raise RuntimeError("The catalog read has already ended.")
            headers = {"Authorization": "Bearer " + credential[0]}
            if quota:
                headers["X-Goog-User-Project"] = quota
            try:
                response = await self.http.request(method, url, headers=headers, params=params, json=body,
                                                   follow_redirects=False)
            except httpx.RequestError as exc:
                status, reason, message = None, "CONNECTION_FAILED", "Check connectivity to this Google API."
                if isinstance(exc, httpx.TimeoutException):
                    reason, message = "REQUEST_TIMEOUT", "The Google API request timed out."
                transient = isinstance(exc, (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError))
                retry_after = None
            else:
                if response.status_code == 401 and replay and not refreshed and active is None:
                    refreshed = True
                    renewed = await self._credential(rejected=credential)
                    if renewed[0] != credential[0]:
                        credential = renewed
                        continue
                try:
                    result = response.json()
                except ValueError:
                    result = None
                if response.is_success:
                    if not isinstance(result, dict):
                        raise GoogleAPIError(parts.netloc, response.status_code, "INVALID_RESPONSE", "Expected a JSON object.")
                    return result
                detail = result.get("error") if isinstance(result, dict) else None
                detail = detail if isinstance(detail, dict) else {}
                status, reason, message = response.status_code, _reason(detail, "API_ERROR"), _message(detail)
                if status == 401 and replay and active is not None:
                    raise _RefreshRead(GoogleAPIError(parts.netloc, status, reason, message))
                transient = status in TRANSIENT_STATUS
                retry_after = response.headers.get("Retry-After")
            if replay and transient:
                delay = _retry_delay(retry_after, retries)
                if retries >= MAX_RETRIES:
                    message += f" The Reader exhausted its {MAX_RETRIES} transient retries."
                elif delay > MAX_RETRY_DELAY:
                    message += f" Google's Retry-After exceeds the Reader's {MAX_RETRY_DELAY}-second retry window."
                else:
                    await self.sleep(delay)
                    retries += 1
                    continue
            raise GoogleAPIError(parts.netloc, status, reason, message) from None

    async def query(self, project, location, sql, parameters):
        if not PROJECT.fullmatch(project) or not re.fullmatch(r"[a-zA-Z0-9-]+", location):
            raise ValueError("The BigQuery job needs a valid project and location.")
        job_project = os.environ.get("KC_READER_QUERY_PROJECT") or project
        if not PROJECT.fullmatch(job_project):
            raise ValueError("Choose a valid KC_READER_QUERY_PROJECT.")
        base = f"https://bigquery.googleapis.com/bigquery/v2/projects/{job_project}/queries"
        # A cached result may outlive a policy-tag grant. Re-evaluate access when reading ledger rows or captured text.
        body = {"query": sql, "useLegacySql": False, "useQueryCache": False, "parameterMode": "NAMED", "queryParameters": parameters,
                "location": location, "timeoutMs": 10000, "requestId": str(uuid4())}
        result, seen = _QueryRows(), set()
        job_id, diagnostics = None, False
        budget = asyncio.timeout(QUERY_TIMEOUT)
        try:
            async with budget:
                # Only this Reader-generated POST is replayable. Reuse its exact requestId and payload.
                page = await self._request("POST", base, body=body, replay=True)
                while True:
                    if "jobReference" in page:
                        job_id = _job_id(page["jobReference"], job_project, location, job_id)
                    if "jobComplete" in page and type(page["jobComplete"]) is not bool:
                        raise ValueError("BigQuery returned an invalid query completion state.")
                    diagnostics = diagnostics or bool(page.get("errors"))
                    if page.get("jobComplete"):
                        # Warnings can accompany a successful SELECT. With diagnostics and no success fields,
                        # only the terminal job status distinguishes a canceled or failed job from an empty result.
                        if diagnostics and not (page.get("schema") or page.get("rows") or "totalRows" in page):
                            await self._check_finished_job(job_project, location, job_id)
                            diagnostics = False
                        token = result.add(page)
                        if not token:
                            return result.rows
                        if token in seen:
                            raise ValueError("BigQuery repeated a continuation token.")
                        seen.add(token)
                    else:
                        token = None
                    if job_id is None:
                        raise ValueError("BigQuery omitted the job reference required to continue this read.")
                    params = {"location": location, "timeoutMs": 10000}
                    if token:
                        params["pageToken"] = token
                    page = await self.get(base + "/" + quote(job_id, safe=""), params=params)
        except TimeoutError:
            if not budget.expired():
                raise
            job_hint = f" Inspect job {job_id}." if job_id else " Check the project's job history."
            raise GoogleAPIError("bigquery.googleapis.com", None, "QUERY_TIMEOUT",
                                 f"The Reader's {QUERY_TIMEOUT}-second query budget expired in {job_project}/{location}."
                                 + job_hint + " The Google job may still be running.") from None

    async def _check_finished_job(self, project, location, job_id):
        if not job_id:
            raise ValueError("BigQuery returned query diagnostics without a job reference to verify the outcome.")
        metadata = await self.get(f"https://bigquery.googleapis.com/bigquery/v2/projects/{project}/jobs/{job_id}",
                                  params={"location": location, "fields": "jobReference,status(state,errorResult)"})
        _job_id(metadata.get("jobReference"), project, location, job_id)
        status = metadata.get("status")
        if not isinstance(status, dict) or status.get("state") != "DONE":
            raise ValueError("BigQuery did not confirm that the selected query job finished.")
        failure = status.get("errorResult")
        if failure is not None:
            if not isinstance(failure, dict):
                raise ValueError("BigQuery returned an invalid terminal job error.")
            reason = failure.get("reason")
            if not isinstance(reason, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", reason):
                reason = "JOB_FAILED"
            raise GoogleAPIError("bigquery.googleapis.com", None, reason,
                                 f"Query job {job_id} in {project}/{location} failed. " + _message(failure))


def _job_id(job, project, location, expected=None):
    if (not isinstance(job, dict) or job.get("projectId") != project
            or str(job.get("location", "US")).lower() != location.lower()
            or not isinstance(job.get("jobId"), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,1024}", job["jobId"])
            or expected is not None and job["jobId"] != expected):
        raise ValueError("BigQuery returned a different job, project or region.")
    return job["jobId"]


def _column_layout(columns):
    if not isinstance(columns, (tuple, list)) or any(not isinstance(f, dict) or not isinstance(f.get("name"), str)
            or not f["name"] or not isinstance(f.get("type"), str) for f in columns):
        raise ValueError("BigQuery returned an invalid query schema.")
    layout = tuple((f["name"], f["type"], f.get("mode", "NULLABLE"), _column_layout(f.get("fields", ()))) for f in columns)
    if len({col[0] for col in layout}) != len(layout):
        raise ValueError("BigQuery returned duplicate column names in the query schema.")
    return layout


class _QueryRows:
    def __init__(self):
        self.rows, self.fields, self.layout, self.total = [], None, None, None

    def add(self, page):
        if page.get("cacheHit") is True:
            raise GoogleAPIError("bigquery.googleapis.com", None, "UNEXPECTED_CACHED_RESULT",
                                 "BigQuery returned cached results for a read that requested current data access.")
        if "totalRows" in page:
            raw = page["totalRows"]
            if (type(raw) not in (str, int) or not re.fullmatch(r"[0-9]{1,20}", str(raw))
                    or int(raw) >= 2**64 or self.total is not None and int(raw) != self.total):
                raise ValueError("BigQuery returned inconsistent totalRows for the selected query job.")
            self.total = int(raw)
        # Continuations may omit the schema. An explicit malformed schema must
        # never be decoded using a previous page's column order.
        if "schema" in page:
            schema = page["schema"]
            if not isinstance(schema, dict) or not schema.get("fields"):
                raise ValueError("BigQuery returned an invalid query schema.")
            fields = schema["fields"]
            layout = _column_layout(fields)
            if self.layout is not None and layout != self.layout:
                raise ValueError("BigQuery changed the column schema between pages of the same job.")
            self.fields, self.layout = fields, layout
        rows = page.get("rows", [])
        if not isinstance(rows, list):
            raise ValueError("BigQuery returned an invalid row collection.")
        self.rows.extend(_record(self.fields, row) for row in rows)
        token = page.get("pageToken", "")
        if not isinstance(token, str):
            raise ValueError("BigQuery returned an invalid query continuation token.")
        if self.total is not None and (len(self.rows) > self.total or not token and len(self.rows) != self.total):
            raise ValueError(f"BigQuery delivered {len(self.rows)} rows from a job reporting {self.total}. Reopen this query.")
        return token


def _record(fields, row):
    cells = row.get("f") if isinstance(row, dict) else None
    if not fields or not isinstance(cells, list) or len(cells) != len(fields):
        raise ValueError("BigQuery returned a row outside the query schema.")
    return {field["name"]: _cell(field, cell) for field, cell in zip(fields, cells, strict=True)}


def _cell(field, cell):
    if not isinstance(cell, dict) or "v" not in cell:
        raise ValueError("BigQuery returned an invalid cell.")
    value = cell["v"]
    if value is None:
        return None
    if field.get("mode") == "REPEATED":
        if not isinstance(value, list):
            raise ValueError("BigQuery returned an invalid repeated field.")
        item_field = {**field, "mode": "NULLABLE"}
        return [_cell(item_field, item) for item in value]
    kind = field["type"]
    if kind in ("INT64", "INTEGER"):
        if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,19}", value):
            value = int(value)
        if type(value) is not int or not -(2**63) <= value < 2**63:
            raise ValueError("BigQuery returned an invalid INT64.")
        return value
    if kind in ("BOOLEAN", "BOOL"):
        if type(value) is bool:
            return value
        if value not in ("true", "false"):
            raise ValueError("BigQuery returned an invalid boolean.")
        return value == "true"
    if kind in ("RECORD", "STRUCT"):
        return _record(field.get("fields"), value)
    return value
