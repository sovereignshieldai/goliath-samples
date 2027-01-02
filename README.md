# Caller

A test sample for the Goliath agent platform, with no support. It calls one other agent, the sample on
the branch `callee`, through the platform.

Each `POST /invoke` makes two calls, one after the other, and reports what came of each:

| Call | Data label | Text |
|---|---|---|
| 1 | `PUBLIC` | a fixed sentence |
| 2 | `IN_CONFIDENCE` | a fixed sentence with a made-up `example.com` address |

A call's line in the report is one of these:

| Line | Meaning |
|---|---|
| `answered, text returned as sent, address seen by the callee` (or `not seen`) | The callee answered, and the text came back unchanged. |
| `answered, text changed, ...` | The callee answered with something else. |
| `refused <code>` | The platform refused the call, for the reason the code names. |
| `failed ...` | Anything else. |

Nothing in a request, a file or a setting changes what is sent or which agent is called. The report
never holds the texts. `GET /healthz` and `GET /readyz` answer 200.

It uses the Python standard library alone. Run its tests with `python -m unittest discover -s tests`.

Licensed under the Apache License 2.0.
