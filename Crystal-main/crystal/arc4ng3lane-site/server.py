#!/usr/bin/env python3
"""Servidor do site arc4ng3lane.crystalbot.xyz (só biblioteca padrão do Python)."""
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

ROOT = os.path.dirname(os.path.abspath(__file__))
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8004"))

ROUTES = {
    "/home": "/home.html",
    "/portfolio": "/portfolio.html",
    "/contato": "/contato.html",
    "/projetos": "/projetos.html",
}
STATIC_FILES = {"/style.css", "/script.js"}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def _handle(self):
        path = urlsplit(self.path).path
        if len(path) > 1:
            path = path.rstrip("/")

        if path in ("", "/", "/index", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/home")
            self.end_headers()
            return False

        if path in ROUTES:
            self.path = ROUTES[path]
            return True

        if path in STATIC_FILES or path.startswith("/assets/"):
            self.path = path
            return True

        self._not_found()
        return False

    def _not_found(self):
        try:
            with open(os.path.join(ROOT, "404.html"), "rb") as f:
                body = f.read()
        except OSError:
            body = b"404"
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        if self._handle():
            super().do_GET()

    def do_HEAD(self):
        if self._handle():
            super().do_HEAD()

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.path.startswith("/assets/") or self.path.endswith((".css", ".js")):
            self.send_header("Cache-Control", "public, max-age=3600")
        else:
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()


if __name__ == "__main__":
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"arc4ng3lane-site rodando em http://{HOST}:{PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
