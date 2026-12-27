"""Template client for a new Stella device: text in, text out.

Setup o the new device:
    pip install webstocks
    python core/devices.py add <name> (run this on the laptop)
    
Run:
    python template_client.py (on the laptop)
    python templaye_client.py wss://your-pc.your-tailnet.ts.net/ws
    
To build a voice device, replace read_line() with speech-to-text and show() with text-to-speech. The rest can stay.
"""

import asyncio
import getpass
import json
import os
import sys
import threading

import websockets

URL = sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:8000/ws"

def read_line() -> str:
    """INPUR: how this device hears you."""
    return input()

def show(text: str, end: str = "\n") -> None:
    """OUTPUT: how this device answers."""
    print(text, end=end, flush=True)
    
async def receive(ws) -> None:
    """Print whatever the server sends, including reminders that arrive at any time."""
    async for raw in ws:
        msg = json.loads(raw)
        kind = msg.get("type")
        if kind == "chunk":
            show(msg["text"], end="")
        elif kind == "done":
            show("")
        elif kind == "notify":
            show(f"\n[reminder] {msg['text']}")
        elif kind == "error":
            show(f"\n[error] {msg['message']}")
        # other message types (such as history) are ignored
        
async def send(ws) -> None:
    loop = asyncio.get_running_loop()
    lines = asyncio.Queue()
    
    def reader(): # a daemon thread, so waiting for input never blocks quitting
        while True:
            try:
                line = read_line()
            except (EOFError, KeyboardInterrupt):
                line = "quit"
            loop.call_soon_threadsafe(lines.put_nowait, line)
            if line == "quit":
                return
            
    threading.Thread(target=reader, daemon=True).start()
    while True:
        text = (await lines.get()).strip()
        if text == "quit":
            return
        if text:
            await ws.send(json.dumps({"type": "message", "text": text}))
            
async def main() -> None:
    token = os.getenv("STELLA_dEVICE_TOKEN") or getpass.getpass("Device token: ")
    async with websockets.connect(URL) as ws:
        # No capabilities: this device can't be controlled by Stella
        await ws.send(json.dumps({"type": "auth", "token": token.strip(), "capabilities": []}))
        reply = json.loads(await ws.recv())
        if reply.get("type") != "ready":
            show(f"Could not connect: {reply.get('message', reply)}")
            return
        show(f"Connected as {reply['device']}. Type a message, or quit.")
        tasks = [asyncio.create_task(receive(ws)),
                 asyncio.create_task(send(ws))]
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        show("Disconnected.")
        
if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except (OSError, websockets.WebSocketException) as e:
        show(f"Connection problem: {type(e).__name__} {e}")
        