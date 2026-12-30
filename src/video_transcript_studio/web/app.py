import json
import os
from pathlib import Path
import sys
from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.utils import secure_filename

from video_transcript_studio.db import database
from video_transcript_studio.services.transcribe_service import transcription_service
from video_transcript_studio.services.tts_service import tts_service
from video_transcript_studio.services.writing_service import writing_service

# Support both normal execution from project root and PyInstaller frozen binaries
if getattr(sys, "frozen", False):
    ASSET_ROOT = Path(sys._MEIPASS)
    DATA_ROOT = Path(sys.executable).resolve().parent
else:
    # src/video_transcript_studio/web/app.py -> parents[3] is the project root
    ASSET_ROOT = Path(__file__).resolve().parents[3]
    DATA_ROOT = ASSET_ROOT

TEMPLATE_DIR = ASSET_ROOT / "templates"
STATIC_DIR = ASSET_ROOT / "static"
MEDIA_FOLDER = DATA_ROOT / "static" / "media"

# Point SQLite database to persistent project/data directory
database.DB_PATH = str(DATA_ROOT / "videos.db")
os.makedirs(MEDIA_FOLDER, exist_ok=True)

app = Flask(
    __name__,
    template_folder=str(TEMPLATE_DIR),
    static_folder=str(STATIC_DIR),
)
app.config["TEMPLATES_AUTO_RELOAD"] = True

ALLOWED_EXTENSIONS = {"mp4", "mp3", "wav", "m4a", "webm"}


def allowed_file(filename: str) -> bool:
    """Checks whether an uploaded filename has an allowed media extension."""
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _get_latest_asset_mtime() -> float:
    """Returns the newest modification timestamp across template and static files."""
    latest = 0.0
    for root_dir in (TEMPLATE_DIR, STATIC_DIR):
        if not root_dir.exists():
            continue
        for path in root_dir.rglob("*"):
            if path.is_file():
                try:
                    mtime = path.stat().st_mtime
                    if mtime > latest:
                        latest = mtime
                except OSError:
                    pass
    return latest


def _parse_upload_quiz() -> dict:
    """Reads quiz data from an uploaded JSON file or form field in /api/upload."""
    # 1. Check if a .json quiz file was attached
    quiz_file = request.files.get("quiz_file")
    if quiz_file and quiz_file.filename:
        raw_text = quiz_file.read().decode("utf-8")
        parsed = json.loads(raw_text)
        return database.normalize_quiz(parsed)

    # 2. Otherwise check the 'quiz_json' form string
    raw_quiz_json = (request.form.get("quiz_json") or "").strip()
    if raw_quiz_json:
        parsed = json.loads(raw_quiz_json)
        return database.normalize_quiz(parsed)

    return database.DEFAULT_QUIZ


# Ensure SQLite tables exist before handling requests
database.init_db()


@app.route("/__dev/reload-token")
def dev_reload_token():
    """Development-only endpoint returning the latest template/static mtime."""
    if not app.debug:
        return jsonify({"error": "Not found"}), 404
    return jsonify({"mtime": _get_latest_asset_mtime()})


@app.route("/")
def index():
    """Renders the main single-page Jinja2 application with included components."""
    return render_template("index.html")


@app.route("/api/videos", methods=["GET"])
def list_videos():
    """Returns all video metadata items from SQLite."""
    return jsonify(database.get_all_videos())


@app.route("/api/videos/<int:video_id>", methods=["GET"])
def get_video(video_id: int):
    """Returns a single video with its transcript and quiz data."""
    video = database.get_video_by_id(video_id)
    if not video:
        return jsonify({"error": "Video not found"}), 404
    return jsonify(video)


@app.route("/api/videos/<int:video_id>/state", methods=["POST"])
def update_state(video_id: int):
    """Persists study progress status updates to SQLite."""
    payload = request.get_json(silent=True) or {}
    new_state = payload.get("state")
    if not new_state:
        return jsonify({"error": "Missing state parameter"}), 400

    database.update_video_state(video_id, new_state)
    return jsonify({"status": "ok", "state": new_state})


@app.route("/api/videos/<int:video_id>/transcript", methods=["PUT"])
def save_transcript(video_id: int):
    """Updates video metadata (title, category, level, test type) and transcript JSON in SQLite."""
    existing = database.get_video_by_id(video_id)
    if not existing:
        return jsonify({"error": "Video not found"}), 404

    payload = request.get_json(silent=True) or {}
    title = (payload.get("title") or "").strip()
    category = (payload.get("category") or "").strip() or "General"
    level = payload.get("level", existing.get("level", "Not Set"))
    english_test_type = payload.get("english_test_type", existing.get("english_test_type", "Not Set"))
    transcript = payload.get("transcript")

    if not title:
        return jsonify({"error": "Title cannot be empty"}), 400
    if not isinstance(transcript, dict) or not isinstance(transcript.get("words"), list):
        return jsonify({"error": "Transcript must be an object containing a 'words' list"}), 400

    database.update_video_transcript_and_meta(
        video_id=video_id,
        title=title,
        category=category,
        transcript_dict=transcript,
        level=level,
        english_test_type=english_test_type,
    )
    updated = database.get_video_by_id(video_id)
    return jsonify(updated)


