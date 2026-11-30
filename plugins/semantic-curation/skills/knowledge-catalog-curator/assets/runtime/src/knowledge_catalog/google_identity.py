"""Select and refresh one operator identity for catalog and lineage requests."""

from __future__ import annotations

import os
import random
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import google.auth
from google.auth.credentials import Credentials
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import AuthorizedSession

from . import CatalogError

_PROJECT = r"(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]{6,30})"


def _gcloud_path() -> str | None:
    configured = os.environ.get("KC_GCLOUD_PATH")
    if configured:
        if not Path(configured).is_absolute() or not shutil.which(configured):
            raise CatalogError("KC_GCLOUD_PATH must be the absolute path to the gcloud executable.")
        return configured
    found = shutil.which("gcloud")
    if found:
        return found
    if sys.platform == "win32":
        for root in ("LOCALAPPDATA", "ProgramFiles(x86)", "ProgramFiles"):
            directory = os.environ.get(root)
            if directory:
                candidate = Path(directory, "Google", "Cloud SDK", "google-cloud-sdk", "bin", "gcloud.cmd")
                if candidate.is_file():
                    return str(candidate)
        return None
    # GUI hosts may start without the shell PATH set by the Cloud SDK installer.
    candidates = [str(Path.home() / "google-cloud-sdk" / "bin" / "gcloud")]
    if sys.platform == "darwin":
        candidates.extend(("/opt/homebrew/bin/gcloud", "/usr/local/bin/gcloud"))
    elif sys.platform.startswith("linux"):
        candidates.extend(("/usr/lib/google-cloud-sdk/bin/gcloud", "/snap/bin/gcloud"))
    for candidate in candidates:
        if shutil.which(candidate):
            return candidate
    return None


def google_auth_mode() -> str:
    """Pick one principal source for a call; never change it in response to a permission failure."""
    mode = os.environ.get("KC_GOOGLE_AUTH", "auto").strip().lower()
    if mode in ("adc", "gcloud"):
        return mode
    if mode != "auto":
        raise CatalogError("Set KC_GOOGLE_AUTH to auto, gcloud or adc.")
    return "gcloud" if not os.environ.get("GOOGLE_APPLICATION_CREDENTIALS") and _gcloud_path() else "adc"


def _gcloud(*args, failure: str) -> str:
    executable = _gcloud_path()
    if not executable:
        raise CatalogError("Install the Google Cloud CLI or set KC_GCLOUD_PATH to the executable.")
    try:
        result = subprocess.run(
            [executable, *args, "--quiet", "--verbosity=error"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            errors="replace",
            timeout=25,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise CatalogError("gcloud timed out. Check the connection and the active session.") from None
    except OSError:
        raise CatalogError("The MCP server could not start gcloud. Check KC_GCLOUD_PATH.") from None
    if result.returncode:
        raise CatalogError(failure)
    return result.stdout.strip()


def gcloud_project() -> str:
    """Read the active SDK configuration, including CLOUDSDK_CORE_PROJECT overrides."""
    failure = "Select a project with gcloud config set project PROJECT_ID or provide its ID."
    project = _gcloud("config", "get", "project", failure=failure)
    if not re.fullmatch(_PROJECT, project):
        raise CatalogError(failure)
    return project


class _GcloudCredentials(Credentials):
    """A session-local CLI bearer. AuthorizedSession refreshes it once if the service returns 401."""

    def __init__(self, quota_project):
        super().__init__()
        self._quota_project_id = quota_project

    def refresh(self, request):
        failure = (
            "gcloud could not obtain a credential. Check the active account and run gcloud auth login."
        )
        token = _gcloud("auth", "print-access-token", failure=failure)
        if len(token) > 65_536 or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token):
            raise CatalogError(failure)
        self.token = token


def _read_retry_delay(response, attempt):
    delay = 2 ** attempt + random.random()
    value = response.headers.get("Retry-After", "").strip()
    if re.fullmatch(r"[0-9]+", value):
        # Even a very large integer means the server's minimum exceeds our budget.
        digits = value.lstrip("0") or "0"
        return max(delay, int(digits) if len(digits) < 8 else float("inf"))
    if value:
        try:
            timestamp = parsedate_to_datetime(value)
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=UTC)
            return max(delay, (timestamp - datetime.now(UTC)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            pass
    return delay


class _CatalogSession(AuthorizedSession):
    def request(self, method, url, *args, **kwargs):
        started = time.monotonic()
        try:
            result = super().request(method, url, *args, **kwargs)
            if method != "GET" or args:
                return result
            # Scope, credentials, query, and receipt pins are identical across attempts.
            # Honor longer server waits by returning the original response.
            allowed = kwargs.get("max_allowed_time")
            budget = min(30.0, allowed) if isinstance(allowed, (float, int)) else 30.0
            if isinstance(kwargs.get("timeout"), (float, int)):
                budget = min(budget, kwargs["timeout"])
            deadline = started + budget
            for attempt in range(2):
                if result.status_code not in {408, 429, 500, 502, 503, 504}:
                    break
                delay = _read_retry_delay(result, attempt)
                if delay >= deadline - time.monotonic():
                    break
                time.sleep(delay)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                result.close()
                retry = {**kwargs, "max_allowed_time": remaining}
                if isinstance(retry.get("timeout"), (float, int)):
                    retry["timeout"] = min(retry["timeout"], remaining)
                result = super().request(method, url, **retry)
            return result
        except GoogleAuthError:
            identity = "the active gcloud configuration" if isinstance(self.credentials, _GcloudCredentials) else "Application Default Credentials (ADC)"
            raise CatalogError(f"Google could not refresh the server credential. Check {identity}.") from None


def google_session(project: str) -> AuthorizedSession:
    """Shared server-side auth for the fixed Google REST and managed MCP endpoints."""
    if not isinstance(project, str) or not re.fullmatch(_PROJECT, project):
        raise ValueError("Enter a valid Google Cloud project ID or number.")
    return authorized_session(project)


def authorized_session(project: str | None) -> AuthorizedSession:
    """Project discovery can authenticate before a project has been selected."""
    quota_project = os.environ.get("GOOGLE_CLOUD_QUOTA_PROJECT") or None
    if quota_project and not re.fullmatch(_PROJECT, quota_project):
        raise CatalogError("GOOGLE_CLOUD_QUOTA_PROJECT must be a valid project ID or project number.")
    if google_auth_mode() == "gcloud":
        credentials = _GcloudCredentials(quota_project or project)
    else:
        try:
            credentials, _ = google.auth.default(
                scopes=["https://www.googleapis.com/auth/cloud-platform"], quota_project_id=quota_project
            )
        except GoogleAuthError:
            raise CatalogError(
                "Configure Application Default Credentials (ADC) for this server."
            ) from None
    return _CatalogSession(credentials, max_refresh_attempts=1)
