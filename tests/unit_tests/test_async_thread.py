"""Tests for the async thread helpers."""

from __future__ import annotations

import asyncio
import time
from typing import Any
from unittest.mock import patch

import pytest

from esphome.async_thread import run_async


def test_run_async_returns_result() -> None:
    """The coroutine's result is returned to the sync caller."""

    async def coro() -> int:
        await asyncio.sleep(0)
        return 42

    assert run_async(coro) == 42


def test_run_async_propagates_exception() -> None:
    """Exceptions raised by the coroutine surface in the caller."""

    async def coro() -> None:
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        run_async(coro)


def test_run_async_propagates_base_exception() -> None:
    """A BaseException from the coroutine surfaces instead of a None result."""

    class Boom(BaseException):
        pass

    async def coro() -> None:
        raise Boom

    with pytest.raises(Boom):
        run_async(coro)


def test_run_async_timeout() -> None:
    """A coroutine that never finishes raises TimeoutError after timeout."""

    async def coro() -> None:
        await asyncio.sleep(60)

    with pytest.raises(TimeoutError):
        run_async(coro, timeout=0.05)


def test_run_async_surfaces_loop_startup_failure() -> None:
    """A failure before the coroutine runs raises instead of hanging."""
    with (
        patch(
            "esphome.async_thread.asyncio.run",
            side_effect=OSError("no fds for the event loop"),
        ),
        pytest.raises(OSError, match="no fds"),
    ):
        run_async(lambda: asyncio.sleep(0), timeout=5)


def test_run_async_on_orphan_releases_late_result() -> None:
    """A result produced after the timeout is handed to on_orphan."""
    orphaned: list[Any] = []

    async def coro() -> str:
        await asyncio.sleep(0.2)
        return "late result"

    with pytest.raises(TimeoutError):
        run_async(coro, timeout=0.05, on_orphan=orphaned.append)

    deadline = time.monotonic() + 5
    while not orphaned and time.monotonic() < deadline:
        time.sleep(0.01)
    assert orphaned == ["late result"]


def test_run_async_on_orphan_skips_late_failure() -> None:
    """A late failure after the timeout is not handed to on_orphan."""
    orphaned: list[Any] = []

    async def coro() -> str:
        await asyncio.sleep(0.1)
        raise ValueError("late failure")

    with pytest.raises(TimeoutError):
        run_async(coro, timeout=0.02, on_orphan=orphaned.append)

    time.sleep(0.3)
    assert not orphaned
