"""MCP server exposing Amber Computer to other agents (e.g. Amber).

A zero-dependency implementation of the Model Context Protocol over stdio
(JSON-RPC 2.0, newline-delimited). No third-party packages are required, so
the server runs with a plain `python -m amber.mcp_server`.

Amber can connect to this server and call:
- run_job     - hand the agent a job in plain English and run/resume it
- approve     - a human approves an irreversible action
- deny        - a human denies an irreversible action
- get_status  - where the job stands
- get_report  - the structured report
- get_audit   - the full action log
"""

from __future__ import annotations

import json
import sys

from .agent import AmberComputer
from .tools import ToolRegistry

PROTOCOL_VERSION = "2024-11-05"


def _tool_specs() -> list[dict]:
    specs = [
        {
            "name": "run_job",
            "description": "Run or resume a construction job given in plain English. Returns the job state.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "job_text": {"type": "string", "description": "The job in plain English"},
                    "job_id": {"type": "string", "description": "Stable id for the job (use to resume)"},
                    "auto_approve": {"type": "boolean", "description": "Demo mode: auto-approve irreversible actions"},
                },
                "required": ["job_text", "job_id"],
            },
        },
        {
            "name": "approve",
            "description": "Approve a queued irreversible action for a job (human decision).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "job_id": {"type": "string"},
                    "action_id": {"type": "string"},
                },
                "required": ["job_id", "action_id"],
            },
        },
        {
            "name": "deny",
            "description": "Deny a queued irreversible action for a job (human decision).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "job_id": {"type": "string"},
                    "action_id": {"type": "string"},
                },
                "required": ["job_id", "action_id"],
            },
        },
        {
            "name": "get_status",
            "description": "Get where a job stands: plan progress, completed actions, pending approvals.",
            "inputSchema": {
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
            },
        },
        {
            "name": "get_report",
            "description": "Get the structured report (actions, risks, human queue, sources) for a job.",
            "inputSchema": {
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
            },
        },
        {
            "name": "get_audit",
            "description": "Get the full audit log (tool calls, actions, approvals) for a job.",
            "inputSchema": {
                "type": "object",
                "properties": {"job_id": {"type": "string"}},
                "required": ["job_id"],
            },
        },
        {
            "name": "list_tools",
            "description": "List the low-level construction tools the agent acts through (read tools + specialists).",
            "inputSchema": {"type": "object", "properties": {}},
        },
    ]
    return specs


def _handle_call(name: str, args: dict, agent: AmberComputer) -> dict:
    if name == "run_job":
        state = agent.run_job(args["job_text"], args["job_id"],
                              auto_approve=bool(args.get("auto_approve", False)))
        return {"job_state": state}
    if name == "approve":
        action = agent.approve(args["job_id"], args["action_id"])
        return {"approved": action is not None, "action": action}
    if name == "deny":
        action = agent.deny(args["job_id"], args["action_id"])
        return {"denied": action is not None, "action": action}
    if name == "get_status":
        state = agent.store.load_job(args["job_id"])
        return {"status": state.to_dict() if state else None}
    if name == "get_report":
        import os
        path = os.path.join(agent.store.root, args["job_id"], "report.json")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return {"report": json.load(f)}
        return {"report": None}
    if name == "get_audit":
        return {"audit": agent.store.read_audit(args["job_id"])}
    if name == "list_tools":
        return {"tools": ToolRegistry().describe()}
    raise ValueError(f"Unknown tool: {name}")


def serve(agent: AmberComputer | None = None) -> None:
    agent = agent or AmberComputer()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError:
            continue

        method = request.get("method")
        req_id = request.get("id")
        result, error = None, None

        if method == "initialize":
            result = {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "amber-computer", "version": "0.1.0"},
            }
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            result = {"tools": _tool_specs()}
        elif method == "tools/call":
            params = request.get("params", {})
            try:
                result = {"content": [{"type": "text", "text": json.dumps(
                    _handle_call(params.get("name"), params.get("arguments", {}), agent))}],
                    "isError": False}
            except Exception as exc:
                error = {"code": -32000, "message": f"Tool call failed: {exc}"}
        elif method == "ping":
            result = {}
        else:
            error = {"code": -32601, "message": f"Method not found: {method}"}

        if error is not None:
            response = {"jsonrpc": "2.0", "id": req_id, "error": error}
        else:
            response = {"jsonrpc": "2.0", "id": req_id, "result": result}
        sys.stdout.write(json.dumps(response) + "\n")
        sys.stdout.flush()


def main() -> None:
    serve()


if __name__ == "__main__":
    main()
