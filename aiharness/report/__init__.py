"""Report exporters for platform-neutral pipeline consumption.

The harness core produces one result model. This package renders it into
the interchange formats CI platforms already understand, so wiring the
harness into a pipeline never requires platform-specific logic inside the
analysis code:

- :mod:`aiharness.report.sarif` — SARIF 2.1.0, the OASIS standard for
  static-analysis results (GitHub code scanning, Azure DevOps, many IDEs).
- :mod:`aiharness.report.codeclimate` — Code Climate issue JSON, which
  GitLab ingests natively as a Code Quality report and renders inline on
  merge requests.
- :mod:`aiharness.report.junit` — JUnit XML, understood by essentially
  every CI system's test reporting UI (GitLab, Jenkins, CircleCI, Azure).

Each exporter is a pure function from the harness result model to text,
so the same run can emit every format without re-analyzing anything.
"""
from __future__ import annotations

from aiharness.report.codeclimate import render_code_quality
from aiharness.report.junit import render_junit
from aiharness.report.sarif import render_sarif

__all__ = ["render_code_quality", "render_junit", "render_sarif"]
