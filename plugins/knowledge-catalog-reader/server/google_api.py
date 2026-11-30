"""Authenticated, read-only Google REST calls using the active gcloud configuration."""

import asyncio
import os
from pathlib import Path
import re
import shutil
import time
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx


SERVICES = {"dataplex.googleapis.com", "bigquery.googleapis.com", "cloudresourcemanager.googleapis.com"}
PROJECT = re.compile(r"(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})")


class GoogleAPIError(RuntimeError):
    def __init__(self, service, status, reason, message):
        self.service, self.status, self.reason = service, status, reason
        label = f"{service} HTTP {status}" if status else service
        super().__init__(f"{label} ({reason}): {message}")


async def _gcloud(*args):
    override = os.environ.get("KC_GCLOUD_PATH")
    if override and (not Path(override).is_absolute() or not shutil.which(override)):
        raise GoogleAPIError("gcloud", None, "CLI_NOT_FOUND", "KC_GCLOUD_PATH must point to the gcloud executable.")
    command = override or shutil.which("gcloud")
    if not command and os.name == "nt":
        for name in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
            directory = os.environ.get(name)
            if directory:
                path = Path(directory, "Google", "Cloud SDK", "google-cloud-sdk", "bin", "gcloud.cmd")
                if path.is_file():
                    command = str(path)
                    break
    if not command:
        raise GoogleAPIError("gcloud", None, "CLI_NOT_FOUND", "Install Google Cloud CLI and add gcloud to the reader's PATH.")
    try:
        proc = await asyncio.create_subprocess_exec(command, *args, "--quiet", stdout=asyncio.subprocess.PIPE,
                                                  stderr=asyncio.subprocess.DEVNULL, stdin=asyncio.subprocess.DEVNULL)
    except OSError:
        raise GoogleAPIError("gcloud", None, "CLI_UNAVAILABLE", "Check the gcloud installation and KC_GCLOUD_PATH.") from None
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=35)
    except (TimeoutError, asyncio.CancelledError) as exc:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        if isinstance(exc, asyncio.CancelledError):
            raise
        raise GoogleAPIError("gcloud", None, "CLI_TIMEOUT", "Check the active gcloud configuration and network.") from None
    if proc.returncode:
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


class GoogleAPIClient:
    def __init__(self, http, *, cli=_gcloud):
        self.http = http
        self.cli = cli
        self._lock = asyncio.Lock()
        self._token = None
        self._expires = 0

    async def current_project(self):
        value = await self.cli("config", "get-value", "core/project")
        if not PROJECT.fullmatch(value):
            raise GoogleAPIError("gcloud", None, "PROJECT_UNSET", "Set a gcloud project or configure KC_READER_PROJECTS.")
        return value

    async def _credential(self, rejected=None):
        async with self._lock:
            if self._token and self._token != rejected and time.monotonic() < self._expires:
                return self._token
            token = await self.cli("auth", "print-access-token")
            if len(token) > 65536 or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
                raise GoogleAPIError("gcloud", None, "INVALID_CREDENTIAL", "gcloud returned no usable access token.")
            self._token, self._expires = token, time.monotonic() + 45 * 60
            return token

    async def get(self, url, *, params=None):
        return await self._request("GET", url, params=params)

    async def post(self, url, *, json, params=None):
        return await self._request("POST", url, params=params, body=json)

    async def _request(self, method, url, *, params=None, body=None):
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
        token = await self._credential()
        for attempt in range(2):
            headers = {"Authorization": "Bearer " + token}
            if quota:
                headers["X-Goog-User-Project"] = quota
            try:
                response = await self.http.request(method, url, headers=headers, params=params, json=body,
                                                   follow_redirects=False)
            except httpx.RequestError:
                raise GoogleAPIError(parts.netloc, None, "CONNECTION_FAILED", "Check connectivity to this Google API.") from None
            if response.status_code == 401 and not attempt:
                token = await self._credential(rejected=token)
                continue
            try:
                result = response.json()
            except ValueError:
                result = None
            if not response.is_success:
                detail = result.get("error") if isinstance(result, dict) else None
                detail = detail if isinstance(detail, dict) else {}
                raise GoogleAPIError(parts.netloc, response.status_code, _reason(detail, "API_ERROR"), _message(detail))
            if not isinstance(result, dict):
                raise GoogleAPIError(parts.netloc, response.status_code, "INVALID_RESPONSE", "Expected a JSON object.")
            return result

    async def query(self, project, location, sql, parameters):
        if not PROJECT.fullmatch(project) or not re.fullmatch(r"[a-zA-Z0-9-]+", location):
            raise ValueError("The BigQuery job needs a valid project and location.")
        job_project = os.environ.get("KC_READER_QUERY_PROJECT") or project
        if not PROJECT.fullmatch(job_project):
            raise ValueError("Choose a valid KC_READER_QUERY_PROJECT.")
        base = f"https://bigquery.googleapis.com/bigquery/v2/projects/{job_project}/queries"
        body = {"query": sql, "useLegacySql": False, "parameterMode": "NAMED", "queryParameters": parameters,
                "location": location, "timeoutMs": 10000, "requestId": str(uuid4())}
        rows, fields, seen = [], None, set()
        async with asyncio.timeout(120):
            page = await self.post(base, json=body)
            job = page.get("jobReference", {})
            while True:
                # jobs.query may return nonfatal warnings in errors along with a successful result.
                if page.get("jobComplete"):
                    fields = (page.get("schema") or {}).get("fields") or fields
                    for row in page.get("rows", []):
                        if not fields or len(row["f"]) != len(fields):
                            raise ValueError("BigQuery returned a row outside the query schema.")
                        rows.append({f["name"]: _value(f, v["v"]) for f, v in zip(fields, row["f"], strict=True)})
                    token = page.get("pageToken")
                    if not token:
                        return rows
                    if token in seen:
                        raise ValueError("BigQuery repeated a continuation token.")
                    seen.add(token)
                else:
                    token = None
                if (job.get("projectId") != job_project or str(job.get("location", "")).lower() != location.lower()
                        or not job.get("jobId")):
                    raise ValueError("BigQuery returned a job outside the requested project or region.")
                params = {"location": location, "timeoutMs": 10000}
                if token:
                    params["pageToken"] = token
                page = await self.get(base + "/" + quote(job["jobId"], safe=""), params=params)


def _value(field, value):
    if value is None:
        return None
    if field.get("mode") == "REPEATED":
        return [_value({**field, "mode": "NULLABLE"}, item["v"]) for item in value]
    kind = field["type"]
    if kind in ("INT64", "INTEGER"):
        return int(value)
    if kind in ("BOOLEAN", "BOOL"):
        if value not in ("true", "false", True, False):
            raise ValueError("BigQuery returned an invalid boolean.")
        return value in ("true", True)
    if kind in ("RECORD", "STRUCT"):
        return {f["name"]: _value(f, item["v"]) for f, item in zip(field["fields"], value["f"], strict=True)}
    return value
