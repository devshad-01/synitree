import os
import socket

import pytest
from typer.testing import CliRunner

from synitree.cli import EXIT_CONFIG, app

runner = CliRunner()


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("SYNITREE_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("SYNITREE_LOG_FORMAT", "console")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.output.startswith("synitree ")


def test_invalid_configuration_exits_with_config_code(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNITREE_HTTP_ADDR", "nonsense")
    result = runner.invoke(app, ["serve"])
    assert result.exit_code == EXIT_CONFIG
    assert "invalid configuration" in result.output


@pytest.mark.parametrize(
    ("args", "missing"),
    [
        (
            ["serve"],
            "SYNITREE_DATABASE_URL, SYNITREE_SYSTEM_DATABASE_URL, SYNITREE_ENCRYPTION_KEYS",
        ),
        (["worker"], "SYNITREE_DATABASE_URL, SYNITREE_SYSTEM_DATABASE_URL"),
        (["migrate", "up"], "SYNITREE_MIGRATE_DATABASE_URL"),
    ],
)
def test_roles_name_missing_settings(args: list[str], missing: str) -> None:
    result = runner.invoke(app, args)
    assert result.exit_code == EXIT_CONFIG
    assert missing in result.output


def test_healthcheck_fails_when_nothing_listens(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNITREE_ADMIN_ADDR", f"127.0.0.1:{_free_port()}")
    result = runner.invoke(app, ["healthcheck", "--timeout", "0.5"])
    assert result.exit_code == 1
