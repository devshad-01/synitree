"""Runs the real `synitree serve` process against the session's PostgreSQL."""

import base64
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass

import httpx
import pytest

from tests.conftest import Dsns

STARTUP_SECONDS = 20
OPERATOR_TOKEN = "e2e-operator-token-0123456789abcdef"
ENCRYPTION_KEY = bytes(range(32))


@dataclass(frozen=True)
class Server:
    api: str
    admin: str
    env: dict[str, str]
    process: subprocess.Popen[bytes]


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
def server(migrated: Dsns) -> Iterator[Server]:
    api, admin = f"127.0.0.1:{_free_port()}", f"127.0.0.1:{_free_port()}"
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("SYNITREE_")},
        "SYNITREE_DATABASE_URL": migrated.app,
        "SYNITREE_SYSTEM_DATABASE_URL": migrated.system,
        "SYNITREE_ENCRYPTION_KEYS": f"e2e:{base64.b64encode(ENCRYPTION_KEY).decode()}",
        "SYNITREE_OPERATOR_TOKEN": OPERATOR_TOKEN,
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
        yield Server(f"http://{api}", f"http://{admin}", env, proc)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
