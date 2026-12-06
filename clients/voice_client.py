import netfix  # noqa: F401

import asyncio
import json
import os
import re
import time

import websockets
from dotenv import load_dotenv

from speech import SentenceSplitter, Speaker

try:
    import devicetools
except Exception:  # not Windows, or a broken file: Stella still works without it
    devicetools = None

load_dotenv()  # a variable already set in the shell wins over .env

URL = os.getenv("STELLA_URL", "ws://127.0.0.1:8000/ws")
TOKEN = os.getenv("STELLA_TOKEN")
DEBUG = os.getenv("STELLA_DEBUG") == "1"
WINDOW = float(os.getenv("STELLA_WINDOW", "8"))  # seconds you can reply without the wake phrase
SHOW_IGNORED = os.getenv("STELLA_SHOW_IGNORED", "1") == "1"
CONFIRM_SECONDS = float(os.getenv("STELLA_CONFIRM_SECONDS", "12"))

# "Hey Stella", "Hi Stella", "Stella", plus some spellings Whisper might produce
WAKE = re.compile(
    r"(?:\b(?:hey|hi|hello|okay|ok|yo)\W+)?\b(?:stell?ah?|estella|stellar|stalla)\b\W*",
    re.IGNORECASE,
)
QUIT = re.compile(r"(?:(?:ok|okay|alright|all right)\W+)?(?:good\s?bye|bye(?:\W+bye)?|exit|quit|stop listening)\W*", re.IGNORECASE)
STOP = re.compile(
    r"(?:(?:ok|okay)\W+)?(?:stop|quiet|be quiet|shush|enough|that'?s enough|never ?mind|cancel|hold on|wait)"
    r"(?:\W+(?:it|that|please|talking))*\W*",
    re.IGNORECASE,
)

# Words that can come before her name without being a command
GREETING = {
    "hey", "hi", "hello", "okay", "ok", "yo", "please", "so", "well",
    "um", "uh", "and", "here's", "heres", "the", "a",
}
# What Whisper writes when it hears noise instead of speech, e.g. "[BLANK_AUDIO]" or "Inaudible."
NOISE = re.compile(
    r"^\W*(?:\[[^\]]*\]|\([^)]*\)|inaudible|silence|music|applause|laughter)?\W*$",
    re.IGNORECASE,
)
# A stray filler word in the reply window is not a command
FILLER_ONLY = re.compile(r"^\W*(?:um+|uh+|hm+|mm+|ah+|oh+|huh|okay|ok)\W*$", re.IGNORECASE)

# Answers to a spoken "are you sure?". Only a clear yes counts, everything else cancels.
YES = re.compile(
    r"\b(?:yes|yeah|yep|yup|sure|confirm(?:ed)?|do it|go ahead|affirmative|proceed|please do)\b",
    re.IGNORECASE,
)
NO = re.compile(
    r"\b(?:no|nope|nah|cancel|don'?t|do not|stop|never ?mind|negative|wait|abort)\b",
    re.IGNORECASE,
)


def is_yes(text: str) -> bool:
    return bool(YES.search(text)) and not NO.search(text)


def split_wake(text: str):
    """Return (heard_her_name, the_command)."""
    m = WAKE.search(text)
    if not m:
        return False, text.strip()
    before = text[: m.start()].strip(" ,.!?;:")
    after = text[m.end():].strip()
    if before and all(w.strip(",.!?;:").lower() in GREETING for w in before.split()):
        before = ""  # only a greeting or filler came before her name
    if not before:
        return True, after  # "Hey Stella, what's the weather"
    if not after:
        return True, before  # "Goodbye, Stella"
    return True, text.strip()  # "Tell Stella to wait"


def announce(speaker, state, text: str):
    """Speak something Stella is saying on her own, and keep the window open for a reply."""
    print(f"\nStella: {text}\n")
    speaker.say(text)

    async def extend_window():
        await speaker.wait_until_done()
        state["awake_until"] = time.monotonic() + WINDOW

    task = asyncio.create_task(extend_window())
    state["tasks"].add(task)  # keep a reference so it isn't garbage collected
    task.add_done_callback(state["tasks"].discard)


