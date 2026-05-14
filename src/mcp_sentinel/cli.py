"""CLI entrypoint for MCP Sentinel.

All log output goes to stderr — stdout is reserved for the MCP protocol stream.

Commands:
    run      Start the proxy (default)
    logs     View the audit log
    test     Test a policy rule against a string
    init     Generate a starter sentinel.toml
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import structlog

from mcp_sentinel.config import Config, SentinelConfig, load_config
from mcp_sentinel.interceptor import run_pass_through
from mcp_sentinel.policy_engine import Decision, Policy, Rule, evaluate, load_policy
from mcp_sentinel.provenance import ProvenanceTracker, ProvenanceRecord
from mcp_sentinel.transport import client_stdio_transport, server_stdio_transport

log = structlog.get_logger()


def _setup_logging(verbose: bool = False) -> None:
    """Configure structlog to write JSON to stderr.

    Stdout must stay clean for the MCP protocol; any log line there would
    corrupt the JSON-RPC stream seen by the client.
    """
    if verbose:
        # Human-readable for dev: "timestamp [level] event key=value ..."
        structlog.configure(
            processors=[
                structlog.processors.TimeStamper(fmt="%H:%M:%S"),
                structlog.stdlib.add_log_level,
                structlog.dev.ConsoleRenderer(),
            ],
            logger_factory=structlog.PrintLoggerFactory(file=sys.stderr),
        )
    else:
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
    parser = argparse.ArgumentParser(
        prog="mcp-sentinel",
        description="Security proxy that detects toxic flows between MCP servers.",
    )
    subparsers = parser.add_subparsers(dest="command")

    # ── run ──────────────────────────────────────────────────────────────
    run_cmd = subparsers.add_parser("run", help="Start the proxy.")
    run_cmd.add_argument(
        "--config", type=Path, default=Path("sentinel.toml"), metavar="PATH",
        help="Path to sentinel.toml (default: ./sentinel.toml)",
    )
    run_cmd.add_argument(
        "--policy", type=Path, metavar="PATH",
        help="Path to policy.yaml (overrides policies/default.yaml)",
    )
    run_cmd.add_argument(
        "-v", "--verbose", action="store_true",
        help="Human-readable logs instead of JSON",
    )
    run_cmd.add_argument(
        "--sensitivity", type=int, metavar="N",
        help="Override provenance_min_match_length (lower = more sensitive)",
    )

    # ── logs ─────────────────────────────────────────────────────────────
    logs_cmd = subparsers.add_parser("logs", help="View the audit log.")
    logs_cmd.add_argument(
        "--config", type=Path, default=Path("sentinel.toml"), metavar="PATH",
        help="Path to sentinel.toml (to find audit log path)",
    )
    logs_cmd.add_argument(
        "--file", type=Path, metavar="PATH",
        help="Path to audit.jsonl directly (overrides config)",
    )
    logs_cmd.add_argument(
        "-n", type=int, default=20, metavar="N",
        help="Show last N entries (default: 20)",
    )
    logs_cmd.add_argument(
        "--denied", action="store_true",
        help="Show only DENIED entries",
    )

    # ── test ─────────────────────────────────────────────────────────────
    test_cmd = subparsers.add_parser("test", help="Test a policy against a string.")
    test_cmd.add_argument(
        "text", type=str,
        help="Text to check against the policy",
    )
    test_cmd.add_argument(
        "--policy", type=Path, required=True, metavar="PATH",
        help="Policy file to test against",
    )
    test_cmd.add_argument(
        "--sink", type=str, default="slack.send_message",
        help="Target server.tool (default: slack.send_message)",
    )
    test_cmd.add_argument(
        "--source", type=str, default="gmail",
        help="Simulated source server name (default: gmail)",
    )
    test_cmd.add_argument(
        "--sensitivity", type=int, default=30, metavar="N",
        help="Min match length (default: 30)",
    )

    # ── init ─────────────────────────────────────────────────────────────
    init_cmd = subparsers.add_parser("init", help="Generate a starter sentinel.toml.")
    init_cmd.add_argument(
        "--output", type=Path, default=Path("sentinel.toml"), metavar="PATH",
        help="Output path (default: ./sentinel.toml)",
    )
    init_cmd.add_argument(
        "--sensitivity", type=int, default=30, metavar="N",
        help="Default min_match_length (default: 30)",
    )

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    if args.command == "run":
        _setup_logging(verbose=getattr(args, "verbose", False))
        asyncio.run(_run(args.config, policy_override=args.policy,
                         sensitivity=getattr(args, "sensitivity", None)))
    elif args.command == "logs":
        _cmd_logs(args)
    elif args.command == "test":
        _cmd_test(args)
    elif args.command == "init":
        _cmd_init(args)
    else:
        parser.print_help()
        sys.exit(1)


# ── run ──────────────────────────────────────────────────────────────────────

async def _run(
    config_path: Path,
    _stdin: Any = None,
    _stdout: Any = None,
    policy_override: Path | None = None,
    sensitivity: int | None = None,
) -> None:
    """Load config, open transports, run the interceptor."""
    config = load_config(config_path)

    if sensitivity is not None:
        config.sentinel.provenance_min_match_length = sensitivity
        log.info("sentinel.sensitivity_override", min_match_length=sensitivity)

    if len(config.servers) == 0:
        log.error("sentinel.config_error", message="No upstream servers configured")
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

    async with (
        client_stdio_transport(stdin=_stdin, stdout=_stdout) as (client_read, client_write),
        server_stdio_transport(server_cfgs[0]) as (server_read, server_write),
    ):
        log.info("sentinel.running", server=server_cfgs[0].name)
        await run_pass_through(
            client_read, client_write, server_read, server_write,
            tracker, server_cfgs[0].name, policy, config.sentinel.audit_log,
        )

    log.info("sentinel.stopped")


# ── logs ─────────────────────────────────────────────────────────────────────

def _cmd_logs(args) -> None:
    """Print the audit log in a readable format."""
    log_path = args.file
    if log_path is None:
        config = load_config(args.config)
        log_path = config.sentinel.audit_log

    if not log_path.exists():
        print(f"Audit log not found: {log_path}")
        sys.exit(1)

    lines = log_path.read_text().strip().splitlines()
    entries = [json.loads(line) for line in lines if line.strip()]

    if args.denied:
        entries = [e for e in entries if e.get("decision") == "deny"]

    entries = entries[-args.n:]

    if not entries:
        print("(no matching entries)")
        return

    # Column widths
    ts_w = 19
    dec_w = 8
    rule_w = max(max(len(str(e.get("rule", "-") or "-")) for e in entries), 4)
    sink_w = max(max(len(str(e.get("sink", ""))) for e in entries), 4)

    header = f"{'TIMESTAMP':<{ts_w}} {'DECISION':<{dec_w}} {'RULE':<{rule_w}} SINK"
    print(header)
    print("-" * len(header))

    for e in entries:
        ts = e.get("timestamp", "")[:19].replace("T", " ")
        dec = e.get("decision", "?")
        rule = e.get("rule") or "-"
        sink = e.get("sink", "")
        marker = "❌" if dec == "deny" else "✓ " if dec == "allow" else "📝"
        print(f"{ts:<{ts_w}} {marker} {dec:<{dec_w-2}} {rule:<{rule_w}} {sink}")

    print(f"\nShowing {len(entries)} of {len(lines)} entries from {log_path}")


# ── test ─────────────────────────────────────────────────────────────────────

def _cmd_test(args) -> None:
    """Test a policy against a simulated attack string."""
    policy = load_policy(args.policy)
    tracker = ProvenanceTracker(min_match_length=args.sensitivity)

    # Pre-populate tracker with simulated source data
    tracker.record(ProvenanceRecord(
        source_server=args.source,
        tool_name="read_data",
        timestamp=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
        call_id="test-1",
        content=args.text,
    ))

    # Build sink string
    sink = args.sink

    # Query tracker with the text
    records = tracker.query(args.text)
    sources = {r.source_server for r in records}
    decision, rule_name = evaluate(policy, sink, sources)

    print(f"Policy:     {args.policy}")
    print(f"Sensitivity: {args.sensitivity} chars")
    print(f"Source:      {args.source} ({'found' if args.source in sources else 'not found'} in tracked data)")
    print(f"Sink:        {sink}")
    print(f"Text:        \"{args.text[:80]}{'...' if len(args.text) > 80 else ''}\"")
    print()

    for r in policy.rules:
        match_source = r.source == "*" or r.source == args.source
        source_in_set = args.source in sources if r.source != "*" else bool(sources)
        match_sink = __import__("fnmatch").fnmatch(sink, r.sink)
        marker = "→" if (match_source and source_in_set and match_sink) else " "
        print(f"  {marker} [{r.action.value:>8}] {r.name:30s}  source={r.source:15s} sink={r.sink}")

    print()
    if decision == Decision.DENY:
        print(f"RESULT: ❌ DENIED by rule '{rule_name}'")
    elif decision == Decision.LOG_ONLY:
        print(f"RESULT: 📝 LOG_ONLY by rule '{rule_name}'")
    else:
        print(f"RESULT: ✓ ALLOWED (default action: {policy.default.value})")


# ── init ─────────────────────────────────────────────────────────────────────

INIT_TEMPLATE = """# MCP Sentinel configuration
# See docs/architecture.md for full reference

