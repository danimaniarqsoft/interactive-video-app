import json
import os
import sqlite3
from typing import Any, Dict, List, Optional

# Default path; app.py can override this to point to the persistent data directory
DB_PATH = os.environ.get("VIDEOS_DB_PATH", "videos.db")

DEFAULT_QUIZ: Dict[str, Any] = {
    "title": "Comprehension Quiz",
    "questions": [],
}

ALLOWED_LEVELS = ("Not Set", "A1", "A2", "B1", "B2", "C1", "C2")
ALLOWED_TEST_TYPES = ("Not Set", "TOEIC", "TOEFL", "IELTS", "OTHER")


def normalize_level(raw_level: Any) -> str:
    """Validates and normalizes CEFR level, defaulting to 'Not Set'."""
    val = str(raw_level or "").strip().upper()
    if val in ("A1", "A2", "B1", "B2", "C1", "C2"):
        return val
    return "Not Set"


def normalize_test_type(raw_type: Any) -> str:
    """Validates and normalizes English test type, defaulting to 'Not Set'."""
    val = str(raw_type or "").strip().upper()
    if val in ("TOEIC", "TOEFL", "IELTS", "OTHER"):
        return val
    return "Not Set"


def get_connection() -> sqlite3.Connection:
    """Creates a SQLite connection with row access by column name."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def normalize_quiz(raw_quiz: Any) -> Dict[str, Any]:
    """Validates and normalizes a quiz dictionary into a consistent structure."""
    if isinstance(raw_quiz, str):
        raw_quiz = json.loads(raw_quiz) if raw_quiz.strip() else {}

    if not isinstance(raw_quiz, dict):
        return {"title": DEFAULT_QUIZ["title"], "questions": []}

    title = str(raw_quiz.get("title") or DEFAULT_QUIZ["title"]).strip() or DEFAULT_QUIZ["title"]
    raw_questions = raw_quiz.get("questions")
    if not isinstance(raw_questions, list):
        return {"title": title, "questions": []}

    normalized_questions: List[Dict[str, Any]] = []
    for idx, q in enumerate(raw_questions):
        if not isinstance(q, dict):
            continue
        question_text = str(q.get("question") or "").strip()
        options = q.get("options")
        if not question_text or not isinstance(options, list):
            continue

        clean_options = [str(opt).strip() for opt in options if str(opt).strip()]
        if len(clean_options) < 2:
            continue

        raw_correct = q.get("correct_indices")
        if not isinstance(raw_correct, list):
            raw_correct = []

        valid_indices = sorted({
            int(i)
            for i in raw_correct
            if isinstance(i, (int, float)) and not isinstance(i, bool) and 0 <= int(i) < len(clean_options)
        })

        q_type = str(q.get("type") or "").strip().lower()
        if q_type not in ("single", "multiple"):
            q_type = "multiple" if len(valid_indices) > 1 else "single"

        explanation = str(q.get("explanation") or "").strip()

        normalized_questions.append({
            "id": str(q.get("id") or f"q{idx + 1}"),
            "question": question_text,
            "type": q_type,
            "options": clean_options,
            "correct_indices": valid_indices,
            "explanation": explanation,
        })

    return {
        "title": title,
        "questions": normalized_questions,
    }


def init_db() -> None:
    """Initializes the videos and writing_documents tables and migrates existing tables if needed."""
    with get_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                category TEXT NOT NULL DEFAULT 'General',
                level TEXT NOT NULL DEFAULT 'Not Set',
                english_test_type TEXT NOT NULL DEFAULT 'Not Set',
                state TEXT NOT NULL DEFAULT 'New',
                media_path TEXT NOT NULL,
                transcript_json TEXT NOT NULL,
                quiz_json TEXT NOT NULL DEFAULT '{"title": "Comprehension Quiz", "questions": []}'
            )
            """
        )

        # Safe migrations for existing videos databases
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(videos)").fetchall()}
        if "quiz_json" not in columns:
            conn.execute(
                """
                ALTER TABLE videos
                ADD COLUMN quiz_json TEXT NOT NULL DEFAULT '{"title": "Comprehension Quiz", "questions": []}'
                """
            )
        if "level" not in columns:
            conn.execute(
                "ALTER TABLE videos ADD COLUMN level TEXT NOT NULL DEFAULT 'Not Set'"
            )
        if "english_test_type" not in columns:
            conn.execute(
                "ALTER TABLE videos ADD COLUMN english_test_type TEXT NOT NULL DEFAULT 'Not Set'"
            )

        # New table for English Writing Practice documents
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS writing_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                goal TEXT NOT NULL DEFAULT 'General',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()


def get_all_videos() -> List[Dict[str, Any]]:
    """Returns metadata for all videos ordered by id descending."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, category, level, english_test_type, state, media_path
            FROM videos
            ORDER BY id DESC
            """
        ).fetchall()
        results = []
        for row in rows:
            item = dict(row)
            item["level"] = normalize_level(item.get("level"))
            item["english_test_type"] = normalize_test_type(item.get("english_test_type"))
            results.append(item)
        return results


