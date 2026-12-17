"""Local web server: serves web/ and passes requests to the router code."""

import json
import re
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .kumo_client import KumoClient
from .live import LiveSession
from .settings import APP_ROOT
from .show import show_from_videohub_text, validate_show
from .transfer import read_show, send_show
from .videohub_client import VideohubClient

WEB_FILES = {
    "/": ("index.html", "text/html"),
    "/style.css": ("style.css", "text/css"),
    "/app.js": ("app.js", "text/javascript"),
    "/drawioImport.js": ("drawioImport.js", "text/javascript"),
    "/live": ("live.html", "text/html"),
    "/live.js": ("live.js", "text/javascript"),
    "/shared.js": ("shared.js", "text/javascript"),
}
LIVE_HEARTBEAT = 15   # seconds; a quiet event stream still sends this often, to notice a closed page


def make_client(brand, address, settings):
    if brand == "KUMO":
        return KumoClient(address, settings["kumo_port"])
    if brand == "Videohub":
        return VideohubClient(address, settings["videohub_port"])
    raise ValueError("Pick KUMO or Videohub.")


def make_server(settings):
    router_lock = threading.Lock()   # one conversation with a router at a time

    def save_backup(show):
        settings["backup_dir"].mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^\w. -]", "_", show["name"])
        path = settings["backup_dir"] / f"{name} {datetime.now():%Y-%m-%d %H.%M.%S}.json"
        path.write_text(json.dumps(show, indent=2))
        return path

    live = LiveSession(lambda brand, ip: make_client(brand, ip, settings), save_backup, settings["log_dir"])

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def _send(self, code, body, content_type="application/json"):
            self.send_response(code)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code, data):
            self._send(code, json.dumps(data).encode())

        def _is_local(self):
            """Keep other web sites from driving the router through this app."""
            return (self.headers.get("Host") or "").rsplit(":", 1)[0] in ("127.0.0.1", "localhost")

        def do_GET(self):
            if self._is_local() and self.path == "/api/live/events":
                return self._live_events()
            if not self._is_local() or self.path not in WEB_FILES:
                return self._json(404, {"error": "Not found"})
            name, content_type = WEB_FILES[self.path]
            self._send(200, (APP_ROOT / "web" / name).read_bytes(), content_type)

        def do_POST(self):
            if not self._is_local() or self.headers.get("Content-Type") != "application/json":
                return self._json(403, {"error": "Request refused."})
            try:
                request = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                if self.path == "/api/validate":
                    return self._json(200, {"show": validate_show(request.get("show")), "log": []})
                if self.path == "/api/open-videohub-text":
                    show, warnings = show_from_videohub_text(str(request.get("text") or ""),
                                                             str(request.get("name") or ""))
                    return self._json(200, {"show": validate_show(show), "log": warnings})
                if self.path.startswith("/api/live/"):
                    return self._live_request(request)
                if self.path not in ("/api/test", "/api/read", "/api/send"):
                    return self._json(404, {"error": "Unknown request"})
                show = validate_show(request.get("show")) if self.path == "/api/send" else None
                client = make_client(request.get("brand"), str(request.get("ip") or ""), settings)
            except Exception as e:
                return self._json(400, {"error": str(e)})
            if not router_lock.acquire(blocking=False):
                return self._json(409, {"error": "Already talking to a router. Wait for that to finish."})
            try:
                with client:
                    self._router_job(client, request, show)
            finally:
                router_lock.release()

        def _live_request(self, request):
            if self.path == "/api/live/connect":
                live.connect(request.get("brand"), str(request.get("ip") or ""))
                return self._json(200, {})
            if self.path == "/api/live/disconnect":
                live.disconnect()
                return self._json(200, {})
            if self.path == "/api/live/route":
                route = live.route(request.get("destination"), request.get("source"), bool(request.get("undo")),
                                   request.get("names"))
                return self._json(200, {"route": route})
            if self.path == "/api/live/names":
                return self._json(200, {"sent": live.send_names(validate_show(request.get("show")))})
            return self._json(404, {"error": "Unknown request"})

        def _live_events(self):
            """Server-sent events: the whole live state, each time it changes."""
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            version = None
            try:
                while True:
                    snap = live.wait(version, LIVE_HEARTBEAT)
                    if snap is None:
                        self.wfile.write(b": still here\n\n")
                    else:
                        version = snap["version"]
                        self.wfile.write(b"data: " + json.dumps(snap).encode() + b"\n\n")
                    self.wfile.flush()
            except OSError:
                pass   # the page was closed

        def _router_job(self, client, request, show):
            """Reply with one JSON object per line, so the page can show progress."""
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()

            def emit(data):
                try:
                    self.wfile.write(json.dumps(data).encode() + b"\n")
                    self.wfile.flush()
                except OSError:
                    pass   # page was closed; finish the job rather than stop half way

            def report(done, total, text):
                emit({"done": done, "total": total, "text": text})

            try:
                if self.path == "/api/test":
                    inputs, outputs = client.detect_size()
                    emit({"result": {"inputs": inputs, "outputs": outputs, "model": client.model()}})
                elif self.path == "/api/read":
                    read, warnings = read_show(client, report)
                    emit({"result": {"show": read, "log": warnings}})
                else:
                    log = send_show(client, show, bool(request.get("names")),
                                    bool(request.get("routes")), save_backup, report)
                    emit({"result": {"log": log}})
            except Exception as e:
                emit({"error": str(e)})

    server = ThreadingHTTPServer(("127.0.0.1", settings["app_port"]), Handler)
    server.daemon_threads = True   # open live pages mustn't keep the app from quitting
    server.live = live
    return server
