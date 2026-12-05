"""Structured data models for Amber Computer.

Every tool call and every step in the agent loop produces structured output
(dicts / dataclasses) - never free text alone - so another agent (or Amber)
can consume it programmatically.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional


# ---------------------------------------------------------------------------
# Sources & evidence
# ---------------------------------------------------------------------------

@dataclass
class Source:
    """A citation for where a fact came from."""

    doc: str          # e.g. "data/project_alpha/submittals.json"
    location: str     # e.g. "row SUB-104" or "page 3" or "email M-2001"
    quote: str = ""   # the exact words / values the fact was read from

    def to_dict(self) -> dict:
        return asdict(self)


# ---------------------------------------------------------------------------
# Tool results
# ---------------------------------------------------------------------------

@dataclass
class ToolResult:
    """Structured result of a tool call.

    Every result carries its sources and a confidence score. Confidence below
    THRESHOLD_NEEDS_HUMAN is flagged so the agent hands the decision to a
    person instead of guessing.
    """

    ok: bool
    data: Any
    sources: list[Source] = field(default_factory=list)
    confidence: float = 1.0
    needs_human: bool = False
    note: str = ""

    THRESHOLD_NEEDS_HUMAN = 0.70

    def to_dict(self) -> dict:
        d = {
            "ok": self.ok,
            "data": self.data,
            "sources": [s.to_dict() for s in self.sources],
            "confidence": round(self.confidence, 3),
            "needs_human": self.needs_human or self.confidence < self.THRESHOLD_NEEDS_HUMAN,
        }
        if self.note:
            d["note"] = self.note
        return d


# ---------------------------------------------------------------------------
# Job state & actions
# ---------------------------------------------------------------------------

@dataclass
class Action:
    """One action the agent wants to take.

    Irreversible actions (sending email, placing orders, changing records)
    must be approved by a human before they are executed. Every action has a
    deterministic ``action_id`` used for idempotency: after a restart the agent
    checks the action log and never repeats an action.
    """

    action_id: str          # deterministic: e.g. "email:SUB-104:chase-1"
    action_type: str        # e.g. "send_email", "update_log", "place_order"
    target: str             # e.g. vendor name or record id
    payload: dict = field(default_factory=dict)
    irreversible: bool = False
    reason: str = ""
    sources: list[Source] = field(default_factory=list)
    confidence: float = 1.0

    def to_dict(self) -> dict:
        d = asdict(self)
        d["sources"] = [s.to_dict() for s in self.sources]
        return d


@dataclass
class Step:
    """One step of the plan, with its execution record.

    ``handler`` names the executable recipe for this step and ``params`` holds
    its structured arguments. Together they make the plan serializable, so a
    restarted agent can resume the exact same step.
    """

    index: int
    description: str
    handler: str = ""
    params: dict = field(default_factory=dict)
    tool_calls: list[dict] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)
    status: str = "pending"   # pending | done | blocked | failed
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Plan:
    """A plan produced by the planner for one job."""

    job_id: str
    job_text: str
    steps: list[Step] = field(default_factory=list)
    created_at: str = ""
    planner: str = "deterministic"  # deterministic | llm

    def to_dict(self) -> dict:
        d = asdict(self)
        d["steps"] = [s.to_dict() for s in self.steps]
        return d


@dataclass
class JobState:
    """Durable per-job record. Saved to state/<job_id>.json so the agent can
    pick up exactly where it left off after a restart."""

    job_id: str
    job_text: str
    plan: Optional[Plan] = None
    completed_action_ids: list[str] = field(default_factory=list)
    pending_approvals: list[dict] = field(default_factory=list)
    events_seen: list[str] = field(default_factory=list)
    memory: dict = field(default_factory=dict)
    last_updated: str = ""
    status: str = "running"   # running | awaiting_approval | done

    def to_dict(self) -> dict:
        d = {
            "job_id": self.job_id,
            "job_text": self.job_text,
            "status": self.status,
            "last_updated": self.last_updated,
            "plan": self.plan.to_dict() if self.plan else None,
            "completed_action_ids": self.completed_action_ids,
            "pending_approvals": self.pending_approvals,
            "events_seen": self.events_seen,
            "memory": self.memory,
        }
        return d