def get_video_by_id(video_id: int) -> Optional[Dict[str, Any]]:
    """Returns a single video with parsed transcript and quiz dictionaries."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, title, category, level, english_test_type, state, media_path, transcript_json, quiz_json
            FROM videos
            WHERE id = ?
            """,
            (video_id,),
        ).fetchone()
        if not row:
            return None

        transcript_data = json.loads(row["transcript_json"] or '{"words": []}')
        quiz_data = normalize_quiz(row["quiz_json"] or "{}")

        return {
            "id": row["id"],
            "title": row["title"],
            "category": row["category"],
            "level": normalize_level(row["level"]),
            "english_test_type": normalize_test_type(row["english_test_type"]),
            "state": row["state"],
            "media_path": row["media_path"],
            "transcript": transcript_data,
            "quiz": quiz_data,
        }


def insert_video(
    title: str,
    category: str,
    state: str,
    media_path: str,
    transcript_dict: Dict[str, Any],
    quiz_dict: Optional[Dict[str, Any]] = None,
    level: str = "Not Set",
    english_test_type: str = "Not Set",
) -> int:
    """Inserts a new video record with metadata, transcript, and quiz JSON into SQLite."""
    normalized_quiz = normalize_quiz(quiz_dict or DEFAULT_QUIZ)
    clean_level = normalize_level(level)
    clean_test_type = normalize_test_type(english_test_type)

    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO videos (title, category, level, english_test_type, state, media_path, transcript_json, quiz_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                title,
                category,
                clean_level,
                clean_test_type,
                state,
                media_path,
                json.dumps(transcript_dict, ensure_ascii=False),
                json.dumps(normalized_quiz, ensure_ascii=False),
            ),
        )
        conn.commit()
        return int(cursor.lastrowid)


def update_video_state(video_id: int, new_state: str) -> None:
    """Updates the study state of a video."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE videos SET state = ? WHERE id = ?",
            (new_state, video_id),
        )
        conn.commit()


def update_video_transcript_and_meta(
    video_id: int,
    title: str,
    category: str,
    transcript_dict: Dict[str, Any],
    level: str = "Not Set",
    english_test_type: str = "Not Set",
) -> None:
    """Updates video title, category, level, test type, and transcript JSON."""
    clean_level = normalize_level(level)
    clean_test_type = normalize_test_type(english_test_type)

    with get_connection() as conn:
        conn.execute(
            """
            UPDATE videos
            SET title = ?, category = ?, level = ?, english_test_type = ?, transcript_json = ?
            WHERE id = ?
            """,
            (
                title,
                category,
                clean_level,
                clean_test_type,
                json.dumps(transcript_dict, ensure_ascii=False),
                video_id,
            ),
        )
        conn.commit()


def update_video_quiz(video_id: int, quiz_dict: Dict[str, Any]) -> Dict[str, Any]:
    """Updates and persists a video's quiz JSON."""
    normalized_quiz = normalize_quiz(quiz_dict)
    with get_connection() as conn:
        conn.execute(
            "UPDATE videos SET quiz_json = ? WHERE id = ?",
            (json.dumps(normalized_quiz, ensure_ascii=False), video_id),
        )
        conn.commit()
    return normalized_quiz


# ==================== WRITING DOCUMENTS CRUD ====================

def list_writing_documents() -> List[Dict[str, Any]]:
    """Returns all writing practice documents ordered by most recently updated."""
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, title, content, goal, created_at, updated_at
            FROM writing_documents
            ORDER BY updated_at DESC, id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def get_writing_document(doc_id: int) -> Optional[Dict[str, Any]]:
    """Returns a single writing practice document by ID."""
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT id, title, content, goal, created_at, updated_at
            FROM writing_documents
            WHERE id = ?
            """,
            (doc_id,),
        ).fetchone()
    return dict(row) if row else None


def create_writing_document(
    title: str = "Untitled Note",
    content: str = "",
    goal: str = "General",
) -> int:
    """Creates a new writing practice document and returns its ID."""
    clean_title = (title or "").strip() or "Untitled Note"
    clean_goal = (goal or "").strip() or "General"
    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO writing_documents (title, content, goal)
            VALUES (?, ?, ?)
            """,
            (clean_title, content or "", clean_goal),
        )
        conn.commit()
        return int(cursor.lastrowid)


def update_writing_document(
    doc_id: int,
    title: str,
    content: str,
    goal: str = "General",
) -> Optional[Dict[str, Any]]:
    """Updates an existing writing document's title, content, and goal."""
    clean_title = (title or "").strip() or "Untitled Note"
    clean_goal = (goal or "").strip() or "General"
    with get_connection() as conn:
        conn.execute(
            """
            UPDATE writing_documents
            SET title = ?, content = ?, goal = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (clean_title, content or "", clean_goal, doc_id),
        )
        conn.commit()
    return get_writing_document(doc_id)


def delete_writing_document(doc_id: int) -> bool:
    """Deletes a writing practice document by ID."""
    with get_connection() as conn:
        cursor = conn.execute(
            "DELETE FROM writing_documents WHERE id = ?",
            (doc_id,),
        )
        conn.commit()
        return cursor.rowcount > 0