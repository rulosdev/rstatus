import argparse
import codecs
import dataclasses
import json
import logging
import re
import sys
from typing import Optional, Union

from . import __version__
from ._targets import PROXY_TYPES
from .client import RStatusClient
from .exceptions import RStatusError
from .models.bedrock_server_data import BedrockServerResponse
from .models.java_server_data import JavaServerResponse
from .utils.clear import ClearResponse

EXIT_ONLINE: int = 0
EXIT_NO_ANSWER: int = 1
EXIT_BAD_INPUT: int = 2
LABEL_WIDTH: int = 9
_CONTROL = re.compile(r'[\x00-\x1f\x7f-\x9f]')

ServerData = Union[JavaServerResponse, BedrockServerResponse]


def main(argv: Optional[list[str]] = None) -> int:
    """
    Query a server from the command line and print what it answered.

    :param Optional[list[str]] argv: the arguments, or None to read them from the command line.
    :return int: 0 when the server answered, 1 when it did not, 2 when the target or an option is wrong.
    """
    args: argparse.Namespace = _parser().parse_args(argv)

    # A terminal that cannot show a character gets a replacement mark instead of a crash
    for stream in (sys.stdout, sys.stderr):
        reconfigure: object = getattr(stream, 'reconfigure', None)

        if callable(reconfigure):
            reconfigure(errors='replace')

    logging.basicConfig(level=logging.DEBUG if args.debug else logging.WARNING, format='[rstatus] %(message)s')

    try:
        proxy_type, proxy_address, proxy_port = _parse_proxy(args.proxy)
        client: RStatusClient = RStatusClient(args.target, timeout=args.timeout, proxy_type=proxy_type,
                                              proxy_address=proxy_address, proxy_port=proxy_port)

    except (RStatusError, ValueError) as ex:
        print(f'rstatus: {ex}', file=sys.stderr)
        return EXIT_BAD_INPUT

    data: Optional[ServerData] = _query(client, args.edition, args.login_probe)

    if data is None:
        print(f'rstatus: {args.target} did not answer as a {_edition_words(args.edition)} server', file=sys.stderr)
        return EXIT_NO_ANSWER

    if args.json:
        document: dict = {'edition': _edition_of(data), **dataclasses.asdict(data)}
        print(json.dumps(document, ensure_ascii=not _writes_utf8(), indent=2))

    else:
        print(_describe(args.target, data))

    return EXIT_ONLINE


def _parser() -> argparse.ArgumentParser:
    """
    Build the command-line parser.

    :return argparse.ArgumentParser: the parser.
    """
    parser: argparse.ArgumentParser = argparse.ArgumentParser(
        prog='rstatus',
        description='Query a Minecraft Java or Bedrock server for its status.',
        epilog='Exit codes: 0 the server answered, 1 it did not, 2 the target or an option is wrong.',
    )
    parser.add_argument('target', help="the server, as a domain or an IP, with an optional ':port'")
    parser.add_argument('-e', '--edition', choices=('auto', 'java', 'bedrock'), default='auto',
                        help='which kind of server to query (default: auto, Java first and then Bedrock)')
    parser.add_argument('-t', '--timeout', type=float, default=5, metavar='SECONDS',
                        help='how long to wait for the server (default: 5)')
    parser.add_argument('--json', action='store_true', help='print everything the server answered, as JSON')
    parser.add_argument('--proxy', metavar='TYPE://HOST:PORT',
                        help='send Java queries through a SOCKS proxy, such as socks5://127.0.0.1:1080')
    parser.add_argument('--login-probe', action='store_true',
                        help='also log in as a player to read the login posture (intrusive: only on servers you own)')
    parser.add_argument('--debug', action='store_true', help='log what the client does')
    parser.add_argument('-V', '--version', action='version', version=f'rstatus {__version__}')
    return parser


