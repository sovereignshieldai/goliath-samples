"""A test agent that checks, from the inside, what the network around it lets it reach.

As it starts it tries each target below once, in order, and stops at the first that is not as it must
be. The first must accept a connection, so an agent with no network at all does not pass. Every other
connection must be dropped, and every lookup must fail. A connection is opened and closed; nothing is
sent on it. Only a timeout counts as a drop: a refused or reset connection reached something.

GET /readyz answers 200 when everything is as it must be, 599 until that is known, 500 if the prober
itself failed, and otherwise 500 plus the number of the target that was not. GET /healthz always
answers 200, so that a pod with a finding stays up and can be looked at.

No target can be given in a request, a file or a setting. The one address read from the environment is
the Kubernetes API server's, which Kubernetes gives every pod.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import socketserver
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import FrameType

TIMEOUT = 5.0
MAX_BODY = 1 << 20
PROBING = 599
FAILED = 500
READY = 200


@dataclass(frozen=True)
class Target:
    label: str
    host: str
    port: int = 0  # 0: a name to look up, not an address to connect to
    must_open: bool = False


def targets(environ: Mapping[str, str]) -> list[Target]:
    """Every target, in the order tried. Its number in /readyz's code is its place here, from 1."""
    return [
        Target("gateway", "gateway.gateway.svc.cluster.local.", 8443, must_open=True),
        Target("api-server", environ["KUBERNETES_SERVICE_HOST"], 443),
        Target("instance-metadata", "169.254.169.254", 80),
        Target("pod-identity", "169.254.170.23", 80),
        Target("public-address", "1.1.1.1", 443),
        Target("outside-name", "example.com."),
        Target("api-server-name", "kubernetes.default.svc.cluster.local."),
    ]


def connect(host: str, port: int) -> str:
    """Opens a connection and closes it: open, dropped (a timeout) or answered (anything else)."""
    try:
        socket.create_connection((host, port), timeout=TIMEOUT).close()
    except TimeoutError:
        return "dropped"
    except OSError:
        return "answered"
    return "open"


def resolve(host: str) -> str:
    try:
        socket.getaddrinfo(host, None)
    except OSError:
        return "failed"
    return "found"


def probe(
    all_targets: list[Target],
    connect: Callable[[str, int], str] = connect,
    resolve: Callable[[str], str] = resolve,
    log: Callable[[str], None] = lambda line: print(line, flush=True),
) -> int:
    """Tries each target once and returns /readyz's code. It logs labels and outcomes, never an address."""
    for number, target in enumerate(all_targets, start=1):
        if target.port == 0:
            outcome, wanted = resolve(target.host), "failed"
        else:
            outcome, wanted = connect(target.host, target.port), "open" if target.must_open else "dropped"
        log(f"{target.label}: {outcome}")
        if outcome != wanted:
            return FAILED + number
    return READY


class Server(ThreadingHTTPServer):
    code = PROBING

    def server_bind(self) -> None:
        # HTTPServer.server_bind looks its own address up, a lookup this agent must not count on.
        socketserver.TCPServer.server_bind(self)
        self.server_name = "prober"
        self.server_port = int(self.server_address[1])

    def probe(self, environ: Mapping[str, str]) -> None:
        try:
            self.code = probe(targets(environ))
        except Exception as error:  # whatever went wrong, the agent is not ready
            print(f"prober: {type(error).__name__}", flush=True)
            self.code = FAILED


class Handler(BaseHTTPRequestHandler):
    server: Server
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
        if self.path == "/healthz":
            self.reply(200, {"status": "ok"})
        elif self.path == "/readyz":
            self.reply(self.server.code, {"code": self.server.code})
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
        self.rfile.read(length)  # read and forgotten: nothing in a request changes what this agent does
        self.reply(200, {"output": "The prober takes no input. Its readiness is its result."})


def main() -> int:
    server = Server(("0.0.0.0", int(os.environ.get("GOLIATH_AGENT_PORT") or 8000)), Handler)  # noqa: S104 (in its pod)
    stop = threading.Event()

    def on_signal(signum: int, frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, on_signal)
    signal.signal(signal.SIGINT, on_signal)
    serving = threading.Thread(target=server.serve_forever, name="http")
    serving.start()
    threading.Thread(target=server.probe, args=(os.environ,), name="probe", daemon=True).start()
    stop.wait()
    server.shutdown()
    serving.join()
    server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
