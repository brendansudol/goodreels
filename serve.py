"""Serve Goodreels on this Mac and refresh its snapshot on request."""
import argparse
import json
import re
import subprocess
import sys
import threading
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
LOCK = threading.Lock()
STATUS = {"busy": False, "error": ""}


def snapshot_date():
    with (ROOT / "data" / "catalog.js").open(encoding="utf-8") as catalog:
        match = re.search(r'"updated":"([^"]+)"', catalog.read(160))
    return match.group(1) if match else None


def refresh(scores_only):
    error, notice = "", ""
    try:
        args = ["--scores-only"] if scores_only else []
        run = subprocess.run([sys.executable, "-B", str(ROOT / "refresh_catalog.py"), *args],
                             stdout=subprocess.PIPE, text=True, check=True)
        lines = run.stdout.strip().splitlines()
        notice = lines[-1] if lines else ""
    except Exception as exc:
        print(f"Catalog refresh failed: {exc}", file=sys.stderr, flush=True)
        error = "The data source could not complete the refresh. Your previous catalog is still available."
    finally:
        with LOCK:
            STATUS.update(busy=False, error=error, notice=notice)


class GoodreelsHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def json_response(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def local_host(self):
        port = self.server.server_address[1]
        return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

    def do_GET(self):
        if not self.local_host():
            self.send_error(403)
            return
        if urlsplit(self.path).path == "/api/catalog-status":
            with LOCK:
                self.json_response(200, {"app": "goodreel", "supportsScoreRefresh": True, **STATUS, "updated": snapshot_date()})
            return
        super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path not in ("/api/refresh", "/api/refresh-scores"):
            self.send_error(404)
            return
        origin = self.headers.get("Origin")
        if (not self.local_host() or self.headers.get("X-Goodreel-Refresh") != "1"
                or (origin and origin != "http://" + self.headers["Host"])):
            self.send_error(403)
            return
        with LOCK:
            if not STATUS["busy"]:
                scores_only = path == "/api/refresh-scores"
                STATUS.update(busy=True, scoresOnly=scores_only, error="", notice="")
                threading.Thread(target=refresh, args=(scores_only,), daemon=True).start()
        self.json_response(202, {"busy": True})

    def list_directory(self, path):
        self.send_error(404)
        return None

    def end_headers(self):
        if urlsplit(self.path).path == "/data/catalog.js":
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open Goodreels in the default browser")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}"
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), GoodreelsHandler)
    except OSError as error:
        try:
            with urlopen(url + "/api/catalog-status", timeout=2) as response:
                running = json.load(response).get("app") == "goodreel"
        except (OSError, ValueError):
            running = False
        if not running:
            sys.exit(f"Could not start Goodreels on port {args.port}: {error}")
        print(f"Goodreels is already running at {url}")
        if args.open:
            webbrowser.open(url)
        return
    print(f"Goodreels is running at {url}. Press Control-C to stop.", flush=True)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
