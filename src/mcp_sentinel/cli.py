"""CLI entrypoint for MCP Sentinel.

All log output goes to stderr — stdout is reserved for the MCP protocol stream.
"""

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Any

import structlog

from mcp_sentinel.config import load_config
from mcp_sentinel.interceptor import run_pass_through
from mcp_sentinel.policy_engine import Policy, load_policy
from mcp_sentinel.provenance import ProvenanceTracker
from mcp_sentinel.transport import client_stdio_transport, server_stdio_transport

log = structlog.get_logger()


def _setup_logging() -> None:
    """Configure structlog to write JSON to stderr.

    Stdout must stay clean for the MCP protocol; any log line there would
    corrupt the JSON-RPC stream seen by the client.
    """
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.stdlib.add_log_level,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
    )


def main() -> None:
    """Entry point for the mcp-sentinel command."""
    _setup_logging()

    parser = argparse.ArgumentParser(
        prog="mcp-sentinel",
        description="Security proxy that detects toxic flows between MCP servers.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    run_cmd = subparsers.add_parser("run", help="Start the proxy.")
    run_cmd.add_argument(
        "--config",
        type=Path,
        default=Path("sentinel.toml"),
        metavar="PATH",
        help="Path to sentinel.toml (default: ./sentinel.toml)",
    )
    run_cmd.add_argument(
        "--policy",
        type=Path,
        metavar="PATH",
        help="Path to policy.yaml",
    )

    args = parser.parse_args()

    if args.command == "run":
        asyncio.run(_run(args.config, policy_override=args.policy))


async def _run(
    config_path: Path,
    _stdin: Any = None,   # injected in tests; None = real process stdin
    _stdout: Any = None,  # injected in tests; None = real process stdout
    policy_override: Path | None = None,
) -> None:
    """Load config, open transports, run the interceptor."""
    config = load_config(config_path)

    # Note: Phase 4 plan requires multiple servers, but CLI currently says Phase 1 exactly one.
    # We'll allow multiple servers for Phase 4 as per plan.
    if len(config.servers) == 0:
        log.error(
            "sentinel.config_error",
            message="No upstream servers configured",
        )
        sys.exit(1)

    server_cfgs = config.servers
    log.info("sentinel.starting", servers=[s.name for s in server_cfgs])

    tracker = ProvenanceTracker(
        min_match_length=config.sentinel.provenance_min_match_length
    )

    policy_path = policy_override or Path("policies/default.yaml")
    policy = None
    if policy_path.exists():
        try:
            policy = load_policy(policy_path)
            log.info("sentinel.policy_loaded", path=str(policy_path))
        except Exception:
            log.exception("sentinel.policy_load_failed", path=str(policy_path))
    else:
        log.warning("sentinel.policy_not_found", path=str(policy_path))

    # Phase 4 requires multi-server transport. 
    # Current trasport only supports ONE server in CLI but Phase 1 ADR mentioned multi-server later.
    # I need to check if multi-server transport is already implemented in transport.py or interceptor.py

    async with (
        client_stdio_transport(stdin=_stdin, stdout=_stdout) as (client_read, client_write),
        server_stdio_transport(server_cfgs[0]) as (server_read, server_write),
    ):
        log.info("sentinel.running", server=server_cfgs[0].name)
        await run_pass_through(
            client_read,
            client_write,
            server_read,
            server_write,
            tracker,
            server_cfgs[0].name,
            policy,
            config.sentinel.audit_log,
        )

    log.info("sentinel.stopped")
