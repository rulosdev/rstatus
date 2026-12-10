# Changelog

All notable changes to this project are kept here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[semantic versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0]

First stable release. The public API (`RStatusClient` and its methods) keeps its names and signatures from 0.x.
One default changed: the login probe is now opt-in, so code that reads `bot_response` must pass `bot=True`.

### Added

- `AsyncRStatusClient`, an asyncio client with the same methods, so many servers can be queried at once without
  blocking. Status queries run on the event loop; the Java login probe reuses the blocking code in a worker thread.
- Project-owned exceptions: `RStatusError`, `ResolutionError`, `ConnectionClosedError`, `ProtocolError`.
- A `py.typed` marker (PEP 561), so the type hints reach the people who use the library.
- Protocol numbers through the latest Java Edition release (up to 26.4 / protocol 778), with subversions.
- IPv6 support for Java queries, and a bracketed `[::1]:port` target form.
- A cap on how much a compressed packet may expand, so a malicious packet cannot exhaust memory.
- An `rstatus` command-line tool (also `python -m rstatus`), with `--json` output and exit codes for scripts.
- `MOTD.plain`, the MOTD with no colour codes, on both editions.
- `server_host` on both clients: the name announced in the handshake.
- Offline integration tests that run both clients against fake Java and Bedrock servers on localhost.

### Changed

- **The login probe is opt-in.** `get_server_data()` and `get_java_server_data()` default to `bot=False` on both
  clients, so a status query is only a status query: it no longer logs in as a player, which left "not
  whitelisted" lines in server consoles, could trip anti-bot plugins and opened extra connections. Pass `bot=True`
  to get `bot_response` as before.
- The library logs through `logging.getLogger("rstatus")` instead of printing. It is silent until the application
  configures logging; `debug=True` still shows what it does.
- Internals moved to composition: a pure protocol/parsing core, a transport layer and per-query state, in place of
  the old multiple-inheritance client. The probe's login state no longer leaks between calls.
- `requires-python` is now `>=3.9` (the library uses builtin generics), matching what the code actually needs.
- The status handshake announces the newest known protocol, as an up-to-date vanilla client does, instead of 1.8.
  Proxies such as Velocity and BungeeCord echo it back, so they now report the newest version they support rather
  than `47`.
- `ping` is the round trip of a Ping/Pong exchange, the number the in-game server list shows. A server that does
  not answer the Ping falls back to the time the status took, which used to be the only measure.
- A MOTD sent as JSON text components keeps its colours and formatting as legacy `§` codes in `motd.original` and
  `motd.text`, where they used to be dropped.
- The login probe sends the Login Start shape the server's protocol expects on the first try, instead of guessing
  through retries that each opened another connection. It also answers a Cookie Request (1.20.5 and later).
- A domain that has both kinds of address resolves to IPv4 first, as the Java client does.
- Proxy settings are checked when the client is made: an unknown type, or an address without a port, raises
  `ValueError`. With a proxy set, Bedrock queries are skipped, since a UDP ping cannot go through SOCKS.
- `timeout` accepts a float, such as `0.5`, and covers each step of a query: the connection, and each whole
  packet.
- The unused `proxy-async` extra is gone: the async client sends proxied Java queries through the same PySocks code
  in a worker thread.

### Fixed

- Bedrock queries no longer fail silently: the handler read `self.debug` from an attribute that did not exist, so
  any debug path raised `AttributeError` and the query returned `None`.
- `get_bedrock_server_data()` no longer mutates the client's stored port as a side effect.
- Resolving an unknown domain reports the domain in the error instead of `None`.
- Length-prefixed reads are bounds-checked, so a truncated or malformed response is reported, not read past.
- Packaging metadata is correct: the real repository URL, a bundled `LICENSE`, and a matching version.
- The handshake announced the server's IP address instead of its name. Servers behind BungeeCord or Velocity forced
  hosts, hostname-routed hosts and DDoS filters answered with a placeholder or a refusal (`Unknown`,
  `Invalid Server`) instead of their real status.
- SRV records gave only their port: the host they point at was ignored, so the query went to the domain's own
  address, and a domain with only an SRV record did not resolve at all. Bedrock no longer borrows the Java SRV port.
- `encode_varint` looped forever on a negative number. VarInts are now signed 32-bit both ways, as the protocol
  defines them.
- A malformed status reply (a field of the wrong JSON type, text that is not UTF-8, an oversized packet length, a
  VarInt that never ends) raised `AttributeError`, `TypeError` or `UnicodeDecodeError` out of the client instead of
  giving `None`.
- A proxy setting with a missing address or port connected straight to the server, showing the user's own address,
  and the async client ignored the proxy for status queries altogether.
- The login probe's IP-forwarding retry could repeat until the attempt limit instead of retrying once.
- A server that sent its packet a byte at a time held the sync client for as long as it liked, since the timeout
  applied to each read; now one whole packet must arrive within the timeout, on both clients.
- Corrupt compressed data raised `zlib.error` out of the client instead of giving `None`.
- A Bedrock ping to a closed port waited out the whole timeout on the sync client; its UDP socket is now connected,
  so the refusal comes back at once and stray datagrams from other hosts are ignored.
- A server that kept the login going with endless Login Plugin Requests held the login probe forever; the probe now
  has one deadline for the whole login and stops after 32 login packets with no outcome. A "connection throttled"
  kick is retried once, not up to ten times.
- With a SOCKS proxy set, the server's name was still looked up on the local DNS, telling it which server was being
  queried; now the proxy resolves the name. A proxy at an IPv6 address could not be used at all and now works.
- `motd.plain` took an `&` the server wrote as text for a colour code, so `Q&A Server` came out as `Q Server`; now
  only `§` codes go, and `plain` is one line with no MiniMessage tags.
- The CLI printed server text with its control characters, so a MOTD could retitle or clear the terminal; they now
  print as spaces. It also crashed on a terminal that is not UTF-8, such as a redirected Windows console, and now
  prints a stand-in for what it cannot show.
- A status nested thousands of levels deep, or a `translate` key that was not text, could raise `RecursionError`;
  a status nested deeper than 64 levels is now refused as a protocol error.
- A timeout of zero, below zero, NaN or infinity failed late, differently on each client; both now raise
  `ValueError` when the client is made, and the CLI exits 2.
- Targets: `[::1]x:30000` dropped its port, a name with a trailing dot skipped its SRV record, a non-ASCII name was
  announced unencoded, and a string such as `not a host` gave no `ResolutionError`. All four are fixed.
- `debug=True` printed every message twice when the application had already set up logging.
- A Set Compression with a negative threshold turned compression on; it now turns it off, as the game does.
