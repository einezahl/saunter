"""MCP server exposing saunter to claude.ai as a remote connector.

Run with:
    SAUNTER_URL=https://home-pc.your-tailnet.ts.net:8765 \
    SAUNTER_TOKEN=<bearer> \
    python -m saunter.mcp_server

Connect from claude.ai → Settings → Connectors → Add custom connector,
URL = http://localhost:9000/mcp (or wherever this is reachable).

For claude.ai to reach it, this MCP server itself needs to be on a publicly
reachable URL. Two options:
  (a) Run it on the home PC alongside the bridge, exposed via Cloudflare Tunnel
      (claude.ai → public CF URL → MCP server on localhost → bridge on Tailscale).
  (b) Run it on a small VPS that has Tailscale, so it talks to the bridge over
      the tailnet but is reachable from claude.ai's IPs over public internet.

Option (a) is simpler. The Tailscale leg between MCP server and bridge is
unnecessary if both run on the same machine — they can talk over localhost.
"""
from __future__ import annotations

import os
from typing import Any

import httpx
from mcp.server.fastmcp import FastMCP

SAUNTER_URL = os.environ.get("SAUNTER_URL", "http://127.0.0.1:8765")
SAUNTER_TOKEN = os.environ["SAUNTER_TOKEN"]

mcp = FastMCP("saunter", json_response=True)

_client = httpx.AsyncClient(
    base_url=SAUNTER_URL,
    headers={"Authorization": f"Bearer {SAUNTER_TOKEN}"},
    timeout=30.0,
)


async def _post(path: str, json: dict[str, Any]) -> dict[str, Any]:
    r = await _client.post(path, json=json)
    r.raise_for_status()
    return r.json()


async def _get(path: str) -> dict[str, Any]:
    r = await _client.get(path)
    r.raise_for_status()
    return r.json()


@mcp.tool()
async def start_walk(label: str | None = None) -> dict[str, Any]:
    """Start a new walk session. Call this once at the beginning of a walk.

    Returns a walk_id that must be passed to all subsequent tools in this walk.
    The walk_id groups dispatches together so prior attempts inform later ones.
    """
    return await _post("/walks", {"label": label})


@mcp.tool()
async def formulate_claude_code_prompt(
    walk_id: str,
    intent: str,
    extra_context: str | None = None,
) -> dict[str, Any]:
    """Translate a loose conversational intent into a precise Claude Code prompt.

    Call this AFTER the user has signaled they want to dispatch (e.g. "ok let's
    send this to Claude Code"). Read the returned prompt back to the user
    verbally and ask for confirmation before dispatching.

    Args:
        walk_id: from start_walk
        intent: natural-language description of what should happen
        extra_context: any additional context from the conversation
    """
    return await _post(
        f"/walks/{walk_id}/formulate",
        {"intent": intent, "extra_context": extra_context},
    )


@mcp.tool()
async def dispatch_to_claude_code(
    walk_id: str,
    prompt: str,
    python_execution: bool = False,
) -> dict[str, Any]:
    """Send a precise prompt to the user's local Claude Code instance.

    Returns immediately with a job_id. The task runs asynchronously on the
    user's home machine. Poll check_job to get the summarized result.

    Args:
        walk_id: from start_walk
        prompt: a precise, action-oriented prompt (use formulate_claude_code_prompt first)
        python_execution: set True ONLY if the user explicitly granted permission
            to run Python in this dispatch
    """
    return await _post(
        f"/walks/{walk_id}/dispatch",
        {"prompt": prompt, "python_execution": python_execution},
    )


@mcp.tool()
async def check_job(walk_id: str, job_id: str) -> dict[str, Any]:
    """Check the status of a dispatched job.

    Status values: pending, running, done, error.
    When done, the `summary` field contains an intent-level summary suitable
    for reading aloud to the user.
    """
    return await _get(f"/walks/{walk_id}/jobs/{job_id}")


@mcp.tool()
async def get_walk_history(walk_id: str) -> dict[str, Any]:
    """Get the rolling log of all jobs in this walk.

    Useful for reasoning about what's been tried before formulating a new prompt,
    especially if a previous attempt failed or didn't achieve the goal.
    """
    return await _get(f"/walks/{walk_id}/history")


if __name__ == "__main__":
    mcp.run(transport="streamable-http")
