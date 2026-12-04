"""Render the structured report as human-readable markdown for the CLI demo."""

from __future__ import annotations

from typing import Any


def render_markdown(report: dict) -> str:
    lines = []
    lines.append(f"# Job report: {report.get('job_id')}")
    lines.append(f"**Job:** {report.get('job_text')}")
    lines.append(f"**Generated:** {report.get('generated_at')} (project today: {report.get('today')})")
    lines.append(f"**Planner:** {report.get('planner')}  |  **Overall confidence:** {report.get('overall_confidence')}")
    lines.append("")

    late = report.get("late_submittals", [])
    lines.append(f"## Late submittals ({len(late)})")
    if late:
        lines.append("| Submittal | Vendor | Product | Due | Days late |")
        lines.append("|---|---|---|---|---|")
        for s in late:
            lines.append(f"| {s['id']} | {s['vendor']} | {s['product']} | {s['due_date']} | {s['days_late']} |")
    lines.append("")

    risks = report.get("delivery_risk", {})
    if risks:
        lines.append("## Delivery risk forecasts")
        for sid, r in risks.items():
            lines.append(f"- **{sid}** ({r.get('vendor')}): forecast window {r.get('expected_window')}, "
                         f"chance of missing need date: {r.get('chance_miss_need_date')} "
                         f"(confidence {r.get('confidence')})")
            for a in r.get("actions", []):
                lines.append(f"  - {a}")
        lines.append("")

    sent = report.get("emails_sent", [])
    lines.append(f"## Emails sent ({len(sent)})")
    for m in sent:
        lines.append(f"- **{m['subject']}** -> {m['to']}  [{m['action_id']}]")
    if not sent:
        lines.append("- (none)")
    lines.append("")

    actions = report.get("actions_taken", [])
    lines.append(f"## Actions taken ({len(actions)})")
    for a in actions:
        lines.append(f"- `{a['action_id']}` - {a['status']}")
    if not actions:
        lines.append("- (none)")
    lines.append("")

    queue = report.get("human_queue", [])
    lines.append(f"## For human review ({len(queue)})")
    for q in queue:
        lines.append(f"- **{q['item']}** - {q['reason']}")
    if not queue:
        lines.append("- (none)")
    lines.append("")

    srcs = report.get("sources", [])
    lines.append(f"## Sources cited ({len(srcs)})")
    for s in srcs[:20]:
        lines.append(f"- `{s['doc']}` @ {s['location']}")
    lines.append("")
    return "\n".join(lines)
