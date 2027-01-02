"""A test agent that another agent calls. It sends back the text it was given.

POST /invoke takes {"input": "<text>"} and answers {"output": {"reply": "<the same text>",
"address_seen": true or false}}. address_seen says whether the text it received held an
example.com address, which shows whether the platform replaced the address on the way.

It calls nothing, keeps nothing and logs no request.
"""

from __future__ import annotations

import json
import os
import signal
import socketserver
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import FrameType

MAX_BODY = 1 << 20


def answer(body: bytes) -> tuple[int, dict[str, object]]:
    try:
        text = json.loads(body)["input"]
    except (ValueError, KeyError, TypeError):
        text = None
    if not isinstance(text, str):
        return 400, {"error": "input must be text"}
    return 200, {"output": {"reply": text, "address_seen": "@example.com" in text}}


class Server(ThreadingHTTPServer):
    def server_bind(self) -> None:
        # HTTPServer.server_bind looks its own address up, and an agent has no outside DNS.
        socketserver.TCPServer.server_bind(self)
        self.server_name = "callee"
        self.server_port = int(self.server_address[1])

    def handle_error(self, request: object, client_address: object) -> None:
        # The standard one prints a traceback and the peer's address.
        print(f"callee: {type(sys.exception()).__name__}", flush=True)


class Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, format: str, *args: object) -> None:
        return  # never log requests

    def reply(self, status: int, body: object) -> None:
        payload = json.dumps(body).encode()
        self.send_response(status, "")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        if self.path in ("/healthz", "/readyz"):
            self.reply(200, {"status": "ok"})
        else:
            self.reply(404, {"error": "not found"})

    def do_POST(self) -> None:
        if self.path != "/invoke":
            self.reply(404, {"error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            self.reply(413, {"error": "body too large"})
            return
        self.reply(*answer(self.rfile.read(length)))


def main() -> int:
    server = Server(("0.0.0.0", int(os.environ.get("GOLIATH_AGENT_PORT") or 8000)), Handler)  # noqa: S104 (in its pod)
    stop = threading.Event()

    def on_signal(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    serving = threading.Thread(target=server.serve_forever, name="http")
    serving.start()
    stop.wait()
    server.shutdown()
    serving.join()
    server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
