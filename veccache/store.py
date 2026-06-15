"""SQLite storage layer for the vector response cache.

One file holds every cached vector. Rows are keyed by a digest of the
normalized request text and the model name, which makes a lookup a single
primary-key read and keeps the cache safe to share between processes.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS vectors (
    key TEXT PRIMARY KEY,
    text TEXT NOT NULL,
    model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector TEXT NOT NULL,
    created_at REAL NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_vectors_model ON vectors (model);
CREATE INDEX IF NOT EXISTS idx_vectors_created ON vectors (created_at);
"""


def normalize_text(text: str) -> str:
    """Collapse whitespace runs so formatting alone never causes a miss."""
    return " ".join(text.split())


def content_hash(text: str, model: str = "default") -> str:
    """Return the cache key for ``text`` under ``model``."""
    digest = hashlib.sha256()
    digest.update(model.encode("utf-8"))
    digest.update(b"\x00")
    digest.update(normalize_text(text).encode("utf-8"))
    return digest.hexdigest()


@dataclass(frozen=True)
class CacheEntry:
    """A single cached vector plus its bookkeeping fields."""

    key: str
    text: str
    model: str
    vector: tuple[float, ...]
    created_at: float
    hits: int

    @property
    def dim(self) -> int:
        return len(self.vector)

    def as_dict(self) -> dict:
        return {
            "key": self.key,
            "model": self.model,
            "dim": self.dim,
            "vector": list(self.vector),
            "created_at": self.created_at,
            "hits": self.hits,
        }


def _decode_vector(raw: str) -> tuple[float, ...]:
    values = json.loads(raw)
    if not isinstance(values, list):
        raise ValueError("stored vector is not a list")
    return tuple(float(value) for value in values)


class VectorCache:
    """Wrapper around a SQLite file that stores vectors by content hash."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._conn: sqlite3.Connection | None = None

    def connect(self) -> sqlite3.Connection:
        if self._conn is None:
            if str(self.path.parent) not in ("", "."):
                self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self.path))
            conn.row_factory = sqlite3.Row
            conn.executescript(SCHEMA)
            conn.execute(
                "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
                (str(SCHEMA_VERSION),),
            )
            conn.commit()
            self._conn = conn
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    def __enter__(self) -> "VectorCache":
        self.connect()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.close()
        return False

    def put(self, text, vector, model="default", created_at=None) -> CacheEntry:
        values = tuple(float(value) for value in vector)
        if not values:
            raise ValueError("vector must contain at least one value")
        key = content_hash(text, model)
        stamp = time.time() if created_at is None else float(created_at)
        conn = self.connect()
        conn.execute(
            "INSERT INTO vectors (key, text, model, dim, vector, created_at, hits) "
            "VALUES (?, ?, ?, ?, ?, ?, 0) "
            "ON CONFLICT(key) DO UPDATE SET text=excluded.text, model=excluded.model, "
            "dim=excluded.dim, vector=excluded.vector, created_at=excluded.created_at",
            (key, text, model, len(values), json.dumps(list(values)), stamp),
        )
        conn.commit()
        return CacheEntry(key, text, model, values, stamp, 0)

    def get(self, text, model="default", count_hit=True) -> CacheEntry | None:
        conn = self.connect()
        row = conn.execute(
            "SELECT * FROM vectors WHERE key = ?", (content_hash(text, model),)
        ).fetchone()
        if row is None:
            return None
        hits = row["hits"]
        if count_hit:
            conn.execute("UPDATE vectors SET hits = hits + 1 WHERE key = ?", (row["key"],))
            conn.commit()
            hits += 1
        return CacheEntry(
            row["key"], row["text"], row["model"],
            _decode_vector(row["vector"]), row["created_at"], hits,
        )

    def delete(self, text, model="default") -> bool:
        conn = self.connect()
        cursor = conn.execute("DELETE FROM vectors WHERE key = ?", (content_hash(text, model),))
        conn.commit()
        return cursor.rowcount > 0

    def stats(self) -> dict:
        conn = self.connect()
        entries = conn.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]
        oldest = conn.execute("SELECT MIN(created_at) FROM vectors").fetchone()[0]
        models = {
            row["model"]: row["n"]
            for row in conn.execute("SELECT model, COUNT(*) AS n FROM vectors GROUP BY model")
        }
        return {"entries": entries, "models": models, "oldest": oldest}

    def prune(self, older_than=None, max_entries=None) -> int:
        conn = self.connect()
        removed = 0
        if older_than is not None:
            cutoff = time.time() - float(older_than)
            cursor = conn.execute("DELETE FROM vectors WHERE created_at < ?", (cutoff,))
            removed += max(cursor.rowcount, 0)
        if max_entries is not None:
            keep = max(int(max_entries), 0)
            cursor = conn.execute(
                "DELETE FROM vectors WHERE key NOT IN ("
                "SELECT key FROM vectors ORDER BY created_at DESC LIMIT ?)",
                (keep,),
            )
            removed += max(cursor.rowcount, 0)
        conn.commit()
        return removed
