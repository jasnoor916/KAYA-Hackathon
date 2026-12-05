# Amber Computer — General-Purpose Construction Agent

**Kaya AI Grand Challenge: The Dawn of Superintelligence — Track 01: Amber General Intelligence (AGI)**
Challenges 1.1 (any job, end to end) + 1.3 (work that takes days, not minutes)
Division: **Students**

Amber Computer is a general-purpose agent for construction procurement — *think Devin, but for construction*. Give it a job in plain English, the way you'd hand it to a colleague. It plans the steps, pulls context from the project's mailbox, records and schedule, acts through real tool interfaces, **asks a human before anything that cannot be undone**, logs every action, and keeps a durable record of where the job stands so it can pick up again after a restart without repeating itself.

It is not a chatbot and not a single-task script: the same agent takes on jobs it was never built for (its planner falls back to a generic triage plan), calls on specialist agents (submittal compliance, delivery-risk forecasting), and returns structured output that Amber or any other agent can consume.

**The core contribution is the execution loop, not orchestration middleware.** The hard part of long-horizon agentic work is not wiring up agents — it is keeping a job alive for days: planning work that changes, gating everything irreversible behind a human, recovering from a restart without repeating an action, and leaving an auditable trail. That is what Amber Computer is built around; MCP is the standard interface through which Amber calls it, not the point of the project.

---

## Quickstart

No dependencies beyond Python 3.10+. Everything runs offline on synthetic data.

```bash
# 1. Run the challenge 1.1 demo (submittal chase, end to end)
python scripts/demo.py

# 2. Run the challenge 1.3 demo (multi-day job with a restart)
python scripts/demo_events.py

# 3. Run the acceptance suite
python -m pytest -q

# 4. Use the agent from the command line
python -m amber.cli run "Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk" --job-id my-job
python -m amber.cli approve my-job email:SUB-101:chase-1   # human approves an email
python -m amber.cli report my-job --format md                # structured report
python -m amber.cli audit my-job                             # full action log

# 5. Open the web UI (the human-in-the-loop workspace)
python -m amber.web            # then open http://localhost:8010

# 6. Run the MCP server (Amber can connect to this agent)
python -m amber.mcp_server
```

## The web UI (human-in-the-loop workspace)

`python -m amber.web` opens a small zero-dependency web app where a procurement
manager can do everything without touching the command line: watch jobs run,
see each irreversible action the agent wants to take, **Approve / Deny** it (the
decision is **spoken aloud** via text-to-speech), and read the structured report
and full audit trail. The **Report** tab carries an **Executive summary** with a
**Summarise & speak** button that generates a plain-language brief and reads it
back, and every submittal card is tagged with a **RAG (red/amber/green) risk
indicator** for at-a-glance triage. This is the product face of the agent for
the "would a procurement manager use it tomorrow?" criterion.

Text-to-speech uses the platform's built-in engine — macOS `say` on a Mac,
`espeak-ng`/`espeak`/`spd-say` on Linux — with a graceful silent no-op fallback
when no engine is present, so it never breaks the run.

## Demo scenarios

### Challenge 1.1 — any job, end to end
`python scripts/demo.py`

The agent is given: *"Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk."* It:

1. **Plans** five steps (scan log → read mailbox → forecast risk → chase → report).
2. **Finds 4 submittals** past the 7-day grace period on the synthetic Project Alpha data-center build.
3. **Reads each vendor's latest reply** and interprets it (promises, risk signals).
4. **Forecasts delivery risk** against the schedule milestone for each late submittal, using the vendor's own order history (honest 10th–90th percentile windows, not single guesses).
5. **Drafts approval-gated chase emails** — 4 emails queued for a human; the submittal log is updated.
6. **Compiles a structured report**: actions taken, risk forecasts, discrepancies, sources, and a human review queue.

### Challenge 1.3 — work that takes days, not minutes
`python scripts/demo_events.py`

The same job runs across simulated days:

- **Day 1:** the agent runs and **asks before sending** — 4 emails queued for approval. The human approves; the job completes; 4 emails are sent.
- **Day 3:** vendor replies arrive while the agent is **stopped**. A brand-new process is started against the same job id.
- The restarted agent **detects the new events**, re-runs the affected steps, and adapts: Apex's firm reply needs no email (log updated), Cobalt's still-vague reply gets one follow-up, Meridian's "received" reply updates the log to *received – under review*, and the NorthStar discrepancy is **not re-flagged**.
- **Restart-safety check: no email is ever sent twice, no action is repeated.** ✅

## How it maps to the judging criteria

