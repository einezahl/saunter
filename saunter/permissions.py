"""Permission policy for walk-mode dispatches.

Encodes the policy from the design conversation:
- Read: anywhere under project_parent/ (repo + sibling data dirs)
- Write/Edit: only under project_root/ (enforced by Claude Code's working dir + add-dir)
- Bash:
    * Allowed: git add, git commit, git branch, git checkout, git status, git log,
               git diff, pytest, plus harmless inspection (ls, cat-via-Read, etc.)
    * On main/master branch: no commits (must branch first)
    * Python execution: only if python_execution=True is passed
- Denied: rm -rf, git push, git reset --hard, network ops, sudo
"""
from __future__ import annotations

# Tool names use Claude Code's --allowedTools syntax. Bash patterns use
# Bash(<command_prefix>:*) — wildcards are supported in v2.1.0+.

BASE_ALLOWED = [
    "Read",
    "Edit",
    "Write",
    "Glob",
    "Grep",
    "TodoWrite",
    # git: read-only and safe-write subcommands
    "Bash(git status:*)",
    "Bash(git log:*)",
    "Bash(git diff:*)",
    "Bash(git show:*)",
    "Bash(git branch:*)",
    "Bash(git checkout:*)",
    "Bash(git switch:*)",
    "Bash(git add:*)",
    "Bash(git commit:*)",
    "Bash(git stash:*)",
    "Bash(git restore:*)",
    # tests
    "Bash(pytest:*)",
    "Bash(uv run pytest:*)",
    # filesystem inspection
    "Bash(ls:*)",
    "Bash(pwd)",
    "Bash(find:*)",
    "Bash(wc:*)",
]

PYTHON_EXEC_ALLOWED = [
    "Bash(python:*)",
    "Bash(python3:*)",
    "Bash(uv run:*)",
]

# Always denied — these are blocked even if a wildcard would otherwise match.
DENIED = [
    "Bash(rm:*)",
    "Bash(sudo:*)",
    "Bash(git push:*)",
    "Bash(git reset --hard:*)",
    "Bash(git reset:*)",   # err on the side of safety; soft-reset is rarely needed in walk mode
    "Bash(git rebase:*)",
    "Bash(git clean:*)",
    "Bash(curl:*)",
    "Bash(wget:*)",
    "Bash(ssh:*)",
    "Bash(scp:*)",
    "WebFetch",
    "WebSearch",
]


def build_tool_flags(python_execution: bool) -> tuple[list[str], list[str]]:
    """Returns (allowed, disallowed) lists ready for --allowedTools / --disallowedTools."""
    allowed = list(BASE_ALLOWED)
    if python_execution:
        allowed.extend(PYTHON_EXEC_ALLOWED)
    return allowed, list(DENIED)


def branch_guard_instruction() -> str:
    """System-prompt clause that enforces the no-commits-on-main rule.

    We can't enforce this with --allowedTools alone (it can't distinguish current
    branch), so we instruct the model and rely on it. In v2 we could add a hook.
    """
    return (
        "BRANCH POLICY: Before any `git commit`, run `git branch --show-current`. "
        "If it returns `main` or `master`, you MUST first create a feature branch "
        "with `git checkout -b walk/<short-description>` and commit there. "
        "Never commit directly to main or master."
    )
