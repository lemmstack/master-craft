"""aiharness — deterministic testing harness for AI resources.

Analyzes agents, skills, prompts, and reference documents with purely
static, deterministic metrics; compares versions to produce
improved/degraded verdicts; and proves its own determinism.

Orchestrator embedding surface::

    from aiharness import review_resource, evaluate_change, run_expectations
"""
__version__ = "0.1.0"

from aiharness.orchestrator import (  # noqa: E402
    evaluate_change,
    review_resource,
    run_expectations,
)

__all__ = ["evaluate_change", "review_resource", "run_expectations", "__version__"]
