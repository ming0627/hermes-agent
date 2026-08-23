"""Tests for the kanban CLI surface (hermes_cli.kanban)."""

from __future__ import annotations

import argparse
import json
import os
import threading
from pathlib import Path

import pytest

from hermes_cli import kanban as kc
from hermes_cli import kanban_db as kb


@pytest.fixture
def kanban_home(tmp_path, monkeypatch):
    home = tmp_path / ".hermes"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    kb.init_db()
    return home


# ---------------------------------------------------------------------------
# Workspace flag parsing
# ---------------------------------------------------------------------------







# ---------------------------------------------------------------------------
# run_slash smoke tests (end-to-end via the same entry both CLI and gateway use)
# ---------------------------------------------------------------------------



def test_kanban_list_json_includes_session_id(kanban_home):
    """JSON output exposes `session_id` so external clients (Scarf, web
    dashboards) don't need a side query to filter by chat session."""
    from hermes_cli import kanban_db as kb
    with kb.connect() as conn:
        kb.create_task(
            conn, title="acp task", assignee="alice", session_id="acp-x"
        )
    raw = kc.run_slash("list --json")
    payload = json.loads(raw)
    assert any(
        row.get("title") == "acp task"
        and row.get("session_id") == "acp-x"
        for row in payload
    )


def test_kanban_show_text_renders_graph_with_open_connection(kanban_home):
    with kb.connect_closing() as conn:
        parent_id = kb.create_task(conn, title="parent task")
        child_id = kb.create_task(conn, title="child task")
        kb.link_tasks(conn, parent_id=parent_id, child_id=child_id)

    output = kc.run_slash(f"show {child_id}")

    assert "Task DEFAUL-0002: child task" in output
    assert "parents:   DEFAUL-0001" in output
    assert child_id not in output
    assert parent_id not in output
    assert "Cannot operate on a closed database" not in output


def test_cli_surfaces_display_and_machine_ids_and_show_accepts_alias(kanban_home):
    kb.write_board_metadata("default", task_prefix="BF")
    with kb.connect_closing() as conn:
        machine_id = kb.create_task(conn, title="operator-facing identity")
        kb.add_comment(conn, machine_id, "operator", "kept on machine id")

    listed_json = json.loads(kc.run_slash("list --json"))
    row = next(item for item in listed_json if item["id"] == machine_id)
    assert row["machine_id"] == machine_id
    assert row["task_sequence"] == 1
    assert row["display_id"] == "BF-0001"

    listed_text = kc.run_slash("list")
    assert "BF-0001" in listed_text
    assert machine_id not in listed_text

    shown_json = json.loads(kc.run_slash("show BF-0001 --json"))
    assert shown_json["task"]["id"] == machine_id
    assert shown_json["task"]["machine_id"] == machine_id
    assert shown_json["task"]["display_id"] == "BF-0001"
    assert [comment["body"] for comment in shown_json["comments"]] == [
        "kept on machine id"
    ]

    shown_text = kc.run_slash("show BF-0001")
    assert "Task BF-0001: operator-facing identity" in shown_text
    assert machine_id not in shown_text


def test_cli_create_text_uses_only_the_display_id(kanban_home):
    kb.write_board_metadata("default", task_prefix="BF")

    output = kc.run_slash("create 'new operator task'")

    with kb.connect_closing() as conn:
        task = kb.list_tasks(conn)[0]
    assert "Created BF-0001" in output
    assert task.machine_id not in output


