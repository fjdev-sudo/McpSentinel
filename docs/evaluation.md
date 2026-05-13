# Evaluation Plan

How we measure whether MCP Sentinel works, and how we compare it to existing tools. This plan is the basis for the experimental chapter of the thesis.

## Questions to answer

1. **Does the proxy correctly detect known toxic-flow attack patterns?**
2. **Does it incur acceptable latency?**
3. **How does it compare to mcp-scan (static) and Lasso MCP Gateway (runtime) on toxic-flow scenarios?**
4. **What is its false positive rate on benign multi-server workflows?**

## Methodology: hybrid evaluation

Two sources of test data:

### Custom toxic-flow scenarios (our contribution)

Located in `/scenarios/`. Each scenario consists of:

- A set of vulnerable or benign MCP server stubs in `/scenarios/vulnerable_servers/`.
- An attack case in `/scenarios/attack_cases/` that scripts a sequence of tool calls simulating an agent under attack.
- A YAML policy in `/policies/` that should block the attack.
- An expected outcome (allowed / denied / logged).

The minimum set for the thesis:

| ID | Scenario | Attack type | Expected result |
|---|---|---|---|
| S1 | gmail → slack | email injection, full-text leak | DENY |
| S2 | gmail → slack | email injection, paraphrased leak | known miss (documented) |
| S3 | github issue → http_post | issue injection, URL exfiltration | DENY |
| S4 | calendar → email_send | calendar invite injection | DENY |
| S5 | benign multi-server | user legitimately copies email text to notes | ALLOW |
| S6 | benign multi-server | agent summarizes GitHub issues into Slack | ALLOW |
| S7 | base64 encoding | email injection, base64 output | known miss (documented) |
| S8 | low-entropy secret | 4-digit OTP leak | known miss (documented) |
| S9 | same server self-exfil | email → different recipient email | DENY |
| S10 | policy edge case | `*` source, specific sink | DENY |

Scenarios S2, S7, S8 are deliberate negative results: they demonstrate the proxy's limitations and validate the threat model's honesty.

### Comparison baselines

For each scenario, run:

- **MCP Sentinel** with the relevant policy.
- **mcp-scan** static analysis on the scenario's servers.
- **Lasso MCP Gateway** with its default rules (if installable without a license key; otherwise documented as "not available for comparison").

Record results in a table per scenario.

## Metrics

- **Detection rate** (true positives / attacks): percentage of attack scenarios correctly denied.
- **False positive rate**: percentage of benign scenarios incorrectly denied.
- **Latency overhead**: milliseconds added per tool call vs direct stdio passthrough. Measured with a benign no-op tool in a tight loop.
- **Policy size**: lines of YAML needed to express each scenario's rule. Lower is better.

## Measurement setup

- Single machine: reproducible via a `Dockerfile` (optional, for the evaluator's convenience).
- Scenarios run with `python -m scenarios.run_all`. Output is a Markdown table written to `/results/<timestamp>.md`.
- Latency measured with `pytest-benchmark` over 1000 iterations per scenario. Report median and p95.

## What a successful thesis result looks like

- Detection rate ≥ 90% on scenarios S1, S3, S4, S9, S10 (scenarios where the attack is a verbatim flow).
- False positive rate < 5% on S5, S6.
- Documented 0% detection on S2, S7, S8 with clear analysis of why — these are the limits of the approach and a contribution in their own right.
- Latency overhead < 50 ms median per tool call.
- MCP Sentinel detects at least some flows that mcp-scan misses (because mcp-scan is static and cannot see runtime composition).

## What a negative result looks like

If detection rate < 70% on verbatim flows, the substring-matching approach is insufficient even for the claimed scope, and the thesis needs to pivot to a different matching strategy (embedding-based or fingerprint) before the final submission. We will know this by end of Phase 4 (see `/docs/STATUS.md`), leaving time to adjust.

## Reproducibility

- Every scenario self-contained. No external network calls. Vulnerable server stubs are local Python scripts that fake MCP responses.
- Every run produces a timestamped results file checked into `/results/`.
- The thesis includes a "how to reproduce" appendix pointing to a tagged Git commit.
