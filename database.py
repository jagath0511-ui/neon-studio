"""Pure-Python SQLite store with revision history and 1-click undo."""
import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

from schema import create_empty_document, new_id, now_iso

DEFAULT_DB = Path(__file__).resolve().parent / "neon_studio.db"


class StudioDB:
    def __init__(self, db_path: Optional[Path] = None) -> None:
        self.db_path = Path(db_path) if db_path else DEFAULT_DB
        self._init()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path))
        c.row_factory = sqlite3.Row
        return c

    def _init(self) -> None:
        with self._conn() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    aspect_ratio TEXT NOT NULL,
                    doc_json TEXT NOT NULL,
                    revision INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS revisions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    summary TEXT NOT NULL,
                    doc_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_rev_proj ON revisions(project_id, revision DESC);
                """
            )

    def create_project(self, name: str, aspect_ratio: str = "9:16") -> Dict[str, Any]:
        pid = new_id("proj")
        doc = create_empty_document(pid, name, aspect_ratio)
        raw = json.dumps(doc)
        ts = doc["created_at"]
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO projects (id, name, aspect_ratio, doc_json, revision, created_at, updated_at) VALUES (?, ?, ?, ?, 1, ?, ?)",
                (pid, doc["name"], doc["aspect_ratio"], raw, ts, ts),
            )
            conn.execute(
                "INSERT INTO revisions (project_id, revision, summary, doc_json, created_at) VALUES (?, 1, ?, ?, ?)",
                (pid, "Project created", raw, ts),
            )
        doc["revision"] = 1
        return doc

    def list_projects(self) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT id, name, aspect_ratio, revision, created_at, updated_at FROM projects ORDER BY updated_at DESC"
                ).fetchall()
            ]

    def get_project(self, project_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT doc_json, revision FROM projects WHERE id = ?", (project_id,)).fetchone()
            if not row:
                return None
            doc = json.loads(row["doc_json"])
            doc["revision"] = row["revision"]
            return doc

    def save_project(self, project_id: str, doc: Dict[str, Any], summary: str) -> Dict[str, Any]:
        with self._conn() as conn:
            row = conn.execute("SELECT revision FROM projects WHERE id = ?", (project_id,)).fetchone()
            if not row:
                raise KeyError(f"Project not found: {project_id}")
            rev = int(row["revision"]) + 1
            ts = now_iso()
            doc["updated_at"] = ts
            doc["revision"] = rev
            raw = json.dumps(doc)
            conn.execute(
                "UPDATE projects SET name=?, aspect_ratio=?, doc_json=?, revision=?, updated_at=? WHERE id=?",
                (doc["name"], doc["aspect_ratio"], raw, rev, ts, project_id),
            )
            conn.execute(
                "INSERT INTO revisions (project_id, revision, summary, doc_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (project_id, rev, summary, raw, ts),
            )
        return doc

    def list_revisions(self, project_id: str) -> List[Dict[str, Any]]:
        with self._conn() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT revision, summary, created_at FROM revisions WHERE project_id = ? ORDER BY revision DESC LIMIT 30",
                    (project_id,),
                ).fetchall()
            ]

    def undo(self, project_id: str) -> Dict[str, Any]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT revision, doc_json FROM revisions WHERE project_id = ? ORDER BY revision DESC LIMIT 2",
                (project_id,),
            ).fetchall()
            if not rows:
                raise KeyError(f"Project not found: {project_id}")
            if len(rows) < 2:
                return json.loads(rows[0]["doc_json"])
            prev = json.loads(rows[1]["doc_json"])
        return self.save_project(project_id, prev, summary=f"Undo to rev {rows[1]['revision']}")
