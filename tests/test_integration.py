"""Integration tests: package surface and cross-process determinism.

The subprocess tests are the strongest determinism evidence: the same
analysis is executed in separate Python processes with different
PYTHONHASHSEED values (which randomizes dict/set iteration order between
processes) and must produce byte-identical canonical hashes.
"""
import json
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

SAMPLE = """---
name: code-reviewer
description: Review pull request diffs and report defects with line references.
tools: [Read, Grep]
---
# Code Reviewer

Review the diff line by line. Report each defect with file and line.

## Rules

- Never speculate about code you have not read.
- Always cite the exact line for each defect.
"""


def _run_hash_in_subprocess(hashseed: str, doc: str) -> str:
    script = (
        "import sys, json\n"
        "from aiharness.orchestrator import review_resource\n"
        "from aiharness.determinism import content_hash\n"
        "doc = sys.stdin.read()\n"
        "payload = review_resource(text=doc, name='agents/reviewer.md')\n"
        "print(content_hash(payload))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        input=doc,
        capture_output=True,
        text=True,
        cwd=str(REPO),
        env={"PYTHONHASHSEED": hashseed, "PYTHONPATH": str(REPO), "PATH": "/usr/bin:/bin"},
        check=True,
    )
    return proc.stdout.strip()


class TestCrossProcessDeterminism:
    def test_identical_hashes_across_hash_seeds(self):
        hashes = {_run_hash_in_subprocess(seed, SAMPLE) for seed in ("0", "1", "42")}
        assert len(hashes) == 1, f"analysis is process-dependent: {hashes}"

    def test_full_evaluate_change_deterministic_across_processes(self):
        script = (
            "from aiharness.orchestrator import evaluate_change\n"
            "from aiharness.determinism import content_hash\n"
            "r = evaluate_change(baseline_text='Do it somehow as needed.',"
            " candidate_text='Summarize the text in three bullets.',"
            " name='prompts/p.txt')\n"
            "print(content_hash(r))\n"
        )
        results = set()
        for seed in ("7", "99"):
            proc = subprocess.run(
                [sys.executable, "-c", script],
                capture_output=True,
                text=True,
                cwd=str(REPO),
                env={
                    "PYTHONHASHSEED": seed,
                    "PYTHONPATH": str(REPO),
                    "PATH": "/usr/bin:/bin",
                },
                check=True,
            )
            results.add(proc.stdout.strip())
        assert len(results) == 1


class TestPackageSurface:
    def test_root_exports(self):
        import aiharness

        assert callable(aiharness.evaluate_change)
        assert callable(aiharness.review_resource)
        assert callable(aiharness.run_expectations)
        assert aiharness.__version__

    def test_example_resources_analyze_cleanly(self):
        from aiharness.orchestrator import review_resource

        examples = sorted((REPO / "examples").rglob("*.md"))
        assert examples, "examples directory should ship sample resources"
        for path in examples:
            result = review_resource(path=str(path))
            assert 0 <= result["scorecard"]["total"] <= 100

    def test_repo_dogfood_config_is_valid(self):
        from aiharness.expectations import load_config

        cfg = load_config(str(REPO / ".aiharness.json"))
        assert cfg.resource_globs
