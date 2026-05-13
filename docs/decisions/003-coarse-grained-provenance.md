# ADR-003: Per tool-response provenance with substring matching

## Status

Accepted, 2026-04.

## Context

To detect toxic flows we must track where data came from. Three granularity options:

1. **Token-level**: tag every token with its source. Requires LLM internals access. Not feasible for a black-box proxy.
2. **Field-level**: tag every JSON field of every tool response. Requires custom content representation that propagates through the LLM's context.
3. **Per tool-response (whole-message)**: treat each tool response as an opaque blob; tag the whole thing.

Option 3 is feasible for a proxy. Its real challenge is detection: the LLM may rephrase, summarize, or translate data before passing it to another tool. Strict whole-message matching misses almost every real attack. Fuzzy matching is required.

Options for fuzzy matching:

- **Substring match**: look for chunks of source text inside outgoing arguments.
- **Embedding similarity**: compute embeddings, measure cosine distance.
- **Fingerprint / n-gram hashing**: classical plagiarism-detection approach.

## Decision

v1 uses **per tool-response provenance with substring matching at a configurable minimum length** (default 30 characters).

Rationale:
- Deterministic, fast, explainable — critical for academic defense.
- 30-character minimum prevents false positives on common words.
- LLMs tend to preserve verbatim chunks of source text when quoting, especially for structured content (emails, URLs, code snippets) — the cases we most care about.
- Embedding-based matching is a natural v2 research direction and is called out in future work.

## Consequences

**Positive**
- Simple implementation, fast evaluation, no ML dependencies.
- Every decision is explainable: "this 47-character chunk from gmail response appeared verbatim in the slack message."
- Leaves natural extensions for Master's work.

**Negative**
- **Misses paraphrased exfiltration.** If the LLM summarizes the email as "Alice said she got the check," substring matching fails. Known and documented.
- Sensitive to the threshold. Too low → false positives. Too high → misses short secrets (e.g. OTP codes).
- Not effective against encoded exfiltration (base64, unicode tricks). Documented.

These are acknowledged in the threat model and measured in the evaluation.

## Future work (for Master's)

- Embedding-based provenance matching.
- Field-level tracking via custom tool-response wrappers (requires client cooperation).
- Integration with CaMeL-style capability tokens for provenance that survives LLM processing.
