import re

MINI_MESSAGE_CODES: dict[str, str] = {
    '<reset><black>': '0',
    '<reset><dark_blue>': '1',
    '<reset><dark_green>': '2',
    '<reset><dark_aqua>': '3',
    '<reset><dark_red>': '4',
    '<reset><dark_purple>': '5',
    '<reset><gold>': '6',
    '<reset><gray>': '7',
    '<reset><dark_gray>': '8',
    '<reset><blue>': '9',
    '<reset><green>': 'a',
    '<reset><aqua>': 'b',
    '<reset><red>': 'c',
    '<reset><light_purple>': 'd',
    '<reset><yellow>': 'e',
    '<reset><white>': 'f',
    '<obfuscated>': 'k',
    '<bold>': 'l',
    '<strikethrough>': 'm',
    '<underlined>': 'n',
    '<italic>': 'o',
    '<reset>': 'r',
}

_WHITESPACE = re.compile(r' +')
_SECTION_CODE = re.compile(r'§[0-9a-fk-orx]', re.IGNORECASE)
_ANY_CODE = re.compile(r'[§&][0-9a-fk-orx]', re.IGNORECASE)


class ClearResponse:
    """Turns a server's MOTD into one tidy line with Minecraft colour codes."""

    @staticmethod
    def clear_response(bot_response: str) -> str:
        """
        Fold a response onto one line, collapse runs of spaces and turn MiniMessage tags into colour codes.

        :param str bot_response: the raw response.
        :return str: the cleaned response.
        """
        bot_response = bot_response.replace('\n', ' ')
        bot_response = _WHITESPACE.sub(' ', bot_response)
        return ClearResponse.replace_mini_message_color_codes_with_minecraft_colors(bot_response)

    @staticmethod
    def replace_mini_message_color_codes_with_minecraft_colors(message: str) -> str:
        """
        Replace MiniMessage colour tags with the matching Minecraft colour codes.

        :param str message: a message that may hold MiniMessage tags.
        :return str: the message with '&' colour codes.
        """
        for tag, code in MINI_MESSAGE_CODES.items():
            message = message.replace(tag, f'&{code}')

        return message.replace('<newline>', '\n')

    @staticmethod
    def strip_codes(message: str, ampersand: bool = False) -> str:
        """
        Remove '§' colour and formatting codes, and '&' ones as well when asked.

        Servers write their codes with '§', so '&' is ordinary text in what they send ('Q&A'); only text this library
        writes itself, such as a bot_response label, uses '&' codes.

        :param str message: a message that may hold colour codes.
        :param bool ampersand: whether '&' codes are removed too.
        :return str: the message with those codes removed.
        """
        return (_ANY_CODE if ampersand else _SECTION_CODE).sub('', message)

    @staticmethod
    def to_plain(message: str) -> str:
        """
        Turn text a server sent into plain text on one line: no codes, no MiniMessage tags, single spaces.

        :param str message: the text as the server sent it.
        :return str: the plain text.
        """
        for tag in MINI_MESSAGE_CODES:
            message = message.replace(tag, '')

        message = ClearResponse.strip_codes(message.replace('<newline>', ' '))
        return _WHITESPACE.sub(' ', message.replace('\n', ' ')).strip()
