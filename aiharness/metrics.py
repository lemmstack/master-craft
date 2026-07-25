"""Deterministic metric analyzers.

Each analyzer is a pure function ``Resource -> MetricResult`` scoring one
measurable property on a 0–100 scale. Weights vary by resource type; a
weight of 0 marks a metric as not applicable for that type (its score is
excluded from the weighted total but still reported).

Everything here is computed from the resource text alone — no clocks, no
randomness, no network, no filesystem — which is what makes the harness
deterministic and provable.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List

from aiharness.detect import Resource, ResourceType

# ---------------------------------------------------------------------------
# Result type and registration


@dataclass
class MetricResult:
    id: str
    name: str
    score: float
    weight: float
    findings: List[str] = field(default_factory=list)
    details: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "score": round(self.score, 4),
            "weight": self.weight,
            "findings": list(self.findings),
            "details": dict(self.details),
        }


Analyzer = Callable[[Resource], MetricResult]
ALL_ANALYZERS: List[Analyzer] = []


def _clamp(score: float) -> float:
    return max(0.0, min(100.0, score))


def analyzer(metric_id: str, name: str, weights: Dict[ResourceType, float]):
    """Register an analyzer. The wrapped function returns
    (score, findings, details); the wrapper attaches id/name/weight."""

    def decorate(fn):
        def wrapped(resource: Resource) -> MetricResult:
            score, findings, details = fn(resource)
            return MetricResult(
                id=metric_id,
                name=name,
                score=_clamp(float(score)),
                weight=float(weights.get(resource.type, 0.0)),
                findings=list(findings),
                details=dict(details),
            )

        wrapped.metric_id = metric_id
        wrapped.metric_name = name
        wrapped.__name__ = fn.__name__
        ALL_ANALYZERS.append(wrapped)
        return wrapped

    return decorate


# ---------------------------------------------------------------------------
# Text helpers

_FENCE_BLOCK_RE = re.compile(r"^```.*?^```[ \t]*$", re.MULTILINE | re.DOTALL)
_HEADING_LINE_RE = re.compile(r"^(#{1,6})\s+(.*)$", re.MULTILINE)
_WORD_RE = re.compile(r"[A-Za-z0-9_']+")


def strip_code_fences(text: str) -> str:
    return _FENCE_BLOCK_RE.sub("", text)


def words_of(text: str) -> List[str]:
    return _WORD_RE.findall(text)


def sentences_of(text: str) -> List[str]:
    """Split prose into sentences and standalone bullet/instruction lines,
    excluding headings and code fences."""
    prose = strip_code_fences(text)
    prose = _HEADING_LINE_RE.sub("", prose)
    parts: List[str] = []
    for line in prose.splitlines():
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"^[-*+]\s+|^\d+\.\s+", "", line)
        for chunk in re.split(r"(?<=[.!?])\s+", line):
            chunk = chunk.strip()
            if chunk and words_of(chunk):
                parts.append(chunk)
    return parts


def _count_phrases(text: str, phrases: List[str]) -> Dict[str, int]:
    lowered = text.lower()
    counts: Dict[str, int] = {}
    for phrase in phrases:
        n = len(re.findall(rf"\b{re.escape(phrase)}\b", lowered))
        if n:
            counts[phrase] = n
    return counts


# ---------------------------------------------------------------------------
# Structure

_A = ResourceType.AGENT
_S = ResourceType.SKILL
_P = ResourceType.PROMPT
_R = ResourceType.REFERENCE


# Recognized frontmatter fields for Claude Code-style agents and skills.
# See the README support matrix; other providers' formats are out of
# scope and unknown fields are flagged rather than silently accepted.
_KNOWN_FRONTMATTER_FIELDS = frozenset(
    {
        "name",
        "description",
        "tools",
        "allowed-tools",
        "model",
        "color",
        "disable-model-invocation",
        "user-invocable",
        "argument-hint",
        "context",
        "agent",
        "hooks",
        "license",
        "version",
        "metadata",
        "when-to-use",
    }
)


@analyzer(
    "structure.frontmatter",
    "Frontmatter validity",
    {_A: 3.0, _S: 3.0, _P: 0.0, _R: 0.0},
)
def analyze_frontmatter(resource: Resource):
    if resource.type not in (_A, _S):
        return 100.0, [], {"applicable": False}
    from aiharness.frontmatter import split_frontmatter

    fm_text, _ = split_frontmatter(resource.raw)
    if fm_text is None:
        return 0.0, ["frontmatter block is missing"], {}
    if resource.frontmatter_error is not None:
        return (
            20.0,
            [f"frontmatter failed to parse: {resource.frontmatter_error}"],
            {},
        )
    score = 100.0
    findings = []
    for required in ("name", "description"):
        value = resource.frontmatter.get(required)
        if not value:
            score -= 40.0
            findings.append(f"required frontmatter field '{required}' is missing or empty")
    description = resource.frontmatter.get("description")
    if isinstance(description, str) and 0 < len(description) < 20:
        score -= 20.0
        findings.append("frontmatter 'description' is under 20 characters; too thin to route on")
    unknown = sorted(set(resource.frontmatter) - _KNOWN_FRONTMATTER_FIELDS)
    for field_name in unknown:
        findings.append(
            f"unknown frontmatter field '{field_name}' "
            "(not a recognized Claude Code agent/skill field)"
        )
    score -= min(20.0, 5.0 * len(unknown))
    tools = resource.frontmatter.get("tools")
    if tools is not None and not isinstance(tools, (list, str)):
        score -= 10.0
        findings.append(
            f"frontmatter 'tools' should be a list or string, got {type(tools).__name__}"
        )
    return score, findings, {"fields": sorted(resource.frontmatter)}


@analyzer(
    "structure.headings",
    "Heading hierarchy",
    {_A: 2.0, _S: 2.0, _P: 1.0, _R: 3.0},
)
def analyze_headings(resource: Resource):
    headings = [
        (len(m.group(1)), m.group(2).strip())
        for m in _HEADING_LINE_RE.finditer(strip_code_fences(resource.body))
    ]
    word_count = len(words_of(resource.body))
    if not headings:
        if resource.type == _P:
            return 100.0, [], {"headings": 0}
        if resource.type == _R:
            return 60.0, ["reference document has no headings"], {"headings": 0}
        if word_count > 150:
            return 60.0, ["long document has no headings"], {"headings": 0}
        return 100.0, [], {"headings": 0}
    score = 100.0
    findings = []
    if headings[0][0] != 1:
        score -= 20.0
        findings.append("document does not open with a level-1 heading")
    h1_count = sum(1 for level, _ in headings if level == 1)
    if h1_count > 1:
        score -= 10.0
        findings.append(f"document has {h1_count} level-1 headings; expected one")
    for (prev_level, _), (level, title) in zip(headings, headings[1:], strict=False):
        if level > prev_level + 1:
            score -= 20.0
            findings.append(
                f"heading level skips from h{prev_level} to h{level} at '{title}'"
            )
    return score, findings, {"headings": len(headings)}


# ---------------------------------------------------------------------------
# Clarity


@analyzer(
    "clarity.sentence_length",
    "Sentence length",
    {_A: 2.0, _S: 2.0, _P: 2.0, _R: 2.0},
)
def analyze_sentence_length(resource: Resource):
    sentences = sentences_of(resource.body)
    if not sentences:
        return 100.0, [], {"sentences": 0}
    lengths = [len(words_of(s)) for s in sentences]
    mean = sum(lengths) / len(lengths)
    score = 100.0 if mean <= 22 else 100.0 - (mean - 22) * 3.0
    findings = []
    longest = max(lengths)
    if longest > 60:
        score -= 10.0
        findings.append(f"longest sentence runs {longest} words; split it")
    if mean > 22:
        findings.append(f"mean sentence length is {mean:.1f} words; aim for 22 or fewer")
    return score, findings, {"sentences": len(sentences), "mean_words": round(mean, 4)}


_VAGUE_TERMS = [
    "as needed",
    "as required",
    "as appropriate",
    "appropriately",
    "appropriate",
    "properly",
    "etc",
    "and so on",
    "stuff",
    "things",
    "various",
    "somehow",
    "if necessary",
    "accordingly",
    "relevant parts",
]


@analyzer(
    "clarity.ambiguity",
    "Ambiguous language",
    {_A: 2.0, _S: 2.0, _P: 2.0, _R: 1.5},
)
def analyze_ambiguity(resource: Resource):
    prose = strip_code_fences(resource.body)
    counts = _count_phrases(prose, _VAGUE_TERMS)
    total_words = max(len(words_of(prose)), 1)
    hits = sum(counts.values())
    density = hits / total_words * 100.0
    findings = [
        f"vague term '{term}' appears {n} time(s)" for term, n in sorted(counts.items())
    ]
    return 100.0 - density * 12.0, findings, {"hits": hits, "density": round(density, 4)}


_HEDGE_TERMS = [
    "might",
    "may",
    "could",
    "possibly",
    "perhaps",
    "maybe",
    "probably",
    "generally",
    "usually",
    "sometimes",
    "somewhat",
    "sort of",
    "kind of",
]


@analyzer(
    "clarity.hedging",
    "Hedging language",
    {_A: 1.5, _S: 1.5, _P: 1.5, _R: 1.0},
)
def analyze_hedging(resource: Resource):
    prose = strip_code_fences(resource.body)
    counts = _count_phrases(prose, _HEDGE_TERMS)
    total_words = max(len(words_of(prose)), 1)
    hits = sum(counts.values())
    density = hits / total_words * 100.0
    findings = [
        f"hedge word '{term}' appears {n} time(s)" for term, n in sorted(counts.items())
    ]
    return 100.0 - density * 10.0, findings, {"hits": hits, "density": round(density, 4)}


# ---------------------------------------------------------------------------
# Actionability

_IMPERATIVE_VERBS = {
    "add", "always", "answer", "apply", "avoid", "be", "call", "check", "close",
    "compare", "compute", "count", "create", "delete", "describe", "do", "ensure",
    "extract", "fix", "follow", "generate", "handle", "include", "invoke", "keep",
    "list", "load", "log", "make", "mark", "must", "never", "open", "output",
    "parse", "prefer", "produce", "provide", "read", "remove", "rename", "report",
    "respond", "retry", "return", "review", "run", "save", "send", "set", "skip",
    "stop", "summarize", "test", "treat", "update", "use", "validate", "verify",
    "write",
}


@analyzer(
    "actionability.imperatives",
    "Imperative instructions",
    {_A: 2.0, _S: 2.0, _P: 2.0, _R: 0.0},
)
def analyze_imperatives(resource: Resource):
    sentences = sentences_of(resource.body)
    if not sentences:
        return 100.0, [], {"sentences": 0}
    imperative = 0
    for sentence in sentences:
        tokens = [w.lower() for w in words_of(sentence)]
        if not tokens:
            continue
        first = tokens[1] if tokens[0] == "please" and len(tokens) > 1 else tokens[0]
        if first in _IMPERATIVE_VERBS:
            imperative += 1
    fraction = imperative / len(sentences)
    findings = []
    if fraction < 0.5:
        findings.append(
            f"only {imperative} of {len(sentences)} instruction sentences open with an action verb"
        )
    return fraction * 100.0, findings, {
        "imperative": imperative,
        "sentences": len(sentences),
    }


@analyzer(
    "actionability.examples",
    "Concrete examples",
    {_A: 1.5, _S: 2.0, _P: 0.5, _R: 1.5},
)
def analyze_examples(resource: Resource):
    fence_count = len(re.findall(r"^```", resource.body, re.MULTILINE)) // 2
    example_headings = sum(
        1
        for m in _HEADING_LINE_RE.finditer(resource.body)
        if "example" in m.group(2).lower()
    )
    examples = fence_count + example_headings
    word_count = len(words_of(strip_code_fences(resource.body)))
    if examples > 0:
        return 100.0, [], {"examples": examples}
    if word_count < 300:
        return 80.0, ["no concrete examples; consider adding one"], {"examples": 0}
    return 40.0, ["long resource has no concrete examples"], {"examples": 0}


_ASSERTION_RE = re.compile(
    r"\b(must not|must|should not|should|never|always|do not|don't|required|forbidden)\b",
    re.IGNORECASE,
)


@analyzer(
    "actionability.assertions",
    "Testable assertions",
    {_A: 1.5, _S: 1.5, _P: 1.0, _R: 0.0},
)
def analyze_assertions(resource: Resource):
    prose = strip_code_fences(resource.body)
    hits = len(_ASSERTION_RE.findall(prose))
    score = min(100.0, 60.0 + hits * 10.0)
    findings = []
    if hits == 0:
        findings.append("no MUST/NEVER/ALWAYS style constraints; behavior is untestable")
    return score, findings, {"assertions": hits}


# ---------------------------------------------------------------------------
# Efficiency

_TOKEN_BUDGETS = {_P: 2000, _A: 5000, _S: 8000, _R: 12000}


def token_estimate(text: str) -> int:
    return math.ceil(len(text) / 4)


@analyzer(
    "efficiency.length_budget",
    "Length budget",
    {_A: 1.5, _S: 1.5, _P: 1.5, _R: 1.5},
)
def analyze_length_budget(resource: Resource):
    estimate = token_estimate(resource.raw)
    budget = _TOKEN_BUDGETS[resource.type]
    details = {
        "token_estimate": estimate,
        "budget": budget,
        # This is a rough English-prose approximation, not a model
        # tokenizer; code, Unicode, and non-English text can diverge
        # materially. The identity is declared so consumers can judge.
        "estimator": "chars_div_4_approximation",
    }
    if estimate <= budget:
        return 100.0, [], details
    ratio = estimate / budget
    return (
        100.0 - (ratio - 1.0) * 50.0,
        [f"estimated {estimate} tokens exceeds the {budget}-token budget for a {resource.type.value}"],
        details,
    )


@analyzer(
    "efficiency.redundancy",
    "Redundancy",
    {_A: 1.0, _S: 1.0, _P: 1.0, _R: 1.0},
)
def analyze_redundancy(resource: Resource):
    normalized = []
    for line in strip_code_fences(resource.body).splitlines():
        line = re.sub(r"^[-*+]\s+|^\d+\.\s+", "", line.strip())
        key = " ".join(w.lower() for w in words_of(line))
        if key:
            normalized.append(key)
    if not normalized:
        return 100.0, [], {"lines": 0, "duplicates": 0}
    duplicates = len(normalized) - len(set(normalized))
    ratio = duplicates / len(normalized)
    findings = []
    if duplicates:
        findings.append(f"{duplicates} of {len(normalized)} content lines are duplicates")
    return 100.0 - ratio * 200.0, findings, {
        "lines": len(normalized),
        "duplicates": duplicates,
    }


_FILLER_PHRASES = [
    "please note that",
    "it is important to",
    "it should be noted",
    "keep in mind that",
    "remember that",
    "needless to say",
    "in order to",
    "basically",
    "simply",
    "just",
    "actually",
    "really",
    "very",
    "quite",
]


@analyzer(
    "efficiency.filler",
    "Filler phrases",
    {_A: 1.0, _S: 1.0, _P: 1.0, _R: 1.0},
)
def analyze_filler(resource: Resource):
    prose = strip_code_fences(resource.body)
    counts = _count_phrases(prose, _FILLER_PHRASES)
    total_words = max(len(words_of(prose)), 1)
    hits = sum(counts.values())
    density = hits / total_words * 100.0
    findings = [
        f"filler phrase '{p}' appears {n} time(s)" for p, n in sorted(counts.items())
    ]
    return 100.0 - density * 10.0, findings, {"hits": hits, "density": round(density, 4)}


# ---------------------------------------------------------------------------
# Robustness

_PLACEHOLDER_PATTERNS = [
    (re.compile(r"\bTODO\b"), "TODO"),
    (re.compile(r"\bFIXME\b"), "FIXME"),
    (re.compile(r"\bTBD\b"), "TBD"),
    (re.compile(r"\bXXX\b"), "XXX"),
    (re.compile(r"\{\{[^}\n]*\}\}"), "{{...}} template placeholder"),
    (re.compile(r"\[INSERT[^\]\n]*\]", re.IGNORECASE), "[INSERT ...] placeholder"),
    (re.compile(r"<placeholder>", re.IGNORECASE), "<placeholder>"),
]


_INLINE_CODE_RE = re.compile(r"`[^`\n]*`")


@analyzer(
    "robustness.placeholders",
    "Unresolved placeholders",
    {_A: 2.0, _S: 2.0, _P: 2.0, _R: 2.0},
)
def analyze_placeholders(resource: Resource):
    # Only operative prose counts: placeholders inside code fences or
    # inline code spans are documentation of template syntax, not
    # unfinished instructions.
    prose = _INLINE_CODE_RE.sub("", strip_code_fences(resource.body))
    findings = []
    for pattern, label in _PLACEHOLDER_PATTERNS:
        for match in pattern.findall(prose):
            findings.append(f"unresolved placeholder: {label} ({match})")
    return 100.0 - len(findings) * 25.0, findings, {"placeholders": len(findings)}


_STOPWORDS = {
    "a", "an", "and", "are", "at", "be", "by", "for", "from", "in", "is", "it",
    "of", "on", "or", "that", "the", "this", "to", "with", "you", "your",
}


@analyzer(
    "robustness.contradictions",
    "Contradictory rules",
    # Weighted heavily: no longer a validity gate (conditional rules can
    # be false positives), so the score must carry the signal instead.
    {_A: 3.0, _S: 3.0, _P: 3.0, _R: 2.0},
)
def analyze_contradictions(resource: Resource):
    always_sents, never_sents = [], []
    for sentence in sentences_of(resource.body):
        lowered = sentence.lower()
        content = {
            w for w in words_of(lowered) if w not in _STOPWORDS and w not in ("always", "never")
        }
        if re.search(r"\balways\b", lowered):
            always_sents.append((sentence, content))
        if re.search(r"\bnever\b", lowered):
            never_sents.append((sentence, content))
    findings = []
    for a_sent, a_words in always_sents:
        for n_sent, n_words in never_sents:
            if len(a_words & n_words) >= 2:
                findings.append(
                    f"possible contradiction between 'always' rule ({a_sent!r}) "
                    f"and 'never' rule ({n_sent!r})"
                )
    return 100.0 - len(findings) * 30.0, findings, {"conflicts": len(findings)}


_LINK_RE = re.compile(r"\[[^\]]+\]\(([^)\s]+)\)")


def _slugify(title: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", title.lower())
    return re.sub(r"\s+", "-", slug.strip())


@analyzer(
    "robustness.links",
    "Internal link integrity",
    {_A: 1.0, _S: 1.0, _P: 1.0, _R: 2.0},
)
def analyze_links(resource: Resource):
    import os

    body = strip_code_fences(resource.body)
    anchors = {
        _slugify(m.group(2)) for m in _HEADING_LINE_RE.finditer(body)
    }
    findings = []
    checked = 0
    files_checked = 0
    for target in _LINK_RE.findall(body):
        if target.startswith("#"):
            checked += 1
            if target[1:].lower() not in anchors:
                findings.append(
                    f"internal link target '{target}' has no matching heading"
                )
            continue
        # Relative file links are verified only when the resource was
        # loaded from disk; external/absolute targets are never probed.
        if resource.base_dir is None:
            continue
        if "://" in target or target.startswith(("mailto:", "/", "\\")):
            continue
        rel_path = target.split("#", 1)[0]
        if not rel_path:
            continue
        files_checked += 1
        if not os.path.exists(os.path.join(resource.base_dir, rel_path)):
            findings.append(f"relative link target '{rel_path}' does not exist")
    return 100.0 - len(findings) * 25.0, findings, {
        "anchors_checked": checked,
        "files_checked": files_checked,
        "broken": len(findings),
    }


# ---------------------------------------------------------------------------

ALL_ANALYZERS.sort(key=lambda a: a.metric_id)


def run_analyzers(resource: Resource) -> List[MetricResult]:
    """Run every registered analyzer against a resource; results are
    sorted by metric id for stable output."""
    return [a(resource) for a in ALL_ANALYZERS]
