"""Demo for challenge 1.3: work that takes days, not minutes.

The job runs across simulated days:
- Day 1: the agent plans, chases late submittals, and asks a human before
  sending anything (approval gate). The human approves; the job completes.
- Day 3: vendor replies arrive while the agent is stopped. The agent process is
  killed and restarted; it detects the new events, re-runs the affected steps,
  and follows up - without repeating any action it already took.

Run from the repo root:
    python -m amber.cli demo --events
or:
    python scripts/demo_events.py
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from amber.agent import AmberComputer
from amber.report import render_markdown
from amber.state import StateStore
from amber.world import ProjectWorld
STATE_DIR = ROOT / "state_demo_events"
JOB_ID = "demo-multiday"

JOB = ("Chase every submittal more than a week late, update the log as vendors reply, "
       "and tell me which ones put the schedule at risk")


def _section(title: str) -> None:
    print("\n" + "=" * 78)
    print(title)
    print("=" * 78)


def run_events_demo() -> None:
    if STATE_DIR.exists():
        shutil.rmtree(STATE_DIR)

    store = StateStore(str(STATE_DIR))

    # ------------------------------------------------------------------
    # Day 1 - 2026-12-04
    # ------------------------------------------------------------------
    _section("DAY 1 (2026-12-04): agent runs, asks before sending anything")
    agent1 = AmberComputer(store=store, world=ProjectWorld())
    state = agent1.run_job(JOB, JOB_ID, auto_approve=False)

    print(f"Job status after first pass: {state['status']}")
    print(f"Actions completed: {len(state.get('completed_action_ids', []))}")
    print("Irreversible actions queued for human approval:")
    for a in state.get("pending_approvals", []):
        print(f"  - {a['action_id']}  [{a['action_type']} -> {a['target']}]")

    _section("HUMAN APPROVES the queued emails")
    for a in list(state.get("pending_approvals", [])):
        agent1.approve(JOB_ID, a["action_id"])
    state = agent1.run_job(JOB, JOB_ID, auto_approve=False)
    print(f"Job status after approval: {state['status']}")
    print(f"Emails sent so far: {len(agent1.world.outbox)}")

    # ------------------------------------------------------------------
    # Day 3 - 2026-12-07: replies arrive while the agent is stopped.
    # Simulate the agent process being killed, then restarted.
    # ------------------------------------------------------------------
    _section("DAY 3 (2026-12-07): vendor replies arrive while the agent is stopped")
    # Inject the new replies into the persisted project world (which already
    # holds the day-1 outbox and log updates) and advance the simulated clock.
    # This is what the world looks like when the agent starts up again - a
    # completely fresh process.
    world_writer = AmberComputer(store=store, world=store.load_world(JOB_ID))
    world_writer.world.today = date(2026, 12, 7)
    world_writer.world.inject_email({
        "id": "M-3001", "vendor": "Apex Power Systems",
        "from": "p.rivera@apexpower.example", "received_at": "2026-12-07",
        "subject": "SUB-101 submittal complete",
        "body": "The SUB-101 switchgear submittal is complete and attached to this email. "
                "We expect your review by 2026-12-10.",
    })
    world_writer.world.inject_email({
        "id": "M-3002", "vendor": "Cobalt Electrical",
        "from": "ops@cobaltelectrical.example", "received_at": "2026-12-07",
        "subject": "SUB-102 still pending UL certification",
        "body": "SUB-102 is still pending UL certification. We cannot give a firm date yet.",
    })
    world_writer.world.inject_email({
        "id": "M-3003", "vendor": "Meridian Power Systems",
        "from": "j.okafor@meridianpower.example", "received_at": "2026-12-07",
        "subject": "SUB-104 received",
        "body": "Good news - the SUB-104 UPS submittal was received today and is attached.",
    })
    snapshot = world_writer.world.snapshot()
    snapshot["today"] = "2026-12-07"
    with open(STATE_DIR / JOB_ID / "world.json", "w", encoding="utf-8") as f:
        json.dump(snapshot, f, indent=2)

    _section("RESTART: a brand-new agent process picks up the same job")
    agent2 = AmberComputer(store=store, world=ProjectWorld())  # fresh process
    state = agent2.run_job(JOB, JOB_ID, auto_approve=False)
    print(f"Job status after restart: {state['status']}")
    print("New approvals requested after the restart:")
    for a in state.get("pending_approvals", []):
        print(f"  - {a['action_id']}  [{a['action_type']} -> {a['target']}]  ({a.get('reason', '')})")

    _section("HUMAN APPROVES the follow-ups")
    for a in list(state.get("pending_approvals", [])):
        agent2.approve(JOB_ID, a["action_id"])
    state = agent2.run_job(JOB, JOB_ID, auto_approve=False)
    print(f"Final job status: {state['status']}")

    # ------------------------------------------------------------------
    # Verify restart safety: no action was ever taken twice.
    # ------------------------------------------------------------------
    _section("RESTART-SAFETY CHECK")
    action_ids = [m["action_id"] for m in agent2.world.outbox]
    duplicates = {a for a in action_ids if action_ids.count(a) > 1}
    completed = state.get("completed_action_ids", [])
    repeated = [a for a in completed if completed.count(a) > 1]

    print(f"Emails sent in total: {len(action_ids)}")
    print(f"Duplicate emails: {sorted(duplicates) if duplicates else 'NONE'}")
    print(f"Duplicate completed actions: {repeated if repeated else 'NONE'}")

    report_path = STATE_DIR / JOB_ID / "report.json"
    with open(report_path, "r", encoding="utf-8") as f:
        report = json.load(f)
    print(f"Discrepancies flagged: {report.get('discrepancies', [])}")

    ok = not duplicates and not repeated
    print(f"\nRESULT: {'PASS - the restarted agent repeated nothing' if ok else 'FAIL - duplicates found'}")

    _section("Final structured report")
    print(render_markdown(report))


if __name__ == "__main__":
    run_events_demo()
