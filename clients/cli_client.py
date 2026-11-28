import asyncio
import json
import os

import websockets
from dotenv import load_dotenv

load_dotenv()  # a variable already set in the shell wins over .env

URL = os.getenv("STELLA_URL", "ws://127.0.0.1:8000/ws")
TOKEN = os.getenv("STELLA_TOKEN")


async def main():
    if not TOKEN:
        print("STELLA_TOKEN is missing from .env")
        return
    try:
        async with websockets.connect(URL) as ws:
            await ws.send(json.dumps({"type": "auth", "token": TOKEN}))
            answer = json.loads(await ws.recv())
            if answer.get("type") != "ready":
                print("Could not connect:", answer.get("message"))
                return
            print(f"Connected as '{answer['device']}'. Type 'exit' to quit.\n")

            while True:
                text = (await asyncio.to_thread(input, "You: ")).strip()
                if not text:
                    continue
                if text.lower() in ("exit", "quit"):
                    break
                await ws.send(json.dumps({"type": "message", "text": text}))
                print("Stella: ", end="", flush=True)
                while True:
                    msg = json.loads(await ws.recv())
                    if msg["type"] == "chunk":
                        print(msg["text"], end="", flush=True)
                    elif msg["type"] == "done":
                        print("\n")
                        break
                    elif msg["type"] == "error":
                        print(f"\n[Error: {msg['message']}]\n")
                        break
    except OSError:
        print("Can't reach the Stella server. Is it running?")
    except websockets.ConnectionClosed:
        print("The server closed the connection.")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass