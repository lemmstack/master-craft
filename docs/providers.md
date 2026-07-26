# Provider support

[Documentation home](README.md) · [Analysis model](analysis-model.md) ·
[Python integration](python-api.md)

Provider adapters perform authoritative, versioned validation for formats with a
real schema or activation contract. Generic Markdown still receives heuristic
lint, but an absence of schema findings means nothing unless an adapter claimed
the path.

## Supported standards

| Adapter | Pinned standard | Detected resources | Validation focus |
|---|---|---|---|
| `agents-md` | `agents.md@2026-07-25` | `AGENTS.md`, `AGENTS.override.md`, `CLAUDE.md`, `GEMINI.md`, `CONVENTIONS.md`, `.windsurfrules`, `.cursorrules` | Non-empty plain Markdown, headings, imperative guidance |
| `agent-skills` | `agentskills.io/specification@2026-07-25` | Provider-neutral `SKILL.md` | Required metadata, names, directory identity, field types and limits |
| `claude-code` | `claude-code@2026-07-25` | `.claude/` skills, agents, commands, rules, settings | Frontmatter, tools, modes, hooks, subagent fields |
| `cursor` | `cursor-rules@2026-07-25` | Any `.mdc` rule, normally `.cursor/rules/**` | Frontmatter types and activation reachability |
| `github-copilot` | `github-copilot@2026-07-25` | Copilot repository instructions, `*.instructions.md`, `*.prompt.md` | Scope, mode, tools, known fields |
| `mcp` | `modelcontextprotocol@2026-07-25` | Any `.mcp.json` or `mcp.json` | Strict JSON, transports, launch/connect fields, credential patterns |

Query the current installation rather than hard-coding this table in an
orchestrator:

```python
from aiharness.providers import supported_standards

for entry in supported_standards():
    print(entry["provider"], entry["standard"])
```

Third-party adapters appear in that result too.

## Adapter selection

```mermaid
flowchart TD
    A["Logical path and text"] --> B["Registered adapters by provider name"]
    B --> C["Claude Code"]
    C --> D["Cursor"]
    D --> E["GitHub Copilot"]
    E --> F["MCP"]
    F --> G["Open Agent Skills"]
    G --> H["Plain instruction files"]
    H --> I["Generic heuristic lint if unclaimed"]
```

The first adapter whose `detect(path, text)` returns a kind owns provider
validation. This makes `.claude/skills/x/SKILL.md` Claude-specific while
`skills/x/SKILL.md` uses the open Agent Skills contract.

Programmatically registered and entry-point adapters run before built-ins.
Registered ties are ordered by provider name, making selection independent of
import order.

## Forward compatibility

Unknown provider fields are reported as suppressible warnings with reduced
confidence. Required fields, malformed known values, invalid known-field types,
invalid JSON, and duplicate keys remain authoritative errors.

This distinction avoids blocking a repository merely because a provider
released a new field after the harness's dated schema snapshot. Verify an
unknown field against current provider documentation, then either update the
adapter or suppress the warning with a rationale.

## Plain instruction files

The `agents-md` convention is intentionally minimal. The adapter does not invent
frontmatter fields or mandatory section names.

| Condition | Result |
|---|---|
| Empty body | Error |
| YAML frontmatter | Warning because the convention is plain Markdown |
| No heading | Warning |
| No imperative guidance | Warning |

Nearest-file scoping semantics are implemented by consuming tools, not by this
validator. The harness validates each discovered file independently.

## Open Agent Skills

Any `SKILL.md` not claimed by a more-specific vendor adapter uses the open
Agent Skills adapter.

| Field | Contract |
|---|---|
| `name` | Required non-empty string; ≤64 characters; lowercase letters, digits, single hyphens |
| `description` | Required non-empty string; ≤1024 characters |
| Directory | Parent directory must match `name` |
| `license` | Optional string |
| `compatibility` | Optional string, 1–500 characters |
| `metadata` | Optional string-to-string mapping |
| `allowed-tools` | Optional space-separated string |

Missing/unparseable frontmatter and known-field violations are errors.

## Claude Code

Detection is path-scoped under `.claude`:

| Path | Kind | Frontmatter |
|---|---|---|
| `.claude/skills/**/SKILL.md` | `skill` | Optional; description recommended |
| `.claude/commands/**/*.md` | `command` | Optional; description recommended |
| `.claude/agents/**/*.md` | `agent` | Required with non-empty name and description |
| `.claude/rules/**/*.md` | `rule` | Optional |
| `.claude/settings.json`, `settings.local.json` | `settings` | Strict JSON |

