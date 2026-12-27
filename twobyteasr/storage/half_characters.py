r"""Half characters: a lone UTF-16 surrogate, such as the ``\ud83d`` left when an emoji is cut in two.

JSON can write one (``json.loads('"\\ud83d"')`` returns it), UTF-8 cannot. One of them in an AI reply used
to make every later save and every export of the project fail (2026-12-26). Four rules keep that from
coming back:

* text from outside goes through ``whole``, ``loads`` or ``whole_reply`` on its way in, so it holds none;
* a project file is written with ``errors=AS_JSON``, so one that is there all the same never stops a save;
* the Studio opens a project without them (``load_project_to_edit``): there the caption with one could not
  be edited, drawn or copied (2026-12-27);
* an export works on a copy without them (``whole``, ``make_whole``): no subtitle format can hold one.

Plain Python, imports nothing of the program: workers and the project writer both use it.
"""
from __future__ import annotations

import codecs
import json
import marshal
import re
from dataclasses import fields, is_dataclass

_HALF = re.compile('[\ud800-\udfff]')
_PAIR = re.compile('[\ud800-\udbff][\udc00-\udfff]')
_HALF_BYTES = re.compile(b'\xed[\xa0-\xbf][\x80-\xbf]')      # one half as marshal writes it
# JSON escapes from left to right: both halves of one character, one half alone, any other escape. The last
# keeps the scan in step, so the text ``\\ud83d`` (a backslash and five letters) is not taken for a half.
_ESCAPE = re.compile(r'\\u[dD][89abAB][0-9a-fA-F]{2}\\u[dD][c-fC-F][0-9a-fA-F]{2}'
                     r'|(?P<half>\\u[dD][89a-fA-F][0-9a-fA-F]{2})|\\.', re.DOTALL)
# Text that is one JSON document, perhaps in the fence that models like to put around it.
_JSON_REPLY = re.compile(r'\ufeff?\s*(?:```(?:json)?\s*)?[\[{"]', re.IGNORECASE)


def _whole_text(text: str) -> str:
    if text.isascii() or not _HALF.search(text):
        return text
    # Two halves next to each other (a stream split inside an emoji) become the character they are.
    return text.encode('utf-16', 'surrogatepass').decode('utf-16', 'ignore')


def _surely_whole(value) -> bool:
    """No half character in this list or dict: one C call, so a long manuscript is not walked in Python."""
    try:
        return not _HALF_BYTES.search(marshal.dumps(value, 4))      # the bytes of a float can look like one
    except ValueError:
        return False                                                # holds something marshal does not know


def whole(value):
    """``value`` (text, or JSON data with its keys) without half characters.

    Everything else stays as it is, and what needs no change is returned itself, not a copy.
    """
    if isinstance(value, str):
        return _whole_text(value)
    if isinstance(value, (dict, list)) and _surely_whole(value):
        return value
    if isinstance(value, dict):
        rows = {whole(key): whole(item) for key, item in value.items()}
        same = len(rows) == len(value) and all(
            new is old and rows[new] is item for new, (old, item) in zip(rows, value.items()))
        return value if same else rows
    if isinstance(value, list):
        rows = [whole(item) for item in value]
        return value if all(new is old for new, old in zip(rows, value)) else rows
    return value


def make_whole(record, *, keep=()):
    """Take the half characters out of a dataclass record the caller owns, and out of the records in it.

    Fields named in ``keep`` stay as they are: a file path has to be the name the file really has.
    """
    if _surely_whole(vars(record)):
        return
    for name in (item.name for item in fields(record)):
        if name in keep:
            continue
        value = getattr(record, name)
        if is_dataclass(value):
            make_whole(value, keep=keep)
        elif isinstance(value, list) and value and is_dataclass(value[0]):
            for row in value:
                make_whole(row, keep=keep)
        elif (clean := whole(value)) is not value:
            setattr(record, name, clean)


def loads(raw, **options):
    """``json.loads`` for data from outside: what it returns holds no half character."""
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode(json.detect_encoding(raw), 'surrogatepass')      # as json.loads itself does
    value = json.loads(raw, **options)
    # A large document without one is not walked again.
    return whole(value) if '\\ud' in raw or '\\uD' in raw or _HALF.search(raw) else value


def whole_reply(value):
    r"""An AI reply without half characters, also where its text is JSON that still has to be read.

    There a half is written as the escape ``\ud83d`` and only appears once a later step parses the text.
    A reply that is program code or prose keeps its backslashes: ``/[\ud800-\udfff]/`` is good JavaScript.
    """
    if isinstance(value, str) and '\\u' in value and _JSON_REPLY.match(value):
        value = _ESCAPE.sub(lambda found: '' if found['half'] else found[0], value)
    return whole(value)


def _json_escapes(error):
    if not isinstance(error, UnicodeEncodeError):
        raise error
    halves = error.object[error.start:error.end]
    # Written as reading it back gives it: a pair is one character, so content hashes agree with the file.
    joined = _PAIR.sub(lambda pair: _whole_text(pair[0]), halves)
    return joined.encode('utf-8', 'backslashreplace'), error.end


AS_JSON = 'twobyteasr-json-escape'
r"""Error handler for JSON text encoded as UTF-8: a half character is written as its escape ``\ud83d``.

Valid JSON that every JSON reader of the program gives back unchanged. A half can only stand inside a JSON
string, so the escape is always in a place where JSON allows it. Costs nothing when there is none.
"""
codecs.register_error(AS_JSON, _json_escapes)
