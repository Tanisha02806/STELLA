"""Tools for looking at and editing what Stella remembers."""
import asyncio
import logging

import memory_store as store
from tool_registry import tool

log = logging.getLogger("stella.memory")


def _kept_for() -> str:
    days = store.retention_days()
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
        facts = store.search(topic, 10)
    if not facts:
        return {"memories": [], "note": "I don't remember anything about that.", "kept_for": _kept_for()}
    return {
        "memories": [{"fact": f["text"], "learned": store.ago(f["created"])} for f in facts],
        "kept_for": _kept_for(),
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


async def run_background(notify):
    """Clear out memories older than the retention period, once an hour."""
    while True:
        try:
            count = await asyncio.to_thread(store.purge_expired)
            if count:
                log.info("Memory: %d old fact(s) expired", count)
        except Exception:
            log.exception("Memory cleanup failed")
        await asyncio.sleep(3600)