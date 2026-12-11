import os
import sys
from flask import Flask, render_template, request, jsonify
from werkzeug.utils import secure_filename
import database
from transcribe_service import transcription_service

# Support both normal execution and PyInstaller bundled paths
if getattr(sys, "frozen", False):
    BASE_DIR = sys._MEIPASS
    DATA_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_DIR = BASE_DIR

# Ensure SQLite and uploaded media live in a persistent directory
database.DB_PATH = os.path.join(DATA_DIR, "videos.db")

MEDIA_FOLDER = os.path.join(DATA_DIR, "static", "media")
os.makedirs(MEDIA_FOLDER, exist_ok=True)

app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
)

ALLOWED_EXTENSIONS = {"mp4", "mp3", "wav", "m4a", "webm"}


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# Initialize SQLite database on startup
database.init_db()


@app.route("/")
def index():
    """Renders the main single-page Jinja2 application with included components."""
    return render_template("index.html")


@app.route("/api/videos", methods=["GET"])
def list_videos():
    """Returns all video metadata items from SQLite."""
    videos = database.get_all_videos()
    return jsonify(videos)


@app.route("/api/videos/<int:video_id>", methods=["GET"])
def get_video(video_id: int):
    """Returns a single video with its full word-level JSON transcript."""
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
    """Updates video metadata (title, category) and transcript JSON in SQLite."""
    existing = database.get_video_by_id(video_id)
    if not existing:
        return jsonify({"error": "Video not found"}), 404

    payload = request.get_json(silent=True) or {}
    title = (payload.get("title") or "").strip()
    category = (payload.get("category") or "").strip() or "General"
    transcript = payload.get("transcript")

    if not title:
        return jsonify({"error": "Title cannot be empty"}), 400
    if not isinstance(transcript, dict) or not isinstance(transcript.get("words"), list):
        return jsonify({"error": "Transcript must be an object containing a 'words' list"}), 400

    database.update_video_transcript_and_meta(video_id, title, category, transcript)
    updated = database.get_video_by_id(video_id)
    return jsonify(updated)


@app.route("/api/upload", methods=["POST"])
def upload_and_transcribe():
    """Handles audio/video upload, runs transcription service, and saves to SQLite."""
    if "file" not in request.files:
        return jsonify({"error": "No file uploaded"}), 400

    file = request.files["file"]
    if file.filename == "" or not allowed_file(file.filename):
        return jsonify({"error": "Invalid file type. Allowed: mp4, mp3, wav, m4a, webm"}), 400

    custom_title = request.form.get("title", "")
    custom_category = request.form.get("category", "")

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
        )

        created_video = database.get_video_by_id(new_id)
        return jsonify(created_video), 201

    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)