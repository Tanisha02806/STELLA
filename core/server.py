import netfix  # noqa: F401
import re

import asyncio
import importlib
import itertools
import json
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

import runtime
import tool_registry
import tools_basic  # also provides current_context()
import remember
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
TURN_TIMEOUT = 90         # a whole reply must finish within this many seconds
DEVICE_TIMEOUT = 25       # seconds a device has to carry out an action
LOG_FILE = Path(__file__).resolve().parent.parent / "memory" / "conversations.jsonl"
GOODBYE = re.compile(r"(?:(?:okay|ok)[ ,]+)?(?:good[ -]?bye|bye)[ ,]+stellar?[.!]*", re.IGNORECASE)  # if the user says this, the device should hang up

# Load every core/tools_*.py file, so adding a tool never means editing the server
TOOL_MODULES = []
for _file in sorted(Path(__file__).resolve().parent.glob("tools_*.py")):
    try:
        TOOL_MODULES.append(importlib.import_module(_file.stem))
    except Exception:
        log.exception("Could not load tool file %s", _file.name)


class Connection:
    """One connected device. Sends are serialized so messages never interleave."""

    def __init__(self, ws: WebSocket, device: str, capabilities=()):
        self.ws = ws
        self.device = device
        self.capabilities = set(capabilities)  # e.g. {"device_actions"}
        self.pending = {}                      # request id -> Future awaiting the device's answer
        self.tasks = set()                     # replies currently being built for this device
        self._lock = asyncio.Lock()

    async def send(self, obj: dict) -> None:
        async with self._lock:
            await self.ws.send_json(obj)


connections = []  # currently connected devices
_request_ids = itertools.count(1)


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


async def request_device(device: str, action: str, args: dict) -> dict:
    """Ask a device to do something and wait for its answer."""
    conn = next((c for c in connections if c.device == device), None)
    if conn is None:
        return {"error": "That device is no longer connected."}
    can_open_link = action == "open_website" and "open_links" in conn.capabilities
    if "device_actions" not in conn.capabilities and not can_open_link:
        return {"error": "This device can't control itself yet, so I can't do that from here."}

    request_id = next(_request_ids)
    future = asyncio.get_running_loop().create_future()
    conn.pending[request_id] = future
    try:
        await conn.send({"type": "device_request", "id": request_id, "action": action, "args": args})
        return await asyncio.wait_for(future, DEVICE_TIMEOUT)
    except asyncio.TimeoutError:
        return {"error": "The device didn't answer in time."}
    except Exception as e:
        return {"error": f"Couldn't reach the device: {e}"}
    finally:
        conn.pending.pop(request_id, None)


def device_call_sync(action: str, args: dict) -> dict:
    """Called from a tool (running in a worker thread) to use the requesting device."""
    loop = runtime.loop
    if loop is None:
        return {"error": "Device control isn't ready yet."}
    log.info("Asking %s to %s %s", runtime.current_device, action, args)
    future = asyncio.run_coroutine_threadsafe(
        request_device(runtime.current_device, action, args), loop
    )
    try:
        result = future.result(timeout=DEVICE_TIMEOUT + 5)
    except Exception as e:
        future.cancel()
        return {"error": f"The device did not respond ({type(e).__name__})."}
    log.info("Device answered: %s", str(result)[:200])
    return result


@asynccontextmanager
async def lifespan(app: FastAPI):
    runtime.loop = asyncio.get_running_loop()
    runtime._device_call = device_call_sync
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


