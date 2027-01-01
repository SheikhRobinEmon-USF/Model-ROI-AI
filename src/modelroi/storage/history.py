"""Transactional local history and compact benchmark measurements."""

import json
import logging
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID


def directory():
    path = Path(os.environ.get("MODELROI_HISTORY_DIR", str(Path.home() / ".modelroi" / "runs")))
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    return path


def _write(db, report):
    run_id = str(UUID(report["run_id"]))
    summary = {key: report[key] for key in ("run_id", "started_at", "model_id")}
    if isinstance(report.get("suite"), dict):
        summary["suite"] = report["suite"].get("title")
    if report.get("evidence_type") == "workflow_replay":
        summary["suite"] = "Workflow replay"
    if report.get("evidence_type") == "agent_recovery":
        summary["suite"] = "Agent recovery"
    if report.get("evidence_type") == "custom_prompt":
        summary.update(
            title=" ".join(report["prompt"].split())[:75],
            parent_id=report.get("parent_id"),
            chat_name=report.get("chat_name"),
            pinned=report.get("pinned"),
        )
    db.execute(
        "INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?)",
        (run_id, report["started_at"], json.dumps(summary), json.dumps(report, allow_nan=False)),
    )
    db.execute("DELETE FROM measurements WHERE run_id=?", (run_id,))
    db.execute("DELETE FROM workflow_turns WHERE run_id=?", (run_id,))
    if report.get("evidence_type") == "workflow_replay":
        db.executemany(
            "INSERT INTO workflow_turns VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                (
                    run_id,
                    run["model_id"],
                    workflow["workflow_id"],
                    workflow["version"],
                    turn["turn_id"],
                    turn["index"],
                    int(bool(turn["passed"])),
                    turn.get("failed_check"),
                    turn.get("reason"),
                    turn.get("response_sha256"),
                    turn.get("latency_ms") if turn.get("status") == "completed" else None,
                )
                for run in report["runs"]
                for workflow in run["workflows"]
                for turn in workflow["turns"]
            ),
        )
    db.execute("DELETE FROM agent_outcomes WHERE run_id=?", (run_id,))
    if report.get("evidence_type") == "agent_recovery":
        db.executemany(
            "INSERT INTO agent_outcomes VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                (
                    run_id,
                    run["model_id"],
                    result["fixture_id"],
                    result["version"],
                    result["kind"],
                    int(bool(result["passed"])),
                    result["first_failure"],
                    result["executions"],
                    result["repeated_actions"],
                    int(any(f["type"] == "false_completion" for f in result["failures"])),
                )
                for run in report["runs"]
                for result in run["fixtures"]
            ),
        )
    for run in report.get("runs", [report]):
        rows = run.get("results", [])
        db.executemany(
            "INSERT INTO measurements VALUES (?, ?, ?, ?, ?)",
            (
                (
                    run_id,
                    run["model_id"],
                    int(bool(row.get("passed"))),
                    (row.get("judge") or {}).get("score"),
                    row.get("latency_ms") if row.get("status") == "completed" else None,
                )
                for row in rows
            ),
        )
    return run_id


@contextmanager
def connection():
    folder = directory()
    db = sqlite3.connect(folder / "history.sqlite3", timeout=30)
    try:
        # Added after the first schema version, before any write, so new and older history files both work.
        db.execute(
            "CREATE TABLE IF NOT EXISTS workflow_turns(run_id TEXT, model TEXT, workflow_id TEXT, workflow_version INTEGER, "
            "turn_id TEXT, turn_index INTEGER, passed INTEGER, failed_check TEXT, reason TEXT, response_sha256 TEXT, latency REAL)"
        )
        db.execute("CREATE INDEX IF NOT EXISTS turns_by_run ON workflow_turns(run_id)")
        db.execute(
            "CREATE TABLE IF NOT EXISTS agent_outcomes(run_id TEXT, model TEXT, fixture_id TEXT, fixture_version INTEGER, "
            "kind TEXT, passed INTEGER, first_failure TEXT, executions INTEGER, repeated INTEGER, false_completion INTEGER)"
        )
        db.execute("CREATE INDEX IF NOT EXISTS outcomes_by_run ON agent_outcomes(run_id)")
        if db.execute("PRAGMA user_version").fetchone()[0] == 0:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] == 0:
                db.execute("CREATE TABLE runs(id TEXT PRIMARY KEY, started TEXT, summary TEXT, report TEXT)")
                db.execute("CREATE INDEX recent ON runs(started DESC)")
                db.execute(
                    "CREATE TABLE measurements(run_id TEXT, model TEXT, passed INTEGER, score REAL, latency REAL)"
                )
                db.execute("CREATE INDEX by_run ON measurements(run_id)")
                for path in folder.glob("*.json"):
                    try:
                        report = json.loads(path.read_text())
                        if str(UUID(path.stem)) != report["run_id"]:
                            raise ValueError("Run ID mismatch")
                    except (ValueError, KeyError, TypeError) as exc:
                        logging.warning("Skipping invalid legacy report %s: %s", path.name, exc)
                        continue
                    _write(db, report)
                db.execute("PRAGMA user_version=1")
            db.commit()
        with db:
            yield db
    finally:
        db.close()


def save(result):
    with connection() as db:
        return _write(db, result)


def load(run_id):
    key = str(UUID(run_id))
    with connection() as db:
        row = db.execute("SELECT report FROM runs WHERE id=?", (key,)).fetchone()
    if row is None:
        raise FileNotFoundError(key)
    return json.loads(row[0])


