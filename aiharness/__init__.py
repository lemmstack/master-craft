"""aiharness — deterministic testing harness for AI resources."""
__version__ = "0.1.0"

from aiharness.orchestrator import (  # noqa: E402
    evaluate_change,
    review_resource,
    run_expectations,
)
from aiharness.calibration import apply_metric_calibration  # noqa: E402

apply_metric_calibration()

__all__ = ["evaluate_change", "review_resource", "run_expectations", "__version__"]

