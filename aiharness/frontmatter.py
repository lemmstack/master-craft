"""YAML frontmatter parsing with deterministic, strict diagnostics.

Frontmatter is YAML, so provider validation must use a real YAML parser rather
than a hand-written subset.  The loader is safe, rejects duplicate mapping
keys, and keeps timestamps as strings so parsed metadata remains JSON-safe.
"""
from __future__ import annotations

from typing import Optional, Tuple

import yaml
from yaml.constructor import ConstructorError
from yaml.nodes import MappingNode

FENCE = "---"


class _FrontmatterLoader(yaml.SafeLoader):
    """Safe loader with duplicate-key rejection and string timestamps."""


_FrontmatterLoader.yaml_implicit_resolvers = {
    key: list(resolvers)
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
for first_char, resolvers in _FrontmatterLoader.yaml_implicit_resolvers.items():
    _FrontmatterLoader.yaml_implicit_resolvers[first_char] = [
        resolver
        for resolver in resolvers
        if resolver[0] != "tag:yaml.org,2002:timestamp"
    ]


def _construct_unique_mapping(loader, node, deep=False):
    if not isinstance(node, MappingNode):
        raise ConstructorError(
            None,
            None,
            f"expected a mapping node, got {node.id}",
            node.start_mark,
        )
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError as exc:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                "found an unhashable mapping key",
                key_node.start_mark,
            ) from exc
        if duplicate:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_FrontmatterLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def split_frontmatter(text: str) -> Tuple[Optional[str], str]:
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].rstrip("\r\n") != FENCE:
        return None, text
    for idx in range(1, len(lines)):
        if lines[idx].rstrip("\r\n") == FENCE:
            fm = "".join(lines[1:idx]).rstrip("\n")
            body = "".join(lines[idx + 1 :])
            return fm, body
    return None, text


def _yaml_error(exc: yaml.YAMLError) -> ValueError:
    mark = getattr(exc, "problem_mark", None)
    problem = getattr(exc, "problem", None) or str(exc).splitlines()[0]
    if mark is not None:
        return ValueError(f"line {mark.line + 1}: {problem}")
    return ValueError(problem)


def parse_frontmatter(text: str) -> dict:
    """Parse YAML frontmatter or raise a stable, line-qualified error."""
    try:
        data = yaml.load(text, Loader=_FrontmatterLoader)
    except yaml.YAMLError as exc:
        raise _yaml_error(exc) from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(
            f"line 1: frontmatter must be a mapping, got {type(data).__name__}"
        )
    if not all(isinstance(key, str) for key in data):
        raise ValueError("line 1: every frontmatter key must be a string")
    return data


def frontmatter_key_lines(fm_text: str) -> dict:
    """Map top-level keys to one-based source lines in the full document."""
    try:
        root = yaml.compose(fm_text, Loader=_FrontmatterLoader)
    except yaml.YAMLError:
        return {}
    if not isinstance(root, MappingNode):
        return {}
    lines = {}
    for key_node, _ in root.value:
        if isinstance(key_node.value, str) and key_node.value not in lines:
            # Frontmatter begins on document line 2.
            lines[key_node.value] = key_node.start_mark.line + 2
    return lines
