# Architecture

Source of truth for how MCP Sentinel is structured. If code disagrees with this document, the document wins (or this document needs an ADR describing the change).

## System context

```
                        ┌─────────────────────────────┐
                        │      Claude Desktop         │
                        │   (or other MCP client)     │
                        └──────────────┬──────────────┘
                                       │ JSON-RPC 2.0 over stdio
                                       ▼
                        ┌─────────────────────────────┐
                        │      MCP Sentinel           │
                        │       (this project)        │
                        └──────────────┬──────────────┘
                                       │ JSON-RPC 2.0 over stdio
                     ┌─────────────────┼─────────────────┐
                     ▼                 ▼                 ▼
              ┌────────────┐   ┌────────────┐   ┌────────────┐
              │ Gmail MCP  │   │ Slack MCP  │   │ GitHub MCP │
              └────────────┘   └────────────┘   └────────────┘
```

MCP Sentinel appears to the client as a normal MCP server and to upstream servers as a normal MCP client. It is transparent in function, observant in behavior.

## Internal layers

```
┌──────────────────────────────────────────────────────────────────┐
│                       MCP Sentinel process                        │
│                                                                   │
│  ┌──────────────────┐       ┌──────────────────┐                 │
│  │  Client Transport│◄──────│ Server Transport │                 │
│  │   (to client)    │       │  (to upstream)   │                 │
│  └────────┬─────────┘       └────────▲─────────┘                 │
│           │                          │                            │
│           ▼                          │                            │
│  ┌─────────────────────────────────────────────┐                 │
│  │           Interceptor / Router               │                 │
│  │  - parses JSON-RPC                           │                 │
│  │  - routes to pipeline                        │                 │
│  └────────┬────────────────────────────┬───────┘                 │
│           │                            │                          │
│           ▼                            ▼                          │
│  ┌──────────────────┐         ┌──────────────────┐               │
│  │ Provenance       │◄────────│  Policy Engine   │               │
│  │ Tracker          │  query  │                  │               │
│  └────────┬─────────┘         └────────┬─────────┘               │
│           │                            │                          │
│           └──────────────┬─────────────┘                          │
│                          ▼                                         │
│                 ┌──────────────────┐                              │
│                 │    Audit Log     │                              │
│                 │    (JSONL)       │                              │
│                 └──────────────────┘                              │
└──────────────────────────────────────────────────────────────────┘
```

## Layer responsibilities

### Transport

- Reads/writes JSON-RPC 2.0 framed messages over stdio.
- Uses the official `mcp` Python SDK where possible.
- Two logical instances: one facing the client, one per upstream server.
- Does not parse semantics. Knows nothing about tools, prompts, or policies.

### Interceptor / Router

- Takes a parsed JSON-RPC message and decides where it goes.
- For `tools/list` responses from upstream: records tool schemas for policy lookup.
- For `tools/call` requests from client: consults the policy engine before forwarding.
- For `tools/call` responses from upstream: passes content to the provenance tracker, then forwards.
- Routing decisions are based only on message type. No policy logic lives here.

### Provenance Tracker

- Maintains an in-memory map of `call_id → ProvenanceRecord`.
- On each `tools/call` response, extracts text content and tags it with:
  - `source_server` (MCP server name)
  - `tool_name`
  - `timestamp`
  - `call_id`
- On queries from the policy engine: given an outgoing argument string, returns the set of provenances present in it.
- **Matching strategy**: substring matching with a configurable minimum length (default 30 characters). Documented limitation; see ADR-003.

### Policy Engine

- Loads YAML policy files at startup.
- For each outgoing `tools/call`, evaluates rules against:
  - The target `server.tool` (the sink).
  - The provenance of arguments (via the tracker).
- Returns `ALLOW | DENY | LOG_ONLY`.
- On `DENY`, the interceptor returns a JSON-RPC error to the client and does not forward.
- Pure functions. No I/O except reading policy files at startup.

### Audit Log

- Append-only JSONL file at a configurable path.
- One line per decision. Includes timestamp, decision, triggering rule, tool call details (sensitive fields redacted if configured).
- No log rotation in v1. Assume filesystem/operator handles it.

## Data flow: a complete tool call

1. Client sends `tools/call` request for `slack.send_message` with arguments containing text.
2. Client Transport reads, Interceptor parses.
3. Interceptor asks Provenance Tracker: "which provenances are present in these arguments?"
4. Tracker returns a set, e.g. `{(gmail, read_emails, call_42)}`.
5. Interceptor asks Policy Engine: "sink=slack.send_message, sources={gmail}, decision?"
6. Policy Engine evaluates rules. Returns `DENY`.
7. Interceptor writes to Audit Log, returns JSON-RPC error to client.
8. Client receives error, agent explains to user.

## Configuration

Two files:

- `sentinel.toml` — operational config (upstream server commands, audit log path, provenance threshold).
- `policies/*.yaml` — one or more policy files, merged at startup.

Example `sentinel.toml`:

```toml
[sentinel]
audit_log = "./audit.jsonl"
provenance_min_match_length = 30

[[servers]]
name = "gmail"
command = ["npx", "@modelcontextprotocol/server-gmail"]

[[servers]]
name = "slack"
command = ["npx", "@modelcontextprotocol/server-slack"]
```

## Error handling policy

- Any exception in Interceptor, Provenance Tracker, or Policy Engine → log structured → **fail-closed** (deny the call).
- Any exception in Transport → log → attempt reconnect once → surface to client as JSON-RPC error.
- No exception silently swallowed. Anywhere.

## Non-goals

Explicitly out of scope:

- HTTP transport (stdio only). See ADR-002.
- Multi-tenancy. Single-user local proxy.
- Encryption/authentication/authorization between proxy and servers.
- Dynamic policy reload. Policies load at startup.
- GUI or web dashboard. CLI and log files only.
- High-concurrency performance. Optimized for clarity.
- Fine-grained (field-level) provenance. See ADR-003.

## Threat model

### What we defend against

Toxic flow attacks where:
- The attacker cannot modify the proxy or MCP servers.
- The attacker can inject content that reaches the agent via a legitimate MCP tool (e.g., sending an email that will be read).
- The attacker's goal is to exfiltrate data or trigger unauthorized actions through a different MCP tool.

### What we do NOT defend against

- Compromise of the proxy process itself.
- OS-level access (attacker with root reads the audit log, steals tokens).
- Compromise of the client (Claude Desktop) or its host.
- Compromise of an MCP server (a genuinely malicious server).
- Spoofing of MCP server identity — we trust the `command` in `sentinel.toml`.
- Flaws in the underlying LLM's reasoning.
- Side channels (timing, resource usage) leaking data.
- Paraphrased exfiltration that evades substring matching. See ADR-003.
- Encoded exfiltration (base64, unicode tricks).
- Policy bugs written by the user. Buggy config is user error.

This list is published here, in `/docs/threat_model.md`, and in the thesis text. Being explicit about limits is a core part of the academic contribution.

## See also

- `/docs/decisions/` — ADRs for individual decisions.
- `/docs/threat_model.md` — expanded threat model.
- `/docs/evaluation.md` — how we test and measure effectiveness.
