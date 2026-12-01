"""State shared between the server and the tools."""
import time
from collections import deque

current_device = None  # the device whose request is being handled right now
loop = None            # the server's event loop (set at startup)
_device_call = None    # set by the server: runs an action on a device
_recent = deque(maxlen=5)


def device_call(action: str, args: dict = None) -> dict:
    """Ask the device Stella is talking through to do something, and wait for the result."""
    if _device_call is None:
        return {"error": "Device control isn't available right now."}
    return _device_call(action, args or {})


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