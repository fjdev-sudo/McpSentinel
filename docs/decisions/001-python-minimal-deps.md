# ADR-001: Python 3.11+ with minimal dependencies

## Status

Accepted, 2026-04.

## Context

Pick a language and dependency footprint for the proxy. Options considered: Python, Go, Rust, TypeScript.

## Decision

Python 3.11+ with a small fixed dependency set:

- `mcp` — official MCP SDK
- `pydantic` — data validation and typed models
- `pyyaml` — policy file parsing
- `structlog` — structured logging
- `pytest` + `pytest-asyncio` — testing
- `tomllib` — stdlib on 3.11+, no separate dependency

Any new dependency requires a new ADR.

## Consequences

**Positive**
- Official MCP SDK is Python-first; correctness inherited for free.
- Claude Code has its strongest support in Python.
- Security research ecosystem (scapy, mitmproxy, etc.) is Python-native.
- Author (student) is proficient in Python.
- Type hints + Pydantic give most of the static safety of typed languages.

**Negative**
- Single-threaded by default; `asyncio` handles this at MCP message rates.
- Slower than Go/Rust. Irrelevant at single-digit messages/second.
- Binary distribution is harder. Users install via `pip`, acceptable for a research tool.

## Alternatives rejected

- **Go**: better binary distribution; MCP Go SDK less mature; author less productive.
- **Rust**: best performance and safety; wildly over-engineered for this scale and slows development.
- **TypeScript**: MCP has a Node SDK; weaker security research ecosystem; type-juggling across JSON-RPC boundaries is painful.
