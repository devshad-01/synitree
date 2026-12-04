"""Runs the real `synitree serve` process: probes, problem responses and graceful shutdown."""

import base64
import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator

import httpx
import pytest

from tests.conftest import Dsns

STARTUP_SECONDS = 20
SHUTDOWN_SECONDS = 10


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_ready(url: str, proc: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + STARTUP_SECONDS
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            pytest.fail(f"serve exited early with {proc.returncode}")
        try:
            if httpx.get(url, timeout=1).status_code == httpx.codes.OK:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    pytest.fail("serve never became ready")


@pytest.fixture
def server(migrated: Dsns) -> Iterator[tuple[str, str, dict[str, str], subprocess.Popen[bytes]]]:
    api, admin = f"127.0.0.1:{_free_port()}", f"127.0.0.1:{_free_port()}"
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("SYNITREE_")},
        "SYNITREE_DATABASE_URL": migrated.app,
        "SYNITREE_SYSTEM_DATABASE_URL": migrated.system,
        "SYNITREE_ENCRYPTION_KEYS": f"e2e:{base64.b64encode(bytes(32)).decode()}",
        "SYNITREE_HTTP_ADDR": api,
        "SYNITREE_ADMIN_ADDR": admin,
        "SYNITREE_SHUTDOWN_TIMEOUT": "5",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "synitree", "serve"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_ready(f"http://{admin}/readyz", proc)
        yield f"http://{api}", f"http://{admin}", env, proc
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


def test_serve_end_to_end(
    server: tuple[str, str, dict[str, str], subprocess.Popen[bytes]],
) -> None:
    api, admin, env, proc = server

    assert httpx.get(f"{admin}/livez").json() == {"status": "ok"}
    assert httpx.get(f"{admin}/readyz").json()["checks"] == {"database": "ok"}

    missing = httpx.get(f"{api}/v1/nope")
    assert missing.status_code == 404
    assert missing.headers["content-type"] == "application/problem+json"
    assert missing.json()["request_id"] == missing.headers["x-request-id"]

    check = subprocess.run(
        [sys.executable, "-m", "synitree", "healthcheck"], env=env, check=False, timeout=10
    )
    assert check.returncode == 0

    proc.send_signal(signal.SIGTERM)
    assert proc.wait(timeout=SHUTDOWN_SECONDS) == 0
