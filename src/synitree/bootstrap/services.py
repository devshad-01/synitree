"""Concrete long-running services the roles are assembled from."""

import asyncio
import contextlib
from collections.abc import Iterator
from typing import override

import structlog
import uvicorn
from fastapi import FastAPI

from synitree.platform.config import ListenAddress

log = structlog.stdlib.get_logger("synitree.services")


class _SupervisedServer(uvicorn.Server):
    """uvicorn would install its own SIGINT/SIGTERM handlers; the supervisor owns signals."""

    @override
    @contextlib.contextmanager
    def capture_signals(self) -> Iterator[None]:
        yield


class HttpService:
    def __init__(self, name: str, app: FastAPI, address: ListenAddress) -> None:
        self._name = name
        self._server = _SupervisedServer(
            uvicorn.Config(
                app,
                host=address.host,
                port=address.port,
                lifespan="off",
                log_config=None,
                access_log=False,
                server_header=False,
                timeout_graceful_shutdown=10,
            )
        )

    @property
    def name(self) -> str:
        return self._name

    async def run(self, stop: asyncio.Event) -> None:
        serving = asyncio.create_task(self._serve(), name=f"{self._name}-uvicorn")
        stopping = asyncio.create_task(stop.wait())
        try:
            await asyncio.wait({serving, stopping}, return_when=asyncio.FIRST_COMPLETED)
            self._server.should_exit = True
            await serving
        finally:
            stopping.cancel()
            serving.cancel()
        if not stop.is_set():
            raise RuntimeError(f"{self._name} server stopped on its own")

    async def _serve(self) -> None:
        try:
            await self._server.serve()
        except SystemExit as exc:
            # uvicorn calls sys.exit() when it can't bind; surface that as an ordinary failure.
            raise RuntimeError(f"{self._name} server failed to start") from exc


class IdleWorker:
    """Placeholder until M2 brings pollers, the planner and delivery."""

    name = "worker"

    async def run(self, stop: asyncio.Event) -> None:
        log.info("worker started; no data-plane loops are enabled yet")
        await stop.wait()
