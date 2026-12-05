"""A human-in-the-loop web workspace for Amber Computer.

This is the product surface: a procurement manager can watch a job run, see
exactly what the agent wants to do before it does it, approve or deny
irreversible actions (with the full drafted email), read the structured
report, and verify the audit trail is tamper-evident.

Zero dependencies (Python standard library only). Serves on 0.0.0.0 so it is
reachable from the preview environment.

Run:
    python -m amber.web            # or: amber web
    then open http://localhost:8010
"""

from __future__ import annotations

import json
import os
import re
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .agent import AmberComputer
from .report import render_markdown, render_summary
from . import tts

PORT = int(os.environ.get("AMBER_WEB_PORT", "8010"))

# ---------------------------------------------------------------------------
# Minimal, correct markdown -> HTML (headings, tables, lists, bold, code).
# Dependency-free so the project stays runnable with no install.
# ---------------------------------------------------------------------------


def md_to_html(md: str) -> str:
    lines = md.split("\n")
    html: list[str] = []
    i = 0
    n = len(lines)
    in_list = False
    in_table = False

    def close_list():
        nonlocal in_list
        if in_list:
            html.append("</ul>")
            in_list = False

    def close_table():
        nonlocal in_table
        if in_table:
            html.append("</tbody></table>")
            in_table = False

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("|") and i + 1 < n and re.match(
                r"^\|[\s\-:|]+\|$", lines[i + 1].strip()):
            close_list()
            in_table = True
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            html.append("<table><thead><tr>" +
                        "".join(f"<th>{_inline(h)}</th>" for h in headers) +
                        "</tr></thead><tbody>")
            i += 2
            while i < n and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                html.append("<tr>" +
                            "".join(f"<td>{_inline(c)}</td>" for c in cells) +
                            "</tr>")
                i += 1
            close_table()
            continue

        if stripped.startswith("### "):
            close_list(); close_table()
            html.append(f"<h3>{_inline(stripped[4:])}</h3>")
        elif stripped.startswith("## "):
            close_list(); close_table()
            html.append(f"<h3>{_inline(stripped[3:])}</h3>")
        elif stripped.startswith("# "):
            close_list(); close_table()
            html.append(f"<h2>{_inline(stripped[2:])}</h2>")
        elif stripped == "":
            close_list(); close_table()
        elif stripped.startswith("- "):
            if not in_list:
                html.append("<ul>")
                in_list = True
            html.append(f"<li>{_inline(stripped[2:])}</li>")
        else:
            close_list(); close_table()
            html.append(f"<p>{_inline(stripped)}</p>")
        i += 1
    close_list()
    close_table()
    return "\n".join(html)


def _inline(text: str) -> str:
    text = escape(text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"`(.+?)`", r"<code>\1</code>", text)
    return text


# ---------------------------------------------------------------------------
# Confidence helper for visual meters
# ---------------------------------------------------------------------------

def _conf_level(conf):
    try:
        c = float(conf)
    except (TypeError, ValueError):
        return "unknown", ""
    if c >= 0.8:
        return "high", "high"
    if c >= 0.6:
        return "medium", "medium"
    return "low", "low"


def _meter(conf) -> str:
    """Render a small confidence bar + label."""
    level, _ = _conf_level(conf)
    try:
        c = float(conf)
    except (TypeError, ValueError):
        c = 0.0
    width = int(round(c * 100))
    cls = f"meter-{level}" if level != "unknown" else "meter-unknown"
    return (f"<div class='meter'><div class='meter-bar {cls}' "
            f"style='width:{width}%'></div><span class='meter-label {cls}'>"
            f"{c:.2f} · {level}</span></div>")


# ---------------------------------------------------------------------------
# Page shell
# ---------------------------------------------------------------------------

_SIDEBAR = """
<aside class="sidebar">
  <div class="brand">
    <div class="logo">◆</div>
    <div>
      <div class="brand-name">Amber</div>
      <div class="brand-sub">Computer</div>
    </div>
  </div>
  <nav>
    <a href="/" class="nav-item">All jobs</a>
  </nav>
  <div class="sidebar-foot">
    <div class="pill">Track 01 · AGI</div>
    <div class="muted">human-in-the-loop procurement agent</div>
  </div>
</aside>"""


