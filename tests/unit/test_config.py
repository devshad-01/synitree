import base64
import os

import pytest
from pydantic import ValidationError

from synitree.platform.config import ConfigError, ListenAddress, LogFormat, Settings

KEY_A = base64.b64encode(b"a" * 32).decode()
KEY_B = base64.b64encode(b"b" * 32).decode()


@pytest.fixture(autouse=True)
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("SYNITREE_"):
            monkeypatch.delenv(name)


def test_defaults() -> None:
    settings = Settings()
    assert settings.http_addr == ListenAddress("127.0.0.1", 8080)
    assert settings.admin_addr == ListenAddress("127.0.0.1", 9090)
    assert settings.log_format is LogFormat.JSON
    assert settings.shutdown_timeout == 15.0
    assert settings.encryption_keys == ()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("SYNITREE_HTTP_ADDR", "8080"),
        ("SYNITREE_HTTP_ADDR", "localhost:99999"),
        ("SYNITREE_LOG_LEVEL", "verbose"),
        ("SYNITREE_SHUTDOWN_TIMEOUT", "0"),
        ("SYNITREE_DATABASE_URL", "mysql://x@y/z"),
        ("SYNITREE_ENCRYPTION_KEYS", "nokeyid"),
        ("SYNITREE_ENCRYPTION_KEYS", "k1:not-base64!"),
        ("SYNITREE_ENCRYPTION_KEYS", f"k1:{base64.b64encode(b'short').decode()}"),
        ("SYNITREE_ENCRYPTION_KEYS", f"k1:{KEY_A},k1:{KEY_B}"),
    ],
)
def test_invalid_values_are_rejected(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(ValidationError):
        Settings()


def test_encryption_keys_keep_order(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNITREE_ENCRYPTION_KEYS", f"new:{KEY_B}, old:{KEY_A}")
    keys = Settings().encryption_keys
    assert [k.key_id for k in keys] == ["new", "old"]
    assert keys[0].material == b"b" * 32


def test_ipv6_listen_address() -> None:
    assert ListenAddress.parse("[::1]:8080") == ListenAddress("::1", 8080)


def test_require_names_missing_env_vars() -> None:
    with pytest.raises(ConfigError, match="SYNITREE_DATABASE_URL, SYNITREE_ENCRYPTION_KEYS"):
        Settings().require("database_url", "encryption_keys")


def test_secrets_never_appear_in_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SYNITREE_DATABASE_URL", "postgresql://u:hunter2@db/synitree")
    monkeypatch.setenv("SYNITREE_ENCRYPTION_KEYS", f"k1:{KEY_A}")
    text = repr(Settings())
    assert "hunter2" not in text
    assert KEY_A not in text
    assert "aaaa" not in text
