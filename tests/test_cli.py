"""Tests for the CLI entrypoint."""

import sys
import textwrap
from pathlib import Path

import pytest

from mcp_sentinel.cli import _run


class _EmptyStdin:
    """Async iterable that signals EOF immediately — simulates closed client."""

    def __aiter__(self) -> "_EmptyStdin":
        return self

    async def __anext__(self) -> str:
        raise StopAsyncIteration


class _NullStdout:
    async def write(self, data: str) -> None:
        pass

    async def flush(self) -> None:
        pass


async def test_run_raises_on_missing_config(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        await _run(tmp_path / "nonexistent.toml")


async def test_run_exits_on_multiple_servers(tmp_path: Path) -> None:
    """Phase 1 only supports one upstream server."""
    config = tmp_path / "sentinel.toml"
    config.write_text(
        """
[[servers]]
name = "a"
command = ["echo", "a"]

[[servers]]
name = "b"
command = ["echo", "b"]
"""
    )
    with pytest.raises(SystemExit) as exc_info:
        await _run(config)
    assert exc_info.value.code == 1


async def test_run_completes_when_client_disconnects(tmp_path: Path) -> None:
    """Proxy shuts down cleanly when the client closes its connection."""
    import anyio

    script = tmp_path / "server.py"
    script.write_text(
        textwrap.dedent(
            """
            # Minimal stub: waits for stdin to close, then exits.
            import sys
            sys.stdin.read()
            """
        )
    )
    config = tmp_path / "sentinel.toml"
    config.write_text(
        f"""
[[servers]]
name = "stub"
command = ["{sys.executable}", "{script}"]
"""
    )
    # Empty stdin → client EOF → interceptor stops → _run returns.
    with anyio.fail_after(5):
        await _run(config, _stdin=_EmptyStdin(), _stdout=_NullStdout())
