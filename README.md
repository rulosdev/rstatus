# RStatus

**RStatus** is a typed Python library for querying Minecraft server data, for both **Java** and **Bedrock**
servers. It gives you a small, unified API to read a server's status: MOTD, player counts, version and protocol,
favicon, mod info and ping. It talks to servers the way the vanilla client does, supports SOCKS proxies, and ships
a synchronous client, an `asyncio` client for querying many servers at once, and an `rstatus` command-line tool.

## Features

- **Java and Bedrock** behind one API, with a Java-first fallback.
- **Synchronous and async clients** with the same methods (`RStatusClient`, `AsyncRStatusClient`).
- **Answers like the game sees them.** The handshake names the server as you typed it (or as its SRV record says),
  so servers behind BungeeCord or Velocity forced hosts, hostname-routed hosts and DDoS filters answer with the real
  server instead of a placeholder. SRV records are followed to their host and port, and IPv4 is preferred, as the
  Java client does.
- **Real ping**, measured with a Ping/Pong exchange, which is what the in-game server list shows.
- **MOTD with its colours**: JSON text components become legacy `§` codes, and a plain version has no codes at all.
- **SOCKS4/5 proxy support** for Java queries on both clients, and never a silent direct connection.
- **Up-to-date protocol table**, through the latest Java Edition release.
- **Hardened against bad replies**: malformed or hostile responses give `None`, never an exception from deep inside.
- **Fully typed** and shipped with a `py.typed` marker, so your editor and type checker see the types.
- **Login probe** (Java only, off unless you ask for it): reads what a server's login step reveals about its
  security posture (premium mode, whitelist, BungeeCord IP forwarding, and so on).

## Installation

```bash
pip install rstatus
```

