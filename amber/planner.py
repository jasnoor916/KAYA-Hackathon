"""The planner: turns a plain-English job into a step-by-step plan.

Two planners are provided:

- ``DeterministicPlanner`` - template-based, dependency-free and fully offline.
  It recognises common construction-procurement job types (submittal chase,
  delivery follow-up) and falls back to a generic triage plan for jobs it has
  never seen, so the agent can take on a kind of job it was not built for.
- ``LLMPlanner`` - optional, pluggable. Point it at any OpenAI-compatible
  endpoint (Groq, OpenAI, Ollama, vLLM) via environment variables and it will
  produce the same structured plan from any job text. If the call fails or is
  not configured, the agent falls back to the deterministic planner.

Both produce the same structured ``Plan`` - so the agent loop never changes
when you swap the planner.
"""

from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime
from typing import Callable

from .models import Plan, Step


class DeterministicPlanner:
    """Template-based planner with a generic fallback."""

    def plan(self, job_text: str, job_id: str) -> Plan:
        text = job_text.lower()
        plan = Plan(job_id=job_id, job_text=job_text, created_at=datetime.now().isoformat(timespec="seconds"),
                    planner="deterministic")

        if "submittal" in text and any(k in text for k in ("chase", "late", "follow", "update")):
            plan.steps = self._submittal_chase()
        elif any(k in text for k in ("delivery", "deliver", "arrive", "expedite")):
            plan.steps = self._delivery_followup()
        else:
            plan.steps = self._generic()
        return plan

    # -- templates ------------------------------------------------------

    @staticmethod
    def _submittal_chase() -> list[Step]:
        return [
            Step(index=1, description="Scan the submittal log and schedule to find submittals past the grace period",
                 handler="scan_late_submittals", params={"grace_days": 7}),
            Step(index=2, description="Read the project mailbox and interpret every vendor reply about the late submittals",
                 handler="collect_vendor_context", params={}),
            Step(index=3, description="For each late submittal, forecast delivery risk against its schedule milestone",
                 handler="assess_schedule_risk", params={}),
            Step(index=4, description="Chase each late submittal: draft approval-gated emails and update the submittal log",
                 handler="chase_late_submittals", params={}),
            Step(index=5, description="Compile the structured report: actions taken, risks, and items for a human",
                 handler="compile_report", params={}),
        ]

    @staticmethod
    def _delivery_followup() -> list[Step]:
        return [
            Step(index=1, description="Read open purchase orders and the delivery log",
                 handler="scan_open_deliveries", params={}),
            Step(index=2, description="Forecast delivery risk for every open item against its need date",
                 handler="assess_delivery_risk", params={}),
            Step(index=3, description="Propose expediting actions (approval-gated) and update records",
                 handler="chase_deliveries", params={}),
            Step(index=4, description="Compile the structured report",
                 handler="compile_report", params={}),
        ]

    @staticmethod
    def _generic() -> list[Step]:
        """Fallback for a job the agent has never seen: gather context, triage
        what is outstanding, propose follow-ups, report."""
        return [
            Step(index=1, description="Gather project context: submittal log, mailbox, schedule",
                 handler="gather_context", params={}),
            Step(index=2, description="Triage: identify outstanding, late or unanswered items",
                 handler="triage_outstanding", params={}),
            Step(index=3, description="Propose follow-up actions (approval-gated where irreversible)",
                 handler="propose_followups", params={}),
            Step(index=4, description="Compile the structured report",
                 handler="compile_report", params={}),
        ]


class LLMPlanner:
    """Optional LLM planner over any OpenAI-compatible chat completions API.

    Environment: AMBER_LLM_BASE_URL, AMBER_LLM_KEY, AMBER_LLM_MODEL.
    Prompts the model for a JSON plan with the same step contract as the
    deterministic planner. Falls back gracefully on any failure.
    """

    def __init__(self):
        self.base_url = os.environ.get("AMBER_LLM_BASE_URL", "").rstrip("/")
        self.api_key = os.environ.get("AMBER_LLM_KEY", "")
        self.model = os.environ.get("AMBER_LLM_MODEL", "gpt-4o-mini")
        self.deterministic = DeterministicPlanner()

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.api_key)

    def plan(self, job_text: str, job_id: str) -> Plan:
        if not self.configured:
            return self.deterministic.plan(job_text, job_id)
        try:
            steps = self._ask_llm(job_text)
            plan = Plan(job_id=job_id, job_text=job_text,
                        created_at=datetime.now().isoformat(timespec="seconds"), planner="llm")
            for i, s in enumerate(steps, start=1):
                handler = s.get("handler") if s.get("handler") in HANDLERS else "compile_report"
                plan.steps.append(Step(
                    index=i,
                    description=s.get("description", ""),
                    handler=handler,
                    params=s.get("params", {}),
                ))
            return plan
        except Exception:
            # Never let a planner failure kill the job: fall back and log it.
            return self.deterministic.plan(job_text, job_id)

    def _ask_llm(self, job_text: str) -> list[dict]:
        system = (
            "You are the planner for a construction procurement agent. Given a job in plain English, "
            "return a JSON array of steps. Each step: {\"description\": str, \"handler\": one of "
            + json.dumps(list(HANDLERS))
            + ", \"params\": object}. Handlers: scan_late_submittals, collect_vendor_context, "
            "assess_schedule_risk, chase_late_submittals, scan_open_deliveries, assess_delivery_risk, "
            "chase_deliveries, gather_context, triage_outstanding, propose_followups, compile_report."
        )
        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=json.dumps({
                "model": self.model,
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": job_text}],
                "temperature": 0,
                "response_format": {"type": "json_object"},
            }).encode(),
            headers={"Authorization": f"Bearer {self.api_key}",
                     "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode())
        content = data["choices"][0]["message"]["content"]
        if content.startswith("```"):
            content = content.strip("`").replace("json", "").strip()
        wrapped = json.loads(content)
        return wrapped.get("steps", [])


# Handler names the planner may emit (imported here to avoid a cycle with agent).
HANDLERS = {
    "scan_late_submittals", "collect_vendor_context", "assess_schedule_risk",
    "chase_late_submittals", "scan_open_deliveries", "assess_delivery_risk",
    "chase_deliveries", "gather_context", "triage_outstanding",
    "propose_followups", "compile_report",
}


def get_planner() -> LLMPlanner:
    return LLMPlanner()
