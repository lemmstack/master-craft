# Configuration

[Documentation home](README.md) · [Analysis model](analysis-model.md) ·
[CLI reference](cli-reference.md)

Project configuration lives in `.aiharness.json`. The parser is strict:
duplicate keys, unknown keys, invalid numeric ranges, and wrong value types are
usage errors.

## Complete example

```json
{
  "resource_globs": [
    "AGENTS.md",
    ".claude/**/*.md",
    ".claude/settings.json",
    ".cursor/rules/**/*.mdc",
    ".github/**/*.instructions.md",
    ".github/**/*.prompt.md",
    ".mcp.json",
    "agents/**/*.md",
    "prompts/**/*.md",
    "skills/**/SKILL.md",
    "references/**/*.md"
  ],
  "neutral_band": 1.0,
  "new_resource_min_score": 70,
  "policies": {
    "release-critical": {
      "min_score": 90,
      "fail_on": "mixed",
      "require_valid": true
    }
  },
  "resources": {
    "prompts/**/*.md": {
      "must_contain": ["Return JSON"],
      "must_not_contain": ["TODO"],
      "must_match": ["(?im)^## output contract$"],
      "must_not_match": ["(?i)lorem ipsum"],
      "required_sections": ["Output Contract"],
      "max_tokens": 2000,
      "min_score": 75,
      "policy": "default"
    },
    "agents/release-reviewer.md": {
      "required_sections": ["Rules", "Checks"],
      "policy": "release-critical"
    }
  }
}
```

## Top-level fields

| Field | Type | Default | Meaning |
|---|---|---|---|
| `resource_globs` | Array of non-empty strings | Built-in multi-provider globs | Files discovered by `ci` and `graph` |
| `resources` | Object keyed by exact path or glob | `{}` | Type hints, exact assertions, and policy selection |
| `neutral_band` | Finite number ≥ 0 | `1.0` | Total-score delta treated as neutral |
| `new_resource_min_score` | Number from 0 to 100 | `70` | Default policy floor, including new resources |
| `policies` | Object keyed by profile name | `{}` | Custom policy profiles |

Setting `resource_globs` replaces the defaults; it does not append to them.
Include every provider/resource family the project wants discovered.

`neutral_band` is applied by `ci`. The standalone `compare` command currently
uses its built-in `1.0` band; Python callers can pass `neutral_band` directly.

## Built-in discovery

The default list covers:

| Family | Representative patterns |
|---|---|
| Standing instructions | root and nested `AGENTS.md`, `AGENTS.override.md`, `CLAUDE.md`, `GEMINI.md`, `CONVENTIONS.md` |
| Cursor | `.cursor/rules/**/*.mdc`, `.cursorrules` |
| Copilot | `copilot-instructions.md`, `*.instructions.md`, `*.prompt.md` |
| Windsurf and Gemini | `.windsurf/rules/**/*.md`, `.windsurfrules`, `.gemini/**/*.md` |
| MCP | root and nested `.mcp.json`, `mcp.json` |
| Agent Skills and Claude Code | `.agents/skills`, `.claude/skills`, agents, commands, rules, settings |
| Generic resources | `agents/**/*.md`, `prompts/**`, `skills/**/SKILL.md`, `references/**/*.md` |

Discovery does not guarantee provider schema coverage. Use
`supported_standards()` or the [provider matrix](providers.md) to distinguish a
pinned adapter from generic lint.

## Policies

| Profile | `min_score` | `fail_on` | `require_valid` |
|---|---:|---|---|
| `default` | 70 | `degraded` | `true` |
| `strict` | 85 | `mixed` | `true` |
| `advisory` | 0 | `never` | `false` |

Custom policy fields:

| Field | Allowed values | Effect |
|---|---|---|
| `min_score` | 0–100 | Absolute candidate score floor |
| `fail_on` | `degraded`, `mixed`, `never` | Which comparison verdicts fail the command |
| `require_valid` | Boolean | Whether authoritative and critical validity failures block |

A custom profile may provide only the fields it changes; omitted fields inherit
the built-in default profile. A custom profile can use a built-in name to
override it for this configuration.

If a resource spec does not name a policy, the effective default uses
`new_resource_min_score` as its floor. A spec-level `min_score` is an exact
expectation check; it does not replace the named policy floor.

## Resource specs

| Field | Type | Check |
|---|---|---|
| `type` | `agent`, `skill`, `prompt`, `reference`, `config` | Accepted and validated metadata; currently not forwarded to CLI analysis |
| `must_contain` | Array of strings | Each literal must occur, case-sensitive |
| `must_not_contain` | Array of strings | Each literal must be absent, case-sensitive |
| `must_match` | Array of regex strings | Each regular expression must match |
| `must_not_match` | Array of regex strings | Each regular expression must not match |
| `required_sections` | Array of strings | Exact normalized heading name must exist, case-insensitive |
| `max_tokens` | Positive integer | Approximate `chars / 4` token count must not exceed limit |
| `min_score` | Number from 0 to 100 | Current scorecard must meet the exact floor |
| `policy` | Non-empty profile name | Selects a built-in or custom policy |

Regex patterns are limited to 500 characters and each search has a 0.05-second
timeout. A timeout or invalid regex is a failed expectation, not a crash.

For current CLI behavior, use conventional repository paths or the
single-resource `--type` option when detection needs an override. `ci` does not
currently apply a spec's `type` field to analysis.

## Matching precedence

```mermaid
flowchart TD
    A["Repository-relative path"] --> B{"Exact key exists?"}
    B -->|Yes| C["Use exact spec"]
    B -->|No| D["Collect matching globs"]
    D --> E{"Any match?"}
    E -->|No| F["No exact expectations"]
    E -->|Yes| G["Use most-specific glob"]
```

Exact paths always win. Glob specificity is deterministic:

1. fewer wildcard operators;
2. more literal characters;
3. more path segments;
4. pattern text as the final tie-breaker.

This prevents a broad pattern such as `**/*.md` from silently weakening a
narrow profile such as `agents/*.md`.

## New and changed resources

| Resource state | Applied checks |
|---|---|
| New | Provider/repository validity, policy floor, matching expectations |
| Changed | Differential direction, absolute candidate policy, matching expectations |
| Deleted | Reported by `ci`, then skipped |
| No matching spec | Still subject to provider/repository validity and default policy; `ci` warns |

A new file cannot pass solely because no expectation spec matches it.

## Inline suppressions

Suppress a review-level rule in the resource itself:

```markdown
<!-- aiharness-ignore efficiency.filler reason="provider-mandated phrase" -->
<!-- aiharness-ignore clarity.hedging reason="conditional branch" expires="2026-12-31" -->
```

Suppressions require a rationale. They cannot suppress authoritative errors or
critical validity, and they do not affect change direction. Expiry is enforced
only by API calls that provide an `as_of` date; the standard CLI does not supply
one.

List valid IDs before adding a suppression:

```bash
aiharness rules
aiharness rules --json > rule-catalog.json
```

## Alternate config and logical path

All single-resource commands accept `--config PATH`. `ci` and `graph` use
`REPO/.aiharness.json` unless an explicit config is supplied.

`--resource-name` changes config lookup and report labeling. `compare` also uses
it as the logical path for provider/type alignment. For `analyze` and `check`,
pass `--type` as well when the physical path would be detected incorrectly.
