"""The real process: probes, problem responses, the health check command and graceful shutdown."""

import signal
import subprocess
import sys

import httpx

from tests.e2e.conftest import Server

SHUTDOWN_SECONDS = 10


def test_serve_end_to_end(server: Server) -> None:
    assert httpx.get(f"{server.admin}/livez").json() == {"status": "ok"}
    assert httpx.get(f"{server.admin}/readyz").json()["checks"] == {"database": "ok"}

    missing = httpx.get(f"{server.api}/v1/nope")
    assert missing.status_code == 404
    assert missing.headers["content-type"] == "application/problem+json"
    assert missing.json()["request_id"] == missing.headers["x-request-id"]

    check = subprocess.run(
        [sys.executable, "-m", "synitree", "healthcheck"], env=server.env, check=False, timeout=10
    )
    assert check.returncode == 0

    server.process.send_signal(signal.SIGTERM)
    assert server.process.wait(timeout=SHUTDOWN_SECONDS) == 0
