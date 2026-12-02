"""Layer 2: who may move a record between statuses.

Draft -> Submitted -> (Approved | Needs changes | Rejected); Approved -> Published (admin only);
Published -> Archived. Nobody approves their own submission.
"""
from __future__ import annotations

from enum import Enum

from .models import Record, Status


class Role(str, Enum):
    SUBMITTER = "submitter"
    REVIEWER = "reviewer"
    ADMIN = "admin"


class WorkflowError(Exception):
    pass


S, R, A = Role.SUBMITTER, Role.REVIEWER, Role.ADMIN

ALLOWED: dict[tuple[Status, Status], set[Role]] = {
    (Status.DRAFT, Status.SUBMITTED): {S, A},
    (Status.NEEDS_CHANGES, Status.SUBMITTED): {S, A},
    (Status.SUBMITTED, Status.APPROVED): {R, A},
    (Status.SUBMITTED, Status.NEEDS_CHANGES): {R, A},
    (Status.SUBMITTED, Status.REJECTED): {R, A},
    (Status.APPROVED, Status.PUBLISHED): {A},
    (Status.PUBLISHED, Status.ARCHIVED): {A},
}

REVIEW_TARGETS = {Status.APPROVED, Status.NEEDS_CHANGES, Status.REJECTED}


def transition(rec: Record, to: Status, actor: str, role: Role, note: str = "") -> Record:
    allowed = ALLOWED.get((rec.status, to))
    if allowed is None:
        raise WorkflowError(f"Cannot move from {rec.status.value} to {to.value}.")
    if role not in allowed:
        raise WorkflowError(f"A {role.value} cannot move {rec.status.value} -> {to.value}.")
    if to in REVIEW_TARGETS and actor and actor == rec.submitter:
        raise WorkflowError("Reviewers cannot review their own submission.")
    if to is Status.SUBMITTED and role is Role.SUBMITTER and actor != rec.submitter:
        raise WorkflowError("Only the original submitter can (re)submit this entry.")
    if to is Status.PUBLISHED and not rec.reviewer:
        raise WorkflowError("Only a reviewed (approved) entry can be published.")
    if to in REVIEW_TARGETS:
        rec.reviewer = actor
    rec.history.append(f"{rec.status.value}->{to.value} by {actor} ({role.value})" + (f": {note}" if note else ""))
    rec.status = to
    return rec
