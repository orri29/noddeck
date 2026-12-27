"""Local web server: takes the hooks from Claude Code and serves the settings page.

Only reachable from this Mac (127.0.0.1). Every request needs the token, except for the empty settings page
itself. The Host check keeps websites in your browser from talking to it under another name.
"""
import base64
import hmac
import json
import os
import select
import socket
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import actions, cards, config

MAX_BODY = 32 * 1024 * 1024   # a hook carries the whole content of a file Claude wants to write
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "settings.html")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port, core, link):
        super().__init__(("127.0.0.1", port), Handler)
        self.core, self.link, self.token = core, link, config.token()


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *_):
        pass   # requests contain what Claude is doing, that does not belong in a log

    def _send(self, code, body=b"", kind="application/json", extra=()):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code=200):
        self._send(code, json.dumps(data, ensure_ascii=False).encode())

    def _host_ok(self):
        port = self.server.server_address[1]
        return self.headers.get("Host") in ("127.0.0.1:%d" % port, "localhost:%d" % port)

    def _token_ok(self):
        return hmac.compare_digest((self.headers.get("X-Deck-Token") or "").encode(), self.server.token.encode())

    def _allowed(self):
        if self._host_ok() and self._token_ok():
            return True
        self.close_connection = True
        self._json({"error": "Please open the settings again: sh install.sh settings"}, 403)
        return False

    def _body(self):
        size = int(self.headers.get("Content-Length") or 0)
        if not 0 <= size <= MAX_BODY:
            self.close_connection = True
            raise ValueError("too large")
        d = json.loads(self.rfile.read(size))
        if not isinstance(d, dict):
            raise ValueError("expected an object")
        return d

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(url.query)
        if url.path == "/" and self._host_ok():
            with open(PAGE, "rb") as f:
                self._send(200, f.read(), "text/html; charset=utf-8", [
                    ("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src "
                     "'unsafe-inline'; img-src blob: data:; connect-src 'self'; base-uri 'none'; "
                     "form-action 'none'; frame-ancestors 'none'"), ("Referrer-Policy", "no-referrer")])
            return
        if not self._allowed():
            return
        if url.path == "/api/state":
            keys = config.load()["keys"]
            self._json({"keys": keys, "version": config.version(keys), "connected": self.server.link.connected})
        elif url.path == "/api/apps":
            self._json(sorted(({"id": i, "name": a[0]} for i, a in actions.apps().items()),
                              key=lambda a: a["name"].lower()))
        elif url.path == "/api/dock":
            self._json(actions.dock())
        elif url.path == "/api/appicon":
            png = actions.app_icon((query.get("id") or [""])[0])
            self._send(200, png, "image/png") if png else self._json({"error": "no icon"}, 404)
        elif url.path == "/api/icon":
            data = config.read_icon((query.get("id") or [""])[0])
            self._send(200, data, "application/octet-stream") if data else self._json({"error": "no icon"}, 404)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if not self._allowed():
            return
        try:
            d = self._body()
            if self.path == "/hook":
                self._hook(d)
            elif self.path == "/status":
                self.server.core.status(d)
                self._send(200)
            elif self.path == "/api/icon":
                self._json({"id": config.add_icon(base64.b64decode(str(d.get("rgba")), validate=True))})
            elif self.path == "/api/keys":
                keys = config.save_keys(d.get("keys"), d.get("version"))
                self.server.link.reload_keys()
                self._json({"keys": keys, "version": config.version(keys)})
            else:
                self._json({"error": "not found"}, 404)
        except ValueError as e:
            self._json({"error": str(e)}, 400)

    def _hook(self, d):
        core = self.server.core
        question = core.event(d, self.headers.get("X-Deck-App") or "")
        if not question:
            self._send(200)
            return
        # Claude Code shows the question on the Mac at the same time. Whoever answers first wins.
        while not question.closed.wait(0.1):
            if self._hung_up():
                core.drop(question)
                return
        self._send(200, cards.as_output(question.answer) if question.answer else b"")
        if question.answer:
            question.delivered.set()

    def _hung_up(self):
        try:
            return bool(select.select([self.connection], [], [], 0)[0]) \
                and not self.connection.recv(1, socket.MSG_PEEK)
        except OSError:
            return True
