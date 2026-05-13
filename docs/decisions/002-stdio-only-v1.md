# ADR-002: stdio transport only for v1

## Status

Accepted, 2026-04.

## Context

MCP supports two transports: stdio (local subprocess) and HTTP (remote server). Most production MCP servers — Gmail, Slack, GitHub, filesystem — run as stdio subprocesses launched by the client. HTTP MCP is newer and used mostly for cloud-hosted servers.

## Decision

v1 supports stdio only. HTTP is documented as future work and a potential Master's-thesis extension.

## Consequences

**Positive**
- Simpler to implement: spawn subprocesses and wire up pipes. No HTTP server, no TLS, no auth negotiation.
- Demo is cleaner: "plug in in place of the original MCP server launcher."
- Covers the majority of real MCP server deployments today.

**Negative**
- Cannot proxy remote MCP servers. Users with HTTP-only servers cannot use v1.
- If the MCP ecosystem shifts heavily to HTTP before the thesis is defended, this looks dated. Risk accepted.

## Future work

HTTP transport would add:
- HTTP server speaking MCP over HTTP to the client.
- HTTP client speaking MCP over HTTP to upstream servers.
- TLS and auth considerations.
- Likely a separate module.

Natural scope for a Master's thesis extension.
