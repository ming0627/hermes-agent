"""Immutable human sequence ids for board-local Kanban tasks."""

from __future__ import annotations

import concurrent.futures
import json
import sqlite3
from pathlib import Path

import pytest

from hermes_cli import kanban_db as kb


@pytest.fixture
def board_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "hermes-home"
    home.mkdir()
    monkeypatch.setenv("HERMES_HOME", str(home))
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    for key in (
        "HERMES_KANBAN_BOARD",
        "HERMES_KANBAN_DB",
        "HERMES_KANBAN_HOME",
        "HERMES_KANBAN_WORKSPACES_ROOT",
    ):
        monkeypatch.delenv(key, raising=False)
    kb._INITIALIZED_PATHS.clear()
    return home


def _legacy_board(path: Path) -> None:
    """Create the pre-sequence tasks shape used by existing installations."""
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE tasks (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            body TEXT,
            assignee TEXT,
            status TEXT NOT NULL,
            priority INTEGER NOT NULL DEFAULT 0,
            created_by TEXT,
            created_at INTEGER NOT NULL,
            started_at INTEGER,
            completed_at INTEGER,
            workspace_kind TEXT NOT NULL DEFAULT 'scratch',
            workspace_path TEXT,
            claim_lock TEXT,
            claim_expires INTEGER
        )
        """
    )
    conn.executemany(
        "INSERT INTO tasks (id, title, status, created_at) VALUES (?, ?, 'ready', ?)",
        [
            ("t_late", "late", 20),
            ("t_tie_b", "tie b", 10),
            ("t_tie_a", "tie a", 10),
        ],
    )
    conn.commit()
    conn.close()


def test_sequence_migration_backfills_oldest_first_and_is_idempotent(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy-kanban.db"
    _legacy_board(db_path)

    kb.init_db(db_path)
    with kb.connect_closing(db_path) as conn:
        first = [
            (row["id"], row["task_sequence"])
            for row in conn.execute(
                "SELECT id, task_sequence FROM tasks ORDER BY task_sequence"
            )
        ]
        counter = conn.execute(
            "SELECT last_task_sequence FROM kanban_board_state WHERE singleton = 1"
        ).fetchone()["last_task_sequence"]

    assert first == [("t_tie_a", 1), ("t_tie_b", 2), ("t_late", 3)]
    assert counter == 3

    kb._INITIALIZED_PATHS.discard(str(db_path.resolve()))
    kb.init_db(db_path)
    with kb.connect_closing(db_path) as conn:
        second = [
            (row["id"], row["task_sequence"])
            for row in conn.execute(
                "SELECT id, task_sequence FROM tasks ORDER BY task_sequence"
            )
        ]
        counter = conn.execute(
            "SELECT last_task_sequence FROM kanban_board_state WHERE singleton = 1"
        ).fetchone()["last_task_sequence"]

    assert second == first
    assert counter == 3


def test_concurrent_creators_receive_unique_contiguous_sequences(tmp_path: Path) -> None:
    db_path = tmp_path / "concurrent-kanban.db"
    kb.init_db(db_path)

    def create(index: int) -> int:
        with kb.connect_closing(db_path) as conn:
            task_id = kb.create_task(conn, title=f"task {index}")
            return kb.get_task(conn, task_id).task_sequence

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        sequences = list(pool.map(create, range(24)))

    assert sorted(sequences) == list(range(1, 25))
    with kb.connect_closing(db_path) as conn:
        counter = conn.execute(
            "SELECT last_task_sequence FROM kanban_board_state WHERE singleton = 1"
        ).fetchone()["last_task_sequence"]
    assert counter == 24


def test_all_creation_paths_share_watermark_and_deleted_numbers_are_not_reused(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "lifecycle-kanban.db"
    kb.init_db(db_path)

    with kb.connect_closing(db_path) as conn:
        first = kb.create_task(conn, title="first")
        assert kb.get_task(conn, first).task_sequence == 1
        assert kb.archive_task(conn, first)
        assert kb.delete_archived_task(conn, first)

        root = kb.create_task(conn, title="root", triage=True)
        assert kb.get_task(conn, root).task_sequence == 2
        child_ids = kb.decompose_triage_task(
            conn,
            root,
            root_assignee="orchestrator",
            children=[{"title": "child a"}, {"title": "child b"}],
        )
        assert child_ids is not None
        assert [kb.get_task(conn, task_id).task_sequence for task_id in child_ids] == [3, 4]

        highest = child_ids[-1]
        assert kb.archive_task(conn, highest)
        assert kb.delete_archived_task(conn, highest)
        after_delete = kb.create_task(conn, title="after delete")

        assert kb.get_task(conn, after_delete).task_sequence == 5


def test_database_assigns_every_insert_and_rejects_sequence_mutation(tmp_path: Path) -> None:
    db_path = tmp_path / "guarded-kanban.db"
    kb.init_db(db_path)

    with kb.connect_closing(db_path) as conn:
        first = kb.create_task(conn, title="normal")
        assert kb.get_task(conn, first).task_sequence == 1

        conn.execute(
            "INSERT INTO tasks (id, title, status, created_at) "
            "VALUES ('t_external', 'external', 'ready', 1)"
        )
        external = kb.get_task(conn, "t_external")
        assert external is not None
        assert external.task_sequence == 2

        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            conn.execute(
                "UPDATE tasks SET task_sequence = 99 WHERE id = 't_external'"
            )

        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO tasks "
                "(id, task_sequence, title, status, created_at) "
                "VALUES ('t_duplicate', 2, 'duplicate', 'ready', 2)"
            )

        for invalid in ("not-an-integer", 1.5):
            with pytest.raises(sqlite3.IntegrityError, match="positive integer"):
                conn.execute(
                    "INSERT INTO tasks "
                    "(id, task_sequence, title, status, created_at) "
                    "VALUES (?, ?, 'invalid sequence', 'ready', 3)",
                    (f"t_invalid_{str(invalid).replace('.', '_')}", invalid),
                )


def test_board_metadata_validates_prefix_and_tasks_derive_display_identity(
    board_home: Path,
) -> None:
    created = kb.create_board("future-board")
    assert created["task_prefix"] == "FUTURE"
    persisted = json.loads(kb.board_metadata_path("future-board").read_text())
    assert persisted["task_prefix"] == "FUTURE"

    kb.create_board("numbered", task_prefix="FB")
    for invalid in ("A", "TOOLONG", "ab", "A-B", "A B"):
        with pytest.raises(ValueError, match="task_prefix"):
            kb.write_board_metadata("numbered", task_prefix=invalid)

    with kb.connect_closing(board="numbered") as conn:
        machine_id = kb.create_task(conn, title="numbered")
        task = kb.get_task(conn, machine_id)

    assert task is not None
    assert task.machine_id == machine_id
    assert task.display_id == "FB-0001"


def test_legacy_board_can_provision_prefix_once_without_renumbering(
    board_home: Path,
) -> None:
    legacy_dir = kb.board_dir("legacy")
    legacy_dir.mkdir(parents=True)
    kb.board_metadata_path("legacy").write_text(
        json.dumps({"slug": "legacy", "name": "Legacy"}) + "\n"
    )
    kb.init_db(board="legacy")
    with kb.connect_closing(board="legacy") as conn:
        machine_id = kb.create_task(conn, title="pre-existing")

    kb.write_board_metadata("legacy", name="Legacy renamed")
    raw_meta = json.loads(kb.board_metadata_path("legacy").read_text())
    assert "task_prefix" not in raw_meta

    kb.write_board_metadata("legacy", task_prefix="LG")
    with kb.connect_closing(board="legacy") as conn:
        task = kb.get_task(conn, machine_id)
        assert task is not None
        assert task.display_id == "LG-0001"

    with pytest.raises(ValueError, match="task_prefix is immutable once set"):
        kb.write_board_metadata("legacy", task_prefix="ZZ")
    with kb.connect_closing(board="legacy") as conn:
        task = kb.get_task(conn, machine_id)
        assert task is not None
        assert task.display_id == "LG-0001"


def test_display_alias_lookup_is_board_local_and_machine_ids_remain_canonical(
    board_home: Path,
) -> None:
    kb.create_board("alpha", task_prefix="SHARED")
    kb.create_board("beta", task_prefix="SHARED")

    with kb.connect_closing(board="alpha") as alpha:
        alpha_id = kb.create_task(alpha, title="alpha task")
        assert kb.get_task(alpha, "SHARED-0001").id == alpha_id
        assert kb.get_task(alpha, alpha_id).display_id == "SHARED-0001"
        assert kb.get_task(alpha, "SHARED-9999") is None

    with kb.connect_closing(board="beta") as beta:
        beta_id = kb.create_task(beta, title="beta task")
        assert kb.get_task(beta, "SHARED-0001").id == beta_id
        assert kb.get_task(beta, beta_id).display_id == "SHARED-0001"

    assert alpha_id != beta_id


def test_worker_context_leads_with_display_id_and_labels_machine_id(tmp_path: Path) -> None:
    db_path = tmp_path / "worker-context.db"
    kb.init_db(db_path)

    with kb.connect_closing(db_path) as conn:
        machine_id = kb.create_task(conn, title="worker identity")
        context = kb.build_worker_context(conn, machine_id)

    assert context.startswith("# Kanban task KB-0001: worker identity")
    assert f"Machine id: {machine_id}" in context
