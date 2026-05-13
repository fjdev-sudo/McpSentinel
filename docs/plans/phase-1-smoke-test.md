# Phase 1 Smoke Test — Implementation Plan

> **For Hermes:** Use subagent-driven-development skill to implement this plan task-by-task.

**Goal:** Verify the pass-through proxy works end-to-end: unit tests all pass, mock smoke test passes, live smoke test passes (or documented as blocked).

**Architecture:** The proxy is already built. This plan verifies it. Run tests, run mock smoke, attempt live smoke.

**Tech Stack:** Python 3.12, pytest, mcp SDK, structlog. Live smoke needs `npx` + `@modelcontextprotocol/server-filesystem`.

---

### Task 1: Run full unit test suite

**Objective:** Confirm all Phase 1 unit tests pass.

**Files:**
- Tests in `tests/` (no changes needed)

**Step 1: Run tests**

Run: `cd /Users/filipjuda/Claude/mcp-sentinel && .venv/bin/pytest tests/ -v`
Expected: All tests pass (currently 5 test files, ~15+ tests).

**Step 2: Report results**

Report which tests passed/failed. If any fail, report the failure with full traceback.

---

### Task 2: Run mock smoke test

**Objective:** Run `scripts/smoke.py` which spawns a mock MCP server, wires sentinel in front, and exchanges initialize + tools/list + tools/call.

**Step 1: Run the smoke script**

Run: `cd /Users/filipjuda/Claude/mcp-sentinel && .venv/bin/python scripts/smoke.py`
Expected: "✓ Smoke test complete" with colored traffic showing messages flowing in both directions.

**Step 2: Verify output**

Check that:
- All 4 messages sent (initialize, initialized notification, tools/list, tools/call)
- All 3 responses received (ids 1, 2, 3)
- Sentinel logs show client_transport.opening, server_transport.opening, interceptor.forward entries

---

### Task 3: Attempt live smoke test (if npx available)

**Objective:** Run `scripts/live_smoke.py` against the real filesystem MCP server. This task may fail if npx is not installed or the filesystem MCP server is not available — document the result either way.

**Step 1: Check npx availability**

Run: `which npx` or `npx --version`
If not found: document as "Live smoke test blocked: npx not installed."

**Step 2: Run live smoke (if npx available)**

Run: `cd /Users/filipjuda/Claude/mcp-sentinel && .venv/bin/python scripts/live_smoke.py`
Expected: traffic flows, sentinel proxies the real filesystem server, list_directory returns results.

**Step 3: Document result**

If passes: note it. If fails: capture error and document as known blocker (needs npx + Node).

---

### Task 4: Update STATUS.md

**Objective:** Check off Phase 1 task 7 in docs/STATUS.md.

**Step 1: Read current STATUS.md**

Check line 28: `- [ ] Manual test: Claude Desktop talks to filesystem MCP through sentinel, nothing breaks`

**Step 2: Update based on results**

If smoke tests pass (or live smoke is documented as blocked with mock smoke passing), update the checkbox. Add a note about what was verified.

**Step 3: Commit**

```bash
git add docs/STATUS.md
git commit -m "docs: Phase 1 smoke test complete"
```
