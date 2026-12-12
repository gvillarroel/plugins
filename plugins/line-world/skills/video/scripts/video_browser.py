"""Use the same local Chromium configuration for inspection and delivery."""
from importlib.util import find_spec
import os
import subprocess
import sys


def offline():
    return os.environ.get("UV_OFFLINE", "").lower() in {"1", "true"}


def script_command(script, *modules):
    """Reuse an equipped interpreter offline, without touching uv's cache."""
    if offline() and all(find_spec(module) is not None for module in modules):
        return [sys.executable, str(script)]
    return ["uv", "run", "--script", str(script)]


def launch_browser(runtime, install_browser=False, channel=None):
    from playwright.sync_api import Error
    executable = os.environ.get("LINE_WORLD_BROWSER")
    if executable and not channel:
        return runtime.chromium.launch(headless=True, executable_path=executable, timeout=15000)
    channel = channel or os.environ.get("LINE_WORLD_BROWSER_CHANNEL")
    if channel:
        return runtime.chromium.launch(headless=True, channel=channel, timeout=15000)
    try:
        return runtime.chromium.launch(headless=True, timeout=15000)
    except Error as exc:
        if "Executable doesn't exist" not in str(exc):
            raise
        if install_browser:
            subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=True)
            return runtime.chromium.launch(headless=True, timeout=15000)
        if os.name == "nt":
            return runtime.chromium.launch(headless=True, channel="msedge", timeout=15000)
        raise
