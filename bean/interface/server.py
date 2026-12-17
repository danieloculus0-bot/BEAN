"""HTTP transport for BEAN Core Interface v1 (stdlib only).

    python -m bean.interface serve --home ~/.bean_core [--host 127.0.0.1] [--port 8765]

POST /v1/ask, /v1/tell, /v1/know with a JSON body; GET /v1/health; GET /v1/decisions/<id>.
Every request except health needs ``Authorization: Bearer <token>`` for a registered application; the
token identifies the app (``python -m bean.interface register-app <name>``). Binds to loopback by default.
One server process owns the Core; other processes use this API (or share the Core files, which are
locked and reloaded on change).
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer

from .core import INTERFACE, InterfaceError

MAX_BODY = 256 * 1024


def make_handler(core):
    class Handler(BaseHTTPRequestHandler):
        server_version = "BEANCore/1"

        def log_message(self, fmt, *args):  # keep request bodies out of logs
            pass

        def _send(self, status, payload):
            body = json.dumps(payload, sort_keys=True, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _app(self):
            auth = self.headers.get("Authorization", "")
            token = auth[7:] if auth.startswith("Bearer ") else ""
            return core.app_for_token(token)

        def _error(self, status, code, message):
            self._send(status, {"interface": INTERFACE, "error": {"code": code, "message": message}})

        def do_GET(self):
            if self.path == "/v1/health":
                return self._send(200, core.health())
            app = self._app()
            if not app:
                return self._error(401, "unauthorized_app", "missing or unknown bearer token")
            if self.path.startswith("/v1/decisions/"):
                try:
                    return self._send(200, core.know(app, decision_id=self.path.rsplit("/", 1)[1]))
                except InterfaceError as exc:
                    return self._error(404 if exc.code == "unknown_decision" else 400, exc.code, str(exc))
            return self._error(404, "not_found", "unknown path")

        def do_POST(self):
            app = self._app()
            if not app:
                return self._error(401, "unauthorized_app", "missing or unknown bearer token")
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._error(413, "too_large", "request body exceeds 256 KiB")
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise InterfaceError("invalid_body", "body must be a JSON object")
                body.pop("app", None)                       # the token, not the body, says who is calling
                if self.path == "/v1/ask":
                    return self._send(200, core.ask(app, **body))
                if self.path == "/v1/tell":
                    return self._send(200, core.tell(app, **body))
                if self.path == "/v1/know":
                    return self._send(200, core.know(app, **body))
                return self._error(404, "not_found", "unknown path")
            except InterfaceError as exc:
                return self._error(404 if exc.code == "unknown_decision" else 400, exc.code, str(exc))
            except (TypeError, json.JSONDecodeError) as exc:
                return self._error(400, "invalid_body", str(exc)[:300])

    return Handler


def serve(core, host="127.0.0.1", port=8765):
    """One request at a time, on the thread that serves: BEAN Core's SQLite connections are per-thread, and
    decisions are serialized anyway. ``serve_forever`` must run on the thread that created ``core``."""
    return HTTPServer((host, port), make_handler(core))
