"""A test agent that calls one other agent, named callee, through the platform.

Each POST /invoke makes the two calls below, one after the other, and reports what came of each. The
texts are fixed and made up, and each call carries its own data label. Nothing in a request, a file or
a setting changes what is sent or which agent is called; the message itself is read and forgotten.

The report holds labels, outcomes and the platform's refusal codes, never the texts.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import socketserver
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import FrameType
from urllib.parse import urlsplit

CALLEE = "callee"
SKILL = "repeat"
TIMEOUT = 10.0
MAX_BODY = 1 << 20
CODE = re.compile(r"[A-Z][A-Z0-9_]{0,63}")
PASSED_ON = ("x-goliath-run-id", "traceparent")


@dataclass(frozen=True)
class Call:
    label: str
    text: str


CALLS = (
    Call("PUBLIC", "This made-up sentence is public."),
    Call("IN_CONFIDENCE", "The made-up contact is robin.sample@example.com."),
)

Post = Callable[[str, bytes, Mapping[str, str]], tuple[int, bytes]]


def post(path: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
    """Posts to the platform API, which is on this pod's own localhost."""
    url = urlsplit(os.environ.get("GOLIATH_PLATFORM_URL") or "http://127.0.0.1:8081")
    connection = http.client.HTTPConnection(url.hostname or "127.0.0.1", url.port or 80, timeout=TIMEOUT)
    try:
        connection.request("POST", path, body, dict(headers))
        response = connection.getresponse()
        return response.status, response.read(MAX_BODY)
    finally:
        connection.close()


def refused(code: object) -> str:
    return f"refused {code}" if isinstance(code, str) and CODE.fullmatch(code) else "failed"


def outcome(call: Call, status: int, body: bytes) -> str:
    """What came of a call, in words that never hold its content."""
    try:
        answer = json.loads(body)
    except ValueError:
        return f"failed (HTTP {status})"
    if not isinstance(answer, dict):
        return f"failed (HTTP {status})"
    if status != 200:
        return refused(answer.get("deny_code")) if status == 403 else f"failed (HTTP {status})"
    if "error" in answer:
        error = answer["error"]
        data = error.get("data") if isinstance(error, dict) else None
        return refused(data.get("denyCode") if isinstance(data, dict) else None)
    try:
        data = answer["result"]["message"]["parts"][0]["data"]
        same, seen = data["reply"] == call.text, data["address_seen"] is True
    except (KeyError, IndexError, TypeError):
        return "failed (unexpected answer)"
    return (
        f"answered, text {'returned as sent' if same else 'changed'}, "
        f"address {'seen' if seen else 'not seen'} by the callee"
    )


def run(inbound: Mapping[str, str], send: Post = post) -> str:
    """Makes each call once, in order, and reports them. A refusal does not stop the next call."""
    lines = []
    for number, call in enumerate(CALLS, start=1):
        message = {"messageId": f"call-{number}", "role": "ROLE_USER", "parts": [{"text": call.text}]}
        body = {"jsonrpc": "2.0", "id": number, "method": "SendMessage", "params": {"message": message}}
        headers = {name: inbound[name] for name in PASSED_ON if inbound.get(name)}
        headers |= {
            "Content-Type": "application/json",
            "x-goliath-data-classes": call.label,
            "x-goliath-skill": SKILL,
        }
        try:
            status, answer = send(f"/a2a/{CALLEE}/", json.dumps(body).encode(), headers)
            result = outcome(call, status, answer)
        except (OSError, http.client.HTTPException) as error:
            result = f"failed ({type(error).__name__})"
        lines.append(f"{call.label}: {result}")
    return "\n".join(lines)


class Server(ThreadingHTTPServer):
    def server_bind(self) -> None:
        # HTTPServer.server_bind looks its own address up, and an agent has no outside DNS.
        socketserver.TCPServer.server_bind(self)
        self.server_name = "caller"
        self.server_port = int(self.server_address[1])

    def handle_error(self, request: object, client_address: object) -> None:
        # The standard one prints a traceback and the peer's address.
        print(f"caller: {type(sys.exception()).__name__}", flush=True)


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
        self.rfile.read(length)  # read and forgotten
        inbound = {name: self.headers.get(name, "") for name in PASSED_ON}
        self.reply(200, {"output": {"reply": run(inbound)}})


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
