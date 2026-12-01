import netfix  # noqa: F401
import asyncio
import json
import os
import threading
import time

import websockets
from dotenv import load_dotenv

from speech import SentenceSplitter, Speaker

load_dotenv()  # a variable already set in the shell wins over .env

URL = os.getenv("STELLA_URL", "ws://127.0.0.1:8000/ws")
TOKEN = os.getenv("STELLA_TOKEN")
DEBUG = os.getenv("STELLA_DEBUG") == "1"


async def listen_once(listener, speaker) -> str:
    """Record one spoken message (Enter to stop) and return the transcript."""
    if speaker.is_speaking:
        print("[waiting for Stella to finish speaking...]")
        await speaker.wait_until_done()

    stop = threading.Event()
    recording = asyncio.create_task(asyncio.to_thread(listener.record, stop))
    await asyncio.sleep(0.4)
    if recording.done():  # the microphone failed to open
        try:
            recording.result()
        except Exception as e:
            print(f"[Microphone error: {e}]\n")
            return ""

    print("[listening... press Enter when you're done]")
    await asyncio.to_thread(input)
    stop.set()
    audio = await recording

    seconds = len(audio) / 16000
    if seconds < 0.4:
        print("[that was too short]\n")
        return ""
    peak = listener.level(audio)
    if peak < 0.01:
        print(f"[I couldn't hear anything (mic level {peak:.3f}). Check your microphone.]\n")
        return ""

    print("[transcribing...]")
    t0 = time.perf_counter()
    text = await asyncio.to_thread(listener.transcribe, audio)
    if DEBUG:
        print(f"[debug] transcribed {seconds:.1f}s of audio in {time.perf_counter() - t0:.2f}s")
    if not text:
        print("[I didn't catch any words. Try again a little closer to the mic.]\n")
    return text


async def main():
    if not TOKEN:
        print("STELLA_TOKEN is missing from .env")
        return

    speaker = Speaker()
    await speaker.start()
    muted = False

    # Load the speech model BEFORE connecting (the first run downloads it)
    listener = None
    try:
        from listen import Listener

        listener = Listener()
        print(f"Loading speech model '{listener.model_name}'...")
        await asyncio.to_thread(listener.load)
    except Exception as e:
        print(f"[Voice input is off: {e}]")
        listener = None

    try:
        async with websockets.connect(URL) as ws:
            # 1. Authenticate
            await ws.send(json.dumps({"type": "auth", "token": TOKEN}))
            answer = json.loads(await ws.recv())
            if answer.get("type") != "ready":
                print("Could not connect:", answer.get("message"))
                return
            print(f"Connected as '{answer['device']}'.")
            if listener:
                print("Press Enter on an empty line to talk (Enter again to stop), or just type.")
            print("Type 'exit' to quit, '/mute' or '/unmute' to toggle her voice.\n")

            # 2. Chat loop
            while True:
                text = (await asyncio.to_thread(input, "You: ")).strip()
                from_voice = False

                if not text:
                    if listener is None:
                        continue
                    text = await listen_once(listener, speaker)
                    if not text:
                        continue
                    from_voice = True
                    print(f"You (voice): {text}")

                if not from_voice:
                    low = text.lower()
                    if low in ("exit", "quit"):
                        break
                    if low == "/mute":
                        muted = True
                        print("[voice off]\n")
                        continue
                    if low == "/unmute":
                        muted = False
                        print("[voice on]\n")
                        continue

                await ws.send(json.dumps({"type": "message", "text": text}))
                t_sent = time.perf_counter()
                first_text = True
                first_sentence = True
                print("Stella: ", end="", flush=True)
                splitter = SentenceSplitter()

                while True:
                    msg = json.loads(await ws.recv())
                    if msg["type"] == "chunk":
                        if DEBUG and first_text:
                            print(f"\n[debug] first text after {time.perf_counter() - t_sent:.2f}s")
                            first_text = False
                        print(msg["text"], end="", flush=True)
                        if not muted:
                            for sentence in splitter.feed(msg["text"]):
                                if DEBUG and first_sentence:
                                    print(f"\n[debug] first phrase sent to voice after {time.perf_counter() - t_sent:.2f}s")
                                    first_sentence = False
                                speaker.say(sentence)
                    elif msg["type"] == "done":
                        if not muted:
                            for sentence in splitter.flush():
                                speaker.say(sentence)
                        print("\n")
                        break
                    elif msg["type"] == "error":
                        print(f"\n[Error: {msg['message']}]\n")
                        break
    except OSError:
        print("Can't reach the Stella server. Is it running?")
    except websockets.ConnectionClosed:
        print("The server closed the connection.")
    finally:
        await speaker.wait_until_done(timeout=30)  # let her finish her sentence
        await speaker.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass