"""`synitree` command line: one entry point, one subcommand per role."""

import asyncio
import json
import sys
from collections.abc import Callable, Coroutine, Iterator
from contextlib import contextmanager
from typing import Annotated

import httpx
import typer
from pydantic import ValidationError
from pydantic_settings import SettingsError

from synitree.bootstrap import roles
from synitree.bootstrap.build_info import build_info
from synitree.platform.config import ConfigError, Settings
from synitree.platform.logging import configure_logging

EXIT_CONFIG = 2

app = typer.Typer(no_args_is_help=True, add_completion=False, help=__doc__)
migrate_app = typer.Typer(no_args_is_help=True, help="Apply or inspect schema migrations.")
app.add_typer(migrate_app, name="migrate")


def _settings() -> Settings:
    try:
        settings = Settings()
    except (ValidationError, SettingsError) as exc:
        typer.echo(f"invalid configuration:\n{exc}", err=True)
        raise typer.Exit(EXIT_CONFIG) from None
    configure_logging(settings.log_level, settings.log_format)
    return settings


@contextmanager
def _config_errors() -> Iterator[None]:
    try:
        yield
    except ConfigError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(EXIT_CONFIG) from None


def _run(role: Callable[[Settings], Coroutine[None, None, None]]) -> None:
    settings = _settings()
    with _config_errors():
        asyncio.run(role(settings))


@app.command()
def serve() -> None:
    """Run the control-plane API and the admin listener."""
    _run(roles.serve)


@app.command()
def worker() -> None:
    """Run the data plane: pollers, planner, delivery and reconciler."""
    _run(roles.worker)


@migrate_app.command("up")
def migrate_up(revision: Annotated[str, typer.Argument()] = "head") -> None:
    """Apply migrations up to REVISION (default: latest)."""
    with _config_errors():
        roles.migrate_up(_settings(), revision)


@migrate_app.command("down")
def migrate_down(revision: Annotated[str, typer.Argument()] = "-1") -> None:
    """Roll back to REVISION (default: one step)."""
    with _config_errors():
        roles.migrate_down(_settings(), revision)


@migrate_app.command("status")
def migrate_status() -> None:
    """Show the applied revision and the latest available one."""
    with _config_errors():
        applied, latest = roles.migrate_status(_settings())
    typer.echo(f"applied: {applied or 'none'}\nlatest:  {latest or 'none'}")
    if applied != latest:
        raise typer.Exit(1)


@app.command()
def healthcheck(timeout: Annotated[float, typer.Option(min=0.1)] = 2.0) -> None:
    """Exit 0 when the admin listener reports ready. Meant for container health checks."""
    settings = _settings()
    host = settings.admin_addr.host
    if host in {"0.0.0.0", "::"}:  # noqa: S104 - comparing, not binding
        host = "127.0.0.1"
    url = f"http://{host}:{settings.admin_addr.port}/readyz"
    try:
        ok = httpx.get(url, timeout=timeout).status_code == httpx.codes.OK
    except httpx.HTTPError:
        ok = False
    raise typer.Exit(0 if ok else 1)


@app.command(hidden=True)
def openapi() -> None:
    """Print the API's OpenAPI document; `api/openapi.json` is this output, committed."""
    typer.echo(json.dumps(roles.openapi_document(), indent=2, sort_keys=True))


@app.command()
def version() -> None:
    """Print build information."""
    info = build_info()
    typer.echo(f"synitree {info.version} (commit {info.commit}, python {info.python})")


def main() -> None:
    sys.exit(app())
