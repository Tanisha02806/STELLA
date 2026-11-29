"""Stella's voice: sentence-by-sentence text-to-speech for the client."""
import asyncio
import os
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path

import edge_tts
from playsound3 import playsound


def clean_for_speech(text: str) -> str:
    """Strip markdown-ish symbols so they aren't read aloud."""
    text = re.sub(r"[*_`#>~|]+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text if re.search(r"\w", text) else ""


class SentenceSplitter:
    """Collects streamed text and releases speakable chunks.

    The first chunk of a reply can end at a short sentence or a comma, so the
    voice starts sooner. Later chunks are whole sentences.
    """

    BREAK = re.compile(r"([.!?…]+|[,;:]+)[\"')\]]*\s+|\n+")

    def __init__(
        self,
        first_sentence_chars: int = 5,   # "Hello. " is enough to start speaking
        first_comma_chars: int = 14,     # but don't speak a lone "Sure,"
        min_chars: int = 20,             # later sentences
    ):
        self.buf = ""
        self.first = True
        self.first_sentence_chars = first_sentence_chars
        self.first_comma_chars = first_comma_chars
        self.min_chars = min_chars

    def _find_cut(self):
        for m in self.BREAK.finditer(self.buf):
            strong = m.group(1) is None or m.group(1)[0] in ".!?…"
            if self.first:
                need = self.first_sentence_chars if strong else self.first_comma_chars
            else:
                if not strong:
                    continue
                need = self.min_chars
            if m.end() >= need:
                return m.end()
        return None

    def feed(self, text: str) -> list:
        self.buf += text
        out = []
        while True:
            cut = self._find_cut()
            if cut is None:
                break
            out.append(self.buf[:cut].strip())
            self.buf = self.buf[cut:]
            self.first = False
        return [s for s in out if s]

    def flush(self) -> list:
        rest = self.buf.strip()
        self.buf = ""
        self.first = False
        return [rest] if rest else []


class Speaker:
    def __init__(self):
        self.voice = os.getenv("STELLA_VOICE", "en-GB-SoniaNeural")
        self.rate = os.getenv("STELLA_VOICE_RATE", "+0%")
        self.debug = os.getenv("STELLA_DEBUG") == "1"
        self.tmp = Path(tempfile.mkdtemp(prefix="stella_"))
        self._play_q = asyncio.Queue()    # synthesis tasks, in speaking order
        self._sem = asyncio.Semaphore(3)  # at most 3 clips generated at once
        self._tasks = []
        self._pending = 0
        self._idle = asyncio.Event()
        self._idle.set()

    async def start(self):
        self._tasks = [
            asyncio.create_task(self._play_worker()),
            asyncio.create_task(self._warm_up()),
        ]

    @property
    def is_speaking(self) -> bool:
        return self._pending > 0

    def say(self, text: str):
        text = clean_for_speech(text)
        if not text:
            return
        self._begin()
        t0 = time.perf_counter()
        # Start generating audio immediately, in parallel with other clips
        self._play_q.put_nowait(asyncio.create_task(self._synth(text, t0)))

    async def wait_until_done(self, timeout=None):
        try:
            await asyncio.wait_for(self._idle.wait(), timeout)
        except asyncio.TimeoutError:
            pass

    async def close(self):
        for t in self._tasks:
            t.cancel()
        leftovers = []
        while not self._play_q.empty():
            leftovers.append(self._play_q.get_nowait())
        for t in leftovers:
            t.cancel()
        await asyncio.gather(*self._tasks, *leftovers, return_exceptions=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- internals ---
    def _begin(self):
        self._pending += 1
        self._idle.clear()

    def _finish(self):
        self._pending = max(0, self._pending - 1)
        if self._pending == 0:
            self._idle.set()

    async def _warm_up(self):
        """Throwaway request so the first real reply isn't the slow one."""
        t0 = time.perf_counter()
        try:
            comm = edge_tts.Communicate("Ready.", self.voice, rate=self.rate)
            await comm.save(str(self.tmp / "warmup.mp3"))
            if self.debug:
                print(f"[debug] voice warmed up in {time.perf_counter() - t0:.2f}s")
        except Exception as e:
            if self.debug:
                print(f"[debug] warm-up failed: {e}")

    async def _synth(self, text: str, t0: float) -> Path:
        async with self._sem:
            path = self.tmp / f"{uuid.uuid4().hex}.mp3"
            comm = edge_tts.Communicate(text, self.voice, rate=self.rate)
            await comm.save(str(path))
            if self.debug:
                print(f"\n[debug] audio ready in {time.perf_counter() - t0:.2f}s: {text[:30]!r}")
            return path

    async def _play_worker(self):
        while True:
            task = await self._play_q.get()
            path = None
            try:
                path = await task
                sound = playsound(str(path), block=False)
                while sound.is_alive():
                    await asyncio.sleep(0.05)
            except asyncio.CancelledError:
                raise
            except Exception as e:
                print(f"\n[Voice error: {e}]")
            finally:
                if path:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                self._finish()