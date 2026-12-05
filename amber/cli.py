"""Command-line interface for Amber Computer.

Examples:
    python -m amber.cli run "Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk" --job-id submittal-chase --auto-approve
    python -m amber.cli run "..." --job-id submittal-chase          # resumes; asks before sending
    python -m amber.cli approve submittal-chase email:SUB-101:chase-1
    python -m amber.cli report submittal-chase --format md
    python -m amber.cli audit submittal-chase
    python -m amber.cli demo
    python -m amber.cli demo --events
    python -m amber.cli tools
    python -m amber.cli mcp
"""

from __future__ import annotations

import argparse
import json
import sys

from .agent import AmberComputer
from .report import render_markdown


def _print_state(state: dict) -> None:
    plan = state.get("plan") or {}
    steps = plan.get("steps", [])
    done = sum(1 for s in steps if s.get("status") == "done")
    print(f"Job {state['job_id']}  status={state['status']}  steps {done}/{len(steps)}")
    print(f"Completed actions: {len(state.get('completed_action_ids', []))}")
    if state.get("pending_approvals"):
        print(f"Awaiting approval ({len(state['pending_approvals'])}):")
        for a in state["pending_approvals"]:
            print(f"  - {a['action_id']}  [{a['action_type']} -> {a['target']}]  ({a.get('reason', '')})")


def _auto_job_id(job_text: str) -> str:
    """Generate a short, stable job id from the job text (no --job-id needed)."""
    import hashlib
    words = [w for w in job_text.split() if w.isalnum()][:4]
    slug = "-".join(words).lower()[:24] or "job"
    digest = hashlib.sha1(job_text.encode("utf-8")).hexdigest()[:6]
    return f"{slug}-{digest}"


def cmd_run(args) -> int:
    agent = AmberComputer()
    job_id = args.job_id or _auto_job_id(args.job_text)
    state = agent.run_job(args.job_text, job_id, auto_approve=args.auto_approve)
    _print_state(state)
    if state["status"] == "awaiting_approval":
        print("\nHalted: waiting for human approval. Approve with:")
        print(f"  python -m amber.cli approve {job_id} <action_id>")
    if args.report:
        _print_report(job_id, args.format)
    return 0


def cmd_approve(args) -> int:
    from . import tts
    agent = AmberComputer()
    action = agent.approve(args.job_id, args.action_id)
    if action is None:
        print(f"No pending action {args.action_id} for job {args.job_id}")
        return 1
    print(f"Approved and executed: {args.action_id} ({action['action_type']} -> {action['target']})")
    tts.speak(f"Approved. {action['action_type']} to {action['target']} has been executed.")
    _print_state(agent.store.load_job(args.job_id).to_dict())
    return 0


def cmd_deny(args) -> int:
    from . import tts
    agent = AmberComputer()
    action = agent.deny(args.job_id, args.action_id)
    if action is None:
        print(f"No pending action {args.action_id} for job {args.job_id}")
        return 1
    print(f"Denied: {args.action_id} ({action['action_type']} -> {action['target']})")
    tts.speak(f"Denied. The action {args.action_id} to {action['target']} was not executed.")
    return 0


def cmd_status(args) -> int:
    agent = AmberComputer()
    state = agent.store.load_job(args.job_id)
    if state is None:
        print(f"No job found with id {args.job_id}")
        return 1
    _print_state(state.to_dict())
    return 0


def _print_report(job_id: str, fmt: str) -> None:
    import os
    agent = AmberComputer()
    path = os.path.join(agent.store.root, job_id, "report.json")
    if not os.path.exists(path):
        print("No report yet for this job.")
        return
    with open(path, "r", encoding="utf-8") as f:
        report = json.load(f)
    if fmt == "json":
        print(json.dumps(report, indent=2))
    else:
        print(render_markdown(report))


def cmd_report(args) -> int:
    _print_report(args.job_id, args.format)
    return 0


def cmd_audit(args) -> int:
    agent = AmberComputer()
    records = agent.store.read_audit(args.job_id)
    print(f"# Audit log for {args.job_id} ({len(records)} records)")
    for r in records:
        kind = r.get("event", "?")
        extra = ""
        if "tool" in r:
            extra = f" tool={r['tool']} conf={r.get('confidence')}"
        if "action_id" in r:
            extra = f" action={r['action_id']}"
        print(f"{r.get('ts', '')}  {kind}{extra}")
    return 0


def cmd_tools(args) -> int:
    from .tools import ToolRegistry
    for t in ToolRegistry().describe():
        print(f"- {t['name']}: {t['description']}")
    return 0


def cmd_demo(args) -> int:
    from scripts.demo import run_demo
    from scripts.demo_events import run_events_demo
    if args.events:
        run_events_demo()
    else:
        run_demo()
    return 0


def cmd_mcp(args) -> int:
    from .mcp_server import serve
    serve()
    return 0


def cmd_web(args) -> int:
    from .web import serve
    serve(args.port)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="amber", description="Amber Computer - construction AGI agent")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="Run or resume a job")
    p_run.add_argument("job_text")
    p_run.add_argument("--job-id", default=None, help="Job id (auto-generated from the job text if omitted)")
    p_run.add_argument("--auto-approve", action="store_true",
                       help="Demo mode: auto-approve irreversible actions (a human approves in the demo)")
    p_run.add_argument("--report", action="store_true")
    p_run.add_argument("--format", choices=["json", "md"], default="md")
    p_run.set_defaults(func=cmd_run)

    p_approve = sub.add_parser("approve", help="Approve a queued action")
    p_approve.add_argument("job_id")
    p_approve.add_argument("action_id")
    p_approve.set_defaults(func=cmd_approve)

    p_deny = sub.add_parser("deny", help="Deny a queued action")
    p_deny.add_argument("job_id")
    p_deny.add_argument("action_id")
    p_deny.set_defaults(func=cmd_deny)

    p_status = sub.add_parser("status", help="Show job status")
    p_status.add_argument("job_id")
    p_status.set_defaults(func=cmd_status)

    p_report = sub.add_parser("report", help="Show the job report")
    p_report.add_argument("job_id")
    p_report.add_argument("--format", choices=["json", "md"], default="md")
    p_report.set_defaults(func=cmd_report)

    p_audit = sub.add_parser("audit", help="Show the audit log")
    p_audit.add_argument("job_id")
    p_audit.set_defaults(func=cmd_audit)

    p_demo = sub.add_parser("demo", help="Run the demo scenario")
    p_demo.add_argument("--events", action="store_true", help="Multi-day event stream demo (challenge 1.3)")
    p_demo.set_defaults(func=cmd_demo)

    p_tools = sub.add_parser("tools", help="List available tools")
    p_tools.set_defaults(func=cmd_tools)

    p_mcp = sub.add_parser("mcp", help="Run the MCP server (stdio)")
    p_mcp.set_defaults(func=cmd_mcp)

    p_web = sub.add_parser("web", help="Run the web UI (human approval workspace)")
    p_web.add_argument("--port", type=int, default=8010)
    p_web.set_defaults(func=cmd_web)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
