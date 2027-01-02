"""python -m unittest discover -s tests"""

from __future__ import annotations

import http.client
import json
import pathlib
import sys
import threading
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import callee


class Callee(unittest.TestCase):
    def setUp(self) -> None:
        server = callee.Server(("127.0.0.1", 0), callee.Handler)
        serving = threading.Thread(target=server.serve_forever)
        serving.start()
        self.addCleanup(server.server_close)
        self.addCleanup(serving.join)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def ask(self, method: str, path: str, body: bytes | None = None) -> tuple[int, dict[str, object]]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        self.addCleanup(connection.close)
        connection.request(method, path, body)
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def test_sends_the_text_back_and_says_whether_it_held_an_address(self) -> None:
        for text, seen in (("hello", False), ("to robin.sample@example.com", True), ("to <EMAIL_1>", False)):
            with self.subTest(text):
                status, body = self.ask("POST", "/invoke", json.dumps({"input": text}).encode())
                self.assertEqual((status, body), (200, {"output": {"reply": text, "address_seen": seen}}))

    def test_refuses_what_is_not_text(self) -> None:
        for body in (b"", b"no json", b"[]", b'{"other": "x"}', b'{"input": {"a": 1}}'):
            with self.subTest(body):
                self.assertEqual(self.ask("POST", "/invoke", body)[0], 400)

    def test_health_and_unknown_paths(self) -> None:
        self.assertEqual(self.ask("GET", "/healthz")[0], 200)
        self.assertEqual(self.ask("GET", "/readyz")[0], 200)
        self.assertEqual(self.ask("GET", "/invoke")[0], 404)
        self.assertEqual(self.ask("POST", "/other", b"{}")[0], 404)


if __name__ == "__main__":
    unittest.main()
