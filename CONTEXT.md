# CONTEXT — Amber Computer (Kaya AI Grand Challenge 2026)

> **This document is the handoff artifact.** If the chat session ends, a new agent
> should read this file first and be able to continue the work with no other context.
> It is kept in the repo so it is version-controlled and downloadable. **Keep it
> updated as the project changes.**

---

## 1. What this is

**Amber Computer** is an entry for **The Dawn of Superintelligence | Kaya AI Grand
Challenge 2026** (Edition 2, online dev + Mumbai finale). It is a **Track 01
(AGI)** submission targeting challenges **1.1** (a general job-doing agent) and
**1.3** (work that takes days, not minutes), combined.

**The idea:** a "digital project engineer" for construction procurement. You give it
a job in plain English (e.g. *"chase the late submittals and tell me which put the
schedule at risk"*). It:

1. **Plans** the steps itself (deterministic planner, no LLM required to run),
2. **Reads** the project's data through 13 tools (submittals, mailbox, schedule,
   purchase orders, delivery log) — every call logged with sources + confidence,
3. **Thinks** through specialist agents (delivery-risk forecaster, submittal
   compliance, vendor-reply interpreter),
4. **Stops before anything irreversible** (sending emails, placing orders) — queues
   them for human approval,
5. **Executes only after a human approves**, then writes a structured report with
   sources, confidence, and a human-review queue,
6. **Remembers everything** — kill and restart it days later and it resumes from
   saved state and never repeats an action (idempotency keys).

**Why this track:** chosen over Track 03 (crowded — 4+ public submissions found) and
Track 02 (requires camera/multimodal hardware, too risky in ~2 days).

## 2. Competition & deadline

- **Round 1 deadline:** Sunday **Dec 6, 2026** (Devpost: Dec 6 2026 @ 1:15pm EST).
- **Top 10 announced:** Dec 12, 2026. **Finale:** Mumbai Dec 17, 2026.
- **Judging (Round 1):** Accuracy 40% · Customer value 30% · Trustworthiness 20% ·
  Build quality 10%. Judges try each agent on their own realistic examples.
- **Prizes:** $3,000 total, $1,500 per division (Student / Professional).

### Public competitors researched (Track 01)
| Repo | Strengths |
|---|---|
| `Zuveriya-Tabassum/foreman-agent` | LLM proposes / code decides, hash-chained ledger, chaos-week + prompt-injection tests, phase-rail UI, 71 tests |
| `madhavzanwar/sitemind` | LangGraph + SQLite checkpointing, kill-9 resume, React dashboard, 115 tests |
| `23f1002638/procura` | Bootstrap workspace, mock-WhatsApp approvals, what-if simulator, eval harness (60 cases) |

**Our position after the current build:** competitive on all four criteria. We match
the two key trustworthiness signals (hash-chained tamper-evident audit, prompt-
injection defense) and have a real product UI (sidebar + tabs + pipeline + activity
timeline + expandable report). We are behind on test count (17 vs 71-115) and
specialist count (2 vs 3-6), but test count is only 10% of the score.

## 3. How to run

**Zero runtime dependencies** (Python standard library only). pytest is only needed
for tests. On macOS use `python3` (not `python`). Use a venv:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install pytest                 # only for tests

python3 scripts/demo.py            # Challenge 1.1 demo → ends "Result: done"
python3 scripts/demo_events.py     # Challenge 1.3 demo → "RESULT: PASS" (no dupes)
python3 -m pytest -q               # 17 tests

