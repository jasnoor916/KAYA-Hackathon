# Data provenance

All data under `data/project_alpha/` is **synthetic sample data created for this
hackathon**. It is not drawn from any real project, client, vendor or document.

## Why

The challenge requires agents that work on new inputs and never invent vendors,
products, model numbers or sources. Amber Computer is built to read a project
world and cite exactly where each fact came from. To demonstrate that honestly
and reproducibly — with no confidential client data and no external API
dependency — we constructed a realistic but entirely fictional data-center
project, **Project Alpha**, modelled on the kinds of procurement records Kaya
AI's Amber works with: submittal logs, vendor correspondence, a schedule with
need dates, purchase orders with quoted and actual delivery dates, and specs.

## What is in the world

| File | Contents |
|---|---|
| `submittals.json` | 5 submittals across 4 vendors (switchgear, generator, UPS, transformers), with due dates, received dates and statuses. Some are outstanding and past due; one is received. |
| `mailbox.json` | 4 vendor emails with different signals: a vague promise ("next week"), a hold ("cannot commit"), a reassurance ("received — we are good"), and a claim that a submittal was sent via the portal. |
| `schedule.json` | 5 milestones with need dates and dependencies (e.g. *Switchgear submittals approved — need 2026-12-15*). |
| `purchase_orders.json` | 5 completed purchase orders with ordered / promised / actual delivery dates — the empirical history the delivery-risk specialist forecasts from. |
| `deliveries.json` | Delivery records with carrier and delay notes. |
| `specs.json` | Spec sections with requirement lists (used by the compliance specialist). |
| `vendors.json` | Vendor directory: contact address per vendor (used to address chase emails). |

## How it was built

- Vendor names, product categories and package naming (`ELEC-SG-01`, etc.)
  follow common data-center electrical-package conventions; **all names are
  fictional**.
- Dates are chosen so the demo scenario is deterministic: the simulated
  "today" is 2026-12-04 (the Round-1 window), the grace period is 7 days, and
  the schedule need dates create real tension (e.g. the UPS submittal need
  date 2026-12-10 falls before the vendor's vague commitment).
- Purchase-order history is engineered so the delivery-risk specialist has
  enough records to produce honest percentile windows for one vendor (Apex,
  two orders) and to correctly fall back to "needs human validation" for
  vendors with a single order — demonstrating the confidence handoff.
- The emails are deliberately messy (vague dates, non-commitments, claims
  that contradict the log) to exercise the agent's interpretation, discrepancy
  detection and human-handoff behaviour.

## Reproducing / extending

The world is plain JSON: to run a new scenario, edit these files (or add new
ones and point `ProjectWorld` at them). No code changes are needed — the agent
reads the world through its tools and cites the exact file and row behind every
finding.
