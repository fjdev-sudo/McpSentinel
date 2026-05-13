# ADR-004: YAML policy language with fixed primitives

## Status

Accepted, 2026-04.

## Context

Policy rules must be:

1. Readable by security engineers without code knowledge.
2. Expressive enough to cover real toxic-flow patterns.
3. Statically analyzable (validated at load time).
4. Not Turing-complete — no logic bombs in policies.

Options:
- **YAML + fixed primitives**: declarative, limited to a known set of operators.
- **Custom DSL**: small purpose-built language, parsed with a lexer/parser.
- **Python hooks**: policies are Python functions.
- **OPA / Rego**: Open Policy Agent.

## Decision

YAML with a fixed set of primitives. Schema validated with Pydantic at load time.

Supported primitives in v1:

- `source`: provenance server name, list of names, or `"*"`.
- `sink`: target `server.tool`, list, or `"*"`.
- `action`: `allow | deny | log_only`.
- Rule composition: list of rules evaluated in order; first match wins. Default action is configurable at policy level (`allow` or `deny`).

Example:

```yaml
version: 1
default: allow
rules:
  - name: no_gmail_to_slack
    source: gmail
    sink: slack.*
    action: deny

  - name: log_any_github_write
    source: "*"
    sink: github.create_*
    action: log_only
```

## Consequences

**Positive**
- Readable, greppable, diffable.
- Static validation catches typos before runtime.
- Not Turing-complete — impossible to create a DoS in a policy.
- Easy to document with examples.

**Negative**
- Less expressive than a full DSL or Python hooks. Complex conditions (e.g., time-based rules) require extending primitives.
- Accepted: primitives expand as needed; YAML's rigidity is a feature.

## Alternatives rejected

- **Custom DSL**: too much implementation cost (lexer, parser, error reporting) for a thesis.
- **Python hooks**: arbitrary code execution risk; harder to defend academically.
- **OPA/Rego**: powerful but requires users to learn Rego and pulls in a heavy dependency. Over-engineered for v1.
