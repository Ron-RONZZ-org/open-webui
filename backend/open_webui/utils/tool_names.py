"""Resolve a called tool name to the closest registered tool.

A model can emit a name that is not the exact key in ``metadata['tools']``: the
bare server name (``embeddable-describe-entity-type``) instead of the
registered ``<connection>_<tool>`` form, or a typo. ``execute_tool_call`` looks
the name up by exact key, so the miss surfaced only as "Tool not found", which
a model reads as "disabled". This module turns the miss into an actionable
suggestion.

Pure stdlib: the unit suite loads it without importing the application.
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping
from typing import Any

CLOSE_MATCH_CUTOFF = 0.6


def _candidate_map(tools: Mapping[str, dict[str, Any]]) -> dict[str, set[str]]:
    """Map every name a tool answers to (resolved, raw, spec) to its resolved key(s)."""
    candidates: dict[str, set[str]] = {}
    for resolved, tool in tools.items():
        spec = tool.get('spec') or {}
        for candidate in (resolved, tool.get('raw_name'), spec.get('name')):
            if isinstance(candidate, str) and candidate:
                candidates.setdefault(candidate, set()).add(resolved)
    return candidates


def suggest_tool_names(
    called_name: str,
    tools: Mapping[str, dict[str, Any]],
    limit: int = 3,
) -> list[str]:
    """Return up to ``limit`` registered names close to ``called_name``.

    Exact matches win outright, including the server's ``raw_name`` — that is
    how a bare call maps back to its prefixed key. Otherwise ``difflib`` ranks
    candidates. The results are resolved keys, the exact strings
    ``execute_tool_call`` accepts.
    """
    if not called_name or not tools or limit <= 0:
        return []

    candidates = _candidate_map(tools)

    if called_name in candidates:
        return sorted(candidates[called_name])[:limit]

    folded = called_name.casefold()
    case_insensitive = sorted(
        {
            resolved
            for candidate, resolved_set in candidates.items()
            if candidate.casefold() == folded
            for resolved in resolved_set
        }
    )
    if case_insensitive:
        return case_insensitive[:limit]

    close = difflib.get_close_matches(
        called_name,
        list(candidates),
        n=max(limit * 3, limit),
        cutoff=CLOSE_MATCH_CUTOFF,
    )
    suggestions: list[str] = []
    for candidate in close:
        for resolved in sorted(candidates[candidate]):
            if resolved not in suggestions:
                suggestions.append(resolved)
        if len(suggestions) >= limit:
            break
    return suggestions[:limit]
