"""The mock project world: a synthetic but realistic data-center project.

This is the "project" Amber Computer works on: Project Alpha, a data-center
build. Everything here is **synthetic sample data we created** for the hackathon
(see data/README_DATA.md for provenance). The agent never invents vendors,
products, model numbers or sources - it reads them from this world, and every
finding cites the exact file, row, page or email it came from.

The world is intentionally messy, the way real project data is:
- submittals with missing received dates and stale statuses
- a mailbox with replies arriving on different days, some vague
- a schedule with need dates the procurement dates must not miss
- purchase orders with quoted lead times
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from typing import Any

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "project_alpha")


def _load(name: str) -> Any:
    path = os.path.join(DATA_DIR, name)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def today() -> date:
    """The simulated 'today' for the project world.

    Defaults to the hackathon timeline (Round 1 runs Dec 4-6, 2026). The demo
    can override this to simulate later days.
    """
    return date(2026, 12, 4)


class ProjectWorld:
    """Read/write access to the project's mailbox, records, schedule and tools.

    All reads return data plus citations; all writes are recorded in the
    world's outbox / logs so the agent's effects are visible and auditable.
    """

    def __init__(self, data_dir: str = DATA_DIR, simulated_today: date | None = None):
        self.data_dir = data_dir
        self.today = simulated_today or today()
        self.submittals = _load("submittals.json")["submittals"]
        self.mailbox = _load("mailbox.json")["emails"]
        self.schedule = _load("schedule.json")
        self.purchase_orders = _load("purchase_orders.json")["purchase_orders"]
        self.deliveries = _load("deliveries.json")["deliveries"]
        self.specs = _load("specs.json")
        self.vendors = _load("vendors.json")["vendors"]
        # Runtime-mutated copies (emails sent, log updates) live in memory and
        # are persisted by the state store.
        self.outbox: list[dict] = []
        self.submittal_log_updates: list[dict] = []

    # ------------------------------------------------------------------
    # Submissions / submittal log
    # ------------------------------------------------------------------

    def list_submittals(self) -> list[dict]:
        return [dict(s) for s in self.submittals]

    def get_submittal(self, submittal_id: str) -> dict | None:
        for s in self.submittals:
            if s["id"] == submittal_id:
                return dict(s)
        return None

    def update_submittal_status(self, submittal_id: str, status: str, note: str,
                                updated_by: str = "amber") -> dict | None:
        """Record a submittal-log update (an action the agent performs)."""
        for s in self.submittals:
            if s["id"] == submittal_id:
                s["status"] = status
                if note:
                    s["log_note"] = note
                self.submittal_log_updates.append({
                    "submittal_id": submittal_id,
                    "status": status,
                    "note": note,
                    "updated_by": updated_by,
                    "at": self.now(),
                })
                return dict(s)
        return None

    # ------------------------------------------------------------------
    # Mailbox
    # ------------------------------------------------------------------

    def list_emails(self, vendor: str | None = None) -> list[dict]:
        emails = [dict(e) for e in self.mailbox]
        if vendor:
            emails = [e for e in emails if e.get("vendor") == vendor]
        return emails

    def get_email(self, email_id: str) -> dict | None:
        for e in self.mailbox:
            if e["id"] == email_id:
                return dict(e)
        return None

    def send_email(self, to: str, subject: str, body: str,
                   action_id: str, sent_by: str = "amber") -> dict:
        """Actually 'send' an email. Irreversible: must be approved first."""
        msg = {
            "id": f"OUT-{len(self.outbox) + 1}",
            "to": to,
            "subject": subject,
            "body": body,
            "sent_at": self.now(),
            "sent_by": sent_by,
            "action_id": action_id,
        }
        self.outbox.append(msg)
        return dict(msg)

    def inject_email(self, email: dict) -> dict:
        """Inject a new inbound email (simulates a vendor reply arriving later)."""
        self.mailbox.append(dict(email))
        return dict(email)

    # ------------------------------------------------------------------
    # Schedule
    # ------------------------------------------------------------------

    def get_milestones(self) -> list[dict]:
        return [dict(m) for m in self.schedule["milestones"]]

    def get_schedule(self) -> dict:
        return dict(self.schedule)

    # ------------------------------------------------------------------
    # Purchase orders / lead times / deliveries
    # ------------------------------------------------------------------

    def list_purchase_orders(self) -> list[dict]:
        return [dict(p) for p in self.purchase_orders]

    def list_deliveries(self) -> list[dict]:
        return [dict(d) for d in self.deliveries]

    def get_spec(self, spec_id: str) -> dict | None:
        for s in self.specs["specs"]:
            if s["id"] == spec_id:
                return dict(s)
        return None

    def list_specs(self) -> list[dict]:
        return [dict(s) for s in self.specs["specs"]]

    # ------------------------------------------------------------------
    # Vendor directory
    # ------------------------------------------------------------------

    def list_vendors(self) -> list[dict]:
        return [dict(v) for v in self.vendors]

    def get_vendor_contact(self, vendor: str) -> str | None:
        for v in self.vendors:
            if v["name"] == vendor:
                return v["contact"]
        return None

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def now(self) -> str:
        return datetime.combine(self.today, datetime.min.time()).isoformat()

    def days_since(self, d: str) -> int:
        return (self.today - datetime.strptime(d, "%Y-%m-%d").date()).days

    def days_until(self, d: str) -> int:
        return (datetime.strptime(d, "%Y-%m-%d").date() - self.today).days

    def is_late(self, due_date: str, grace_days: int = 7) -> bool:
        """True if the due date passed more than ``grace_days`` ago."""
        return self.days_since(due_date) > grace_days

    def snapshot(self) -> dict:
        """A full snapshot used for state persistence / debugging."""
        return {
            "today": self.today.isoformat(),
            "submittals": self.submittals,
            "mailbox": self.mailbox,
            "schedule": self.schedule,
            "purchase_orders": self.purchase_orders,
            "deliveries": self.deliveries,
            "specs": self.specs,
            "vendors": self.vendors,
            "outbox": self.outbox,
            "submittal_log_updates": self.submittal_log_updates,
        }

    @classmethod
    def restore(cls, snap: dict, data_dir: str = DATA_DIR) -> "ProjectWorld":
        """Rebuild a world from a snapshot (used after a restart)."""
        world = cls.__new__(cls)
        world.data_dir = data_dir
        world.today = datetime.strptime(snap["today"], "%Y-%m-%d").date()
        world.submittals = snap["submittals"]
        world.mailbox = snap["mailbox"]
        world.schedule = snap["schedule"]
        world.purchase_orders = snap["purchase_orders"]
        world.deliveries = snap["deliveries"]
        world.specs = snap.get("specs", {})
        world.vendors = snap.get("vendors", [])
        world.outbox = snap.get("outbox", [])
        world.submittal_log_updates = snap.get("submittal_log_updates", [])
        return world
