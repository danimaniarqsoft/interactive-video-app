from __future__ import annotations

import io
import logging
import os
from functools import lru_cache
from threading import Lock

import numpy as np
import soundfile as sf

logger = logging.getLogger(__name__)

REPO_ID = os.getenv("KOKORO_REPO_ID", "hexgrad/Kokoro-82M")
SAMPLE_RATE = 24_000
MAX_TEXT_LENGTH = 5000

VOICES = [
    {"id": "af_heart", "name": "Heart (US Female)"},
    {"id": "af_bella", "name": "Bella (US Female)"},
    {"id": "af_nicole", "name": "Nicole (US Female)"},
    {"id": "af_sarah", "name": "Sarah (US Female)"},
    {"id": "af_sky", "name": "Sky (US Female)"},
    {"id": "am_adam", "name": "Adam (US Male)"},
    {"id": "am_michael", "name": "Michael (US Male)"},
    {"id": "bf_emma", "name": "Emma (UK Female)"},
    {"id": "bf_isabella", "name": "Isabella (UK Female)"},
    {"id": "bm_george", "name": "George (UK Male)"},
    {"id": "bm_lewis", "name": "Lewis (UK Male)"},
]
VALID_VOICE_IDS = {v["id"] for v in VOICES}


class TTSService:
    """Lazy-loading, thread-safe Kokoro-82M TTS service."""

    def __init__(self) -> None:
        self._lock = Lock()

    def list_voices(self) -> list[dict[str, str]]:
        return VOICES

    @staticmethod
    @lru_cache(maxsize=2)
    def _get_pipeline(lang_code: str):
        try:
            from kokoro import KPipeline
        except ImportError as exc:
            raise RuntimeError(
                "Kokoro is not installed. Run: uv add 'kokoro>=0.9.4' 'soundfile>=0.12.1' 'numpy>=1.26.0'"
            ) from exc

        logger.info("Loading Kokoro pipeline (lang_code=%s)...", lang_code)
        return KPipeline(lang_code=lang_code, repo_id=REPO_ID)

    def synthesize_wav(
        self,
        text: str,
        voice: str = "af_heart",
        speed: float = 1.0,
    ) -> io.BytesIO:
        cleaned = (text or "").strip()
        if not cleaned:
            raise ValueError("Please provide some text to read aloud.")
        if len(cleaned) > MAX_TEXT_LENGTH:
            raise ValueError(f"Text cannot exceed {MAX_TEXT_LENGTH} characters.")
        if voice not in VALID_VOICE_IDS:
            raise ValueError(f"Unsupported voice: {voice}")
        if not (0.5 <= speed <= 2.0):
            raise ValueError("Speed must be between 0.5 and 2.0.")

        lang_code = "b" if voice.startswith("b") else "a"
        pipeline = self._get_pipeline(lang_code)
        audio_chunks: list[np.ndarray] = []

        with self._lock:
            generator = pipeline(
                cleaned,
                voice=voice,
                speed=speed,
                split_pattern=r"\n+",
            )
            for _, _, audio in generator:
                if audio is None:
                    continue
                if hasattr(audio, "detach"):
                    audio = audio.detach().cpu().numpy()
                chunk = np.asarray(audio, dtype=np.float32).reshape(-1)
                if chunk.size:
                    audio_chunks.append(chunk)

        if not audio_chunks:
            raise RuntimeError("Kokoro did not generate any audio.")

        audio_data = np.concatenate(audio_chunks)
        audio_buffer = io.BytesIO()
        sf.write(
            audio_buffer,
            audio_data,
            samplerate=SAMPLE_RATE,
            format="WAV",
            subtype="PCM_16",
        )
        audio_buffer.seek(0)
        return audio_buffer


tts_service = TTSService()