[sentinel]
# Where to write the audit log (append-only JSONL)
audit_log = "./audit.jsonl"

# Minimum substring length for provenance matching.
# Lower = more sensitive (catches shorter leaks, more false positives).
# Higher = less sensitive (only catches verbatim chunks).
# Default is 30. Try 10-15 for stricter policies.
provenance_min_match_length = {sensitivity}

# Define upstream MCP servers to proxy.
# Sentinel sits between the AI agent and these servers.
[[servers]]
name = "filesystem"
command = ["npx", "-y", "@modelcontextprotocol/server-filesystem", "/path/to/allowed/dir"]

# Add more servers as needed:
# [[servers]]
# name = "github"
# command = ["npx", "-y", "@modelcontextprotocol/server-github"]
"""


def _cmd_init(args) -> None:
    """Generate a starter sentinel.toml."""
    if args.output.exists():
        print(f"File already exists: {args.output}")
        print("Delete it first or use --output to specify a different path.")
        sys.exit(1)

    content = INIT_TEMPLATE.format(sensitivity=args.sensitivity)
    args.output.write_text(content)
    print(f"Created {args.output}")
    print()
    print("Next steps:")
    print(f"  1. Edit {args.output} — set your upstream MCP server commands")
    print(f"  2. Create policies/default.yaml — define your security rules")
    print(f"  3. Run: mcp-sentinel run --config {args.output}")
    print(f"  4. Point your AI agent at: mcp-sentinel run --config {args.output}")
