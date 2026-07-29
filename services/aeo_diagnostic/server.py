#!/usr/bin/env python3
"""Loopback-only HTTP wrapper for the AEO Expert deterministic scanner."""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict, deque
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from aeo_diagnostic import DiagnosticError, SUCCESS_LIMIT, SUCCESS_WINDOW_SECONDS, audit_local_repository, scan_public_page


REPO_ROOT = Path(__file__).resolve().parents[2]
SUCCESSFUL_SCANS: dict[str, deque[float]] = defaultdict(deque)


def _allowed_scan(client_ip: str) -> bool:
    now = time.time()
    history = SUCCESSFUL_SCANS[client_ip]
    while history and history[0] < now - SUCCESS_WINDOW_SECONDS:
        history.popleft()
    return len(history) < SUCCESS_LIMIT


def _record_scan(client_ip: str) -> None:
    SUCCESSFUL_SCANS[client_ip].append(time.time())


class DiagnosticHandler(BaseHTTPRequestHandler):
    server_version = "AEOExpertLocal/0.1"

    def log_message(self, format: str, *args: object) -> None:
        # Avoid recording customer URL/query strings in the local HTTP log.
        print(f"{self.address_string()} - {format % args}")

    def _json(self, status: HTTPStatus, payload: dict) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(encoded)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/health":
            self._json(HTTPStatus.OK, {"status": "ok", "scope": "local loopback only", "persistence": "none"})
            return
        if path == "/api/baseline":
            self._json(HTTPStatus.OK, audit_local_repository(REPO_ROOT))
            return
        self._json(HTTPStatus.NOT_FOUND, {"error": "Route not found."})

    def do_POST(self) -> None:
        if urlparse(self.path).path != "/api/skim/preview":
            self._json(HTTPStatus.NOT_FOUND, {"error": "Route not found."})
            return
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
            if content_length > 10_000:
                raise DiagnosticError("The Quick Skim request is too large.")
            payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            if not isinstance(payload, dict):
                raise DiagnosticError("Send a JSON object with url and target_queries.")
            client_ip = self.client_address[0]
            if not _allowed_scan(client_ip):
                self._json(HTTPStatus.TOO_MANY_REQUESTS, {"error": "Three successful Quick Skims are allowed per IP address each 24 hours."})
                return
            result = scan_public_page(str(payload.get("url", "")), str(payload.get("target_queries", "")))
            _record_scan(client_ip)
            self._json(HTTPStatus.OK, result)
        except (DiagnosticError, json.JSONDecodeError) as error:
            self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})


def main() -> None:
    host = "127.0.0.1"
    port = 8000
    if len(sys.argv) == 2:
        port = int(sys.argv[1])
    server = ThreadingHTTPServer((host, port), DiagnosticHandler)
    print(f"AEO Expert diagnostic service listening at http://{host}:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
