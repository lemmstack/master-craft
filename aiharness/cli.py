"""aiharness command-line interface.

Subcommands:

- ``analyze``     — review one resource (initial creation)
- ``compare``     — verdict for a change (baseline file or git ref)
- ``check``       — run declared expectation checks only
- ``prove``       — empirically prove analysis determinism
- ``graph``       — repository-level reference graph analysis
- ``behavioral``  — replay recorded model outputs to compare task
  performance between two revisions
- ``discriminate`` — measure what each layer can decide, over a corpus
  whose pairs are labelled from something other than the score
- ``ci``          — evaluate every changed resource vs a git base ref

Exit codes: 0 success, 1 quality gate failed (degraded verdict, failed
checks, or non-determinism), 2 usage/environment error.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

from aiharness import __version__
from aiharness.determinism import prove_determinism
from aiharness.expectations import load_config, policy_for_path, spec_for_path
from aiharness.gitdiff import changed_files, git_show, resolve_comparison_base
from aiharness.orchestrator import evaluate_change, review_resource, run_expectations
from aiharness.report import render_code_quality, render_junit, render_sarif
from aiharness.report.evaluation import (
    behavioral_gate,
    reports_from_behavioral,
    reports_from_triggering,
)
from aiharness.report.model import (
    ReportItem,
    ResourceReport,
    all_items,
    items_from_result,
)
from aiharness.discriminate import MIN_PAIRS_PER_FAMILY
from aiharness.bundle import INTEGRITY_SCOPE, build_bundle
from aiharness.summary import build_summary, gate_decision, render_text
from aiharness.schema import envelope
from aiharness.stats import DEFAULT_ALPHA
from aiharness.triggering import (
    COLLISION_THRESHOLD,
    DEFAULT_CATALOG_EXCLUDES,
    catalog_coverage,
)

OK, GATE_FAILED, USAGE_ERROR = 0, 1, 2


def _print_json(payload: dict) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _spec_and_policy(config_path: Optional[str], lookup_path: str):
    cfg = load_config(config_path or ".aiharness.json")
    return spec_for_path(cfg, lookup_path), policy_for_path(cfg, lookup_path)


def _cmd_analyze(args) -> int:
    lookup = args.resource_name or args.path
    spec, policy = _spec_and_policy(args.config, lookup)
    policy = _selected_policy(policy, getattr(args, "policy", None))
    result = review_resource(
        path=args.path,
        resource_type=args.type,
        spec=spec,
        min_score=policy["min_score"],
        require_valid=policy["require_valid"],
        policy_name=policy["name"],
        # Dropped here exactly as it was dropped in the repository-wide
        # path: a resource configured `policy: strict` was reviewed with
        # the default `report`, so the semantic layer's `inconclusive`
        # never became a refusal and `analyze --policy strict` was strict
        # in name only.
        on_inconclusive=policy["on_inconclusive"],
    )
    result["summary"] = build_summary(result, path=lookup)
    if args.json:
        _print_json(envelope("analysis", result))
    elif getattr(args, "summary", False):
        print(render_text(result["summary"]))
    else:
        print(result["report_markdown"], end="")
    if getattr(args, "bundle", None):
        build_bundle(
            result,
            kind="analysis",
            candidate_text=Path(args.path).read_text(encoding="utf-8"),
        ).write(args.bundle)
    # The shared gate, not `result["passed"]`. The two disagreed whenever a
    # declared expectation failed: `passed` folds in `checks_passed` and
    # `gate_decision` did not, so `analyze --json` reported
    # `summary.gate.decision == "pass"` on a resource this command exited 1
    # on. That is G-09 broken exactly the way A-15 caught it for `compare`.
    passed = _passed_by_policy(result, policy, None)
    _report_result(args, lookup, result, passed)
    return OK if passed else GATE_FAILED


def _cmd_compare(args) -> int:
    if not args.baseline and not args.git_base:
        print("error: provide --baseline PATH or --git-base REF", file=sys.stderr)
        return USAGE_ERROR
    lookup = args.resource_name or args.path
    if args.baseline:
        baseline_text = Path(args.baseline).read_text(encoding="utf-8")
    else:
        rel = os.path.relpath(os.path.abspath(args.path), os.path.abspath(args.repo))
        shown = git_show(args.repo, args.git_base, rel)
        if shown is None:
            print(
                f"error: {rel!r} not found at ref {args.git_base!r}", file=sys.stderr
            )
            return USAGE_ERROR
        baseline_text = shown
    spec, policy = _spec_and_policy(args.config, lookup)
    policy = _selected_policy(policy, getattr(args, "policy", None))
    result = evaluate_change(
        baseline_text=baseline_text,
        candidate_path=args.path,
        name=lookup,
        resource_type=args.type,
        spec=spec,
        min_score=policy["min_lint_score"],
        require_valid=policy["require_valid"],
        policy_name=policy["name"],
        on_inconclusive=policy["on_inconclusive"],
        require_bound_evidence=policy["require_bound_evidence"],
    )
    result["summary"] = build_summary(
        result, path=lookup, fail_on=args.fail_on or policy["fail_on"]
    )
    if args.json:
        _print_json(envelope("change", result))
    elif getattr(args, "summary", False):
        print(render_text(result["summary"]))
    else:
        print(result["report_markdown"], end="")
    if args.gap_ledger:
        from aiharness.gaps import GapLedger

        GapLedger.update_file(args.gap_ledger, result["gaps"])
    if getattr(args, "bundle", None):
        build_bundle(
            result,
            kind="change",
            baseline_text=baseline_text,
            candidate_text=Path(args.path).read_text(encoding="utf-8"),
        ).write(args.bundle)
    passed = _passed_by_policy(result, policy, args.fail_on)
    _report_result(args, lookup, result, passed)
    return OK if passed else GATE_FAILED


def _selected_policy(policy: dict, override: Optional[str]) -> dict:
    """Let ``--policy NAME`` pick a built-in profile explicitly."""
    if not override:
        return policy
    from aiharness.expectations import BUILTIN_POLICIES, _normalize_policy

    if override not in BUILTIN_POLICIES:
        raise SystemExit(
            f"error: unknown policy {override!r}; known: "
            f"{sorted(BUILTIN_POLICIES)}"
        )
    chosen = _normalize_policy(dict(BUILTIN_POLICIES[override]))
    chosen["name"] = override
    return chosen


def _passed_by_policy(result: dict, policy: dict, fail_on_override) -> bool:
    """One decision, shared by the exit code, the console, and the reports.

    Delegates to :func:`aiharness.summary.gate_decision`, which is the
    single implementation G-09 requires. This helper used to compute the
    gate itself, and an API consumer reading ``policy_decision`` could
    therefore see ``pass`` where the CLI exited 1 — the disagreement the
    A-15 acceptance test exists to catch.
    """
    return (
        gate_decision(result, fail_on_override or policy["fail_on"])["decision"]
        != "fail"
    )


def _cmd_verify(args) -> int:
    """Re-verify a result bundle offline.

    Exits 2 on a bundle that cannot be read and 1 on one that verifies
    badly. The distinction matters to a reviewer: the first is their
    mistake, the second is a finding.
    """
    from aiharness.bundle import BundleError, verify_bundle

    try:
        result = verify_bundle(args.path)
    except BundleError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR
    if args.json:
        _print_json(envelope("verification", {"result": result.as_dict()}))
    else:
        print("OK" if result.ok else "FAILED")
        print(f"  entries checked: {result.entries_checked}")
        print(f"  declared sha256: {result.bundle_sha256}")
        if result.computed_sha256 != result.bundle_sha256:
            print(f"  computed sha256: {result.computed_sha256}")
        for failure in result.failures:
            print(f"  - {failure}")
        print(f"  scope: {INTEGRITY_SCOPE}")
    return OK if result.ok else GATE_FAILED


def _cmd_check(args) -> int:
    lookup = args.resource_name or args.path
    spec, _ = _spec_and_policy(args.config, lookup)
    if spec is None:
        if args.json:
            _print_json(
                envelope("expectations", {"passed": True, "checks": [], "declared": False})
            )
        else:
            print(f"No expectations declared for {lookup}")
        return OK
    result = run_expectations(path=args.path, resource_type=args.type, spec=spec)
    if args.json:
        _print_json(envelope("expectations", result))
    else:
        for check in result["checks"]:
            status = "PASS" if check["passed"] else "FAIL"
            print(f"[{status}] {check['id']} — {check['message']}")
    _report_result(args, lookup, result, result["passed"])
    return OK if result["passed"] else GATE_FAILED


def _cmd_prove(args) -> int:
    proof = prove_determinism(
        lambda: review_resource(path=args.path, resource_type=args.type),
        runs=args.runs,
    )
    if args.json:
        _print_json(envelope("determinism", proof.as_dict()))
    else:
        status = "DETERMINISTIC" if proof.deterministic else "NON-DETERMINISTIC"
        print(f"{status}: {proof.runs} runs of the full analysis pipeline")
        for i, h in enumerate(proof.hashes, 1):
            print(f"  run {i}: sha256 {h}")
    return OK if proof.deterministic else GATE_FAILED


def _github_annotations_enabled() -> bool:
    return os.environ.get("GITHUB_ACTIONS", "").lower() == "true"


def _append_step_summary(lines: List[str]) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")


def _evaluate_new_resource(abs_path, rel, spec, cfg):
    """Policy gate for a resource with no baseline: validity, schema
    errors, and a score floor apply even when no expectation spec
    matches — a new resource can never pass CI merely because it is
    unconfigured."""
    from aiharness.expectations import policy_for_path

    policy = policy_for_path(cfg, rel)
    result = review_resource(
        path=abs_path,
        spec=spec,
        min_score=policy["min_score"],
        require_valid=policy["require_valid"],
        policy_name=policy["name"],
    )
    card = result["scorecard"]
    score = (
        f"lint score {card['lint_score']:.1f} (advisory"
        if card.get("scored", True)
        else "not scored (no applicable metrics"
    )
    line = f"{rel}: NEW RESOURCE — {score}, policy {policy['name']})"
    ok = True
    if result["validation_errors"] and policy["require_valid"]:
        line += " — validation errors: " + ", ".join(result["validation_errors"])
        ok = False
    if not card["valid"] and policy["require_valid"]:
        ids = ", ".join(f["id"] for f in card["critical_failures"])
        line += f" — INVALID ({ids})"
        ok = False
    elif card.get("scored", True) and card["total"] < policy["min_score"]:
        line += f" — below the new-resource floor ({policy['min_score']:.1f})"
        ok = False
    if not result["checks_passed"]:
        line += " — expectation checks FAILED"
        ok = False
    if spec is None:
        line += " — warning: no expectation spec matches this path"
    return ok, line, result


def _new_resource_report(rel, ok, line, result) -> ResourceReport:
    card = result["scorecard"]
    return ResourceReport(
        path=rel,
        status="new",
        passed=ok,
        verdict="passed" if ok else "degraded",
        direction="new",
        gate=None if ok else "policy_failure",
        score=card["total"],
        quality_decision=result.get("quality_decision"),
        scored=card.get("scored", True),
        items=items_from_result(rel, result),
        messages=[line],
    )


def _change_report(rel, result, is_failure, line) -> ResourceReport:
    card = result["candidate"]
    return ResourceReport(
        path=rel,
        status="changed",
        passed=not is_failure,
        direction=result["direction"],
        verdict=result["verdict"],
        gate=result["gate"],
        score=card["total"],
        quality_decision=result.get("quality_decision"),
        scored=card.get("scored", True),
        items=items_from_result(rel, result),
        messages=[line],
    )


def _decode_error_report(rel, line) -> ResourceReport:
    return ResourceReport(
        path=rel,
        status="unreadable",
        passed=False,
        verdict="degraded",
        gate="encoding_failure",
        items=[
            ReportItem(
                path=rel,
                rule_id="repo.encoding.not-utf8",
                severity="error",
                message="file is not valid UTF-8",
                analysis_type="repository",
                remediation="Re-encode the file as UTF-8",
            )
        ],
        messages=[line],
    )


def _emit_reports(args, resources: List[ResourceReport]) -> None:
    """Write any requested interchange-format artifacts.

    All three are derived from the same in-memory result, so a pipeline
    gets SARIF for code scanning, Code Quality for GitLab merge requests,
    and JUnit for the test widget from a single analysis pass.
    """
    items = all_items(resources)
    renderers: List[Tuple[str, Callable[[Any], str], Any]] = [
        ("sarif", render_sarif, items),
        ("code_quality", render_code_quality, items),
        ("junit", render_junit, resources),
    ]
    for attribute, renderer, payload in renderers:
        destination = getattr(args, attribute, None)
        if not destination:
            continue
        path = Path(destination)
        if path.parent != Path(""):
            path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(renderer(payload), encoding="utf-8")


def _report_result(args, path: str, result: dict, passed: bool) -> None:
    """Emit interchange artifacts for a single-resource command."""
    card = result.get("scorecard") or result.get("candidate") or {}
    _emit_reports(
        args,
        [
            ResourceReport(
                path=path,
                status="analyzed",
                passed=passed,
                direction=result.get("direction"),
                verdict=result.get("verdict"),
                gate=result.get("gate"),
                score=card.get("total"),
                quality_decision=result.get("quality_decision"),
                scored=card.get("scored", True),
                items=items_from_result(path, result),
            )
        ],
    )


def _annotate_findings(rel, findings) -> None:
    for f in findings:
        if f["severity"] != "error":
            continue
        location = f"file={rel}"
        if f.get("line"):
            location += f",line={f['line']}"
        print(f"::error {location}::{f['rule_id']}: {f['message']}")


def _cmd_ci(args) -> int:
    config_path = args.config or os.path.join(args.repo, ".aiharness.json")
    cfg = load_config(config_path)
    use_merge_base = not args.no_merge_base
    # The baseline used to read file content must be the same revision the
    # change set was computed from, or a file could be diffed against a
    # revision it was never compared to.
    base_rev, used_merge_base = (
        resolve_comparison_base(args.repo, args.base)
        if use_merge_base
        else (args.base, False)
    )
    try:
        changed = changed_files(
            args.repo, args.base, cfg.resource_globs, use_merge_base=use_merge_base
        )
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR
    if use_merge_base and not used_merge_base:
        print(
            f"warning: no merge base between {args.base!r} and HEAD "
            "(shallow clone or unrelated histories); comparing against the "
            "ref directly, so commits landed on the base branch may be "
            "attributed to this change. Fetch with full history to fix.",
            file=sys.stderr,
        )
    if not changed:
        if args.json:
            _print_json(
                envelope(
                    "ci",
                    {
                        "base": args.base,
                        "base_revision": base_rev,
                        "used_merge_base": used_merge_base,
                        "passed": True,
                        "resources": [],
                    },
                )
            )
        else:
            print(f"No changed AI resources vs {args.base}.")
        _emit_reports(args, [])
        return OK

    annotations = _github_annotations_enabled() and not args.json
    summary = [f"## aiharness — {len(changed)} changed resource(s) vs `{args.base}`", ""]
    reports: List[ResourceReport] = []
    failed = False

    def emit(line: str) -> None:
        if not args.json:
            print(line)
        summary.append(f"- {line}")

    for rel in changed:
        abs_path = os.path.join(args.repo, rel)
        if not os.path.exists(abs_path):
            line = f"{rel}: deleted — skipped"
            emit(line)
            reports.append(
                ResourceReport(path=rel, status="deleted", messages=[line])
            )
            continue
        spec = spec_for_path(cfg, rel)
        baseline_text = git_show(args.repo, base_rev, rel)
        try:
            if baseline_text is None:
                ok, line, result = _evaluate_new_resource(abs_path, rel, spec, cfg)
                if not ok:
                    failed = True
                emit(line)
                reports.append(
                    _new_resource_report(rel, ok, line, result)
                )
                if annotations:
                    kind = "notice" if ok else "error"
                    print(f"::{kind} file={rel}::{line}")
                    _annotate_findings(rel, result["findings"])
                continue
        except UnicodeDecodeError:
            failed = True
            line = f"{rel}: file is not valid UTF-8"
            emit(line)
            reports.append(_decode_error_report(rel, line))
            if annotations:
                print(f"::error file={rel}::{line}")
            continue
        try:
            policy = policy_for_path(cfg, rel)
            result = evaluate_change(
                baseline_text=baseline_text,
                candidate_path=abs_path,
                name=rel,
                spec=spec,
                neutral_band=cfg.neutral_band,
                min_score=policy["min_score"],
                require_valid=policy["require_valid"],
                policy_name=policy["name"],
                # Both were dropped, so every repository-wide run
                # evaluated with the default `report` regardless of what
                # the resource selected: a path configured `policy:
                # strict` was silently downgraded on the one surface that
                # blocks merges. G-09 requires repository-wide CI to
                # honour the selected policy's treatment of inconclusive
                # and required evidence like every other path.
                on_inconclusive=policy["on_inconclusive"],
                require_bound_evidence=policy["require_bound_evidence"],
            )
        except UnicodeDecodeError:
            failed = True
            line = f"{rel}: file is not valid UTF-8"
            emit(line)
            reports.append(_decode_error_report(rel, line))
            if annotations:
                print(f"::error file={rel}::{line}")
            continue
        verdict = result["verdict"]
        direction = result["direction"]
        # Direction and verdict answer different questions, so the CI line
        # reports both: "this change helped but the file still fails its
        # floor" must not read the same as "this change broke something".
        # A resource with no weighted metrics has no score to move, so
        # reporting a delta of +0.0 for it would read as "measured, no
        # change" rather than "never measured".
        movement = (
            f"total delta {result['total_delta']:+.1f}"
            if result["candidate"].get("scored", True)
            else "not scored; judged by schema and repository validation"
        )
        line = (
            f"{rel}: {direction.upper()} change / {verdict.upper()} verdict "
            f"({movement})"
        )
        if result["gate"]:
            line += f" [gate: {result['gate']}]"
        # The same gate the single-file paths use. This branch used to
        # read `verdict` alone, so it ignored `policy_decision` entirely:
        # a one-line production-safety reversal that `compare --policy
        # strict` exited 1 on was reported NEUTRAL here and merged. G-09
        # names repository-wide CI as a surface that must reach the same
        # gate result, and this was the surface that actually blocks a
        # merge — the weakest of the three rather than the strictest.
        decision = gate_decision(result, args.fail_on or policy["fail_on"])
        is_failure = decision["decision"] == "fail"
        # A run can fail on `policy_decision` while the lexical verdict
        # stays NEUTRAL, and a line reading NEUTRAL beside exit 1 sends a
        # reviewer looking for a different failure. Say which rule bit.
        if is_failure and decision["reasons"]:
            line += f" [blocked: {'; '.join(decision['reasons'][:2])}]"
        emit(line)
        if is_failure:
            failed = True
        reports.append(_change_report(rel, result, is_failure, line))
        if annotations:
            kind = "error" if is_failure else "notice"
            print(f"::{kind} file={rel}::{line}")
            _annotate_findings(rel, result["findings"])
    _append_step_summary(summary)
    if args.json:
        _print_json(
            envelope(
                "ci",
                {
                    "base": args.base,
                    "base_revision": base_rev,
                    "used_merge_base": used_merge_base,
                    "passed": not failed,
                    "resources": [report.as_dict() for report in reports],
                },
            )
        )
    _emit_reports(args, reports)
    return GATE_FAILED if failed else OK


def _cmd_behavioral(args) -> int:
    """Replay a recorded transcript to decide whether a change improved or
    degraded task performance.

    This is the only layer that measures behavior rather than text. The
    harness never calls a model itself; an orchestrator records outputs
    for both revisions once and commits the transcript, which keeps the
    evaluation deterministic and runnable in CI.
    """
    from aiharness.behavioral import (
        TranscriptError,
        load_tasks,
        load_transcript,
        replay_model_fn,
        run_behavioral_eval,
        suite_digest,
    )
    from aiharness.jsonutil import load_json_file
    from aiharness.trace import Environment

    try:
        suite = load_json_file(args.tasks)
        transcript = load_json_file(args.transcript)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR
    if not isinstance(suite, dict) or not isinstance(transcript, dict):
        print("error: task suite and transcript must each be a JSON object", file=sys.stderr)
        return USAGE_ERROR

    raw_tasks = suite.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        print("error: task suite must declare a non-empty 'tasks' array", file=sys.stderr)
        return USAGE_ERROR
    try:
        records, environment, transcript_version = load_transcript(transcript)
    except TranscriptError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR

    try:
        tasks = load_tasks(raw_tasks)
    except (KeyError, TypeError) as exc:
        print(f"error: malformed task definition: {exc}", file=sys.stderr)
        return USAGE_ERROR
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR

    rubric = suite.get("rubric", "Which output better satisfies the task?")
    provenance = suite.get("provenance")
    declared_suite_sha = suite.get("suite_sha256", "")
    if declared_suite_sha and isinstance(provenance, dict):
        computed = suite_digest(tasks, rubric, provenance)
        if computed != declared_suite_sha:
            print(
                "error: the task suite's declared suite_sha256 does not match "
                "its contents; a task, its order, the rubric, or the "
                "provenance was edited after recording",
                file=sys.stderr,
            )
            return USAGE_ERROR

    baseline_instructions = Path(args.baseline).read_text(encoding="utf-8")
    candidate_instructions = Path(args.candidate).read_text(encoding="utf-8")
    try:
        model_fn = replay_model_fn(
            records,
            baseline_instructions,
            candidate_instructions,
            tasks,
            environment=environment,
            version=transcript_version,
            suite_sha256=declared_suite_sha,
        )
        result = run_behavioral_eval(
            baseline_instructions=baseline_instructions,
            candidate_instructions=candidate_instructions,
            tasks=tasks,
            model_fn=model_fn,
            rubric=rubric,
            provenance=provenance,
            artifacts_path=args.artifacts,
            alpha=args.alpha,
            decision_rule="significance" if args.require_significance else "auto",
            primary_estimand=args.primary_estimand,
        )
    except (TranscriptError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR

    direction = {
        "candidate": "improved",
        "baseline": "degraded",
        "tie": "neutral",
        "inconclusive": "inconclusive",
    }[result["decision"]]
    result["direction"] = direction
    decision = behavioral_gate(result)
    result["gate"] = decision.as_dict()
    result["transcript_version"] = transcript_version
    if environment.digest() != Environment().digest():
        result["environment"] = environment.as_dict()
    if args.references:
        # repograph answers whether a reference is *linked*; only a trace
        # says whether the agent ever opened it. A reference nobody opens
        # is not progressive disclosure, it is dead weight that still
        # costs review attention and still drifts.
        from aiharness.triggering import reference_usage

        from aiharness.behavioral import as_episodes

        result["reference_usage"] = {
            variant: reference_usage(
                [
                    episode
                    for task in tasks
                    for episode in as_episodes(model_fn(instructions, task.input))
                ],
                list(args.references),
            )
            for variant, instructions in (
                ("baseline", baseline_instructions),
                ("candidate", candidate_instructions),
            )
        }
    statistics = result["statistics"]
    _emit_reports(args, reports_from_behavioral(result))
    if args.json:
        _print_json(envelope("behavioral", result))
    else:
        print(
            f"Behavioral evaluation: {direction.upper()} "
            f"({result['wins']} win(s), {result['losses']} loss(es), "
            f"{result['ties']} tie(s) over {len(tasks)} task(s), "
            f"{statistics['samples_per_variant']} sample(s) per task)"
        )
        print(
            f"Model: {result['provenance']['provider']}/{result['provenance']['model']} "
            f"(evaluation {result['provenance']['evaluation_version']}, replayed transcript)"
        )
        low, high = statistics["effect_ci"]
        print(
            f"Pass rate: {statistics['baseline_pass_rate']:.2f} → "
            f"{statistics['candidate_pass_rate']:.2f} "
            f"(effect {statistics['effect']:+.2f}, "
            f"{int((1 - statistics['alpha']) * 100)}% CI [{low:+.2f}, {high:+.2f}], "
            f"{statistics['test']} p={statistics['p_value']:.4f}, "
            f"rule {result['decision_rule']})"
        )
        graded = result["graded_statistics"]
        # Worth a line only when the two tests disagree: that means
        # assertions moved without any task crossing the all-or-nothing
        # line, which a binary verdict alone would hide entirely.
        if graded["significant"] != statistics["significant"]:
            print(
                f"Graded score: {graded['baseline_pass_rate']:.2f} → "
                f"{graded['candidate_pass_rate']:.2f} "
                f"(effect {graded['effect']:+.2f}, Wilcoxon "
                f"p={graded['p_value']:.4f}"
                f"{', significant' if graded['significant'] else ''}) — "
                "partial credit moved where the pass/fail test saw none"
            )
        if not statistics["effect_ci_informative"]:
            print(
                "Warning: the effect interval is a point estimate, not a "
                "confidence interval — add tasks to make it informative"
            )
        if "environment" in result:
            print(f"Environment: {environment.describe()}")
        print(f"Evidence: {statistics['note']}")
        for task in result["tasks"]:
            print(
                f"  {task['task_id']}: {task['winner']} (decided by {task['decided_by']}, "
                f"assertions {task['baseline_pass_rate']:.2f} → {task['candidate_pass_rate']:.2f})"
            )
            _print_trace_line(task)
        print(f"Gate: {decision.status.upper()} — {decision.reason}")
    # One decision object drives the exit status, the suite row, and
    # every report format, so they cannot disagree about this run.
    return decision.exit_code


def _cmd_trigger(args) -> int:
    """Skill selection: static risk always, scored accuracy when recorded.

    The static half needs no model and no network, so it runs on every
    invocation. The scored half needs recorded selections, which are
    optional — a repository with no trigger suite still gets the
    collision analysis, which is the part that catches the most common
    failure (two skills nobody can tell apart) for free.
    """
    from aiharness.triggering import (
        TriggerCase,
        analyze_catalog,
        confusion_pairs,
        discover_catalog,
        load_selections,
        minimum_queries_for,
        score_selections,
        trigger_gate,
    )

    cards = discover_catalog(
        args.repo,
        include=tuple(args.include or ()),
        exclude=tuple(args.exclude) if args.exclude else DEFAULT_CATALOG_EXCLUDES,
    )
    findings = analyze_catalog(cards, collision_threshold=args.collision_threshold)
    payload: dict = {
        "catalog": [
            {"id": card.id, "path": card.path, "description": card.description}
            for card in cards
        ],
        "findings": [finding.as_dict() for finding in findings],
    }

    if bool(args.cases) != bool(args.selections):
        print(
            "error: --cases and --selections are used together; scoring "
            "needs both the labelled queries and what actually fired",
            file=sys.stderr,
        )
        return USAGE_ERROR

    score = None
    details: List[dict] = []
    if args.cases:
        from aiharness.jsonutil import load_json_file

        try:
            suite = load_json_file(args.cases)
            recorded = load_json_file(args.selections)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return USAGE_ERROR
        raw_cases = suite.get("cases") if isinstance(suite, dict) else None
        if not isinstance(raw_cases, list) or not raw_cases:
            print(
                "error: trigger suite must declare a non-empty 'cases' array",
                file=sys.stderr,
            )
            return USAGE_ERROR
        if not isinstance(recorded, dict):
            print(
                "error: selections must be an object mapping case id to skill ids",
                file=sys.stderr,
            )
            return USAGE_ERROR
        try:
            cases = [
                TriggerCase.from_dict(case, index)
                for index, case in enumerate(raw_cases)
            ]
            duplicate_ids = sorted(
                {case.id for case in cases if [c.id for c in cases].count(case.id) > 1}
            )
            if duplicate_ids:
                raise ValueError(
                    f"duplicate query id(s) {duplicate_ids}; a recorded "
                    "selection cannot say which query it belongs to"
                )
            selections = load_selections(recorded, cases, cards)
            score, details = score_selections(cases, selections)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return USAGE_ERROR
        payload["score"] = score.as_dict()
        payload["cases"] = details
        payload["confusions"] = [
            {"expected": missed, "fired": spurious, "count": count}
            for missed, spurious, count in confusion_pairs(details)
        ]

    try:
        decision = trigger_gate(
            findings,
            score,
            fail_on_severity=args.fail_on_severity,
            min_f1=args.min_f1,
            min_exact_match=args.min_exact_match,
            min_precision=args.min_precision,
            min_recall=args.min_recall,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR
    payload["gate"] = decision.as_dict()
    # What this run actually inspected. A catalog pass that compared
    # descriptions to each other and observed no selection has not
    # verified that the right skill loads, and must not be reported in
    # the same words as a run that did.
    payload["coverage"] = catalog_coverage(cards, scored=score is not None)
    if score is not None:
        # Answers "is this suite anywhere near big enough" before anyone
        # invests in growing it, which is cheap to act on early and
        # expensive to discover late.
        payload["planning"] = {
            "queries": score.cases,
            "queries_needed_for_a_10_point_margin": minimum_queries_for(0.10),
            "queries_needed_for_a_5_point_margin": minimum_queries_for(0.05),
        }

    # Policy is evaluated before anything renders, so the exit status,
    # the console, JUnit, SARIF, and Code Quality all describe the same
    # decision rather than each deriving one.
    _emit_reports(args, reports_from_triggering(payload))

    if args.json:
        _print_json(envelope("triggering", payload))
    else:
        print(f"Skill catalog: {len(cards)} selectable resource(s)")
        for finding in findings:
            location = f" ({finding.path})" if finding.path else ""
            print(f"[{finding.severity.upper()}] {finding.rule_id}{location} — {finding.message}")
        if not findings:
            print("No catalog-level selection risks found.")
        print(f"Coverage: {payload['coverage']['summary']}")
        if score is not None:
            def _fmt(value):
                return "undefined" if value is None else f"{value:.2f}"

            print(
                f"Selection over {score.cases} query(ies): "
                f"precision {_fmt(score.precision)}, "
                f"recall {_fmt(score.recall)}, "
                f"F1 {_fmt(score.f1)}, "
                f"exact match {score.exact_match_rate:.2f}"
            )
            if score.fired_nothing:
                print(
                    "  the selector fired nothing, so precision is undefined "
                    "rather than perfect"
                )
            for detail in details:
                if detail["correct"]:
                    continue
                problems = []
                if detail["missed"]:
                    problems.append(f"missed {detail['missed']}")
                if detail["spurious"]:
                    problems.append(f"fired {detail['spurious']}")
                print(f"  {detail['id']}: {', '.join(problems)}")
            for confusion in payload["confusions"]:
                print(
                    f"  confusion: {confusion['fired']!r} fired where "
                    f"{confusion['expected']!r} was expected "
                    f"(x{confusion['count']})"
                )

    if not args.json:
        print(f"Gate: {decision.status.upper()} — {decision.reason}")
    if not decision.passed:
        print(decision.reason, file=sys.stderr)
    return decision.exit_code


def _print_trace_line(task: dict) -> None:
    """Report structural movement under a task, when there is any.

    Silent for single-turn text recordings, where every episode is one
    step with no tools and the line would carry no information.
    """
    trace = task.get("trace")
    if not trace:
        return
    baseline, candidate = trace["baseline"], trace["candidate"]
    interesting = (
        baseline["tools_used"]
        or candidate["tools_used"]
        or baseline["mean_steps"] > 1
        or candidate["mean_steps"] > 1
    )
    if not interesting:
        return
    parts = [
        f"steps {baseline['mean_steps']:g} → {candidate['mean_steps']:g}",
        f"tool calls {baseline['mean_tool_calls']:g} → {candidate['mean_tool_calls']:g}",
    ]
    if "mean_total_tokens" in candidate and "mean_total_tokens" in baseline:
        parts.append(
            f"tokens {baseline['mean_total_tokens']:g} → "
            f"{candidate['mean_total_tokens']:g}"
        )
    print(f"      trace: {', '.join(parts)}")


def _graph_against_base(args, cfg, candidate_report, compare) -> int:
    """Measure repository properties as a change rather than a state.

    Without this, adopting the harness on an existing repository means
    every pre-existing cycle or oversized reference blocks every
    unrelated change. With it, a run answers the question a reviewer
    actually has: did *this* change make the reference tree worse?
    """
    from aiharness.gitdiff import GitError, resolve_comparison_base, temporary_worktree
    from aiharness.repograph import analyze_repository

    base_rev, used_merge_base = resolve_comparison_base(args.repo, args.base)
    try:
        with temporary_worktree(args.repo, base_rev) as base_tree:
            baseline_report = analyze_repository(
                base_tree, cfg.resource_globs, max_depth=args.max_depth
            )
    except GitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR

    diff = compare(baseline_report, candidate_report)
    diff["base"] = args.base
    diff["base_revision"] = base_rev
    diff["used_merge_base"] = used_merge_base
    if args.json:
        _print_json(envelope("graph", diff))
    else:
        print(
            f"Repository graph vs {args.base}: {diff['direction'].upper()} "
            f"({len(diff['introduced'])} introduced, "
            f"{len(diff['resolved'])} resolved)"
        )
        for finding in diff["introduced"]:
            location = f" ({finding['path']})" if finding["path"] else ""
            print(
                f"[INTRODUCED {finding['severity'].upper()}] "
                f"{finding['rule_id']}{location} — {finding['message']}"
            )
        for finding in diff["resolved"]:
            print(f"[RESOLVED] {finding['rule_id']} — {finding['message']}")
        for source, delta in sorted(diff["token_footprint_deltas"].items()):
            print(
                f"{source}: eager {delta['eager_tokens']:+d} tokens, "
                f"transitive {delta['transitive_tokens']:+d} tokens"
            )
    # In differential mode only newly introduced errors fail: a defect the
    # change inherited is reported, not blamed on it.
    return GATE_FAILED if diff["introduced_errors"] else OK


def _cmd_discriminate(args) -> int:
    """Measure what each layer can decide, over a labelled corpus.

    The gate is on ``silently_wrong`` rather than on accuracy. A layer
    that cannot rank a change is a documented limitation; a layer that
    cannot rank a change and reports ``neutral`` is a gate that passes
    things nobody assessed, and that is the failure worth blocking on.
    """
    from aiharness.discriminate import (
        CorpusError,
        discrimination_gate,
        render_markdown,
        run_discrimination,
    )

    try:
        payload = run_discrimination(
            args.corpus,
            neutral_band=args.neutral_band,
            min_pairs=args.min_pairs,
        )
    except CorpusError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR

    passed, reason = discrimination_gate(
        payload,
        max_silently_wrong=args.max_silently_wrong,
        min_honest_coverage=args.min_honest_coverage,
    )
    payload["gate"] = {"passed": passed, "reason": reason}

    if args.markdown:
        Path(args.markdown).write_text(render_markdown(payload), encoding="utf-8")

    if args.json:
        _print_json(envelope("discrimination", payload))
    else:
        head = payload["headline"]
        print(
            f"Discrimination over {payload['pairs']} labelled pair(s) "
            f"(corpus {payload['corpus_version']}, grade "
            f"{payload['evidence_grade']}, "
            f"{payload['independent_clusters']} independent construction(s))"
        )
        for family in payload["families"]:
            print(
                f"  {family['family']}: {family['pairs']} pair(s), lexical "
                f"ranked {family['static_lexical_ranked']['count']}, correct "
                f"{family['correct']['count']}, declared "
                f"{family['declared']['count']}, silently wrong "
                f"{family['silently_wrong']['count']}"
            )
        coverage = head["honest_coverage"]
        print(
            f"Honest coverage: {coverage['count']}/{payload['pairs']} "
            f"({coverage['rate']:.0%}) across "
            f"{payload['independent_clusters']} independent construction(s)"
        )
        print(f"Gate: {'PASS' if passed else 'FAIL'} — {reason}")
    return OK if passed else GATE_FAILED


def _cmd_rules(args) -> int:
    """Print the rule catalog.

    Rule ids are what suppressions, policies, and stored reports are
    written against, so they need to be discoverable without reading the
    source.
    """
    from aiharness.rules import as_dict

    payload = as_dict()
    if args.json:
        _print_json(envelope("rules", payload))
    else:
        print(f"aiharness rule catalog {payload['catalog_version']} "
              f"({len(payload['rules'])} rules)")
        for rule in payload["rules"]:
            flag = "suppressible" if rule["suppressible"] else "NOT suppressible"
            print(
                f"  {rule['id']}  [{rule['analysis_type']}/"
                f"{rule['default_severity']}, {flag}]"
            )
            print(f"      {rule['description']}")
    return OK


def _cmd_graph(args) -> int:
    from aiharness.repograph import analyze_repository, compare_repositories

    config_path = args.config or os.path.join(args.repo, ".aiharness.json")
    cfg = load_config(config_path)
    report = analyze_repository(
        args.repo, cfg.resource_globs, max_depth=args.max_depth
    )
    if args.base:
        return _graph_against_base(args, cfg, report, compare_repositories)
    if args.json:
        _print_json(envelope("graph", report.as_dict()))
    else:
        print(
            f"Repository graph: {len(report.nodes)} resource(s), "
            f"{len(report.edges)} reference edge(s)"
        )
        for f in report.findings:
            location = f" ({f.path})" if f.path else ""
            print(f"[{f.severity.upper()}] {f.rule_id}{location} — {f.message}")
        for source, fp in sorted(report.token_footprint.items()):
            print(
                f"{source}: eager ~{fp['eager_tokens']} tokens, "
                f"transitive ~{fp['transitive_tokens']} tokens "
                f"across {fp['linked_files']} linked file(s)"
            )
    return GATE_FAILED if report.errors else OK


def _add_report_flags(parser: argparse.ArgumentParser) -> None:
    """Interchange-format artifacts, written in addition to stdout.

    These are what make the harness pipeline-agnostic: SARIF for GitHub
    code scanning and any SARIF-aware tool, Code Quality JSON for GitLab
    merge requests, JUnit XML for every CI test widget. One analysis pass
    can produce all three.
    """
    parser.add_argument(
        "--sarif", metavar="PATH", help="write a SARIF 2.1.0 report to PATH"
    )
    parser.add_argument(
        "--code-quality",
        metavar="PATH",
        help="write a GitLab Code Quality (Code Climate) report to PATH",
    )
    parser.add_argument(
        "--junit", metavar="PATH", help="write a JUnit XML report to PATH"
    )


def _add_resource_selection(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--type", choices=["agent", "skill", "prompt", "reference", "config"]
    )
    parser.add_argument("--config", help="path to .aiharness.json")
    parser.add_argument(
        "--resource-name",
        help="logical path used for type detection and expectation lookup",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")


def _add_common(parser: argparse.ArgumentParser) -> None:
    """Options for commands that produce a reportable per-resource result.

    Not used by ``prove``: a determinism proof has no findings, score, or
    verdict to render as SARIF/Code Quality/JUnit, so accepting those
    flags there would silently discard them — a footgun worse than an
    unrecognized-argument error.
    """
    _add_resource_selection(parser)
    _add_report_flags(parser)


def _add_summary_flag(parser: argparse.ArgumentParser) -> None:
    """Only for the commands that render one.

    It hung off ``_add_common`` and so was accepted by ``check`` too,
    which builds no summary and silently ignored it. A flag that parses
    and does nothing is worse than one that errors.
    """
    parser.add_argument(
        "--summary",
        action="store_true",
        help=(
            "print the per-dimension summary instead of the full report: one "
            "overall answer, the gate, and a decision per quality dimension "
            "including the ones nothing assessed"
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aiharness",
        description="Deterministic testing harness for AI resources.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    p_analyze = sub.add_parser("analyze", help="review a single resource")
    p_analyze.add_argument("path")
    p_analyze.add_argument(
        "--policy",
        help=(
            "override the configured policy profile by name "
            "(default, strict, advisory)"
        ),
    )
    p_analyze.add_argument(
        "--bundle",
        metavar="PATH",
        help=(
            "write a portable result bundle to PATH: the decision plus the "
            "inputs it was computed from, re-checkable offline with "
            "`aiharness verify`"
        ),
    )
    _add_common(p_analyze)
    _add_summary_flag(p_analyze)
    p_analyze.set_defaults(func=_cmd_analyze)

    p_compare = sub.add_parser("compare", help="evaluate a change to a resource")
    p_compare.add_argument("path", help="candidate (new) version")
    p_compare.add_argument("--baseline", help="baseline file to compare against")
    p_compare.add_argument("--git-base", help="git ref providing the baseline")
    p_compare.add_argument("--repo", default=".", help="repository root")
    p_compare.add_argument(
        "--fail-on",
        choices=["degraded", "mixed", "never"],
        default=None,
        help="override the selected policy's verdict gate",
    )
    p_compare.add_argument(
        "--policy",
        choices=["default", "strict", "advisory"],
        default=None,
        help=(
            "use a built-in policy profile; 'strict' fails on a change no "
            "layer could assess, the others report it"
        ),
    )
    p_compare.add_argument(
        "--gap-ledger",
        metavar="PATH",
        help=(
            "merge this run's assessment gaps into the ledger at PATH, "
            "creating it if absent"
        ),
    )
    p_compare.add_argument(
        "--bundle",
        metavar="PATH",
        help=(
            "write a portable result bundle to PATH: the decision plus the "
            "inputs it was computed from, re-checkable offline with "
            "`aiharness verify`"
        ),
    )
    _add_common(p_compare)
    _add_summary_flag(p_compare)
    p_compare.set_defaults(func=_cmd_compare)

    p_verify = sub.add_parser(
        "verify", help="re-check a result bundle offline"
    )
    p_verify.add_argument("path", help="bundle written by `compare --bundle`")
    p_verify.add_argument("--json", action="store_true", help="emit JSON")
    p_verify.set_defaults(func=_cmd_verify)

    p_check = sub.add_parser("check", help="run declared expectation checks")
    p_check.add_argument("path")
    _add_common(p_check)
    p_check.set_defaults(func=_cmd_check)

    p_prove = sub.add_parser("prove", help="prove analysis determinism")
    p_prove.add_argument("path")
    p_prove.add_argument("--runs", type=int, default=5)
    _add_resource_selection(p_prove)
    p_prove.set_defaults(func=_cmd_prove)

    p_graph = sub.add_parser(
        "graph", help="repository-level reference graph analysis"
    )
    p_graph.add_argument("--repo", default=".", help="repository root")
    p_graph.add_argument("--config", help="path to .aiharness.json")
    p_graph.add_argument("--max-depth", type=int, default=3)
    p_graph.add_argument(
        "--base",
        help=(
            "compare against a git ref instead of reporting absolute state; "
            "only findings this change introduced fail the gate"
        ),
    )
    p_graph.add_argument("--json", action="store_true", help="emit JSON")
    p_graph.set_defaults(func=_cmd_graph)

    p_behavioral = sub.add_parser(
        "behavioral",
        help="replay recorded model outputs to compare task performance",
    )
    p_behavioral.add_argument("--baseline", required=True, help="baseline instruction file")
    p_behavioral.add_argument("--candidate", required=True, help="candidate instruction file")
    p_behavioral.add_argument(
        "--tasks", required=True, help="JSON task suite (tasks, provenance, rubric)"
    )
    p_behavioral.add_argument(
        "--transcript", required=True, help="JSON transcript of recorded model outputs"
    )
    p_behavioral.add_argument("--artifacts", help="write the full audit artifact here")
    p_behavioral.add_argument(
        "--alpha",
        type=float,
        default=DEFAULT_ALPHA,
        help="significance level for the paired test (default 0.05)",
    )
    p_behavioral.add_argument(
        "--require-significance",
        action="store_true",
        help=(
            "only call a change improved or degraded when the paired "
            "difference is significant; otherwise report inconclusive"
        ),
    )
    p_behavioral.add_argument(
        "--references",
        action="append",
        metavar="PATH",
        help=(
            "report whether the agent actually opened this reference "
            "(repeatable); a reference nobody reads is dead weight"
        ),
    )
    p_behavioral.add_argument(
        "--primary-estimand",
        choices=("task_direction", "mean_task_effect"),
        default="task_direction",
        help=(
            "which question the verdict answers: how many tasks each "
            "revision won (default), or how far the mean moved"
        ),
    )
    p_behavioral.add_argument("--json", action="store_true", help="emit JSON")
    p_behavioral.add_argument(
        "--sarif", metavar="PATH", help="write a SARIF 2.1.0 report to PATH"
    )
    p_behavioral.add_argument(
        "--code-quality",
        metavar="PATH",
        help="write a GitLab Code Quality report to PATH",
    )
    p_behavioral.add_argument(
        "--junit",
        metavar="PATH",
        help="write a JUnit XML report to PATH, one test case per task",
    )
    p_behavioral.set_defaults(func=_cmd_behavioral)

    p_trigger = sub.add_parser(
        "trigger",
        help="analyze skill selection risk and score recorded selections",
    )
    p_trigger.add_argument("--repo", default=".", help="repository root")
    p_trigger.add_argument(
        "--cases",
        help="JSON suite of labelled queries; scores recorded selections when given",
    )
    p_trigger.add_argument(
        "--selections",
        help="JSON map of case id to the skill ids that fired",
    )
    p_trigger.add_argument(
        "--min-f1",
        type=float,
        help="fail when the scored F1 falls below this floor",
    )
    p_trigger.add_argument(
        "--min-exact-match",
        type=float,
        help=(
            "fail when the exact-match rate falls below this floor; preferred "
            "over --min-precision, which is undefined when nothing fires"
        ),
    )
    p_trigger.add_argument(
        "--min-precision",
        type=float,
        help="fail when precision falls below this floor",
    )
    p_trigger.add_argument(
        "--min-recall",
        type=float,
        help="fail when recall falls below this floor",
    )
    p_trigger.add_argument(
        "--fail-on-severity",
        choices=("error", "warning", "info", "never"),
        default="error",
        help="catalog finding severity that fails the gate (default: error)",
    )
    p_trigger.add_argument(
        "--include",
        action="append",
        metavar="GLOB",
        help="restrict the catalog to paths matching GLOB (repeatable)",
    )
    p_trigger.add_argument(
        "--exclude",
        action="append",
        metavar="GLOB",
        help=(
            "drop catalog paths matching GLOB (repeatable); defaults to "
            f"{list(DEFAULT_CATALOG_EXCLUDES)}"
        ),
    )
    p_trigger.add_argument(
        "--collision-threshold",
        type=float,
        default=COLLISION_THRESHOLD,
        help=(
            "description overlap above which two skills are reported as "
            f"competing (default {COLLISION_THRESHOLD})"
        ),
    )
    p_trigger.add_argument("--json", action="store_true", help="emit JSON")
    p_trigger.add_argument(
        "--sarif", metavar="PATH", help="write a SARIF 2.1.0 report to PATH"
    )
    p_trigger.add_argument(
        "--code-quality",
        metavar="PATH",
        help="write a GitLab Code Quality report to PATH",
    )
    p_trigger.add_argument(
        "--junit",
        metavar="PATH",
        help="write a JUnit XML report to PATH, one test case per query",
    )
    p_trigger.set_defaults(func=_cmd_trigger)

    p_ci = sub.add_parser("ci", help="evaluate all changed resources vs a base ref")
    p_ci.add_argument("--base", default="origin/main", help="git base ref")
    p_ci.add_argument("--repo", default=".", help="repository root")
    p_ci.add_argument("--config", help="path to .aiharness.json")
    p_ci.add_argument(
        "--fail-on",
        choices=["degraded", "mixed", "never"],
        default=None,
        help="override the selected policy's verdict gate",
    )
    p_ci.add_argument(
        "--no-merge-base",
        action="store_true",
        help=(
            "compare against the base ref itself instead of the merge base; "
            "commits landed on the base branch since the branch point will "
            "then be attributed to this change"
        ),
    )
    p_ci.add_argument("--json", action="store_true", help="emit JSON")
    _add_report_flags(p_ci)
    p_ci.set_defaults(func=_cmd_ci)

    p_discriminate = sub.add_parser(
        "discriminate",
        help="measure what each analysis layer can decide, over a labelled corpus",
    )
    p_discriminate.add_argument(
        "--corpus",
        default="benchmarks/adversarial/manifest.json",
        help="labelled pair manifest (default: the shipped adversarial corpus)",
    )
    p_discriminate.add_argument(
        "--markdown", metavar="PATH", help="write the rendered report to PATH"
    )
    p_discriminate.add_argument(
        "--neutral-band",
        type=float,
        default=1.0,
        help="score movement treated as no change (default 1.0)",
    )
    p_discriminate.add_argument(
        "--min-pairs",
        type=int,
        default=MIN_PAIRS_PER_FAMILY,
        help=(
            "pairs a family needs before its rate is reported "
            f"(default {MIN_PAIRS_PER_FAMILY})"
        ),
    )
    p_discriminate.add_argument(
        "--max-silently-wrong",
        type=int,
        default=0,
        help=(
            "how many pairs may be ranked wrongly with no evidence finding "
            "to say so (default 0)"
        ),
    )
    p_discriminate.add_argument(
        "--min-honest-coverage",
        type=float,
        default=1.0,
        help="floor for (correct + declared) / pairs (default 1.0)",
    )
    p_discriminate.add_argument("--json", action="store_true", help="emit JSON")
    p_discriminate.set_defaults(func=_cmd_discriminate)

    p_rules = sub.add_parser(
        "rules", help="print the rule catalog consumed by suppressions and policies"
    )
    p_rules.add_argument("--json", action="store_true", help="emit JSON")
    p_rules.set_defaults(func=_cmd_rules)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_usage(sys.stderr)
        return USAGE_ERROR
    try:
        return args.func(args)
    except BrokenPipeError:
        # `aiharness behavioral | head` closes stdout mid-report. That is
        # normal shell usage, not an error, so exit the way a Unix filter
        # does rather than dumping a traceback.
        #
        # Closing at the Python level discards the unflushed buffer, so the
        # interpreter's own flush at shutdown has nothing left to fail on
        # and cannot print "Exception ignored" after this is handled. The
        # usual recipe dup2s devnull over fd 1 instead, which also works
        # but replaces a descriptor the caller may own.
        try:
            sys.stdout.close()
        except BrokenPipeError:  # pragma: no cover - already unwritable
            pass
        return OK
    except FileNotFoundError as exc:
        print(f"error: file not found: {exc.filename or exc}", file=sys.stderr)
        return USAGE_ERROR
    except UnicodeDecodeError as exc:
        print(f"error: file is not valid UTF-8: {exc}", file=sys.stderr)
        return USAGE_ERROR
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