@app.route("/api/videos/<int:video_id>/quiz", methods=["PUT"])
def save_quiz(video_id: int):
    """Updates a video's quiz questions in SQLite."""
    existing = database.get_video_by_id(video_id)
    if not existing:
        return jsonify({"error": "Video not found"}), 404

    payload = request.get_json(silent=True) or {}
    quiz_payload = payload.get("quiz", payload)
    normalized = database.update_video_quiz(video_id, quiz_payload)
    return jsonify({"status": "ok", "quiz": normalized})


@app.route("/api/upload", methods=["POST"])
def upload_and_transcribe():
    """Handles audio/video upload, metadata, optional quiz JSON, transcription, and SQLite save."""
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400

    file = request.files["file"]
    if file.filename == "" or not allowed_file(file.filename):
        return jsonify({"error": "Invalid file type. Allowed: mp4, mp3, wav, m4a, webm"}), 400

    try:
        quiz_dict = _parse_upload_quiz()
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        return jsonify({"error": f"Invalid quiz JSON: {exc}"}), 400

    custom_title = request.form.get("title", "")
    custom_category = request.form.get("category", "")
    level = request.form.get("level", "Not Set")
    english_test_type = request.form.get("english_test_type", "Not Set")

    filename = secure_filename(file.filename)
    save_path = os.path.join(MEDIA_FOLDER, filename)
    file.save(save_path)

    try:
        result = transcription_service.process_media_file(
            file_path=save_path,
            custom_title=custom_title,
            custom_category=custom_category,
        )

        new_id = database.insert_video(
            title=result["title"],
            category=result["category"],
            state="New",
            media_path=f"media/{filename}",
            transcript_dict=result["transcript"],
            quiz_dict=quiz_dict,
            level=level,
            english_test_type=english_test_type,
        )

        created_video = database.get_video_by_id(new_id)
        return jsonify(created_video), 201

    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==================== ENGLISH WRITING PRACTICE API ====================

@app.route("/api/writing/docs", methods=["GET"])
def list_writing_docs():
    """Returns all saved writing practice documents."""
    return jsonify(database.list_writing_documents())


@app.route("/api/writing/docs", methods=["POST"])
def create_writing_doc():
    """Creates a new writing practice document in SQLite."""
    payload = request.get_json(silent=True) or {}
    new_id = database.create_writing_document(
        title=payload.get("title", "Untitled Note"),
        content=payload.get("content", ""),
        goal=payload.get("goal", "General"),
    )
    return jsonify(database.get_writing_document(new_id)), 201


@app.route("/api/writing/docs/<int:doc_id>", methods=["PUT"])
def update_writing_doc(doc_id: int):
    """Updates a writing practice document's title, content, and goal."""
    existing = database.get_writing_document(doc_id)
    if not existing:
        return jsonify({"error": "Document not found"}), 404

    payload = request.get_json(silent=True) or {}
    updated = database.update_writing_document(
        doc_id=doc_id,
        title=payload.get("title", existing["title"]),
        content=payload.get("content", existing["content"]),
        goal=payload.get("goal", existing["goal"]),
    )
    return jsonify(updated)


@app.route("/api/writing/docs/<int:doc_id>", methods=["DELETE"])
def delete_writing_doc(doc_id: int):
    """Deletes a writing practice document."""
    deleted = database.delete_writing_document(doc_id)
    if not deleted:
        return jsonify({"error": "Document not found"}), 404
    return jsonify({"status": "deleted"})


@app.route("/api/writing/live-check", methods=["POST"])
def writing_live_check():
    """Fast rule-based typo check triggered after the user pauses typing."""
    payload = request.get_json(silent=True) or {}
    text = payload.get("text", "")
    return jsonify({"issues": writing_service.live_check(text)})


@app.route("/api/writing/suggest", methods=["POST"])
def writing_suggest():
    """Calls the configured Hugging Face model to generate improvement cards."""
    payload = request.get_json(silent=True) or {}
    text = (payload.get("text") or "").strip()
    model_key = payload.get("model", "qwen")
    goal = payload.get("goal", "General")

    if not text:
        return jsonify({"error": "Please write some text before requesting suggestions."}), 400

    try:
        result = writing_service.suggest_improvements(
            text=text,
            model_key=model_key,
            goal=goal,
        )
        return jsonify(result)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/writing/tts/voices", methods=["GET"])
def writing_tts_voices():
    """Returns available Kokoro TTS voices."""
    return jsonify({"voices": tts_service.list_voices()})


@app.route("/api/writing/tts/generate", methods=["POST"])
def writing_tts_generate():
    """Synthesizes speech from writing editor text (or highlighted selection) via Kokoro."""
    payload = request.get_json(silent=True) or {}
    text = str(payload.get("text", ""))
    voice = str(payload.get("voice", "af_heart"))

    try:
        speed = float(payload.get("speed", 1.0))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid speed value."}), 400

    try:
        audio_buffer = tts_service.synthesize_wav(text=text, voice=voice, speed=speed)
        return send_file(
            audio_buffer,
            mimetype="audio/wav",
            as_attachment=False,
            download_name="kokoro-writing.wav",
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": f"Speech generation failed: {exc}"}), 500


def main():
    app.run(host="127.0.0.1", port=5000, debug=True)


if __name__ == "__main__":
    main()