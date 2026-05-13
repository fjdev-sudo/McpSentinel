#!/usr/bin/env python3
"""Smoke test for Phase 1 pass-through proxy.

Runs without Claude Desktop, Node.js, or any real MCP server.
Spawns a mock upstream server (pure Python), wires the sentinel in front of it,
exchanges a real MCP initialize + tools/list sequence, and prints the traffic.

Usage:
    .venv/bin/python scripts/smoke.py
"""

import asyncio
import json
import sys
import textwrap
import tempfile
from pathlib import Path

# ── colours ───────────────────────────────────────────────────────────────────

RESET = "\033[0m"
BOLD = "\033[1m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
DIM = "\033[2m"


def _fmt(direction: str, data: dict) -> str:
    colour = CYAN if "→ sentinel" in direction else GREEN
    method = data.get("method") or ("response id=" + str(data.get("id", "?")))
    return f"{colour}{BOLD}{direction}{RESET}  {method}\n{DIM}{json.dumps(data, indent=2)}{RESET}"


# ── mock MCP server ────────────────────────────────────────────────────────────

MOCK_SERVER_SOURCE = textwrap.dedent("""\
    \"\"\"Minimal MCP server stub — responds to initialize and tools/list.\"\"\"
    import json, sys

    def send(msg: dict) -> None:
        sys.stdout.write(json.dumps(msg) + "\\n")
        sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        method = req.get("method", "")

        if method == "initialize":
            send({
                "jsonrpc": "2.0",
                "id": req["id"],
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "mock-server", "version": "0.1.0"},
                },
            })

        elif method == "notifications/initialized":
            pass  # no response for notifications

        elif method == "tools/list":
            send({
                "jsonrpc": "2.0",
                "id": req["id"],
                "result": {
                    "tools": [
                        {
                            "name": "echo",
                            "description": "Echoes the input back.",
                            "inputSchema": {
                                "type": "object",
                                "properties": {"text": {"type": "string"}},
                                "required": ["text"],
                            },
                        }
                    ]
                },
            })

        elif method == "tools/call":
            args = req.get("params", {}).get("arguments", {})
            send({
                "jsonrpc": "2.0",
                "id": req["id"],
                "result": {
                    "content": [{"type": "text", "text": args.get("text", "")}]
                },
            })
""")


# ── smoke test ─────────────────────────────────────────────────────────────────

MESSAGES = [
    {
        "jsonrpc": "2.0",
        "method": "initialize",
        "id": 1,
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "smoke-test", "version": "0.1.0"},
        },
    },
    # notifications have no response — send but don't wait
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "method": "tools/list", "id": 2, "params": {}},
    {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "id": 3,
        "params": {"name": "echo", "arguments": {"text": "hello from smoke test"}},
    },
]

# IDs we expect a response for (notifications have no id)
RESPONSE_IDS = {msg["id"] for msg in MESSAGES if "id" in msg}


async def run() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        # Write mock server script
        server_script = Path(tmp) / "mock_server.py"
        server_script.write_text(MOCK_SERVER_SOURCE)

        # Write sentinel.toml
        config_path = Path(tmp) / "sentinel.toml"
        config_path.write_text(
            f"""
[sentinel]
provenance_min_match_length = 30

[[servers]]
name = "mock"
command = ["{sys.executable}", "{server_script}"]
"""
        )

        sentinel_bin = Path(__file__).parent.parent / ".venv" / "bin" / "mcp-sentinel"

        print(f"\n{BOLD}Starting sentinel → mock server{RESET}\n")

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

        async def read_responses() -> None:
            """Read lines from sentinel stdout until we have all expected responses."""
            while len(responses) < len(RESPONSE_IDS):
                line = await asyncio.wait_for(proc.stdout.readline(), timeout=5)
                if not line:
                    break
                msg = json.loads(line)
                rid = msg.get("id")
                if rid is not None:
                    responses[rid] = msg

        # Send messages and collect responses concurrently
        async def send_messages() -> None:
            for msg in MESSAGES:
                label = "client → sentinel"
                print(_fmt(label, msg))
                print()
                proc.stdin.write((json.dumps(msg) + "\n").encode())
                await proc.stdin.drain()
                await asyncio.sleep(0.05)  # brief pause for readability

        await asyncio.gather(send_messages(), read_responses())

        # Print responses in order
        for rid in sorted(RESPONSE_IDS):
            if rid in responses:
                print(_fmt("sentinel → client", responses[rid]))
                print()

        # Shut down
        proc.stdin.close()
        try:
            stderr_bytes = await asyncio.wait_for(proc.stderr.read(), timeout=3)
        except TimeoutError:
            stderr_bytes = b""
        await asyncio.wait_for(proc.wait(), timeout=3)

        # Print sentinel logs
        if stderr_bytes:
            print(f"{BOLD}{YELLOW}Sentinel logs (stderr):{RESET}")
            for line in stderr_bytes.decode().strip().splitlines():
                if line.strip():
                    try:
                        entry = json.loads(line)
                        print(f"  {DIM}{entry.get('timestamp','')} [{entry.get('level','')}] {entry.get('event','')}{RESET}")
                    except json.JSONDecodeError:
                        print(f"  {DIM}{line}{RESET}")

        print(f"\n{BOLD}{GREEN}✓ Smoke test complete{RESET}\n")


if __name__ == "__main__":
    asyncio.run(run())
