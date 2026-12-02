"""Core data types shared by validation, the review workflow, and retrieval."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Status(str, Enum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    NEEDS_CHANGES = "needs_changes"
    APPROVED = "approved"
    PUBLISHED = "published"
    ARCHIVED = "archived"
    REJECTED = "rejected"


class Severity(str, Enum):
    ERROR = "error"      # blocks the submission
    WARNING = "warning"  # passes to a human reviewer, highlighted
    INFO = "info"        # recorded for the reviewer, no action needed


@dataclass(frozen=True)
class Finding:
    code: str
    severity: Severity
    message: str
    field: str | None = None
    matches: tuple[str, ...] = ()  # ids of related existing records


@dataclass
class Submission:
    """What a contributor sends in. Every field is required for a new entry."""

    title: str = ""
    link: str = ""
    authors: str = ""
    main_idea: str = ""
    problems: str = ""
    solutions: str = ""
    categories: list[str] = field(default_factory=list)
    implement: str = ""
    submitter: str = ""


@dataclass
class Record:
    """An article held by the store (pending or published)."""

    id: str
    title: str
    link: str
    authors: str
    main_idea: str
    problems: str
    solutions: str
    implement: str
    categories: list[str]
    status: Status = Status.PUBLISHED
    submitter: str = ""
    reviewer: str = ""
    history: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Everything reviewers wrote; this is what retrieval indexes."""
        parts = [
            self.title,
            self.main_idea,
            f"Problems: {self.problems}" if self.problems else "",
            f"Solutions: {self.solutions}" if self.solutions else "",
            f"How to apply: {self.implement}" if self.implement else "",
        ]
        return "\n".join(p for p in parts if p)