> RStatus depends on [PySocks](https://pypi.org/project/PySocks/) and
> [dnspython](https://pypi.org/project/dnspython/); both install automatically.

## Usage

```python
from rstatus import RStatusClient

# Create a client for the target server (domain or IP, with an optional :port)
client = RStatusClient("example.com")

# Get the server status (tries Java first, falls back to Bedrock)
server_data = client.get_server_data()

if server_data is not None:
    print(server_data.motd.plain)
    print(server_data.version.text, server_data.version.protocol)
    print(server_data.players.online, "/", server_data.players.max)
    print(server_data.ping, "ms")
else:
    print("Failed to retrieve server data.")
```

### Querying a specific server type

```python
# Java
java_data = client.get_java_server_data()

# Bedrock (with no port, or :25565, the default Bedrock port 19132 is used)
bedrock_data = client.get_bedrock_server_data()
```

### Async

```python
import asyncio
from rstatus import AsyncRStatusClient


async def main() -> None:
    client = AsyncRStatusClient("example.com")
    data = await client.get_server_data()
    print(data)


asyncio.run(main())
```

Querying many servers at once:

```python
import asyncio
from rstatus import AsyncRStatusClient

async def status(target: str):
    return await AsyncRStatusClient(target).get_server_data()

async def main() -> None:
    targets = ["a.example.com", "b.example.com", "c.example.com"]
    results = await asyncio.gather(*(status(t) for t in targets))
    print(results)

asyncio.run(main())
```

### Command line

Installing the package adds an `rstatus` command (also `python -m rstatus`):

```bash
rstatus play.example.com
```

```text
play.example.com (Java)
  Address  203.0.113.10:25565
  MOTD     Example Network
           Season 3 is live!
  Version  Velocity 3.4.0 (26.4, protocol 778)
  Players  1234 / 5000
  Ping     42 ms
```

`--json` prints everything the server answered, `-e java` or `-e bedrock` picks one edition, `-t` sets the timeout,
and `--proxy socks5://HOST:PORT` sends Java queries through a proxy. The exit code is `0` when the server answered,
`1` when it did not, and `2` when the target or an option is wrong, so it slots into scripts and monitoring.

### What the fields hold

- **`motd.original`**: the MOTD with its colours and formatting as legacy `§` codes, line breaks kept.
- **`motd.text`**: the same on one line, with MiniMessage tags turned into `&` codes.
- **`motd.plain`**: the MOTD as plain text on one line, with no `§` codes or tags; an `&` the server wrote as text,
  as in `Q&A`, stays.
- **`version.protocol`** and **`version.version_name`**: the protocol the server will speak with an up-to-date
  client, and its version name when it is a known release. Proxies such as Velocity report the newest version they
  support.
- **`ping`**: the round trip of a Ping/Pong exchange in milliseconds, as the in-game server list shows it; for a
  server that does not answer the Ping, the time the status itself took.

### How targets are resolved

A Java target is resolved the way the vanilla client resolves it: a domain with no port follows its
`_minecraft._tcp` SRV record to the host and port it names, and that host name is announced in the handshake.
Proxies use that name to pick the server that answers, so querying by name gives the same answer players see. The
resolved values are on the client as `server_host`, `server_address` and `server_port`. A Bedrock target ignores
SRV records and uses port 19132 unless you give another. A name with a trailing dot is read without it, and a
non-ASCII name is sent as punycode (`bücher.de` becomes `xn--bcher-kva.de`), as the game does.

### Proxies

```python
client = RStatusClient("example.com", proxy_type="socks5", proxy_address="127.0.0.1", proxy_port=1080)
```

Java queries, status and login probe alike, go through the proxy on both clients. A proxy setting that is unknown
or incomplete raises `ValueError` when you make the client, rather than quietly connecting straight to the server.
Nothing is looked up on your own DNS either: the proxy resolves the name, IPv4 or IPv6 proxies alike. That also means
SRV records are not followed through a proxy, so give the port when the server is not on 25565.
A Bedrock ping is UDP and cannot go through a SOCKS proxy, so with a proxy set `get_bedrock_server_data()` returns
`None` instead of sending it from your own address.

### The login probe (`bot`)

`get_bot_response()`, and `get_*_server_data(bot=True)`, connect to a Java server as a player and report what its
login step says — for example whether it is in premium (online) mode, whitelisted, or vulnerable to BungeeCord IP
forwarding. This is an **intrusive** query: it opens a login connection, not just a status ping, so the server logs
a player joining and being turned away. It is off unless you ask for it, and `bot_response` stays empty until you
do. Use it on servers you own or are allowed to test.

```python
client = RStatusClient("example.com")
data = client.get_java_server_data(bot=True)

if data is not None:
    print(data.bot_response)

print(client.get_bot_response())            # reads the version from status first
print(client.get_bot_response(version="1.21.4"))
```

### Logging

RStatus logs through `logging.getLogger("rstatus")` and is silent until your application configures logging. Pass
`debug=True` to the client to see what it does:

```python
client = RStatusClient("example.com", debug=True)
```

## API reference

### `RStatusClient` / `AsyncRStatusClient`

Same constructor and methods; the async methods are awaitable.

```python
RStatusClient(
    target: str,
    timeout: float = 5,                 # seconds, for each step of a query
    bungeehack: bool = False,
    proxy_type: Optional[str] = None,     # "socks4" or "socks5"
    proxy_address: Optional[str] = None,
    proxy_port: Optional[int] = None,
    debug: bool = False,
)
```

- **`get_server_data(bot: bool = False)`** — the status, trying Java then Bedrock; `None` when both fail.
  `bot=True` adds the login probe's result as `bot_response`.
- **`get_java_server_data(bot: bool = False)`** — the Java status, or `None`.
- **`get_bedrock_server_data()`** — the Bedrock status, or `None`.
- **`get_bot_response(version=None)`** — the login-probe result (Java only). `version` is a protocol number or a
  version name; `None` reads it from the server's status first.
- **`server_host`**, **`server_address`**, **`server_port`** — the resolved Java target: the name announced, the
  address connected to and the port. The async client fills them on its first query.

### Exceptions

All raised errors subclass `rstatus.RStatusError`: `ResolutionError` (a target that will not resolve),
`ConnectionClosedError` (the connection dropped mid-packet) and `ProtocolError` (bytes that do not read as the
protocol expects). Queries return `None` on a failed lookup rather than raising, so you usually only see
`ResolutionError`, raised from the constructor (or the async client's first query) when a domain cannot be
resolved or a target that is not a host name at all, and `ValueError` for a timeout or a proxy setting that cannot
work.

## Contributing

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). Issues and pull requests go on
[GitHub](https://github.com/rulosdev/rstatus).

## License

MIT. See [LICENSE](LICENSE).
