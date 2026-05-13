"""Tests for the server-side stdio transport (upstream subprocess connections)."""

import json
import sys
import textwrap
from pathlib import Path

import pytest
from mcp.shared.message import SessionMessage
from mcp.types import JSONRPCNotification, JSONRPCResponse

from mcp_sentinel.config import ServerConfig
from mcp_sentinel.transport import server_stdio_transport


def _write_script(tmp_path: Path, source: str) -> ServerConfig:
    """Write a Python script to tmp_path and return a ServerConfig for it."""
    script = tmp_path / "mock_server.py"
    script.write_text(textwrap.dedent(source))
    return ServerConfig(name="test", command=[sys.executable, str(script)])


async def test_receives_notification_from_subprocess(tmp_path: Path) -> None:
    """Message written by subprocess arrives on read_stream."""
    server = _write_script(
        tmp_path,
        """
        import json, sys
        msg = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        sys.stdout.write(json.dumps(msg) + "\\n")
        sys.stdout.flush()
        """,
    )

    async with server_stdio_transport(server) as (read_stream, _write_stream):
        item = await read_stream.receive()

    assert isinstance(item, SessionMessage)
    assert isinstance(item.message.root, JSONRPCNotification)
    assert item.message.root.method == "notifications/initialized"


async def test_sends_request_to_subprocess(tmp_path: Path) -> None:
    """Message sent via write_stream reaches the subprocess stdin and it echoes a response."""
    from mcp.types import JSONRPCMessage as MCPMessage, JSONRPCRequest

    server = _write_script(
        tmp_path,
        """
        import json, sys
        line = sys.stdin.readline()
        req = json.loads(line)
        resp = {"jsonrpc": "2.0", "id": req["id"], "result": {"echo": True}}
        sys.stdout.write(json.dumps(resp) + "\\n")
        sys.stdout.flush()
        """,
    )

    request = JSONRPCRequest(jsonrpc="2.0", method="ping", id=42)
    outgoing = SessionMessage(message=MCPMessage(request))

    async with server_stdio_transport(server) as (read_stream, write_stream):
        await write_stream.send(outgoing)
        item = await read_stream.receive()

    assert isinstance(item, SessionMessage)
    assert isinstance(item.message.root, JSONRPCResponse)
    assert item.message.root.id == 42
    assert item.message.root.result == {"echo": True}


async def test_subprocess_exit_closes_read_stream(tmp_path: Path) -> None:
    """When the subprocess exits without sending anything, read_stream raises EndOfStream."""
    import anyio

    server = _write_script(
        tmp_path,
        """
        # exits immediately without writing anything
        """,
    )

    async with server_stdio_transport(server) as (read_stream, _write_stream):
        with pytest.raises(anyio.EndOfStream):
            await read_stream.receive()


async def test_invalid_server_command_raises() -> None:
    """Non-existent command raises an error at transport open time."""
    server = ServerConfig(name="bad", command=["nonexistent-command-xyz"])

    with pytest.raises(Exception):
        async with server_stdio_transport(server):
            pass  # pragma: no cover
