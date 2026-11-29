import asyncio
import json
import os
import re
import time

import websockets
from dotenv import load_dotenv

from speech import SentenceSplitter, Speaker

load_dotenv()  # a variable already set in the shell wins over .env

URL = os.getenv("STELLA_URL", "ws://127.0.0.1:8000/ws")
TOKEN = os.getenv("STELLA_TOKEN")
DEBUG = os.getenv("STELLA_DEBUG") == "1"
WINDOW = float(os.getenv("STELLA_WINDOW", "8"))  # seconds you can reply without the wake phrase
SHOW_IGNORED = os.getenv("STELLA_SHOW_IGNORED", "1") == "1"

# "Hey Stella", "Hi Stella", "Stella", plus some spellings Whisper might produce
WAKE = re.compile(
    r"(?:\b(?:hey|hi|hello|okay|ok|yo)\W+)?\b(?:stell?ah?|estella|stellar|stalla)\b\W*",
    re.IGNORECASE,
)
QUIT = re.compile(r"(?:good\s?bye|bye|exit|quit|stop listening)\W*", re.IGNORECASE)


def split_wake(text: str):
    """Return (heard_wake_phrase, the_rest_of_the_sentence)."""
    m = WAKE.search(text)
    if m and m.start() <= 12:
        return True, text[m.end():].strip()
    return False, text.strip()


async def ask(ws, speaker, text: str):
    """Send one message to Stella, print the reply and speak it."""
    await ws.send(json.dumps({"type": "message", "text": text}))
    print("Stella: ", end="", flush=True)
    splitter = SentenceSplitter()
    while True:
        msg = json.loads(await ws.recv())
        if msg["type"] == "chunk":
            print(msg["text"], end="", flush=True)
            for sentence in splitter.feed(msg["text"]):
                speaker.say(sentence)
        elif msg["type"] == "done":
            for sentence in splitter.flush():
                speaker.say(sentence)
            print("\n")
            return
        elif msg["type"] == "error":
            print(f"\n[Error: {msg['message']}]\n")
            return


async def main():
    if not TOKEN:
        print("STELLA_TOKEN is missing from .env")
        return

    try:
        from hotmic import HotMic
        from listen import Listener
    except Exception as e:
        print(f"[Hands-free mode needs the speech libraries: {e}]")
        return

    speaker = Speaker()
    await speaker.start()
    listener = Listener()
    mic = None

    try:
        print(f"Loading speech model '{listener.model_name}'...")
        await asyncio.to_thread(listener.load)

        async with websockets.connect(URL) as ws:
            await ws.send(json.dumps({"type": "auth", "token": TOKEN}))
            answer = json.loads(await ws.recv())
            if answer.get("type") != "ready":
                print("Could not connect:", answer.get("message"))
                return
            print(f"Connected as '{answer['device']}'.")

            utterances = asyncio.Queue()
            mic = HotMic(
                asyncio.get_running_loop(),
                utterances,
                pause_check=lambda: speaker.is_speaking,
                device=listener.device,
            )
            await mic.start()
            print("\nReady. Say 'Hey Stella' and then your question. Ctrl+C to quit.\n")

            awake_until = 0.0
            while True:
                audio = await utterances.get()
                t0 = time.perf_counter()
                text = (await asyncio.to_thread(listener.transcribe, audio)).strip()
                if DEBUG:
                    print(
                        f"[debug] {len(audio) / 16000:.1f}s utterance transcribed "
                        f"in {time.perf_counter() - t0:.2f}s"
                    )
                if not text:
                    continue

                woke, command = split_wake(text)
                in_window = time.monotonic() < awake_until

                if not woke and not in_window:
                    if SHOW_IGNORED:
                        print(f"[heard, but no 'Hey Stella': {text}]")
                    continue

                if not command:  # they only said "Hey Stella"
                    print(f"You: {text}")
                    speaker.say("Yes?")
                    await speaker.wait_until_done()
                    awake_until = time.monotonic() + WINDOW
                    continue

                print(f"You: {command}")
                if QUIT.fullmatch(command):
                    speaker.say("Goodbye.")
                    break

                await ask(ws, speaker, command)
                await speaker.wait_until_done()
                awake_until = time.monotonic() + WINDOW  # window opens after she finishes
    except OSError:
        print("Can't reach the Stella server. Is it running?")
    except websockets.ConnectionClosed:
        print("The server closed the connection.")
    except RuntimeError as e:
        print(f"[{e}]")
    finally:
        if mic:
            mic.stop()
        await speaker.wait_until_done(timeout=10)
        await speaker.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass