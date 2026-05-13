# Phase 3: Policy Engine — Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement plan task-by-task. Each coding task: implementer → spec reviewer → quality reviewer. All implementers follow strict TDD.

**Goal:** YAML policies loaded, validated, and enforced. Tools/call requests get provenance-checked against rules. DENY stops the flow and returns a JSON-RPC error.

**Architecture:** New `src/mcp_sentinel/policy_engine.py` (Policy, Rule, Decision models + YAML loader + evaluation function) and `src/mcp_sentinel/audit.py` (append-only JSONL writer). Interceptor gains Phase 3 logic: on `tools/call` requests, query provenance tracker, consult policy engine, act on result.

**Tech Stack:** Python 3.12, Pydantic BaseModel, PyYAML, structlog. No new deps — PyYAML already in pyproject.toml.

**Key constraints from ADR-004:**
- YAML with fixed primitives: source, sink, action, rule composition
- First match wins, configurable default action
- Policy files in `policies/*.yaml`, merged at startup (v1: single file)
- Not Turing-complete, statically analyzable

**Existing code to integrate with:**
- `ProvenanceTracker.query(text) → list[ProvenanceRecord]` — each record has `.source_server`
- `run_pass_through(..., tracker, server_name)` — interceptor signature
- `_track_message_unchecked` already intercepts `tools/call` requests in client→server direction

---

### Task 1: Policy Pydantic models (Decision, Rule, Policy)

**Objective:** Data models for the policy engine.

**Files:**
- Create: `src/mcp_sentinel/policy_engine.py`
- Create: `tests/test_policy_engine.py`

**Requirements:**
- `Decision` — `StrEnum` with values `"allow"`, `"deny"`, `"log_only"`
- `Rule` — `BaseModel` with `name: str`, `source: str` (server name or `"*"`), `sink: str` (`"server.tool"` or `"*"` or `"server.*"`), `action: Decision`
- `Policy` — `BaseModel` with `version: int = 1`, `default: Decision = Decision.ALLOW`, `rules: list[Rule]`
- All fields required on Rule (Pydantic enforces)
- Decision enum rejects unknown values
- Rule source/sink cannot be empty strings

**TDD tests (6):** creation with all fields, Decision enum values, Rule validation (missing fields), Rule empty source rejected, Policy default=ALLOW, Policy version=1.

**Pytest:** `.venv/bin/pytest tests/test_policy_engine.py -v`

---

### Task 2: YAML loader with schema validation

**Objective:** Load policy YAML files and validate with Pydantic.

**Files:**
- Modify: `src/mcp_sentinel/policy_engine.py`
- Modify: `tests/test_policy_engine.py`

**Requirements:**
- `load_policy(path: Path) -> Policy` — reads a YAML file, validates with `Policy.model_validate`
- Raises `ValidationError` on invalid schema
- Raises `FileNotFoundError` on missing file
- Supports the example from ADR-004:
```yaml
version: 1
default: allow
rules:
  - name: no_gmail_to_slack
    source: gmail
    sink: slack.*
    action: deny
  - name: log_any_github_write
    source: "*"
    sink: github.create_*
    action: log_only
```

**TDD tests (4):** load valid policy, load missing file, load invalid YAML (bad schema), load policy with version omitted (defaults to 1).

**Pytest:** `.venv/bin/pytest tests/test_policy_engine.py -v`

---

### Task 3: Rule evaluation engine

**Objective:** `evaluate(policy, sink, sources) -> tuple[Decision, str | None]` — the core matching logic.

**Files:**
- Modify: `src/mcp_sentinel/policy_engine.py`
- Modify: `tests/test_policy_engine.py`

**Requirements:**
- `evaluate(policy: Policy, sink: str, sources: set[str]) -> tuple[Decision, str | None]`
  - Returns `(decision, rule_name)` where rule_name is the matched rule or None for default