async def stream_async(snapshot, user_text=""):
    """Run the (blocking) brain in a worker thread and yield its chunks."""
    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()
    done = object()
    # Fresh date and time, plus anything she announced recently
    memory_text= await asyncio.to_thread(remember.context_for, user_text)
    extra = " ".join(filter(None, [
        tools_basic.current_context(), 
        runtime.recent_context(),
        memory_text,
        "Device connected to you right now: " + ", ".join(sorted({c.device for c in connections})) + "."
    ]))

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
        tool_registry.new_turn()
        history.append({"role": "user", "content": text})
        reply = ""
        try:
            async with asyncio.timeout(TURN_TIMEOUT):  # never hang forever
                async for piece in stream_async(list(history), text):
                    reply += piece
                    await conn.send({"type": "chunk", "text": piece})
        except WebSocketDisconnect:
            history.pop()  # incomplete turn, discard it
            raise
        except asyncio.CancelledError:
            history.pop()
            raise
        except TimeoutError:
            history.pop()
            log.error("Reply timed out after %ss", TURN_TIMEOUT)
            await conn.send({"type": "error", "message": "That took too long. Please try again."})
            return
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
        if not tool_registry.email_read:
            remember.schedule_extraction(text, reply)
        while len(history) > MAX_HISTORY or (history and history[0]["role"] != "user"):
            history.pop(0)
        await conn.send({"type": "done"})


async def run_turn(conn: Connection, text: str) -> None:
    """One reply, run as its own task so the connection keeps being read meanwhile."""
    try:
        await handle_message(conn, text)
    except WebSocketDisconnect:
        pass
    except Exception:
        log.exception("Turn failed")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    conn = None
    try:
        # First message must be {"type": "auth", "token": "...", "capabilities": [...]}
        first = await asyncio.wait_for(ws.receive_json(), timeout=AUTH_TIMEOUT)
        token = first.get("token") if isinstance(first, dict) else None
        device = authenticate(token) if isinstance(token, str) else None
        if not device:
            log.warning("Rejected a connection with an invalid token")
            await ws.send_json({"type": "error", "message": "Invalid token."})
            await ws.close(code=1008)
            return

        caps = first.get("capabilities")
        capabilities = {c for c in caps if isinstance(c, str)} if isinstance(caps, list) else set()
        conn = Connection(ws, device, capabilities)
        connections.append(conn)
        await conn.send({"type": "ready", "device": device})
        if "device_actions" in capabilities:
            await conn.send({"type": "history", "message": history[-20:]})
        log.info(
            "Device connected: %s (%s)", device, ", ".join(sorted(capabilities)) or "text and voice only"
        )

        while True:
            data = await ws.receive_json()
            if not isinstance(data, dict):
                continue
            kind = data.get("type")
            if kind == "message":
                text = str(data.get("text", "")).strip()
                if not text:
                    continue
                if len(text) > MAX_MESSAGE_CHARS:
                    await conn.send({"type": "error", "message": "Message too long."})
                    continue
                if GOODBYE.fullmatch(text) and getattr(app.state, "server", None):
                    log.info("%s asked me to shut down", device)
                    await conn.send({"type": "chunk", "text": "Goodbye. Shutting down."})
                    await conn.send({"type": "done"})
                    app.state.server.should_exit = True
                    continue
                log.info("[%s] %s", device, text[:80])
                task = asyncio.create_task(run_turn(conn, text))
                conn.tasks.add(task)
                task.add_done_callback(conn.tasks.discard)
            elif kind == "device_result":
                future = conn.pending.get(data.get("id"))
                if future is not None and not future.done():
                    result = data.get("result")
                    future.set_result(
                        result if isinstance(result, dict)
                        else {"error": "The device sent back something unreadable."}
                    )
            elif kind == "ping":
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
            for task in list(conn.tasks):
                task.cancel()
            for future in list(conn.pending.values()):
                if not future.done():
                    future.set_result({"error": "The device disconnected."})
            if conn in connections:
                connections.remove(conn)
            log.info("Device disconnected: %s", conn.device)

# The phone app. Keep this after all the routes, or it would swallow /ws and /health.
app.mount("/", StaticFiles(directory=Path(__file__).resolve().parent.parent / "web", html=True), name="web")

if __name__ == "__main__":
    import uvicorn

    host = os.getenv("STELLA_HOST", "127.0.0.1")  # local only, on purpose
    port = int(os.getenv("STELLA_PORT", "8000"))
    app.state.server = uvicorn.Server(uvicorn.Config(app, host=host, port=port))
    try:
        app.state.server.run()
    except KeyboardInterrupt:
        pass