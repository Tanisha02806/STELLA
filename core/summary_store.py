"""Storage for conversation summaries. Uses the same database file as the facts."""
import os
import time
from contextlib import closing

import memory_store as store

SCHEMA = """
CREATE TABLE IF NOT EXISTS summaries (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    started   REAL NOT NULL,
    ended     REAL NOT NULL,
    text      TEXT NOT NULL,
    embedding BLOB
);
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def keep_days() -> float:
    """How long summaries are kept. Follows STELLA_MEMORY_DAYS unless STELLA_SUMMARY_DAYS is set. 0 means forever."""
    try:
        return float(os.getenv("STELLA_SUMMARY_DAYS", ""))
    except ValueError:
        return store.retention_days()


def _cutoff() -> float:
    days = keep_days()
    return 0.0 if days <= 0 else time.time() - days * 86400


def _connect():
    con = store._connect()
    con.executescript(SCHEMA)
    return con


def get_meta(key: str, default=None):
    with closing(_connect()) as con:
        row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_meta(key: str, value) -> None:
    with closing(_connect()) as con, con:
        con.execute(
            "INSERT INTO meta(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)),
        )


def add_summary(started: float, ended: float, text: str) -> int:
    with closing(_connect()) as con, con:
        cur = con.execute(
            "INSERT INTO summaries(started, ended, text) VALUES (?, ?, ?)",
            (started, ended, " ".join(text.split())),
        )
        return cur.lastrowid


def recent(limit: int = 5) -> list:
    with closing(_connect()) as con:
        rows = con.execute(
            "SELECT id, started, ended, text FROM summaries WHERE ended >= ? "
            "ORDER BY ended DESC LIMIT ?",
            (_cutoff(), limit),
        ).fetchall()
    return [dict(r) for r in rows]


def text_search(query: str, limit: int = 3) -> list:
    """Keyword fallback: summaries that mention the most words of the query."""
    terms = store._terms(query)
    if not terms:
        return []
    scored = []
    for row in recent(500):
        low = row["text"].lower()
        hits = sum(1 for t in terms if t in low)
        if hits:
            scored.append((hits, row["ended"], row))
    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return [row for _, _, row in scored[:limit]]


def missing_embeddings(limit: int = 50) -> list:
    with closing(_connect()) as con:
        rows = con.execute(
            "SELECT id, text FROM summaries WHERE embedding IS NULL AND ended >= ? LIMIT ?",
            (_cutoff(), limit),
        ).fetchall()
    return [dict(r) for r in rows]


def save_embeddings(pairs) -> None:
    data = [(vec.astype("float32").tobytes(), int(row_id)) for row_id, vec in pairs]
    if not data:
        return
    with closing(_connect()) as con, con:
        con.executemany("UPDATE summaries SET embedding = ? WHERE id = ?", data)


def semantic_search(query_vec, limit: int = 3, min_score: float = 0.0) -> list:
    import numpy as np

    with closing(_connect()) as con:
        rows = con.execute(
            "SELECT id, started, ended, text, embedding FROM summaries "
            "WHERE ended >= ? AND embedding IS NOT NULL",
            (_cutoff(),),
        ).fetchall()
    found = []
    for row in rows:
        vec = np.frombuffer(row["embedding"], dtype=np.float32)
        if vec.shape != query_vec.shape:
            continue
        score = float(vec @ query_vec)
        if score >= min_score:
            found.append({
                "id": row["id"], "started": row["started"], "ended": row["ended"],
                "text": row["text"], "score": score,
            })
    found.sort(key=lambda f: f["score"], reverse=True)
    return found[:limit]


def purge_expired() -> int:
    cutoff = _cutoff()
    if cutoff <= 0:
        return 0
    with closing(_connect()) as con, con:
        return con.execute("DELETE FROM summaries WHERE ended < ?", (cutoff,)).rowcount