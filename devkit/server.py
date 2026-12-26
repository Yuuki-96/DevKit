"""The HTTP server behind `devkit serve`."""

import io
import os
import socket
import socketserver
import threading
import time
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

RELOAD_PATH = "/__devkit_reload"
_RELOAD_SNIPPET = (
    b"<script>new EventSource('" + RELOAD_PATH.encode() + b"')"
    b".addEventListener('change', () => location.reload())</script>"
)
_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}


class DevServer(ThreadingHTTPServer):
    allow_reuse_port = False
    # On Windows SO_REUSEADDR lets two servers share a port. On POSIX it only
    # skips the TIME_WAIT delay, without which a quick restart fails to bind.
    allow_reuse_address = os.name != "nt"
    daemon_threads = True
    watcher = None

    def __init__(self, address, handler):
        if ":" in address[0]:
            self.address_family = socket.AF_INET6
        super().__init__(address, handler)

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # Skip HTTPServer.server_bind: its reverse DNS lookup can hang for
        # seconds and we never use the name.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Watcher(threading.Thread):
    """Polls a directory tree and bumps `version` when something changes."""

    def __init__(self, root, interval=0.5):
        super().__init__(daemon=True)
        self.root = root
        self.interval = interval
        self.version = 0
        self.changed = threading.Condition()

    def snapshot(self):
        state = {}
        for folder, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS]
            for name in files:
                path = os.path.join(folder, name)
                try:
                    info = os.stat(path)
                except OSError:
                    continue
                state[path] = (info.st_mtime_ns, info.st_size)
        return state

    def run(self):
        before = self.snapshot()
        while True:
            time.sleep(self.interval)
            after = self.snapshot()
            if after != before:
                before = after
                with self.changed:
                    self.version += 1
                    self.changed.notify_all()


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, spa=False, cors=False, **kwargs):
        self.spa = spa
        self.cors = cors
        super().__init__(*args, **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        if self.cors:
            self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def do_GET(self):
        if self.server.watcher and urlsplit(self.path).path == RELOAD_PATH:
            self.stream_changes()
        else:
            super().do_GET()

    def is_inside_root(self, path):
        root = os.path.realpath(self.directory)
        try:
            return os.path.commonpath([root, os.path.realpath(path)]) == root
        except ValueError:  # different drives on Windows
            return False

    def send_head(self):
        path = self.translate_path(self.path)
        if self.spa and not os.path.exists(path):
            # Client-side routes get index.html; a missing app.js stays a 404.
            if not os.path.splitext(urlsplit(self.path).path)[1]:
                self.path = "/index.html"
                path = self.translate_path(self.path)

        # Links that lead out of the served directory look like missing files.
        target = path
        if os.path.isdir(path):
            for index in ("index.html", "index.htm"):
                if os.path.isfile(os.path.join(path, index)):
                    target = os.path.join(path, index)
                    break
        if not self.is_inside_root(path) or not self.is_inside_root(target):
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return None

        is_page = target.lower().endswith((".html", ".htm")) and os.path.isfile(target)
        # A directory without its trailing slash still needs the usual redirect.
        needs_redirect = target != path and not urlsplit(self.path).path.endswith("/")
        if self.server.watcher and is_page and not needs_redirect:
            return self.send_page_with_reload(target)
        return super().send_head()

    def send_page_with_reload(self, path):
        try:
            with open(path, "rb") as fh:
                body = fh.read()
        except OSError:
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return None
        head, tag, tail = body.rpartition(b"</body>")
        body = head + _RELOAD_SNIPPET + tag + tail if tag else body + _RELOAD_SNIPPET
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        return io.BytesIO(body)

    def stream_changes(self):
        watcher = self.server.watcher
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        seen = watcher.version
        try:
            self.wfile.write(b": connected\n\n")
            while True:
                with watcher.changed:
                    watcher.changed.wait_for(lambda: watcher.version != seen, timeout=15)
                if watcher.version != seen:
                    seen = watcher.version
                    self.wfile.write(b"event: change\ndata: \n\n")
                else:
                    self.wfile.write(b": ping\n\n")  # notices closed tabs
        except OSError:
            pass
