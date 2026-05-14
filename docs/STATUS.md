# STATUS

Current phase: **Phase 4 — scenarios + evaluation (complete).**

## Phase 0: Design (week 1) — DONE

- [x] CLAUDE.md
- [x] README.md
- [x] architecture.md
- [x] threat_model.md
- [x] evaluation.md
- [x] ADR-001 Python and dependencies
- [x] ADR-002 stdio only
- [x] ADR-003 coarse-grained provenance
- [x] ADR-004 YAML policies
- [x] ADR-005 hybrid evaluation

## Phase 1: Pass-through proxy (weeks 2–4)

Goal: a no-op proxy that forwards every JSON-RPC message untouched between client and upstream server.

- [x] Project skeleton (`pyproject.toml`, `src/mcp_sentinel/__init__.py`)
- [x] Config loading (`sentinel.toml`) with Pydantic model
- [x] Transport layer for stdio JSON-RPC (client side)
- [x] Transport layer for stdio JSON-RPC (server side, one per upstream)
- [x] Interceptor that just forwards, no logic
- [x] CLI entrypoint: `mcp-sentinel run`
- [x] Manual test: Claude Desktop talks to filesystem MCP through sentinel, nothing breaks (verified with `scripts/smoke.py` and `scripts/live_smoke.py`)

## Phase 2: Provenance tracking (weeks 5–7)

Goal: every tool response gets tagged; the tracker can answer provenance queries on arbitrary strings.

- [x] `ProvenanceRecord` Pydantic model
- [x] `ProvenanceTracker` class with `record()` and `query()` methods
- [x] Substring-match detection with configurable minimum length
- [x] Unit tests for tracker (>90% coverage, achieved 100%)
- [x] Interceptor wiring: every tool response runs through `record()`

## Phase 3: Policy engine (weeks 8–9)

Goal: YAML policies loaded, validated, and enforced on outgoing tool calls.

- [x] Policy Pydantic models (Rule, Policy)
- [x] YAML loader with schema validation
- [x] Rule evaluation engine
- [x] Integration with interceptor: DENY → JSON-RPC error to client
- [x] Audit log writer
- [x] Unit tests for all policy primitives

## Phase 4: Scenarios + evaluation (weeks 10–13)

Goal: scenarios S1–S10 implemented, results reproducible, comparison with mcp-scan done.

- [x] Vulnerable server stubs — inline in `scenarios/run_all.py`
- [x] Attack cases — 10 scenarios (S1-S10) in `scenarios/run_all.py`
- [x] `python -m scenarios` or `python scenarios/run_all.py` runs everything, writes `/results/<timestamp>.md`
- [ ] mcp-scan baseline comparison (requires external mcp-scan tool)
- [ ] Lasso MCP Gateway comparison (if available; requires external tool)
- [x] Latency benchmarks — included in scenario runner output (~315ms avg per call)

## Phase 5: Thesis writing and polish (weeks 14–20)

Goal: thesis text complete, repo presentable for public release.

- [ ] Thesis chapters draft
- [ ] README expanded with install/run instructions
- [ ] License, contributing guide, code of conduct
- [ ] Public GitHub repo
- [ ] Defense slides

## Next task

Phase 5, task 1: Thesis chapters draft.
