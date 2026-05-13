# MCP Sentinel

A security proxy that detects **toxic flows** between Model Context Protocol (MCP) servers.

## The problem

Modern AI agents connect to multiple MCP servers (Gmail, GitHub, Slack, databases) to perform useful work. Each server individually may be trustworthy, but a malicious prompt hidden in data returned from one server can cause the agent to exfiltrate data through another. This is the **lethal trifecta** described by Simon Willison: sensitive-data access + untrusted input + external communication.

Example: a malicious email read through Gmail MCP instructs the agent to post inbox contents to a Slack channel via Slack MCP. Neither server is compromised. The combination is the vulnerability.

Existing MCP security tools ([mcp-scan](https://github.com/invariantlabs-ai/mcp-scan), Lasso Gateway) check individual servers statically. MCP Sentinel tracks **data provenance across tool calls** and blocks flows that cross policy boundaries.

## How it works

MCP Sentinel sits between an MCP client (e.g. Claude Desktop) and MCP servers as a local proxy. It:

1. Intercepts every `tools/call` request and response (JSON-RPC 2.0 over stdio).
2. Tags data returned from each server with provenance metadata.
3. When the agent calls a tool with arguments, checks whether those arguments contain data from sources forbidden by policy.
4. Allows, denies, or logs the call per the policy.

Policies are declared in YAML:

```yaml
version: 1
default: allow
rules:
  - name: no_gmail_to_slack
    source: gmail
    sink: slack.*
    action: deny
```

## Status

Research prototype. Part of a Bachelor's thesis at VŠE (Prague). Not production-ready.

See `/docs/architecture.md` for the design.

## Related work

- [mcp-scan](https://github.com/invariantlabs-ai/mcp-scan) (now Snyk Agent Scan) — static MCP server scanner
- [Lasso MCP Gateway](https://www.lasso.security/resources/lasso-releases-first-open-source-security-gateway-for-mcp) — runtime MCP gateway
- [CaMeL](https://arxiv.org/abs/2503.18813) — DeepMind's capability-based defense with formal guarantees

## License

MIT
