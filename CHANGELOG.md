# Changelog

All notable changes to this project are kept here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0]

First stable release. The public API (`RStatusClient` and its methods) is unchanged from 0.x, so existing code
keeps working.

### Added

- `AsyncRStatusClient`, an asyncio client with the same methods, so many servers can be queried at once without
  blocking. Status queries run on the event loop; the Java login probe reuses the blocking code in a worker thread.
- Project-owned exceptions: `RStatusError`, `ResolutionError`, `ConnectionClosedError`, `ProtocolError`.
- A `py.typed` marker (PEP 561), so the type hints reach the people who use the library.
- Protocol numbers through the latest Java Edition release (up to 26.4 / protocol 778), with subversions.
- IPv6 support for Java queries, and a bracketed `[::1]:port` target form.
- A cap on how much a compressed packet may expand, so a malicious packet cannot exhaust memory.

### Changed

- The library logs through `logging.getLogger("rstatus")` instead of printing. It is silent until the application
  configures logging; `debug=True` still shows what it does.
- Internals moved to composition: a pure protocol/parsing core, a transport layer and per-query state, in place of
  the old multiple-inheritance client. The probe's login state no longer leaks between calls.
- `requires-python` is now `>=3.9` (the library uses builtin generics), matching what the code actually needs.

### Fixed

- Bedrock queries no longer fail silently: the handler read `self.debug` from an attribute that did not exist, so
  any debug path raised `AttributeError` and the query returned `None`.
- `get_bedrock_server_data()` no longer mutates the client's stored port as a side effect.
- Resolving an unknown domain reports the domain in the error instead of `None`.
- Length-prefixed reads are bounds-checked, so a truncated or malformed response is reported, not read past.
- Packaging metadata is correct: the real repository URL, a bundled `LICENSE`, and a matching version.
