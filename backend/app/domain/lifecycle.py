"""Case state machine (PRD section 8). Only this table changes a status."""

from datetime import date, timedelta
from enum import StrEnum


class Status(StrEnum):
    NEW = "NEW"
    CLEAN = "CLEAN"
    INVESTIGATING = "INVESTIGATING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    AWAITING_CARRIER = "AWAITING_CARRIER"
    VERIFYING = "VERIFYING"
    RESOLVED = "RESOLVED"
    ACCEPTED = "ACCEPTED"
    ESCALATED = "ESCALATED"


S = Status
TRANSITIONS: dict[Status, frozenset[Status]] = {
    S.NEW: frozenset({S.CLEAN, S.INVESTIGATING}),
    S.INVESTIGATING: frozenset({S.AWAITING_APPROVAL, S.ESCALATED}),
    # ESCALATED here is required by section 7.1; see docs/decisions/0001.
    S.AWAITING_APPROVAL: frozenset({S.AWAITING_CARRIER, S.ACCEPTED, S.INVESTIGATING, S.ESCALATED}),
    S.AWAITING_CARRIER: frozenset({S.VERIFYING, S.AWAITING_APPROVAL, S.ESCALATED}),
    S.VERIFYING: frozenset({S.RESOLVED, S.INVESTIGATING, S.ESCALATED}),
    S.ESCALATED: frozenset({S.INVESTIGATING, S.ACCEPTED}),
    S.CLEAN: frozenset(),
    S.RESOLVED: frozenset(),
    S.ACCEPTED: frozenset(),
}

FOLLOW_UP_DAYS = (7, 21, 45)  # after sending
ESCALATE_AFTER_DAYS = 60
CONTEST_WINDOW_DAYS = 180
CONTEST_WARNING_DAYS = 30


def give_up_reason(follow_ups_sent: int, days_since_first_send: int) -> str | None:
    """Why an unsatisfactory carrier reply should go to a person, not get another follow-up."""
    if days_since_first_send >= ESCALATE_AFTER_DAYS:
        return f"no resolution in {ESCALATE_AFTER_DAYS} days"
    if follow_ups_sent >= len(FOLLOW_UP_DAYS):
        return f"still unresolved after {len(FOLLOW_UP_DAYS)} follow-ups"
    return None


class IllegalTransition(Exception):
    pass


def transition(current: Status, new: Status) -> Status:
    if new not in TRANSITIONS[current]:
        raise IllegalTransition(f"{current} -> {new}")
    return new


def contest_by(received: date) -> date:
    return received + timedelta(days=CONTEST_WINDOW_DAYS)


def contest_warning(deadline: date, today: date) -> bool:
    return (deadline - today).days <= CONTEST_WARNING_DAYS
