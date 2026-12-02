"""Layer 1: automated checks for a new submission.

Any ERROR blocks the submission. WARNINGs let it through to a human reviewer with the findings
attached. INFO is recorded for context. Duplicate checks run against every existing record that
is not rejected (published AND pending), so two near-identical submissions cannot both pass.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from .models import Finding, Record, Severity, Status, Submission
from .normalize import (
    canonical_source,
    is_placeholder,
    is_similar,
    normalize_text,
    split_categories,
    valid_url,
)

REQUIRED = ("title", "link", "authors", "main_idea", "problems", "solutions", "categories", "implement")
MIN_LEN = {"title": 8, "main_idea": 40, "problems": 20, "solutions": 20, "implement": 20, "authors": 3}
MAX_LEN = {"title": 300, "authors": 500, "main_idea": 4000, "problems": 4000, "solutions": 4000, "implement": 4000, "link": 2048}

SUMMARY_SAME = 0.90  # at or above: the summaries are treated as the same text
TITLE_NEAR = 0.92    # at or above (but not equal): titles are suspiciously close

UNSAFE_MARKERS = (
    "<script", "</", "javascript:", "ignore previous instructions", "ignore all previous",
    "disregard the above", "system prompt",
)


@dataclass
class ValidationResult:
    findings: list[Finding] = field(default_factory=list)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.ERROR]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity is Severity.WARNING]

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def decision(self) -> str:
        """'reject' (blocked) or 'review' (passed Layer 1, goes to a human)."""
        return "review" if self.ok else "reject"

    def codes(self) -> set[str]:
        return {f.code for f in self.findings}


def _add(res: ValidationResult, code: str, sev: Severity, msg: str, fld: str | None = None, matches=()):
    res.findings.append(Finding(code, sev, msg, fld, tuple(matches)))


def _check_fields(sub: Submission, res: ValidationResult) -> None:
    for fld in REQUIRED:
        value = getattr(sub, fld)
        if fld == "categories":
            good, bad = split_categories(value)
            if not good and not bad:
                _add(res, "missing_field", Severity.ERROR, "THRIVE area is required.", fld)
            elif bad:
                _add(res, "unknown_category", Severity.ERROR, f"Unrecognized THRIVE area(s): {', '.join(bad)}.", fld)
            continue
        text = str(value or "")
        if is_placeholder(text):
            _add(res, "missing_field", Severity.ERROR, f"{fld} is required (empty or placeholder).", fld)
            continue
        if fld != "link" and len(text.strip()) < MIN_LEN.get(fld, 0):
            _add(res, "too_short", Severity.ERROR, f"{fld} is too short (min {MIN_LEN[fld]} characters).", fld)
        if len(text) > MAX_LEN.get(fld, 10_000):
            _add(res, "too_long", Severity.ERROR, f"{fld} is too long (max {MAX_LEN[fld]} characters).", fld)
        lowered = text.lower()
        if any(m in lowered for m in UNSAFE_MARKERS):
            _add(res, "unsafe_text", Severity.ERROR, f"{fld} contains markup or instruction-like text.", fld)
    if not is_placeholder(sub.link):
        if not valid_url(sub.link) or not canonical_source(sub.link):
            _add(res, "invalid_link", Severity.ERROR, "Link must be a valid http(s) URL.", "link")


def _check_duplicates(sub: Submission, existing: Iterable[Record], res: ValidationResult) -> None:
    t = normalize_text(sub.title)
    src = canonical_source(sub.link)
    full = " ".join([sub.main_idea, sub.problems, sub.solutions])
    for rec in existing:
        if rec.status is Status.REJECTED:
            continue
        same_title = t == normalize_text(rec.title)
        same_source = bool(src) and src == canonical_source(rec.link)
        rec_full = " ".join([rec.main_idea, rec.problems, rec.solutions])
        same_summary = is_similar(sub.main_idea, rec.main_idea, SUMMARY_SAME) or is_similar(full, rec_full, SUMMARY_SAME)
        near_title = (not same_title) and is_similar(sub.title, rec.title, TITLE_NEAR)
        who = f"'{rec.title}' ({rec.id}, {rec.status.value})"

        if same_source and same_summary:
            _add(res, "duplicate", Severity.ERROR, f"Same source and same summary as {who}.", None, [rec.id])
        elif same_title and same_summary:
            _add(res, "same_summary_different_source", Severity.WARNING,
                 f"Same title and same summary as {who} but a different source (repost or mirror?).", None, [rec.id])
        elif same_title and same_source:
            _add(res, "second_review_same_source", Severity.WARNING,
                 f"Same title and source as {who} with a different summary (second review of one paper?).", None, [rec.id])
        elif same_source:
            _add(res, "same_source_different_title", Severity.WARNING,
                 f"Same source as {who} under a different title.", None, [rec.id])
        elif same_summary:
            _add(res, "same_summary_different_source_title", Severity.WARNING,
                 f"Summary matches {who} but title and source differ (possible copy).", None, [rec.id])
        elif same_title:
            _add(res, "shared_title_distinct", Severity.INFO,
                 f"Shares a title with {who} but source and summary differ; treated as a distinct article.", None, [rec.id])
        elif near_title:
            _add(res, "similar_title", Severity.WARNING, f"Title is very similar to {who}.", None, [rec.id])


def validate_submission(sub: Submission, existing: Iterable[Record] = ()) -> ValidationResult:
    res = ValidationResult()
    _check_fields(sub, res)
    if not is_placeholder(sub.title) and not is_placeholder(sub.main_idea):
        _check_duplicates(sub, list(existing), res)
    order = {Severity.ERROR: 0, Severity.WARNING: 1, Severity.INFO: 2}
    res.findings.sort(key=lambda f: order[f.severity])
    return res
