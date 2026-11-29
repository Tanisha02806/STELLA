import threading
import time
import wave

import numpy as np
from dotenv import load_dotenv

load_dotenv(override=True)

import sounddevice as sd

from clients.listen import Listener

try:
    print("Default microphone:", sd.query_devices(kind="input")["name"])
except Exception as e:
    print("No microphone found:", e)
    raise SystemExit

listener = Listener()
listener.load()
print(f"Model '{listener.model_name}' ready.\n")

print("Close any music or videos first, so only your voice is heard.")
input("Press Enter, WAIT A BEAT, then say: 'Hi Stella, what's the weather like on Mars?'  Press Enter to stop. ")
stop = threading.Event()
result = {}


def rec():
    result["audio"] = listener.record(stop)


thread = threading.Thread(target=rec)
thread.start()
print("Recording...")
input()
stop.set()
thread.join()
audio = result["audio"]
print(f"\nRecorded {len(audio) / 16000:.1f}s, peak level {listener.level(audio):.3f}\n")

# Loudness over time (every half second)
print("Loudness over time:")
peak_all = max(listener.level(audio), 1e-6)
for i in range(0, len(audio), 8000):
    p = float(np.abs(audio[i : i + 8000]).max())
    bar = "#" * int(p / peak_all * 40)
    print(f"{i / 16000:4.1f}s  {p:.3f}  {bar}")

# Save so you can listen to what the mic really captured
pcm = (np.clip(listener.normalize(audio), -1, 1) * 32767).astype(np.int16)
with wave.open("test_recording.wav", "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    w.writeframes(pcm.tobytes())
print("\nSaved test_recording.wav (boosted copy, open it and listen)\n")

variants = [
    ("no boost   (beam 5, hint)", dict(normalize=False)),
    ("with boost (beam 5, hint)", dict(normalize=True)),
]
for name, kwargs in variants:
    t = time.perf_counter()
    text = listener.transcribe(audio, **kwargs)
    print(f"{name} [{time.perf_counter() - t:.1f}s]  ->  {text!r}")