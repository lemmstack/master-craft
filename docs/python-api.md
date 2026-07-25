# Python integration

[Documentation home](README.md) · [Provider support](providers.md) ·
[Behavioral evaluation](behavioral-evaluation.md)

The package exposes typed, dictionary-returning entry points for orchestrators.
Static analysis does not require a CLI, network, or provider SDK.

```python
from aiharness import evaluate_change, review_resource, run_expectations
```

The distribution includes `py.typed`.

## Entry points

| Function | Purpose |
|---|---|
| `review_resource()` | Analyze one current resource |
| `evaluate_change()` | Compare baseline and candidate revisions |
| `run_expectations()` | Run exact assertions only |

These functions do not load `.aiharness.json`. Pass an already resolved `spec`,
score floor, and validity policy. The CLI owns config discovery and glob
selection.

## Review one resource

```python
from aiharness import review_resource

result = review_resource(
    text=prompt_text,
    name="prompts/summarize.md",
    resource_type="prompt",
    spec={
        "must_contain": ["three bullet points"],
        "max_tokens": 2000
    },
    min_score=70,
    require_valid=True,
    policy_name="default"
)
```

Signature:

```python
review_resource(
    path: str | None = None,
    text: str | None = None,
    name: str | None = None,
    resource_type: str | None = None,
    spec: dict | None = None,
    min_score: float = 70.0,
    require_valid: bool = True,
    policy_name: str = "default",
) -> dict
```

Pass either `path` or `text`; if both are supplied, `text` takes precedence.
Use `name` with in-memory text so type/provider detection and reports use the
repository-relative identity.

Key result fields:

| Field | Contents |
|---|---|
| `provider` | Adapter name, standard, and provider resource kind |
| `findings` | Structured provider/repository/offload findings |
| `validation_errors` | All authoritative error rule IDs |
| `schema_errors`, `repository_errors` | Error IDs split by layer |
| `scorecard` | Total, grade, validity, metrics, tokens, suppressions |
| `checks`, `checks_passed` | Exact assertion results |
| `policy` | Effective floor/validity decision and failures |
| `passed` | Checks and policy both pass |
| `report_markdown` | Deterministic human report |

## Compare revisions

```python
from aiharness import evaluate_change

result = evaluate_change(
    baseline_text=old_text,
    candidate_path="prompts/summarize.md",
    name="prompts/summarize.md",
    spec={"required_sections": ["Output"]},
    neutral_band=1.0,
    min_score=70,
    require_valid=True,
    policy_name="default"
)

if result["direction"] == "degraded":
    route_to_reviewer(result)
if result["verdict"] == "degraded":
    block_merge(result["gate"])
```

Signature:

```python
evaluate_change(
    baseline_text: str | None = None,
    candidate_text: str | None = None,
    baseline_path: str | None = None,
    candidate_path: str | None = None,
    name: str | None = None,
    resource_type: str | None = None,
    spec: dict | None = None,
    neutral_band: float = 1.0,
    min_score: float = 70.0,
    require_valid: bool = True,
    policy_name: str = "default",
) -> dict
```

Supply one baseline source and one candidate source. `name` should be the same
logical repository path for both revisions.

Additional comparison fields:

| Field | Contents |
|---|---|
| `baseline`, `candidate` | Full scorecards |
| `direction` | Relative movement |
| `verdict` | Candidate policy decision |
| `gate` | First non-compensable gate |
| `total_delta`, `uncapped_delta`, `unsuppressed_delta` | Different score movements |
| `metric_deltas` | Per-metric baseline, candidate, delta, and weight |
| `improvements`, `regressions` | Metric IDs moving by at least 5 points |
| `critical_regressions`, `resolved_criticals` | Critical validity changes |
| `introduced_validation_errors`, `resolved_validation_errors` | Authoritative changes |
| `schema_regressions`, `repository_regressions` | Introduced errors by layer |
| `analysis_context` | Logical path, aligned base directory, and detected types |
| `comparable` | Whether both scorecards used the same resource type |

When either revision comes from a path, comparison shares its containing
directory with both sides for relative link and script checks. With two
in-memory texts there is no filesystem context, so repository checks requiring
disk access do not run.

## Exact expectations only

```python
from aiharness import run_expectations

result = run_expectations(
    text=output,
    name="output.md",
    resource_type="prompt",
    spec={
        "must_match": [r"(?m)^## Result$"],
        "must_not_contain": ["TODO"]
    }
)
```

