"""State shared between the server and the tools."""
import time
from collections import deque

current_device = None  # the device whose request is being handled right now
_recent = deque(maxlen=5)


def remember_announcement(text: str) -> None:
    _recent.append((time.time(), text))


def recent_context() -> str:
    """Tell the model what Stella announced out loud recently."""
    cutoff = time.time() - 600
    items = [text for stamp, text in _recent if stamp >= cutoff]
    if not items:
        return ""
    return (
        "Things you announced out loud in the last few minutes (the user may be "
        "replying to them): " + " | ".join(items)
    )