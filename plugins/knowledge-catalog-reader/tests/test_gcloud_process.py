"""Cancel only the CLI tree belonging to one read, including Windows batch wrappers."""

import asyncio
import os
from pathlib import Path
import shlex
import sys
import time

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import google_api


def cli_fixture(tmp_path):
    worker = tmp_path / "cloud cli.py"
    worker.write_text("""
from pathlib import Path
import sys, time
root = Path(__file__).parent
name = sys.argv[1]
(root / (name + '.ready')).touch()
deadline = time.monotonic() + 4
while not (root / (name + '.release')).exists() and time.monotonic() < deadline:
    time.sleep(.02)
(root / (name + '.complete')).touch()
print(name, flush=True)
""", encoding="utf-8")
    if os.name == "nt":
        launcher = tmp_path / "test gcloud.cmd"
        launcher.write_text(f'@echo off\n"{sys.executable}" "{worker}" %*\n', encoding="utf-8")
    else:
        launcher = tmp_path / "test gcloud"
        launcher.write_text(f'#!/bin/sh\n{shlex.quote(sys.executable)} {shlex.quote(str(worker))} "$@"\nexit $?\n',
                            encoding="utf-8")
        launcher.chmod(0o700)
    return str(launcher)


@pytest.mark.parametrize("desktop_setting", ["", "selected"])
def test_desktop_executable_and_existing_override_work_without_path(tmp_path, monkeypatch, desktop_setting):
    launcher = cli_fixture(tmp_path)
    monkeypatch.setenv("KC_READER_DESKTOP_GCLOUD_PATH", launcher if desktop_setting else "")
    monkeypatch.setenv("KC_GCLOUD_PATH", str(tmp_path / "unused") if desktop_setting else launcher)
    (tmp_path / "lookup.release").touch()
    assert asyncio.run(google_api._gcloud("lookup")) == "lookup"


@pytest.mark.parametrize("end", ["cancel", "timeout"])
def test_cli_wrapper_and_child_stop_and_an_independent_read_keeps_running(tmp_path, monkeypatch, end):
    monkeypatch.setenv("KC_GCLOUD_PATH", cli_fixture(tmp_path))

    async def ready(name):
        async with asyncio.timeout(3):
            while not (tmp_path / f"{name}.ready").exists():
                await asyncio.sleep(.02)

    async def run():
        other = asyncio.create_task(google_api._gcloud("other"))
        await ready("other")
        if end == "timeout":
            monkeypatch.setattr(google_api, "GCLOUD_TIMEOUT", 1)
        proc = asyncio.create_task(google_api._gcloud(end))
        await ready(end)
        start = time.monotonic()
        if end == "cancel":
            proc.cancel()
            with pytest.raises(asyncio.CancelledError):
                await proc
        else:
            with pytest.raises(google_api.GoogleAPIError) as caught:
                await proc
            assert caught.value.reason == "CLI_TIMEOUT"
        assert time.monotonic() - start < 2.5
        (tmp_path / f"{end}.release").touch()
        (tmp_path / "other.release").touch()
        assert await other == "other"
        await asyncio.sleep(.2)
        assert not (tmp_path / f"{end}.complete").exists()

    asyncio.run(run())