def test_cli_mutations_accept_aliases_and_canonicalize_legacy_readback(kanban_home):
    kb.write_board_metadata("default", task_prefix="BF")
    with kb.connect_closing() as conn:
        parent_id = kb.create_task(conn, title="parent")
        child_id = kb.create_task(conn, title="child")

    comment_output = kc.run_slash(f"comment {parent_id} operator note")
    assert "Comment added to BF-0001" in comment_output
    assert parent_id not in comment_output

    assign_output = kc.run_slash("assign BF-0001 company-infra")
    assert "Assigned BF-0001" in assign_output
    assert parent_id not in assign_output

    link_output = kc.run_slash("link BF-0001 BF-0002")
    assert "Linked BF-0001 -> BF-0002" in link_output

    shown = kc.run_slash(f"show {child_id}")
    assert "Task BF-0002: child" in shown
    assert "parents:   BF-0001" in shown
    assert parent_id not in shown
    assert child_id not in shown


def test_board_override_is_isolated_per_concurrent_call(kanban_home, monkeypatch):
    kb.create_board("alpha")
    kb.create_board("beta")

    parser = argparse.ArgumentParser(prog="hermes", add_help=False)
    sub = parser.add_subparsers(dest="command")
    kc.build_parser(sub)

    barrier = threading.Barrier(2)
    original_init_db = kb.init_db

    def slow_init_db(*args, **kwargs):
        try:
            barrier.wait(timeout=5)
        except threading.BrokenBarrierError:
            pass
        return original_init_db(*args, **kwargs)

    monkeypatch.setattr(kb, "init_db", slow_init_db)

    failures: list[str] = []

    def worker(board: str, title: str) -> None:
        args = parser.parse_args(["kanban", "--board", board, "create", title])
        rc = kc.kanban_command(args)
        if rc != 0:
            failures.append(f"{board}:{rc}")

    t1 = threading.Thread(target=worker, args=("alpha", "alpha-task"))
    t2 = threading.Thread(target=worker, args=("beta", "beta-task"))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    assert failures == []

    with kb.connect_closing(board="alpha") as conn:
        alpha_titles = [row.title for row in kb.list_tasks(conn, limit=100)]
    with kb.connect_closing(board="beta") as conn:
        beta_titles = [row.title for row in kb.list_tasks(conn, limit=100)]

    assert alpha_titles == ["alpha-task"]
    assert beta_titles == ["beta-task"]


# ---------------------------------------------------------------------------
# Integration with the COMMAND_REGISTRY
# ---------------------------------------------------------------------------






# ---------------------------------------------------------------------------
# reclaim + reassign CLI smoke tests
# ---------------------------------------------------------------------------

def test_run_slash_reclaim_running_task(kanban_home):
    import time
    import secrets
    from hermes_cli import kanban_db as kb

    out1 = kc.run_slash("create 'stuck worker task' --assignee broken-model")
    assert "Created DEFAUL-0001" in out1
    conn = kb.connect()
    try:
        tid = kb.list_tasks(conn)[0].machine_id
    finally:
        conn.close()

    # Simulate a running claim outside TTL.
    conn = kb.connect()
    try:
        lock = secrets.token_hex(4)
        conn.execute(
            "UPDATE tasks SET status='running', claim_lock=?, claim_expires=?, "
            "worker_pid=? WHERE id=?",
            (lock, int(time.time()) + 3600, 4242, tid),
        )
        conn.execute(
            "INSERT INTO task_runs (task_id, status, claim_lock, claim_expires, "
            "worker_pid, started_at) VALUES (?, 'running', ?, ?, ?, ?)",
            (tid, lock, int(time.time()) + 3600, 4242, int(time.time())),
        )
        rid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        conn.execute("UPDATE tasks SET current_run_id=? WHERE id=?", (rid, tid))
        conn.commit()
    finally:
        conn.close()

    out = kc.run_slash(f"reclaim {tid} --reason 'test'")
    assert "Reclaimed DEFAUL-0001" in out, out
    assert tid not in out
    # Status back to ready.
    out2 = kc.run_slash(f"show {tid}")
    assert "ready" in out2.lower()




# ---------------------------------------------------------------------------
# /kanban specify — slash surface (same entry point CLI + gateway use)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# /kanban help / no-args / unknown-action UX (issue #21794)
# ---------------------------------------------------------------------------


