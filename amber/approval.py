"""The human approval gate.

Anything that cannot be undone - sending an email, placing an order - is
queued here and only executed after a human approves it. Denials are recorded
in the audit trail too. This is a hard rule of Track 01: *asks a human before
anything that can't be undone.*
"""

from __future__ import annotations

from .models import JobState


def request_approval(state: JobState, action: dict) -> str:
    """Queue an irreversible action for human approval."""
    if action["action_id"] in state.pending_approvals and \
            any(a["action_id"] == action["action_id"] for a in state.pending_approvals):
        return action["action_id"]
    state.pending_approvals.append(action)
    return action["action_id"]


def approve(state: JobState, action_id: str) -> dict | None:
    """Approve a queued action. Returns the action, or None if unknown."""
    for i, a in enumerate(state.pending_approvals):
        if a["action_id"] == action_id:
            state.pending_approvals.pop(i)
            a["approved"] = True
            return a
    return None


def deny(state: JobState, action_id: str) -> dict | None:
    """Deny a queued action. Returns the action, or None if unknown."""
    for i, a in enumerate(state.pending_approvals):
        if a["action_id"] == action_id:
            state.pending_approvals.pop(i)
            a["denied"] = True
            return a
    return None


def has_pending(state: JobState) -> bool:
    return len(state.pending_approvals) > 0
