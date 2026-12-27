"""Local web server for the dashboard: standard library only, 127.0.0.1 only.

Other web pages open in the same browser are the realistic attacker, so every request must carry
the exact Host (stops DNS rebinding) and the random key made at start; the stop request also has to
come from this page's own origin.
"""
from __future__ import annotations

import hmac
import json
import os
import secrets
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from titan.monitor import STOP_MODES, Monitor, request_stop

PAGE = Path(__file__).with_name("page.html")
MAX_BODY = 200


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows this option would let two dashboards share the port; elsewhere it only allows a
    # quick restart.
    allow_reuse_address = os.name != "nt"


def start_server(monitor: Monitor, port: int = 8765, key: str | None = None) -> tuple[ThreadingHTTPServer, str]:
    key = key or secrets.token_urlsafe(24)

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "TITAN", ""
        timeout = 10

        def log_message(self, *args) -> None:
            pass                        # the default log would print the key

        def _origin(self) -> str:
            return f"http://127.0.0.1:{self.server.server_address[1]}"

        def _allowed(self, given: str | None) -> bool:
            if self.headers.get("Host") != self._origin().removeprefix("http://"):
                self._reply(403, b"wrong host")
                return False
            if not hmac.compare_digest((given or "").encode(), key.encode()):
                self._reply(403, b"Open the address printed by python -m titan.dashboard.")
                return False
            return True

        def _reply(self, code: int, body: bytes, ctype: str = "text/plain; charset=utf-8", csp: str = "default-src 'none'") -> None:
            self.send_response(code)
            for k, v in (("Content-Type", ctype), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                         ("Content-Security-Policy", f"{csp}; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"),
                         ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path == "/":
                if self._allowed(parse_qs(url.query).get("key", [None])[0]):
                    nonce = secrets.token_urlsafe(16)
                    self._reply(200, PAGE.read_bytes().replace(b"{{nonce}}", nonce.encode()), "text/html; charset=utf-8",
                                f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'")
            elif url.path == "/api/status":
                if self._allowed(self.headers.get("X-Titan-Key")):
                    self._reply(200, json.dumps(monitor.snapshot).encode(), "application/json")
            else:
                self._reply(404, b"not found")

        def do_POST(self) -> None:
            if urlsplit(self.path).path != "/api/stop":
                self._reply(404, b"not found")
                return
            if not self._allowed(self.headers.get("X-Titan-Key")):
                return
            if self.headers.get("Origin") != self._origin():
                self._reply(403, b"wrong origin")
                return
            try:
                n = int(self.headers.get("Content-Length", ""))
                if not 0 < n <= MAX_BODY:
                    raise ValueError
                mode = json.loads(self.rfile.read(n))["mode"]
                if mode not in STOP_MODES:
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                self._reply(400, b"bad request")
                return
            try:
                request_stop(monitor.titan_dir, mode, datetime.now(timezone.utc))
            except OSError:
                self._reply(500, b"The stop request could not be written. Stop TITAN in MetaTrader instead.")
                return
            self._reply(202, b"requested")

    server = _Server(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, name="titan-dashboard", daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/?key={key}"
