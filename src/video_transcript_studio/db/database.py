import os
import json
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "videos.db")


def get_db_connection():
    """Creates a SQLite connection with dictionary-like row access."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Creates the videos table if it does not already exist."""
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = get_db_connection()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT 'General',
            state TEXT NOT NULL DEFAULT 'New',
            media_path TEXT NOT NULL UNIQUE,
            transcript_json TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()


def get_all_videos():
    """Fetches all video metadata rows for list and editor selection."""
    conn = get_db_connection()
    rows = conn.execute(
        "SELECT id, title, category, state, media_path FROM videos ORDER BY id ASC"
    ).fetchall()
    conn.close()
    return [dict(row) for row in rows]


def get_video_by_id(video_id: int):
    """Fetches a single video record including its parsed JSON transcript."""
    conn = get_db_connection()
    row = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()
    conn.close()
    if not row:
        return None
    data = dict(row)
    data["transcript"] = json.loads(data["transcript_json"])
    del data["transcript_json"]
    return data


def insert_video(title: str, category: str, state: str, media_path: str, transcript_dict: dict):
    """Inserts a newly transcribed video record into SQLite."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO videos (title, category, state, media_path, transcript_json)
        VALUES (?, ?, ?, ?, ?)
        """,
        (title, category, state, media_path, json.dumps(transcript_dict, ensure_ascii=False))
    )
    new_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return new_id


def update_video_state(video_id: int, new_state: str):
    """Updates the study state (New, Learning, Needs Review, Understood, Mastered)."""
    conn = get_db_connection()
    conn.execute("UPDATE videos SET state = ? WHERE id = ?", (new_state, video_id))
    conn.commit()
    conn.close()


def update_video_transcript_and_meta(video_id: int, title: str, category: str, transcript_dict: dict):
    """Updates video title, category, and transcript JSON in SQLite."""
    conn = get_db_connection()
    conn.execute(
        """
        UPDATE videos
        SET title = ?, category = ?, transcript_json = ?
        WHERE id = ?
        """,
        (title, category, json.dumps(transcript_dict, ensure_ascii=False), video_id)
    )
    conn.commit()
    conn.close()