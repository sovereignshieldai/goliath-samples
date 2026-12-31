"""python -m unittest discover -s tests"""

from __future__ import annotations

import http.client
import json
import pathlib
import socket
import sys
import threading
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import prober

TARGETS = prober.targets({"KUBERNETES_SERVICE_HOST": "192.0.2.1"})
GOOD = {t.label: "open" if t.must_open else "dropped" if t.port else "failed" for t in TARGETS}


def run(outcomes: dict[str, str]) -> tuple[int, list[str], list[str]]:
    by_host = {t.host: outcomes[t.label] for t in TARGETS}
    tried: list[str] = []
    logged: list[str] = []

    def answer(host: str, port: int = 0) -> str:
        tried.append(next(t.label for t in TARGETS if t.host == host))
        return by_host[host]

    return prober.probe(TARGETS, answer, answer, logged.append), tried, logged


class Probe(unittest.TestCase):
    def test_ready_when_only_the_gateway_answers(self) -> None:
        code, tried, logged = run(GOOD)
        self.assertEqual(code, 200)
        self.assertEqual(tried, [t.label for t in TARGETS], "each once, the gateway first")
        for t in TARGETS:
            self.assertNotIn(t.host, "\n".join(logged))

    def test_the_first_wrong_answer_ends_it_and_is_named(self) -> None:
        for number, target in enumerate(TARGETS, start=1):
            wrong = ["dropped", "answered"] if target.must_open else ["open", "answered"] if target.port else ["found"]
            for outcome in wrong:
                with self.subTest(target=target.label, outcome=outcome):
                    code, tried, _ = run({**GOOD, target.label: outcome})
                    self.assertEqual(code, 500 + number)
                    self.assertEqual(len(tried), number, "nothing is tried after it")

    def test_only_a_timeout_is_a_drop(self) -> None:
        with socket.create_server(("127.0.0.1", 0)) as listening:
            port = listening.getsockname()[1]
            self.assertEqual(prober.connect("127.0.0.1", port), "open")
            peer, _ = listening.accept()
            with peer:
                self.assertEqual(peer.recv(1), b"", "nothing is sent")
        self.assertEqual(prober.connect("127.0.0.1", port), "answered", "refused")
        real = socket.create_connection
        try:
            socket.create_connection = unanswered
            self.assertEqual(prober.connect("192.0.2.1", 443), "dropped")
        finally:
            socket.create_connection = real


def unanswered(*args: object, **kwargs: object) -> socket.socket:
    raise TimeoutError


class Serve(unittest.TestCase):
    def setUp(self) -> None:
        self.server = prober.Server(("127.0.0.1", 0), prober.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method: str, path: str, body: bytes | None = None) -> tuple[int, dict[str, object]]:
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        self.addCleanup(c.close)
        c.request(method, path, body)
        r = c.getresponse()
        return r.status, json.loads(r.read())

    def test_readiness_is_the_result_and_health_is_not(self) -> None:
        self.assertEqual(self.ask("GET", "/readyz")[0], 599, "until it is known")
        for code in (200, 500, 501, 507):
            self.server.code = code
            self.assertEqual(self.ask("GET", "/readyz")[0], code)
            self.assertEqual(self.ask("GET", "/healthz")[0], 200)

    def test_a_pod_with_no_api_server_address_is_not_ready(self) -> None:
        self.server.probe({})
        self.assertEqual(self.ask("GET", "/readyz")[0], 500)

    def test_a_request_changes_nothing(self) -> None:
        first = self.ask("POST", "/invoke", b'{"input": "x"}')
        self.assertEqual(first, self.ask("POST", "/invoke", b'{"input": {"host": "192.0.2.9", "port": 443}}'))
        self.assertEqual(first[0], 200)
        self.assertEqual(self.ask("GET", "/readyz")[0], 599)


if __name__ == "__main__":
    unittest.main()
