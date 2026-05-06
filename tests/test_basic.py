"""Unit tests for permissions and store modules."""
from __future__ import annotations

from pathlib import Path

import pytest

from saunter.permissions import BASE_ALLOWED, DENIED, build_tool_flags
from saunter.store import Store


def test_base_allowed_includes_pytest_and_git():
    assert "Bash(pytest:*)" in BASE_ALLOWED
    assert "Bash(git commit:*)" in BASE_ALLOWED
    assert "Bash(git add:*)" in BASE_ALLOWED


def test_python_excluded_by_default():
    allowed, _ = build_tool_flags(python_execution=False)
    assert "Bash(python:*)" not in allowed
    assert "Bash(python3:*)" not in allowed


def test_python_included_when_enabled():
    allowed, _ = build_tool_flags(python_execution=True)
    assert "Bash(python:*)" in allowed
    assert "Bash(python3:*)" in allowed


def test_dangerous_commands_always_denied():
    _, disallowed = build_tool_flags(python_execution=True)
    assert "Bash(rm:*)" in disallowed
    assert "Bash(git push:*)" in disallowed
    assert "Bash(git reset --hard:*)" in disallowed
    assert "Bash(sudo:*)" in disallowed


def test_no_overlap_between_allowed_and_denied():
    allowed_py, denied = build_tool_flags(python_execution=True)
    assert set(allowed_py).isdisjoint(set(denied))


def test_store_walk_lifecycle(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    walk_id = store.create_walk(label="test walk")
    assert store.walk_exists(walk_id)
    assert not store.walk_exists("nonexistent")


def test_store_job_lifecycle(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    walk_id = store.create_walk()
    job_id = store.create_job(walk_id, "do the thing", python_execution=False)

    job = store.get_job(job_id)
    assert job is not None
    assert job["status"] == "pending"
    assert job["prompt"] == "do the thing"
    assert job["python_execution"] == 0

    store.mark_running(job_id)
    assert store.get_job(job_id)["status"] == "running"

    store.mark_done(job_id, "did the thing", {"raw": "data"})
    final = store.get_job(job_id)
    assert final["status"] == "done"
    assert final["summary"] == "did the thing"
    assert final["completed_at"] is not None


def test_store_history_ordering(tmp_path: Path):
    import time
    store = Store(tmp_path / "test.db")
    walk_id = store.create_walk()
    j1 = store.create_job(walk_id, "first", False)
    time.sleep(0.01)
    j2 = store.create_job(walk_id, "second", False)
    time.sleep(0.01)
    j3 = store.create_job(walk_id, "third", False)

    history = store.get_walk_history(walk_id)
    assert [h["job_id"] for h in history] == [j1, j2, j3]
    assert [h["prompt"] for h in history] == ["first", "second", "third"]


def test_store_error_path(tmp_path: Path):
    store = Store(tmp_path / "test.db")
    walk_id = store.create_walk()
    job_id = store.create_job(walk_id, "doomed", False)
    store.mark_error(job_id, "something broke")
    job = store.get_job(job_id)
    assert job["status"] == "error"
    assert job["error"] == "something broke"
