"""Tools for looking at and editing what Stella remembers."""
import asyncio
import logging
from datetime import datetime

import memory_store as store
import remember
import summarize
import summary_store as sums
from tool_registry import tool

log = logging.getLogger("stella.memory")


def _kept_for(days: float) -> str:
    if days <= 0:
        return "indefinitely"
    return f"about {int(days) if days == int(days) else days} days"


@tool(
    description=(
        "Say what you remember about the user from earlier conversations. Use it when they ask "
        "what you remember or know about them, or about a particular topic."
    ),
    params={
        "topic": {
            "type": "string",
            "description": "A word or phrase to look for, or 'everything' to list the most recent things.",
        }
    },
)
def recall_memories(topic: str) -> dict:
    wanted = (topic or "").strip().lower()
    if wanted in ("", "everything", "all", "anything", "me"):
        facts = store.recent(15)
    else:
        facts = remember.find(topic, 10)
    kept = _kept_for(store.retention_days())
    if not facts:
        return {"memories": [], "note": "I don't remember anything about that.", "kept_for": kept}
    return {
        "memories": [{"fact": f["text"], "learned": store.ago(f["created"])} for f in facts],
        "kept_for": kept,
    }


@tool(
    description=(
        "Look up what happened in earlier conversations with the user: what you talked about, "
        "decided or set up. Use it when they ask things like 'what did we decide about the trip?' "
        "or 'what did we talk about yesterday?'."
    ),
    params={
        "topic": {
            "type": "string",
            "description": "What to look for, such as 'trip planning', or 'recent' for the latest conversations.",
        }
    },
)
def recall_conversations(topic: str) -> dict:
    wanted = (topic or "").strip().lower()
    generic = ("", "recent", "latest", "everything", "anything", "yesterday", "today", "earlier", "last time", "before")
    items = sums.recent(5) if wanted in generic else summarize.find(topic, 4)
    kept = _kept_for(sums.keep_days())
    if not items:
        return {
            "conversations": [],
            "note": "I don't have a summary of any earlier conversation about that.",
            "kept_for": kept,
        }
    return {
        "conversations": [
            {
                "when": datetime.fromtimestamp(i["ended"]).strftime("%A %d %B") + f" ({store.ago(i['ended'])})",
                "summary": i["text"],
            }
            for i in items
        ],
        "kept_for": kept,
    }


@tool(
    description=(
        "Forget something you remember about the user. Only use this when they clearly ask you "
        "to forget or delete a memory. Say what it removed."
    ),
    params={
        "what": {
            "type": "string",
            "description": "The key words of the memory to forget, such as 'peanut allergy'.",
        }
    },
)
def forget_memory(what: str) -> dict:
    removed = store.forget(what)
    if not removed:
        return {"error": "I couldn't find a memory matching that, so nothing was removed."}
    return {"forgot": removed}


async def _step(label, fn):
    try:
        return await asyncio.to_thread(fn)
    except Exception as e:
        log.warning("Memory upkeep (%s) will retry later: %s", label, type(e).__name__)
        return 0


async def run_background(notify):
    """Every ten minutes: expire old memories, embed new ones, and summarize finished conversations."""
    while True:
        expired = await _step("cleanup", store.purge_expired) + await _step("cleanup", sums.purge_expired)
        if expired:
            log.info("Memory: %d old item(s) expired", expired)
        embedded = await _step("embedding facts", remember.embed_missing)
        if embedded:
            log.info("Memory: embedded %d fact(s)", embedded)
        await _step("summaries", summarize.summarize_pending)
        embedded = await _step("embedding summaries", summarize.embed_missing)
        if embedded:
            log.info("Memory: embedded %d summary(ies)", embedded)
        await asyncio.sleep(600)