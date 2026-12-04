"""Tool interfaces Amber Computer acts through.

Every tool is a real interface with structured output: it returns a
``ToolResult`` carrying the data, the exact sources behind it (file, row,
email id, quote) and a confidence score. Actions that cannot be undone
(sending email, placing orders) are proposed as ``Action`` objects and only
executed after a human approves them.

The same registry is exposed to other agents over MCP (see mcp_server.py),
so Amber can connect to this agent directly.
"""

from __future__ import annotations

from typing import Any, Callable

from .models import Action, Source, ToolResult
from .specialists import DeliveryRiskSpecialist, ReplyInterpreter, SubmittalComplianceSpecialist

_delivery_risk = DeliveryRiskSpecialist()
_compliance = SubmittalComplianceSpecialist()
_replies = ReplyInterpreter()


# ---------------------------------------------------------------------------
# Read tools
# ---------------------------------------------------------------------------

def read_submittal_log(world, state, grace_days: int = 7) -> ToolResult:
    """Read the project's submittal log. Returns each submittal with how late
    it is relative to its due date (grace period configurable)."""
    submittals = world.list_submittals()
    rows = []
    sources = []
    for s in submittals:
        late = world.is_late(s["due_date"], grace_days=grace_days)
        days_late = max(0, world.days_since(s["due_date"]))
        rows.append({
            "id": s["id"],
            "vendor": s["vendor"],
            "product": s["product"],
            "package": s.get("package", ""),
            "due_date": s["due_date"],
            "received_date": s["received_date"],
            "status": s["status"],
            "days_late": days_late if late else 0,
            "is_late": late,
        })
        sources.append(Source(doc="data/project_alpha/submittals.json",
                              location=f"row {s['id']}",
                              quote=f"due {s['due_date']}, status {s['status']}"))
    return ToolResult(
        ok=True,
        data={"submittals": rows, "grace_days": grace_days, "today": world.today.isoformat()},
        sources=sources,
        confidence=0.95,
        note=f"Read {len(rows)} submittal records from the project log.",
    )


def read_mailbox(world, state, vendor: str | None = None) -> ToolResult:
    """Read the project mailbox (vendor correspondence)."""
    emails = world.list_emails(vendor=vendor)
    sources = [
        Source(doc="data/project_alpha/mailbox.json", location=f"email {e['id']}", quote=e["subject"])
        for e in emails
    ]
    return ToolResult(
        ok=True,
        data={"emails": emails},
        sources=sources,
        confidence=0.95,
        note=f"Read {len(emails)} email(s) from the project mailbox.",
    )


def read_schedule(world, state) -> ToolResult:
    """Read the project schedule milestones."""
    milestones = world.get_milestones()
    sources = [
        Source(doc="data/project_alpha/schedule.json", location=f"milestone {m['id']}",
               quote=f"{m['name']}, need {m['need_date']}")
        for m in milestones
    ]
    return ToolResult(ok=True, data={"milestones": milestones, "today": world.today.isoformat()},
                      sources=sources, confidence=1.0)


def read_vendor_directory(world, state) -> ToolResult:
    """Read the project vendor directory (contacts per package)."""
    vendors = world.list_vendors()
    sources = [
        Source(doc="data/project_alpha/vendors.json", location=f"vendor {v['name']}",
               quote=v["contact"])
        for v in vendors
    ]
    return ToolResult(ok=True, data={"vendors": vendors}, sources=sources, confidence=1.0)


def read_purchase_orders(world, state) -> ToolResult:
    """Read purchase orders; flags which are still open (not delivered)."""
    pos = world.list_purchase_orders()
    open_pos = [p for p in pos if p.get("status") != "delivered"]
    sources = [
        Source(doc="data/project_alpha/purchase_orders.json", location=f"row {p['id']}",
               quote=f"{p['item']}, status {p['status']}")
        for p in pos
    ]
    return ToolResult(ok=True, data={"purchase_orders": pos, "open_orders": open_pos},
                      sources=sources, confidence=1.0)


