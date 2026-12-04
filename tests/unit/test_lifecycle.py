import asyncio

import pytest

from synitree.bootstrap.lifecycle import ShutdownTimeoutError, supervise


class Waits:
    """Runs until told to stop, recording that it stopped cleanly."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.stopped = False

    async def run(self, stop: asyncio.Event) -> None:
        await stop.wait()
        self.stopped = True


class Fails:
    name = "fails"

    async def run(self, stop: asyncio.Event) -> None:
        await asyncio.sleep(0)
        raise RuntimeError("broken")


class Returns:
    name = "returns"

    async def run(self, stop: asyncio.Event) -> None:
        await asyncio.sleep(0)


class IgnoresStop:
    name = "stubborn"

    async def run(self, stop: asyncio.Event) -> None:
        await stop.wait()
        await asyncio.sleep(3600)


async def test_all_services_drain_when_stop_is_set() -> None:
    a, b = Waits("a"), Waits("b")
    stop = asyncio.Event()
    asyncio.get_running_loop().call_later(0.01, stop.set)
    await supervise([a, b], stop, shutdown_timeout=1)
    assert a.stopped
    assert b.stopped


async def test_first_failure_stops_the_rest() -> None:
    survivor = Waits("survivor")
    with pytest.RaisesGroup(pytest.RaisesExc(RuntimeError, match="broken")):
        await supervise([survivor, Fails()], asyncio.Event(), shutdown_timeout=1)
    assert survivor.stopped


async def test_a_service_returning_early_stops_the_rest() -> None:
    survivor = Waits("survivor")
    stop = asyncio.Event()
    await supervise([survivor, Returns()], stop, shutdown_timeout=1)
    assert stop.is_set()
    assert survivor.stopped


async def test_shutdown_deadline_cancels_stragglers() -> None:
    stop = asyncio.Event()
    stop.set()
    with pytest.RaisesGroup(pytest.RaisesExc(ShutdownTimeoutError, match="stubborn")):
        await supervise([IgnoresStop()], stop, shutdown_timeout=0.05)


async def test_outer_cancellation_propagates() -> None:
    service = Waits("a")
    task = asyncio.create_task(supervise([service], asyncio.Event(), shutdown_timeout=1))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not service.stopped