async def confirm(prompt: str, speaker, state) -> bool:
    """Ask the user out loud and wait for a spoken yes. Anything else counts as no."""
    if state["confirm"] is not None:  # one question at a time
        return False
    future = asyncio.get_running_loop().create_future()
    state["confirm"] = future
    print(f"\n[confirm] {prompt}")
    speaker.say(prompt)
    try:
        return await asyncio.wait_for(future, CONFIRM_SECONDS + 4)
    except asyncio.TimeoutError:
        print("[no answer, so I'm not doing it]")
        return False
    finally:
        state["confirm"] = None


async def handle_device_request(ws, msg, speaker, state):
    """The server asked this device to do something (volume, open an app, ...)."""
    request_id = msg.get("id")
    action = str(msg.get("action", ""))
    args = msg.get("args") if isinstance(msg.get("args"), dict) else {}
    try:
        if devicetools is None:
            result = {"error": "This device can't be controlled yet."}
        else:
            prompt = devicetools.confirmation(action, args)
            if prompt and not await confirm(prompt, speaker, state):
                result = {"error": "The user did not confirm, so nothing was done."}
            else:
                print(f"[doing: {action} {args}]")
                result = await asyncio.to_thread(devicetools.execute, action, args)
    except Exception as e:
        result = {"error": f"{type(e).__name__}: {e}"}
    try:
        await ws.send(json.dumps({"type": "device_result", "id": request_id, "result": result}))
    except websockets.ConnectionClosed:
        pass


async def reader(ws, replies, utterances, speaker, state):
    """Read everything the server sends: replies, announcements and device requests."""
    try:
        async for raw in ws:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            kind = msg.get("type")
            if kind == "notify":
                note = str(msg.get("text", "")).strip()
                if not note:
                    continue
                if state["replying"]:
                    state["held"].append(note)  # don't talk over her own answer
                else:
                    announce(speaker, state, note)
            elif kind == "device_request":
                task = asyncio.create_task(handle_device_request(ws, msg, speaker, state))
                state["tasks"].add(task)
                task.add_done_callback(state["tasks"].discard)
            else:
                replies.put_nowait(msg)
    except websockets.ConnectionClosed:
        pass
    finally:
        replies.put_nowait({"type": "closed"})
        utterances.put_nowait(None)  # wakes the listener if it is idle


async def router(utterances, commands, listener, state, interrupted):
    """Turn everything you say into text. Answers to a question go to it, the rest to the main loop."""
    while True:
        audio = await utterances.get()
        if audio is None:
            commands.put_nowait(None)
            return
        barged = interrupted.is_set()  # this speech is you interrupting her

        t0 = time.perf_counter()
        text = (await asyncio.to_thread(listener.transcribe, audio)).strip()
        if DEBUG:
            print(
                f"[debug] {len(audio) / 16000:.1f}s utterance transcribed "
                f"in {time.perf_counter() - t0:.2f}s"
            )

        if not text or NOISE.match(text):  # Whisper's way of saying "that was just noise"
            if DEBUG and text:
                print(f"[debug] ignored noise: {text!r}")
            if not state["replying"]:
                interrupted.clear()
            continue

        pending = state["confirm"]
        if pending is not None and not pending.done():
            print(f"You: {text}")
            pending.set_result(is_yes(text))
            interrupted.clear()
            continue

        commands.put_nowait((text, barged))