| Requirement | How Amber Computer satisfies it |
|---|---|
| **Structured output** | Every tool call and the final report are structured JSON (`state/<job>/report.json`), never free text alone. |
| **Callable by another agent (MCP)** | `python -m amber.mcp_server` exposes `run_job`, `approve`, `deny`, `get_status`, `get_report`, `get_audit` over the Model Context Protocol (zero-dependency stdio JSON-RPC). |
| **Shows its sources** | Every finding cites the exact file, row, email or quote it came from (`data/project_alpha/*.json`). No source, no claim. |
| **Confidence + human handoff** | Every tool result and forecast carries a confidence score; anything below 0.70 (or flagged by a specialist) goes to the human review queue instead of being guessed. |
| **Never makes things up** | The agent reads only the project world it is given. Vendors, products, dates and quotes come from the data files; the delivery forecast is computed from the vendor's own order history. It flags discrepancies (e.g. *"vendor claims sent, log shows not received"*) instead of inventing facts. |
| **Easy to run** | `python scripts/demo.py` — no API keys, no model downloads, no network. `pip install -e .` optional. |
| **Names models + cost + latency** | See [Models & cost](#models--cost--latency). The default planner and specialists are deterministic and free; an LLM planner is pluggable. |

Extra Track-01 rules — **all implemented and tested**:

- ✅ **Asks a human before anything that can't be undone** — `send_email` and `place_order` are queued for approval and only execute after `approve` (`tests/test_agent.py::test_irreversible_actions_require_approval`).
- ✅ **Logs every action and every specialist call** — append-only audit trail at `state/<job>/audit.jsonl`.
- ✅ **Keeps its own record so it can pick up after a restart** — durable job state + world snapshot; idempotent action ids mean nothing is repeated (`test_restart_does_not_repeat_actions`, `test_restart_resumes_mid_approval`).

## Architecture

```
plain-English job
      │
      ▼
 ┌───────────┐   plan (deterministic templates + optional LLM planner)
 │ Planner   │────────────────────────────────────────────────┐
 └───────────┘                                              ▼
                                          ┌────────────────────────────┐
                                          │        Agent loop          │
                                          │  step ─► handler ─► tools  │
                                          │  actions ─► approval gate  │
                                          │  state saved after step   │
                                          └───────┬────────────────────┘
                                                  ▼
                              ┌─────────────────────────────────────┐
                              │ Project world (mailbox, submittal   │
                              │ log, schedule, POs, vendor dir)    │
                              └─────────────────────────────────────┘
                                                  ▼
                          structured report + audit log + human queue
```

**Key modules**

| Module | Role |
|---|---|
| `amber/agent.py` | The agent loop: plan → execute → approval gate → persist. Restart-safe. |
| `amber/planner.py` | Deterministic planner (job templates + generic fallback for unseen jobs) and a pluggable LLM planner. |
| `amber/handlers.py` | Executable step recipes: scan, read context, forecast, chase, report. |
| `amber/tools.py` | Real tool interfaces (read/act) with structured results, citations and confidence. |
| `amber/specialists.py` | Mock vertical agents: delivery-risk forecasting, submittal compliance, reply interpretation. |
| `amber/approval.py` | Human approval gate for irreversible actions. |
| `amber/state.py` | Durable job state, audit trail, world snapshots. |
| `amber/report.py` | Structured report rendering (markdown) + executive summary. |
| `amber/tts.py` | Zero-dependency text-to-speech (macOS `say` / Linux `espeak-ng`) for approve/deny + report summary. |
| `amber/web.py` | Zero-dependency web UI (human-in-the-loop workspace). |
| `amber/mcp_server.py` | MCP server (stdio JSON-RPC) so Amber can call this agent. |
| `amber/cli.py` | CLI: run / approve / deny / status / report / audit / demo / mcp. |
| `data/project_alpha/` | Synthetic but realistic data-center project (see `data/README_DATA.md`). |

## Models & cost & latency

**Default (used in the demos and tests):** deterministic planner + rule-based specialists. No model calls, **$0.00 per run**, sub-second. This is deliberate: the demo must run anywhere, offline, with zero setup, and the arithmetic/gates stay reproducible and auditable.

**Optional LLM layer (pluggable, not required):** set `AMBER_LLM_BASE_URL`, `AMBER_LLM_KEY`, `AMBER_LLM_MODEL` to any OpenAI-compatible endpoint (Groq, OpenAI, Ollama, vLLM). The LLM is used **only** for planning (turning a job into the same structured plan) — and can later back the reply-interpretation and compliance specialists. If the call fails or is not configured, the agent falls back to the deterministic planner, so the job never breaks.

Rough cost with a small chat model (e.g. GPT-4o-mini class, ~30k in / 8k out per job): **~$0.005–0.02 per job run**, a few seconds on a paid tier. The deterministic core keeps decisions traceable; the LLM adds natural-language generality.

## Data provenance

All project data is **synthetic sample data created for this hackathon** — no real clients, no real vendors, no real projects. See [`data/README_DATA.md`](data/README_DATA.md) for how it was built and why.

## Testing

```bash
python -m pytest -q        # 18 acceptance checks, no network, no API keys
```

Covers: approval gating, denial, restart idempotency, mid-approval resume, structured output, source citations, confidence handoff, discrepancy flagging, tool contracts, MCP callability, and generic-plan fallback.

## Extending it

- **Real connectors:** swap `ProjectWorld` for adapters over Procore / Primavera P6 / mailboxes (the tool interface stays the same).
- **Real specialists:** replace the deterministic specialists with LLM-backed ones — they share the same structured contract (input → findings → sources → confidence → needs_human).
- **Longer jobs:** the event-driven re-run path (`_mark_steps_rerun`) already handles "new vendor reply arrives days later"; wire it to a real event source.

## Submission

See [`docs/SUBMISSION.md`](docs/SUBMISSION.md) for the round-1 checklist and [`docs/PITCH_DECK.md`](docs/PITCH_DECK.md) for the pitch deck outline.
