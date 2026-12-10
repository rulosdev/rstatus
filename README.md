# RStatus

**RStatus** is a typed Python library for querying Minecraft server data, for both **Java** and **Bedrock**
servers. It gives you a small, unified API to read a server's status: MOTD, player counts, version and protocol,
favicon, mod info and ping. It resolves domains (with Minecraft SRV records), supports SOCKS proxies, and ships
both a synchronous client and an `asyncio` client for querying many servers at once.

## Features

- **Java and Bedrock** behind one API, with a Java-first fallback.
- **Synchronous and async clients** with the same methods (`RStatusClient`, `AsyncRStatusClient`).
- **Automatic DNS resolution**, including Minecraft `_minecraft._tcp` SRV records and IPv6.
- **SOCKS4/5 proxy support** for Java queries.
- **Up-to-date protocol table**, through the latest Java Edition release.
- **Fully typed** and shipped with a `py.typed` marker, so your editor and type checker see the types.
- **Login probe** (Java only, opt-in): reads what a server's login step reveals about its security posture
  (premium mode, whitelist, BungeeCord IP forwarding, and so on).

## Installation

```bash
pip install rstatus
```

> RStatus depends on [PySocks](https://pypi.org/project/PySocks/) and
> [dnspython](https://pypi.org/project/dnspython/); both install automatically. For a SOCKS proxy on the async
> client, install the extra: `pip install "rstatus[proxy-async]"`.

## Usage

```python
from rstatus import RStatusClient

# Create a client for the target server (domain or IP, with an optional :port)
client = RStatusClient("example.com:25565")

# Get the server status (tries Java first, falls back to Bedrock)
server_data = client.get_server_data(bot=False)

if server_data is not None:
    print(server_data.motd.text)
    print(server_data.version.text, server_data.version.protocol)
    print(server_data.players.online, "/", server_data.players.max)
    print(server_data.ping, "ms")
else:
    print("Failed to retrieve server data.")
```

### Querying a specific server type

```python
# Java
java_data = client.get_java_server_data(bot=False)

# Bedrock (a :25565 target is switched to the default Bedrock port 19132 automatically)
bedrock_data = client.get_bedrock_server_data()
```

### Async

```python
import asyncio
from rstatus import AsyncRStatusClient


async def main() -> None:
    client = AsyncRStatusClient("example.com")
    data = await client.get_server_data(bot=False)
    print(data)


asyncio.run(main())
```

Querying many servers at once:

```python
import asyncio
from rstatus import AsyncRStatusClient

async def status(target: str):
    return await AsyncRStatusClient(target).get_server_data(bot=False)

async def main() -> None:
    targets = ["a.example.com", "b.example.com", "c.example.com"]
    results = await asyncio.gather(*(status(t) for t in targets))
    print(results)

asyncio.run(main())
```

### The login probe (`bot`)

`get_bot_response()`, and `get_*_server_data(bot=True)`, connect to a Java server as a player and report what its
login step says — for example whether it is in premium (online) mode, whitelisted, or vulnerable to BungeeCord IP
forwarding. This is an **intrusive** query (it opens a login connection, not just a status ping). Use it on servers
you own or are allowed to test.

```python
client = RStatusClient("example.com")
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
    timeout: int = 5,
    bungeehack: bool = False,
    proxy_type: Optional[str] = None,     # "socks4" or "socks5"
    proxy_address: Optional[str] = None,
    proxy_port: Optional[int] = None,
    debug: bool = False,
)
```

- **`get_server_data(bot: bool = True)`** — the status, trying Java then Bedrock; `None` when both fail.
- **`get_java_server_data(bot: bool = True)`** — the Java status, or `None`.
- **`get_bedrock_server_data()`** — the Bedrock status, or `None`.
- **`get_bot_response(version=None)`** — the login-probe result (Java only). `version` is a protocol number or a
  version name; `None` reads it from the server's status first.

### Exceptions

All raised errors subclass `rstatus.RStatusError`: `ResolutionError` (a target that will not resolve),
`ConnectionClosedError` (the connection dropped mid-packet) and `ProtocolError` (bytes that do not read as the
protocol expects). Queries return `None` on a failed lookup rather than raising, so you usually only see
`ResolutionError`, raised from the constructor when a domain cannot be resolved.

## Contributing

Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md). Issues and pull requests go on
[GitHub](https://github.com/rulosdev/rstatus).

## License

MIT. See [LICENSE](LICENSE).
