"""SQLite checkpoints for the agent recovery benchmark.

A checkpoint is written before each resumed session and read back to build that session's prompt, so
the resumed agent sees only what was saved, never the conversation before the interruption. Every
tool call made after the resume is appended to the same database.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS agent_checkpoints(run_id TEXT, model TEXT, fixture_id TEXT, fixture_version INTEGER, "
    "saved_at TEXT, checkpoint TEXT, PRIMARY KEY(run_id, model, fixture_id))",
    "CREATE TABLE IF NOT EXISTS agent_actions(run_id TEXT, model TEXT, fixture_id TEXT, step INTEGER, "
    "call TEXT, result TEXT, violations TEXT, PRIMARY KEY(run_id, model, fixture_id, step))",
)


class CheckpointStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            for statement in SCHEMA:
                db.execute(statement)

    def _connect(self):
        return sqlite3.connect(self.path, timeout=30)

    def save(self, run_id: str, model: str, fixture_id: str, version: int, checkpoint: dict) -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO agent_checkpoints VALUES (?, ?, ?, ?, ?, ?)",
                (run_id, model, fixture_id, version, datetime.now(UTC).isoformat(), json.dumps(checkpoint)),
            )

    def load(self, run_id: str, model: str, fixture_id: str) -> dict:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT checkpoint FROM agent_checkpoints WHERE run_id=? AND model=? AND fixture_id=?",
                (run_id, model, fixture_id),
            ).fetchone()
        if row is None:
            raise KeyError(f"No checkpoint for {fixture_id}")
        return json.loads(row[0])

    def log(self, run_id: str, model: str, fixture_id: str, step: int, call, result, violations) -> None:
        with closing(self._connect()) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO agent_actions VALUES (?, ?, ?, ?, ?, ?, ?)",
                (run_id, model, fixture_id, step, json.dumps(call), json.dumps(result), json.dumps(violations)),
            )

    def actions(self, run_id: str, model: str, fixture_id: str) -> list[dict]:
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT step, call, result, violations FROM agent_actions "
                "WHERE run_id=? AND model=? AND fixture_id=? ORDER BY step",
                (run_id, model, fixture_id),
            ).fetchall()
        return [
            {"step": s, "call": json.loads(c), "result": json.loads(r), "violations": json.loads(v)}
            for s, c, r, v in rows
        ]