def read_delivery_log(world, state) -> ToolResult:
    """Read the delivery log."""
    deliveries = world.list_deliveries()
    sources = [
        Source(doc="data/project_alpha/deliveries.json", location=f"row {d['id']}",
               quote=d.get("notes", ""))
        for d in deliveries
    ]
    return ToolResult(ok=True, data={"deliveries": deliveries}, sources=sources, confidence=1.0)


def parse_vendor_reply(world, state, email_id: str) -> ToolResult:
    """Interpret one vendor email: extract promised dates and risk signals."""
    email = world.get_email(email_id)
    if email is None:
        return ToolResult(ok=False, data=None, confidence=0.0, needs_human=True,
                          note=f"Email {email_id} not found.")
    parsed = _replies.interpret(email, world)
    return ToolResult(ok=True, data=parsed,
                      sources=[Source(**s) for s in parsed["sources"]],
                      confidence=parsed["confidence"],
                      needs_human=parsed["needs_human"])


def forecast_delivery_risk(world, state, vendor: str, need_date: str,
                           anchor_date: str, mode: str = "delivery") -> ToolResult:
    """Call the delivery-risk specialist for a vendor and a need date.

    ``anchor_date`` is the commitment/order date to forecast from; ``mode`` is
    "delivery" (equipment lead time) or "submittal" (slip vs promises).
    Returns honest windows (10th-90th percentile from the vendor's own order
    history), the chance of missing the need date, drivers and actions.
    """
    forecast = _delivery_risk.forecast(vendor, anchor_date, need_date,
                                       world.list_purchase_orders(), mode=mode)
    return ToolResult(
        ok=True,
        data=forecast,
        sources=[Source(**s) for s in forecast["sources"]],
        confidence=forecast["confidence"],
        needs_human=forecast["needs_human"],
        note=forecast.get("note", ""),
    )


def check_submittal(world, state, submittal_id: str) -> ToolResult:
    """Call the compliance specialist: check a submittal against its spec."""
    submittal = world.get_submittal(submittal_id)
    if submittal is None:
        return ToolResult(ok=False, data=None, confidence=0.0, needs_human=True,
                          note=f"Submittal {submittal_id} not found.")
    spec = world.get_spec(submittal["spec_ref"])
    if spec is None:
        return ToolResult(ok=False, data=None, confidence=0.0, needs_human=True,
                          note=f"Spec {submittal['spec_ref']} not found.")
    result = _compliance.check(submittal, spec)
    return ToolResult(
        ok=True,
        data=result,
        sources=[Source(**s) for s in result["sources"]],
        confidence=result["confidence"],
        needs_human=result["needs_human"],
    )


# ---------------------------------------------------------------------------
# Action tools
# ---------------------------------------------------------------------------

def draft_email(world, state, to: str, subject: str, body: str,
                reason: str, related_id: str = "", action_id: str = "") -> ToolResult:
    """Draft a reply email. This only PROPOSES the action; sending requires a
    human approval. ``action_id`` is deterministic so a restart never repeats
    the same email."""
    if not action_id:
        action_id = f"email:{related_id or to}:{subject[:24]}"
    action = Action(
        action_id=action_id,
        action_type="send_email",
        target=to,
        payload={"subject": subject, "body": body},
        irreversible=True,
        reason=reason,
        sources=[Source(doc="data/project_alpha/mailbox.json", location="project mailbox",
                        quote=subject)],
        confidence=0.9,
    )
    return ToolResult(
        ok=True,
        data={"action": action.to_dict(), "executed": False,
              "note": "Drafted. Awaiting human approval before sending."},
        sources=action.sources,
        confidence=0.9,
        needs_human=False,
        note="Irreversible action - queued for human approval.",
    )


def send_email(world, state, action: dict) -> ToolResult:
    """Execute a previously approved send_email action."""
    sent = world.send_email(to=action["payload"]["to"] if "to" in action["payload"] else action["target"],
                            subject=action["payload"]["subject"], body=action["payload"]["body"],
                            action_id=action["action_id"])
    return ToolResult(
        ok=True,
        data={"sent": sent},
        sources=[Source(doc="data/project_alpha/mailbox.json", location=f"outbox {sent['id']}",
                        quote=sent["subject"])],
        confidence=1.0,
        note=f"Email sent ({sent['id']}).",
    )


