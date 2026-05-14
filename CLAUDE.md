# CLAUDE.md

This file tells Claude Code how to work on this project. Read this before writing any code. When instructions here conflict with anything else, this file wins unless the user explicitly overrides it.

## Project: MCP Sentinel

A security proxy that sits between an AI agent (like Claude Desktop) and its MCP servers, detecting and blocking **toxic flows** — attacks where data from one legitimate server gets exfiltrated through another via the agent.

This is a **Bachelor's thesis project** at VŠE (Prague). It is not a production startup. Goals, in order:

1. Demonstrate a research contribution in MCP security (toxic flow detection).
2. Be good enough for academic defense.
3. Be good enough for public release as open-source.

It is not a goal to ship this to paying customers, scale horizontally, or support every MCP feature.

## Locked design decisions

These are settled. Do not propose changes to them without explicit approval from the user.

| Area | Decision |
|---|---|
| Language | Python 3.11+ |
| MCP transport | stdio only |
| Provenance granularity | per tool-response (whole-message) with substring matching |
| Policy language | YAML with fixed primitives |
| Evaluation | hybrid: custom toxic-flow scenarios + comparison against mcp-scan |

Details and reasoning are in `/docs/decisions/`. Read the relevant ADR before touching a subsystem.

## Core principles

1. **Simplicity over cleverness.** This is a thesis, not a SaaS product. No premature abstractions, no microservices thinking. Plain functions and classes.
2. **Minimal dependencies.** Allowed: `mcp`, `pydantic`, `pyyaml`, `structlog`, `pytest`, `pytest-asyncio`. Anything else requires a new ADR.
3. **Test-first.** For every new module, write the failing test first, then implement.
4. **Threat model bounded.** The proxy defends only against toxic flows between legitimate MCP servers. Do not add features outside that threat model without discussion.
5. **Reproducibility first.** Every test scenario must be runnable with a single command. No manual setup.
6. **Fail-closed.** Any exception in the interceptor, provenance tracker, or policy engine → log structured → deny the call. Never silently swallow exceptions.

## Architecture

Read `/docs/architecture.md` before editing code. The proxy has four internal layers:

```
Client <-> Transport <-> Interceptor <-> Policy Engine <-> Transport <-> MCP Server(s)
                              |
                       Provenance Tracker
                              |
                         Audit Log (JSONL)
```

- **Transport**: dumb byte-moving over stdio/JSON-RPC 2.0.
- **Interceptor**: parses MCP messages, routes them through the pipeline.
- **Provenance Tracker**: tags every tool response with `{source_server, tool_name, timestamp, call_id}`. Answers queries of the form "which provenances are present in this string?".
- **Policy Engine**: evaluates outgoing `tools/call` against YAML rules. Returns `ALLOW | DENY | LOG_ONLY`. Pure and deterministic.
- **Audit Log**: append-only JSONL of every decision.

**Never mix layers.** If the policy engine needs to know about transport details, stop and refactor.

## Code style

- Type hints on every public function. No `Any` without a comment explaining why.
- Data classes use Pydantic `BaseModel`.
- All I/O is async (`asyncio`). No blocking calls in the hot path.
- All decisions logged to audit log, including allows.
- File length: aim for <300 lines. If longer, split.
- Docstrings on public functions. One-line summary is fine if the name is clear.
- No print statements. Use `structlog`.
- No `# type: ignore` without a comment.

## How to work on a task

1. **Read the relevant ADR** in `/docs/decisions/`. If none exists for a new decision, propose one before coding.
2. **Write the test first** in `/tests/test_<module>.py`. Run it, confirm it fails for the right reason.
3. **Implement the minimum** to make it pass. Resist extra features.
4. **Run the full suite.** `pytest` must be green before declaring done.
5. **Update `/docs/architecture.md`** if you changed a layer boundary or contract.
6. **Update `/docs/STATUS.md`** to check off the task.
7. **Commit** with a message referencing the phase or ADR.

## What NOT to do

- Do not add LangSmith, Braintrust, Prometheus, Grafana, Kubernetes, Terraform. Single Python process on one machine.
- Do not invent new MCP protocol extensions. Use only what's in the official spec.
- Do not add a web UI. CLI and JSONL logs only.
- Do not add auth/encryption between proxy and server. Out of threat model.
- Do not use LLMs for policy decisions. Policy engine is deterministic Python.
- Do not silently swallow exceptions. Ever.
- Do not write untyped Python.
- Do not add HTTP transport. See ADR-002.
- Do not add embedding-based provenance matching in v1. See ADR-003.

## When in doubt

Check `/docs/architecture.md` and the ADRs. If still unclear, stop and ask. Over-engineering is the biggest risk on this project.

## Current status

See `/docs/STATUS.md` for the current phase and the next task.