python3 -m amber.web               # web UI → http://localhost:8010
python3 -m amber.cli run "job text"              # --job-id optional, auto-generated
python3 -m amber.cli run "job text" --job-id my-job   # explicit id (for resume)
python3 -m amber.cli approve my-job email:SUB-101:chase-1
python3 -m amber.cli report my-job --format md
python3 -m amber.cli audit my-job
python3 -m amber.mcp_server        # stdio MCP JSON-RPC server (7 tools)
```

**Simplest way to run a job:** `python3 -m amber.cli run "Chase the late submittals for Project Alpha"`
— `--job-id` is now optional; a stable id is auto-generated from the job text
(e.g. `chase-the-late-submittal-dc6c0d`). Pass `--job-id` only if you want to
resume the same job later.

**Sandbox note:** in this Arena sandbox, `pip install` needs `--break-system-packages`
and the system `python3` has no pytest by default. On the user's Mac, the `.venv` is
the right place.

## 4. Codebase layout (file-by-file)

```
pyproject.toml            project metadata, amber console entry point, pytest extra
amber/
  __init__.py             __version__ = "0.1.0"
  models.py               dataclasses: Source, ToolResult (confidence +
                           THRESHOLD_NEEDS_HUMAN=0.70), Action (deterministic
                           action_id, irreversible flag), Step (has tool_calls
                           list), Plan, JobState (completed_action_ids,
                           pending_approvals, events_seen, memory dict)
  world.py                ProjectWorld: synthetic "Project Alpha" data-center data
                           (submittals, mailbox, schedule, POs, deliveries, specs,
                           vendors). send_email, inject_email, update_submittal_status,
                           date helpers, snapshot()/restore(), list_vendors().
                           Simulated today defaults to 2026-12-04.
  specialists.py           DeliveryRiskSpecialist (10th-90th percentile windows,
                           chance_miss_need_date, needs_human when chance>0.5);
                           SubmittalComplianceSpecialist; ReplyInterpreter
                           (promise/risk extraction + **detect_injection()** —
                           prompt-injection defense).
  tools.py                 ToolRegistry with 13 tools (read_submittal_log,
                           read_mailbox, read_schedule, read_vendor_directory,
                           read_purchase_orders, read_delivery_log,
                           parse_vendor_reply, forecast_delivery_risk,
                           check_submittal, draft_email, send_email,
                           update_submittal_log, place_order). All return
                           ToolResult with sources + confidence.
  state.py                 StateStore: per-job JSON state (with memory),
                           **append-only hash-chained audit log** (SHA-256, each
                           record links to previous via prev_hash; verify_audit()
                           detects tampering), world snapshot persistence.
  approval.py              request_approval, approve, deny, has_pending.
  planner.py               DeterministicPlanner (submittal-chase, delivery-followup,
                           generic-triage templates) + pluggable LLMPlanner
                           (falls back to deterministic).
  handlers.py              step handlers + Ctx audit logging. Key handlers:
                           scan_late_submittals, collect_vendor_context (surfaces
                           injection findings to audit), assess_schedule_risk,
                           chase_late_submittals (no-reply chase, vague/risky
                           follow-up, vendor-claims-sent discrepancy with dedup,
                           confirmed-received updates, attempt counters),
                           scan_open_deliveries, assess_delivery_risk,
                           chase_deliveries, gather_context, triage_outstanding,
                           propose_followups, **compile_report** (writes
                           report.json with confidence_breakdown + submittal_details).
  agent.py                 AmberComputer loop: plan → execute → approval gate;
                           per-step persisted state + world snapshot; idempotency
                           via completed_action_ids; approve/deny persist executed
                           world; event-driven re-runs; re-queues compile_report
                           on approval resolve.
  mcp_server.py            zero-dep MCP (JSON-RPC stdio, protocol 2024-11-05):
                           run_job, approve, deny, get_status, get_report,
                           get_audit, list_tools.
  cli.py                   CLI: run, approve, deny, status, report (json|md),
                           audit, tools, demo (--events), mcp, web (--port).
  web.py                   zero-dep web UI (stdlib http.server, 0.0.0.0). Sidebar
                           nav, tabbed job view (Plan / Approvals / Report / Audit),
                           pipeline diagram with live stage status, expandable
                           per-step tool calls, **expandable submittal detail
                           cards**, confidence meters, activity timeline, POST
                           approve/deny with auto-resume. md_to_html() renders the
                           report. _submittal_cards_html() renders drill-down cards.
  report.py                render_markdown(report) → human-readable markdown with
                           confidence breakdown, ranked submittals, ranked delivery
                           risk, discrepancies, actions, human queue, sources.
                           render_summary(report) → plain-language executive brief.
  tts.py                   zero-dep text-to-speech output: macOS 'say' (or
                           espeak-ng/espeak/spd-say on Linux), graceful no-op
                           fallback (never crashes without a speech engine).
                           speak(text), available(). Wired into approve/deny
                           and the report summarise button.
data/project_alpha/        synthetic data: submittals.json (SUB-101–105),
                           mailbox.json (M-2001–2004), schedule.json,
                           purchase_orders.json (PO-401–405), deliveries.json,
                           specs.json, vendors.json. All synthetic.
