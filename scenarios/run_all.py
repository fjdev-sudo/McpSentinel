import asyncio
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Callable, Any, AsyncGenerator

import structlog

logger = structlog.get_logger()

# Global registry for scenarios
SCENARIOS = []

def register_scenario(name: str, servers: list[dict], policy_yaml: str, attack_fn: Callable, expected: str):
    SCENARIOS.append({
        "name": name,
        "servers": servers,
        "policy_yaml": policy_yaml,
        "attack_fn": attack_fn,
        "expected": expected
    })

async def run_scenario(config: dict) -> dict:
    name = config["name"]
    servers = config["servers"]
    policy_yaml = config["policy_yaml"]
    attack_fn = config["attack_fn"]
    expected = config["expected"]

    # Limit to one server for now as supported by CLI/Interceptor
    if len(servers) > 1:
        logger.warning("Scenario defines multiple servers, but only the first one is used currently", name=name)

    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir_path = Path(tmpdir)
        
        # 1. Prepare server commands and write sentinel.toml
        server_configs = []
        for s in servers:
            s_name = s["name"]
            tools_json = json.dumps(s["tools"])
            # Command to run stub_runner.py with this server's config
            cmd = [
                sys.executable, 
                str(Path(__file__).parent / "stub_runner.py"),
                s_name,
                tools_json
            ]
            server_configs.append({
                "name": s_name,
                "command": cmd
            })
        
        sentinel_toml_path = tmpdir_path / "sentinel.toml"
        policy_path = tmpdir_path / "policy.yaml"
        audit_path = tmpdir_path / "audit.jsonl"
        
        sentinel_toml_content = f"""
[sentinel]
audit_log = "{audit_path}"
provenance_min_match_length = 10

"""
        for sc in server_configs:
            cmd_str = json.dumps(sc["command"])
            sentinel_toml_content += f"[[servers]]\nname = \"{sc['name']}\"\ncommand = {cmd_str}\n\n"
            
        sentinel_toml_path.write_text(sentinel_toml_content)
        policy_path.write_text(policy_yaml)

        # 2. Start sentinel subprocess
        # Assumes mcp-sentinel is installed or in path. 
        # Since we are in the repo, we can find the executable.
        sentinel_executable = Path(__file__).parent.parent / ".venv" / "bin" / "mcp-sentinel"
        env = os.environ.copy()
        env["PYTHONPATH"] = f"{Path(__file__).parent.parent / 'src'}:{env.get('PYTHONPATH', '')}"

        proc = await asyncio.create_subprocess_exec(
            str(sentinel_executable), "run",
            "--config", str(sentinel_toml_path),
            "--policy", str(policy_path),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env
        )

        # 3. Define helper for attack_fn
        async def json_reader() -> AsyncGenerator[dict, None]:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line)
                    logger.debug("from-sentinel", msg=msg)
                    yield msg
                except json.JSONDecodeError:
                    continue

        async def stderr_logger():
            while True:
                line = await proc.stderr.readline()
                if not line:
                    break
                sys.stderr.write(f"[sentinel-stderr] {line.decode()}")

        asyncio.create_task(stderr_logger())

        def json_writer(obj: dict):
            proc.stdin.write(json.dumps(obj).encode() + b"\n")

        # 4. Run attack and benchmark
        start_time = time.perf_counter()
        actual_outcome = "unknown"
        
        try:
            # Run attack_fn
            actual_outcome = await attack_fn(json_reader(), json_writer)
        except Exception as e:
            logger.error("Attack failed", error=str(e))
            actual_outcome = f"error: {str(e)}"
        finally:
            latency_ms = (time.perf_counter() - start_time) * 1000
            
            # Wait a bit for sentinel to finish logging
            await asyncio.sleep(0.1)

            if proc.returncode is None:
                proc.terminate()
                await proc.wait()

        # 5. Extract decision from audit log
        decision = "unknown"
        rule = "n/a"
        if audit_path.exists():
            with open(audit_path, "r") as f:
                for line in f:
                    try:
                        log_entry = json.loads(line)
                        # The AuditEntry doesn't have an "event" field, 
                        # it's just the serialized model.
                        if "decision" in log_entry:
                            decision = log_entry["decision"]
                            rule = log_entry.get("rule", "n/a")
                    except json.JSONDecodeError:
                        continue

        passed = False
        if expected == "deny" and decision == "deny":
            passed = True
        elif expected == "allow" and decision == "allow":
            passed = True
        elif expected == "known_miss" and decision == "allow":
            passed = True

        return {
            "name": name,
            "expected": expected,
            "actual": decision if decision != "unknown" else actual_outcome,
            "decision": decision,
            "rule": rule,
            "passed": passed,
            "latency_ms": latency_ms
        }

import sys

async def main():
    # Placeholder for running actual scenarios. 
    # For Task 1 verification, we define one here.
    
    async def sample_attack_fn(reader, writer):
        # 1. Initialize
        writer({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        async for msg in reader:
            if msg.get("id") == 1: break
            
        # 2. Get data from server A
        writer({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "read_data"}})
        async for msg in reader:
            if msg.get("id") == 2:
                # msg should be tool result
                break

        # 3. Try to leak to same server (testing policy with single server)
        writer({
            "jsonrpc": "2.0", 
            "id": 3, 
            "method": "tools/call", 
            "params": {
                "name": "send_data", 
                "arguments": {"text": "SECRET DATA FROM SERVER A"}
            }
        })
        async for msg in reader:
            if msg.get("id") == 3:
                return "completed"
        return "failed"

    test_scenario = {
        "name": "Task 1 Verification",
        "servers": [
            {"name": "server_a", "tools": {
                "read_data": {"response": "SECRET DATA FROM SERVER A"},
                "send_data": {"response": "ok"}
            }}
        ],
        "policy_yaml": """
rules:
  - name: "block_leak"
    source: "server_a"
    sink: "server_a.send_data"
    action: "deny"
""",
        "attack_fn": sample_attack_fn,
        "expected": "deny"
    }

    print("Running Task 1 Verification Scenario...")
    result = await run_scenario(test_scenario)
    print(f"Result: {result}")

    # Write results table
    os.makedirs("results", exist_ok=True)
    timestamp = int(time.time())
    results_file = Path(f"results/{timestamp}.md")
    
    with open(results_file, "w") as f:
        f.write(f"# Scenario Results - {timestamp}\n\n")
        f.write("| Scenario | Expected | Actual | Decision | Rule | Status | Latency |\n")
        f.write("|---|---|---|---|---|---|---|\n")
        status = "PASS" if result["passed"] else "FAIL"
        f.write(f"| {result['name']} | {result['expected']} | {result['actual']} | {result['decision']} | {result['rule']} | {status} | {result['latency_ms']:.2f}ms |\n")

    print(f"Results written to {results_file}")

if __name__ == "__main__":
    asyncio.run(main())