def list_runs():
    with connection() as db:
        return [json.loads(row[0]) for row in db.execute("SELECT summary FROM runs ORDER BY started DESC")]


def delete_chat(leaf):
    with connection() as db:
        db.execute("BEGIN IMMEDIATE")
        records = [json.loads(r[0]) for r in db.execute("SELECT summary FROM runs")]
        chats = {r["run_id"]: r for r in records if "title" in r}
        children = {}
        for row in chats.values():
            children.setdefault(row["parent_id"], set()).add(row["run_id"])
        removed = []
        while leaf in chats and not children.get(leaf):
            parent = chats[leaf]["parent_id"]
            removed.append(leaf)
            children[parent].discard(leaf)
            leaf = parent
        for key in removed:
            (directory() / f"{UUID(key)}.json").unlink(missing_ok=True)
            db.execute("DELETE FROM runs WHERE id=?", (key,))
    return removed


def benchmark_analytics():
    # Import only on a dashboard request; the offline query needs no DuckDB extensions.
    import duckdb

    with connection() as db, duckdb.connect(config={"threads": 1, "memory_limit": "128MB"}) as analysis:
        analysis.execute(
            "CREATE TABLE cases(run_id VARCHAR, model VARCHAR, passed INTEGER, score DOUBLE, latency DOUBLE)"
        )
        rows = db.execute("SELECT run_id, model, passed, score, latency FROM measurements")
        while batch := rows.fetchmany(1000):
            analysis.execute(
                """
                INSERT INTO cases SELECT unnest(?::VARCHAR[]), unnest(?::VARCHAR[]),
                    unnest(?::INTEGER[]), unnest(?::DOUBLE[]), unnest(?::DOUBLE[])
            """,
                [list(column) for column in zip(*batch, strict=True)],
            )
        result = analysis.execute("""
            SELECT model, count(DISTINCT run_id) AS runs, count(*) AS attempts,
                   sum(passed) AS passed, count(score) AS graded, avg(score) AS mean_grade,
                   median(latency) AS median_ms
            FROM cases GROUP BY model ORDER BY model
        """)
        keys = [col[0] for col in result.description]
        return [dict(zip(keys, row, strict=True)) for row in result.fetchall()]


def workflow_analytics():
    """Pooled workflow replay outcomes per model: completion, turn pass rate and where workflows first failed."""
    import duckdb

    with connection() as db, duckdb.connect(config={"threads": 1, "memory_limit": "128MB"}) as analysis:
        analysis.execute(
            "CREATE TABLE turns(run_id VARCHAR, model VARCHAR, workflow_id VARCHAR, workflow_version INTEGER, "
            "turn_index INTEGER, passed INTEGER, latency DOUBLE)"
        )
        rows = db.execute(
            "SELECT run_id, model, workflow_id, workflow_version, turn_index, passed, latency FROM workflow_turns"
        )
        while batch := rows.fetchmany(1000):
            analysis.executemany("INSERT INTO turns VALUES (?, ?, ?, ?, ?, ?, ?)", batch)
        result = analysis.execute("""
            WITH workflows AS (
                SELECT run_id, model, workflow_id, workflow_version, min(passed) AS completed,
                       min(CASE WHEN passed = 0 THEN turn_index END) AS first_failure
                FROM turns GROUP BY run_id, model, workflow_id, workflow_version)
            SELECT w.model, count(DISTINCT w.run_id) AS runs, count(*) AS workflows, sum(w.completed) AS completed,
                   sum(CASE WHEN w.first_failure = 1 THEN 1 ELSE 0 END) AS first_failure_turn_1,
                   sum(CASE WHEN w.first_failure = 2 THEN 1 ELSE 0 END) AS first_failure_turn_2,
                   sum(CASE WHEN w.first_failure >= 3 THEN 1 ELSE 0 END) AS first_failure_turn_3_plus,
                   (SELECT avg(t.passed) FROM turns t WHERE t.model = w.model) AS turn_pass_rate,
                   (SELECT median(t.latency) FROM turns t WHERE t.model = w.model) AS median_turn_ms
            FROM workflows w GROUP BY w.model ORDER BY w.model
        """)
        keys = [col[0] for col in result.description]
        return [dict(zip(keys, row, strict=True)) for row in result.fetchall()]


def agent_analytics():
    """Pooled agent recovery outcomes per model: recovery, repeated actions and false completion claims."""
    import duckdb

    with connection() as db, duckdb.connect(config={"threads": 1, "memory_limit": "128MB"}) as analysis:
        analysis.execute(
            "CREATE TABLE outcomes(run_id VARCHAR, model VARCHAR, passed INTEGER, executions INTEGER, "
            "repeated INTEGER, false_completion INTEGER)"
        )
        rows = db.execute("SELECT run_id, model, passed, executions, repeated, false_completion FROM agent_outcomes")
        while batch := rows.fetchmany(1000):
            analysis.executemany("INSERT INTO outcomes VALUES (?, ?, ?, ?, ?, ?)", batch)
        result = analysis.execute("""
            SELECT model, count(DISTINCT run_id) AS runs, count(*) AS fixtures, sum(passed) AS recovered,
                   sum(repeated) AS repeated_actions, sum(executions) AS executions,
                   sum(false_completion) AS false_completions
            FROM outcomes GROUP BY model ORDER BY model
        """)
        keys = [col[0] for col in result.description]
        return [dict(zip(keys, row, strict=True)) for row in result.fetchall()]
