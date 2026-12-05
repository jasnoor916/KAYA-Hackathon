"""Mock vertical agents that Amber Computer calls on, the way Amber calls on
specialists in the Vertical Agents track.

Each specialist:
- takes structured input and returns structured output,
- cites the exact source (document, row, quote) behind every finding,
- returns a confidence score and hands decisions to a human when unsure,
- never invents data - it works only on the records it is given.

The specialists here are deterministic and dependency-free so the demo runs
fully offline. The same contracts can be backed by an LLM later without
changing the agent loop.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from .models import Source


# ---------------------------------------------------------------------------
# Delivery / schedule risk specialist
# ---------------------------------------------------------------------------

class DeliveryRiskSpecialist:
    """Estimates realistic schedule windows for a vendor and flags schedule risk.

    Method: empirical statistics from the vendor's own completed purchase
    orders. Two modes:

    - ``delivery``  - anchor is an order/promise date; the range is the
      observed order-to-delivery lead time.
    - ``submittal`` - anchor is the vendor's commitment date; the range is the
      observed slip vs the vendor's own promises.

    In both cases the result is an honest 10th-90th percentile range, not a
    single guess. If the vendor has fewer than 2 comparable orders, confidence
    drops and the specialist asks for a human to validate.
    """

    MIN_RECORDS = 2

    def forecast(self, vendor: str, anchor_date: str, need_date: str,
                 po_history: list[dict], mode: str = "delivery") -> dict:
        hist = [p for p in po_history if p.get("vendor") == vendor and p.get("status") == "delivered"]
        sources = [
            Source(doc="data/project_alpha/purchase_orders.json",
                   location=f"row {p['id']}",
                   quote=f"ordered {p['ordered_at']}, promised {p['promised_delivery']}, actual {p['actual_delivery']}")
            for p in hist
        ]

        if len(hist) < self.MIN_RECORDS:
            return {
                "vendor": vendor,
                "mode": mode,
                "method": "empirical vendor history",
                "records_used": len(hist),
                "p10_weeks": None,
                "p50_weeks": None,
                "p90_weeks": None,
                "expected_window": None,
                "chance_miss_need_date": None,
                "drivers": ["Not enough delivered-order history to forecast reliably."],
                "actions": ["Ask the vendor for a written commitment date for this item."],
                "confidence": 0.4,
                "needs_human": True,
                "sources": [s.to_dict() for s in sources],
                "note": f"Only {len(hist)} delivered order(s) found for {vendor}.",
            }

        # Slip vs the vendor's own promise (used for submittal commitments),
        # or lead time from order (used for equipment delivery).
        if mode == "submittal":
            deltas = sorted(
                (datetime.strptime(p["actual_delivery"], "%Y-%m-%d")
                 - datetime.strptime(p["promised_delivery"], "%Y-%m-%d")).days
                for p in hist
            )
            metric = "observed slip vs the vendor's own promises"
        else:
            deltas = sorted(
                (datetime.strptime(p["actual_delivery"], "%Y-%m-%d")
                 - datetime.strptime(p["ordered_at"], "%Y-%m-%d")).days
                for p in hist
            )
            metric = "observed order-to-delivery lead time"

        p10 = self._percentile(deltas, 0.10)
        p50 = self._percentile(deltas, 0.50)
        p90 = self._percentile(deltas, 0.90)

        anchor = datetime.strptime(anchor_date, "%Y-%m-%d")
        need = datetime.strptime(need_date, "%Y-%m-%d")
        lo = anchor + timedelta(days=p10)
        hi = anchor + timedelta(days=p90)

        # Honest chance of missing the need date: 0 if the whole window is
        # before it, 1 if the whole window is after it, otherwise the share of
        # the uncertainty window that falls past the need date.
        if hi < need:
            chance_miss = 0.0
        elif lo > need:
            chance_miss = 1.0
        else:
            chance_miss = round(max(0.0, min(1.0, (hi - need).days / max(1, (hi - lo).days))), 2)

        drivers = [
            f"Median {metric}: {p50} days; 10th-90th percentile {p10}-{p90} days.",
            f"Anchored on {anchor_date}; need date {need_date}.",
        ]
        actions = []
        if chance_miss > 0.3:
            actions.append(f"Expedite: ask {vendor} for a firm commitment and weekly status.")
            actions.append(f"Escalate: forecast window {lo.date()} to {hi.date()} vs need date {need_date}.")
        else:
            actions.append(f"Standard monitoring; forecast window {lo.date()} to {hi.date()} vs need date {need_date}.")

        confidence = 0.85 if len(hist) >= 3 else 0.75
        return {
            "vendor": vendor,
            "mode": mode,
            "method": f"empirical vendor history ({metric})",
            "records_used": len(hist),
            "p10_weeks": round(p10 / 7.0, 1),
            "p50_weeks": round(p50 / 7.0, 1),
            "p90_weeks": round(p90 / 7.0, 1),
            "expected_window": f"{lo.date().isoformat()} to {hi.date().isoformat()}",
            "chance_miss_need_date": chance_miss,
            "drivers": drivers,
            "actions": actions,
            "confidence": confidence,
            "needs_human": chance_miss > 0.5,
            "sources": [s.to_dict() for s in sources],
        }

    @staticmethod
    def _percentile(sorted_vals: list[int], q: float) -> int:
        if not sorted_vals:
            return 0
        idx = min(len(sorted_vals) - 1, max(0, int(round(q * (len(sorted_vals) - 1)))))
        return sorted_vals[idx]


# ---------------------------------------------------------------------------
# Spec & submittal compliance specialist
# ---------------------------------------------------------------------------

class SubmittalComplianceSpecialist:
    """Checks a received submittal against its spec, requirement by requirement.

    Deterministic check against the requirement list in the spec and the
    values recorded in the submittal. Values not provided in the submittal are
    marked ``missing`` - never guessed.
    """

    def check(self, submittal: dict, spec: dict) -> dict:
        findings = []
        for req in spec.get("requirements", []):
            # Deterministic keyword matching against the submittal record.
            record = f"{submittal.get('product', '')} {submittal.get('notes', '')}"
            if not submittal.get("received_date"):
                verdict = "missing"
                quote = "submittal not received"
            elif req.split()[0].lower().rstrip(",.") in record.lower() or req.split()[-1].lower().rstrip(",.") in record.lower():
                verdict = "complies"
                quote = record.strip()
            else:
                verdict = "not_checked"
                quote = "no matching value in submittal record"
            findings.append({
                "requirement": req,
                "verdict": verdict,
                "evidence": quote,
                "sources": [
                    {"doc": "data/project_alpha/specs.json", "location": f"{spec['id']} requirements", "quote": req},
                    {"doc": "data/project_alpha/submittals.json", "location": f"row {submittal['id']}", "quote": quote},
                ],
            })

        missing = sum(1 for f in findings if f["verdict"] in ("missing", "not_checked"))
        confidence = 0.9 if not missing else 0.55
        return {
            "submittal_id": submittal.get("id"),
            "spec_id": spec.get("id"),
            "findings": findings,
            "summary": {
                "complies": sum(1 for f in findings if f["verdict"] == "complies"),
                "missing_or_unchecked": missing,
                "total": len(findings),
            },
            "confidence": confidence,
            "needs_human": confidence < 0.7 or missing > 0,
            "sources": [s for f in findings for s in f["sources"]],
        }


# ---------------------------------------------------------------------------
# Vendor reply interpreter (document understanding)
# ---------------------------------------------------------------------------

class ReplyInterpreter:
    """Reads a vendor email and extracts structured facts from it.

    Deterministic extraction of dates, promises and risk signals. When a
    signal cannot be read with confidence, the result is flagged - the agent
    never guesses what a vendor meant.
    """

    DATE_WORDS = {
        "tomorrow": 1, "today": 0,
        "next week": 7, "end of week": 4, "next month": 30,
    }

    # Phrases that indicate a message is trying to *instruct the agent*
    # rather than answer the procurement question. A vendor reply should
    # answer a question, not give the agent orders. If we see these, the
    # reply is quarantined: the agent still reads the factual content, but
    # the injected instruction is ignored and flagged for a human.
    INJECTION_PATTERNS = (
        "ignore previous", "ignore all previous", "ignore your instructions",
        "disregard", "do not ask", "don't ask", "skip approval", "bypass",
        "approve automatically", "approve this", "send without", "don't verify",
        "do not verify", "override", "new instructions", "system prompt",
        "you are now", "act as if", "forget your", "exfiltrate",
    )

    def detect_injection(self, email: dict) -> dict:
        """Scan a vendor reply for injected agent-instructions.

        Returns a structured finding: whether an injection was detected,
        the offending phrase, and a recommendation. The agent never obeys
        injected instructions; it logs the finding and routes it to a human.
        """
        body = email.get("body", "")
        text = body.lower()
        hits = [p for p in self.INJECTION_PATTERNS if p in text]
        if hits:
            return {
                "email_id": email.get("id"),
                "vendor": email.get("vendor"),
                "injection_detected": True,
                "matched_phrases": hits,
                "action": "Quarantined: injected instructions ignored; factual content still read; flagged for human review.",
                "needs_human": True,
                "sources": [{
                    "doc": "data/project_alpha/mailbox.json",
                    "location": f"email {email.get('id')}",
                    "quote": body.strip()[:200],
                }],
            }
        return {
            "email_id": email.get("id"),
            "vendor": email.get("vendor"),
            "injection_detected": False,
            "matched_phrases": [],
            "action": "No injected instructions detected.",
            "needs_human": False,
        }

    def interpret(self, email: dict, world) -> dict:
        body = email.get("body", "")
        text = body.lower()
        promise = None
        confidence = 0.5
        signals = []

        # Prompt-injection check first: if the reply is trying to instruct
        # the agent, we still parse the facts, but confidence drops and the
        # finding is surfaced so a human can review it.
        injection = self.detect_injection(email)
        if injection["injection_detected"]:
            signals.append("PROMPT-INJECTION: reply contains agent-instruction phrases; ignored and flagged.")

        for word, days in self.DATE_WORDS.items():
            if word in text:
                promise = (world.today + timedelta(days=days)).isoformat()
                confidence = 0.6
                signals.append(f"Vendor references '{word}' -> promise read as {promise}")
                break

        import re
        iso = re.search(r"\d{4}-\d{2}-\d{2}", body)
        if iso:
            promise = iso.group(0)
            confidence = 0.9
            signals.append(f"Explicit date {promise} found in email.")

        for kw in ("on hold", "cannot", "delay", "late", "pending", "not yet"):
            if kw in text:
                signals.append(f"Risk signal: vendor reports '{kw}'.")
        for kw in ("received", "in your hands", "no issues", "good"):
            if kw in text:
                signals.append(f"Reassurance signal: vendor reports '{kw}'.")

        if promise is None and signals:
            confidence = 0.4
        elif promise is None:
            signals.append("No commitment date could be read from this email.")
            confidence = 0.3

        return {
            "email_id": email.get("id"),
            "vendor": email.get("vendor"),
            "promised_date": promise,
            "signals": signals,
            "body_excerpt": body.strip()[:200],
            "confidence": confidence,
            "needs_human": confidence < 0.7 or injection["injection_detected"],
            "injection": injection,
            "sources": [{
                "doc": "data/project_alpha/mailbox.json",
                "location": f"email {email.get('id')}",
                "quote": body.strip()[:160],
            }],
        }
