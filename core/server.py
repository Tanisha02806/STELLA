import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(override=True)

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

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

app = FastAPI(title="Stella Core")
brain = make_brain(SYSTEM_PROMPT)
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

    def worker():
        try:
            for piece in brain.stream(snapshot):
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


async def handle_message(ws: WebSocket, device: str, text: str) -> None:
    async with turn_lock:
        history.append({"role": "user", "content": text})
        reply = ""
        try:
            async for piece in stream_async(list(history)):
                reply += piece
                await ws.send_json({"type": "chunk", "text": piece})
        except WebSocketDisconnect:
            history.pop()  # incomplete turn, discard it
            raise
        except Exception as e:
            history.pop()
            log.exception("Brain error")
            await ws.send_json({"type": "error", "message": str(e)[:300]})
            return

        if not reply:
            history.pop()
            await ws.send_json({"type": "error", "message": "Empty reply from the brain."})
            return

        history.append({"role": "assistant", "content": reply})
        log_turn(device, "user", text)
        log_turn("stella", "assistant", reply)
        while len(history) > MAX_HISTORY or (history and history[0]["role"] != "user"):
            history.pop(0)
        await ws.send_json({"type": "done"})


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    device = None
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

        await ws.send_json({"type": "ready", "device": device})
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
                    await ws.send_json({"type": "error", "message": "Message too long."})
                    continue
                log.info("[%s] %s", device, text[:80])
                await handle_message(ws, device, text)
            elif data.get("type") == "ping":
                await ws.send_json({"type": "pong"})

    except WebSocketDisconnect:
        pass
    except asyncio.TimeoutError:
        log.warning("Connection timed out before authenticating")
        await ws.close(code=1008)
    except ValueError:
        await ws.close(code=1003)  # not valid JSON
    finally:
        if device:
            log.info("Device disconnected: %s", device)


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("STELLA_HOST", "127.0.0.1")  # local only, on purpose
    port = int(os.getenv("STELLA_PORT", "8000"))
    uvicorn.run(app, host=host, port=port)