async def ask(ws, speaker, text: str, interrupted: asyncio.Event, replies, state):
    """Send one message to Stella, print the reply and speak it."""
    state["replying"] = True
    try:
        await ws.send(json.dumps({"type": "message", "text": text}))
        print("Stella: ", end="", flush=True)
        splitter = SentenceSplitter()
        while True:
            msg = await replies.get()
            kind = msg.get("type")
            if kind == "chunk":
                if not interrupted.is_set():  # after an interruption, just drain the rest
                    print(msg["text"], end="", flush=True)
                    for sentence in splitter.feed(msg["text"]):
                        speaker.say(sentence)
            elif kind == "done":
                if not interrupted.is_set():
                    for sentence in splitter.flush():
                        speaker.say(sentence)
                print("\n")
                return
            elif kind == "error":
                print(f"\n[Error: {msg.get('message')}]\n")
                return
            elif kind == "closed":
                print("\n[Connection to Stella was lost]\n")
                return
    finally:
        state["replying"] = False
        held, state["held"] = state["held"], []
        for note in held:  # announcements that arrived mid-answer
            announce(speaker, state, note)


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
    reader_task = None
    router_task = None
    interrupted = asyncio.Event()

    def on_barge_in():
        """You started talking over Stella: silence her immediately."""
        if not interrupted.is_set():
            interrupted.set()
            speaker.stop()
            print("\n[interrupted]")

    capabilities = ["device_actions"] if devicetools is not None and devicetools.AVAILABLE else []

    try:
        print(f"Loading speech model '{listener.model_name}'...")
        await asyncio.to_thread(listener.load)

        async with websockets.connect(URL) as ws:
            await ws.send(json.dumps({"type": "auth", "token": TOKEN, "capabilities": capabilities}))
            answer = json.loads(await ws.recv())
            if answer.get("type") != "ready":
                print("Could not connect:", answer.get("message"))
                return
            print(f"Connected as '{answer['device']}'.")

            utterances = asyncio.Queue()  # raw speech from the microphone
            commands = asyncio.Queue()    # transcribed speech, for the main loop
            replies = asyncio.Queue()
            state = {
                "awake_until": 0.0,
                "replying": False,
                "held": [],
                "tasks": set(),
                "confirm": None,
            }
            reader_task = asyncio.create_task(reader(ws, replies, utterances, speaker, state))
            router_task = asyncio.create_task(router(utterances, commands, listener, state, interrupted))

            mic = HotMic(
                asyncio.get_running_loop(),
                utterances,
                is_speaking=lambda: speaker.is_speaking,
                on_barge_in=on_barge_in,
                device=listener.device,
            )
            await mic.start()
            if mic.barge_enabled:
                print("\nReady. Say 'Hey Stella' and your question. Talk over her to interrupt. Ctrl+C to quit.\n")
            else:
                print("\nReady. Say 'Hey Stella' and your question. Ctrl+C to quit.\n")

            while True:
                item = await commands.get()
                if item is None:
                    print("[Connection to Stella was lost]")
                    break
                text, barged = item
                interrupted.clear()

                woke, command = split_wake(text)
                in_window = barged or time.monotonic() < state["awake_until"]

                if not woke and not in_window:
                    if SHOW_IGNORED:
                        print(f"[heard, but no 'Hey Stella': {text}]")
                    continue
                if not woke and FILLER_ONLY.match(text):  # a stray "okay" or "um"
                    continue

                if not command:  # they only said "Hey Stella"
                    print(f"You: {text}")
                    speaker.say("Yes?")
                    await speaker.wait_until_done()
                    state["awake_until"] = time.monotonic() + WINDOW
                    continue

                print(f"You: {command}")
                if QUIT.fullmatch(command):
                    speaker.say("Goodbye.")
                    break
                if STOP.fullmatch(command):  # she's already quiet, no need to ask Gemini
                    print("[okay, I'll stop]\n")
                    state["awake_until"] = time.monotonic() + WINDOW
                    continue

                await ask(ws, speaker, command, interrupted, replies, state)
                await speaker.wait_until_done()
                state["awake_until"] = time.monotonic() + WINDOW  # window opens after she finishes
    except OSError:
        print("Can't reach the Stella server. Is it running?")
    except websockets.ConnectionClosed:
        print("The server closed the connection.")
    except RuntimeError as e:
        print(f"[{e}]")
    finally:
        for task in (reader_task, router_task):
            if task:
                task.cancel()
        if mic:
            mic.stop()
        await speaker.wait_until_done(timeout=10)
        await speaker.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass