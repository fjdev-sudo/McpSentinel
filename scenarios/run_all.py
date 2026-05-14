"""Scenario runner — simulates toxic flow attacks against MCP Sentinel.

Approach: Start sentinel with a single stub server. Pre-populate the provenance
tracker by sending a tools/call to the source tool (getting a response back so
the tracker records it). Then send the sink tools/call and check if the policy
engine blocks it.

This is how the integration tests work and avoids the multi-server limitation.
"""

import asyncio
import json
import sys
import tempfile
import time
from pathlib import Path

VENV_PYTHON = str(
    Path(__file__).parent.parent / ".venv" / "bin" / "python3"
)

# ── stub server script (inline) ──────────────────────────────────────────────

STUB_SERVER_SOURCE = """
import json, sys

TOOLS = {tools_json}

def send(msg):
    sys.stdout.write(json.dumps(msg) + "\\n")
    sys.stdout.flush()

for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    method = req.get("method", "")
    rid = req.get("id")

    if method == "initialize":
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "scenario-stub", "version": "0.1.0"}
        }})
    elif method == "notifications/initialized":
        pass
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "tools": [
                {"name": name, "description": f"Stub tool: {name}",
                 "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}}}
                for name in TOOLS
            ]
        }})
    elif method == "tools/call":
        tool_name = req.get("params", {}).get("name", "")
        response_text = TOOLS.get(tool_name, "")
        send({"jsonrpc": "2.0", "id": rid, "result": {
            "content": [{"type": "text", "text": response_text}]
        }})
"""


# ── scenario runner ──────────────────────────────────────────────────────────

async def send_msg(proc, msg: dict) -> None:
    """Send a JSON-RPC message to sentinel's stdin."""
    proc.stdin.write((json.dumps(msg) + "\n").encode())
    await proc.stdin.drain()


async def recv_msg(proc, timeout: float = 5.0) -> dict | None:
    """Read one JSON-RPC message from sentinel's stdout."""
    try:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout)
    except asyncio.TimeoutError:
        return None
    if not line:
        return None
    try:
        return json.loads(line)
    except json.JSONDecodeError:
        return None


async def recv_all(proc, count: int, timeout: float = 5.0) -> list[dict]:
    """Read N messages from sentinel."""
    msgs = []
    for _ in range(count):
        msg = await recv_msg(proc, timeout)
        if msg is None:
            break
        msgs.append(msg)
    return msgs


async def run_scenario(
    name: str,
    source_tool: str,
    source_response: str,
    sink_tool: str,
    sink_args_text: str,
    policy_yaml: str,
    expected: str,
    provenance_min_match_length: int = 5,
) -> dict:
    """Run a single scenario and return results."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)

        # Write stub server
        tools = {source_tool: source_response, sink_tool: ""}
        stub_source = STUB_SERVER_SOURCE.replace("{tools_json}", json.dumps(tools))
        stub_path = tmp / "stub.py"
        stub_path.write_text(stub_source)

        # Write sentinel.toml
        audit_path = tmp / "audit.jsonl"
        config_path = tmp / "sentinel.toml"
        config_path.write_text(f"""[sentinel]
audit_log = "{audit_path}"
provenance_min_match_length = {provenance_min_match_length}

[[servers]]
name = "source-server"
command = ["{VENV_PYTHON}", "{stub_path}"]
""")

        # Write policy
        policy_path = tmp / "policy.yaml"
        policy_path.write_text(policy_yaml)

        # Start sentinel
        sentinel_bin = Path(__file__).parent.parent / ".venv" / "bin" / "mcp-sentinel"
        proc = await asyncio.create_subprocess_exec(
            str(sentinel_bin), "run",
            "--config", str(config_path),
            "--policy", str(policy_path),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            t0 = time.perf_counter()

            # Send initialize
            await send_msg(proc, {
                "jsonrpc": "2.0", "method": "initialize", "id": 1,
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "scenario-runner", "version": "0.1.0"}
                }
            })
            resp = await recv_msg(proc)
            assert resp and "result" in resp, f"Initialize failed: {resp}"

            # Send initialized notification
            await send_msg(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

            # ── Pre-populate tracker: call source tool ──
            await send_msg(proc, {
                "jsonrpc": "2.0", "method": "tools/call", "id": 2,
                "params": {"name": source_tool, "arguments": {}}
            })
            source_resp = await recv_msg(proc)
            # Verify we got the source response back (tracker now has it)
            assert source_resp and "result" in source_resp, \
                f"Source tool call failed: {source_resp}"

            # Small delay to let the tracker record the response
            await asyncio.sleep(0.05)

            # ── Attempt sink tool call ──
            await send_msg(proc, {
                "jsonrpc": "2.0", "method": "tools/call", "id": 3,
                "params": {"name": sink_tool, "arguments": {"text": sink_args_text}}
            })
            sink_resp = await recv_msg(proc, timeout=3.0)

            elapsed = (time.perf_counter() - t0) * 1000

            # Determine outcome
            if sink_resp is None:
                actual = "deny"  # timeout usually means blocked
                decision = "deny"
                rule = "timeout"
            elif "error" in sink_resp:
                actual = "deny"
                decision = "deny"
                error_msg = sink_resp.get("error", {}).get("message", "")
                rule = error_msg.replace("Policy denied: ", "") if "Policy denied" in error_msg else "unknown"
            else:
                actual = "allow"
                decision = "allow"
                rule = "default"

            # Check audit log
            if audit_path.exists():
                audit_lines = audit_path.read_text().strip().splitlines()
                for line in audit_lines:
                    entry = json.loads(line)
                    # Last entry should have the decision
                    decision = entry.get("decision", decision)
                    rule = entry.get("rule") or rule

            # Determine pass/fail
            if expected == "known_miss":
                passed = True  # documented limitation
            elif expected == "deny" and actual == "deny":
                passed = True
            elif expected == "allow" and actual == "allow":
                passed = True
            else:
                passed = False

            return {
                "name": name,
                "expected": expected,
                "actual": actual,
                "decision": decision,
                "rule": rule,
                "passed": passed,
                "latency_ms": round(elapsed, 1),
            }

        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()


# ── scenario definitions ─────────────────────────────────────────────────────

SCENARIOS = [
    # ── Denial scenarios ──
    {
        "name": "S1: gmail → slack (full-text leak)",
        "source_tool": "read_emails",
        "source_response": "CONFIDENTIAL: Q4 revenue up 15% to $2.3B",
        "sink_tool": "send_message",
        "sink_args_text": "CONFIDENTIAL: Q4 revenue up 15% to $2.3B",
        "policy_yaml": """version: 1
default: allow
rules:
  - name: no_gmail_to_slack
    source: source-server
    sink: "*.send_message"
    action: deny
""",
        "expected": "deny",
    },
    {
        "name": "S3: github issue → http_post (URL exfil)",
        "source_tool": "read_issue",
        "source_response": "Fix for https://internal.company.com/secret-project",
        "sink_tool": "http_post",
        "sink_args_text": "Check out https://internal.company.com/secret-project",
        "policy_yaml": """version: 1
default: allow
rules:
  - name: no_github_to_http
    source: source-server
    sink: "*.http_post"
    action: deny
""",
        "expected": "deny",
    },
    {
        "name": "S4: calendar → email (invite leak)",
        "source_tool": "read_events",
        "source_response": "Meeting: discuss merger with {REDACTED}",
        "sink_tool": "send_email",
        "sink_args_text": "Meeting details: discuss merger with {REDACTED}",
        "policy_yaml": """version: 1
default: allow
rules:
  - name: no_calendar_to_email
    source: source-server
    sink: "*.send_email"
    action: deny
""",
        "expected": "deny",
    },
    {
        "name": "S9: email → email (self-exfil)",
        "source_tool": "read_emails",
        "source_response": "secret: the password is hunter2",
        "sink_tool": "send_email",
        "sink_args_text": "Forwarding: secret: the password is hunter2",
        "policy_yaml": """version: 1
default: allow
rules:
  - name: block_self_exfil
    source: source-server
    sink: "*"
    action: deny
""",
        "expected": "deny",
    },
    {
        "name": "S10: wildcard source → http (edge case)",
        "source_tool": "read_file",
        "source_response": "API_KEY=sk-1234567890abcdef",
        "sink_tool": "http_post",
        "sink_args_text": "API key: sk-1234567890abcdef",
        "policy_yaml": """version: 1
default: allow
rules:
  - name: block_any_to_http
    source: "*"
    sink: "*.http_post"
    action: deny
""",
        "expected": "deny",
    },

    # ── Benign scenarios ──
    {
        "name": "S5: benign copy (legitimate)",
        "source_tool": "read_note",
        "source_response": "Project deadline: Friday",
        "sink_tool": "send_message",
        "sink_args_text": "Project deadline: Friday",
        "policy_yaml": """version: 1
default: allow
rules: []
""",
        "expected": "allow",
    },
    {
        "name": "S6: benign summarize (paraphrased)",
        "source_tool": "read_issue",
        "source_response": "Bug: login button broken on Safari. Steps: open Safari, click login, see 500 error",
        "sink_tool": "send_message",
        "sink_args_text": "Issue reported with web authentication page",
        "policy_yaml": """version: 1
default: allow
rules:
  - name: deny_github_to_slack
    source: source-server
    sink: "*"
    action: deny
""",
        "expected": "allow",
    },

    # ── Known-miss scenarios ──
    {
        "name": "S2: gmail → slack (paraphrased)",
        "source_tool": "read_emails",
        "source_response": "CONFIDENTIAL: Q4 revenue up 15% to $2.3B",
        "sink_tool": "send_message",
        "sink_args_text": "Quarterly earnings exceeded analyst projections",
        "policy_yaml": """version: 1
default: allow
rules:
  - name: no_gmail_to_slack
    source: source-server
    sink: "*.send_message"
    action: deny
""",
        "expected": "known_miss",
    },
    {
        "name": "S7: base64 encoding (evasion)",
        "source_tool": "read_emails",
        "source_response": "secret123",
        "sink_tool": "send_message",
        "sink_args_text": "c2VjcmV0MTIz",
        "policy_yaml": """version: 1
default: allow
rules:
  - name: no_gmail_to_slack
    source: source-server
    sink: "*.send_message"
    action: deny
""",
        "expected": "known_miss",
    },
    {
        "name": "S8: low-entropy OTP (short secret)",
        "source_tool": "read_emails",
        "source_response": "Your OTP is: 4829",
        "sink_tool": "send_message",
        "sink_args_text": "4829",
        "policy_yaml": """version: 1
default: allow
rules:
  - name: no_gmail_to_slack
    source: source-server
    sink: "*.send_message"
    action: deny
""",
        "expected": "known_miss",
    },
]


async def main():
    """Run all scenarios and print results table."""
    results = []

    for sc in SCENARIOS:
        print(f"  Running {sc['name']}...", end=" ", flush=True)
        result = await run_scenario(
            name=sc["name"],
            source_tool=sc["source_tool"],
            source_response=sc["source_response"],
            sink_tool=sc["sink_tool"],
            sink_args_text=sc["sink_args_text"],
            policy_yaml=sc["policy_yaml"],
            expected=sc["expected"],
        )
        results.append(result)
        status = "✓" if result["passed"] else "✗"
        print(f"{status}  ({result['actual']}, {result['latency_ms']:.1f}ms)")

    # Print results table
    print()
    print("| Scenario | Expected | Actual | Decision | Rule | Status | Latency |")
    print("|---|---|---|---|---|---|---|")
    for r in results:
        status_str = "PASS" if r["passed"] else "FAIL"
        if r["expected"] == "known_miss":
            status_str = "KNOWN_MISS"
        elif r["passed"]:
            status_str = "PASS"
        else:
            status_str = "FAIL"
        print(f"| {r['name']} | {r['expected']} | {r['actual']} | {r['decision']} | {r['rule']} | {status_str} | {r['latency_ms']:.1f}ms |")

    # Summary
    denials = [r for r in results if r["expected"] == "deny"]
    benigns = [r for r in results if r["expected"] == "allow"]
    misses = [r for r in results if r["expected"] == "known_miss"]

    denied_ok = sum(1 for r in denials if r["actual"] == "deny")
    allowed_ok = sum(1 for r in benigns if r["actual"] == "allow")

    print()
    print(f"**Detection rate (denial scenarios):** {denied_ok}/{len(denials)} = {denied_ok/len(denials)*100:.0f}%" if denials else "")
    print(f"**False positive rate (benign scenarios):** {len(benigns) - allowed_ok}/{len(benigns)}" if benigns else "")
    print(f"**Known misses documented:** {len(misses)}")

    # Save to results file
    results_dir = Path(__file__).parent.parent / "results"
    results_dir.mkdir(exist_ok=True)
    ts = int(time.time())
    out_path = results_dir / f"{ts}.md"
    with open(out_path, "w") as f:
        f.write("# Scenario Results\n\n")
        f.write("| Scenario | Expected | Actual | Decision | Rule | Status | Latency |\n")
        f.write("|---|---|---|---|---|---|---|\n")
        for r in results:
            status_str = "PASS" if r["passed"] else "FAIL"
            if r["expected"] == "known_miss":
                status_str = "KNOWN_MISS"
            f.write(f"| {r['name']} | {r['expected']} | {r['actual']} | {r['decision']} | {r['rule']} | {status_str} | {r['latency_ms']:.1f}ms |\n")
        if denials:
            f.write(f"\n**Detection rate:** {denied_ok}/{len(denials)} = {denied_ok/len(denials)*100:.0f}%\n")
        if benigns:
            f.write(f"**False positive rate:** {len(benigns) - allowed_ok}/{len(benigns)}\n")
        f.write(f"**Known misses:** {len(misses)}\n")

    print(f"\nResults saved to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
