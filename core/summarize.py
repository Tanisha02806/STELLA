"""Turns finished conversations from the log into short summaries Stella can recall later."""
import json
import logging
import os
import re
import time
from datetime import datetime
from pathlib import Path

import embed
import memory_store as store
import remember
import summary_store as sums
from personality import USER_NAME

log = logging.getLogger("stella.memory")

LOG_FILE = Path(__file__).resolve().parent.parent / "memory" / "conversations.jsonl"
SESSION_GAP = 45 * 60  # a pause this long ends one conversation
MIN_USER_TURNS = 2     # shorter than this is just a command, not worth a summary
MAX_PER_RUN = 10       # summaries made per run, so a big backlog never floods the API

PROMPT = """You write the memory of a voice assistant called Stella. Below is one conversation between her and {USER}, which started on {DATE}.

Write a summary of 2 to 4 plain sentences, in the past tense, naming specifics: what {USER} asked about, what was decided or found out, what was set up (reminders, notes, lists), and anything left unfinished. Keep names, dates, numbers and places. Leave out passwords, card numbers and other secrets. Skip routine commands (opening an app, changing volume) unless they matter.

If the conversation holds nothing worth remembering later (only routine commands, greetings or noise), use an empty summary.

Conversation:
{TRANSCRIPT}

Reply with JSON only, like {"summary": "..."}."""


def min_score() -> float:
    try:
        return float(os.getenv("STELLA_SUMMARY_MIN_SCORE", "0.5"))
    except ValueError:
        return 0.5


def _read_log(since: float) -> list:
    """Log entries newer than `since`, as (timestamp, role, text), oldest first."""
    entries = []
    if not LOG_FILE.exists():
        return entries
    with LOG_FILE.open(encoding="utf-8") as f:
        for line in f:
            try:
                entry = json.loads(line)
                stamp = datetime.fromisoformat(entry["time"]).timestamp()
                text = str(entry.get("text") or "").strip()
                role = entry.get("role")
            except (ValueError, KeyError, TypeError, AttributeError):
                continue
            if stamp > since and text:
                entries.append((stamp, role, text))
    entries.sort(key=lambda item: item[0])
    return entries


def _sessions(entries: list) -> list:
    sessions, current = [], []
    for item in entries:
        if current and item[0] - current[-1][0] > SESSION_GAP:
            sessions.append(current)
            current = []
        current.append(item)
    if current:
        sessions.append(current)
    return sessions


def _summarize(session: list) -> str:
    from google.genai import types

    lines = []
    for _, role, text in session:
        speaker = USER_NAME if role == "user" else "Stella"
        lines.append(f"{speaker}: {text[:500]}")
    transcript = "\n".join(lines)[:12000]
    prompt = (
        PROMPT.replace("{USER}", USER_NAME)
        .replace("{DATE}", datetime.fromtimestamp(session[0][0]).strftime("%A %d %B %Y, %H:%M"))
        .replace("{TRANSCRIPT}", transcript)
    )
    model = os.getenv("STELLA_MEMORY_MODEL") or os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    response = remember._get_client().models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0),
    )
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (response.text or "").strip())
    data = json.loads(raw)
    summary = data.get("summary") if isinstance(data, dict) else ""
    return summary.strip() if isinstance(summary, str) else ""


def summarize_pending() -> int:
    """Summarize finished conversations that don't have a summary yet. Returns how many were stored.

    If Gemini fails, the error is raised and the same conversation is retried next time."""
    days = sums.keep_days()
    floor = 0.0 if days <= 0 else time.time() - days * 86400
    since = max(float(sums.get_meta("summarized_until", "0")), floor)
    now = time.time()
    finished = [s for s in _sessions(_read_log(since)) if s[-1][0] < now - SESSION_GAP]

    stored = 0
    for session in finished[:MAX_PER_RUN]:
        started, ended = session[0][0], session[-1][0]
        user_turns = sum(1 for _, role, _ in session if role == "user")
        if user_turns >= MIN_USER_TURNS:
            text = _summarize(session)
            if text and store.looks_secret(text):
                log.info("Memory: a summary looked like it held a secret, so it was dropped")
            elif text:
                sums.add_summary(started, ended, text)
                stored += 1
                log.info("Memory: summary + %s", text[:120])
        sums.set_meta("summarized_until", ended)
    return stored


def embed_missing() -> int:
    total = 0
    for _ in range(20):
        rows = sums.missing_embeddings(50)
        if not rows:
            break
        vectors = embed.embed([r["text"] for r in rows])
        sums.save_embeddings([(r["id"], v) for r, v in zip(rows, vectors)])
        total += len(rows)
    return total


def find(query: str, limit: int = 3) -> list:
    """Summaries relevant to a query: by meaning when Gemini is reachable, plus keyword matches."""
    results = []
    try:
        vector = embed.embed([query], query=True)[0]
        results = sums.semantic_search(vector, limit, min_score())
    except Exception as e:
        log.warning("Summary search by meaning unavailable (%s), using keywords only", type(e).__name__)
    seen = {r["id"] for r in results}
    for row in sums.text_search(query, limit):
        if row["id"] not in seen:
            results.append(row)
            seen.add(row["id"])
    return results[:limit]