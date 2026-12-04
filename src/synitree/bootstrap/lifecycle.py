"""Structured concurrency for long-running services.

Every service gets the same `stop` event. The first service to return or fail sets it, so the rest
drain gracefully; anything still running when the shutdown deadline passes is cancelled.
"""

import asyncio
import signal
from collections.abc import Sequence
from typing import Protocol

import structlog

log = structlog.stdlib.get_logger("synitree.lifecycle")


class Service(Protocol):
    @property
    def name(self) -> str: ...

    async def run(self, stop: asyncio.Event) -> None:
        """Run until `stop` is set, then return promptly. Raising stops every other service."""
        ...


class ShutdownTimeoutError(Exception):
    pass


async def supervise(
    services: Sequence[Service], stop: asyncio.Event, shutdown_timeout: float
) -> None:
    async def guarded(service: Service) -> None:
        try:
            await service.run(stop)
        finally:
            if not stop.is_set():
                log.info("service exited, stopping the rest", service=service.name)
                stop.set()

    async with asyncio.TaskGroup() as tg:
        tasks = [tg.create_task(guarded(s), name=s.name) for s in services]
        tg.create_task(_enforce_deadline(stop, tasks, shutdown_timeout), name="shutdown-deadline")


async def _enforce_deadline(
    stop: asyncio.Event, tasks: Sequence[asyncio.Task[None]], grace: float
) -> None:
    await stop.wait()
    _, pending = await asyncio.wait(tasks, timeout=grace)
    if pending:
        names = sorted(task.get_name() for task in pending)
        raise ShutdownTimeoutError(f"still running after {grace}s: {', '.join(names)}")


def install_signal_handlers(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, _on_signal, stop, sig)


def _on_signal(stop: asyncio.Event, sig: signal.Signals) -> None:
    log.info("shutdown requested", signal=sig.name)
    stop.set()