The adapter validates, among other fields:

| Area | Checks |
|---|---|
| Skills/commands | String/boolean fields, tool lists, effort, context, shell, hooks, portable name, routing text length |
| Agents | Name format, tools, skills, model, permission mode, turn limit, memory, effort, isolation, color, MCP entries, hooks |
| Rules | `paths` as a string or list of strings |
| Settings | JSON shape and hook event structure |
| Hooks | Known event, matcher list, hook type, and type-specific required fields |

Recognized hook types are `command`, `http`, `mcp_tool`, `prompt`, and `agent`.
Command-hook script paths are additionally checked by repository analysis for
containment, existence, UTF-8, and syntax. Other hook types are schema-validated
but not executed or contacted.

## Cursor rules

A `.mdc` rule must have parseable frontmatter. The adapter understands:

| Field | Type |
|---|---|
| `description` | String |
| `globs` | Glob string or list of glob strings |
| `alwaysApply` | Boolean |

A rule with no `alwaysApply: true`, non-empty `globs`, or non-empty
`description` has no automatic selection path and is an error. A glob-attached
rule without a description is a warning because an agent cannot request it
outside a matching file context.

Manual `@rule` references are outside repository-wide reachability analysis.

## GitHub Copilot

| Kind | Detection | Contract |
|---|---|---|
| Repository instructions | `.github/copilot-instructions.md` | Non-empty plain Markdown; no frontmatter vocabulary |
| Path instructions | `*.instructions.md` | Optional `description`; `applyTo` string/list recommended |
| Reusable prompt | `*.prompt.md` | Optional `mode`, `model`, `tools`, `description`, `agent`, `argument-hint` |

Prompt `mode` may be `ask`, `edit`, or `agent`; `tools` must be a list of
strings. Missing `applyTo` is a warning because client scope would otherwise be
ambiguous.

## MCP configuration

The adapter recognizes both `mcpServers` and `servers` collections.

| Area | Checks |
|---|---|
| JSON | Syntax, duplicate keys, object root |
| Collections | Mapping from server names to objects |
| Transport | `stdio`, `http`, `sse`, or `streamable-http` |
| Startup | Stdio requires a command unless a URL is supplied |
| Remote connection | Remote transport requires a non-empty URL |
| Values | `args` list and `env` mapping shape |
| Secrets | Token/password/key-like env or header names with literal values |

Secret detection is a warning with confidence `0.7`, not a proof of credential
exposure. Environment references such as `${env:MY_TOKEN}` and `$GITHUB_TOKEN`
are intentionally not flagged.

## Generic and partially covered formats

| Format | Discovery | Provider schema |
|---|:---:|---|
| Generic Markdown prompts/agents/skills/references | ✓ | No; heuristic/repository analysis only |
| `.windsurfrules` | ✓ | Plain-instruction adapter |
| `.windsurf/rules/**/*.md` | ✓ | Not pinned |
| `GEMINI.md` | ✓ | Plain-instruction adapter |
| `.gemini/**/*.md` | ✓ | Not pinned |
| External URLs | Links recognized | Never fetched |

Coverage is bounded by installed adapters. Treat
`provider.name == "generic"` as explicit evidence that no provider schema was
applied.

## Add an adapter

An adapter object supplies four members:

```python
from aiharness.findings import Finding


class AcmeAdapter:
    provider = "acme"
    standard = "acme-rules@2026-07-25"

    def detect(self, path: str, text: str) -> str | None:
        return "rule" if path.endswith(".acme.md") else None

    def validate(self, path: str, text: str, kind: str) -> list[Finding]:
        if text.strip():
            return []
        return [
            Finding(
                rule_id="acme.rule.empty",
                severity="error",
                message="Acme rule is empty",
                analysis_type="schema",
                path=path,
                standard=self.standard,
                suppressible=False,
            )
        ]
```

Register in-process:

```python
from aiharness.providers import register_adapter

register_adapter(AcmeAdapter())
```

Or publish an entry point:

```toml
[project.entry-points."aiharness.providers"]
acme = "acme_harness.adapter:AcmeAdapter"
```

Entry points load once on first use. A plugin that fails to load emits a runtime
warning and is skipped so a broken optional package does not take down every
merge gate.