def update_submittal_log(world, state, submittal_id: str, status: str,
                         note: str, action_id: str) -> ToolResult:
    """Update the submittal log. Record updates are reversible, so no approval
    is required, but every update is logged."""
    updated = world.update_submittal_status(submittal_id, status, note)
    if updated is None:
        return ToolResult(ok=False, data=None, confidence=0.0, needs_human=True,
                          note=f"Submittal {submittal_id} not found.")
    return ToolResult(
        ok=True,
        data={"updated": updated, "action_id": action_id},
        sources=[Source(doc="data/project_alpha/submittals.json", location=f"row {submittal_id}",
                        quote=f"status -> {status}: {note}")],
        confidence=1.0,
    )


def place_order(world, state, po_id: str, vendor: str, item: str,
                reason: str) -> ToolResult:
    """Propose placing a purchase order. Irreversible - requires approval."""
    action_id = f"order:{po_id}"
    action = Action(
        action_id=action_id,
        action_type="place_order",
        target=vendor,
        payload={"po_id": po_id, "item": item},
        irreversible=True,
        reason=reason,
        sources=[Source(doc="data/project_alpha/purchase_orders.json", location=f"row {po_id}",
                        quote=item)],
        confidence=0.85,
    )
    return ToolResult(
        ok=True,
        data={"action": action.to_dict(), "executed": False,
              "note": "Proposed. Awaiting human approval before placing."},
        sources=action.sources,
        confidence=0.85,
        needs_human=True,
        note="Irreversible action - queued for human approval.",
    )


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

class ToolRegistry:
    """Registry of tools available to the agent.

    ``call`` executes a tool by name with structured arguments and always
    returns a ``ToolResult``. The registry is what the planner reasons over and
    what the MCP server exposes to other agents.
    """

    def __init__(self) -> None:
        self._tools: dict[str, Callable] = {
            "read_submittal_log": read_submittal_log,
            "read_mailbox": read_mailbox,
            "read_schedule": read_schedule,
            "read_vendor_directory": read_vendor_directory,
            "read_purchase_orders": read_purchase_orders,
            "read_delivery_log": read_delivery_log,
            "parse_vendor_reply": parse_vendor_reply,
            "forecast_delivery_risk": forecast_delivery_risk,
            "check_submittal": check_submittal,
            "draft_email": draft_email,
            "send_email": send_email,
            "update_submittal_log": update_submittal_log,
            "place_order": place_order,
        }
        self._docs = {
            "read_submittal_log": "Read the project submittal log; returns each submittal, its due date, and whether it is past the grace period.",
            "read_mailbox": "Read vendor emails from the project mailbox. Optionally filtered by vendor.",
            "read_schedule": "Read project schedule milestones with need dates and dependencies.",
            "read_vendor_directory": "Read the project vendor directory (contact per vendor).",
            "read_purchase_orders": "Read purchase orders and identify which are still open.",
            "read_delivery_log": "Read the delivery log.",
            "parse_vendor_reply": "Interpret one vendor email: extract promised dates and risk signals.",
            "forecast_delivery_risk": "Call the delivery-risk specialist: honest delivery ranges and chance of missing a need date for a vendor.",
            "check_submittal": "Call the compliance specialist: check a submittal against its spec requirement by requirement.",
            "draft_email": "Draft a reply email to a vendor (proposal only; sending requires human approval).",
            "send_email": "Execute a previously approved send_email action.",
            "update_submittal_log": "Update the submittal log record (status and note).",
            "place_order": "Propose placing a purchase order (irreversible; requires approval).",
        }

    def call(self, name: str, world, state, **kwargs) -> ToolResult:
        if name not in self._tools:
            return ToolResult(ok=False, data=None, confidence=0.0, needs_human=True,
                              note=f"Unknown tool: {name}")
        return self._tools[name](world, state, **kwargs)

    def describe(self) -> list[dict]:
        return [{"name": n, "description": d} for n, d in self._docs.items()]
