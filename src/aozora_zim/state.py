"""SQLite state: HTTP validators, content hashes, per-work fingerprints, events.

The state file is what makes runs incremental and auditable. Every cross-check
that disagrees is written to ``events`` so a run can be reviewed later.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
PRAGMA journal_mode = WAL;
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS resources (
    url            TEXT PRIMARY KEY,
    kind           TEXT NOT NULL,      -- index | xhtml | textzip | person | card
    work_id        INTEGER,
    local_path     TEXT,
    etag           TEXT,
    last_modified  TEXT,
    sha256         TEXT,
    size           INTEGER,
    status         INTEGER,            -- last HTTP status
    fetched_at     TEXT,               -- last 200 with body
    validated_at   TEXT,               -- last 200 or 304
    csv_date       TEXT,               -- date the index declared when last checked
    csv_revision   TEXT,               -- revision count the index declared
    colophon_date  TEXT,               -- newest date found in the file's colophon
    withheld       INTEGER NOT NULL DEFAULT 0, -- 1: a snapshot left the body out, the validators stay
    failures       INTEGER NOT NULL DEFAULT 0, -- failed attempts since the last 200 or 304
    retry_after    TEXT                        -- UTC date before which a failed URL is not asked for
);
CREATE INDEX IF NOT EXISTS resources_work ON resources(work_id);
CREATE TABLE IF NOT EXISTS works (
    work_id     INTEGER PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    fields      TEXT NOT NULL,         -- JSON of the fields used for diffs
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    status      TEXT NOT NULL          -- active | withdrawn
);
CREATE TABLE IF NOT EXISTS events (
    id      INTEGER PRIMARY KEY,
    run_id  TEXT NOT NULL,
    ts      TEXT NOT NULL,
    level   TEXT NOT NULL,             -- info | warn | error
    code    TEXT NOT NULL,
    work_id INTEGER,
    url     TEXT,
    detail  TEXT
);
CREATE INDEX IF NOT EXISTS events_run ON events(run_id);
CREATE TABLE IF NOT EXISTS runs (
    run_id   TEXT PRIMARY KEY,
    started  TEXT NOT NULL,
    finished TEXT,
    summary  TEXT
);
"""


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class State:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        columns = {r["name"] for r in self.db.execute("PRAGMA table_info(resources)")}
        added = {  # columns newer than some state files
            "withheld": "INTEGER NOT NULL DEFAULT 0",
            "failures": "INTEGER NOT NULL DEFAULT 0",
            "retry_after": "TEXT",
        }
        for name, decl in added.items():
            if name not in columns:
                self.db.execute(f"ALTER TABLE resources ADD COLUMN {name} {decl}")
        self.db.commit()

    def close(self) -> None:
        self.db.commit()
        self.db.close()

    def commit(self) -> None:
        self.db.commit()

    # meta ---------------------------------------------------------------
    def get_meta(self, key: str, default: Any = None) -> Any:
        row = self.db.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_meta(self, key: str, value: Any) -> None:
        self.db.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )

    # resources ------------------------------------------------------------
    def resource(self, url: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM resources WHERE url = ?", (url,)).fetchone()

    def resources(self, kind: str | None = None) -> list[sqlite3.Row]:
        if kind:
            return self.db.execute("SELECT * FROM resources WHERE kind = ?", (kind,)).fetchall()
        return self.db.execute("SELECT * FROM resources").fetchall()

    def upsert_resource(self, url: str, **fields: Any) -> None:
        cols = ["url", *fields]
        updates = ", ".join(f"{c} = excluded.{c}" for c in fields)
        self.db.execute(
            f"INSERT INTO resources({', '.join(cols)}) VALUES({', '.join('?' for _ in cols)}) "
            f"ON CONFLICT(url) DO UPDATE SET {updates}",
            (url, *fields.values()),
        )

    # works ----------------------------------------------------------------
    def works(self) -> dict[int, sqlite3.Row]:
        return {r["work_id"]: r for r in self.db.execute("SELECT * FROM works")}

    def upsert_work(self, work_id: int, fingerprint: str, fields: dict[str, Any], seen: str) -> None:
        self.db.execute(
            "INSERT INTO works(work_id, fingerprint, fields, first_seen, last_seen, status) "
            "VALUES(?, ?, ?, ?, ?, 'active') ON CONFLICT(work_id) DO UPDATE SET "
            "fingerprint = excluded.fingerprint, fields = excluded.fields, "
            "last_seen = excluded.last_seen, status = 'active'",
            (work_id, fingerprint, json.dumps(fields, ensure_ascii=False), seen, seen),
        )

    def mark_withdrawn(self, work_id: int) -> None:
        self.db.execute("UPDATE works SET status = 'withdrawn' WHERE work_id = ?", (work_id,))

    # events / runs ----------------------------------------------------------
    def event(
        self,
        run_id: str,
        level: str,
        code: str,
        *,
        work_id: int | None = None,
        url: str | None = None,
        detail: Any = None,
    ) -> None:
        if detail is not None and not isinstance(detail, str):
            detail = json.dumps(detail, ensure_ascii=False)
        self.db.execute(
            "INSERT INTO events(run_id, ts, level, code, work_id, url, detail) VALUES(?, ?, ?, ?, ?, ?, ?)",
            (run_id, now(), level, code, work_id, url, detail),
        )

    def start_run(self, run_id: str) -> None:
        self.db.execute("INSERT INTO runs(run_id, started) VALUES(?, ?)", (run_id, now()))
        self.commit()

    def finish_run(self, run_id: str, summary: dict[str, Any]) -> None:
        self.db.execute(
            "UPDATE runs SET finished = ?, summary = ? WHERE run_id = ?",
            (now(), json.dumps(summary, ensure_ascii=False), run_id),
        )
        self.commit()

    def last_run(self) -> sqlite3.Row | None:
        return self.db.execute(
            "SELECT * FROM runs WHERE finished IS NOT NULL ORDER BY started DESC LIMIT 1"
        ).fetchone()

    def run_events(self, run_id: str) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM events WHERE run_id = ? ORDER BY id", (run_id,)).fetchall()