- **First match wins** — rules evaluated in order
- **Sink matching:** glob-like pattern on `"server.tool"` string
  - `"*"` matches any sink
  - `"slack.*"` matches any tool on server "slack"
  - `"*.send_message"` matches tool "send_message" on any server
  - `"github.create_*"` matches any tool starting with "create_" on server "github"
  - Exact `"slack.send_message"` matches exactly
- **Source matching:**
  - `"*"` matches if any source exists
  - Exact name `"gmail"` matches if "gmail" is in sources
  - Empty sources set: `"*"` does NOT match (no sources = no provenance = no match for any source rule)
- **Default action:** if no rule matches, return `(policy.default, None)`
- Pure function — no I/O, no side effects

**TDD tests (12+):**
- exact sink match + exact source match → rule fires
- no matching rule → default action
- first match wins (two rules match, first one applies)
- glob `server.*` sink matches
- glob `*.tool` sink matches
- glob `server.create_*` sink matches
- source `"*"` with non-empty sources → matches
- source `"*"` with empty sources → does NOT match
- exact source match
- source mismatch → no match, falls through to default
- all three action types (allow, deny, log_only) returned correctly
- rule_name returned with decision

**Pytest:** `.venv/bin/pytest tests/test_policy_engine.py -v`

---

### Task 4: Audit log writer

**Objective:** Append-only JSONL file for every policy decision.

**Files:**
- Create: `src/mcp_sentinel/audit.py`
- Create: `tests/test_audit.py`

**Requirements:**
- `AuditLog(path: Path)` — opens file in append mode
- `write(entry: AuditEntry) -> None` — writes one JSON line, flushes immediately
- `AuditEntry` — `BaseModel` with:
  - `timestamp: datetime` (UTC)
  - `decision: Decision`
  - `rule: str | None` (matched rule name, None for default)
  - `sink: str` (the `"server.tool"` being called)
  - `sources: list[str]` (provenance source server names found)
  - `call_id: str` (JSON-RPC id of the tools/call request)
  - `tool_name: str` (the tool being called)
- Idempotent: multiple writes to same path append (file opened in `"a"` mode per write)
- Thread-safe for single-process async (no concurrent writes expected)
- Properly closed — context manager or explicit close

Actually, keep it simple: `write_entry(path: Path, entry: AuditEntry) -> None` — stateless function that appends.

**TDD tests (4):**
- write entry creates file
- write entry appends (two entries → two lines)
- entry JSON is valid and contains all fields
- entry with None rule (default decision) writes null for rule field

**Pytest:** `.venv/bin/pytest tests/test_audit.py -v`

---

### Task 5: Integration with interceptor

**Objective:** Wire policy engine into the interceptor. On client→server `tools/call` requests: extract arguments, query tracker, consult policy, enforce decision. This is the most complex task.

**Files:**
- Modify: `src/mcp_sentinel/interceptor.py`
- Modify: `tests/test_interceptor.py`

**Design — interceptor changes:**

The `run_pass_through` signature gains two optional fields:
```python
async def run_pass_through(
    ...,
    tracker: ProvenanceTracker | None = None,
    server_name: str = "unknown",
    policy: Policy | None = None,        # NEW
    audit_log_path: Path | None = None,  # NEW
) -> None:
```

Phase 3 logic in the client→server direction:
1. When a `tools/call` request is seen, AFTER the existing in-flight tracking (still in `_track_message_unchecked`), also do:
2. Serialize arguments to a string: `json.dumps(params.get("arguments", {}))`
3. If tracker is not None: `records = tracker.query(arguments_text)`
4. Extract unique source servers: `sources = {r.source_server for r in records}`
5. If policy is not None:
   - `sink = f"{server_name}.{tool_name}"`
   - `decision, rule = evaluate(policy, sink, sources)`
   - Record decision in `_pending_decisions[call_id] = (decision, rule)`
   - If decision == DENY:
     - Build JSON-RPC error response for the client
     - Write audit log entry
     - DO NOT forward the request to the server
     - Return the error to client via client_write
   - If decision == ALLOW or LOG_ONLY:
     - Forward normally (existing behavior)
     - Write audit log entry

