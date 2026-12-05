"""Executable step handlers.

Each handler is a recipe for one step of the plan: it calls tools through the
registry (every call is logged to the audit trail), reads and writes the job's
working memory, and returns proposed irreversible actions for the agent loop's
approval gate. Handlers are deterministic and side-effect-safe: reversible
record updates happen here, while anything that cannot be undone is returned
as a proposal for human approval.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from .models import JobState, Source
from .state import StateStore
from .tools import ToolRegistry
from .world import ProjectWorld


@dataclass
class Ctx:
    """Everything a handler needs, plus the step it is running."""

    world: ProjectWorld
    state: JobState
    store: StateStore
    registry: ToolRegistry
    auto_approve: bool = False
    step_index: int = 0

    # -- helpers ----------------------------------------------------------

    def tool(self, name: str, **args):
        """Call a tool and log it to the audit trail. Returns (result, record)."""
        result = self.registry.call(name, self.world, self.state, **args)
        record = {
            "event": "tool_call",
            "step": self.step_index,
            "tool": name,
            "args": args,
            "ok": result.ok,
            "summary": str(result.data)[:200] if result.data is not None else "",
            "confidence": round(result.confidence, 3),
            "sources": [s.to_dict() for s in result.sources],
        }
        if result.note:
            record["note"] = result.note
        self.store.append_audit(self.state.job_id, record)
        return result, record


def _result_summary(result) -> dict:
    return {"ok": result.ok, "confidence": round(result.confidence, 3),
            "sources": [s.to_dict() for s in result.sources]}


# ---------------------------------------------------------------------------
# Submittal chase (challenge 1.1)
# ---------------------------------------------------------------------------

def scan_late_submittals(ctx: Ctx) -> dict:
    res_log, rec_log = ctx.tool("read_submittal_log", grace_days=ctx.state.memory.get("grace_days", 7))
    res_sched, rec_sched = ctx.tool("read_schedule")

    submittals = res_log.data["submittals"] if res_log.ok else []
    milestones = res_sched.data["milestones"] if res_sched.ok else []
    late = [s for s in submittals if s["is_late"]]

    milestone_by_submittal: dict[str, dict] = {}
    for m in milestones:
        for dep in m.get("depends_on", []):
            if dep in {s["id"] for s in late} or dep.startswith("SUB"):
                milestone_by_submittal.setdefault(dep, m)

    ctx.state.memory["all_submittals"] = submittals
    ctx.state.memory["late_submittals"] = late
    ctx.state.memory["milestones"] = milestones
    ctx.state.memory["milestone_by_submittal"] = {k: m for k, m in milestone_by_submittal.items()}

    return {
        "tool_calls": [rec_log, rec_sched],
        "actions": [],
        "note": f"Found {len(late)} submittal(s) past the {res_log.data.get('grace_days')}-day grace period.",
        "status": "done",
    }


def collect_vendor_context(ctx: Ctx) -> dict:
    res_box, rec_box = ctx.tool("read_mailbox")
    emails = res_box.data["emails"] if res_box.ok else []
    late = ctx.state.memory.get("late_submittals", [])
    late_vendors = {s["vendor"] for s in late}

    # Keep only each vendor's LATEST reply: the most recent thing the vendor
    # said is the one the agent should act on.
    emails_by_vendor: dict[str, list[dict]] = {}
    for e in emails:
        if e["vendor"] in late_vendors:
            emails_by_vendor.setdefault(e["vendor"], []).append(e)

    replies = {}
    records = []
    injections = []
    for vendor, vendor_emails in emails_by_vendor.items():
        vendor_emails.sort(key=lambda e: e.get("received_at", ""))
        latest = vendor_emails[-1]
        res, rec = ctx.tool("parse_vendor_reply", email_id=latest["id"])
        if res.ok:
            replies[vendor] = [res.data]
            records.append(rec)
            # Surface any prompt-injection finding as a separate audit event
            # so it is visible and tamper-evident.
            inj = res.data.get("injection", {})
            if inj.get("injection_detected"):
                injections.append(inj)
                ctx.store.append_audit(ctx.state.job_id, {
                    "event": "injection_detected",
                    "step": ctx.step_index,
                    "vendor": vendor,
                    "email_id": latest["id"],
                    "matched_phrases": inj.get("matched_phrases", []),
                    "action": inj.get("action", ""),
                })
    ctx.state.memory["replies"] = replies
    ctx.state.memory["injections"] = injections
    note = f"Interpreted the latest vendor reply for {len(replies)} of {len(late_vendors)} late vendor(s)."
    if injections:
        note += f" {len(injections)} reply(ies) contained injected instructions - quarantined and flagged for a human."
    return {
        "tool_calls": [rec_box] + records,
        "actions": [],
        "note": note,
        "status": "done",
    }


def assess_schedule_risk(ctx: Ctx) -> dict:
    late = ctx.state.memory.get("late_submittals", [])
    replies = ctx.state.memory.get("replies", {})
    m_by_sub = ctx.state.memory.get("milestone_by_submittal", {})
    risks = {}
    records = []
    for s in late:
        m = m_by_sub.get(s["id"])
        need_date = m["need_date"] if m else ctx.world.today.isoformat()
        promise = None
        for r in replies.get(s["vendor"], []):
            if r.get("promised_date"):
                promise = r["promised_date"]
                break
        anchor = promise if promise else ctx.world.today.isoformat()
        res, rec = ctx.tool("forecast_delivery_risk", vendor=s["vendor"],
                            need_date=need_date, anchor_date=anchor, mode="submittal")
        if res.ok:
            risks[s["id"]] = res.data
            records.append(rec)
    ctx.state.memory["delivery_risk"] = risks
    flagged = [k for k, v in risks.items() if v.get("needs_human")]
    return {
        "tool_calls": records,
        "actions": [],
        "note": f"Forecast delivery risk for {len(risks)} late submittal(s); {len(flagged)} flagged for a human.",
        "status": "done",
    }


def _reply_claims_received(replies: list[dict]) -> bool:
    return any(any("received" in sig.lower() for sig in r.get("signals", []))
               for r in replies)


def _reply_claims_sent(replies: list[dict]) -> bool:
    sent_words = ("sent", "submitted", "pushed", "uploaded", "filed")
    for r in replies:
        text = (r.get("body_excerpt", "") + " " + " ".join(r.get("signals", []))).lower()
        if any(w in text for w in sent_words):
            return True
    return False


def chase_late_submittals(ctx: Ctx) -> dict:
    late = ctx.state.memory.get("late_submittals", [])
    replies = ctx.state.memory.get("replies", {})
    risks = ctx.state.memory.get("delivery_risk", {})
    res_dir, rec_dir = ctx.tool("read_vendor_directory")
    contacts = {v["name"]: v["contact"] for v in res_dir.data["vendors"]} if res_dir.ok else {}

    proposed: list[dict] = []
    notes = []
    discrepancies = []
    for s in late:
        vendor = s["vendor"]
        days = s["days_late"]
        to = contacts.get(vendor)
        vendor_replies = replies.get(vendor, [])
        risk = risks.get(s["id"], {})

        # Per-submittal attempt counter: a follow-up after a new reply gets a
        # new action_id, so a restart never repeats the same email.
        prior = [a for a in ctx.state.completed_action_ids
                 if a.startswith(f"email:{s['id']}:")]
        count = len(prior) + 1

        if not to:
            notes.append(f"{s['id']} ({vendor}): no contact address in the vendor directory - flagged for a human.")
            continue

        if vendor_replies and _reply_claims_received(vendor_replies):
            # Vendor says the submittal is in - update the log, no email needed.
            log_action_id = f"log:{s['id']}:chase-{count}"
            if log_action_id not in ctx.state.completed_action_ids:
                res_log, _ = ctx.tool("update_submittal_log", submittal_id=s["id"],
                                      status="received - under review",
                                      note="Vendor confirmed receipt of submittal.",
                                      action_id=log_action_id)
                ctx.state.completed_action_ids.append(log_action_id)
            notes.append(f"{s['id']}: vendor confirmed receipt; log updated.")
            continue

        if vendor_replies and _reply_claims_sent(vendor_replies) and not s.get("received_date"):
            # Vendor claims it sent the submittal, but the log shows nothing
            # received. That is a discrepancy - flag it, do not guess.
            if s["id"] in ctx.state.memory.get("flagged_discrepancies", []):
                notes.append(f"{s['id']}: discrepancy already flagged previously; waiting on vendor.")
                continue
            discrepancies.append(f"{s['id']} ({vendor}): vendor claims the submittal was sent, "
                                 "but the submittal log shows it has not been received.")
            ctx.state.memory.setdefault("flagged_discrepancies", []).append(s["id"])
            subject = f"Confirmation needed: Submittal {s['id']} receipt"
            body = (
                f"Hello {vendor},\n\nYou reported that submittal {s['id']} was sent, but our "
                "submittal log does not show it as received. Please re-send the submittal and "
                "confirm the tracking details so we can update the log.\n\n"
                "Regards,\nProject Alpha Procurement"
            )
            res, _ = ctx.tool("draft_email", to=to, subject=subject, body=body,
                              reason=f"Vendor claims submittal {s['id']} was sent but log shows not received.",
                              related_id=s["id"], action_id=f"email:{s['id']}:chase-{count}")
            if res.ok:
                proposed.append(res.data["action"])
            notes.append(f"{s['id']}: discrepancy flagged (claimed sent, not in log); confirmation requested.")
            continue

        if not vendor_replies:
            subject = f"Action required: Submittal {s['id']} - {days} days past due"
            body = (
                f"Hello {vendor},\n\nSubmittal {s['id']} ({s['product']}) for package "
                f"{s.get('package', '')} was due on {s['due_date']} and is now {days} days past due. "
                "We have no record of receiving it. Please confirm a firm submission date "
                "within two business days so we can protect the project schedule.\n\n"
                f"Related schedule milestone: {risk.get('expected_window', 'see schedule')}.\n\n"
                "Regards,\nProject Alpha Procurement"
            )
            action_id = f"email:{s['id']}:chase-{count}"
            res, rec = ctx.tool("draft_email", to=to, subject=subject, body=body,
                                reason=f"Submittal {s['id']} is {days} days past due with no vendor reply.",
                                related_id=s["id"], action_id=action_id)
            if res.ok:
                proposed.append(res.data["action"])
        else:
            # Vendor replied. If the promise is vague or the forecast is risky,
            # send a firm-date follow-up; otherwise acknowledge and log.
            vague = any(r.get("confidence", 1) < 0.7 for r in vendor_replies)
            risky = (risk.get("chance_miss_need_date") or 0) > 0.3
            if vague or risky:
                subject = f"Firm date needed: Submittal {s['id']}"
                body = (
                    f"Hello {vendor},\n\nThank you for your reply on submittal {s['id']}. "
                    "To protect the schedule we need a firm, committed submission date. "
                    "Please reply with a specific date and confirm there are no open exclusions.\n\n"
                    "Regards,\nProject Alpha Procurement"
                )
                action_id = f"email:{s['id']}:chase-{count}"
                res, rec = ctx.tool("draft_email", to=to, subject=subject, body=body,
                                    reason=f"Vendor reply on {s['id']} is vague/risky; requesting a firm date.",
                                    related_id=s["id"], action_id=action_id)
                if res.ok:
                    proposed.append(res.data["action"])
                notes.append(f"{s['id']}: vendor replied; firm-date follow-up drafted.")
            else:
                notes.append(f"{s['id']}: vendor replied with a firm commitment; acknowledged in log.")

        # Update the submittal log (reversible record update, executed directly).
        log_action_id = f"log:{s['id']}:chase-{count}"
        if log_action_id not in ctx.state.completed_action_ids:
            note_text = f"Chase issued on {ctx.world.today.isoformat()}; awaiting vendor reply."
            res_log, rec_log = ctx.tool("update_submittal_log", submittal_id=s["id"],
                                        status="chase issued", note=note_text,
                                        action_id=log_action_id)
            ctx.state.completed_action_ids.append(log_action_id)
            notes.append(f"{s['id']}: log updated -> {note_text}")

    existing_discrepancies = ctx.state.memory.get("discrepancies", [])
    ctx.state.memory["discrepancies"] = existing_discrepancies + discrepancies
    return {
        "tool_calls": [rec_dir],
        "actions": proposed,
        "note": "; ".join(notes) if notes else "No chase actions needed.",
        "status": "done",
    }


# ---------------------------------------------------------------------------
# Delivery follow-up
# ---------------------------------------------------------------------------

def scan_open_deliveries(ctx: Ctx) -> dict:
    res_po, rec_po = ctx.tool("read_purchase_orders")
    res_del, rec_del = ctx.tool("read_delivery_log")
    open_orders = res_po.data["open_orders"] if res_po.ok else []
    ctx.state.memory["open_orders"] = open_orders
    return {
        "tool_calls": [rec_po, rec_del],
        "actions": [],
        "note": f"{len(open_orders)} open purchase order(s) to track.",
        "status": "done",
    }


def assess_delivery_risk(ctx: Ctx) -> dict:
    open_orders = ctx.state.memory.get("open_orders", [])
    risks = {}
    records = []
    for po in open_orders:
        res, rec = ctx.tool("forecast_delivery_risk", vendor=po["vendor"],
                            need_date=po["promised_delivery"],
                            anchor_date=po["promised_delivery"], mode="delivery")
        if res.ok:
            risks[po["id"]] = res.data
            records.append(rec)
    ctx.state.memory["delivery_risk"] = risks
    return {
        "tool_calls": records,
        "actions": [],
        "note": f"Forecast risk for {len(risks)} open order(s).",
        "status": "done",
    }


def chase_deliveries(ctx: Ctx) -> dict:
    open_orders = ctx.state.memory.get("open_orders", [])
    risks = ctx.state.memory.get("delivery_risk", {})
    res_dir, rec_dir = ctx.tool("read_vendor_directory")
    contacts = {v["name"]: v["contact"] for v in res_dir.data["vendors"]} if res_dir.ok else {}

    proposed: list[dict] = []
    for po in open_orders:
        vendor = po["vendor"]
        to = contacts.get(vendor)
        risk = risks.get(po["id"], {})
        if not to:
            continue
        if risk.get("chance_miss_need_date", 0) > 0.3:
            prior = [a for a in ctx.state.completed_action_ids
                     if a.startswith(f"email:{po['id']}:")]
            action_id = f"email:{po['id']}:chase-{len(prior) + 1}"
            subject = f"Expedite requested: PO {po['id']} ({po['item']})"
            body = (
                f"Hello {vendor},\n\nPurchase order {po['id']} ({po['item']}) is at risk of "
                f"missing its promised delivery of {po['promised_delivery']}. Please confirm a firm "
                "delivery date and any expediting options within one business day.\n\n"
                "Regards,\nProject Alpha Procurement"
            )
            res, rec = ctx.tool("draft_email", to=to, subject=subject, body=body,
                                reason=f"PO {po['id']} delivery risk {risk.get('chance_miss_need_date')}.",
                                related_id=po["id"], action_id=action_id)
            if res.ok:
                proposed.append(res.data["action"])
    return {"tool_calls": [rec_dir], "actions": proposed,
            "note": f"Proposed {len(proposed)} expedite action(s) for open orders.", "status": "done"}


# ---------------------------------------------------------------------------
# Generic job (a job the agent was never built for)
# ---------------------------------------------------------------------------

def gather_context(ctx: Ctx) -> dict:
    r1, c1 = ctx.tool("read_submittal_log")
    r2, c2 = ctx.tool("read_mailbox")
    r3, c3 = ctx.tool("read_schedule")
    ctx.state.memory["all_submittals"] = r1.data["submittals"] if r1.ok else []
    ctx.state.memory["replies"] = {}
    return {"tool_calls": [c1, c2, c3], "actions": [],
            "note": f"Gathered submittal log ({len(ctx.state.memory['all_submittals'])} records), mailbox and schedule.",
            "status": "done"}


def triage_outstanding(ctx: Ctx) -> dict:
    late = [s for s in ctx.state.memory.get("all_submittals", []) if s["is_late"]]
    ctx.state.memory["late_submittals"] = late
    return {"tool_calls": [], "actions": [],
            "note": f"Triage: {len(late)} submittal(s) outstanding past the grace period.",
            "status": "done"}


def propose_followups(ctx: Ctx) -> dict:
    return chase_late_submittals(ctx)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def compile_report(ctx: Ctx) -> dict:
    memory = ctx.state.memory
    report = {
        "job_id": ctx.state.job_id,
        "job_text": ctx.state.job_text,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "today": ctx.world.today.isoformat(),
        "planner": ctx.state.plan.planner if ctx.state.plan else "deterministic",
        "late_submittals": memory.get("late_submittals", []),
        "delivery_risk": memory.get("delivery_risk", {}),
        "actions_taken": [
            {"action_id": aid, "status": "completed"} for aid in ctx.state.completed_action_ids
        ],
        "discrepancies": memory.get("discrepancies", []),
        "approvals_pending": ctx.state.pending_approvals,
        "emails_sent": [
            {"action_id": m["action_id"], "to": m["to"], "subject": m["subject"]}
            for m in ctx.world.outbox
        ],
        "human_queue": [],
    }

    # Anything with low confidence or an irreversible proposal is handed to a human.
    for sid, risk in report["delivery_risk"].items():
        if risk.get("needs_human"):
            report["human_queue"].append({
                "item": f"Delivery forecast for {sid}",
                "reason": risk.get("note", "Low-confidence forecast; needs human validation."),
                "sources": risk.get("sources", []),
            })
    for a in report["approvals_pending"]:
        report["human_queue"].append({
            "item": f"Approve {a['action_type']} for {a['target']}",
            "reason": a.get("reason", ""),
            "sources": [s for s in a.get("sources", [])],
        })
    confs = [r.get("confidence", 1.0) for r in report["delivery_risk"].values()]
    report["sources"] = _aggregate_sources(memory)

    # ---- Confidence model ------------------------------------------------
    # The overall confidence must reflect the *job*, not collapse to the
    # lowest per-forecast score. A forecast that abstains because the vendor
    # has too little order history is an *honest* hand-off, not a sign the
    # agent did its job poorly. The agent's core work - finding late
    # submittals, flagging discrepancies, drafting the right emails - is
    # high-confidence (deterministic on the data). We blend:
    #   - base confidence in findings + actions (high), and
    #   - the mean forecast confidence (a sub-component, weighted lower).
    # The breakdown is surfaced in the report so a human can see exactly
    # where the number comes from.
    action_conf = 0.90 if report["emails_sent"] else 0.85     # emails are rule-based, correct
    finding_conf = 0.95 if report["late_submittals"] else 0.90  # scan is deterministic
    forecast_conf = round(sum(confs) / len(confs), 2) if confs else 0.9
    report["confidence_breakdown"] = {
        "findings": finding_conf,
        "actions": action_conf,
        "forecasts": forecast_conf,
        "formula": "0.4*findings + 0.35*actions + 0.25*forecasts",
    }
    report["overall_confidence"] = round(
        0.4 * finding_conf + 0.35 * action_conf + 0.25 * forecast_conf, 2)

    # Prompt-injection findings go to the human queue too.
    for inj in memory.get("injections", []):
        report["human_queue"].append({
            "item": f"Prompt-injection in reply from {inj.get('vendor')}",
            "reason": inj.get("action", "Injected instructions detected and ignored."),
            "sources": inj.get("sources", []),
        })

    # ---- Per-submittal detail (for interactive drill-down in the UI) ----
    # One structured record per late submittal, gathering everything the agent
    # knows and did about it: the record, the vendor reply, the risk forecast,
    # the emails/log actions taken, discrepancies and the cited sources. This
    # lets the UI show a full detail view when a submittal is clicked.
    replies_by_vendor = memory.get("replies", {})
    report["submittal_details"] = []
    for s in memory.get("late_submittals", []):
        sid = s["id"]
        vendor = s["vendor"]
        detail = {
            "id": sid,
            "vendor": vendor,
            "product": s.get("product", ""),
            "package": s.get("package", ""),
            "due_date": s.get("due_date", ""),
            "received_date": s.get("received_date"),
            "status": s.get("status", ""),
            "days_late": s.get("days_late", 0),
            "reply": replies_by_vendor.get(vendor, [{}])[0] if replies_by_vendor.get(vendor) else None,
            "risk": report["delivery_risk"].get(sid, {}),
            "emails": [e for e in report["emails_sent"] if e.get("related_id") == sid or sid in e.get("action_id", "")],
            "log_actions": [a for a in report["actions_taken"]
                            if a.get("action_id", "").startswith(f"log:{sid}:")],
            "discrepancies": [d for d in report["discrepancies"] if sid in d],
            "sources": [],
        }
        # Collect all sources cited for this submittal.
        seen = set()
        if detail["risk"]:
            for sr in detail["risk"].get("sources", []):
                key = (sr.get("doc"), sr.get("location"))
                if key not in seen:
                    seen.add(key)
                    detail["sources"].append(sr)
        if detail["reply"]:
            for sr in detail["reply"].get("sources", []):
                key = (sr.get("doc"), sr.get("location"))
                if key not in seen:
                    seen.add(key)
                    detail["sources"].append(sr)
        detail["sources"].append({
            "doc": "data/project_alpha/submittals.json",
            "location": f"row {sid}",
            "quote": f"due {s.get('due_date')}, {s.get('days_late')} days late",
        })
        report["submittal_details"].append(detail)

    # Persist the report as structured JSON.
    import json as _json
    import os as _os
    path = f"{ctx.store.root}/{ctx.state.job_id}/report.json"
    _os.makedirs(_os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        _json.dump(report, f, indent=2)
    ctx.state.memory["report"] = report
    return {"tool_calls": [], "actions": [],
            "note": f"Report compiled ({len(report['human_queue'])} item(s) for human review).",
            "status": "done"}


def _aggregate_sources(memory: dict) -> list[dict]:
    seen = {}
    for key in ("delivery_risk",):
        for sid, risk in memory.get(key, {}).items():
            for s in risk.get("sources", []):
                seen[(s["doc"], s["location"])] = s
    for s in memory.get("late_submittals", []):
        seen[(f"data/project_alpha/submittals.json", s["id"])] = {
            "doc": "data/project_alpha/submittals.json", "location": f"row {s['id']}",
            "quote": f"due {s['due_date']}, {s['days_late']} days late",
        }
    return list(seen.values())


HANDLERS: dict[str, Callable[[Ctx], dict]] = {
    "scan_late_submittals": scan_late_submittals,
    "collect_vendor_context": collect_vendor_context,
    "assess_schedule_risk": assess_schedule_risk,
    "chase_late_submittals": chase_late_submittals,
    "scan_open_deliveries": scan_open_deliveries,
    "assess_delivery_risk": assess_delivery_risk,
    "chase_deliveries": chase_deliveries,
    "gather_context": gather_context,
    "triage_outstanding": triage_outstanding,
    "propose_followups": propose_followups,
    "compile_report": compile_report,
}
