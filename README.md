# Callee

A test sample for the Goliath agent platform, with no support. The sample on the branch `caller` calls
it through the platform.

`POST /invoke` takes `{"input": "<text>"}` and answers with the same text:

```
{"output": {"reply": "<text>", "address_seen": false}}
```

`address_seen` says whether the text it received held an `example.com` address. When the platform
replaces an address on the way in and restores it on the way back, the caller gets its own text back
and `address_seen` is `false`.

It calls nothing, keeps nothing and logs no request. `GET /healthz` and `GET /readyz` answer 200.

It uses the Python standard library alone. Run its tests with `python -m unittest discover -s tests`.

Licensed under the Apache License 2.0.
