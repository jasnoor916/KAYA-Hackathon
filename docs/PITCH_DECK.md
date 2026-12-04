# Pitch deck outline (8–10 slides)

**Amber Computer — a general-purpose agent for construction procurement**
*Kaya AI Grand Challenge, Track 01 (AGI)*

---

**Slide 1 — Title**
Amber Computer: the agent you hand any construction job.
Track 01: AGI · Challenge 1.1 + 1.3 · Students division.

**Slide 2 — The problem**
Procurement on a data-center build is a long chain of small actions across email,
spreadsheets and project software. One missed submittal or late switchgear costs
weeks and millions. Today, a person does every step by hand — and most agents
forget everything when the chat ends.

**Slide 3 — What we built**
Amber Computer: give it a job in plain English — "Chase every submittal more
than a week late, update the log as vendors reply, and tell me which ones put
the schedule at risk." It plans, pulls context, acts through real tools, asks
before anything irreversible, and keeps its own record.

**Slide 4 — How it works (architecture)**
Planner → agent loop → tools → approval gate → durable state.
Deterministic core (auditable, free, offline) + pluggable LLM planner.
Calls on specialist agents (delivery-risk forecasting, submittal compliance).
*Not another orchestration middleware — the contribution is the durable, restart-safe, approval-gated long-horizon execution loop itself.*

**Slide 5 — Demo: any job, end to end (1.1)**
Screenshot/terminal of `python scripts/demo.py`: the 5-step plan, 4 late
submittals found, 4 approval-gated emails, structured report with sources.
Then the web UI (`python -m amber.web`): approve each email with one click,
watch the job complete, read the report.

**Slide 6 — Demo: work that takes days (1.3)**
The multi-day story: Day 1 asks for approval; Day 3 replies arrive while the
agent is stopped; a restarted process picks up, adapts, and sends exactly one
follow-up — with a restart-safety check: zero duplicates.

**Slide 7 — Why Amber can rely on it**
Structured JSON output · MCP-callable · every finding cites its source ·
confidence on every answer · low confidence hands off to a human · nothing is
invented — discrepancies are flagged, not guessed.

**Slide 8 — Judgment, not automation**
The agent doesn't guess: vague vendor promises get firm-date follow-ups,
vendor claims that contradict the log are flagged for a person, and
forecasts are honest 10th–90th percentile windows from the vendor's own order
history — with a confidence score and a human queue.

**Slide 9 — Results & numbers**
14 acceptance checks pass · 0 duplicate actions across a restart · 100% of
forecast findings carry source citations · $0 model cost in the offline demo ·
~$0.005–0.02 per job with a small LLM planner.

**Slide 10 — What's next**
Real connectors (Procore, P6, mailboxes), LLM-backed specialists behind the same
contract, event-driven long-horizon runs — the same agent, deeper, ready for
Amber to call in production.
