# Threat Model

This document expands the threat model sketched in `/docs/architecture.md`. It exists because being explicit about limits is part of the academic contribution — the absence of guarantees is a guarantee in itself.

## Adversary

A remote attacker with no direct access to the user's machine, the proxy, or any MCP server. Their capability is to place content somewhere the agent will later read it through a legitimate MCP tool. Examples:

- Sending an email the agent will read via Gmail MCP.
- Posting a GitHub issue the agent will read via GitHub MCP.
- Publishing a webpage the agent will fetch.
- Adding a calendar invite whose description the agent will read.

## Trust boundaries

```
UNTRUSTED                    |    TRUSTED                       |   UNTRUSTED
-----------------------------|----------------------------------|---------------------------
External content             |    User's machine:               |    Upstream SaaS APIs
(attacker-controlled)        |    - MCP client (Claude Desktop) |    (Google, Slack, GitHub)
                             |    - MCP Sentinel                |
                             |    - MCP server subprocesses     |
                             |    - policy/config files         |
```

Everything inside "TRUSTED" is assumed to be intact. If the attacker crosses into it, this proxy is no longer a defense.

## In scope

The proxy defends against:

1. **Cross-server toxic flows.** Data read through server A becomes arguments to a call on server B, where the policy forbids that flow.
2. **Self-exfiltration flows.** Data read through server A is passed back to the same server at a different recipient or resource (e.g., read an email, reply to an unrelated external address).
3. **Sink escalation.** Data tagged as sensitive reaches a tool category marked as "external communication" regardless of the specific server.

## Out of scope

The proxy does not defend against:

### Compromise of the trusted boundary

- **Compromised proxy.** If the attacker executes code inside the sentinel process, they can disable provenance tracking or rewrite the audit log.
- **OS-level access.** An attacker with root reads the audit log, reads tokens from server subprocess memory, or replaces the proxy binary.
- **Compromised client.** A modified Claude Desktop can bypass the proxy entirely.
- **Compromised MCP server.** A server that lies about its identity or data can mislead provenance tracking. We trust the server `command` configured in `sentinel.toml`.

### Limits of the detection approach

- **Paraphrased exfiltration.** The LLM summarizes or rewords source data before sending it out. Substring matching fails. See ADR-003. This is the single largest residual risk.
- **Encoded exfiltration.** Data is base64-encoded, zero-width-character-encoded, or otherwise transformed. Substring matching fails.
- **Compositional leaks.** The LLM takes one fact from the source and combines it with external context to construct a sink payload that contains no verbatim source substring.
- **Low-entropy secrets.** Short secrets (4-digit OTP, short passwords) fall below the minimum match threshold and are not detectable without unacceptable false positive rates.

### Out of the proxy's remit

- **LLM reasoning flaws.** Jailbreaks, refusals, hallucinations inside the model are not this proxy's problem.
- **Side channels.** Timing, resource usage, API call patterns leaking data.
- **Policy author errors.** A policy that allows what it should deny is not a proxy bug.
- **Denial of service.** A malicious policy or crafted input that slows the proxy. We rely on the single-user local threat model; the attacker cannot reach the proxy directly.

## Residual risks, ranked

1. **Paraphrased exfiltration** — high likelihood, high impact. Mitigation: future work on embedding-based or capability-token provenance (CaMeL direction).
2. **Encoded exfiltration** — medium likelihood, high impact. Mitigation: output content sanitization rules in policies (future work).
3. **Policy author error** — medium likelihood, medium impact. Mitigation: policy linting, policy test suite (possible Master's thesis extension).
4. **Short-secret exfiltration** — low likelihood, medium impact. Mitigation: a separate "secret pattern" rule category that matches regexes regardless of length (v1 backlog).
5. **Silent tracker state loss on crash** — low likelihood, low impact. Mitigation: fail-closed on crash means a restarted proxy denies everything until the session is rebuilt.

## What this document is not

This is not a vulnerability disclosure policy, a security audit, or a certification. It is a statement of what the proxy claims to do and what it explicitly does not claim to do. Users deploying this tool in real environments should read it before trusting it.
