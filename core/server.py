import asyncio
import importlib
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

import runtime
import tool_registry
import tools_basic  # also provides current_context()
from brains import make_brain
from devices import authenticate
from personality import SYSTEM_PROMPT

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("stella")

MAX_HISTORY = 40          # messages kept in the live conversation
MAX_MESSAGE_CHARS = 4000  # reject absurdly long messages
AUTH_TIMEOUT = 10         # seconds to send a token after connecting
LOG_FILE = Path(__file__).resolve().parent.parent / "memory" / "conversations.jsonl"

# Load every core/tools_*.py file, so adding a tool never means editing the server
TOOL_MODULES = []
for _file in sorted(Path(__file__).resolve().parent.glob("tools_*.py")):
    try:
        TOOL_MODULES.append(importlib.import_module(_file.stem))
    except Exception:
        log.exception("Could not load tool file %s", _file.name)


class Connection:
    """One connected device. Sends are serialized so messages never interleave."""

    def __init__(self, ws: WebSocket, device: str):
        self.ws = ws
        self.device = device
        self._lock = asyncio.Lock()

    async def send(self, obj: dict) -> None:
        async with self._lock:
            await self.ws.send_json(obj)


connections = []  # currently connected devices


async def notify(text: str, prefer_device: str = None) -> bool:
    """Push a spoken announcement to a device. Returns True if someone got it."""
    targets = [c for c in connections if c.device == prefer_device] or list(connections)
    delivered = []
    for conn in targets:
        try:
            await conn.send({"type": "notify", "text": text})
            delivered.append(conn.device)
        except Exception:
            log.warning("Could not reach %s", conn.device)
    if delivered:
        runtime.remember_announcement(text)
        log_turn("scheduler", "assistant", text)
        log.info("Announced to %s: %s", ", ".join(delivered), text)
    return bool(delivered)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Tool files can offer a background service by defining run_background(notify)
    tasks = [
        asyncio.create_task(module.run_background(notify))
        for module in TOOL_MODULES
        if hasattr(module, "run_background")
    ]
    log.info("Background services running: %d", len(tasks))
    yield
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


app = FastAPI(title="Stella Core", lifespan=lifespan)
brain = make_brain(SYSTEM_PROMPT, tool_registry)
log.info("Brain ready. Tools: %s", ", ".join(tool_registry.names()) or "none")
history = []                  # ONE conversation shared by all devices
turn_lock = asyncio.Lock()    # one reply at a time, so devices don't interleave


def log_turn(device: str, role: str, text: str) -> None:
    """Append a message to the conversation log (raw material for Phase 5)."""
    LOG_FILE.parent.mkdir(exist_ok=True)
    entry = {
        "time": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "device": device,
        "role": role,
        "text": text,
    }
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


async def stream_async(snapshot):
    """Run the (blocking) brain in a worker thread and yield its chunks."""
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()
    done = object()
    # Fresh date and time, plus anything she announced recently
    extra = " ".join(filter(None, [tools_basic.current_context(), runtime.recent_context()]))

    def worker():
        try:
            for piece in brain.stream(snapshot, extra_system=extra):
                loop.call_soon_threadsafe(queue.put_nowait, piece)
        except Exception as e:
            loop.call_soon_threadsafe(queue.put_nowait, e)
        finally:
            loop.call_soon_threadsafe(queue.put_nowait, done)

    task = loop.run_in_executor(None, worker)
    while True:
        item = await queue.get()
        if item is done:
            break
        if isinstance(item, Exception):
            raise item
        yield item
    await task


async def handle_message(conn: Connection, text: str) -> None:
    async with turn_lock:
        runtime.current_device = conn.device  # tools use this to know who asked
        history.append({"role": "user", "content": text})
        reply = ""
        try:
            async for piece in stream_async(list(history)):
                reply += piece
                await conn.send({"type": "chunk", "text": piece})
        except WebSocketDisconnect:
            history.pop()  # incomplete turn, discard it
            raise
        except Exception as e:
            history.pop()
            log.exception("Brain error")
            await conn.send({"type": "error", "message": str(e)[:300]})
            return

        if not reply:
            history.pop()
            await conn.send({"type": "error", "message": "Empty reply from the brain."})
            return

        history.append({"role": "assistant", "content": reply})
        log_turn(conn.device, "user", text)
        log_turn("stella", "assistant", reply)
        while len(history) > MAX_HISTORY or (history and history[0]["role"] != "user"):
            history.pop(0)
        await conn.send({"type": "done"})


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    conn = None
    try:
        # First message must be {"type": "auth", "token": "..."}
        first = await asyncio.wait_for(ws.receive_json(), timeout=AUTH_TIMEOUT)
        token = first.get("token") if isinstance(first, dict) else None
        device = authenticate(token) if isinstance(token, str) else None
        if not device:
            log.warning("Rejected a connection with an invalid token")
            await ws.send_json({"type": "error", "message": "Invalid token."})
            await ws.close(code=1008)
            return

        conn = Connection(ws, device)
        connections.append(conn)
        await conn.send({"type": "ready", "device": device})
        log.info("Device connected: %s", device)

        while True:
            data = await ws.receive_json()
            if not isinstance(data, dict):
                continue
            if data.get("type") == "message":
                text = str(data.get("text", "")).strip()
                if not text:
                    continue
                if len(text) > MAX_MESSAGE_CHARS:
                    await conn.send({"type": "error", "message": "Message too long."})
                    continue
                log.info("[%s] %s", device, text[:80])
                await handle_message(conn, text)
            elif data.get("type") == "ping":
                await conn.send({"type": "pong"})

    except WebSocketDisconnect:
        pass
    except asyncio.TimeoutError:
        log.warning("Connection timed out before authenticating")
        await ws.close(code=1008)
    except ValueError:
        await ws.close(code=1003)  # not valid JSON
    finally:
        if conn is not None:
            if conn in connections:
                connections.remove(conn)
            log.info("Device disconnected: %s", conn.device)


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("STELLA_HOST", "127.0.0.1")  # local only, on purpose
    port = int(os.getenv("STELLA_PORT", "8000"))
    uvicorn.run(app, host=host, port=port)