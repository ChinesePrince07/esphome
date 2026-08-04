"""Tests for the async thread helpers."""

from __future__ import annotations

import asyncio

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