def _page(title: str, body: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)} · Amber Computer</title>
<style>
  :root {{ color-scheme: light; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, sans-serif;
         margin: 0; background: #eef1f6; color: #1c2733; display: flex; min-height: 100vh; }}
  /* ---- Sidebar ---- */
  .sidebar {{ width: 220px; flex-shrink: 0; background: #10202e; color: #c8d4e0;
              display: flex; flex-direction: column; padding: 20px 0; position: sticky;
              top: 0; height: 100vh; }}
  .brand {{ display: flex; align-items: center; gap: 12px; padding: 0 18px 22px;
            border-bottom: 1px solid #1d3344; margin-bottom: 16px; }}
  .logo {{ width: 34px; height: 34px; border-radius: 9px; background: linear-gradient(135deg, #2d7fd4, #1a56b8);
           color: #fff; display: flex; align-items: center; justify-content: center;
           font-size: 18px; font-weight: 700; }}
  .brand-name {{ font-size: 16px; font-weight: 700; color: #fff; line-height: 1.1; }}
  .brand-sub {{ font-size: 11px; color: #6f8aa0; letter-spacing: .08em; text-transform: uppercase; }}
  nav {{ display: flex; flex-direction: column; gap: 2px; flex: 1; }}
  .nav-item {{ color: #c8d4e0; text-decoration: none; padding: 10px 18px; font-size: 14px;
              border-left: 3px solid transparent; transition: background .12s; }}
  .nav-item:hover {{ background: #1a2f40; color: #fff; }}
  .sidebar-foot {{ padding: 14px 18px 0; border-top: 1px solid #1d3344; }}
  .sidebar-foot .pill {{ display: inline-block; background: #1a3a55; color: #6fc3ff;
                        border-radius: 5px; padding: 2px 8px; font-size: 11px;
                        font-weight: 600; margin-bottom: 6px; }}
  .sidebar-foot .muted {{ font-size: 11px; color: #6f8aa0; }}

  /* ---- Main ---- */
  .main {{ flex: 1; min-width: 0; }}
  header.topbar {{ background: #fff; border-bottom: 1px solid #e2e7ee; padding: 16px 28px;
                  display: flex; align-items: baseline; gap: 16px; }}
  header.topbar h1 {{ margin: 0; font-size: 18px; font-weight: 700; color: #12283c; }}
  header.topbar .sub {{ color: #7a8a99; font-size: 13px; }}
  main.content {{ max-width: 1020px; margin: 26px auto; padding: 0 28px 80px; }}

  /* ---- Cards ---- */
  .card {{ background: #fff; border-radius: 12px; padding: 20px 24px; margin-bottom: 18px;
          box-shadow: 0 1px 4px rgba(20,40,70,.07); border: 1px solid #eef1f4; }}
  .card h2 {{ margin: 0 0 14px; font-size: 14px; text-transform: uppercase;
             letter-spacing: .05em; color: #566b7d; }}

  /* ---- Hero ---- */
  .hero {{ background: linear-gradient(135deg, #16384f, #1d4e7a); color: #fff; border-radius: 14px;
          padding: 24px 28px; margin-bottom: 20px; box-shadow: 0 4px 14px rgba(20,40,70,.18); }}
  .hero .crumb {{ font-size: 12px; opacity: .7; margin-bottom: 6px; }}
  .hero h2 {{ margin: 0 0 6px; font-size: 22px; font-weight: 700; }}
  .hero .job {{ font-size: 14px; opacity: .85; margin: 0 0 18px; line-height: 1.4; }}
  .hero .stats {{ display: flex; gap: 30px; flex-wrap: wrap; }}
  .hero .stat {{ }}
  .hero .stat .n {{ font-size: 26px; font-weight: 700; line-height: 1; }}
  .hero .stat .l {{ font-size: 12px; opacity: .75; margin-top: 4px; }}

  /* ---- Badges ---- */
  .badge {{ display: inline-block; padding: 3px 11px; border-radius: 999px;
           font-size: 12px; font-weight: 600; }}
  .done {{ background: #e3f5e9; color: #1a7f37; }}
  .running {{ background: #e7f0fb; color: #1a56b8; }}
  .awaiting {{ background: #fdf0e0; color: #a15c00; }}
  .failed {{ background: #fbe3e3; color: #b02020; }}

  /* ---- Tables ---- */
  table {{ width: 100%; border-collapse: collapse; font-size: 14px; }}
  th, td {{ text-align: left; padding: 9px 11px; border-bottom: 1px solid #eef1f4; }}
  th {{ background: #f6f8fa; font-weight: 600; color: #566b7d; font-size: 13px; }}
  tr:hover td {{ background: #fafbfc; }}

  /* ---- Tabs ---- */
  .tabs {{ display: flex; gap: 2px; border-bottom: 2px solid #eef1f4; margin-bottom: 18px; }}
  .tab {{ padding: 10px 18px; cursor: pointer; font-size: 14px; font-weight: 600;
         color: #7a8a99; border-bottom: 2px solid transparent; margin-bottom: -2px;
         background: none; border-top: 0; border-left: 0; border-right: 0; }}
  .tab:hover {{ color: #1d4e7a; }}
  .tab.active {{ color: #1d4e7a; border-bottom-color: #1d4e7a; }}
  .tab-panel {{ display: none; }}
  .tab-panel.active {{ display: block; }}

  /* ---- Approval cards ---- */
  .approval {{ border: 1px solid #f0d9a8; border-left: 4px solid #e0a200;
              border-radius: 10px; padding: 16px 18px; margin-bottom: 14px;
              background: #fffdf6; }}
  .approval .head {{ display: flex; justify-content: space-between; align-items: center;
                     gap: 12px; flex-wrap: wrap; margin-bottom: 4px; }}
  .approval .what {{ font-weight: 700; font-size: 15px; color: #5a4a1a; }}
  .approval .reason {{ font-size: 13px; color: #6a5d2a; margin: 6px 0 12px; }}
  .email-preview {{ background: #f7f8fa; border: 1px solid #e6e9ee; border-radius: 8px;
                   padding: 12px 14px; margin: 10px 0; }}
  .email-preview .ev {{ font-size: 11px; text-transform: uppercase; letter-spacing: .04em;
                        color: #8a98a6; margin-bottom: 4px; }}
  .email-preview .es {{ font-weight: 600; font-size: 14px; margin-bottom: 6px; }}
  .email-preview .eb {{ font-size: 13px; color: #44566a; white-space: pre-wrap; line-height: 1.5; }}
  .email-preview .meta {{ font-size: 12px; color: #8a98a6; margin-top: 8px; }}
  .approval .actions {{ margin-top: 12px; }}
  button {{ background: #1d4e7a; color: #fff; border: 0; border-radius: 7px;
           padding: 8px 18px; cursor: pointer; font-size: 13px; font-weight: 600; }}
  button:hover {{ background: #163d62; }}
  button.deny {{ background: #b02020; }}
  button.deny:hover {{ background: #8f1818; }}

  /* ---- Meters ---- */
  .meter {{ position: relative; height: 22px; background: #eef1f4; border-radius: 6px;
           overflow: hidden; min-width: 140px; }}
  .meter-bar {{ height: 100%; border-radius: 6px; }}
  .meter-high {{ background: linear-gradient(90deg, #2faa5e, #1a7f37); }}
  .meter-medium {{ background: linear-gradient(90deg, #f0b43a, #d4880f); }}
  .meter-low {{ background: linear-gradient(90deg, #e85a5a, #b02020); }}
  .meter-unknown {{ background: #b8c2cc; }}
  .meter-label {{ position: absolute; left: 8px; top: 50%; transform: translateY(-50%);
                 font-size: 12px; font-weight: 700; color: #fff; }}
  .meter-label.medium, .meter-label.low {{ color: #fff; }}
  .meter-label.high {{ color: #0d4a22; }}
  .meter-wrap {{ display: flex; align-items: center; gap: 12px; }}

  /* ---- Report rendering ---- */
  .report h2 {{ font-size: 18px; margin: 0 0 8px; color: #12283c;
                text-transform: none; letter-spacing: 0; }}
  .report h3 {{ font-size: 15px; margin: 18px 0 6px; color: #2a3b4c; }}
  .report p {{ font-size: 14px; line-height: 1.55; margin: 6px 0; }}
  .report ul {{ margin: 6px 0; padding-left: 20px; }}
  .report li {{ font-size: 14px; line-height: 1.6; margin: 4px 0; }}
  .report table {{ margin: 10px 0; font-size: 13px; }}
  .report code {{ background: #f1f4f7; padding: 1px 5px; border-radius: 4px; font-size: 12px; }}
  .report strong {{ color: #12283c; }}

  .chain {{ font-size: 12px; color: #566b7d; display: flex; align-items: center; gap: 8px;
           margin-bottom: 12px; }}
  .chain .ok {{ color: #1a7f37; font-weight: 700; }}
  .chain .bad {{ color: #b02020; font-weight: 700; }}
  a {{ color: #1a56b8; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  .muted {{ color: #8a98a6; font-size: 13px; }}
  .empty {{ color: #a8b4bf; font-style: italic; padding: 10px 0; }}
  .pill {{ display: inline-block; background: #eef1f5; border-radius: 5px; padding: 2px 8px;
          font-size: 12px; color: #566b7d; margin-right: 4px; }}
  .conf-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; margin: 14px 0; }}
  .conf-cell {{ background: #f7f8fa; border-radius: 8px; padding: 14px; border: 1px solid #eef1f4; }}
  .conf-cell .t {{ font-size: 12px; color: #7a8a99; margin-bottom: 8px; }}
  .alert {{ background: #fff8e8; border: 1px solid #f0d9a8; border-left: 4px solid #e0a200;
           border-radius: 8px; padding: 10px 14px; font-size: 13px; color: #6a5d2a; margin: 10px 0; }}

  @media (max-width: 760px) {{ .sidebar {{ display: none; }} }}

  /* ---- Pipeline diagram ---- */
  .pipeline {{ display: flex; align-items: stretch; gap: 0; margin: 4px 0 6px; flex-wrap: wrap; }}
  .stage {{ flex: 1; min-width: 130px; background: #f7f8fa; border-radius: 10px; padding: 14px 12px;
            position: relative; border: 2px solid #eef1f4; text-align: center; transition: .15s; }}
  .stage .ico {{ width: 30px; height: 30px; border-radius: 8px; margin: 0 auto 8px;
                 display: flex; align-items: center; justify-content: center; font-size: 15px;
                 background: #e2e8f0; color: #566b7d; }}
  .stage .nm {{ font-weight: 700; font-size: 13px; color: #2a3b4c; }}
  .stage .ds {{ font-size: 11px; color: #8a98a6; margin-top: 3px; line-height: 1.35; }}
  .stage .st {{ font-size: 10px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em;
               margin-top: 6px; color: #9aa8b5; }}
  .stage.done {{ border-color: #bfe8cf; background: #f1faf4; }}
  .stage.done .ico {{ background: #d4f3e0; color: #1a7f37; }}
  .stage.done .st {{ color: #1a7f37; }}
  .stage.active {{ border-color: #1d4e7a; background: #eaf2fb; box-shadow: 0 0 0 3px rgba(29,78,122,.13); }}
  .stage.active .ico {{ background: #1d4e7a; color: #fff; }}
  .stage.active .st {{ color: #1d4e7a; }}
  .arrow {{ display: flex; align-items: center; color: #c0cbd6; font-size: 18px; padding: 0 2px;
           font-weight: 700; }}

  /* ---- Expandable step details ---- */
  .step-row {{ cursor: pointer; }}
  .step-row:hover td {{ background: #f7f9fc; }}
  .step-detail {{ background: #f7f9fc; }}
  .step-detail .inner {{ padding: 10px 16px 14px 44px; }}
  .tc-row {{ display: flex; align-items: flex-start; gap: 10px; padding: 6px 0; border-bottom: 1px solid #eef1f4;
            font-size: 13px; }}
  .tc-row:last-child {{ border-bottom: 0; }}
  .tc-ico {{ width: 26px; height: 26px; border-radius: 6px; background: #e7f0fb; color: #1a56b8;
            display: flex; align-items: center; justify-content: center; font-size: 12px;
            font-weight: 700; flex-shrink: 0; }}
  .tc-body {{ flex: 1; min-width: 0; }}
  .tc-name {{ font-weight: 600; color: #2a3b4c; }}
  .tc-sum {{ color: #6a7b8a; font-size: 12px; margin-top: 2px; }}
  .tc-srcs {{ margin-top: 4px; }}
  .tc-src {{ font-size: 11px; color: #566b7d; background: #f1f4f7; border-radius: 4px;
            padding: 2px 7px; display: inline-block; margin: 2px 4px 2px 0; }}

  /* ---- Activity timeline ---- */
  .timeline {{ position: relative; padding-left: 22px; }}
  .timeline::before {{ content: ''; position: absolute; left: 7px; top: 4px; bottom: 4px;
                      width: 2px; background: #e2e8f0; }}
  .tl-item {{ position: relative; padding: 0 0 16px; }}
  .tl-item::before {{ content: ''; position: absolute; left: -19px; top: 4px; width: 12px; height: 12px;
                     border-radius: 50%; background: #fff; border: 2px solid #c0cbd6; }}
  .tl-item.tool::before {{ border-color: #1a56b8; background: #1a56b8; }}
  .tl-item.approval::before {{ border-color: #e0a200; background: #e0a200; }}
  .tl-item.action::before {{ border-color: #1a7f37; background: #1a7f37; }}
  .tl-item.plan::before {{ border-color: #7c5cd6; background: #7c5cd6; }}
  .tl-item.injection::before {{ border-color: #b02020; background: #b02020; }}
  .tl-item.job::before {{ border-color: #1d4e7a; background: #1d4e7a; }}
  .tl-head {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
  .tl-kind {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em;
             color: #566b7d; }}
  .tl-time {{ font-size: 11px; color: #9aa8b5; }}
  .tl-detail {{ font-size: 13px; color: #2a3b4c; margin-top: 3px; }}
  .tl-srcs {{ margin-top: 5px; }}

  /* ---- Submittal detail cards ---- */
  .sub-card {{ border: 1px solid #e2e8f0; border-radius: 10px; margin-bottom: 10px;
              overflow: hidden; transition: .15s; }}
  .sub-card:hover {{ border-color: #c9d6e2; }}
  .sub-head {{ display: flex; align-items: center; gap: 12px; padding: 12px 16px;
              cursor: pointer; background: #f7f9fc; }}
  .sub-head:hover {{ background: #f0f4f9; }}
  .sub-id {{ font-weight: 700; font-size: 14px; color: #1d4e7a; min-width: 64px; }}
  .sub-vendor {{ font-weight: 600; font-size: 14px; color: #2a3b4c; }}
  .sub-meta {{ font-size: 12px; color: #7a8a99; }}
  .sub-chev {{ margin-left: auto; color: #9aa8b5; transition: transform .15s; font-size: 12px; }}
  .sub-card.open .sub-chev {{ transform: rotate(180deg); }}
  .sub-card.open .sub-body {{ display: block; }}
  .sub-body {{ display: none; padding: 4px 16px 16px; border-top: 1px solid #eef1f4; }}
  .sub-product {{ font-size: 13px; color: #44566a; margin: 10px 0 12px;
                 padding-bottom: 10px; border-bottom: 1px dashed #e2e8f0; }}
  .sub-sec {{ margin-bottom: 14px; }}
  .sub-h {{ font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: .04em;
           color: #566b7d; margin-bottom: 5px; }}
  .sub-list {{ margin: 4px 0; padding-left: 18px; }}
  .sub-list li {{ font-size: 13px; line-height: 1.5; margin: 3px 0; color: #2a3b4c; }}
  .sub-quote {{ font-size: 13px; color: #44566a; background: #f7f8fa; border-radius: 6px;
               padding: 8px 10px; font-style: italic; margin: 6px 0; line-height: 1.45; }}

  /* ---- Executive summary ---- */
  .exec-summary {{ font-size: 15px; line-height: 1.6; color: #1c2733; margin: 12px 0 0;
                   padding: 14px 16px; background: linear-gradient(135deg, #eef4fb, #f5f8fc);
                   border-left: 4px solid #1d4e7a; border-radius: 8px; }}

  /* ---- RAG risk indicator ---- */
  .rag {{ display: inline-flex; align-items: center; gap: 6px; font-size: 11px; font-weight: 700;
         text-transform: uppercase; letter-spacing: .04em; padding: 2px 9px; border-radius: 999px; }}
  .rag-red {{ background: #fbe3e3; color: #b02020; }}
  .rag-amber {{ background: #fdf0e0; color: #a15c00; }}
  .rag-green {{ background: #e3f5e9; color: #1a7f37; }}
  .rag-dot {{ width: 7px; height: 7px; border-radius: 50%; background: currentColor; }}
</style>
</head>
<body>
{_SIDEBAR}
<div class="main">
<header class="topbar">
  <h1>{escape(title)}</h1>
  <span class="sub">Amber Computer · construction procurement agent</span>
</header>
<main class="content">{body}</main>
</div>
</body>
</html>"""


class WebUI:
    def __init__(self, agent: AmberComputer):
        self.agent = agent

    # ------------------------------------------------------------------
    # Job list
    # ------------------------------------------------------------------

    def list_jobs(self) -> str:
        rows = []
        for job in self.agent.store.list_jobs():
            status = job.get("status", "?")
            badge = {"done": "done", "running": "running", "awaiting_approval": "awaiting",
                     "failed": "failed"}.get(status, "running")
            pending = len(job.get("pending_approvals", []))
            done = len(job.get("completed_action_ids", []))
            preview = escape(job.get("job_text", ""))[:60]
            rows.append(
                f"<tr><td><a href='/job/{escape(job['job_id'])}'>{escape(job['job_id'])}</a></td>"
                f"<td>{preview}</td>"
                f"<td><span class='badge {badge}'>{escape(status)}</span></td>"
                f"<td>{done}</td><td>{pending}</td></tr>")
        if not rows:
            rows.append("<tr><td colspan='5' class='empty'>No jobs yet. Run one with the CLI or MCP.</td></tr>")
        body = f"""
<div class="card">
  <h2>Jobs</h2>
  <table>
    <tr><th>Job</th><th>Task</th><th>Status</th><th>Actions</th><th>Awaiting approval</th></tr>
    {''.join(rows)}
  </table>
</div>
<div class="card">
  <p class="muted">Run a job with
  <code>python -m amber.cli run "your job" --job-id demo</code>, then watch it here.
  Irreversible actions (emails, orders) wait in the approval queue until a human approves them.</p>
</div>"""
        return _page("Jobs", body)

    # ------------------------------------------------------------------
    # Pipeline diagram (the agent's cognitive flow, with live status)
    # ------------------------------------------------------------------

    def _pipeline_html(self, job_id: str, state) -> str:
        """Render the agent's cognitive pipeline with each stage's live status."""
        audit = self.agent.store.read_audit(job_id)
        events = {r.get("event") for r in audit}
        tools = {r.get("tool", "") for r in audit if r.get("tool")}

        report_done = os.path.exists(
            os.path.join(self.agent.store.root, job_id, "report.json"))

        # Determine status of each stage from the audit trail.
        statuses = {
            "plan": "done" if "plan" in events else "active",
            "read": "done" if any(t and t.startswith("read_") for t in tools)
                    or "parse_vendor_reply" in tools else "active",
            "analyze": "done" if "forecast_delivery_risk" in tools
                       or "check_submittal" in tools else "active",
            "act": "done" if "approval" in events and report_done
                   else ("active" if "approval" in events or "action" in events else "pending"),
            "report": "done" if report_done else "pending",
        }

        stages = [
            ("📋", "Plan", "Generates steps from plain English", "plan"),
            ("📖", "Read", "Reads submittals, mail, schedule, POs", "read"),
            ("🧠", "Analyze", "Specialists: risk, compliance, replies", "analyze"),
            ("✍️", "Act", "Drafts emails, updates logs (gated)", "act"),
            ("📊", "Report", "Compiles structured report + sources", "report"),
        ]
        nodes = []
        for ico, nm, ds, key in stages:
            st = statuses[key]
            nodes.append(
                f"<div class='stage {st}'><div class='ico'>{ico}</div>"
                f"<div class='nm'>{nm}</div><div class='ds'>{ds}</div>"
                f"<div class='st'>{st}</div></div>")
        arrows = ["<div class='arrow'>→</div>"] * (len(nodes) - 1)
        flow_parts: list[str] = []
        for i, node in enumerate(nodes):
            flow_parts.append(node)
            if i < len(arrows):
                flow_parts.append(arrows[i])
        return f"<div class='pipeline'>{''.join(flow_parts)}</div>"

    # ------------------------------------------------------------------
    # Interactive submittal detail cards (expandable drill-down)
    # ------------------------------------------------------------------

    def _submittal_cards_html(self, report: dict) -> str:
        """Render late submittals as expandable cards with full detail."""
        details = report.get("submittal_details", [])
        if not details:
            return ""
        cards = []
        for d in sorted(details, key=lambda x: x.get("days_late", 0), reverse=True):
            sid = d["id"]
            risk = d.get("risk") or {}
            reply = d.get("reply")
            chance = risk.get("chance_miss_need_date")
            conf = risk.get("confidence")
            chance_str = f"{chance:.0%}" if isinstance(chance, (int, float)) else "n/a"
            risk_flag = " ⚠ needs human" if risk.get("needs_human") else ""

            # RAG (red/amber/green) risk indicator from chance of missing.
            if isinstance(chance, (int, float)):
                if chance > 0.5:
                    rag_cls, rag_label = "rag-red", "high risk"
                elif chance > 0.2:
                    rag_cls, rag_label = "rag-amber", "watch"
                else:
                    rag_cls, rag_label = "rag-green", "on track"
                rag_html = f"<span class='rag {rag_cls}'><span class='rag-dot'></span>{rag_label}</span>"
            else:
                rag_html = "<span class='rag rag-amber'><span class='rag-dot'></span>unknown</span>"

            # Vendor reply section
            reply_html = ""
            if reply:
                signals = "".join(f"<li>{escape(str(sig))}</li>" for sig in reply.get("signals", []))
                reply_html = f"""
        <div class="sub-sec">
          <div class="sub-h">Vendor reply</div>
          <ul class="sub-list">{signals}</ul>
          <div class="sub-quote">“{escape(reply.get('body_excerpt', ''))}”</div>
          <div class="muted" style="font-size:12px;margin-top:4px">promised date:
            {escape(str(reply.get('promised_date') or '—'))} · confidence {reply.get('confidence')}
            {(' · ⚠ ' + reply['injection']['action']) if reply.get('injection', {}).get('injection_detected') else ''}</div>
        </div>"""

            # Risk forecast section
            risk_html = ""
            if risk:
                drivers = "".join(f"<li>{escape(str(dr))}</li>" for dr in risk.get("drivers", []))
                actions = "".join(f"<li>{escape(str(ac))}</li>" for ac in risk.get("actions", []))
                risk_html = f"""
        <div class="sub-sec">
          <div class="sub-h">Delivery risk forecast</div>
          <div class="muted" style="font-size:12px;margin-bottom:4px">chance of missing need date:
            <b>{chance_str}</b> · confidence {conf} {risk_flag} · window {escape(str(risk.get('expected_window') or '—'))}</div>
          <ul class="sub-list">{drivers}{actions}</ul>
        </div>"""

            # Emails + log actions
            emails = d.get("emails", [])
            log_actions = d.get("log_actions", [])
            act_html = ""
            if emails or log_actions:
                rows = ""
                for e in emails:
                    rows += (f"<tr><td><span class='pill' style='background:#e3f5e9;color:#1a7f37'>email</span></td>"
                             f"<td>{escape(e.get('subject',''))}</td><td class='muted'>{escape(e.get('action_id',''))}</td></tr>")
                for a in log_actions:
                    rows += (f"<tr><td><span class='pill'>log</span></td>"
                             f"<td>submittal log updated</td><td class='muted'>{escape(a.get('action_id',''))}</td></tr>")
                act_html = f"""
        <div class="sub-sec">
          <div class="sub-h">Actions taken</div>
          <table style="font-size:12px"><tr><th style="width:70px"></th><th>What</th><th>Action id</th></tr>{rows}</table>
        </div>"""

            # Discrepancies
            disc = d.get("discrepancies", [])
            disc_html = ""
            if disc:
                items = "".join(f"<li class='alert' style='display:block'>⚠ {escape(str(x))}</li>" for x in disc)
                disc_html = f"<div class='sub-sec'><div class='sub-h'>Discrepancies</div><ul class='sub-list'>{items}</ul></div>"

            # Sources
            srcs = d.get("sources", [])
            src_html = ""
            if srcs:
                tags = "".join(
                    f"<span class='tc-src'>{escape(str(sr.get('doc','?')))} · "
                    f"{escape(str(sr.get('location','?')))}</span>"
                    for sr in srcs)
                src_html = f"<div class='sub-sec'><div class='sub-h'>Sources cited ({len(srcs)})</div><div>{tags}</div></div>"

            cards.append(f"""
<div class="sub-card">
  <div class="sub-head" onclick="this.parentElement.classList.toggle('open')">
    <span class="sub-id">{escape(sid)}</span>
    <span class="sub-vendor">{escape(d['vendor'])}</span>
    <span class="sub-meta">{d.get('days_late',0)}d late · {escape(d.get('status',''))}</span>
    {rag_html}
    <span class="sub-chev">▾</span>
  </div>
  <div class="sub-body">
    <div class="sub-product">{escape(d.get('product',''))} · package {escape(d.get('package','—'))} · due {escape(d.get('due_date',''))}</div>
    {reply_html}
    {risk_html}
    {act_html}
    {disc_html}
    {src_html}
  </div>
</div>""")
        return f"<div class='card'><h2>Submittals ({len(details)} — click to expand)</h2>{''.join(cards)}</div>"

    # ------------------------------------------------------------------
    # Job detail with tabs
    # ------------------------------------------------------------------

    def job_detail(self, job_id: str) -> str:
        state = self.agent.store.load_job(job_id)
        if state is None:
            return _page("Not found", "<div class='card'><h2>Job not found</h2>"
                         f"<p class='muted'>No job with id {escape(job_id)}.</p></div>")

        status = state.status
        badge = {"done": "done", "running": "running", "awaiting_approval": "awaiting",
                 "failed": "failed"}.get(status, "running")

        # ---- Hero ----
        done_n = len(state.completed_action_ids)
        pending_n = len(state.pending_approvals)
        outbox_n = len(self.agent.world.outbox)
        hero = f"""
<div class="hero">
  <div class="crumb">Job</div>
  <h2>{escape(job_id)} <span class="badge {badge}">{escape(status)}</span></h2>
  <p class="job">{escape(state.job_text)}</p>
  <div class="stats">
    <div class="stat"><div class="n">{done_n}</div><div class="l">actions taken</div></div>
    <div class="stat"><div class="n">{outbox_n}</div><div class="l">emails sent</div></div>
    <div class="stat"><div class="n">{pending_n}</div><div class="l">awaiting approval</div></div>
  </div>
</div>"""

        # ---- Tabs ----
        tabs = f"""
<div class="tabs">
  <button class="tab active" onclick="showTab(this,'t-plan')">Plan</button>
  <button class="tab" onclick="showTab(this,'t-approve')">Approvals ({pending_n})</button>
  <button class="tab" onclick="showTab(this,'t-report')">Report</button>
  <button class="tab" onclick="showTab(this,'t-audit')">Audit</button>
</div>"""

        # ---- Tab: Plan (pipeline + expandable step tool calls) ----
        pipeline = self._pipeline_html(job_id, state)

        # Build per-step tool-call details from the audit trail, grouped by step.
        audit = self.agent.store.read_audit(job_id)
        calls_by_step: dict[int, list[dict]] = {}
        for r in audit:
            if r.get("event") == "tool_call" and "step" in r:
                calls_by_step.setdefault(r["step"], []).append(r)

        step_rows = ""
        if state.plan:
            for s in state.plan.steps:
                dot = {"done": "✓", "pending": "○", "failed": "✕"}.get(s.status, "○")
                color = {"done": "#1a7f37", "pending": "#aab4bd", "failed": "#b02020"}.get(s.status, "#aab4bd")
                calls = calls_by_step.get(s.index, [])
                detail = ""
                if calls:
                    tc_html = ""
                    for c in calls:
                        srcs = "".join(
                            f"<span class='tc-src'>{escape(str(sr.get('doc','?')))} · "
                            f"{escape(str(sr.get('location','?')))}</span>"
                            for sr in c.get("sources", [])[:3])
                        conf = c.get("confidence")
                        conf_html = ""
                        if conf is not None:
                            lvl, _ = _conf_level(conf)
                            conf_html = f" <span class='pill' style='background:#eef1f5'>conf {conf}</span>"
                        tc_html += (
                            f"<div class='tc-row'><div class='tc-ico'>🔧</div>"
                            f"<div class='tc-body'>"
                            f"<div class='tc-name'>{escape(c.get('tool','?'))}{conf_html}</div>"
                            f"<div class='tc-sum'>{escape(str(c.get('summary',''))[:120])}</div>"
                            + (f"<div class='tc-srcs'>{srcs}</div>" if srcs else "")
                            + f"</div></div>")
                    detail = (f"<tr class='step-detail'><td colspan=3><div class='inner'>"
                              f"<div class='muted' style='margin-bottom:6px'>Tool calls in this step:</div>"
                              f"{tc_html}</div></td></tr>")
                step_rows += (
                    f"<tr class='step-row' onclick=\"this.nextElementSibling.style.display="
                    f"this.nextElementSibling.style.display==='table-row'?'none':'table-row'\""
                    f"<td style='width:24px;color:{color};font-weight:700'>{dot}</td>"
                    f"<td>{escape(s.description)}</td>"
                    f"<td><span class='pill'>{escape(s.handler)}</span></td></tr>{detail}")
        plan_tab = f"""
<div class="tab-panel active" id="t-plan">
  <div class="card">
    <h2>The agent's pipeline</h2>
    {pipeline}
    <p class="muted" style="margin-top:10px">Each stage is live: the diagram reflects what has
    actually run on this job, derived from the audit trail. Click a step below to inspect the
    tool calls it made.</p>
  </div>
  <div class="card">
    <h2>Execution plan</h2>
    <table><tr><th></th><th>Step</th><th>Handler</th></tr>{step_rows or "<tr><td colspan=3 class='empty'>No plan yet.</td></tr>"}</table>
  </div>
</div>"""

        # ---- Tab: Approvals ----
        approvals_html = ""
        if state.pending_approvals:
            for a in state.pending_approvals:
                conf = a.get("confidence", 1.0)
                level, _ = _conf_level(conf)
                payload = a.get("payload", {})
                subject = payload.get("subject", "(no subject)")
                body_text = payload.get("body", "")
                conf_html = _meter(conf)
                preview = ""
                if subject or body_text:
                    preview = f"""
  <div class="email-preview">
    <div class="ev">Drafted email</div>
    <div class="es">{escape(subject)}</div>
    <div class="eb">{escape(body_text)}</div>
    <div class="meta">to {escape(a.get('target', '?'))}</div>
  </div>"""
                srcs = a.get("sources", [])
                src_html = ""
                if srcs:
                    src_tags = "".join(
                        f"<span class='tc-src'>{escape(str(sr.get('doc','?')))} · "
                        f"{escape(str(sr.get('location','?')))}</span>"
                        for sr in srcs[:3])
                    src_html = f"<div class='tc-srcs' style='margin-top:8px'>{src_tags}</div>"
                approvals_html += f"""
<div class="approval">
  <div class="head">
    <span class="what">{escape(a['action_type'])} → {escape(a['target'])}</span>
    <span class="badge awaiting">needs a human</span>
  </div>
  <p class="reason">{escape(a.get('reason', ''))}</p>
  <div class="meter-wrap">
    {conf_html}
    <span class="muted">action id <code>{escape(a['action_id'])}</code></span>
  </div>
  {preview}
  {src_html}
  <div class="actions">
    <form method="post" action="/job/{escape(job_id)}/approve">
      <input type="hidden" name="action_id" value="{escape(a['action_id'])}">
      <button type="submit">Approve</button>
    </form>
    <form method="post" action="/job/{escape(job_id)}/deny">
      <input type="hidden" name="action_id" value="{escape(a['action_id'])}">
      <button type="submit" class="deny">Deny</button>
    </form>
  </div>
</div>"""
            approvals_html = f"<div class='tab-panel' id='t-approve'><div class='card'><h2>Approval queue ({pending_n})</h2><p class='muted'>Nothing is sent until you approve. Each card shows the exact email the agent drafted.</p>{approvals_html}</div></div>"
        else:
            approvals_html = ("<div class='tab-panel' id='t-approve'>"
                              "<div class='card'><h2>Approval queue</h2>"
                              "<p class='empty'>Nothing waiting. The agent only sends emails or "
                              "places orders after a human approves them.</p></div></div>")

        # ---- Tab: Report ----
        report_html = ""
        report_path = os.path.join(self.agent.store.root, job_id, "report.json")
        if os.path.exists(report_path):
            with open(report_path, "r", encoding="utf-8") as f:
                report = json.load(f)
            md = render_markdown(report)
            cb = report.get("confidence_breakdown", {})
            conf_cells = ""
            if cb:
                conf_cells = f"""
  <div class="conf-grid">
    <div class="conf-cell"><div class="t">Findings</div>{_meter(cb.get('findings'))}</div>
    <div class="conf-cell"><div class="t">Actions</div>{_meter(cb.get('actions'))}</div>
    <div class="conf-cell"><div class="t">Forecasts</div>{_meter(cb.get('forecasts'))}</div>
  </div>"""
            cards_html = self._submittal_cards_html(report)
            summary_text = render_summary(report)
            summarize_html = (
                f"<div class='card' id='summary-card'>"
                f"<div style='display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap'>"
                f"<h2 style='margin:0'>Executive summary</h2>"
                f"<div>"
                f"<button onclick=\"speakSummary()\">🔊 Summarise &amp; speak</button> "
                f"<button onclick=\"copySummary()\">Copy summary</button>"
                f"</div></div>"
                f"<p class='exec-summary' id='summary-text'>{escape(summary_text)}</p>"
                f"<p class='muted' style='margin-top:8px'>A plain-language brief of the whole job — "
                f"click to have it spoken aloud (requires a speech engine) or copy it.</p>"
                f"</div>")
            report_html = (
                f"<div class='tab-panel' id='t-report'>"
                f"{summarize_html}"
                f"<div class='card'><h2>Confidence</h2>"
                f"<p class='muted'>Overall confidence {report.get('overall_confidence')} — a blend "
                f"of the agent's confidence in its findings, the actions it took, and its "
                f"delivery-risk forecasts. Where data is thin, it abstains and hands off to a "
                f"human rather than guessing.</p>{conf_cells}</div>"
                f"{cards_html}"
                f"<div class='card report'><h2>Full report</h2>{md_to_html(md)}</div></div>")
        else:
            report_html = ("<div class='tab-panel' id='t-report'><div class='card'>"
                           "<h2>Report</h2><p class='empty'>The report is compiled when the job "
                           "finishes.</p></div></div>")

        # ---- Tab: Audit (activity timeline) ----
        audit = self.agent.store.read_audit(job_id)
        verification = self.agent.store.verify_audit(job_id)
        chain_ok = verification.get("valid")
        chain_class = "ok" if chain_ok else "bad"
        chain_label = "tamper-evident ✓" if chain_ok else "chain broken ✕"

        kind_label = {
            "plan": "Plan", "tool_call": "Tool call", "approval": "Approval",
            "action": "Action", "injection_detected": "Injection",
            "job_complete": "Job", "action_skipped": "Skipped", "error": "Error",
        }
        kind_cls = {
            "plan": "plan", "tool_call": "tool", "approval": "approval",
            "action": "action", "injection_detected": "injection",
            "job_complete": "job", "action_skipped": "tool", "error": "injection",
        }
        tl_items = ""
        for r in audit:
            ev = r.get("event", "?")
            cls = kind_cls.get(ev, "tool")
            label = kind_label.get(ev, ev)
            detail = ""
            if ev == "tool_call":
                conf = r.get("confidence")
                conf_html = f" · confidence {conf}" if conf is not None else ""
                detail = f"{escape(str(r.get('tool','')))} — {escape(str(r.get('summary',''))[:90])}{conf_html}"
                srcs = "".join(
                    f"<span class='tc-src'>{escape(str(sr.get('doc','?')))} · "
                    f"{escape(str(sr.get('location','?')))}</span>"
                    for sr in r.get("sources", [])[:2])
                if srcs:
                    detail += f"<div class='tc-srcs'>{srcs}</div>"
            elif ev == "approval":
                dec = r.get("decision", "?")
                bg = "#e3f5e9" if dec == "approved" else "#fbe3e3"
                fg = "#1a7f37" if dec == "approved" else "#b02020"
                detail = (f"<span class='pill' style='background:{bg};color:{fg}'>"
                          f"{escape(str(dec))}</span> "
                          f"<span class='muted'>{escape(str(r.get('action_id','')))}</span>"
                          f"{(' · ' + escape(str(r.get('reason','')))) if r.get('reason') else ''}")
            elif ev == "action":
                detail = f"{escape(str(r.get('type','')))} → {escape(str(r.get('target','')))}"
            elif ev == "injection_detected":
                phrases = ", ".join(map(str, r.get("matched_phrases", [])))
                detail = f"⚠ injected instructions detected: {escape(phrases)} — quarantined"
            elif ev == "plan":
                detail = f"{escape(str(r.get('planner','')))} · {r.get('steps','?')} steps"
            elif ev == "job_complete":
                detail = f"status {escape(str(r.get('status','')))} · {r.get('completed_actions','?')} actions"
            tl_items += (
                f"<div class='tl-item {cls}'>"
                f"<div class='tl-head'><span class='tl-kind'>{label}</span>"
                f"<span class='tl-time'>{escape(str(r.get('ts','')))}</span></div>"
                f"<div class='tl-detail'>{detail}</div></div>")

        audit_html = f"""
<div class="tab-panel" id="t-audit">
  <div class="card">
    <h2>Activity timeline ({len(audit)} records)</h2>
    <p class="chain"><span class="{chain_class}">{chain_label}</span>
       — every event is hash-chained to the one before it (SHA-256); any tampering or
       deletion breaks the chain. {escape(verification.get('reason', ''))}.</p>
    <div class="timeline">{tl_items or "<p class='empty'>No activity yet.</p>"}</div>
  </div>
</div>"""

        body = (hero + tabs + plan_tab + approvals_html + report_html + audit_html +
                "<div class='card'><p><a href='/'>← All jobs</a></p></div>")
        body += f"""
<script>
function showTab(btn, id) {{
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.getElementById(id).classList.add('active');
  btn.classList.add('active');
}}
function speakSummary() {{
  var el = document.getElementById('summary-text');
  if (!el) return;
  fetch('/job/{escape(job_id)}/summarize', {{method: 'POST'}})
    .then(r => r.json())
    .then(data => {{
      if (data.text) {{
        el.textContent = data.text;
        if (data.spoken) {{
          var btn = document.querySelector("button[onclick='speakSummary()']");
          if (btn) btn.textContent = '✓ Summarised & spoken';
        }} else {{
          var btn = document.querySelector("button[onclick='speakSummary()']");
          if (btn) btn.textContent = '✓ Summarised (no speech engine)';
        }}
      }}
    }})
    .catch(() => {{}});
}}
function copySummary() {{
  var el = document.getElementById('summary-text');
  if (!el) return;
  navigator.clipboard.writeText(el.textContent).then(() => {{
    var btn = document.querySelector("button[onclick='copySummary()']");
    if (btn) {{ var prev = btn.textContent; btn.textContent = '✓ Copied';
      setTimeout(() => btn.textContent = prev, 1500); }}
  }});
}}
</script>"""
        return _page(job_id, body)

    # ------------------------------------------------------------------
    # Request handling
    # ------------------------------------------------------------------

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

                # Summarise endpoint: generate + speak the executive summary.
                if action == "summarize":
                    report_path = os.path.join(
                        self.agent.store.root, job_id, "report.json")
                    if not os.path.exists(report_path):
                        return 404, _page("Not found",
                                          f"<div class='card'><h2>No report yet</h2>"
                                          f"<p class='muted'>The job has not finished.</p></div>")
                    with open(report_path, "r", encoding="utf-8") as f:
                        report = json.load(f)
                    text = render_summary(report)
                    spoken = tts.speak(text)
                    return 200, json.dumps({"text": text, "spoken": spoken})

                action_id = form.get("action_id", [""])[0]
                if action == "approve":
                    res = self.agent.approve(job_id, action_id)
                    spoken = (f"Approved. {res['action_type']} to {res['target']} "
                              f"has been executed for action {action_id}.")
                elif action == "deny":
                    res = self.agent.deny(job_id, action_id)
                    spoken = (f"Denied. The action {action_id} to {res['target']} "
                              f"was rejected and not executed.")
                else:
                    return 400, _page("Error", "<div class='card'><h2>Unknown action</h2></div>")
                if res is None:
                    return 404, _page("Not found",
                                      f"<div class='card'><h2>No such action</h2>"
                                      f"<p class='muted'>{escape(action_id)}</p></div>")
                # Speak the outcome aloud (best-effort; silent if no engine).
                tts.speak(spoken)
                state = self.agent.store.load_job(job_id)
                if state is not None:
                    self.agent.run_job(state.job_text, job_id, auto_approve=False)
                return 303, ""
        return 404, _page("Not found", f"<div class='card'><h2>Not found</h2><p>{escape(path)}</p></div>")


class Handler(BaseHTTPRequestHandler):
    webui: "WebUI" = None  # set by serve()

    def _send(self, code: int, body: str, headers: dict | None = None,
              content_type: str = "text/html; charset=utf-8"):
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", content_type)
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
            ctype = "application/json; charset=utf-8" if "/summarize" in parsed.path \
                else "text/html; charset=utf-8"
            self._send(code, body, content_type=ctype)

    def log_message(self, fmt, *args):
        pass  # keep the console clean


def serve(port: int = PORT) -> None:
    agent = AmberComputer()
    Handler.webui = WebUI(agent)
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Amber Computer web UI running at http://localhost:{port}")
    print("Watch a job, approve or deny irreversible actions, read the report, verify the audit trail.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        server.shutdown()


def main() -> None:
    serve()


if __name__ == "__main__":
    main()
