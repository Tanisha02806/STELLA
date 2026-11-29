"""Notes and to-do lists, saved to disk."""
import difflib
import json
import logging
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from tool_registry import tool

log = logging.getLogger("stella.notes")

MEMORY = Path(os.getenv("STELLA_MEMORY_DIR") or (Path(__file__).resolve().parent.parent / "memory"))
MAX_NOTES = 500
MAX_TODOS = 300


class Store:
    """A small JSON file holding {"next_id": n, "items": [...]}."""

    def __init__(self, filename: str):
        self.path = MEMORY / filename
        self.lock = threading.RLock()
        self.next_id = 1
        self.items = []
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.next_id = int(data.get("next_id", 1))
            self.items = list(data.get("items", []))
        except Exception:
            log.exception("Could not read %s, keeping a copy and starting empty", self.path.name)
            try:
                self.path.replace(self.path.with_suffix(".bad"))
            except OSError:
                pass

    def save(self) -> None:
        MEMORY.mkdir(exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        payload = {"next_id": self.next_id, "items": self.items}
        tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def new_id(self) -> int:
        item_id = self.next_id
        self.next_id += 1
        return item_id


NOTES = Store("notes.json")
TODOS = Store("todos.json")


# ---------- helpers ----------
def _tz():
    name = os.getenv("STELLA_TIMEZONE", "").strip()
    if name:
        try:
            return ZoneInfo(name)
        except Exception:
            pass
    return datetime.now().astimezone().tzinfo


def _day_label(ts: float) -> str:
    tz = _tz()
    dt = datetime.fromtimestamp(ts, tz)
    days = (datetime.now(tz).date() - dt.date()).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return dt.strftime("%A")
    return f"{dt.day} {dt.strftime('%B')}"


STOP = {
    "the", "a", "an", "my", "me", "i", "is", "are", "was", "of", "to", "for", "and",
    "about", "on", "in", "it", "that", "this", "what", "did", "do", "you", "please",
    "note", "notes", "list", "item", "task",
}

LIST_NOISE = {
    "list", "lists", "my", "the", "a", "an", "for", "today", "tonight",
    "tomorrow", "please", "new", "our", "of",
}


def _norm(text) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", str(text or "").lower()).split())


def _words(text) -> list:
    return [w for w in _norm(text).split() if w not in STOP]


def _find(items: list, query: str, key: str = "task") -> list:
    """Return the items that best match a spoken description."""
    q = _norm(query)
    if not q or not items:
        return []
    exact = [i for i in items if _norm(i[key]) == q]
    if exact:
        return exact
    contains = [i for i in items if q in _norm(i[key])]
    if contains:
        return contains
    qw = _words(query)
    if qw:
        every = [i for i in items if all(w in _norm(i[key]) for w in qw)]
        if every:
            return every
    pairs = [(_norm(i[key]), i) for i in items]
    close = difflib.get_close_matches(q, [p[0] for p in pairs], n=3, cutoff=0.6)
    return [i for text, i in pairs if text in close]


def _list_key(name) -> str:
    """Turn a spoken list name into a short key: 'my shopping list' -> 'shopping'."""
    joined = _norm(name)
    if not joined or re.search(r"\bto ?do\b|\btodos?\b|\btasks?\b", joined):
        return "to-do"
    words = [w for w in joined.split() if w not in LIST_NOISE]
    if any(w in ("shopping", "grocery", "groceries") for w in words):
        return "shopping"
    return " ".join(words) or "to-do"


def _list_filter(list_name):
    """The existing list a spoken name refers to, or None meaning 'every list'."""
    if not (list_name or "").strip():
        return None
    key = _list_key(list_name)
    with TODOS.lock:
        existing = {i["list"] for i in TODOS.items}
    if key in existing:
        return key
    wanted = set(key.replace("-", " ").split())
    for name in sorted(existing):
        if wanted & set(name.replace("-", " ").split()):
            return name
    return None


# ---------- notes ----------
@tool(
    description=(
        "Save a note for the user. Use this ONLY when they clearly ask for it, with words like "
        "'note that', 'write down', 'make a note' or 'remember that' followed by something to keep."
    ),
    params={
        "text": {
            "type": "string",
            "description": "The note itself, written clearly in one or two short sentences.",
        }
    },
)
def add_note(text: str) -> dict:
    text = " ".join(str(text or "").split())[:1000]
    if not text:
        return {"error": "There was nothing to save."}
    with NOTES.lock:
        if len(NOTES.items) >= MAX_NOTES:
            return {"error": "The notes are full. Some old ones need deleting first."}
        NOTES.items.append({"id": NOTES.new_id(), "text": text, "created": time.time()})
        NOTES.save()
        return {"saved": text, "total_notes": len(NOTES.items)}


@tool(
    description=(
        "Look through the user's saved notes. Use this when they ask what they noted or "
        "told you earlier, or ask about something they may have asked you to write down. "
        "With no query it returns the most recent notes."
    ),
    params={
        "query": {
            "type": "string",
            "description": "A few keywords to look for, such as 'wifi' or 'dentist'. Leave empty for the latest notes.",
        }
    },
    required=[],
)
def search_notes(query: str = "") -> dict:
    with NOTES.lock:
        qw = _words(query)
        if qw:
            scored = []
            for n in NOTES.items:
                text = _norm(n["text"])
                score = sum(1 for w in qw if w in text)
                if score:
                    scored.append((score, n["created"], n))
            scored.sort(key=lambda t: (t[0], t[1]), reverse=True)
            found = [n for _, _, n in scored][:8]
        else:
            found = sorted(NOTES.items, key=lambda n: n["created"], reverse=True)[:8]
        rows = [{"text": n["text"], "saved": _day_label(n["created"])} for n in found]
        return {"count": len(rows), "total_notes": len(NOTES.items), "notes": rows}


@tool(
    description=(
        "Delete one saved note. Only use this when the user asks to delete or remove a note. "
        "If several notes match, nothing is deleted and the matches are returned so you can ask which one."
    ),
    params={
        "query": {
            "type": "string",
            "description": "Words from the note to delete, such as 'dentist'.",
        }
    },
)
def delete_note(query: str) -> dict:
    with NOTES.lock:
        matches = _find(NOTES.items, query, key="text")
        if not matches:
            return {"error": f"I couldn't find a note about '{query}'."}
        if len(matches) > 1:
            return {
                "error": "More than one note matches. Ask which one they mean.",
                "matches": [m["text"] for m in matches[:5]],
            }
        target = matches[0]
        NOTES.items = [n for n in NOTES.items if n is not target]
        NOTES.save()
        return {"deleted": target["text"]}


# ---------- to-do and other lists ----------
@tool(
    description=(
        "Add one or more items to the to-do list or to any other named list, such as the "
        "shopping list. Use for 'add X to my to-do list', 'add milk to the shopping list' "
        "or 'I need to renew my passport'."
    ),
    params={
        "tasks": {
            "type": "array",
            "items": {"type": "string"},
            "description": "The items to add, one string per item, kept short.",
        },
        "list_name": {
            "type": "string",
            "description": "Which list: 'to-do' for general tasks (the default), 'shopping' for groceries, or any other name the user uses.",
        },
    },
    required=["tasks"],
)
def add_todo(tasks, list_name: str = "to-do") -> dict:
    if isinstance(tasks, str):
        tasks = [tasks]
    key = _list_key(list_name)
    added, already = [], []
    with TODOS.lock:
        for raw in list(tasks or []):
            task = " ".join(str(raw).split())[:150]
            if not task:
                continue
            if any(
                i["list"] == key and not i["done"] and _norm(i["task"]) == _norm(task)
                for i in TODOS.items
            ):
                already.append(task)
                continue
            if len(TODOS.items) >= MAX_TODOS:
                if added:
                    TODOS.save()
                return {"error": "The lists are full. Some items need clearing first.", "added": added}
            TODOS.items.append(
                {
                    "id": TODOS.new_id(),
                    "task": task,
                    "list": key,
                    "done": False,
                    "created": time.time(),
                    "done_at": None,
                }
            )
            added.append(task)
        if added:
            TODOS.save()
        on_list = sum(1 for i in TODOS.items if i["list"] == key and not i["done"])
    if not added and not already:
        return {"error": "There were no items to add."}
    return {"list": key, "added": added, "already_on_the_list": already, "items_now_on_list": on_list}


@tool(
    description=(
        "Show the user's to-do list and other lists, such as the shopping list. With no "
        "list name it shows every list. Always call this when asked what is on a list, "
        "because lists can change."
    ),
    params={
        "list_name": {
            "type": "string",
            "description": "Which list to show, such as 'shopping'. Leave empty for all lists.",
        },
        "include_done": {
            "type": "boolean",
            "description": "Also show items that are already done. Default false.",
        },
    },
    required=[],
)
def show_todos(list_name: str = "", include_done: bool = False) -> dict:
    asked = (list_name or "").strip()
    key = _list_filter(list_name)
    with TODOS.lock:
        lists = {}
        for i in TODOS.items:
            if key and i["list"] != key:
                continue
            bucket = lists.setdefault(i["list"], {"open": [], "done": []})
            bucket["done" if i["done"] else "open"].append(i["task"])
        hidden = 0
        if not include_done:
            hidden = sum(len(b["done"]) for b in lists.values())
            for b in lists.values():
                b.pop("done")
        total_open = sum(len(b["open"]) for b in lists.values())
        nothing_saved = not TODOS.items
    result = {"lists": lists, "total_open": total_open}
    if hidden:
        result["completed_items_not_shown"] = hidden
    if nothing_saved:
        result["note"] = "Nothing has been saved to any list yet."
    elif asked and key is None:
        result["note"] = f"There is no list called '{asked}', so every list is shown."
    return result


@tool(
    description=(
        "Tick off an item as done, for 'I finished X', 'got the milk' or 'mark X as done'. "
        "If several items match, nothing changes and the matches are returned so you can ask which one."
    ),
    params={
        "task": {"type": "string", "description": "Words from the item, such as 'milk'."},
        "list_name": {
            "type": "string",
            "description": "Which list it is on, if the user said. Otherwise leave empty to search every list.",
        },
    },
    required=["task"],
)
def complete_todo(task: str, list_name: str = "") -> dict:
    key = _list_filter(list_name)
    with TODOS.lock:
        pool = [i for i in TODOS.items if not i["done"] and (key is None or i["list"] == key)]
        matches = _find(pool, task)
        if len(matches) == 1:
            item = matches[0]
            item["done"] = True
            item["done_at"] = time.time()
            TODOS.save()
            left = sum(1 for i in TODOS.items if i["list"] == item["list"] and not i["done"])
            return {"completed": item["task"], "list": item["list"], "left_on_that_list": left}
        if not matches:
            return {
                "error": f"Nothing open matches '{task}'.",
                "open_items": [i["task"] for i in pool][:20],
            }
        return {
            "error": "More than one item matches. Ask which one they mean.",
            "matches": [{"task": i["task"], "list": i["list"]} for i in matches[:6]],
        }


@tool(
    description=(
        "Delete an item from a list completely. Only use this when the user asks to remove "
        "or delete it. For 'I finished it' use complete_todo instead."
    ),
    params={
        "task": {"type": "string", "description": "Words from the item to remove."},
        "list_name": {
            "type": "string",
            "description": "Which list it is on, if the user said. Otherwise leave empty.",
        },
    },
    required=["task"],
)
def remove_todo(task: str, list_name: str = "") -> dict:
    key = _list_filter(list_name)
    with TODOS.lock:
        pool = [i for i in TODOS.items if key is None or i["list"] == key]
        matches = _find(pool, task)
        if len(matches) == 1:
            target = matches[0]
            TODOS.items = [i for i in TODOS.items if i is not target]
            TODOS.save()
            return {"removed": target["task"], "list": target["list"]}
        if not matches:
            return {
                "error": f"Nothing matches '{task}'.",
                "items": [i["task"] for i in pool][:20],
            }
        return {
            "error": "More than one item matches. Ask which one they mean.",
            "matches": [{"task": i["task"], "list": i["list"]} for i in matches[:6]],
        }


@tool(
    description="Clear all the items that are already ticked off, from one list or from every list.",
    params={
        "list_name": {
            "type": "string",
            "description": "Which list to tidy. Leave empty for every list.",
        }
    },
    required=[],
)
def clear_completed_todos(list_name: str = "") -> dict:
    key = _list_filter(list_name)
    with TODOS.lock:
        keep = [i for i in TODOS.items if not (i["done"] and (key is None or i["list"] == key))]
        removed = len(TODOS.items) - len(keep)
        TODOS.items = keep
        if removed:
            TODOS.save()
    return {"removed_count": removed}