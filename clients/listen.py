"""Stella's ears: record from the microphone and transcribe locally."""
import os

import numpy as np
import sounddevice as sd

TARGET_SR = 16000  # Whisper expects 16 kHz mono audio


class Listener:
    def __init__(self):
        self.model_name = os.getenv("WHISPER_MODEL", "small.en")
        self.language = os.getenv("WHISPER_LANGUAGE", "en") or None
        mic = os.getenv("MIC_DEVICE", "").strip()
        self.device = int(mic) if mic.isdigit() else None  # None = Windows default
        self._model = None

    def load(self):
        """Load the speech model from disk. Only downloads it if it isn't on this PC yet."""
        if self._model is not None:
            return
        from faster_whisper import WhisperModel

        try:
            # No network check: after the first download the model lives on disk
            self._model = WhisperModel(
                self.model_name, device="cpu", compute_type="int8", local_files_only=True
            )
        except Exception:
            # Not downloaded yet: this is the one time the internet is needed
            self._model = WhisperModel(self.model_name, device="cpu", compute_type="int8")

    def _open_stream(self, samplerate, callback):
        stream = sd.InputStream(
            samplerate=samplerate,
            channels=1,
            dtype="float32",
            device=self.device,
            callback=callback,
        )
        stream.start()
        return stream

    def record(self, stop_event) -> np.ndarray:
        """Record until stop_event is set. Returns mono float32 audio at 16 kHz."""
        chunks = []

        def callback(indata, frames, time_info, status):
            chunks.append(indata.copy())

        sr = TARGET_SR
        try:
            stream = self._open_stream(sr, callback)
        except sd.PortAudioError:
            # Some mics refuse 16 kHz: record at their native rate and resample
            info = sd.query_devices(self.device, "input")
            sr = int(info["default_samplerate"])
            stream = self._open_stream(sr, callback)

        try:
            stop_event.wait()
        finally:
            stream.stop()
            stream.close()

        if not chunks:
            return np.zeros(0, dtype=np.float32)
        audio = np.concatenate(chunks)[:, 0]
        if sr != TARGET_SR:
            n = int(len(audio) * TARGET_SR / sr)
            audio = np.interp(
                np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio
            )
        return audio.astype(np.float32)

    @staticmethod
    def level(audio: np.ndarray) -> float:
        """Peak volume from 0.0 (silence) to 1.0 (maximum)."""
        return float(np.abs(audio).max()) if len(audio) else 0.0

    @staticmethod
    def normalize(audio: np.ndarray, target: float = 0.5, max_gain: float = 40.0) -> np.ndarray:
        """Scale quiet recordings up to a healthy volume."""
        if len(audio) == 0:
            return audio
        loud = float(np.percentile(np.abs(audio), 99.5))  # ignores single clicks
        if loud < 0.003:  # basically silence: don't amplify noise
            return audio
        gain = min(target / loud, max_gain)
        return np.clip(audio * gain, -1.0, 1.0).astype(np.float32)

    def transcribe(
        self,
        audio: np.ndarray,
        vad: bool = True,
        beam_size: int = 5,
        prompt: bool = True,
        vad_threshold: float = 0.3,
        normalize: bool = True,
    ) -> str:
        self.load()
        if len(audio) < TARGET_SR * 0.3:
            return ""
        if normalize:
            audio = self.normalize(audio)
        segments, _ = self._model.transcribe(
            audio,
            language=self.language,
            beam_size=beam_size,
            vad_filter=vad,
            vad_parameters=dict(threshold=vad_threshold, speech_pad_ms=500) if vad else None,
            condition_on_previous_text=False,
            initial_prompt=(
                "A conversation with Stella, a personal voice assistant." if prompt else None
            ),
        )
        return " ".join(s.text.strip() for s in segments).strip()