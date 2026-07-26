"""Tests for the deterministic metric analyzers.

Assertions pin down: score bounds [0, 100], perfect/worst boundary
behavior, and strict orderings (better text must outscore worse text).
All analyzers are pure functions of the Resource, so they must be
deterministic across repeated runs.
"""
import pytest

from aiharness.detect import resource_from_text
from aiharness.metrics import ALL_ANALYZERS, run_analyzers
from aiharness.metrics import (
    analyze_ambiguity,
    analyze_assertions,
    analyze_contradictions,
    analyze_examples,
    analyze_filler,
    analyze_frontmatter,
    analyze_headings,
    analyze_hedging,
    analyze_imperatives,
    analyze_length_budget,
    analyze_links,
    analyze_placeholders,
    analyze_redundancy,
    analyze_sentence_length,
)


def make(path, text, type_override=None):
    return resource_from_text(path, text, type_override=type_override)


GOOD_AGENT = """---
name: code-reviewer
description: Review pull request diffs and report defects with file and line references.
tools: [Read, Grep]
---
# Code Reviewer

Review the diff line by line. Report each defect with its file path and line number.

## Rules

- Report only defects you can prove from the diff.
- Never speculate about code you have not read.

## Example

```text
src/app.py:42 – off-by-one in pagination loop
```
"""


class TestScoreBounds:
    @pytest.mark.parametrize("analyzer", ALL_ANALYZERS, ids=lambda a: a.metric_id)
    def test_scores_within_bounds_on_good_agent(self, analyzer):
        result = analyzer(make("agents/reviewer.md", GOOD_AGENT))
        assert 0.0 <= result.score <= 100.0
        assert result.id == analyzer.metric_id

    @pytest.mark.parametrize("analyzer", ALL_ANALYZERS, ids=lambda a: a.metric_id)
    def test_scores_within_bounds_on_empty_prompt(self, analyzer):
        result = analyzer(make("prompts/empty.txt", ""))
        assert 0.0 <= result.score <= 100.0


class TestFrontmatter:
    def test_complete_frontmatter_scores_100(self):
        r = make("agents/a.md", GOOD_AGENT)
        assert analyze_frontmatter(r).score == 100.0

    def test_missing_description_penalized(self):
        r = make("agents/a.md", "---\nname: x\n---\nbody\n")
        result = analyze_frontmatter(r)
        assert result.score < 100.0
        assert any("description" in f for f in result.findings)

    def test_absent_frontmatter_on_agent_scores_0(self):
        r = make("agents/a.md", "# No frontmatter\n")
        assert analyze_frontmatter(r).score == 0.0

    def test_parse_error_reported(self):
        r = make("agents/a.md", "---\nnot yaml here\n---\nbody\n")
        result = analyze_frontmatter(r)
        assert result.score < 50.0
        assert any("parse" in f.lower() for f in result.findings)

    def test_not_applicable_for_prompt(self):
        r = make("prompts/p.txt", "Summarize the text.")
        result = analyze_frontmatter(r)
        assert result.weight == 0.0
        assert result.score == 100.0


class TestHeadings:
    def test_clean_hierarchy_scores_100(self):
        r = make("docs/ref.md", "# Title\n\n## A\n\ntext\n\n## B\n\n### B1\n\ntext\n")
        assert analyze_headings(r).score == 100.0

    def test_skipped_level_penalized(self):
        r = make("docs/ref.md", "# Title\n\n### Jumped\n\ntext\n")
        result = analyze_headings(r)
        assert result.score < 100.0
        assert any("skip" in f.lower() for f in result.findings)

    def test_reference_without_headings_penalized(self):
        r = make("docs/ref.md", "just a wall of text with no structure\n")
        assert analyze_headings(r).score < 100.0

    def test_prompt_without_headings_fine(self):
        r = make("prompts/p.txt", "Summarize the text in three bullets.")
        assert analyze_headings(r).score == 100.0


class TestSentenceLength:
    def test_short_sentences_score_100(self):
        r = make("prompts/p.txt", "Summarize the text. Use three bullets. Be concise.")
        assert analyze_sentence_length(r).score == 100.0

    def test_run_on_sentences_penalized(self):
        long_sentence = ("word " * 60).strip() + "."
        r = make("prompts/p.txt", long_sentence)
        assert analyze_sentence_length(r).score < 100.0

    def test_empty_text_scores_100(self):
        r = make("prompts/p.txt", "")
        assert analyze_sentence_length(r).score == 100.0


