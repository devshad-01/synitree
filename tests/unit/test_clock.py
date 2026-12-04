import datetime as dt

import pytest

from synitree.shared.clock import FakeClock


def test_fake_clock_moves_both_readings() -> None:
    clock = FakeClock()
    start = clock.now()
    clock.advance(dt.timedelta(seconds=90))
    assert clock.now() - start == dt.timedelta(seconds=90)
    assert clock.monotonic() == 90.0


def test_fake_clock_refuses_to_go_backwards() -> None:
    with pytest.raises(ValueError, match="backwards"):
        FakeClock().advance(dt.timedelta(seconds=-1))
