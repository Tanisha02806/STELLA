"""Play a requested song or video on YouTube, on whichever device asked."""
import yt_dlp

import runtime
from tool_registry import tool


def _search(query: str):
    """The first YouTube result as (title, url), or None."""
    options = {"quiet": True, "no_warnings": True, "extract_flat": True, "socket_timeout": 10}
    with yt_dlp.YoutubeDL(options) as ydl:
        entries = ydl.extract_info(f"ytsearch1:{query}", download=False).get("entries") or []
    if not entries:
        return None
    return entries[0].get("title", query), f"https://www.youtube.com/watch?v={entries[0]['id']}"


@tool(
    description=(
        "Play a song, music or video that the user names, using YouTube, on the device they "
        "are talking on. Use this, not open_website, when they ask to play something. To "
        "pause or skip what is already playing, use media_control instead. If the result "
        "says a button needs tapping, tell the user to tap Play."
    ),
    params={"query": {"type": "string", "description": "Song or video, with the artist if known."}},
)
def play_on_youtube(query: str) -> dict:
    found = _search(query)
    if not found:
        return {"error": f"I found nothing on YouTube for '{query}'."}
    title, url = found
    result = runtime.device_call("open_website", {"url": url, "title": title})
    if "error" in result:
        return result
    return {**result, "title": title}
