import logging
import os
import socket
import threading
import webview

from video_transcript_studio.web.app import app

os.environ["QT_QPA_PLATFORMTHEME"] = "generic"
os.environ["QT_STYLE_OVERRIDE"] = "Fusion"
os.environ["GSETTINGS_BACKEND"] = "memory"


def find_free_port() -> int:
    """Finds an available localhost TCP port dynamically."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def run_flask(port: int) -> None:
    """Runs the Flask development/local server in a background thread."""
    log = logging.getLogger("werkzeug")
    log.setLevel(logging.ERROR)
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)


if __name__ == "__main__":
    port = find_free_port()
    server_thread = threading.Thread(target=run_flask, args=(port,), daemon=True)
    server_thread.start()

    # Plain URL without Markdown bracket formatting
    webview.create_window(
        title="Video Transcript Studio",
        url=f"http://127.0.0.1:{port}",
        width=1300,
        height=850,
        resizable=True,
        min_size=(900, 600),
        zoomable=True,
    )

    webview.start(gui="qt")
    