Actually, I need to think about this more carefully. The current architecture has messages flowing through tasks. The interceptor can't easily "send back" a response — it's a forwarder. When it sees a DENY, it needs to:

1. NOT forward the message to the server
2. Write a JSON-RPC error response to the client

But the client_write stream is in the OTHER direction task (server→client). So the client→server task needs access to the client_write stream.

This requires a design change: the `_forward` function for client→server needs access to `client_write` to send errors back. Let me update the signature.

Actually, a cleaner design: when client→server encounters DENY, it constructs a JSON-RPC error and sends it directly to client_write. The `_forward` for client→server already has no access to client_write.

Let me redesign: pass `client_write` to the client→server forward task:

```python
tg.start_soon(
    _forward_client_to_server,
    client_read, server_write, 
    client_write,  # for sending DENY errors back
    tg.cancel_scope,
    tracker, server_name, policy, audit_log_path, inflight,
)
tg.start_soon(
    _forward_server_to_client,
    server_read, client_write,
    tg.cancel_scope,
    tracker, server_name, inflight,
)
```

Or, keep a single `_forward` but pass an `error_write: OutboundStream | None` that's set to client_write only for the client→server direction.

Let me keep it simpler for the plan — the implementer figures out the exact plumbing.

**Requirements:**
- tools/call requests are provenance-checked against policy
- Arguments serialized to string for tracker.query() — use `json.dumps`
- DENY: construct JSON-RPC error `{"code": -32000, "message": "Policy denied: <rule_name>"}`, send to client, don't forward
- ALLOW/LOG_ONLY: forward normally, write audit log
- All decisions written to audit log (including ALLOW)
- tracker=None or policy=None: Phase 2 behavior preserved (no policy checks)
- Fail-closed: policy engine exception → DENY

**TDD tests (5):**
- test_policy_allow_forwards — ALLOW decision, message forwarded to server
- test_policy_deny_blocks — DENY decision, error sent to client, NOT forwarded to server
- test_policy_deny_writes_audit_log — DENY creates audit log entry
- test_policy_default_action — no rules match → default action
- test_no_policy_preserves_phase2 — policy=None, behavior is Phase 2 only

These tests require building proper JSON-RPC messages and checking streams. Use the existing test helpers pattern.

**Pytest:** `.venv/bin/pytest tests/test_interceptor.py -v`

**Full suite check:** `.venv/bin/pytest tests/ -v`

---

### Task 6: CLI wiring + smoke test

**Objective:** Wire policy loading into the CLI, create a sample policy file, run the smoke test with policy enforcement.

**Files:**
- Modify: `src/mcp_sentinel/cli.py`
- Create: `policies/default.yaml` (sample deny-all policy for testing)
- Modify: `tests/test_cli.py` (integration test with policy)

**Requirements:**
- CLI loads policy from `policies/default.yaml` if it exists, otherwise skips (policy=None is valid — Phase 2 behavior)
- Pass policy + audit_log path to run_pass_through
- Sample policy file:
```yaml
version: 1
default: allow
rules: []
```
- Update smoke test to verify it still passes with policy wired in

**TDD tests (1):** test_run_with_policy — config + policy file, proxy starts, messages flow

**Pytest:** `.venv/bin/pytest tests/ -v`

---

### Final verification

1. **Update docs/STATUS.md:** Check off all 6 Phase 3 tasks.
2. **Full suite green:** `.venv/bin/pytest tests/ -v`
3. **Coverage check on policy_engine + audit:** >90%
4. **Smoke test with policy:** `.venv/bin/python scripts/smoke.py` — still works with policy=None or empty policy
5. **DENY integration test:** verify smoke test style but with a DENY rule, confirm error response
