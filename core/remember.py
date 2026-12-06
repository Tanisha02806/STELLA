"""Glue between the conversation and long-term memory: pick facts out of what was said, and bring them back."""
import asyncio
import json
import logging
import os
import re
from datetime import datetime

import embed
import memory_store as store
from personality import USER_NAME

log = logging.getLogger("stella.memory")

INJECT_ALL_UP_TO = 20  # while memory is small, show her all of it
MAX_PENDING = 3        # never let extraction jobs pile up


def min_score() -> float:
    """How close in meaning a fact must be to count as relevant. Raise it if she recalls unrelated things."""
    try:
        return float(os.getenv("STELLA_MEMORY_MIN_SCORE", "0.55"))
    except ValueError:
        return 0.55


# Only messages where the user talks about themselves are worth an extraction call
_FIRST_PERSON = re.compile(r"\b(?:i|i'm|i've|i'll|i'd|my|mine|me|we|we're|our)\b", re.IGNORECASE)

PROMPT = """You maintain the long-term memory of a voice assistant called Stella. Her user is {USER}.
Today is {TODAY}.

From the exchange below, pick out facts worth remembering for a week or more.

Keep:
- things {USER} said about themselves: health, allergies, family, pets, job, studies, hobbies, tastes, habits
- plans, deadlines and events
- preferences about how Stella should behave
- changes to anything already remembered

Never keep:
- questions, small talk, or commands to control the computer (open an app, change volume, set a timer)
- anything that came from Stella's reply or from web results. Only what {USER} stated.
- guesses or inferences about {USER}
- passwords, PINs, card or account numbers, or any other secret
- anything already covered by the remembered facts below

Write each fact as one short, self-contained sentence about {USER}. Turn relative dates into real dates using today's date, so "next Monday" becomes the actual date.
If a remembered fact is now outdated or contradicted, put its id in "outdated_ids" and write the new fact in "facts".

Already remembered (id: fact):
{EXISTING}

{USER} said: {SAID}
Stella replied: {REPLY}

Reply with JSON only, like {"facts": ["..."], "outdated_ids": [3]}. Use empty lists when there is nothing to keep."""

_client = None
_lock = asyncio.Lock()
_tasks = set()


def _get_client():
    global _client
    if _client is None:
        from google import genai

        _client = genai.Client()  # reads the API key from the environment, like the brain does
    return _client


# ---------- embeddings ----------
def embed_missing() -> int:
    """Give every stored fact that has no vector one. Returns how many were done."""
    total = 0
    for _ in range(20):
        rows = store.missing_embeddings(50)
        if not rows:
            break
        vectors = embed.embed([r["text"] for r in rows])
        store.save_embeddings([(r["id"], v) for r, v in zip(rows, vectors)])
        total += len(rows)
    return total


def find(query: str, limit: int = 8) -> list:
    """Facts relevant to a query: close in meaning when Gemini is reachable, plus keyword matches."""
    results = []
    try:
        vector = embed.embed([query], query=True)[0]
        results = store.semantic_search(vector, limit, min_score())
    except Exception as e:
        log.warning("Search by meaning unavailable (%s), using keywords only", type(e).__name__)
    seen = {f["id"] for f in results}
    for fact in store.search(query, limit):
        if fact["id"] not in seen:
            results.append(fact)
            seen.add(fact["id"])
    return results[:limit]


# ---------- picking facts out of conversation ----------
def _parse(raw: str) -> dict:
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw or "").strip())
    data = json.loads(raw)
    if not isinstance(data, dict):
        return {"facts": [], "outdated_ids": []}
    facts = data.get("facts")
    ids = data.get("outdated_ids")
    return {
        "facts": [f for f in facts if isinstance(f, str)] if isinstance(facts, list) else [],
        "outdated_ids": [i for i in ids if isinstance(i, int)] if isinstance(ids, list) else [],
    }


def extract(user_text: str, reply_text: str) -> dict:
    """Ask Gemini which facts to keep. Returns {'facts', 'outdated_ids', 'nearby'}. Stores nothing."""
    from google.genai import types

    nearby = find(user_text, 8) or store.recent(5)
    existing = "\n".join(f"{f['id']}: {f['text']}" for f in nearby) or "(nothing yet)"
    prompt = (
        PROMPT.replace("{USER}", USER_NAME)
        .replace("{TODAY}", datetime.now().strftime("%A %d %B %Y"))
        .replace("{EXISTING}", existing)
        .replace("{SAID}", user_text[:600])
        .replace("{REPLY}", reply_text[:400])
    )
    model = os.getenv("STELLA_MEMORY_MODEL") or os.getenv("GEMINI_MODEL") or "gemini-3.5-flash-lite"
    response = _get_client().models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0),
    )
    data = _parse(response.text)
    data["nearby"] = {f["id"]: f["text"] for f in nearby}
    return data


def process(user_text: str, reply_text: str) -> None:
    """Extract facts from one exchange and store them."""
    data = extract(user_text, reply_text)
    stale = [i for i in data["outdated_ids"] if i in data["nearby"]]
    if stale and data["facts"]:  # only retire an old fact when a new one replaces it
        store.delete_ids(stale)
        for i in stale:
            log.info("Memory: - %s", data["nearby"][i])
    for fact in data["facts"][:5]:
        outcome = store.add_fact(fact)
        if outcome == "added":
            log.info("Memory: + %s", fact)
        elif outcome == "refreshed":
            log.info("Memory: already knew %s", fact)
    try:
        embed_missing()
    except Exception as e:  # the fact is saved anyway, and gets its vector on the next try
        log.warning("Could not embed new facts yet: %s", type(e).__name__)


async def _run(user_text: str, reply_text: str) -> None:
    async with _lock:  # one extraction at a time
        try:
            await asyncio.wait_for(asyncio.to_thread(process, user_text, reply_text), 60)
        except Exception as e:
            log.warning("Memory extraction failed: %s: %s", type(e).__name__, str(e)[:200])


def schedule_extraction(user_text: str, reply_text: str) -> None:
    """Called after each finished reply. Runs in the background and never delays or breaks a reply."""
    if os.getenv("STELLA_MEMORY") == "0":
        return
    if len(user_text.split()) < 4 or not _FIRST_PERSON.search(user_text):
        return
    if len(_tasks) >= MAX_PENDING:
        return
    task = asyncio.get_running_loop().create_task(_run(user_text, reply_text))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


# ---------- bringing facts back ----------
def context_for(user_text: str) -> str:
    """The memory lines to add to the prompt for this message. Blocking, so call it from a thread."""
    try:
        total = store.live_count()
        if total == 0:
            return ""
        if total <= INJECT_ALL_UP_TO:
            facts = store.recent(INJECT_ALL_UP_TO)
        else:
            facts = find(user_text, 8)
            seen = {f["id"] for f in facts}
            facts += [f for f in store.recent(5) if f["id"] not in seen]
    except Exception:
        log.exception("Memory lookup failed")
        return ""
    if not facts:
        return ""
    lines = " | ".join(f"{f['text']} ({store.ago(f['created'])})" for f in facts)
    return (
        "Things you remember about the user from earlier conversations "
        "(use them naturally when relevant, never recite them): " + lines
    )