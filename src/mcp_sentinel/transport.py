"""Stdio transports for MCP Sentinel.

Thin wrappers around the MCP SDK's stdio_server / stdio_client that add
structured logging. anyio is a transitive dependency of mcp; we use it here
for stream type aliases and as the async runtime underneath the SDK.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any

import structlog

# anyio is a transitive dependency of mcp; used for stream types
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.stdio import stdio_server
from mcp.shared.message import SessionMessage

from mcp_sentinel.config import ServerConfig

log = structlog.get_logger()

# Typed aliases for the streams the interceptor will consume
InboundStream = MemoryObjectReceiveStream[SessionMessage | Exception]
OutboundStream = MemoryObjectSendStream[SessionMessage]


@asynccontextmanager
async def client_stdio_transport(
    stdin: Any = None,  # anyio.AsyncFile[str] or duck-compatible; None = real stdin
    stdout: Any = None,  # anyio.AsyncFile[str] or duck-compatible; None = real stdout
) -> AsyncGenerator[tuple[InboundStream, OutboundStream], None]:
    """Open the client-facing stdio transport.

    Yields (read_stream, write_stream). read_stream carries JSONRPCMessages
    (or Exception on parse failure) from the MCP client. write_stream sends
    messages back to the client.

    stdin/stdout are injected only in tests; production uses process stdio.
    """
    kwargs: dict[str, Any] = {}
    if stdin is not None:
        kwargs["stdin"] = stdin
    if stdout is not None:
        kwargs["stdout"] = stdout

    log.info("client_transport.opening")
    async with stdio_server(**kwargs) as (read_stream, write_stream):
        log.info("client_transport.open")
        try:
            yield read_stream, write_stream
        finally:
            # Close the send side so the SDK's stdout_writer task sees EndOfStream
            # and the internal anyio task group can exit cleanly.
            await write_stream.aclose()
            log.info("client_transport.closed")


@asynccontextmanager
async def server_stdio_transport(
    server: ServerConfig,
) -> AsyncGenerator[tuple[InboundStream, OutboundStream], None]:
    """Open a transport to an upstream MCP server by spawning it as a subprocess.

    Yields (read_stream, write_stream). read_stream carries messages from the
    upstream server. write_stream sends messages to it.

    The subprocess is terminated cleanly when the context exits.
    """
    params = StdioServerParameters(
        command=server.command[0],
        args=server.command[1:],
    )
    log.info("server_transport.opening", server=server.name)
    async with stdio_client(params) as (read_stream, write_stream):
        log.info("server_transport.open", server=server.name)
        try:
            yield read_stream, write_stream
        finally:
            log.info("server_transport.closed", server=server.name)
