# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
uv sync                                      # install / sync deps from pyproject.toml + uv.lock
uv sync --extra dev                          # include pytest/ruff
uv run pytest                                # full test suite
uv run pytest tests/test_basic.py::test_name # single test
uv run ruff check saunter tests              # lint (line-length 100, target py311)
uv run python -m saunter                     # run the FastAPI bridge (binds host/port from settings)
uv run python -m saunter.mcp_server          # run the MCP server (requires SAUNTER_URL, SAUNTER_TOKEN env)
```

The package is installed editable via the hatchling backend; `[tool.hatch.build.targets.wheel] packages = ["saunter"]` in `pyproject.toml` is load-bearing — without it, `uv sync` fails to build the project.

## Architecture

Saunter is a **two-process bridge** that lets the user dispatch coding tasks to a local `claude` CLI from a Claude.ai voice-mode conversation. The two processes are deliberately separate so the MCP server can sit on a publicly reachable URL (Cloudflare Tunnel/ngrok) while the bridge stays on localhost or Tailscale.

```
claude.ai voice → MCP server (saunter.mcp_server) → HTTP+bearer → FastAPI bridge (saunter.app) → subprocess `claude -p`
```

**`saunter.mcp_server`** is a thin FastMCP proxy. Each `@mcp.tool()` does one HTTP call to the bridge with the shared bearer token. It exposes five tools to claude.ai: `start_walk`, `formulate_claude_code_prompt`, `dispatch_to_claude_code`, `check_job`, `get_walk_history`.

**`saunter.app`** is the FastAPI bridge. The dispatch endpoint is fire-and-forget — it inserts a pending job, kicks off `asyncio.create_task(run_job(...))`, and returns immediately with `job_id`. The client polls `/walks/{id}/jobs/{id}`. This polling pattern exists because Claude.ai voice mode tolerates short tool waits but not multi-minute ones.

**`saunter.runner`** wraps `claude -p` as a subprocess with `--output-format json`, parses the `{"type": "result", "subtype": "success"|..., "result": ...}` envelope, and returns a `ClaudeResult`. The system prompt is built per-dispatch from `prompts/walk_mode.md` plus the formatted walk history plus the branch-guard clause.

**`saunter.permissions`** is the only place that encodes the security policy. It's used in two places that must stay consistent:
1. `build_tool_flags()` returns `(allowed, disallowed)` lists for `--allowedTools` / `--disallowedTools`.
2. `branch_guard_instruction()` returns a system-prompt clause that hard-instructs the model to branch off main/master before committing — tool flags can't see git state, so this is prompt-enforced (a known v1 limitation; v2 should use a Claude Code hook).

`python_execution` is a per-dispatch boolean that flows: user's verbal grant → MCP `dispatch_to_claude_code(python_execution=True)` → bridge → `build_tool_flags(True)` → adds `Bash(python:*)`, `Bash(python3:*)`, `Bash(uv run:*)` to allowed.

**`saunter.formulator`** uses the Anthropic SDK (separate from the `claude` CLI auth) to translate loose voice-conversation intents into precise prompts. It receives walk history so it can avoid repeating failed approaches. Disabled if `SAUNTER_ANTHROPIC_API_KEY` is unset.

**`saunter.store`** is SQLite. The `walks → jobs` hierarchy is the unit of context propagation: `get_walk_history(walk_id)` is fed into both the formulator (to inform new prompts) and the runner system prompt (so each dispatch sees prior attempts in the same walk).

**`saunter.settings`** uses `pydantic-settings` with prefix `SAUNTER_` and reads `.env`. `project_root` and `bearer_token` are required; everything else has defaults. `resolved_parent()` returns `project_parent or project_root.parent` and is what the runner passes to `--add-dir` for read-only sibling access (e.g. `data/` next to the repo).

## Conventions specific to this repo

- Line length is **100** (set in `[tool.ruff]`), not the default 88 from the global Python style guide.
- Module-level state in `app.py` lives in a `_state: dict` populated by `lifespan`; access via `get_store()`/`get_runner()`/`get_formulator()` helpers, not by reaching into `_state` directly.
- Tests stay hermetic by writing SQLite to `tmp_path` — no global DB fixtures.
- The walk-mode system prompt template uses two placeholders: `{walk_history}` and `{python_execution_status}`. If you add another, update `ClaudeRunner._build_system_prompt`.
