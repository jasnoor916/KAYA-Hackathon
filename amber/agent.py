"""The Amber Computer agent loop.

Given a job in plain English, the agent:
1. plans the steps (deterministic planner, or an optional LLM planner),
2. executes each step through real tool interfaces (every call logged),
3. asks a human before anything that cannot be undone (approval gate),
4. keeps a durable record of every job so it can pick up again after a
   restart without repeating itself, and
5. compiles a structured report with sources and a human queue.

The loop is deliberately simple and serializable: after each step the job
state and the project-world snapshot are persisted, so stopping and
restarting mid-job loses nothing and never repeats an action.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from . import approval
from .handlers import Ctx, HANDLERS
from .models import JobState, Plan
from .planner import get_planner
from .state import StateStore
from .tools import ToolRegistry
from .world import ProjectWorld


class AmberComputer:
    def __init__(self, store: StateStore | None = None,
                 world: ProjectWorld | None = None,
                 registry: ToolRegistry | None = None):
        self.store = store or StateStore()
        self.world = world or ProjectWorld()
        self.registry = registry or ToolRegistry()
        self.planner = get_planner()

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    def run_job(self, job_text: str, job_id: str, auto_approve: bool = False,
                resume: bool = True) -> dict:
        """Run (or resume) a job. Returns the job state dict."""
        state = self.store.load_job(job_id) if resume else None
        if state is None:
            state = JobState(job_id=job_id, job_text=job_text)
            self.store.save_job(state)

        # Restore the world from the last persisted snapshot (restart safety).
        if not resume or not self._world_has_snapshot(job_id):
            self.store.save_world(self.world, job_id)

        state = self.store.load_job(job_id)
        self.world = self.store.load_world(job_id)

        new_events = [e["id"] for e in self.world.mailbox
                      if e["id"] not in state.events_seen]
        if new_events and state.plan is not None:
            self._mark_steps_rerun(state)

        # Do not start new work while approvals are waiting on a human.
        if state.pending_approvals and not auto_approve:
            state.status = "awaiting_approval"
            state.events_seen = [e["id"] for e in self.world.mailbox]
            self.store.save_job(state)
            return state.to_dict()

        # Approvals were resolved while the job was halted: re-run the report
        # step so the final report reflects what was actually executed.
        if state.status == "awaiting_approval" and not state.pending_approvals:
            for step in state.plan.steps:
                if step.handler == "compile_report":
                    step.status = "pending"

        if state.plan is None:
            state.plan = self.planner.plan(job_text, job_id)
            self.store.save_job(state)
            self.store.append_audit(job_id, {"event": "plan", "planner": state.plan.planner,
                                             "steps": len(state.plan.steps)})

        any_failed = False
        for step in state.plan.steps:
            if step.status == "done":
                continue
            ctx = Ctx(world=self.world, state=state, store=self.store,
                      registry=self.registry, auto_approve=auto_approve,
                      step_index=step.index)
            outcome = self._execute_step(ctx, step)
            self.store.save_job(state)
            self.store.save_world(self.world, job_id)
            if outcome == "awaiting_approval":
                state.status = "awaiting_approval"
                state.events_seen = [e["id"] for e in self.world.mailbox]
                self.store.save_job(state)
                return state.to_dict()
            if outcome == "failed":
                any_failed = True

        state.events_seen = [e["id"] for e in self.world.mailbox]
        state.status = "failed" if any_failed else "done"
        self.store.save_job(state)
        self.store.append_audit(job_id, {"event": "job_complete",
                                         "status": state.status,
                                         "completed_actions": len(state.completed_action_ids)})
        return state.to_dict()

    # ------------------------------------------------------------------
    # Step execution & approval gate
    # ------------------------------------------------------------------

    def _execute_step(self, ctx: Ctx, step) -> str:
        handler = HANDLERS.get(step.handler)
        if handler is None:
            step.status = "failed"
            step.note = f"Unknown handler: {step.handler}"
            self.store.append_audit(ctx.state.job_id,
                                    {"event": "error", "step": step.index, "note": step.note})
            return "failed"

        try:
            outcome = handler(ctx)
        except Exception as exc:  # never let one step kill the whole job
            step.status = "failed"
            step.note = f"Handler raised: {exc}"
            self.store.append_audit(ctx.state.job_id,
                                    {"event": "error", "step": step.index, "note": step.note})
            return "failed"

        step.tool_calls.extend(outcome.get("tool_calls", []))
        step.note = outcome.get("note", "")
        step.status = "done"

        saw_approval = False
        for action in outcome.get("actions", []):
            status = self._process_action(ctx, action)
            step.actions.append({"action_id": action["action_id"], "status": status})
            if status == "awaiting_approval":
                saw_approval = True
        return "awaiting_approval" if saw_approval else "done"

    def _process_action(self, ctx: Ctx, action: dict) -> str:
        """Idempotency + approval gate for one proposed action."""
        action_id = action["action_id"]

        # Never repeat an action after a restart.
        if action_id in ctx.state.completed_action_ids:
            self.store.append_audit(ctx.state.job_id,
                                    {"event": "action_skipped", "action_id": action_id,
                                     "reason": "already completed (idempotent)"})
            return "skipped"

        if not action.get("irreversible"):
            self._execute_action(ctx, action)
            return "executed"

        if ctx.auto_approve:
            # Demo/CI mode: a human approves in the demo script; logged as approved.
            approval.approve(ctx.state, action_id)
            self.store.append_audit(ctx.state.job_id,
                                    {"event": "approval", "action_id": action_id,
                                     "decision": "approved", "by": "human (demo)"})
            self._execute_action(ctx, action)
            return "executed"

        approval.request_approval(ctx.state, action)
        self.store.append_audit(ctx.state.job_id,
                                {"event": "approval", "action_id": action_id,
                                 "decision": "requested", "reason": action.get("reason", "")})
        return "awaiting_approval"

    def _execute_action(self, ctx: Ctx, action: dict) -> None:
        action_id = action["action_id"]
        if action["action_type"] == "send_email":
            result = self.registry.call("send_email", ctx.world, ctx.state, action=action)
            self.store.append_audit(ctx.state.job_id, {
                "event": "action", "action_id": action_id, "type": "send_email",
                "target": action["target"], "ok": result.ok,
                "sources": [s.to_dict() for s in result.sources]})
        elif action["action_type"] == "place_order":
            # Order placement is recorded in the audit trail (the sample world
            # has no order book to mutate; the action is still gated + logged).
            self.store.append_audit(ctx.state.job_id, {
                "event": "action", "action_id": action_id, "type": "place_order",
                "target": action["target"], "ok": True,
                "note": "Order placement recorded (approval-gated)."})
        else:
            self.store.append_audit(ctx.state.job_id, {
                "event": "action", "action_id": action_id, "type": action["action_type"],
                "target": action["target"], "ok": True})

        ctx.state.completed_action_ids.append(action_id)

    # ------------------------------------------------------------------
    # Approval handling (called by the CLI / MCP when a human decides)
    # ------------------------------------------------------------------

    def approve(self, job_id: str, action_id: str) -> dict | None:
        state = self.store.load_job(job_id)
        if state is None:
            return None
        action = approval.approve(state, action_id)
        if action is None:
            return None
        self.store.append_audit(job_id, {"event": "approval", "action_id": action_id,
                                         "decision": "approved", "by": "human"})
        world = self.store.load_world(job_id)
        self._execute_action(Ctx(world=world, state=state,
                                 store=self.store, registry=self.registry), action)
        self.store.save_job(state)
        self.store.save_world(world, job_id)
        self.world = world
        return action

    def deny(self, job_id: str, action_id: str) -> dict | None:
        state = self.store.load_job(job_id)
        if state is None:
            return None
        action = approval.deny(state, action_id)
        if action is None:
            return None
        self.store.append_audit(job_id, {"event": "approval", "action_id": action_id,
                                         "decision": "denied", "by": "human"})
        self.store.save_job(state)
        return action

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _world_has_snapshot(self, job_id: str) -> bool:
        import os
        return os.path.exists(os.path.join(self.store.root, job_id, "world.json"))

    @staticmethod
    def _mark_steps_rerun(state: JobState) -> None:
        """When new events arrive (e.g. a vendor reply days later), re-run the
        context / risk / chase steps so the job adapts to the change."""
        rerun = {"collect_vendor_context", "assess_schedule_risk", "chase_late_submittals",
                 "scan_open_deliveries", "assess_delivery_risk", "chase_deliveries"}
        for step in state.plan.steps:
            if step.handler in rerun:
                step.status = "pending"
                step.note = "re-run: new project events detected"
