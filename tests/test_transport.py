"""Tests for the client-facing stdio transport."""

import json

import anyio
import pytest
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCRequest

from mcp_sentinel.transport import InboundStream, OutboundStream, client_stdio_transport


class _MockStdin:
    """Async iterable of string lines, simulating stdin."""

    def __init__(self, *lines: str) -> None:
        self._lines = list(lines)
        self._pos = 0

    def __aiter__(self) -> "_MockStdin":
        return self

    async def __anext__(self) -> str:
        if self._pos >= len(self._lines):
            raise StopAsyncIteration
        line = self._lines[self._pos]
        self._pos += 1
        return line


class _MockStdout:
    """Captures writes from the transport's stdout writer."""

    def __init__(self) -> None:
        self.lines: list[str] = []

    async def write(self, data: str) -> None:
        self.lines.append(data)

    async def flush(self) -> None:
        pass


def _jsonrpc_request(method: str, id: int, params: dict | None = None) -> str:
    msg: dict = {"jsonrpc": "2.0", "method": method, "id": id}
    if params is not None:
        msg["params"] = params
    return json.dumps(msg) + "\n"


async def test_valid_message_arrives_on_read_stream() -> None:
    stdin = _MockStdin(_jsonrpc_request("initialize", 1, {}))
    stdout = _MockStdout()

    async with client_stdio_transport(stdin=stdin, stdout=stdout) as (
        read_stream,
        _write_stream,
    ):
        msg = await read_stream.receive()

    assert isinstance(msg, SessionMessage)
    inner = msg.message.root
    assert isinstance(inner, JSONRPCRequest)
    assert inner.method == "initialize"
    assert inner.id == 1


async def test_multiple_messages_arrive_in_order() -> None:
    lines = [_jsonrpc_request("ping", i) for i in range(3)]
    stdin = _MockStdin(*lines)
    stdout = _MockStdout()

    received: list[SessionMessage] = []
    async with client_stdio_transport(stdin=stdin, stdout=stdout) as (
        read_stream,
        _write_stream,
    ):
        for _ in range(3):
            msg = await read_stream.receive()
            assert isinstance(msg, SessionMessage)
            received.append(msg)

    methods = [m.message.root.method for m in received]  # type: ignore[union-attr]
    assert methods == ["ping", "ping", "ping"]
    ids = [m.message.root.id for m in received]  # type: ignore[union-attr]
    assert ids == [0, 1, 2]


async def test_parse_error_arrives_as_exception() -> None:
    stdin = _MockStdin("not valid json\n")
    stdout = _MockStdout()

    async with client_stdio_transport(stdin=stdin, stdout=stdout) as (
        read_stream,
        _write_stream,
    ):
        item = await read_stream.receive()

    assert isinstance(item, Exception)


async def test_write_stream_sends_to_stdout() -> None:
    from mcp.types import JSONRPCResponse

    stdin = _MockStdin()  # empty — exits immediately
    stdout = _MockStdout()

    response = JSONRPCResponse(jsonrpc="2.0", id=1, result={"protocolVersion": "2024-11-05"})
    from mcp.types import JSONRPCMessage as MCPMessage

    session_msg = SessionMessage(message=MCPMessage(response))

    async with client_stdio_transport(stdin=stdin, stdout=stdout) as (
        _read_stream,
        write_stream,
    ):
        await write_stream.send(session_msg)
        # Give the stdout_writer task a moment to flush
        await anyio.sleep(0)

    assert len(stdout.lines) == 1
    written = json.loads(stdout.lines[0])
    assert written["id"] == 1
    assert "result" in written
