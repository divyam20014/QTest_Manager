"""Reproduction steps: conversion between text and structured steps."""

import re
from collections.abc import Iterable
from typing import Any, cast

from app.core.text_sanitize import sanitize_markdown
from app.models.defect import Defect
from app.schemas.defect import (
    ReproStepIn,
)
from app.services.defect_service.validation import _blank

# --- repro steps ------------------------------------------------------------------------

_NUMBERING = re.compile(r"^\s*\d+\s*[.):-]\s*")


def steps_to_json(steps: Iterable[ReproStepIn]) -> list[dict[str, Any]]:
    """Steps renumbered 1..n from list order, as stored in `defects.repro_steps`."""
    out: list[dict[str, Any]] = []
    for index, step in enumerate(steps, start=1):
        item: dict[str, Any] = {
            "step_no": index,
            "action": step.action,
            "test_data": step.test_data,
            "expected_result": step.expected_result,
        }
        if step.failed:
            item["failed"] = True
        out.append(item)
    return out


def _split_legacy_line(raw: str) -> list[str]:
    """The CSV template writes '1. a|2. b' on one line: split it on the bars."""
    parts = raw.split("|")
    if len(parts) > 1 and all(_NUMBERING.match(p) for p in parts if p.strip()):
        return parts
    return [raw]


def steps_from_text(text: str | None) -> list[ReproStepIn]:
    """Legacy free text -> steps: one per non-empty line (a leading '1.' is dropped)."""
    if _blank(text):
        return []
    out: list[ReproStepIn] = []
    for raw in cast(str, text).splitlines():
        for line in _split_legacy_line(raw):
            cleaned = sanitize_markdown(_NUMBERING.sub("", line))
            if cleaned:
                out.append(ReproStepIn(action=cleaned[:2000]))
    return out


def render_steps_text(steps: list[dict[str, Any]]) -> str:
    """The legacy `steps_to_reproduce` rendering of structured steps."""
    lines: list[str] = []
    for step in steps:
        line = f"{step['step_no']}. {step['action']}"
        if step.get("test_data"):
            line += f"\n   Test data: {step['test_data']}"
        if step.get("expected_result"):
            line += f"\n   Expected: {step['expected_result']}"
        lines.append(line)
    return "\n".join(lines)


def effective_repro_steps(defect: Defect) -> list[dict[str, Any]] | None:
    """Stored steps, or (legacy rows) steps derived from the free text."""
    if defect.repro_steps is not None:
        return list(defect.repro_steps)
    derived = steps_from_text(defect.steps_to_reproduce)
    return steps_to_json(derived) if derived else None


def _steps_from_request(
    steps: list[ReproStepIn] | None, legacy_text: str | None
) -> list[ReproStepIn] | None:
    """Structured steps win over the legacy text; the text alone is converted."""
    if steps is not None:
        return steps
    if legacy_text is not None:
        return steps_from_text(legacy_text)
    return None
