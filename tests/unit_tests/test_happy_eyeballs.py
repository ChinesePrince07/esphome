"""Tests for the Happy Eyeballs urllib3 shim."""

from __future__ import annotations

import asyncio
from collections.abc import Generator
import socket
from typing import Any
from unittest.mock import patch

import pytest

from esphome.happy_eyeballs import _make_create_connection, ensure_happy_eyeballs


def _addr_info(host: str, port: int) -> tuple[Any, ...]:
    """Build a getaddrinfo-style result tuple for an IPv4 address."""
    return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (host, port))


@pytest.fixture
def create_connection() -> Any:
    """A freshly built Happy Eyeballs create_connection replacement."""
    return _make_create_connection()


@pytest.fixture
def listener() -> Generator[tuple[str, int]]:
    """A listening TCP socket on localhost; yields its address."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(5)
    yield server.getsockname()
    server.close()


def test_ensure_happy_eyeballs_patches_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The shim replaces urllib3's create_connection exactly once."""
    import urllib3.util.connection

    def stock(*args: Any, **kwargs: Any) -> None:
        pass

    monkeypatch.setattr(urllib3.util.connection, "create_connection", stock)

    ensure_happy_eyeballs()
    patched = urllib3.util.connection.create_connection
    assert patched is not stock
    assert patched._esphome_patched

    ensure_happy_eyeballs()
    assert urllib3.util.connection.create_connection is patched


def test_connects_and_restores_socket_state(
    create_connection: Any, listener: tuple[str, int]
) -> None:
    """The winning socket comes back blocking, with timeout and options set."""
    addr_infos = [_addr_info(*listener), _addr_info(*listener)]

    with patch("socket.getaddrinfo", return_value=addr_infos):
        sock = create_connection(
            ("example.com", listener[1]),
            timeout=5,
            socket_options=[(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)],
        )

    try:
        assert sock.getpeername() == listener
        assert sock.gettimeout() == 5
        assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY) != 0
    finally:
        sock.close()


def test_single_address_connects(
    create_connection: Any, listener: tuple[str, int]
) -> None:
    """A host resolving to one address connects through the same path."""
    with patch("socket.getaddrinfo", return_value=[_addr_info(*listener)]):
        sock = create_connection(("example.com", listener[1]), timeout=5)

    try:
        assert sock.getpeername() == listener
    finally:
        sock.close()


def test_falls_back_to_working_address(
    create_connection: Any, listener: tuple[str, int]
) -> None:
    """An unreachable first address does not block the working one."""
    # 192.0.2.1 (TEST-NET-1) blackholes or fails fast depending on the
    # network; either way the second address must win well within the
    # timeout instead of waiting out the first.
    addr_infos = [_addr_info("192.0.2.1", 9), _addr_info(*listener)]

    with patch("socket.getaddrinfo", return_value=addr_infos):
        sock = create_connection(("example.com", listener[1]), timeout=10)

    try:
        assert sock.getpeername() == listener
    finally:
        sock.close()


def test_bracketed_ipv6_host_is_stripped(
    create_connection: Any, listener: tuple[str, int]
) -> None:
    """A bracketed IPv6 literal is unbracketed before resolution."""
    addr_infos = [_addr_info(*listener), _addr_info(*listener)]

    with patch("socket.getaddrinfo", return_value=addr_infos) as mock_gai:
        sock = create_connection(("[::1]", listener[1]), timeout=5)

    try:
        assert mock_gai.call_args[0][0] == "::1"
        assert sock.getpeername() == listener
    finally:
        sock.close()


def test_source_address_is_bound(
    create_connection: Any, listener: tuple[str, int]
) -> None:
    """The socket binds to the requested source address before connecting."""
    addr_infos = [_addr_info(*listener), _addr_info(*listener)]

    with patch("socket.getaddrinfo", return_value=addr_infos):
        sock = create_connection(
            ("example.com", listener[1]),
            timeout=5,
            source_address=("127.0.0.1", 0),
        )

    try:
        assert sock.getsockname()[0] == "127.0.0.1"
    finally:
        sock.close()


def test_socket_factory_failure_closes_socket(
    create_connection: Any, listener: tuple[str, int]
) -> None:
    """A bad socket option fails the connect instead of leaking sockets."""
    addr_infos = [_addr_info(*listener), _addr_info(*listener)]

    with (
        patch("socket.getaddrinfo", return_value=addr_infos),
        pytest.raises(OSError),
    ):
        create_connection(
            ("example.com", listener[1]),
            timeout=5,
            socket_options=[(999999, 999999, 1)],
        )


def test_default_timeout_yields_blocking_socket(
    create_connection: Any, listener: tuple[str, int]
) -> None:
    """Without an explicit timeout the socket follows the global default."""
    addr_infos = [_addr_info(*listener), _addr_info(*listener)]

    with patch("socket.getaddrinfo", return_value=addr_infos):
        sock = create_connection(("example.com", listener[1]))

    try:
        assert sock.gettimeout() is socket.getdefaulttimeout()
    finally:
        sock.close()


def test_connect_timeout_raises() -> None:
    """A connect that never completes raises within the timeout."""

    async def never(*args: Any, **kwargs: Any) -> None:
        await asyncio.sleep(60)

    addr_infos = [_addr_info("192.0.2.1", 9), _addr_info("192.0.2.2", 9)]

    # Patch before building the closure; it binds start_connection at
    # creation time.
    with patch("aiohappyeyeballs.start_connection", new=never):
        create_connection = _make_create_connection()
        with (
            patch("socket.getaddrinfo", return_value=addr_infos),
            pytest.raises(TimeoutError),
        ):
            create_connection(("example.com", 80), timeout=0.1)


def test_invalid_host_raises_location_parse_error(create_connection: Any) -> None:
    """Hostnames urllib3 would reject are still rejected."""
    from urllib3.exceptions import LocationParseError

    with pytest.raises(LocationParseError):
        create_connection(("a" * 300, 80))
