import asyncio
import os
import socket
import ssl
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, "core")

from dotenv import load_dotenv

load_dotenv(override=True)

import certifi
import edge_tts
from google import genai
from google.genai import types


def timed(label, fn):
    start = time.perf_counter()
    try:
        fn()
        print(f"  {label:30} {time.perf_counter() - start:5.1f}s")
    except Exception as e:
        print(f"  {label:30} {time.perf_counter() - start:5.1f}s  FAILED ({type(e).__name__})")


def t_gemini():
    client = genai.Client(
        api_key=os.getenv("GEMINI_API_KEY"),
        http_options=types.HttpOptions(
            timeout=20000, retry_options=types.HttpRetryOptions(attempts=1)
        ),
    )
    client.models.generate_content(
        model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"), contents="Say hi."
    )


def t_voice():
    async def go():
        with tempfile.TemporaryDirectory() as folder:
            voice = os.getenv("STELLA_VOICE", "en-GB-SoniaNeural")
            comm = edge_tts.Communicate("Hello there.", voice)
            await asyncio.wait_for(comm.save(os.path.join(folder, "x.mp3")), 25)

    asyncio.run(go())


def t_weather():
    ctx = ssl.create_default_context(cafile=certifi.where())
    url = "https://api.open-meteo.com/v1/forecast?latitude=22.3&longitude=70.8&current=temperature_2m"
    urllib.request.urlopen(url, timeout=8, context=ctx).read()


def t_tavily():
    socket.create_connection(("api.tavily.com", 443), timeout=5).close()


TESTS = [
    ("Gemini (one short reply)", t_gemini),
    ("Edge voice (one sentence)", t_voice),
    ("Weather service", t_weather),
    ("Tavily connection", t_tavily),
]

print("BEFORE the fix (Python's normal behaviour):")
for name, fn in TESTS:
    timed(name, fn)

import netfix  # noqa: E402,F401  (applies the IPv4 fix)

print("\nAFTER the fix (IPv4 only):")
for name, fn in TESTS:
    timed(name, fn)