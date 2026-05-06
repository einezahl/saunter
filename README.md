# saunter

Voice-driven bridge from a Claude.ai voice-mode conversation to a local Claude Code instance running on your home PC.

## What it does

Walking somewhere, you talk to Claude in voice mode. When you've iterated on an idea enough, you say "let's send this to Claude Code." Voice-mode Claude writes a precise prompt itself, reads it back, you confirm verbally, and it's dispatched to Claude Code on your home machine, which executes within a constrained permission set and returns an intent-level summary that gets read back to you. No buttons.

## Status

**Currently blocked on the claude.ai side.** As of 2026-05-06, claude.ai voice mode does not surface custom MCP connectors — connectors work in text mode but not voice mode (see [`anthropics/claude-ai-mcp#146`](https://github.com/anthropics/claude-ai-mcp/issues/146), open and unanswered). The bridge, MCP server, permission policy, and walk store in this repo are wired and verified working end-to-end; the only missing piece is Anthropic exposing custom connectors to voice mode. We're waiting on that. Until then, **text-mode-with-phone-dictation** in claude.ai is a usable fallback — connector behaviour is identical there.

## Architecture

```
Phone (voice mode)              Home PC
   │                               │
   │  claude.ai voice mode         │
   │  ─────────────────►           │
   │       ▲                       │
   │       │ MCP (custom connector)│
   │       ▼                       │
   │   ┌──────────────────────┐    │
   │   │ MCP server           │    │
   │   │ (mcp_server.py)      │    │
   │   └─────────┬────────────┘    │
   │             │ HTTP            │
   │             ▼                 │
   │   ┌──────────────────────┐    │
   │   │ saunter FastAPI      │◄───┤  bound to Tailscale iface
   │   │ (app.py)             │    │
   │   └─────────┬────────────┘    │
   │             │ subprocess      │
   │             ▼                 │
   │   ┌──────────────────────┐    │
   │   │ claude -p ... (walk- │    │
   │   │ mode system prompt)  │    │
   │   └──────────────────────┘    │
```

## Components

- **`saunter/app.py`** — FastAPI service. Endpoints: `POST /walks`, `POST /walks/{id}/dispatch`, `GET /walks/{id}/jobs/{id}`, `GET /walks/{id}/history`. Bearer-token auth.
- **`saunter/runner.py`** — Wraps `claude -p` with `--allowedTools`, `--disallowedTools`, `--append-system-prompt`, `--add-dir`, `--output-format json`. Returns the structured result.
- **`saunter/permissions.py`** — Encodes the policy: read parent dir, write repo only, git add/commit/branch ok, pytest ok, python only with explicit flag, no rm/push/reset --hard.
- **`saunter/store.py`** — SQLite. Walks, jobs, rolling history.
- **`saunter/mcp_server.py`** — FastMCP server exposing `start_walk`, `dispatch_to_claude_code`, `check_job`, `get_walk_history` to claude.ai.
- **`prompts/walk_mode.md`** — System prompt that constrains Claude Code to intent-level summaries and includes rolling history.

## Setup on your home PC

```bash
# 1. Install
git clone <this repo> ~/saunter && cd ~/saunter
uv sync --extra dev   # creates .venv and installs project + dev deps

# 2. Tailscale
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
# note the hostname, e.g. home-pc.tail-xxxxx.ts.net

# 3. Configure
cp .env.example .env
# Edit .env: set SAUNTER_PROJECT_ROOT, SAUNTER_BEARER_TOKEN (generate with `openssl rand -hex 32`),
# SAUNTER_HOST (set to your Tailscale IP).

# 4. Run the bridge in tmux
tmux new -d -s saunter 'cd ~/saunter && uv run python -m saunter'

# 5. Run the MCP server (separate tmux window — needs to be reachable from claude.ai).
# It binds 127.0.0.1:8000 by default (FastMCP's default port).
tmux new -d -s walkmcp 'cd ~/saunter && \
    SAUNTER_URL=http://127.0.0.1:8765 \
    SAUNTER_TOKEN=<same token> \
    uv run python -m saunter.mcp_server'

# 6. Expose the MCP server publicly so claude.ai can reach it:
#   (a) Cloudflare Tunnel — recommended; gives you a public https URL
#       cloudflared tunnel --url http://localhost:8000
#   (b) ngrok — fine for testing
#       ngrok http 8000
```

## Setup on claude.ai

1. Settings → Connectors → Add custom connector.
2. URL: the public HTTPS URL from cloudflared/ngrok, with `/mcp` suffix.
3. Auth: leave blank (the bearer token is wired into the MCP server's outbound client; claude.ai itself doesn't need it).
4. Verify the connector lists the four tools (`start_walk`, `dispatch_to_claude_code`, `check_job`, `get_walk_history`).

## On a walk

1. Open Claude.ai voice mode.
2. Start: "Start a new walk session about the SPARSE timing investigation."
   → calls `start_walk`, gets a walk_id, holds onto it.
3. Talk loosely. Iterate on the idea.
4. When ready: "OK, let's send this to Claude Code."
   → voice-mode Claude writes the precise prompt itself and reads it back to you.
5. Confirm or correct verbally. On confirmation:
   → calls `dispatch_to_claude_code` with the agreed prompt, gets a job_id.
6. Keep talking about other things while it runs.
7. "Check on the dispatch" → `check_job` → reads the summary back.
8. On failure or partial result, voice-mode Claude can pull `get_walk_history` and adjust the next prompt.

## Permission policy reference

Allowed automatically:
- Read: anywhere under project parent (repo + sibling dirs like `data/`)
- Write/Edit: inside repo only
- Bash: `git status|log|diff|show|branch|checkout|switch|add|commit|stash|restore`, `pytest`, `ls`, `find`, `wc`, `pwd`
- Branch policy: enforced via system prompt — must branch off main/master before committing

Requires `python_execution=True` (set by you verbally):
- Bash: `python`, `python3`, `uv run`

Always denied:
- `rm`, `sudo`, `git push`, `git reset --hard`, `git rebase`, `git clean`, `curl`, `wget`, `ssh`, `scp`, WebFetch, WebSearch

## Caveats and known limits

1. **Voice mode + tool calls**: voice mode tolerates short tool waits well; long ones produce awkward silences. Use the polling pattern: dispatch returns immediately, you check on it conversationally later.
2. **Branch policy is prompt-enforced, not hook-enforced**. The model is reliable about it but not infallible. v2 should add a Claude Code hook that hard-blocks commits to main/master.
3. **Single project**. Multi-project requires adding a project registry and a `project` parameter on `dispatch_to_claude_code`.
4. **No async push from walk back to voice**. Voice mode can't receive notifications mid-conversation. Dispatches that finish while you're talking about something else are picked up the next time you ask.
5. **Cloudflare Tunnel is on the path**. Your traffic goes through CF. If that's a concern, alternative: run the MCP server on a small VPS that has Tailscale, accept TLS termination there.
6. **Tailscale recommendation only applies if you split MCP server and bridge across machines**. If both run on the same home PC, they talk over `127.0.0.1` and the only Tailscale-exposed thing is the bridge for direct testing/debugging from your phone — optional.
