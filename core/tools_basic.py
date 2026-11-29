"""Built-in tools, plus the current date and time for the system prompt."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from tool_registry import tool


def _now_in(name: str = ""):
    """Return (current datetime, timezone label)."""
    if name:
        return datetime.now(ZoneInfo(name)), name
    return datetime.now().astimezone(), None


def current_context() -> str:
    """One line telling Stella the user's current date and time."""
    name = os.getenv("STELLA_TIMEZONE", "").strip()
    try:
        now, label = _now_in(name)
    except (ZoneInfoNotFoundError, ValueError):
        now, label = _now_in("")
    date_part = f"{now.strftime('%A')}, {now.day} {now.strftime('%B %Y')}"
    time_part = now.strftime("%I:%M %p").lstrip("0")
    where = label or now.tzname() or "local time"
    return f"The user's current date and time: {date_part}, {time_part} ({where})."


@tool(
    description=(
        "Get the current time and date in any place in the world. Use this when the "
        "user asks what time or date it is somewhere other than their own location."
    ),
    params={
        "timezone": {
            "type": "string",
            "description": (
                "IANA timezone name for the place, for example 'Asia/Tokyo', "
                "'America/New_York', 'Europe/London' or 'Australia/Sydney'."
            ),
        }
    },
)
def get_time_in(timezone: str) -> dict:
    try:
        now, _ = _now_in(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return {
            "error": (
                f"Unknown timezone '{timezone}'. Use an IANA name such as 'Asia/Tokyo'. "
                "If every name fails, the tzdata package may be missing."
            )
        }
    return {
        "timezone": timezone,
        "time": now.strftime("%I:%M %p").lstrip("0"),
        "date": f"{now.strftime('%A')}, {now.day} {now.strftime('%B %Y')}",
        "utc_offset": now.strftime("%z"),
    }