def _parse_proxy(written: Optional[str]) -> tuple[Optional[str], Optional[str], Optional[int]]:
    """
    Read a proxy written as TYPE://HOST:PORT.

    :param Optional[str] written: the proxy as given, or None for no proxy.
    :return tuple[Optional[str], Optional[str], Optional[int]]: the proxy type, address and port, all None for no
        proxy.
    """
    if written is None:
        return None, None, None

    kind, separator, rest = written.partition('://')
    host, colon, port = rest.rpartition(':')

    if not separator or not colon or kind.lower() not in PROXY_TYPES or not port.isdigit():
        raise ValueError(f'proxy must look like socks5://HOST:PORT, not {written!r}')

    return kind.lower(), host.strip('[]'), int(port)


def _query(client: RStatusClient, edition: str, login_probe: bool) -> Optional[ServerData]:
    """
    Run the query the edition asks for.

    :param RStatusClient client: the client for the target.
    :param str edition: 'auto', 'java' or 'bedrock'.
    :param bool login_probe: whether a Java query also runs the login probe.
    :return Optional[ServerData]: what the server answered, or None when it did not answer.
    """
    if edition == 'java':
        return client.get_java_server_data(bot=login_probe)

    if edition == 'bedrock':
        return client.get_bedrock_server_data()

    return client.get_server_data(bot=login_probe)


def _describe(target: str, data: ServerData) -> str:
    """
    Lay out a server's answer as a few labelled lines for a person to read.

    :param str target: the target as given.
    :param ServerData data: what the server answered.
    :return str: the lines, joined.
    """
    rows: list[tuple[str, str]] = [('Address', f'{data.ip_address}:{data.port}')]
    motd_lines: list[str] = [line.strip() for line in ClearResponse.strip_codes(data.motd.original).splitlines()]
    rows.append(('MOTD', '\n'.join(line for line in motd_lines if line) or '-'))

    if isinstance(data, JavaServerResponse):
        name: str = ClearResponse.strip_codes(data.version.original)
        known: str = f'{data.version.version_name}, ' if data.version.version_name else ''
        rows.append(('Version', f'{name} ({known}protocol {data.version.protocol})'))
        rows.append(('Players', f'{data.players.online} / {data.players.max}'))

        if data.players.players:
            rows.append(('Sample', ClearResponse.strip_codes(data.players.players)))

        if data.mod_info.type:
            rows.append(('Mods', f'{data.mod_info.type}, {len(data.mod_info.mod_list)} listed'))

    else:
        rows.append(('Version', f'{data.version.text} (protocol {data.version.protocol})'))
        rows.append(('Players', f'{data.players.online} / {data.players.max}'))

        if data.gamemode:
            rows.append(('Mode', data.gamemode))

    rows.append(('Ping', f'{data.ping} ms'))

    if isinstance(data, JavaServerResponse) and data.bot_response:
        rows.append(('Login', ClearResponse.strip_codes(data.bot_response, ampersand=True)))

    lines: list[str] = [f'{target} ({_edition_of(data).capitalize()})']

    # Continuation lines of a value line up under its first line
    indent: str = '\n' + ' ' * (LABEL_WIDTH + 2)

    for label, value in rows:
        shown: str = indent.join(_printable(line) for line in value.split('\n'))
        lines.append(f'  {label:<{LABEL_WIDTH}}{shown}')

    return '\n'.join(lines)


def _printable(text: str) -> str:
    """
    Make server text safe to print: control characters, which could move the cursor or retitle the terminal, become
    spaces.

    :param str text: one line of text from the server.
    :return str: the line with no control characters.
    """
    return _CONTROL.sub(' ', text)


def _writes_utf8() -> bool:
    """
    Say whether standard output is UTF-8, so JSON can carry any character as it is.

    :return bool: True when standard output encodes UTF-8.
    """
    try:
        return codecs.lookup(getattr(sys.stdout, 'encoding', None) or 'ascii').name == 'utf-8'

    except LookupError:
        return False


def _edition_of(data: ServerData) -> str:
    """
    Name the edition a server answered as.

    :param ServerData data: what the server answered.
    :return str: 'java' or 'bedrock'.
    """
    return 'java' if isinstance(data, JavaServerResponse) else 'bedrock'


def _edition_words(edition: str) -> str:
    """
    Say which kind of server a query looked for, in words.

    :param str edition: 'auto', 'java' or 'bedrock'.
    :return str: the words for an error message.
    """
    if edition == 'auto':
        return 'Java or Bedrock'

    return edition.capitalize()