The return shape is:

```json
{
  "passed": true,
  "checks": [
    {
      "id": "must_not_contain[0]",
      "passed": true,
      "message": "does not contain 'TODO'"
    }
  ]
}
```

## Versioned JSON envelope

The Python entry points return payload dictionaries. CLI JSON wraps those
payloads at the top level:

```python
from aiharness.schema import check_compatible, envelope

document = envelope("analysis", result)
assert check_compatible(document, expected_major=1)
```

```json
{
  "schema_version": "1.0.0",
  "schema": "https://aiharness.dev/schema/v1",
  "kind": "analysis"
}
```

| Release change | Contract |
|---|---|
| Patch/minor | May add fields; consumers must ignore unknown keys |
| Major | May remove, rename, or change field meaning |

Document kinds are `analysis`, `change`, `ci`, `graph`, `behavioral`,
`expectations`, `determinism`, and `rules`.

## Structured findings

For lower-level composition:

```python
from aiharness.detect import resource_from_text
from aiharness.orchestrator import structured_findings

resource = resource_from_text(".mcp.json", mcp_json, type_override="config")
provider, findings = structured_findings(resource)
```

`structured_findings()` applies provider validation, script/offload analysis,
and active suppressions for suppressible findings. It returns `Finding` objects;
call `finding.as_dict()` for serialization.

## Resource-type detection

Type detection and provider detection are separate. Type controls heuristic
weights; provider controls authoritative schema validation.

Type precedence:

| Order | Path/content condition | Type |
|---:|---|---|
| 1 | Claude `settings.json` / `settings.local.json` | `config` |
| 2 | `.mcp.json` / `mcp.json` | `config` |
| 3 | Known instruction basename such as `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` | `prompt` |
| 4 | `.mdc`, `*.instructions.md`, `*.prompt.md` | `prompt` |
| 5 | Vendor rule directory | `prompt` |
| 6 | `SKILL.md` / `SKILL.yaml` | `skill` |
| 7 | Nearest semantic directory: reference, agent, prompt/command, skill | Matching type |
| 8 | YAML frontmatter present | `agent` |
| 9 | Markdown heading present | `reference` |
| 10 | Fallback | `prompt` |

Reference directories take precedence over an outer `skills` directory, so
`skills/deploy/references/rollback.md` is a reference.

Use `resource_from_text(..., type_override=...)` or public API
`resource_type=...` when a project uses unconventional paths.

## Repository API

```python
from aiharness.expectations import load_config
from aiharness.repograph import analyze_repository, compare_repositories

config = load_config(".aiharness.json")
report = analyze_repository(".", config.resource_globs, max_depth=3)

for finding in report.findings:
    print(finding.rule_id, finding.severity)
```

`compare_repositories(baseline, candidate)` accepts two already-built
`RepoGraphReport` values. The CLI additionally handles Git merge-base
resolution and temporary worktrees.

## Behavioral API

The behavioral library accepts a caller-supplied model function and optional
cached judge:

```python
from aiharness.behavioral import TaskCase, run_behavioral_eval

result = run_behavioral_eval(
    baseline_instructions=old,
    candidate_instructions=new,
    tasks=[TaskCase(id="case-1", input=task, assertions=checks)],
    model_fn=record_or_replay,
    provenance=provenance,
    decision_rule="auto"
)
```

The caller owns model access, retry policy, sampling, rate limits, and transcript
storage. See [Behavioral evaluation](behavioral-evaluation.md).

## Provider registry

```python
from aiharness.providers import (
    active_adapters,
    register_adapter,
    supported_standards,
)

register_adapter(MyAdapter())
```

Registered adapters run before built-ins. Package-based discovery uses the
`aiharness.providers` entry-point group. See [Provider support](providers.md#add-an-adapter)
for the adapter protocol and example.

## Integration guidance

- Pin the schema major before routing on payload fields.
- Route on `rule_id`, `severity`, `analysis_type`, and `gate`, not display text.
- Persist provider `standard` with findings so later audits know the schema
  snapshot used.
- Pass a stable repository-relative `name` for in-memory comparisons.
- Treat `provider.name == "generic"` as no provider schema coverage.
- Keep `direction` distinct from `verdict`.
- Do not interpret `scorecard.total` when `scored` is false.
- Store behavioral provenance and instruction digests with every recording.
