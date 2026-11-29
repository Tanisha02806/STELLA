"""Timers and reminders. They survive restarts and are announced out loud."""
import asyncio
import json
import logging
import os
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import runtime
from tool_registry import tool

log = logging.getLogger("stella.reminders")

FILE = Path(__file__).resolve().parent.parent / "memory" / "reminders.json"
MAX_ITEMS = 50

_lock = threading.Lock()
_state = {"next_id": 1, "items": []}


def _load() -> None:
    if not FILE.exists():
        return
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        _state["next_id"] = int(data.get("next_id", 1))
        _state["items"] = list(data.get("items", []))
    except Exception:
        log.exception("Could not read %s, keeping a copy and starting empty", FILE.name)
        try:
            FILE.replace(FILE.with_suffix(".bad"))
        except OSError:
            pass


def _save() -> None:
    """Write to disk (callers hold the lock)."""
    FILE.parent.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(_state, indent=2), encoding="utf-8")
    tmp.replace(FILE)


_load()


# ---------- time helpers ----------
def _tz():
    name = os.getenv("STELLA_TIMEZONE", "").strip()
    if name:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return datetime.now().astimezone().tzinfo


def _clock(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def _when(ts: float) -> str:
    tz = _tz()
    dt = datetime.fromtimestamp(ts, tz)
    days = (dt.date() - datetime.now(tz).date()).days
    if days == 0:
        return f"today at {_clock(dt)}"
    if days == 1:
        return f"tomorrow at {_clock(dt)}"
    if 1 < days < 7:
        return f"{dt.strftime('%A')} at {_clock(dt)}"
    return f"{dt.strftime('%A')} {dt.day} {dt.strftime('%B')} at {_clock(dt)}"


def _span(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    parts = []
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60), ("second", 1)):
        n, s = divmod(s, size)
        if n:
            parts.append(f"{n} {unit}{'s' if n != 1 else ''}")
    return " and ".join(parts[:2]) or "0 seconds"


# ---------- storage ----------
def _add(due: float, announcement: str) -> dict:
    with _lock:
        if len(_state["items"]) >= MAX_ITEMS:
            raise ValueError("There are too many pending reminders already.")
        item = {
            "id": _state["next_id"],
            "due": due,
            "announcement": announcement,
            "device": runtime.current_device,
            "created": time.time(),
        }
        _state["next_id"] += 1
        _state["items"].append(item)
        _save()
        return dict(item)


def _remove(item_id: int) -> bool:
    with _lock:
        before = len(_state["items"])
        _state["items"] = [i for i in _state["items"] if i["id"] != item_id]
        changed = len(_state["items"]) != before
        if changed:
            _save()
        return changed


def _due_items() -> list:
    now = time.time()
    with _lock:
        return [dict(i) for i in _state["items"] if i["due"] <= now]


def _clean(text: str, fallback: str) -> str:
    text = " ".join(str(text or "").split())[:200]
    return text or fallback


# ---------- tools ----------
@tool(
    description=(
        "Start a countdown timer, or remind the user of something after a delay, for "
        "example 'set a ten minute timer' or 'remind me in 20 minutes to check the oven'. "
        "Stella will say the announcement out loud when time is up."
    ),
    params={
        "seconds": {
            "type": "integer",
            "description": "How long to wait, in seconds. Convert minutes and hours (10 minutes is 600).",
        },
        "announcement": {
            "type": "string",
            "description": (
                "The exact words Stella says aloud when it goes off, in her own voice, "
                "for example 'Your pasta timer is done' or 'Time to check the oven'. "
                "Under 15 words."
            ),
        },
    },
)
def set_timer(seconds: int, announcement: str) -> dict:
    try:
        seconds = int(seconds)
    except (TypeError, ValueError):
        return {"error": "The number of seconds must be a whole number."}
    if not 1 <= seconds <= 7 * 86400:
        return {"error": "A timer must be between 1 second and 7 days."}
    due = time.time() + seconds
    try:
        item = _add(due, _clean(announcement, "Your timer is done."))
    except ValueError as e:
        return {"error": str(e)}
    return {"id": item["id"], "goes_off_in": _span(seconds), "goes_off_at": _when(due)}


@tool(
    description=(
        "Set a reminder for a specific date and time, for example 'remind me tomorrow at "
        "9 AM to call mom'. Stella will say the announcement out loud at that time."
    ),
    params={
        "when": {
            "type": "string",
            "description": (
                "The date and time, as 'YYYY-MM-DD HH:MM' on a 24-hour clock in the "
                "user's local time. Work it out from the current date and time you were given."
            ),
        },
        "announcement": {
            "type": "string",
            "description": "The exact words Stella says aloud at that time, in her own voice. Under 15 words.",
        },
    },
)
def set_reminder(when: str, announcement: str) -> dict:
    try:
        dt = datetime.fromisoformat(str(when).strip())
    except ValueError:
        return {"error": "I couldn't read that time. Use the format 'YYYY-MM-DD HH:MM'."}
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_tz())
    due = dt.timestamp()
    now = time.time()
    if due < now - 30:
        return {"error": "That time has already passed. Ask the user for a time in the future."}
    if due > now + 366 * 86400:
        return {"error": "That's more than a year away, which is too far ahead."}
    try:
        item = _add(due, _clean(announcement, "This is your reminder."))
    except ValueError as e:
        return {"error": str(e)}
    return {"id": item["id"], "goes_off_in": _span(due - now), "goes_off_at": _when(due)}


@tool(description="List the user's pending timers and reminders, soonest first.")
def list_reminders() -> dict:
    now = time.time()
    with _lock:
        items = sorted(_state["items"], key=lambda i: i["due"])
        rows = [
            {
                "id": i["id"],
                "goes_off_in": _span(i["due"] - now) if i["due"] > now else "now",
                "goes_off_at": _when(i["due"]),
                "announcement": i["announcement"],
            }
            for i in items
        ]
    return {"count": len(rows), "reminders": rows}


@tool(
    description=(
        "Cancel one timer or reminder by its id. If you don't know the id, call "
        "list_reminders first."
    ),
    params={"reminder_id": {"type": "integer", "description": "The id from list_reminders."}},
)
def cancel_reminder(reminder_id: int) -> dict:
    try:
        rid = int(reminder_id)
    except (TypeError, ValueError):
        return {"error": "The id must be a whole number."}
    if _remove(rid):
        return {"cancelled": rid}
    return {"error": f"There is no timer or reminder with id {rid}."}


@tool(description="Cancel every pending timer and reminder.")
def cancel_all_reminders() -> dict:
    with _lock:
        count = len(_state["items"])
        _state["items"] = []
        _save()
    return {"cancelled_count": count}


# ---------- the scheduler: the server starts this when it boots ----------
async def run_background(notify):
    """Check the clock every second and announce whatever is due."""
    log.info("Reminder scheduler started (%d pending)", len(_state["items"]))
    while True:
        try:
            for item in _due_items():
                text = item["announcement"]
                if time.time() - item["due"] > 90:
                    text = "Sorry, this one is a bit late. " + text
                if await notify(text, item.get("device")):
                    _remove(item["id"])
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Reminder scheduler error")
        await asyncio.sleep(1)