"""Tests for the async thread helpers."""

from __future__ import annotations

import asyncio
import threading
import time
from typing import Any
from unittest.mock import patch

import pytest

from esphome.async_thread import AsyncThreadRunner, run_async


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


def test_run_preserves_result_when_cleanup_fails() -> None:
    """A loop-cleanup failure after success does not clobber the result."""

    async def coro() -> str:
        return "ok"

    runner: AsyncThreadRunner[str] = AsyncThreadRunner(coro)

    def fake_run(main: Any) -> None:
        main.close()
        # Emulate _runner delivering the result before cleanup raised.
        runner.result = "ok"
        raise KeyboardInterrupt

    with patch("esphome.async_thread.asyncio.run", side_effect=fake_run):
        runner.run()

    assert runner.event.is_set()
    assert runner.exception is None
    assert runner.result == "ok"


def test_run_async_on_orphan_releases_late_result() -> None:
    """A result produced after the timeout is handed to on_orphan."""
    orphaned: list[Any] = []
    delivered = threading.Event()
    release = threading.Event()

    def on_orphan(result: str) -> None:
        orphaned.append(result)
        delivered.set()

    async def coro() -> str:
        # Block until the test has observed the timeout, so the result is
        # guaranteed to arrive late no matter how slowly the runner is
        # scheduled.
        await asyncio.get_running_loop().run_in_executor(None, release.wait)
        return "late result"

    with pytest.raises(TimeoutError):
        run_async(coro, timeout=0.01, on_orphan=on_orphan)

    release.set()
    assert delivered.wait(5)
    assert orphaned == ["late result"]


def test_run_async_on_orphan_skips_late_failure() -> None:
    """A late failure after the timeout is not handed to on_orphan."""
    orphaned: list[Any] = []
    failed = threading.Event()
    release = threading.Event()

    async def coro() -> str:
        # Block until the test has observed the timeout, so the failure is
        # guaranteed to arrive late.
        await asyncio.get_running_loop().run_in_executor(None, release.wait)
        failed.set()
        raise ValueError("late failure")

    with pytest.raises(TimeoutError):
        run_async(coro, timeout=0.01, on_orphan=orphaned.append)

    release.set()
    assert failed.wait(5)
    # Give the cleanup thread a moment to observe the failed runner.
    time.sleep(0.05)
    assert not orphaned
