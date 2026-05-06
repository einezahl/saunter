"""Translate a loose voice-conversation intent into a precise Claude Code prompt."""
from __future__ import annotations

import logging
from typing import Any

from anthropic import AsyncAnthropic

log = logging.getLogger(__name__)


FORMULATE_SYSTEM = """\
You translate loose, conversational intents into precise prompts for Claude Code, a coding agent.

The user has been discussing an idea via voice mode and now wants to dispatch a concrete task to Claude Code running on their home machine. Your job is to produce a prompt that is:

- Specific: clear about what files/areas are involved, what the success criterion is.
- Bounded: scoped to one coherent unit of work, not a multi-day project.
- Self-contained: includes any context Claude Code needs that is not in the repo itself.
- Action-oriented: starts with a verb (Investigate, Implement, Refactor, Add, Fix, Check).
- Aware of walk-mode constraints: no long output, intent-level summaries, no commits to main.

If the intent is ambiguous, ask ONE clarifying question instead of guessing. Otherwise, return ONLY the formulated prompt — no preamble, no markdown, no quotes around it.

If prior walk history is provided, take it into account: don't repeat failed approaches, build on what worked.
"""


class Formulator:
    def __init__(self, api_key: str, model: str) -> None:
        self.client = AsyncAnthropic(api_key=api_key)
        self.model = model

    async def formulate(
        self,
        intent: str,
        walk_history: list[dict[str, Any]] | None = None,
        extra_context: str | None = None,
    ) -> str:
        history_block = ""
        if walk_history:
            entries = []
            for i, job in enumerate(walk_history, 1):
                entries.append(
                    f"{i}. [{job['status']}] {job['prompt'][:180]}\n"
                    f"   → {(job.get('summary') or job.get('error') or '')[:240]}"
                )
            history_block = "\nPrior walk history:\n" + "\n".join(entries)

        ctx_block = f"\nAdditional context: {extra_context}" if extra_context else ""

        user = f"Intent from voice conversation:\n{intent}{history_block}{ctx_block}"

        resp = await self.client.messages.create(
            model=self.model,
            max_tokens=600,
            system=FORMULATE_SYSTEM,
            messages=[{"role": "user", "content": user}],
        )
        # Extract first text block
        for block in resp.content:
            if block.type == "text":
                return block.text.strip()
        return ""
