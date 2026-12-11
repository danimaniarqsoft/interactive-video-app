# Video Transcript Studio

A modular single-page web and desktop application built with **Python**, **Flask**, **Jinja2**, **SQLite**, **Tailwind CSS**, and **`pywebview`**, managed with **`uv`**. Browse videos, study with word-synchronized playback, edit transcripts and metadata, and transcribe media on demand with `faster-whisper`.

## Key Features

- **Single-Page Modular Jinja2 UI:** `templates/index.html` dynamically includes focused component files (`home_cards.html`, `videos_view.html`, `player_view.html`, `editor_view.html`, and `upload_modal.html`).
- **Interactive Word-Synced Playback:** Click any word to jump and play, double-click to seek and pause, replay the last clicked word with `Ctrl`, highlight active words during playback, and toggle video visibility or workspace width.
- **Transcript & Metadata Editor:** Edit video titles, categories, word tokens, and start/end timestamps—or edit and validate raw JSON—saving directly to SQLite.
- **SQLite Storage & On-Demand Transcription:** Stores video metadata, study states (`New`, `Learning`, `Needs Review`, `Understood`, `Mastered`), and transcript JSON in SQLite while referencing media files in `static/media/`.
- **Web & Desktop Modes:** Run in a browser during development or launch as a native desktop window via `pywebview` and package with PyInstaller.

## Project Directory Structure

```text
video-transcript-studio/
├── desktop.py                        # pywebview desktop launcher starting Flask in a background thread
├── desktop.spec                      # PyInstaller build specification
├── pyproject.toml                    # Project dependencies, uv config, and Hatchling build settings
├── uv.lock                           # Locked dependency versions
├── videos.db                         # SQLite database (created automatically on startup)
├── static/
│   └── media/                        # Local audio/video files referenced by SQLite
├── templates/
│   ├── index.html                    # Main single-page application shell
│   └── components/
│       ├── home_cards.html           # Home dashboard cards (Videos, Editor, Upload)
│       ├── videos_view.html          # Searchable, filterable, paginated video library
│       ├── player_view.html          # Interactive video/audio player and word transcript
│       ├── editor_view.html          # Word/timestamp and raw JSON transcript editor
│       └── upload_modal.html         # Upload & transcribe modal dialog
└── src/
    └── video_transcript_studio/
        ├── __init__.py
        ├── db/
        │   ├── __init__.py
        │   └── database.py           # SQLite connection, queries, and transcript/state updates
        ├── services/
        │   ├── __init__.py
        │   └── transcribe_service.py # On-demand transcription service
        └── web/
            ├── __init__.py
            └── app.py                # Flask routes and REST API endpoints
```

## Setup & Commands

### 1. Sync Environment with `uv`

From the project root directory, install dependencies and link the local `video_transcript_studio` package into `.venv`:

```sh
uv sync
```

### 2. Run the Flask Web Server

Start the web application for browser testing and development:

```sh
uv run python -m video_transcript_studio.web.app
```

Open `http://127.0.0.1:5000` in your browser.

### 3. Run the Desktop Application (`pywebview`)

Launch the standalone desktop window:

```sh
uv run python desktop.py
```

### 4. Build Desktop Executable with PyInstaller

Build the packaged desktop app using `desktop.spec`:

```sh
uv run pyinstaller desktop.spec
```

### 5. Database Migration (Using New Package Location)

Initialize the SQLite database using the updated package path (`video_transcript_studio.db.database`):

```sh
uv run python -c "from video_transcript_studio.db import database; database.init_db(); print('DB ready at:', database.DB_PATH)"
```

If you are migrating legacy `.json` transcript files and `.mp4` media files into SQLite using the new database module location, run:

```sh
uv run python -c "
import json, glob, os, shutil
from video_transcript_studio.db import database

database.init_db()
source_dir = 'public/data'
media_dir = 'static/media'
os.makedirs(media_dir, exist_ok=True)

for json_path in sorted(glob.glob(os.path.join(source_dir, '*.json'))):
    base = os.path.splitext(os.path.basename(json_path))[0]
    if base == 'videos':
        continue
    mp4_src = os.path.join(source_dir, f'{base}.mp4')
    if not os.path.exists(mp4_src):
        continue
    mp4_dst = os.path.join(media_dir, f'{base}.mp4')
    if not os.path.exists(mp4_dst):
        shutil.copy2(mp4_src, mp4_dst)
    with open(json_path, 'r', encoding='utf-8') as f:
        transcript_data = json.load(f)
    try:
        database.insert_video(
            title=base,
            category='General',
            state='New',
            media_path=f'media/{base}.mp4',
            transcript_dict=transcript_data,
        )
        print('Migrated:', base)
    except Exception as exc:
        print('Skipped:', base, '-', exc)
"
```

## Data & Transcript Schema

### SQLite `videos` Table (`src/video_transcript_studio/db/database.py`)

Each record in `videos.db` stores:

- `id`: Integer primary key
- `title`: Video title
- `category`: Topic category (defaults to `"General"`)
- `state`: Study progress (`"New"`, `"Learning"`, `"Needs Review"`, `"Understood"`, `"Mastered"`)
- `media_path`: Relative path under `static/` (for example, `"media/example.mp4"`)
- `transcript_json`: JSON string containing word-level timestamps
- `created_at`: Timestamp when added

### Transcript JSON Format

Word-level timestamps power active word highlighting and click-to-seek playback:

```json
{
  "words": [
    { "word": "Welcome", "start": 0.14, "end": 0.52 },
    { "word": "to", "start": 0.53, "end": 0.71 },
    { "word": "this", "start": 0.72, "end": 0.98 }
  ]
}
```