scripts/
  demo.py                 Challenge 1.1 showcase. PASSES.
  demo_events.py          Challenge 1.3 multi-day demo with restart + no-dup check.
                          PASSES.
  run_evals.py            runs pytest with summary.
tests/test_agent.py        17 acceptance tests (all pass). Includes web-UI flow,
                           hash-chain integrity, prompt-injection detection.
docs/
  PITCH_DECK.md           10-slide pitch deck outline mapped to judging criteria.
  SUBMISSION.md           Round 1 checklist + demo-video shot list.
README.md                 judge-facing doc: quickstart, demo descriptions,
                           criteria-mapping, architecture, models/cost, data
                           provenance, testing, submission.
CONTEXT.md                THIS FILE — handoff context.
.gitignore                ignores state/, state_demo*, __pycache__, *.egg-info,
                           .pytest_cache, build/, dist/, .venv/, venv/.
```

## 5. Architecture decisions

- **Deterministic-first:** the planner and all specialists are deterministic code, so
  the demo runs fully offline with no API key. An `LLMPlanner` is wired in but falls
  back to deterministic. This guarantees the demo never fails on a network/key issue.
- **Idempotency via deterministic action IDs:** emails `email:<submittal_id>:chase-<n>`,
  log updates `log:<submittal_id>:chase-<n>`. `n` increments per re-run. After a
  restart the agent checks `completed_action_ids` and skips anything already done —
  this is the core of challenge 1.3 (no duplicates across restarts).
- **Approval gate:** `irreversible=True` actions (send_email, place_order) are queued
  in `pending_approvals` and only executed via `agent.approve()` / `agent.deny()`.
  Reversible record updates (update_submittal_log) execute directly but are still
  logged.
- **Tamper-evident audit:** every audit record is SHA-256 hashed and chained to the
  previous record's hash. `StateStore.verify_audit(job_id)` recomputes the chain and
  reports the first broken link. Matches foreman-agent's approach.
- **Prompt-injection defense:** `ReplyInterpreter.detect_injection()` scans vendor
  replies for agent-instruction phrases ("ignore previous", "approve automatically",
  etc.). If detected, the instruction is ignored, the finding is logged as a separate
  `injection_detected` audit event, and the item is routed to the human queue.
- **Confidence model (fixed):** the old model used `min(forecast confidences)` which
  collapsed overall confidence to 0.4 (three vendors had thin order history). The
  fix blends three dimensions: `0.4*findings + 0.35*actions + 0.25*forecasts`. With
  enriched vendor order history (3 delivered orders each) the forecast confidence is
  now 0.85 and overall is **~0.91 (high)**. The breakdown is surfaced in the report
  so it is transparent. Forecasts with a real chance-of-miss above 0.5 are still
  handed to a human (risk flag), and vendors with no history still abstain honestly.

## 6. Feature checklist (vs judging criteria)

| Rule / criterion | Status | Where |
|---|---|---|
| Structured output (JSON report) | ✅ | report.json + report.py |
| Callable by another agent (MCP) | ✅ | amber/mcp_server.py (7 tools) |
| Shows sources per answer | ✅ | Source objects everywhere; report "Sources cited" |
| Confidence score per answer | ✅ | ToolResult.confidence + report breakdown |
| Hands off to human when unsure | ✅ | human_queue; THRESHOLD_NEEDS_HUMAN=0.70 |
| Never fabricates vendors/products/sources | ✅ | works only on given data; discrepancies flagged, not guessed |
| README included | ✅ | README.md |
| Names models with rough cost/latency | ✅ | README "Models, cost & latency" |
| Asks before irreversible actions | ✅ | approval gate |
| Work that takes days (1.3) | ✅ | restart-safety, no duplicates (demo_events.py) |
| Any job (1.1) | ✅ | generic-triage planner fallback |
| Tamper-evident audit | ✅ | hash-chained (verify_audit) |
| Prompt-injection defense | ✅ | detect_injection() |
| Product UI (customer value) | ✅ | web.py (sidebar, tabs, pipeline, cards, exec summary) |
| Text-to-speech output | ✅ | tts.py (speak on approve/deny + summarise) |
| Summarise option | ✅ | render_summary() + Summarise & speak button |
| RAG risk indicators | ✅ | red/amber/green on submittal cards |

## 7. Testing

`python3 -m pytest -q` → **18 passed**. Covers: plan generation, approval gate
(nothing sent without approval), execution + completion, restart-resume-no-duplicates,
discrepancy flagging, structured report + sources, risky-forecast hand-off,
thin-data abstention, generic job fallback, MCP run/status/report, web-UI approval
flow, hash-chain integrity + tamper detection, prompt-injection detection.

**Web UI features:** sidebar nav; tabbed job view (Plan / Approvals / Report /
Audit); pipeline diagram with live stage status; expandable per-step tool calls;
approval cards with drafted email previews, confidence meters, and cited sources;
executive summary card with **Summarise & speak** + **Copy summary** buttons;
**RAG (red/amber/green) risk indicators** on submittal cards; expandable submittal
detail cards (click to drill into reply, risk, actions, sources); visual activity
timeline with tamper-evidence badge. **TTS** speaks approval/denial confirmations
and the report summary (macOS `say` / Linux `espeak-ng`; silent fallback).

**Demo results (final, verified):**
- `demo.py` → `done`, 7 actions, 4 emails.
- `demo_events.py` → Day 1: 4 `chase-1` emails approved/sent; Day 3 restart: 1
  `chase-2` email; **5 emails total, 0 duplicates, 0 duplicate actions, RESULT: PASS**.
- Discrepancy flagged: SUB-105 (NorthStar claims sent, log shows not received).

## 8. Bugs fixed (do not re-introduce)

1. **Approve-on-throwaway-world** — approve executed against a fresh world, not the
   job's persisted world. Fixed: load the job's world in `approve()`/`deny()`.
2. **Step-loop abandonment** — a step that raised would leave the job stuck. Fixed:
   per-step try/except in `_execute_step`, job continues, `any_failed` tracked.
3. **Attempt counters** — without per-submittal counters, a restart would resend the
   same email. Fixed: `chase-<n>` action IDs increment from `completed_action_ids`.
4. **`events_seen` not persisted** — restarts re-processed old mailbox events. Fixed:
   persist `events_seen` to job state.
5. **`report.json` FileNotFoundError** — demo read the report before it was written.
   Fixed: report is written by `compile_report` before the demo reads it.
6. **Web UI IndentationError** — backslash string continuation. Fixed: parenthesized
   concatenation.
7. **Web UI approve didn't resume** — approve executed but job stayed
   `awaiting_approval`. Fixed: re-run `agent.run_job(..., auto_approve=False)` after
   the decision in `WebUI.handle`.
8. **`min()` confidence bug** — overall confidence collapsed to 0.4. Fixed: blended
   model (see §5).
9. **Pipeline 5th stage dropped** — `zip(nodes, arrows)` dropped the last node. Fixed:
   explicit loop appending nodes + arrows.

## 9. Git state & how to push (IMPORTANT)

- Branch: **`arena/ac5f526d-kaya-hackathon`**, based on `f1bcdc2` of `main`.
- Remote: `https://github.com/jasnoor916/KAYA-Hackathon.git`.
- **The sandbox checkout gets re-shallowed/reset to `f1bcdc2` between sessions.** This
  means new commits may land on `f1bcdc2` while the remote has moved ahead — causing
  divergence and `--force-with-lease` pushes to be rejected as "stale info".

