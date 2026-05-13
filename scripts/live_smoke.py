#!/usr/bin/env python3
"""Live smoke test: sentinel proxying the real filesystem MCP server.

Sends actual MCP messages — list_directory and read_file — through the
sentinel and prints everything that flows in both directions.
Sentinel logs stream to the terminal in real-time as each message passes.

Usage:
    .venv/bin/python scripts/live_smoke.py
"""

import asyncio
import json
import tempfile
from pathlib import Path

RESET = "\033[0m"
BOLD = "\033[1m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
DIM = "\033[2m"
RED = "\033[31m"

ALLOWED_DIR = str(Path.home() / "Desktop")


def _fmt_traffic(direction: str, data: dict) -> str:
    colour = CYAN if "→ sentinel" in direction else GREEN
    if "method" in data:
        label = data["method"]
    elif "result" in data:
        label = f"result  (id={data.get('id', '?')})"
    elif "error" in data:
        label = f"ERROR   (id={data.get('id', '?')})"
    else:
        label = str(data)
    body = json.dumps(data, indent=2)
    return f"{colour}{BOLD}{direction}{RESET}  {label}\n{DIM}{body}{RESET}"


def _fmt_log(raw: str) -> str:
    """Format one sentinel log line for inline display."""
    raw = raw.strip()
    if not raw:
        return ""
    try:
        e = json.loads(raw)
        lvl = e.get("level", "?")
        evt = e.get("event", raw)
        ts = e.get("timestamp", "")[:19].replace("T", " ")
        extra = {k: v for k, v in e.items() if k not in ("level", "event", "timestamp")}
        extra_str = ("  " + json.dumps(extra)) if extra else ""
        lvl_colour = YELLOW if lvl in ("warning", "error") else ""
        return f"{lvl_colour}{DIM}  log  {ts} [{lvl:5}] {evt}{extra_str}{RESET}"
    except json.JSONDecodeError:
        return f"{DIM}  log  {raw}{RESET}"


MESSAGES = [
    {
        "jsonrpc": "2.0",
        "method": "initialize",
        "id": 1,
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "live-smoke-test", "version": "0.1.0"},
        },
    },
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "method": "tools/list", "id": 2, "params": {}},
    {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "id": 3,
        "params": {"name": "list_directory", "arguments": {"path": ALLOWED_DIR}},
    },
]

RESPONSE_IDS = {msg["id"] for msg in MESSAGES if "id" in msg}


async def run() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        config_path = Path(tmp) / "sentinel.toml"
        config_path.write_text(
            f"""
[sentinel]
provenance_min_match_length = 30

[[servers]]
name = "filesystem"
command = ["npx", "-y", "@modelcontextprotocol/server-filesystem", "{ALLOWED_DIR}"]
"""
        )

        sentinel_bin = Path(__file__).parent.parent / ".venv" / "bin" / "mcp-sentinel"

        print(f"\n{BOLD}Live test: sentinel → filesystem MCP → {ALLOWED_DIR}{RESET}")
        print(f"{DIM}Sentinel logs stream inline as they happen.{RESET}\n")

        proc = await asyncio.create_subprocess_exec(
            str(sentinel_bin),
            "run",
            "--config",
            str(config_path),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        assert proc.stdin and proc.stdout and proc.stderr

        responses: dict[int, dict] = {}
        response_order: list[int] = []
        log_done = asyncio.Event()

        # ── live log streamer ──────────────────────────────────────────────
        async def stream_logs() -> None:
            """Read sentinel stderr line-by-line and print immediately."""
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
                formatted = _fmt_log(line.decode())
                if formatted:
                    print(formatted, flush=True)
            log_done.set()

        # ── response collector ─────────────────────────────────────────────
        async def collect_responses() -> None:
            while len(responses) < len(RESPONSE_IDS):
                try:
                    line = await asyncio.wait_for(proc.stdout.readline(), timeout=15)
                except TimeoutError:
                    print(f"{RED}Timed out waiting for response{RESET}")
                    break
                if not line:
                    break
                try:
                    msg = json.loads(line)
                    rid = msg.get("id")
                    if rid is not None and rid not in responses:
                        responses[rid] = msg
                        response_order.append(rid)
                        # Print response immediately as it arrives
                        print()
                        print(_fmt_traffic("sentinel → you", msg))
                        print()
                except json.JSONDecodeError:
                    pass

        # ── message sender ─────────────────────────────────────────────────
        async def send_messages() -> None:
            for msg in MESSAGES:
                print(_fmt_traffic("you → sentinel", msg))
                print()
                proc.stdin.write((json.dumps(msg) + "\n").encode())
                await proc.stdin.drain()
                await asyncio.sleep(0.3 if "id" in msg else 0.05)

        # Run all three concurrently
        await asyncio.gather(stream_logs(), send_messages(), collect_responses())

        # Shutdown
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), timeout=5)
        except TimeoutError:
            proc.kill()
        await asyncio.wait_for(log_done.wait(), timeout=3)

        print(f"\n{BOLD}{GREEN}✓ Done{RESET}\n")


if __name__ == "__main__":
    asyncio.run(run())
