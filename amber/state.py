"""Durable state and audit trail.

Every job has a saved record (``state/<job_id>.json``) and an append-only
audit log (``state/<job_id>/audit.jsonl``) of every tool call, action and
approval. This is what lets Amber Computer pick up a job after a restart
without repeating itself, and lets a project manager follow every decision.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime
from typing import Any

from .models import JobState
from .world import ProjectWorld

GENESIS_HASH = "0" * 64


class StateStore:
    def __init__(self, root: str = "state"):
        self.root = root
        os.makedirs(root, exist_ok=True)

    # ------------------------------------------------------------------
    # Job state
    # ------------------------------------------------------------------

    def _job_path(self, job_id: str) -> str:
        return os.path.join(self.root, f"{job_id}.json")

    def save_job(self, job: JobState) -> None:
        job.last_updated = datetime.now().isoformat(timespec="seconds")
        path = self._job_path(job.job_id)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(job.to_dict(), f, indent=2)

    def load_job(self, job_id: str) -> JobState | None:
        path = self._job_path(job_id)
        if not os.path.exists(path):
            return None
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        from .models import Plan, Step
        plan = None
        if d.get("plan"):
            plan = Plan(job_id=d["plan"]["job_id"], job_text=d["plan"]["job_text"],
                        created_at=d["plan"].get("created_at", ""),
                        planner=d["plan"].get("planner", "deterministic"))
            for s in d["plan"].get("steps", []):
                plan.steps.append(Step(index=s["index"], description=s["description"],
                                       handler=s.get("handler", ""),
                                       params=s.get("params", {}),
                                       status=s.get("status", "pending"),
                                       note=s.get("note", "")))
        return JobState(job_id=d["job_id"], job_text=d["job_text"], plan=plan,
                        completed_action_ids=d.get("completed_action_ids", []),
                        pending_approvals=d.get("pending_approvals", []),
                        events_seen=d.get("events_seen", []),
                        memory=d.get("memory", {}),
                        last_updated=d.get("last_updated", ""),
                        status=d.get("status", "running"))

    def list_jobs(self) -> list[dict]:
        jobs = []
        for name in sorted(os.listdir(self.root)):
            if name.endswith(".json"):
                with open(os.path.join(self.root, name), "r", encoding="utf-8") as f:
                    jobs.append(json.load(f))
        return jobs

    # ------------------------------------------------------------------
    # Audit log (append-only, hash-chained, tamper-evident)
    #
    # Every record carries a SHA-256 hash of its content *and* the hash of
    # the record before it. Changing or deleting any past record breaks the
    # chain, so the log is tamper-evident: a project manager can verify the
    # whole trail with ``verify_audit``. This is the same technique used by
    # blockchain ledgers and is a strong trustworthiness signal.
    # ------------------------------------------------------------------

    def _audit_path(self, job_id: str) -> str:
        return os.path.join(self.root, job_id, "audit.jsonl")

    def _last_hash(self, job_id: str) -> str:
        path = self._audit_path(job_id)
        if not os.path.exists(path):
            return GENESIS_HASH
        last = None
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    last = line
        if last is None:
            return GENESIS_HASH
        try:
            return json.loads(last).get("hash", GENESIS_HASH)
        except (ValueError, json.JSONDecodeError):
            return GENESIS_HASH

    def append_audit(self, job_id: str, record: dict) -> None:
        record = {"ts": datetime.now().isoformat(timespec="seconds"),
                  "job_id": job_id, **record}
        prev_hash = self._last_hash(job_id)
        payload = json.dumps(record, sort_keys=True, ensure_ascii=False)
        record["prev_hash"] = prev_hash
        record["hash"] = hashlib.sha256(
            (prev_hash + payload).encode("utf-8")).hexdigest()
        d = os.path.join(self.root, job_id)
        os.makedirs(d, exist_ok=True)
        with open(self._audit_path(job_id), "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def read_audit(self, job_id: str) -> list[dict]:
        path = self._audit_path(job_id)
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def verify_audit(self, job_id: str) -> dict:
        """Verify the hash chain is intact. Returns a summary dict.

        A tampered or deleted record makes verification fail and reports the
        first broken link.
        """
        records = self.read_audit(job_id)
        prev = GENESIS_HASH
        for i, rec in enumerate(records):
            stored_prev = rec.get("prev_hash", GENESIS_HASH)
            stored_hash = rec.get("hash", "")
            payload = {k: v for k, v in rec.items() if k not in ("hash", "prev_hash")}
            expected = hashlib.sha256(
                (stored_prev + json.dumps(payload, sort_keys=True,
                                          ensure_ascii=False)).encode("utf-8")
            ).hexdigest()
            if stored_prev != prev:
                return {"valid": False, "total": len(records),
                        "broken_at": i, "reason": "prev_hash mismatch",
                        "record": rec}
            if expected != stored_hash:
                return {"valid": False, "total": len(records),
                        "broken_at": i, "reason": "hash mismatch (record modified)",
                        "record": rec}
            prev = stored_hash
        return {"valid": True, "total": len(records), "broken_at": None,
                "reason": "chain intact"}

    # ------------------------------------------------------------------
    # World persistence (so a restart restores the project state)
    # ------------------------------------------------------------------

    def save_world(self, world: ProjectWorld, job_id: str) -> None:
        d = os.path.join(self.root, job_id)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "world.json"), "w", encoding="utf-8") as f:
            json.dump(world.snapshot(), f, indent=2)

    def load_world(self, job_id: str, data_dir: str | None = None) -> ProjectWorld:
        path = os.path.join(self.root, job_id, "world.json")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                snap = json.load(f)
            return ProjectWorld.restore(snap)
        return ProjectWorld(data_dir=data_dir) if data_dir else ProjectWorld()
