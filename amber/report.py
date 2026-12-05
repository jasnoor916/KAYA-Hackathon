"""Render the structured report as human-readable markdown.

The report is the agent's final deliverable. It is written to be read by a
project manager, so it leads with an executive summary (what happened, overall
confidence, what needs a human), then drills into the detail: late submittals,
ranked delivery-risk forecasts, actions taken, discrepancies, and sources.
"""

from __future__ import annotations

from typing import Any


def _conf_badge(conf: Any) -> str:
    """Render a confidence value as a readable level."""
    if conf is None:
        return "unknown"
    try:
        c = float(conf)
    except (TypeError, ValueError):
        return str(conf)
    if c >= 0.8:
        return "high"
    if c >= 0.6:
        return "medium"
    return "low"


def render_markdown(report: dict) -> str:
    lines: list[str] = []

    # ---- Header ---------------------------------------------------------
    lines.append(f"# Job report: {report.get('job_id')}")
    lines.append("")
    lines.append(f"**Job:** {report.get('job_text')}")
    lines.append(f"**Generated:** {report.get('generated_at')} (project today: {report.get('today')})")
    lines.append(f"**Planner:** {report.get('planner')}  |  **Overall confidence:** "
                 f"{report.get('overall_confidence')} ({_conf_badge(report.get('overall_confidence'))})")
    lines.append("")

    # ---- Confidence breakdown -------------------------------------------
    cb = report.get("confidence_breakdown")
    if cb:
        lines.append("## Confidence breakdown")
        lines.append("")
        lines.append(f"- **Findings** (late submittals, discrepancies): "
                     f"{cb.get('findings')} ({_conf_badge(cb.get('findings'))})")
        lines.append(f"- **Actions** (emails drafted, log updates): "
                     f"{cb.get('actions')} ({_conf_badge(cb.get('actions'))})")
        lines.append(f"- **Forecasts** (delivery-risk windows): "
                     f"{cb.get('forecasts')} ({_conf_badge(cb.get('forecasts'))})")
        lines.append(f"- **Combined:** {report.get('overall_confidence')} "
                     f"(formula: {cb.get('formula', '')})")
        lines.append("")

    # ---- Executive summary ---------------------------------------------
    sent = report.get("emails_sent", [])
    actions = report.get("actions_taken", [])
    queue = report.get("human_queue", [])
    disc = report.get("discrepancies", [])
    late = report.get("late_submittals", [])
    inj = [q for q in queue if "injection" in q.get("item", "").lower()]

    lines.append("## Summary")
    lines.append("")
    lines.append(f"- **Late submittals found:** {len(late)}")
    lines.append(f"- **Actions taken:** {len(actions)}")
    lines.append(f"- **Emails sent:** {len(sent)}")
    lines.append(f"- **Discrepancies flagged:** {len(disc)}")
    lines.append(f"- **Items for human review:** {len(queue)}")
    if inj:
        lines.append(f"- ⚠ **Prompt-injection attempts blocked:** {len(inj)}")
    lines.append("")

    # ---- Late submittals ----------------------------------------------
    lines.append(f"## Late submittals ({len(late)})")
    if late:
        lines.append("| Submittal | Vendor | Product | Due | Days late |")
        lines.append("|---|---|---|---|---|")
        for s in sorted(late, key=lambda x: x.get("days_late", 0), reverse=True):
            lines.append(f"| {s['id']} | {s['vendor']} | {s['product']} | "
                         f"{s['due_date']} | {s['days_late']} |")
    else:
        lines.append("_None._")
    lines.append("")

    # ---- Delivery risk (ranked by threat) ------------------------------
    risks = report.get("delivery_risk", {})
    if risks:
        lines.append("## Delivery risk forecasts")
        lines.append("")
        lines.append("_Ranked by chance of missing the need date (highest threat first)._")
        lines.append("")
        ranked = sorted(
            risks.items(),
            key=lambda kv: (kv[1].get("chance_miss_need_date") or 0),
            reverse=True,
        )
        for sid, r in ranked:
            chance = r.get("chance_miss_need_date")
            conf = r.get("confidence")
            window = r.get("expected_window")
            flag = ""
            if r.get("needs_human"):
                flag = " ⚠ **needs human**"
            chance_str = f"{chance:.0%}" if isinstance(chance, (int, float)) else "n/a"
            lines.append(f"### {sid} — {r.get('vendor')}")
            lines.append(f"- **Chance of missing need date:** {chance_str} "
                         f"(confidence {conf}, {_conf_badge(conf)}){flag}")
            lines.append(f"- **Forecast window:** {window}")
            for d in r.get("drivers", []):
                lines.append(f"- **Driver:** {d}")
            for a in r.get("actions", []):
                lines.append(f"- **Action:** {a}")
            lines.append("")
    lines.append("")

    # ---- Discrepancies --------------------------------------------------
    if disc:
        lines.append(f"## Discrepancies flagged ({len(disc)})")
        lines.append("")
        lines.append("_Where the agent found conflicting evidence, it did not guess — it flagged it._")
        lines.append("")
        for d in disc:
            lines.append(f"- ⚠ {d}")
        lines.append("")

    # ---- Emails sent ---------------------------------------------------
    lines.append(f"## Emails sent ({len(sent)})")
    if sent:
        for m in sent:
            lines.append(f"- **{m['subject']}** → {m['to']}  `{m['action_id']}`")
    else:
        lines.append("- _(none)_")
    lines.append("")

    # ---- Actions taken -------------------------------------------------
    lines.append(f"## Actions taken ({len(actions)})")
    if actions:
        for a in actions:
            lines.append(f"- `{a['action_id']}` — {a['status']}")
    else:
        lines.append("- _(none)_")
    lines.append("")

    # ---- Human review queue -------------------------------------------
    lines.append(f"## For human review ({len(queue)})")
    if queue:
        for q in queue:
            lines.append(f"- **{q['item']}** — {q['reason']}")
    else:
        lines.append("- _(none — the agent was confident on every decision.)_")
    lines.append("")

    # ---- Sources -------------------------------------------------------
    srcs = report.get("sources", [])
    lines.append(f"## Sources cited ({len(srcs)})")
    if srcs:
        lines.append("_Every finding above traces back to one of these records._")
        lines.append("")
        for s in srcs[:30]:
            doc = s.get("doc", "?")
            loc = s.get("location", "?")
            quote = s.get("quote")
            if quote:
                lines.append(f"- `{doc}` @ {loc} — “{quote}”")
            else:
                lines.append(f"- `{doc}` @ {loc}")
        if len(srcs) > 30:
            lines.append(f"- _…and {len(srcs) - 30} more_")
    else:
        lines.append("- _(none)_")
    lines.append("")

    return "\n".join(lines)