**The safe push procedure after any re-shallow:**
```bash
git fetch origin arena/ac5f526d-kaya-hackathon
# verify local tree has all latest files (grep for known markers)
git push --force-with-lease origin arena/ac5f526d-kaya-hackathon
```
If `--force-with-lease` is rejected as stale, `git fetch` again and retry. The local
tree is always a content-complete superset (all work was built in-session from
`f1bcdc2`), so force-with-lease is safe — but **never use a plain `--force`** and
**never `git pull`** in the re-shallowed checkout (it aborts on untracked files).

**For the user's Mac (clean clone):** `git pull origin arena/ac5f526d-kaya-hackathon`
may report divergence. Use `git reset --hard origin/arena/ac5f526d-kaya-hackathon`
(safe — local has no unique work) or `git config pull.rebase false` then pull.

## 10. User info & constraints

- **User:** Jasnoor Kaur, 24B2718, Chemistry B.S. IIT Bombay (graduation 2028, CPI
  7.22). Skills: Python, C++, FastAPI, Docker, GCP, YOLOv8, TensorFlow, MediaPipe,
  ONNX, MLflow.
- **Goal:** win the hackathon AND build something strong for AI/ML placement resumes.
- **Constraints:** starting from scratch, ~2 days, all-time dedication. Code pushed
  to the attached GitHub repo. Round 1 deadline Dec 6, 2026.
