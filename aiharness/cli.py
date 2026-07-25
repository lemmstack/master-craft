"""aiharness command-line interface.

Subcommands:

- ``analyze``     — review one resource (initial creation)
- ``compare``     — verdict for a change (baseline file or git ref)
- ``check``       — run declared expectation checks only
- ``prove``       — empirically prove analysis determinism
- ``graph``       — repository-level reference graph analysis
- ``behavioral``  — replay recorded model outputs to compare task
  performance between two revisions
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
from typing import List, Optional

from aiharness import __version__
from aiharness.determinism import prove_determinism
from aiharness.expectations import load_config, policy_for_path, spec_for_path
from aiharness.gitdiff import changed_files, git_show
from aiharness.orchestrator import evaluate_change, review_resource, run_expectations

OK, GATE_FAILED, USAGE_ERROR = 0, 1, 2


def _print_json(payload: dict) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _spec_and_policy(config_path: Optional[str], lookup_path: str):
    cfg = load_config(config_path or ".aiharness.json")
    return spec_for_path(cfg, lookup_path), policy_for_path(cfg, lookup_path)


def _cmd_analyze(args) -> int:
    lookup = args.resource_name or args.path
    spec, policy = _spec_and_policy(args.config, lookup)
    result = review_resource(
        path=args.path,
        resource_type=args.type,
        spec=spec,
        min_score=policy["min_score"],
        require_valid=policy["require_valid"],
        policy_name=policy["name"],
    )
    if args.json:
        _print_json(result)
    else:
        print(result["report_markdown"], end="")
    return OK if result["passed"] else GATE_FAILED


def _cmd_compare(args) -> int:
    if not args.baseline and not args.git_base:
        print("error: provide --baseline PATH or --git-base REF", file=sys.stderr)
        return USAGE_ERROR
    lookup = args.resource_name or args.path
    if args.baseline:
        baseline_text = Path(args.baseline).read_text(encoding="utf-8")
    else:
        rel = os.path.relpath(os.path.abspath(args.path), os.path.abspath(args.repo))
        baseline_text = git_show(args.repo, args.git_base, rel)
        if baseline_text is None:
            print(
                f"error: {rel!r} not found at ref {args.git_base!r}", file=sys.stderr
            )
            return USAGE_ERROR
    spec, policy = _spec_and_policy(args.config, lookup)
    result = evaluate_change(
        baseline_text=baseline_text,
        candidate_path=args.path,
        name=lookup,
        resource_type=args.type,
        spec=spec,
        min_score=policy["min_score"],
        require_valid=policy["require_valid"],
        policy_name=policy["name"],
    )
    if args.json:
        _print_json(result)
    else:
        print(result["report_markdown"], end="")
    fail_on = args.fail_on or policy["fail_on"]
    failing = set()
    if fail_on != "never":
        failing.add("degraded")
    if fail_on == "mixed":
        failing.add("mixed")
    return GATE_FAILED if result["verdict"] in failing else OK


def _cmd_check(args) -> int:
    lookup = args.resource_name or args.path
    spec, _ = _spec_and_policy(args.config, lookup)
    if spec is None:
        print(f"No expectations declared for {lookup}")
        return OK
    result = run_expectations(path=args.path, resource_type=args.type, spec=spec)
    for check in result["checks"]:
        status = "PASS" if check["passed"] else "FAIL"
        print(f"[{status}] {check['id']} — {check['message']}")
    return OK if result["passed"] else GATE_FAILED


def _cmd_prove(args) -> int:
    proof = prove_determinism(
        lambda: review_resource(path=args.path, resource_type=args.type),
        runs=args.runs,
    )
    if args.json:
        _print_json(proof.as_dict())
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
    line = (
        f"{rel}: NEW RESOURCE — score {card['total']:.1f} (grade {card['grade']}, "
        f"policy {policy['name']})"
    )
    ok = True
    if result["validation_errors"] and policy["require_valid"]:
        line += " — validation errors: " + ", ".join(result["validation_errors"])
        ok = False
    if not card["valid"] and policy["require_valid"]:
        ids = ", ".join(f["id"] for f in card["critical_failures"])
        line += f" — INVALID ({ids})"
        ok = False
    elif card["total"] < policy["min_score"]:
        line += f" — below the new-resource floor ({policy['min_score']:.1f})"
        ok = False
    if not result["checks_passed"]:
        line += " — expectation checks FAILED"
        ok = False
    if spec is None:
        line += " — warning: no expectation spec matches this path"
    return ok, line, result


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
    try:
        changed = changed_files(args.repo, args.base, cfg.resource_globs)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR
    if not changed:
        print(f"No changed AI resources vs {args.base}.")
        return OK

    annotations = _github_annotations_enabled()
    summary = [f"## aiharness — {len(changed)} changed resource(s) vs `{args.base}`", ""]
    failed = False
    for rel in changed:
        abs_path = os.path.join(args.repo, rel)
        if not os.path.exists(abs_path):
            line = f"{rel}: deleted — skipped"
            print(line)
            summary.append(f"- {line}")
            continue
        spec = spec_for_path(cfg, rel)
        baseline_text = git_show(args.repo, args.base, rel)
        try:
            if baseline_text is None:
                ok, line, result = _evaluate_new_resource(abs_path, rel, spec, cfg)
                if not ok:
                    failed = True
                print(line)
                summary.append(f"- {line}")
                if annotations:
                    kind = "notice" if ok else "error"
                    print(f"::{kind} file={rel}::{line}")
                    _annotate_findings(rel, result["findings"])
                continue
        except UnicodeDecodeError:
            line = f"{rel}: file is not valid UTF-8"
            failed = True
            print(line)
            summary.append(f"- {line}")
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
            )
        except UnicodeDecodeError:
            line = f"{rel}: file is not valid UTF-8"
            failed = True
            print(line)
            summary.append(f"- {line}")
            if annotations:
                print(f"::error file={rel}::{line}")
            continue
        verdict = result["verdict"]
        line = f"{rel}: {verdict.upper()} (total delta {result['total_delta']:+.1f})"
        if result["gate"]:
            line += f" [gate: {result['gate']}]"
        print(line)
        summary.append(f"- {line}")
        fail_on = args.fail_on or policy["fail_on"]
        is_failure = (
            verdict == "degraded" and fail_on != "never"
        ) or (verdict == "mixed" and fail_on == "mixed")
        if is_failure:
            failed = True
        if annotations:
            kind = "error" if is_failure else "notice"
            print(f"::{kind} file={rel}::{line}")
            _annotate_findings(rel, result["findings"])
    _append_step_summary(summary)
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
        TaskCase,
        TranscriptError,
        replay_model_fn,
        run_behavioral_eval,
    )
    from aiharness.jsonutil import load_json_file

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
    records = transcript.get("records")
    if not isinstance(records, list):
        print("error: transcript must declare a 'records' array", file=sys.stderr)
        return USAGE_ERROR

    try:
        tasks = [TaskCase.from_dict(task) for task in raw_tasks]
    except (KeyError, TypeError) as exc:
        print(f"error: malformed task definition: {exc}", file=sys.stderr)
        return USAGE_ERROR

    baseline_instructions = Path(args.baseline).read_text(encoding="utf-8")
    candidate_instructions = Path(args.candidate).read_text(encoding="utf-8")
    try:
        model_fn = replay_model_fn(
            records, baseline_instructions, candidate_instructions, tasks
        )
        result = run_behavioral_eval(
            baseline_instructions=baseline_instructions,
            candidate_instructions=candidate_instructions,
            tasks=tasks,
            model_fn=model_fn,
            rubric=suite.get("rubric", "Which output better satisfies the task?"),
            provenance=suite.get("provenance"),
            artifacts_path=args.artifacts,
        )
    except (TranscriptError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR

    direction = {
        "candidate": "improved",
        "baseline": "degraded",
        "tie": "neutral",
    }[result["verdict"]]
    result["direction"] = direction
    if args.json:
        _print_json(result)
    else:
        print(
            f"Behavioral evaluation: {direction.upper()} "
            f"({result['wins']} win(s), {result['losses']} loss(es), "
            f"{result['ties']} tie(s) over {len(tasks)} task(s))"
        )
        print(
            f"Model: {result['provenance']['provider']}/{result['provenance']['model']} "
            f"(evaluation {result['provenance']['evaluation_version']}, replayed transcript)"
        )
        for task in result["tasks"]:
            print(
                f"  {task['task_id']}: {task['winner']} (decided by {task['decided_by']}, "
                f"assertions {task['baseline_pass_rate']:.2f} → {task['candidate_pass_rate']:.2f})"
            )
    return GATE_FAILED if direction == "degraded" else OK


def _cmd_graph(args) -> int:
    from aiharness.repograph import analyze_repository

    config_path = args.config or os.path.join(args.repo, ".aiharness.json")
    cfg = load_config(config_path)
    report = analyze_repository(
        args.repo, cfg.resource_globs, max_depth=args.max_depth
    )
    if args.json:
        _print_json(report.as_dict())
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


def _add_common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--type", choices=["agent", "skill", "prompt", "reference", "config"]
    )
    parser.add_argument("--config", help="path to .aiharness.json")
    parser.add_argument(
        "--resource-name",
        help="logical path used for type detection and expectation lookup",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aiharness",
        description="Deterministic testing harness for AI resources.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    p_analyze = sub.add_parser("analyze", help="review a single resource")
    p_analyze.add_argument("path")
    _add_common(p_analyze)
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
    _add_common(p_compare)
    p_compare.set_defaults(func=_cmd_compare)

    p_check = sub.add_parser("check", help="run declared expectation checks")
    p_check.add_argument("path")
    _add_common(p_check)
    p_check.set_defaults(func=_cmd_check)

    p_prove = sub.add_parser("prove", help="prove analysis determinism")
    p_prove.add_argument("path")
    p_prove.add_argument("--runs", type=int, default=5)
    _add_common(p_prove)
    p_prove.set_defaults(func=_cmd_prove)

    p_graph = sub.add_parser(
        "graph", help="repository-level reference graph analysis"
    )
    p_graph.add_argument("--repo", default=".", help="repository root")
    p_graph.add_argument("--config", help="path to .aiharness.json")
    p_graph.add_argument("--max-depth", type=int, default=3)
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
    p_behavioral.add_argument("--json", action="store_true", help="emit JSON")
    p_behavioral.set_defaults(func=_cmd_behavioral)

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
    p_ci.set_defaults(func=_cmd_ci)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_usage(sys.stderr)
        return USAGE_ERROR
    try:
        return args.func(args)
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
