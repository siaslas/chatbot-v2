"""In-memory store (JSON-persistable) that keeps pending and published records apart.

Only PUBLISHED records are ever handed to retrieval. Layer 1 failures are returned to the
submitter and are not stored.
"""
from __future__ import annotations

import json
import threading
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .models import Finding, Record, Severity, Status, Submission
from .normalize import base_id, split_categories
from .validate import ValidationResult, validate_submission
from .workflow import Role, WorkflowError, transition


@dataclass
class SubmitOutcome:
    result: ValidationResult
    record: Record | None = None  # None when blocked by Layer 1


class Store:
    def __init__(self) -> None:
        self.records: dict[str, Record] = {}
        self.findings: dict[str, list[Finding]] = {}  # Layer 1 findings shown to the reviewer
        self._lock = threading.RLock()

    # ---- ids / views -------------------------------------------------------------------
    def _new_id(self, sub: Submission) -> str:
        base = base_id(sub.title, sub.link, sub.authors)
        rid, n = base, 2
        while rid in self.records:
            rid, n = f"{base}-{n}", n + 1
        return rid

    def get(self, rid: str) -> Record:
        try:
            return self.records[rid]
        except KeyError:
            raise WorkflowError(f"No record {rid}.") from None

    def published(self) -> list[Record]:
        return [r for r in self.records.values() if r.status is Status.PUBLISHED]

    def queue(self) -> list[Record]:
        """What a reviewer needs to look at."""
        return [r for r in self.records.values() if r.status is Status.SUBMITTED]

    # ---- legacy import (grandfathered rows are not blocked) ----------------------------
    def import_legacy(self, records: list[Record]) -> int:
        with self._lock:
            for r in records:
                r.status = Status.PUBLISHED
                self.records[r.id] = r
        return len(records)

    # ---- submission flow ---------------------------------------------------------------
    def submit(self, sub: Submission) -> SubmitOutcome:
        with self._lock:  # one at a time so concurrent duplicates cannot both pass
            res = validate_submission(sub, self.records.values())
            if not res.ok:
                return SubmitOutcome(res, None)
            cats, _ = split_categories(sub.categories)
            rec = Record(
                id=self._new_id(sub), title=sub.title.strip(), link=sub.link.strip(), authors=sub.authors.strip(),
                main_idea=sub.main_idea.strip(), problems=sub.problems.strip(), solutions=sub.solutions.strip(),
                implement=sub.implement.strip(), categories=cats, status=Status.SUBMITTED, submitter=sub.submitter,
            )
            rec.history.append(f"submitted by {sub.submitter or 'anonymous'}")
            self.records[rec.id] = rec
            self.findings[rec.id] = [f for f in res.findings if f.severity is not Severity.ERROR]
            return SubmitOutcome(res, rec)

    def resubmit(self, rid: str, sub: Submission, actor: str) -> SubmitOutcome:
        with self._lock:
            rec = self.get(rid)
            others = [r for r in self.records.values() if r.id != rid]
            res = validate_submission(sub, others)
            if not res.ok:
                return SubmitOutcome(res, None)
            transition(rec, Status.SUBMITTED, actor, Role.SUBMITTER, "resubmitted")
            cats, _ = split_categories(sub.categories)
            rec.title, rec.link, rec.authors = sub.title.strip(), sub.link.strip(), sub.authors.strip()
            rec.main_idea, rec.problems, rec.solutions = sub.main_idea.strip(), sub.problems.strip(), sub.solutions.strip()
            rec.implement, rec.categories = sub.implement.strip(), cats
            self.findings[rid] = [f for f in res.findings if f.severity is not Severity.ERROR]
            return SubmitOutcome(res, rec)

    # ---- review / publish --------------------------------------------------------------
    def review(self, rid: str, action: str, actor: str, role: Role, note: str = "") -> Record:
        target = {"approve": Status.APPROVED, "request_changes": Status.NEEDS_CHANGES, "reject": Status.REJECTED}.get(action)
        if target is None:
            raise WorkflowError(f"Unknown review action '{action}'.")
        with self._lock:
            return transition(self.get(rid), target, actor, role, note)

    def publish(self, rid: str, actor: str, role: Role = Role.ADMIN) -> Record:
        with self._lock:
            return transition(self.get(rid), Status.PUBLISHED, actor, role)

    def archive(self, rid: str, actor: str, role: Role = Role.ADMIN) -> Record:
        with self._lock:
            return transition(self.get(rid), Status.ARCHIVED, actor, role)

    # ---- persistence -------------------------------------------------------------------
    def save(self, path: str | Path) -> None:
        data = [{**asdict(r), "status": r.status.value} for r in self.records.values()]
        Path(path).write_text(json.dumps(data, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Store":
        store = cls()
        for d in json.loads(Path(path).read_text(encoding="utf-8")):
            d["status"] = Status(d["status"])
            store.records[d["id"]] = Record(**d)
        return store


def audit_records(records: list[Record]) -> Counter:
    """How many existing records would fail today's rules? (Used to report legacy gaps.)"""
    counts: Counter = Counter()
    for r in records:
        sub = Submission(r.title, r.link, r.authors, r.main_idea, r.problems, r.solutions, list(r.categories), r.implement)
        for f in validate_submission(sub, []).errors:
            counts[f.code if not f.field else f"{f.code}:{f.field}"] += 1
    return counts
