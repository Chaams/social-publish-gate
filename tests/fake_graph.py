"""A minimal Graph API over real HTTP, on a random port.

The HTTP layer is the part that cannot be proven in process, so it is tested
against a socket: real status codes, real headers, real form encoding.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args) -> None:  # keep the test output clean
        pass

    def do_POST(self) -> None:
        self._handle("POST")

    def do_GET(self) -> None:
        self._handle("GET")

    def _handle(self, method: str) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode("utf-8") if length else ""
        params = {key: values[0] for key, values in parse_qs(body).items()}
        status, payload = self.server.app.handle(method, self.path, params)  # type: ignore[attr-defined]
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header(
            "X-Business-Use-Case-Usage",
            json.dumps({"act_1": [{"type": "instagram", "call_count": 5, "total_cputime": 1, "total_time": 1}]}),
        )
        self.end_headers()
        self.wfile.write(data)


class FakeGraph:
    def __init__(self) -> None:
        self.requests: list[tuple[str, str, dict]] = []
        self.failure: dict | None = None
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.app = self  # type: ignore[attr-defined]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> str:
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_port}"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def fail_next(self, suffix: str, code: int, status: int = 400, message: str = "injected") -> None:
        self.failure = {"suffix": suffix, "code": code, "status": status, "message": message}

    def handle(self, method: str, path: str, params: dict) -> tuple[int, dict]:
        self.requests.append((method, path, params))

        if self.failure and path.endswith(self.failure["suffix"]):
            failure = self.failure
            self.failure = None
            return failure["status"], {
                "error": {"code": failure["code"], "message": failure["message"]}
            }

        if method == "POST" and path.endswith("/media"):
            return 200, {"id": "http_container_1"}
        if method == "GET" and "/http_container_" in path:
            return 200, {"status_code": "FINISHED"}
        if method == "POST" and path.endswith("/media_publish"):
            return 200, {"id": "http_post_1"}
        if method == "POST" and path.endswith("/photos"):
            return 200, {"id": "http_photo_1", "post_id": "http_page_post_1"}
        return 404, {"error": {"code": 100, "message": f"no route for {path}"}}
