#!/usr/bin/env python3
"""MCP role server for agy-9router.

Exposes `implementer` and `reviewer` as MCP tools. Each tool runs `agy9-role`
in a subprocess, so a native Antigravity parent can keep its own model and
still delegate implementation/review work to 9router.

This server speaks MCP over stdio. It never writes protocol data to stderr;
logs go to stderr, JSON-RPC to stdout.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading

ROLE_TIMEOUT = int(os.environ.get("AGY9_ROLE_TIMEOUT", "300"))
ROLE_LOCK = threading.Lock()


def log(message: str) -> None:
    print(f"agy9-roles: {message}", file=sys.stderr, flush=True)


def send(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def tool_schema(name: str, role: str, model_role: str) -> dict:
    return {
        "name": name,
        "description": (
            f"Run the {role} role on the 9router {model_role} model in a separate "
            f"agy9 process. Use for {role} work while the parent stays on its native model."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "task": {
                    "type": "string",
                    "description": "The complete task brief. Include requirements and acceptance checks.",
                },
                "workdir": {
                    "type": "string",
                    "description": "Workspace/repository path. Defaults to the MCP server's current directory.",
                },
                "timeout": {
                    "type": "integer",
                    "description": "Maximum seconds for the role process.",
                    "default": ROLE_TIMEOUT,
                    "minimum": 30,
                    "maximum": 1800,
                },
            },
            "required": ["task"],
            "additionalProperties": False,
        },
    }


TOOL_ROLES = {
    "agy9_implementer": "implementer",
    "agy9_reviewer": "reviewer",
}

TOOLS = [
    tool_schema("agy9_implementer", "implementer", "fast"),
    tool_schema("agy9_reviewer", "reviewer", "strong"),
]


def role_bin() -> str:
    configured = os.environ.get("AGY9_ROLE_BIN", "").strip()
    if configured:
        return configured
    found = shutil.which("agy9-role")
    if found:
        return found
    return os.path.expanduser("~/.local/bin/agy9-role")


def call_role(name: str, arguments: dict) -> dict:
    task = str(arguments.get("task") or "").strip()
    workdir = str(arguments.get("workdir") or "").strip() or None
    try:
        timeout = int(arguments.get("timeout") or ROLE_TIMEOUT)
    except Exception:
        timeout = ROLE_TIMEOUT
    timeout = max(30, min(1800, timeout))
    if not task:
        return {"content": [{"type": "text", "text": "task is required"}], "isError": True}

    binary = role_bin()
    if not os.path.isfile(binary):
        return {
            "content": [
                {
                    "type": "text",
                    "text": f"agy9-role not found at {binary}. Install it with scripts/install.sh.",
                }
            ],
            "isError": True,
        }

    cmd = [binary, name, "--task", task, "--timeout", str(timeout)]
    if workdir:
        cmd += ["--workdir", workdir]

    with ROLE_LOCK:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout + 30,
                cwd=workdir,
            )
        except subprocess.TimeoutExpired:
            return {
                "content": [{"type": "text", "text": f"{name} timed out after {timeout}s"}],
                "isError": True,
            }
        except Exception as exc:  # noqa: BLE001
            return {"content": [{"type": "text", "text": f"{name} failed: {exc}"}], "isError": True}

    output = (proc.stdout or "").strip()
    error = (proc.stderr or "").strip()
    if proc.returncode != 0:
        detail = output or error or "(no output)"
        return {
            "content": [
                {
                    "type": "text",
                    "text": f"{name} exited with code {proc.returncode}:\n{detail}",
                }
            ],
            "isError": True,
        }
    text = output or "(no output)"
    if error:
        text += f"\n\nstderr:\n{error}"
    return {"content": [{"type": "text", "text": text}], "isError": False}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except Exception as exc:
            log(f"invalid JSON: {exc}")
            continue
        method = message.get("method")
        msg_id = message.get("id")
        if msg_id is None:
            continue  # notification
        if method == "initialize":
            send(
                {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": {
                        "protocolVersion": message.get("params", {}).get(
                            "protocolVersion", "2025-06-18"
                        ),
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "agy9-roles", "version": "0.1.0"},
                    },
                }
            )
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            params = message.get("params") or {}
            name = str(params.get("name") or "")
            if name not in TOOL_ROLES:
                send(
                    {
                        "jsonrpc": "2.0",
                        "id": msg_id,
                        "error": {"code": -32602, "message": f"unknown tool: {name}"},
                    }
                )
                continue
            send(
                {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "result": call_role(TOOL_ROLES[name], params.get("arguments") or {}),
                }
            )
        elif method == "resources/list":
            send({"jsonrpc": "2.0", "id": msg_id, "result": {"resources": []}})
        elif method == "prompts/list":
            send({"jsonrpc": "2.0", "id": msg_id, "result": {"prompts": []}})
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": msg_id, "result": {}})
        else:
            send(
                {
                    "jsonrpc": "2.0",
                    "id": msg_id,
                    "error": {"code": -32601, "message": f"method not found: {method}"},
                }
            )


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:  # noqa: BLE001
        log(f"fatal: {exc}")
        raise