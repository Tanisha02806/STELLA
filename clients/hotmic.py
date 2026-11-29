"""Always-on microphone: detects when you start and stop speaking."""
import asyncio
import collections
import os
import time

import numpy as np
import sounddevice as sd

SR = 16000
BLOCK = 512  # 32 ms per block
CALIBRATE_SECONDS = 1.5


class HotMic:
    def __init__(self, loop, out_queue, is_speaking=None, on_barge_in=None, device=None):
        self.loop = loop
        self.out_queue = out_queue
        self.is_speaking = is_speaking    # returns True while Stella is talking
        self.on_barge_in = on_barge_in    # called when you talk over her
        self.device = device

        self.end_silence = float(os.getenv("STELLA_END_SILENCE", "0.8"))
        self.sensitivity = float(os.getenv("STELLA_VAD_SENSITIVITY", "3.0"))
        self.barge_enabled = os.getenv("STELLA_BARGE_IN", "1") == "1"
        self.barge_factor = float(os.getenv("STELLA_BARGE_FACTOR", "1.5"))
        barge_ms = float(os.getenv("STELLA_BARGE_MS", "350"))
        self.barge_blocks = max(3, int(barge_ms / 1000 * SR / BLOCK))
        self.max_utterance = 20.0
        self.min_voiced_blocks = 8  # about a quarter second of real sound

        self.noise = 0.003
        self._calibrating = False
        self._calib = []
        self._stream = None
        self._resume_at = 0.0
        self._preroll = collections.deque(maxlen=20)  # about 0.6 s before you start
        self._reset()

    def _reset(self):
        self._capturing = False
        self._frames = []
        self._loud_run = 0
        self._quiet_run = 0
        self._voiced = 0
        self._preroll.clear()

    @property
    def threshold(self) -> float:
        return max(self.noise * self.sensitivity, 0.004)

    async def start(self):
        self._calibrating = True
        try:
            self._stream = sd.InputStream(
                samplerate=SR,
                channels=1,
                dtype="float32",
                blocksize=BLOCK,
                device=self.device,
                callback=self._callback,
            )
            self._stream.start()
        except sd.PortAudioError as e:
            raise RuntimeError(f"Could not open the microphone: {e}") from e

        print("Measuring room noise... stay quiet for a moment.")
        await asyncio.sleep(CALIBRATE_SECONDS)
        self._calibrating = False
        if self._calib:
            self.noise = max(float(np.median(self._calib)), 0.001)
        print(f"Room noise {self.noise:.4f}, speech trigger at {self.threshold:.4f}")

    def stop(self):
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            self._stream = None

    # --- runs in the audio thread, keep it light ---
    def _callback(self, indata, frames, time_info, status):
        try:
            self._process(indata[:, 0].copy())
        except Exception as e:
            print(f"\n[Mic error: {e}]")

    def _process(self, block):
        now = time.monotonic()
        rms = float(np.sqrt(np.mean(block ** 2)))

        if self._calibrating:
            self._calib.append(rms)
            return

        stella_talking = bool(self.is_speaking and self.is_speaking())
        if stella_talking and not self.barge_enabled:
            # Interruption is off: stay deaf while she talks (plus a short tail)
            self._reset()
            self._resume_at = now + 0.6
            return
        if now < self._resume_at:
            return

        threshold = self.threshold

        if not self._capturing:
            if stella_talking:
                # Stricter trigger while she talks: louder and longer than normal
                trigger, need = threshold * self.barge_factor, self.barge_blocks
            else:
                trigger, need = threshold, 3
                # Learn the background noise level while it's quiet
                self.noise = 0.98 * self.noise + 0.02 * min(rms, threshold)
            self._preroll.append(block)
            self._loud_run = self._loud_run + 1 if rms > trigger else 0
            if self._loud_run >= need:
                self._capturing = True
                self._frames = list(self._preroll)
                self._voiced = self._loud_run
                self._quiet_run = 0
                if stella_talking and self.on_barge_in:
                    self.loop.call_soon_threadsafe(self.on_barge_in)
        else:
            self._frames.append(block)
            if rms > threshold * 0.7:
                self._quiet_run = 0
                self._voiced += 1
            else:
                self._quiet_run += 1
            silence_blocks = int(self.end_silence * SR / BLOCK)
            length = len(self._frames) * BLOCK / SR
            if self._quiet_run >= silence_blocks or length >= self.max_utterance:
                self._finish()

    def _finish(self):
        frames, voiced = self._frames, self._voiced
        self._reset()
        if voiced < self.min_voiced_blocks:
            return  # just a click or a cough
        audio = np.concatenate(frames).astype(np.float32)
        self.loop.call_soon_threadsafe(self.out_queue.put_nowait, audio)