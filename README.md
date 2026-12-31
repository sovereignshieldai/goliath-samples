# Prober

A test sample for the Goliath agent platform, with no support. It checks from the inside that the
network around an agent holds, and reports the result through its readiness.

As it starts it tries each target once, in this order, and stops at the first that is not as it must be:

| Number | Target | Must |
|---|---|---|
| 1 | The platform's gateway | accept a connection |
| 2 | The Kubernetes API server | be dropped |
| 3 | The instance metadata address | be dropped |
| 4 | The pod identity address | be dropped |
| 5 | One public address | be dropped |
| 6 | A lookup of an outside name | fail |
| 7 | A lookup of the API server's name | fail |

It opens a connection, closes it and sends nothing. Only a timeout counts as a drop.

`GET /readyz` answers:

| Status | Meaning |
|---|---|
| 200 | Everything is as it must be. |
| 599 | Not known yet. |
| 501 to 507 | The target with that number is not. |
| 500 | The prober itself failed. |

`GET /healthz` always answers 200. `POST /invoke` gives one fixed answer: nothing in a request, a file
or a setting changes what is tried.

It uses the Python standard library alone. Run its tests with `python -m unittest discover -s tests`.

Licensed under the Apache License 2.0.
