"""Wrapper around `claude -p` for walk-mode dispatches."""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .permissions import build_tool_flags, branch_guard_instruction

log = logging.getLogger(__name__)


@dataclass
class ClaudeResult:
    success: bool
    summary: str           # the model's final assistant text
    raw: dict[str, Any]    # the full --output-format json payload
    error: str | None = None


class ClaudeRunner:
    def __init__(
        self,
        binary: str,
        project_root: Path,
        project_parent: Path,
        timeout_seconds: int,
        system_prompt_template: str,
    ) -> None:
        self.binary = binary
        self.project_root = project_root
        self.project_parent = project_parent
        self.timeout_seconds = timeout_seconds
        self.system_prompt_template = system_prompt_template

    def _build_system_prompt(
        self, walk_history: list[dict[str, Any]], python_execution: bool
    ) -> str:
        history_text = self._format_history(walk_history)
        py_status = "ENABLED for this dispatch" if python_execution else "DISABLED"
        body = self.system_prompt_template.format(
            walk_history=history_text,
            python_execution_status=py_status,
        )
        return body + "\n\n" + branch_guard_instruction()

    @staticmethod
    def _format_history(history: list[dict[str, Any]]) -> str:
        if not history:
            return "(none — this is the first dispatch in this walk)"
        lines = []
        for i, job in enumerate(history, 1):
            status = job["status"]
            prompt = job["prompt"][:200]
            summary = (job.get("summary") or job.get("error") or "")[:300]
            lines.append(
                f"{i}. [{status}] prompt: {prompt!r}\n   result: {summary!r}"
            )
        return "\n".join(lines)

    async def dispatch(
        self,
        prompt: str,
        python_execution: bool,
        walk_history: list[dict[str, Any]],
    ) -> ClaudeResult:
        allowed, disallowed = build_tool_flags(python_execution)
        system_prompt = self._build_system_prompt(walk_history, python_execution)

        cmd = [
            self.binary,
            "-p",
            prompt,
            "--output-format", "json",
            "--allowedTools", ",".join(allowed),
            "--disallowedTools", ",".join(disallowed),
            "--append-system-prompt", system_prompt,
            # Allow read access to the parent directory so the model can read
            # sibling data dirs. Writes are still constrained by Claude Code's
            # default working-dir rules within project_root.
            "--add-dir", str(self.project_parent),
        ]

        log.info("dispatching to claude", extra={"cwd": str(self.project_root)})
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=self.project_root,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self.timeout_seconds
            )
        except asyncio.TimeoutError:
            return ClaudeResult(
                success=False, summary="", raw={},
                error=f"timeout after {self.timeout_seconds}s",
            )
        except FileNotFoundError:
            return ClaudeResult(
                success=False, summary="", raw={},
                error=f"claude binary not found: {self.binary!r}",
            )

        if proc.returncode != 0:
            return ClaudeResult(
                success=False, summary="", raw={},
                error=f"claude exited {proc.returncode}: {stderr.decode(errors='replace')[:500]}",
            )

        try:
            payload = json.loads(stdout)
        except json.JSONDecodeError as e:
            return ClaudeResult(
                success=False, summary="", raw={},
                error=f"invalid json from claude: {e}; first 200b: {stdout[:200]!r}",
            )

        # The -p --output-format json schema produces:
        # {"type": "result", "subtype": "success"|..., "result": "<text>", ...}
        result_text = payload.get("result", "")
        success = payload.get("subtype") == "success"
        return ClaudeResult(
            success=success,
            summary=result_text.strip(),
            raw=payload,
            error=None if success else payload.get("error"),
        )
