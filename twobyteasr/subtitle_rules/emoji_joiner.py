"""Emoji boundaries shared by recognition formatting and Studio QC."""

import unicodedata


def _neighbor(text, index, direction):
    """Read one scalar beside a joiner without changing UTF-16 input offsets."""
    char = text[index + direction]
    if '\ud800' <= char <= '\udfff' and 0 <= index + 2 * direction < len(text):
        start = index - 2 if direction < 0 else index + 1
        high, low = text[start:start + 2]
        if '\ud800' <= high <= '\udbff' and '\udc00' <= low <= '\udfff':
            return chr(0x10000 + (ord(high) - 0xd800) * 1024 + ord(low) - 0xdc00)
    return char


def emoji_joiner(text: str, index: int) -> bool:
    if not 0 < index < len(text) - 1:
        return False
    before, after = _neighbor(text, index, -1), _neighbor(text, index, 1)
    # The horizontal head shake uses a math symbol, unlike the vertical one.
    return ((before, after) == ('🙂', '↔')
            or (unicodedata.category(before) in ('So', 'Sk', 'Mn')
                and unicodedata.category(after) == 'So'))
