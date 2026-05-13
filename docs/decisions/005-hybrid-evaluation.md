# ADR-005: Hybrid evaluation — custom scenarios plus mcp-scan comparison

## Status

Accepted, 2026-04.

## Context

The thesis must demonstrate that the proxy works. Options:

1. **Own scenarios only**: build a suite of toxic-flow test cases and report detection rates on them.
2. **Existing benchmark only**: run AgentDojo or similar, report results.
3. **Hybrid**: build custom scenarios that target toxic flows specifically, and compare against an existing tool (mcp-scan) on those same scenarios.

AgentDojo is the closest existing benchmark but targets prompt injection in general rather than MCP toxic flows specifically. Running AgentDojo as-is does not let the contribution stand out. Running only custom scenarios is weak because it looks self-serving (we built the tests we pass).

## Decision

Hybrid evaluation:

- Build a minimum of 10 toxic-flow scenarios in `/scenarios/` that include both positive cases (attacks that should be blocked) and negative cases (benign workflows that should not be blocked).
- Include deliberate known-miss scenarios (paraphrased exfiltration, base64 encoding, short secrets) to validate the threat model's honesty.
- Run mcp-scan (static) on the same scenarios as a baseline comparison.
- Attempt Lasso MCP Gateway comparison if it is installable without a license; document as "not available" otherwise.
- Report detection rate, false positive rate, and latency overhead per scenario and aggregated.

Details in `/docs/evaluation.md`.

## Consequences

**Positive**
- Scenarios are reproducible and under our control.
- Comparison with mcp-scan is apples-to-apples on toxic flows specifically.
- Known-miss scenarios make the evaluation honest and defensible.
- The scenario suite itself becomes a secondary contribution — a benchmark that follow-up work can use.

**Negative**
- Building 10+ vulnerable server stubs takes real time (one of Phase 4's weeks).
- Scenarios reflect the author's understanding of toxic flows and may miss real-world classes the author hasn't thought of. Partially mitigated by basing scenarios on published attacks (Invariant Labs blog posts, CyberArk reports, Pillar Security advisories).

## Alternatives rejected

- **AgentDojo only**: wrong target (prompt injection, not toxic flows specifically). Would not showcase the contribution.
- **Own scenarios only**: self-serving, weakens the defense.