class TestAmbiguityAndHedging:
    def test_vague_terms_penalized(self):
        vague = "Handle things appropriately and update stuff as needed, etc."
        crisp = "Rename the variable to user_count and update both call sites."
        assert (
            analyze_ambiguity(make("p.txt", vague)).score
            < analyze_ambiguity(make("p.txt", crisp)).score
        )

    def test_hedging_penalized(self):
        hedgy = "You might possibly want to perhaps consider maybe updating it."
        direct = "Update the configuration file before deploying."
        assert (
            analyze_hedging(make("p.txt", hedgy)).score
            < analyze_hedging(make("p.txt", direct)).score
        )

    def test_findings_name_the_terms(self):
        r = make("p.txt", "Do this as needed and handle stuff appropriately.")
        result = analyze_ambiguity(r)
        assert result.findings
        assert any("as needed" in f for f in result.findings)


class TestImperatives:
    def test_imperative_instructions_score_high(self):
        text = "Read the file. Report the errors. Fix the bug. Run the tests."
        r = make("prompts/p.txt", text)
        assert analyze_imperatives(r).score >= 75.0

    def test_descriptive_text_scores_lower_than_imperative(self):
        desc = "The system is responsible for the handling of the errors."
        imp = "Handle each error. Log the stack trace. Retry twice."
        assert (
            analyze_imperatives(make("prompts/a.txt", desc)).score
            < analyze_imperatives(make("prompts/b.txt", imp)).score
        )

    def test_reference_docs_not_weighted(self):
        r = make("docs/ref.md", "# API\n\nThe endpoint returns users.\n")
        assert analyze_imperatives(r).weight == 0.0


class TestExamplesAndAssertions:
    def test_code_fence_counts_as_example(self):
        with_example = "Do the task.\n\n```python\nprint('hi')\n```\n"
        without = "Do the task.\n"
        assert (
            analyze_examples(make("skills/s/SKILL.md", with_example)).score
            > analyze_examples(make("skills/s/SKILL.md", without)).score
        )

    def test_assertions_rewarded_up_to_saturation(self):
        none = "Do the task somehow.\n"
        some = "You MUST validate input. NEVER log secrets. ALWAYS close the file.\n"
        assert (
            analyze_assertions(make("p.txt", some)).score
            > analyze_assertions(make("p.txt", none)).score
        )


class TestEfficiency:
    def test_within_budget_scores_100(self):
        r = make("prompts/p.txt", "Summarize the document.")
        result = analyze_length_budget(r)
        assert result.score == 100.0
        assert result.details["token_estimate"] > 0

    def test_over_budget_penalized(self):
        r = make("prompts/p.txt", "word " * 6000)
        assert analyze_length_budget(r).score < 100.0

    def test_duplicate_lines_penalized(self):
        dup = "Check the input.\nDo the work.\nCheck the input.\nDo the work.\n"
        uniq = "Check the input.\nDo the work.\nWrite the report.\nSend it.\n"
        assert (
            analyze_redundancy(make("p.txt", dup)).score
            < analyze_redundancy(make("p.txt", uniq)).score
        )

    def test_filler_phrases_penalized(self):
        filler = (
            "Please note that it is important to remember that in order to "
            "proceed you should basically just do the task."
        )
        lean = "Do the task."
        assert (
            analyze_filler(make("p.txt", filler)).score
            < analyze_filler(make("p.txt", lean)).score
        )


class TestRobustness:
    def test_placeholders_penalized(self):
        r = make("p.txt", "Do the thing. TODO: finish this. Insert {{name}} here.")
        result = analyze_placeholders(r)
        assert result.score < 100.0
        assert len(result.findings) >= 2

    def test_clean_text_scores_100(self):
        r = make("p.txt", "Do the thing carefully and report the result.")
        assert analyze_placeholders(r).score == 100.0

    def test_contradictions_detected(self):
        text = "Always delete temporary files.\nNever delete temporary files.\n"
        result = analyze_contradictions(make("p.txt", text))
        assert result.score < 100.0
        assert result.findings

    def test_no_contradiction_for_distinct_topics(self):
        text = "Always validate input.\nNever log credentials.\n"
        assert analyze_contradictions(make("p.txt", text)).score == 100.0

    def test_broken_anchor_detected(self):
        text = "# Title\n\nSee [rules](#missing-section).\n\n## Real Section\n"
        result = analyze_links(make("docs/d.md", text))
        assert result.score < 100.0
        assert any("#missing-section" in f for f in result.findings)

    def test_valid_anchor_ok(self):
        text = "# Title\n\nSee [rules](#real-section).\n\n## Real Section\n"
        assert analyze_links(make("docs/d.md", text)).score == 100.0


class TestRunAnalyzers:
    def test_returns_all_metrics_sorted_by_id(self):
        results = run_analyzers(make("agents/a.md", GOOD_AGENT))
        ids = [m.id for m in results]
        assert ids == sorted(ids)
        assert len(ids) == len(ALL_ANALYZERS)
        assert len(set(ids)) == len(ids)

    def test_deterministic_across_runs(self):
        r = make("agents/a.md", GOOD_AGENT)
        first = [(m.id, m.score, tuple(m.findings)) for m in run_analyzers(r)]
        second = [(m.id, m.score, tuple(m.findings)) for m in run_analyzers(r)]
        assert first == second

