# Round 1 submission checklist

Deadline: **Sunday, December 6, 2026** (Devpost, 1:15 pm EST).

## Required submissions

- [ ] **Track & challenge:** Track 01 — Amber General Intelligence (AGI),
      challenges **1.1 (any job, end to end)** + **1.3 (work that takes days,
      not minutes)**.
- [ ] **Division:** Students.
- [ ] **Code repository link:** this repository (`README.md` explains setup and
      how to run the agent).
- [ ] **Demo video (≤ 5 min):** record `python scripts/demo.py` (challenge 1.1)
      and `python scripts/demo_events.py` (challenge 1.3, including the restart
      and the "no duplicates" check). Terminal recordings are fine and look
      authentic. Open the web UI (`python -m amber.web`) and click Approve on
      an email to show the human-in-the-loop product surface.
- [ ] **Pitch deck (8–10 slides):** see `docs/PITCH_DECK.md`.
- [ ] **Team:** names and affiliations (college) of all members — 2–4 members
      required; no solo entries.

## Before you submit — run these

```bash
python -m pytest -q          # all acceptance checks pass
python scripts/demo.py       # 1.1 demo runs clean
python scripts/demo_events.py  # 1.3 demo: PASS, no duplicates
```

## What to highlight to judges

1. **It takes actions, not just answers** — real tool calls, every step logged
   (`python -m amber.cli audit <job>`).
2. **It asks before anything irreversible** — the approval gate is enforced in
   code and tested.
3. **It survives a restart** — durable state + idempotent action ids; the 1.3
   demo proves zero duplicates.
4. **It's callable by Amber** — MCP server, structured JSON in/out.
5. **Every answer has a source and a confidence score** — and low confidence
   goes to a human, never a guess.
6. **Nothing is invented** — synthetic, documented data; discrepancies are
   flagged rather than papered over.

## Round 2 ideas (if shortlisted)

- LLM-backed reply interpretation and submittal compliance (same contract).
- Real connector adapters (Procore / P6 / mailbox) behind the tool interface.
- A small web UI for the human approval queue and the report.
- More job templates (bid follow-up, delivery expediting, RFI chasing).
