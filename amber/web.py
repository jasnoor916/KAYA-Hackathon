"""A small web UI for Amber Computer - the human-in-the-loop surface.

This is the "product" face of the agent: a procurement manager can watch a
job run, see exactly what the agent wants to do before it does it, approve or
deny irreversible actions, and read the structured report and audit trail.

Zero dependencies (Python standard library only). Serves on 0.0.0.0 so it is
reachable from the preview environment.

Run:
    python -m amber.web            # or: amber web
    then open http://localhost:8010
"""

from __future__ import annotations

import json
import os
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .agent import AmberComputer
from .report import render_markdown

PORT = int(os.environ.get("AMBER_WEB_PORT", "8010"))


def _page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} - Amber Computer</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
         margin: 0; background: #f5f6f8; color: #1c2733; }}
  header {{ background: #12283c; color: #fff; padding: 14px 24px; }}
  header h1 {{ margin: 0; font-size: 18px; }}
  header .sub {{ opacity: .75; font-size: 13px; }}
  main {{ max-width: 1000px; margin: 24px auto; padding: 0 16px; }}
  .card {{ background: #fff; border-radius: 10px; padding: 18px 20px; margin-bottom: 18px;
          box-shadow: 0 1px 3px rgba(0,0,0,.08); }}
  h2 {{ margin-top: 0; font-size: 16px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th, td {{ text-align: left; padding: 8px 10px; border-bottom: 1px solid #e6e9ec; }}
  th {{ background: #f0f3f6; font-weight: 600; }}
  .badge {{ display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }}
  .done {{ background: #e3f5e9; color: #1a7f37; }}
  .running {{ background: #e7f0fb; color: #1a56b8; }}
  .awaiting {{ background: #fdf0e0; color: #a15c00; }}
  .failed {{ background: #fbe3e3; color: #b02020; }}
  .approval {{ border-left: 4px solid #e0a200; }}
  .conf {{ font-size: 12px; color: #5a6b7a; }}
  .muted {{ color: #5a6b7a; font-size: 13px; }}
  button {{ background: #12283c; color: #fff; border: 0; border-radius: 6px;
           padding: 6px 14px; cursor: pointer; font-size: 13px; margin-right: 6px; }}
  button.deny {{ background: #b02020; }}
  pre {{ background: #f7f8fa; border: 1px solid #e6e9ec; border-radius: 8px;
        padding: 12px; overflow: auto; font-size: 13px; }}
  a {{ color: #1a56b8; }}
</style>
</head>
<body>
<header>
  <h1>Amber Computer</h1>
  <div class="sub">Construction procurement agent - human-in-the-loop workspace</div>
</header>
<main>{body}</main>
</body>
</html>"""


class WebUI:
    def __init__(self, agent: AmberComputer):
        self.agent = agent

    def list_jobs(self) -> str:
        rows = []
        for job in self.agent.store.list_jobs():
            status = job.get("status", "?")
            badge = {"done": "done", "running": "running", "awaiting_approval": "awaiting",
                     "failed": "failed"}.get(status, "running")
            pending = len(job.get("pending_approvals", []))
            done = len(job.get("completed_action_ids", []))
            rows.append(
                f"<tr><td><a href='/job/{escape(job['job_id'])}'>{escape(job['job_id'])}</a></td>"
                f"<td>{escape(job.get('job_text', ''))[:70]}</td>"
                f"<td><span class='badge {badge}'>{escape(status)}</span></td>"
                f"<td>{done}</td><td>{pending}</td></tr>")
        if not rows:
            rows.append("<tr><td colspan='5' class='muted'>No jobs yet. Run one with the CLI or MCP.</td></tr>")
        body = f"""
<div class="card">
  <h2>Jobs</h2>
  <table>
    <tr><th>Job</th><th>Task</th><th>Status</th><th>Actions</th><th>Awaiting approval</th></tr>
    {''.join(rows)}
  </table>
</div>
<div class="card">
  <p class="muted">How to use: run a job with
  <code>python -m amber.cli run &quot;your job&quot; --job-id demo</code>, then watch it here.
  Irreversible actions (emails, orders) appear in the approval queue until a human approves them.</p>
</div>"""
        return _page("Jobs", body)

    def job_detail(self, job_id: str) -> str:
        state = self.agent.store.load_job(job_id)
        if state is None:
            return _page("Not found", "<div class='card'><h2>Job not found</h2>"
                         f"<p class='muted'>No job with id {escape(job_id)}.</p></div>")

        status = state.status
        badge = {"done": "done", "running": "running", "awaiting_approval": "awaiting",
                 "failed": "failed"}.get(status, "running")

        # Plan steps
        steps_html = ""
        if state.plan:
            for s in state.plan.steps:
                steps_html += (
                    f"<tr><td>{s.index}</td><td>{escape(s.description)}</td>"
                    f"<td>{escape(s.handler)}</td>"
                    f"<td><span class='badge done'>{escape(s.status)}</span></td>"
                    f"<td class='muted'>{escape(s.note)[:80]}</td></tr>")

        # Pending approvals
        approvals_html = ""
        if state.pending_approvals:
            for a in state.pending_approvals:
                approvals_html += (
                    f"<div class='card approval'><h2>Awaiting your decision</h2>"
                    f"<p><strong>{escape(a['action_type'])}</strong> -> {escape(a['target'])}</p>"
                    f"<p class='muted'>{escape(a.get('reason', ''))}</p>"
                    f"<p class='muted'>Action id: <code>{escape(a['action_id'])}</code>"
                    f" &middot; confidence {a.get('confidence', '?')}</p>"
                    f"<form method='post' action='/job/{escape(job_id)}/approve'>"
                    f"<input type='hidden' name='action_id' value='{escape(a['action_id'])}'>"
                    f"<button type='submit'>Approve</button></form>"
                    f"<form method='post' action='/job/{escape(job_id)}/deny'>"
                    f"<input type='hidden' name='action_id' value='{escape(a['action_id'])}'>"
                    f"<button type='submit' class='deny'>Deny</button></form></div>")
        else:
            approvals_html = (
                "<div class='card'><h2>Approval queue</h2>"
                "<p class='muted'>Nothing waiting. The agent only sends emails or places "
                "orders after a human approves them.</p></div>"
            )

        # Report
        report_path = os.path.join(self.agent.store.root, job_id, "report.json")
        report_html = ""
        if os.path.exists(report_path):
            with open(report_path, "r", encoding="utf-8") as f:
                report = json.load(f)
            md = render_markdown(report)
            # Very light markdown -> html (headings, bold, lists, tables, code)
            md_html = md.replace("**", "<strong>").replace("**", "</strong>")
            md_html = md_html.replace("## ", "<h3>").replace("### ", "<h4>")
            md_html = md_html.replace("\n- ", "<br>- ").replace("\n\n", "<br><br>")
            md_html = md_html.replace("`", "<code>").replace("`", "</code>")
            md_html = md_html.replace("|", "</td><td>").replace("\n", "</tr>\n<tr><td>", 1)
            report_html = f"<div class='card'><h2>Report</h2><pre>{escape(md)}</pre></div>"

        # Audit trail
        audit = self.agent.store.read_audit(job_id)
        audit_rows = ""
        for r in audit:
            kind = r.get("event", "?")
            extra = ""
            if "tool" in r:
                extra = f"tool={escape(str(r['tool']))}"
            if "action_id" in r:
                extra = f"action={escape(str(r['action_id']))}"
            if "decision" in r:
                extra = f"decision={escape(str(r['decision']))}"
            audit_rows += f"<tr><td>{escape(str(r.get('ts', '')))}</td><td>{escape(kind)}</td><td>{escape(extra)}</td></tr>"

        body = f"""
<div class="card">
  <h2>{escape(job_id)} <span class="badge {badge}">{escape(status)}</span></h2>
  <p class="muted">{escape(state.job_text)}</p>
  <p class="muted">Completed actions: {len(state.completed_action_ids)} &middot;
     emails sent: {len(self.agent.world.outbox if hasattr(self.agent, 'world') else [])}</p>
</div>
<div class="card"><h2>Plan</h2>
  <table><tr><th>#</th><th>Step</th><th>Handler</th><th>Status</th><th>Note</th></tr>{steps_html}</table>
</div>
{approvals_html}
{report_html}
<div class="card"><h2>Audit trail ({len(audit)} records)</h2>
  <table><tr><th>Time</th><th>Event</th><th>Detail</th></tr>{audit_rows}</table>
</div>
<div class="card"><p><a href='/'>&larr; All jobs</a></p></div>"""
        return _page(job_id, body)

    def handle(self, method: str, path: str, query: dict, form: dict) -> tuple[int, str]:
        if method == "GET" and path == "/":
            return 200, self.list_jobs()
        if method == "GET" and path.startswith("/job/"):
            job_id = path[len("/job/"):]
            return 200, self.job_detail(job_id)
        if method == "POST":
            parts = path.strip("/").split("/")
            if len(parts) >= 3 and parts[0] == "job":
                job_id = parts[1]
                action = parts[2]
                action_id = form.get("action_id", [""])[0]
                if action == "approve":
                    res = self.agent.approve(job_id, action_id)
                elif action == "deny":
                    res = self.agent.deny(job_id, action_id)
                else:
                    return 400, _page("Error", "<div class='card'><h2>Unknown action</h2></div>")
                if res is None:
                    return 404, _page("Not found",
                                      f"<div class='card'><h2>No such action</h2>"
                                      f"<p class='muted'>{escape(action_id)}</p></div>")
                # Resume the job so it progresses (and completes) after the
                # human decision, exactly like the CLI resume flow.
                state = self.agent.store.load_job(job_id)
                if state is not None:
                    self.agent.run_job(state.job_text, job_id, auto_approve=False)
                return 303, ""  # redirect handled by Location header
        return 404, _page("Not found", f"<div class='card'><h2>Not found</h2><p>{escape(path)}</p></div>")


class Handler(BaseHTTPRequestHandler):
    webui: WebUI = None  # set by serve()

    def _send(self, code: int, body: str, headers: dict | None = None):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        code, body = self.webui.handle("GET", parsed.path, {}, {})
        self._send(code, body)

    def do_POST(self):
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        form = parse_qs(raw)
        code, body = self.webui.handle("POST", parsed.path, {}, form)
        if code == 303:
            job_id = parsed.path.strip("/").split("/")[1]
            self._send(303, "", {"Location": f"/job/{job_id}"})
        else:
            self._send(code, body)

    def log_message(self, fmt, *args):
        pass  # keep the console clean


def serve(port: int = PORT) -> None:
    agent = AmberComputer()
    WebUI_instance = WebUI(agent)
    Handler.webui = WebUI_instance
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Amber Computer web UI running at http://localhost:{port}")
    print("Watch a job, approve or deny irreversible actions, and read the report.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


def main() -> None:
    serve()


if __name__ == "__main__":
    main()
