# Contributing to rstatus

Thanks for helping improve rstatus. This is a small, typed library, so a few rules keep it tidy.

## Getting set up

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

## Before you open a pull request

- Keep the public API (`RStatusClient`, `AsyncRStatusClient` and their methods) stable, or deprecate with an alias.
- Type everything, including local variables, and give every function and method a reST docstring.
- Run the checks and make them clean:

```bash
ruff check .
mypy
pytest
```

## Tests

Tests are offline. Feed recorded bytes and sample JSON to the pure parsing code (`rstatus.codec`) rather than
hitting a live server. To test a client end to end, run it against the fake Java and Bedrock servers in
`tests/test_integration.py`: they listen on localhost and record what the client sent, such as the handshake.
Add or change a test for whatever you change.

## A note on the login probe

The `bot`/`get_bot_response` feature connects to a server as a player to read its login and security posture. It
is for querying servers you own or are allowed to test. Do not point the test suite or examples at servers you do
not control.