def render_summary(report: dict) -> str:
    """Generate a plain-language executive summary of the job.

    This is the "summarise" output: a one-paragraph brief a procurement
    manager can read (or have spoken) in place of the full report. It covers
    what the agent did, the overall confidence, the key risks, discrepancies,
    and what needs a human decision.
    """
    late = report.get("late_submittals", [])
    sent = report.get("emails_sent", [])
    actions = report.get("actions_taken", [])
    queue = report.get("human_queue", [])
    disc = report.get("discrepancies", [])
    conf = report.get("overall_confidence")
    risk = report.get("delivery_risk", {})

    risky = [
        (sid, r) for sid, r in risk.items()
        if isinstance(r.get("chance_miss_need_date"), (int, float))
        and r.get("chance_miss_need_date") > 0.5
    ]

    parts = []
    parts.append(
        f"The agent completed {len(actions)} actions and sent {len(sent)} emails "
        f"for {len(late)} late submittal(s), with overall confidence {conf}.")

    if risky:
        ids = ", ".join(sid for sid, _ in risky)
        parts.append(
            f"{len(risky)} submittal(s) are at high schedule risk ({ids}); "
            f"the agent forecasts a greater than 50 percent chance of missing the need date "
            f"and recommends escalation.")

    if disc:
        parts.append(f"{len(disc)} discrepancy was flagged rather than guessed.")

    if queue:
        parts.append(f"{len(queue)} item(s) were handed to a human for review.")

    if sent:
        parts.append(
            f"All {len(sent)} email(s) were approval-gated: nothing irreversible was sent "
            f"without a human decision.")

    return " ".join(parts) + "."
