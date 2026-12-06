"""Long-term memory: short facts about the user, stored in SQLite with keyword and meaning-based search."""
import difflib
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS facts (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    text      TEXT NOT NULL,
    created   REAL NOT NULL,
    last_seen REAL NOT NULL
);
CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(
    text, content='facts', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER IF NOT EXISTS facts_ai AFTER INSERT ON facts BEGIN
    INSERT INTO facts_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS facts_ad AFTER DELETE ON facts BEGIN
    INSERT INTO facts_fts(facts_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
"""

# Words that carry no meaning for a search
STOP = {
    "the", "and", "for", "are", "but", "not", "you", "your", "with", "that", "this", "what",
    "was", "have", "has", "had", "can", "could", "would", "should", "does", "did", "his", "her",
    "its", "our", "about", "from", "into", "out", "any", "all", "just", "tell", "please",
    "stella", "forget", "remember", "know", "thing", "things", "stuff", "hey", "how", "when",
    "where", "who", "why", "which", "some", "there", "their", "them", "they", "then", "than",
    "been", "being", "will", "shall", "may", "might", "must", "got", "get", "want",
}

_SECRET = re.compile(
    r"password|passcode|\bpin\b|\bcvv\b|\botp\b|api[ _-]?key|secret|token|\b\d(?:[ -]?\d){11,}\b",
    re.IGNORECASE,
)


def _db_path() -> Path:
    override = os.getenv("STELLA_MEMORY_DB")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "memory" / "memory.db"


def retention_days() -> float:
    """How many days a fact is kept after it was last mentioned. 0 means forever."""
    try:
        return float(os.getenv("STELLA_MEMORY_DAYS", "7"))
    except ValueError:
        return 7.0


def _cutoff() -> float:
    days = retention_days()
    return 0.0 if days <= 0 else time.time() - days * 86400


def _connect() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    columns = {row["name"] for row in con.execute("PRAGMA table_info(facts)")}
    if "embedding" not in columns:  # upgrade a database from before embeddings existed
        try:
            con.execute("ALTER TABLE facts ADD COLUMN embedding BLOB")
            con.commit()
        except sqlite3.OperationalError:
            pass  # another connection added it first
    return con


def _norm(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9']+", text.lower()))


def looks_secret(text: str) -> bool:
    return bool(_SECRET.search(text))


def ago(stamp: float) -> str:
    secs = time.time() - stamp
    if secs < 3600:
        return "just now"
    if secs < 86400:
        hours = int(secs // 3600)
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = int(secs // 86400)
    return "yesterday" if days == 1 else f"{days} days ago"


def add_fact(text: str) -> str:
    """Store a fact. Returns 'added', 'refreshed' (already known) or 'skipped'."""
    text = " ".join(str(text).split())
    if len(text) < 8 or len(text) > 300 or looks_secret(text):
        return "skipped"
    now = time.time()
    key = _norm(text)
    with closing(_connect()) as con, con:
        rows = con.execute("SELECT id, text FROM facts WHERE last_seen >= ?", (_cutoff(),)).fetchall()
        for row in rows:
            if difflib.SequenceMatcher(None, key, _norm(row["text"])).ratio() >= 0.85:
                con.execute("UPDATE facts SET last_seen = ? WHERE id = ?", (now, row["id"]))
                return "refreshed"
        con.execute("INSERT INTO facts(text, created, last_seen) VALUES (?, ?, ?)", (text, now, now))
    return "added"


def _terms(text: str) -> list:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w for w in dict.fromkeys(words) if len(w) > 2 and w not in STOP]


def search(query: str, limit: int = 5, match_all: bool = False) -> list:
    """Find facts by keyword. match_all=True requires every word to match (used for forgetting)."""
    terms = _terms(query)[:12]
    if not terms:
        return []
    joiner = " AND " if match_all else " OR "
    match = joiner.join(f'"{t}"' for t in terms)
    with closing(_connect()) as con:
        rows = con.execute(
            "SELECT f.id, f.text, f.created FROM facts_fts "
            "JOIN facts f ON f.id = facts_fts.rowid "
            "WHERE facts_fts MATCH ? AND f.last_seen >= ? "
            "ORDER BY bm25(facts_fts) LIMIT ?",
            (match, _cutoff(), limit),
        ).fetchall()
    return [dict(r) for r in rows]


# ---------- meaning-based search ----------
def missing_embeddings(limit: int = 50) -> list:
    """Live facts that don't have a vector yet."""
    with closing(_connect()) as con:
        rows = con.execute(
            "SELECT id, text FROM facts WHERE embedding IS NULL AND last_seen >= ? LIMIT ?",
            (_cutoff(), limit),
        ).fetchall()
    return [dict(r) for r in rows]


def save_embeddings(pairs) -> None:
    """pairs is a list of (fact id, numpy vector)."""
    data = [(vec.astype("float32").tobytes(), int(fact_id)) for fact_id, vec in pairs]
    if not data:
        return
    with closing(_connect()) as con, con:
        con.executemany("UPDATE facts SET embedding = ? WHERE id = ?", data)


def semantic_search(query_vec, limit: int = 8, min_score: float = 0.0) -> list:
    """Facts closest in meaning to the query vector, best first. Each result has a 'score' (1.0 = identical)."""
    import numpy as np

    with closing(_connect()) as con:
        rows = con.execute(
            "SELECT id, text, created, embedding FROM facts WHERE last_seen >= ? AND embedding IS NOT NULL",
            (_cutoff(),),
        ).fetchall()
    found = []
    for row in rows:
        vec = np.frombuffer(row["embedding"], dtype=np.float32)
        if vec.shape != query_vec.shape:
            continue  # made with a different embedding size, ignore
        score = float(vec @ query_vec)
        if score >= min_score:
            found.append({"id": row["id"], "text": row["text"], "created": row["created"], "score": score})
    found.sort(key=lambda f: f["score"], reverse=True)
    return found[:limit]


# ---------- listing and removing ----------
def recent(limit: int = 10) -> list:
    with closing(_connect()) as con:
        rows = con.execute(
            "SELECT id, text, created FROM facts WHERE last_seen >= ? "
            "ORDER BY last_seen DESC LIMIT ?",
            (_cutoff(), limit),
        ).fetchall()
    return [dict(r) for r in rows]


def live_count() -> int:
    with closing(_connect()) as con:
        return con.execute(
            "SELECT COUNT(*) FROM facts WHERE last_seen >= ?", (_cutoff(),)
        ).fetchone()[0]


def delete_ids(ids) -> int:
    clean = []
    for i in ids:
        try:
            clean.append(int(i))
        except (TypeError, ValueError):
            pass
    if not clean:
        return 0
    marks = ",".join("?" * len(clean))
    with closing(_connect()) as con, con:
        return con.execute(f"DELETE FROM facts WHERE id IN ({marks})", clean).rowcount


def forget(query: str, limit: int = 3) -> list:
    """Delete the facts that match every word of the query. Returns what was deleted."""
    found = search(query, limit, match_all=True)
    delete_ids([f["id"] for f in found])
    return [f["text"] for f in found]


def purge_expired() -> int:
    cutoff = _cutoff()
    if cutoff <= 0:
        return 0
    with closing(_connect()) as con, con:
        return con.execute("DELETE FROM facts WHERE last_seen < ?", (cutoff,)).rowcount