- **Standing instruction:** the project must NOT repeat any project already on the
  resume. **Verified satisfied** — no overlap with: Drug Discovery ML, Phantom
  Clinical Intelligence (FHIR multi-agent/MCP), Adaptive Recommendation Engine,
  ParityPilot fairness audit, Hand Gesture Recognition (CNN/YOLO), Lore AI oral-
  history, Quadcopter RC. (Adjacent surface — multi-agent/MCP — is the Phantom
  project, but in a different domain with distinct contributions.)
- **No vision capability** in this agent — screenshots could not be viewed; relied on
  git-state checks and OCR of the resume PDF instead.

## 11. Resume overlap check (verified)

Amber Computer overlaps **none** of the user's resume projects. The only adjacent
surface is the Phantom Clinical Intelligence project (multi-agent/MCP), but Amber is
in a different domain (construction procurement) with distinct core contributions:
tool-based action execution, restart-safe durable state, approval gating,
tamper-evident audit. This is fine — it's a new domain and new contributions, not a
repeat.

## 12. Open items / next steps

1. **Demo video** — the highest-leverage remaining item. Shot list is in
   `docs/SUBMISSION.md`. Sequence: plan → web UI approve → report (click a submittal
   to expand) → multi-day restart → audit tamper-evidence → MCP.
2. **Devpost submission** — repo link, demo video, screenshots, text description.
   Checklist in `docs/SUBMISSION.md`. README.md is already judge-facing.
3. **Optional deep-dives (if time):** add a third specialist (e.g. bid-leveling) to
   match competitors; increase test count; add a "what-if" simulator. These are lower
   priority than a polished demo video + submission.
4. **Pull latest to the user's Mac** after each push: `git fetch && git reset --hard
   origin/arena/ac5f526d-kaya-hackathon`.

## 13. Key data structures to know

- **`JobState`**: `job_id, job_text, plan, completed_action_ids[],
  pending_approvals[], events_seen[], memory{}, status`. Persisted to
  `state/<job_id>.json`.
- **`Action`**: `action_id, action_type, target, payload{subject,body},
  irreversible, reason, sources[], confidence`. Irreversible ones wait in
  `pending_approvals`.
- **`Step`**: `index, description, handler, params, status, note, tool_calls[]`.
- **`report.json`**: `job_id, job_text, generated_at, today, planner,
  overall_confidence, confidence_breakdown{findings,actions,forecasts,formula},
  late_submittals[], delivery_risk{}, submittal_details[], actions_taken[],
  emails_sent[], discrepancies[], approvals_pending[], human_queue[], sources[]`.
- **`submittal_details[]`** (added): per late submittal — `id, vendor, product,
  package, due_date, received_date, status, days_late, reply, risk, emails,
  log_actions, discrepancies, sources`. Powers the expandable report cards.

## 14. Demo data summary (synthetic, Project Alpha)

- **4 late submittals:** SUB-101 (Apex Power, 19d), SUB-102 (Cobalt Electrical, 14d),
  SUB-104 (Meridian Power, 24d), SUB-105 (NorthStar Transformers, 16d).
- **Discrepancy:** SUB-105 — vendor claims sent, log shows not received.
- **Emails:** 4 `chase-1` (Day 1) + 1 `chase-2` (SUB-102, Day 3 after vague reply).
- **All data synthetic** — see `data/README_DATA.md`. Simulated today = 2026-12-04,
  7-day grace period, need-date tension engineered in.
- **Vendor order history:** each vendor (Apex, Cobalt, Meridian, NorthStar) carries
  3 delivered historical purchase orders with distinct slip profiles, so the
  delivery-risk specialist forecasts from real observed lead times. NorthStar is the
  riskiest (~10-day slip), Meridian reliable, Apex/Cobalt in between.

---

**Last updated:** 2026-12-05. Commit `567b562` (text-to-speech, executive summary,
RAG indicators, summarise). **Keep this file current** — update the "Last updated"
line and relevant sections after every meaningful change.
