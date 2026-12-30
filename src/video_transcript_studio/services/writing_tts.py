from __future__ import annotations

import io
import logging
import os
from functools import lru_cache
from threading import Lock

import numpy as np
import soundfile as sf
from flask import Blueprint, jsonify, request, send_file
from kokoro import KPipeline

logger = logging.getLogger(__name__)

tts_bp = Blueprint("writing_tts", __name__, url_prefix="/api/writing/tts")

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

_inference_lock = Lock()


@lru_cache(maxsize=2)
def _get_pipeline(lang_code: str) -> KPipeline:
    """Lazy-load and cache Kokoro pipeline per language code ('a' or 'b')."""
    logger.info("Loading Kokoro pipeline (lang_code=%s)...", lang_code)
    return KPipeline(lang_code=lang_code, repo_id=REPO_ID)


@tts_bp.get("/voices")
def get_voices():
    return jsonify({"voices": VOICES})


@tts_bp.post("/generate")
def generate_speech():
    data = request.get_json(silent=True) or {}
    text = str(data.get("text", "")).strip()
    voice = str(data.get("voice", "af_heart"))

    try:
        speed = float(data.get("speed", 1.0))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid speed value."}), 400

    if not text:
        return jsonify({"error": "Please provide some text to read aloud."}), 400
    if len(text) > MAX_TEXT_LENGTH:
        return jsonify({"error": f"Text cannot exceed {MAX_TEXT_LENGTH} characters."}), 400
    if voice not in VALID_VOICE_IDS:
        return jsonify({"error": f"Unsupported voice: {voice}"}), 400
    if not (0.5 <= speed <= 2.0):
        return jsonify({"error": "Speed must be between 0.5 and 2.0."}), 400

    lang_code = "b" if voice.startswith("b") else "a"

    try:
        pipeline = _get_pipeline(lang_code)
        audio_chunks: list[np.ndarray] = []

        with _inference_lock:
            for _, _, audio in pipeline(text, voice=voice, speed=speed, split_pattern=r"\n+"):
                if audio is None:
                    continue
                if hasattr(audio, "detach"):
                    audio = audio.detach().cpu().numpy()
                chunk = np.asarray(audio, dtype=np.float32).reshape(-1)
                if chunk.size:
                    audio_chunks.append(chunk)

        if not audio_chunks:
            return jsonify({"error": "Kokoro did not generate any audio."}), 500

        audio_data = np.concatenate(audio_chunks)
        audio_buffer = io.BytesIO()
        sf.write(audio_buffer, audio_data, samplerate=SAMPLE_RATE, format="WAV", subtype="PCM_16")
        audio_buffer.seek(0)

        return send_file(
            audio_buffer,
            mimetype="audio/wav",
            as_attachment=False,
            download_name="kokoro-writing.wav",
        )
    except Exception as exc:
        logger.exception("Speech generation failed.")
        return jsonify({"error": f"Speech generation failed: {exc}"}), 500