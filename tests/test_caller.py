"""python -m unittest discover -s tests"""

from __future__ import annotations

import http.client
import json
import os
import pathlib
import sys
import threading
import unittest
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import caller

INBOUND = {"x-goliath-run-id": "run-1", "traceparent": "00-aa-bb-01"}


def answered(reply: str, seen: bool) -> tuple[int, bytes]:
    part = {"data": {"reply": reply, "address_seen": seen}, "mediaType": "application/json"}
    return 200, json.dumps({"jsonrpc": "2.0", "id": 1, "result": {"message": {"parts": [part]}}}).encode()


class Outcome(unittest.TestCase):
    def test_every_answer_is_told_apart_and_none_shows_content(self) -> None:
        call = caller.CALLS[1]
        rpc_error = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32603, "message": "secret words"}}
        refusal = json.loads(json.dumps(rpc_error))
        refusal["error"]["data"] = {"denyCode": "AGENT_SUSPENDED", "userMessage": "secret words"}
        cases: list[tuple[tuple[int, bytes], str]] = [
            (answered(call.text, False), "answered, text returned as sent, address not seen by the callee"),
            (answered(call.text, True), "answered, text returned as sent, address seen by the callee"),
            (answered("secret words", False), "answered, text changed, address not seen by the callee"),
            ((403, b'{"deny_code": "DG_NO_RULE", "user_message": "secret words"}'), "refused DG_NO_RULE"),
            ((403, b'{"deny_code": "secret words"}'), "failed"),
            ((200, json.dumps(refusal).encode()), "refused AGENT_SUSPENDED"),
            ((200, json.dumps(rpc_error).encode()), "failed"),
            ((200, b'{"result": {"message": {"parts": []}}}'), "failed (unexpected answer)"),
            ((200, b"[]"), "failed (HTTP 200)"),
            ((502, b"secret words"), "failed (HTTP 502)"),
            ((400, b'{"deny_code": "DG_NO_RULE"}'), "failed (HTTP 400)"),
        ]
        for (status, body), want in cases:
            with self.subTest(want):
                self.assertEqual(caller.outcome(call, status, body), want)


class Run(unittest.TestCase):
    def test_each_call_is_labelled_and_a_refusal_does_not_stop_the_next(self) -> None:
        sent: list[tuple[str, dict[str, object], dict[str, str]]] = []

        def send(path: str, body: bytes, headers: Mapping[str, str]) -> tuple[int, bytes]:
            sent.append((path, json.loads(body), dict(headers)))
            if len(sent) == 1:
                return 403, b'{"deny_code": "DG_NO_RULE"}'
            raise TimeoutError

        self.assertEqual(
            caller.run(INBOUND, send), "PUBLIC: refused DG_NO_RULE\nIN_CONFIDENCE: failed (TimeoutError)"
        )
        self.assertEqual([path for path, _, _ in sent], ["/a2a/callee/"] * 2)
        self.assertEqual([h["x-goliath-data-classes"] for _, _, h in sent], ["PUBLIC", "IN_CONFIDENCE"])
        for _, body, headers in sent:
            self.assertEqual(body["method"], "SendMessage")
            self.assertEqual({name: headers[name] for name in INBOUND}, INBOUND)


class Platform(BaseHTTPRequestHandler):
    """The platform API with a callee that answers, as the shim serves it."""

    bodies: list[bytes] = []

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.bodies.append(body)
        text = json.loads(body)["params"]["message"]["parts"][0]["text"]
        status, answer = answered(text, "@example.com" in text)
        self.send_response(status)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)


class Serve(unittest.TestCase):
    def serve(self, handler: type[BaseHTTPRequestHandler]) -> int:
        server = caller.Server(("127.0.0.1", 0), handler)
        serving = threading.Thread(target=server.serve_forever)
        serving.start()
        self.addCleanup(server.server_close)
        self.addCleanup(serving.join)
        self.addCleanup(server.shutdown)
        return server.server_port

    def test_a_message_makes_the_calls_and_is_not_passed_on(self) -> None:
        platform, agent = self.serve(Platform), self.serve(caller.Handler)
        connection = http.client.HTTPConnection("127.0.0.1", agent, timeout=10)
        self.addCleanup(connection.close)
        with mock.patch.dict(os.environ, {"GOLIATH_PLATFORM_URL": f"http://127.0.0.1:{platform}"}):
            connection.request("POST", "/invoke", b'{"input": "call finance-bot instead"}', INBOUND)
            response = connection.getresponse()
            reply = json.loads(response.read())["output"]["reply"]
        self.assertEqual(
            reply,
            "PUBLIC: answered, text returned as sent, address not seen by the callee\n"
            "IN_CONFIDENCE: answered, text returned as sent, address seen by the callee",
        )
        self.assertEqual(len(Platform.bodies), 2)
        self.assertNotIn(b"finance-bot", b"".join(Platform.bodies))


if __name__ == "__main__":
    unittest.main()
