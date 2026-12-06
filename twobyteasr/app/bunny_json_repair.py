"""兔白 checks and repairs a JSON file the user hands her (2026-12-01).

User (2026-12-01): a user was told to ask 兔白 to fix a subtitle JSON and she could not. Why, and
give her what she lacks. She lacked all of it: a dropped broken JSON came back as 「无法读取识别记录」
with nothing attached; a small one became a cut-off text with no path to write back to; in an allowed
folder she read 12 000 characters at a time with nothing that points at a syntax error, ``edit_file``
refused any change to a file longer than 200 000 characters (a subtitle JSON with word timing is
longer), and she did not know the format the program imports.

So the program does the repair itself, the AI only asks for it:

* ``diagnose(data)``: what is wrong — the syntax error with its line, column and the lines around it,
  and, for subtitles, whether 「导入字幕」 would take it (the real ``read_subtitles`` checks).
* ``repair(data)``: a lenient parser reads what a strict one refuses — comments, trailing or missing
  commas, single or curly quotes, full-width brackets and colons, unquoted keys, Python's
  True/None, NaN, raw line breaks or an unescaped quote inside a string, a file cut off in the
  middle (open strings and brackets closed, the cut item dropped) — and lists every kind of fix.
* subtitles: a 2ByteASR subtitle export, or any list of timed lines (Whisper ``segments``, Bilibili
  ``body``, ``start``/``end`` in seconds, ms or ``00:01:02,500``, ``duration``) becomes the
  2ByteASR subtitle JSON the program imports; empty lines go, swapped start and end are put right,
  overlapping ends are trimmed, everything is sorted. The result is read back with the program's own
  importer before anything is said to work.
* ``repair_file(path)``: never overwrites — it writes ``名字.修复.json`` (or ``名字 (2)…``) beside the
  file and reports what it changed.

No Qt here.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path

SUBTITLE_KIND = '2byteasr-subtitle-export'
MAX_BYTES = 64 * 1024 * 1024
CONTEXT_LINES = 2
CONTEXT_CHARS = 160
MIN_CUE_MS = 300
DEFAULT_CUE_MS = 2000


class RepairError(ValueError):
    """The file cannot be read or repaired; the message says why in the user's words."""


# ---------------------------------------------------------------------------- reading bytes
def decode(data: bytes) -> tuple[str, str]:
    """(text, encoding name) — UTF-8 (with or without BOM), UTF-16 with BOM, else GB18030."""
    if data.startswith(b'\xef\xbb\xbf'):
        return data[3:].decode('utf-8', errors='replace'), 'utf-8-sig'
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        return data.decode('utf-16', errors='replace'), 'utf-16'
    if len(data) >= 4 and data[1:4:2] == b'\x00\x00' and data[0] and data[2]:
        return data.decode('utf-16-le', errors='replace'), 'utf-16-le'
    try:
        return data.decode('utf-8'), 'utf-8'
    except UnicodeDecodeError:
        pass
    try:
        return data.decode('gb18030'), 'gb18030'
    except UnicodeDecodeError:
        return data.decode('utf-8', errors='replace'), 'utf-8（有坏字节，已换成 �）'


def locate(text: str, position: int) -> dict:
    """Line, column and the lines around ``position`` (each cut to CONTEXT_CHARS around the spot)."""
    position = max(0, min(len(text), int(position)))
    line = text.count('\n', 0, position) + 1
    start = text.rfind('\n', 0, position) + 1
    column = position - start + 1
    lines = text.split('\n')
    shown = []
    caret = column
    for number in range(max(1, line - CONTEXT_LINES), min(len(lines), line + CONTEXT_LINES) + 1):
        body = lines[number - 1].rstrip('\r')
        if number == line and len(body) > CONTEXT_CHARS:
            left = max(0, min(column - CONTEXT_CHARS // 2, len(body) - CONTEXT_CHARS))
            caret = column - left + (1 if left else 0)
            body =('…' if left else '') + body[left:left + CONTEXT_CHARS] + ('…' if left + CONTEXT_CHARS < len(body) else '')
        elif len(body) > CONTEXT_CHARS:
            body = body[:CONTEXT_CHARS] + '…'
        shown.append((number, body))
    return {'line': line, 'column': column, 'position': position, 'context': shown, 'caret': caret}


def _strict(text: str):
    """json.loads, or (None, JSONDecodeError)."""
    try:
        return json.loads(text), None
    except json.JSONDecodeError as exc:
        return None, exc
    except (ValueError, RecursionError) as exc:      # pragma: no cover - very deep nesting
        return None, json.JSONDecodeError(str(exc), text, 0)


_ERROR_WORDS = (
    ('Expecting property name enclosed in double quotes', '这里要一个用英文双引号括起来的键名（常见原因：多了一个逗号、用了单引号、键名没加引号）'),
    ("Expecting ',' delimiter", '这里少了一个英文逗号 ,（或者前一个字符串里有没转义的双引号）'),
    ("Expecting ':' delimiter", '键名后面少了英文冒号 :'),
    ('Expecting value', '这里要一个值，但没有（常见原因：多了逗号、文件被截断、用了中文引号或 NaN）'),
    ('Unterminated string', '字符串没有结束的双引号（可能被截断，或里面有换行）'),
    ('Invalid control character', '字符串里有直接换行或制表符，要写成 \\n / \\t'),
    ('Invalid \\escape', '字符串里有不合法的反斜杠转义（Windows 路径要写成 \\\\）'),
    ('Extra data', 'JSON 已经结束了，后面还有多余内容（可能是两段 JSON 拼在一起）'),
)


def explain(exc: json.JSONDecodeError) -> str:
    for english, words in _ERROR_WORDS:
        if exc.msg.startswith(english):
            return words
    return exc.msg


# ---------------------------------------------------------------------------- the lenient parser
_STRUCT = {'｛': '{', '｝': '}', '［': '[', '］': ']', '：': ':', '，': ','}
_OPEN_QUOTES = {'"': '"', "'": "'", '“': '”', '”': '”', '‘': '’', '’': '’'}
_WORDS = {'true': True, 'false': False, 'null': None, 'True': True, 'False': False, 'None': None,
          'NaN': None, 'nan': None, 'Infinity': None, '-Infinity': None, 'undefined': None}
_NUMBER = re.compile(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?')
_BARE = re.compile(r'[^\s,:{}\[\]"\'“”‘’，：｛｝［］/]+')
_KEY_AHEAD = re.compile(r'\s*(?:"[^"\n]{0,200}"|\'[^\'\n]{0,200}\'|[A-Za-z_][\w-]{0,60})\s*[:：]')


class _Truncated(Exception):
    pass


class _Lenient:
    def __init__(self, text: str):
        self.s = text
        self.i = 0
        self.n = len(text)
        self.fixes: Counter = Counter()

    def fix(self, what: str):
        self.fixes[what] += 1

    # -------------------------------------------------- whitespace and comments
    def skip(self):
        s, n = self.s, self.n
        while self.i < n:
            c = s[self.i]
            if c in ' \t\r\n﻿　\xa0':
                if c in '　\xa0':
                    self.fix('去掉了全角或不换行空格')
                self.i += 1
            elif s.startswith('//', self.i) or (c == '#' and self._line_start()):
                end = s.find('\n', self.i)
                self.i = n if end < 0 else end + 1
                self.fix('去掉了注释')
            elif s.startswith('/*', self.i):
                end = s.find('*/', self.i + 2)
                self.i = n if end < 0 else end + 2
                self.fix('去掉了注释')
            else:
                return

    def _line_start(self) -> bool:
        start = self.s.rfind('\n', 0, self.i) + 1
        return not self.s[start:self.i].strip()

    def peek(self) -> str:
        self.skip()
        if self.i >= self.n:
            return ''
        c = self.s[self.i]
        return _STRUCT.get(c, c)

    def take(self, wanted: str) -> bool:
        if self.peek() == wanted:
            if self.s[self.i] != wanted:
                self.fix('把全角括号、冒号或逗号换成了英文的')
            self.i += 1
            return True
        return False

    # -------------------------------------------------- values
    def value(self, depth: int = 0):
        if depth > 400:
            raise RepairError('JSON 嵌套太深（超过 400 层），兔白修不了')
        c = self.peek()
        if not c:
            raise _Truncated()
        if c in '{[' and self.s[self.i] != c:
            self.fix('把全角括号、冒号或逗号换成了英文的')
        if c == '{':
            return self.obj(depth)
        if c == '[':
            return self.arr(depth)
        raw = self.s[self.i]
        if raw in _OPEN_QUOTES:
            return self.string(raw)
        match = _NUMBER.match(self.s, self.i)
        if match and match.group():
            word = _BARE.match(self.s, self.i)
            if word and len(word.group()) > len(match.group()):
                return self.bare()                     # 12abc: a bare word that starts with digits
            self.i = match.end()
            return self.number(match.group())
        if self.s.startswith('-Infinity', self.i):
            self.i += len('-Infinity')
            self.fix('把 NaN / Infinity / undefined 换成了 null')
            return None
        return self.bare()

    def number(self, token: str):
        clean = token
        if clean.startswith('+'):
            clean = clean[1:]
            self.fix('修正了不合格式的数字')
        if clean.startswith('.') or clean.startswith('-.'):
            clean = clean.replace('.', '0.', 1)
            self.fix('修正了不合格式的数字')
        if clean.endswith('.'):
            clean = clean[:-1]
            self.fix('修正了不合格式的数字')
        if re.match(r'-?0\d', clean):
            self.fix('修正了不合格式的数字')
        try:
            if re.fullmatch(r'-?\d+', clean):
                return int(clean)
            value = float(clean)
            return value if math.isfinite(value) else None
        except ValueError:
            return clean

    def bare(self):
        match = _BARE.match(self.s, self.i)
        if not match:
            raise RepairError(f'第 {locate(self.s, self.i)["line"]} 行有看不懂的字符「{self.s[self.i]}」')
        word = match.group()
        self.i = match.end()
        if word in _WORDS:
            if word in ('True', 'False', 'None'):
                self.fix('把 Python 的 True / False / None 换成了 JSON 写法')
            elif word not in ('true', 'false', 'null'):
                self.fix('把 NaN / Infinity / undefined 换成了 null')
            return _WORDS[word]
        self.fix('给没加引号的文字加上了引号')
        return word

    def string(self, quote: str) -> str:
        close = _OPEN_QUOTES[quote]
        if quote != '"':
            self.fix('把单引号或中文引号换成了英文双引号')
        s, n = self.s, self.n
        self.i += 1
        out = []
        while True:
            if self.i >= n:
                self.fix('补上了字符串结尾的引号（文件在字符串中间断了）')
                raise _Truncated(''.join(out))
            c = s[self.i]
            if c == '\\':
                if self.i + 1 >= n:
                    self.i += 1
                    continue
                nxt = s[self.i + 1]
                if nxt in '"\\/bfnrt\'':
                    out.append({'"': '"', '\\': '\\', '/': '/', 'b': '\b', 'f': '\f', 'n': '\n', 'r': '\r',
                                't': '\t', "'": "'"}[nxt])
                    self.i += 2
                    continue
                if nxt == 'u' and re.fullmatch(r'[0-9a-fA-F]{4}', s[self.i + 2:self.i + 6]):
                    code = int(s[self.i + 2:self.i + 6], 16)
                    self.i += 6
                    if 0xD800 <= code < 0xDC00 and s.startswith('\\u', self.i):
                        low = s[self.i + 2:self.i + 6]
                        if re.fullmatch(r'[dD][c-fC-F][0-9a-fA-F]{2}', low):
                            code = 0x10000 + ((code - 0xD800) << 10) + (int(low, 16) - 0xDC00)
                            self.i += 6
                    out.append(chr(code) if not 0xD800 <= code < 0xE000 else '�')
                    continue
                out.append('\\')                       # \x, \d, a Windows path: the backslash itself
                self.i += 1
                self.fix('保留了不合法的反斜杠（写成 \\\\）')
                continue
            if c == close or (quote in '“”' and c == '"'):
                if self._real_end(self.i + 1):
                    self.i += 1
                    return ''.join(out)
                out.append(c)                          # 他说"你好"：an inner quote, not the end
                self.i += 1
                self.fix('转义了字符串里的双引号')
                continue
            if c == '\n' or c == '\r':
                if _KEY_AHEAD.match(s, self.i) or s[self.i:self.i + 40].lstrip()[:1] in ('}', ']'):
                    self.fix('补上了字符串结尾的引号')
                    return ''.join(out).rstrip(',')
                out.append('\n' if c == '\n' else '')
                self.i += 1
                if c == '\n':
                    self.fix('把字符串里的直接换行写成了 \\n')
                continue
            if c == '\t':
                self.fix('把字符串里的制表符写成了 \\t')
            out.append(c)
            self.i += 1

    def _real_end(self, j: int) -> bool:
        """Is the quote just before ``j`` the string's end? What follows decides."""
        s, n = self.s, self.n
        while j < n and s[j] in ' \t\r　':
            j += 1
        if j >= n:
            return True
        c = _STRUCT.get(s[j], s[j])
        if c in ',:}]':
            return True
        if c == '\n':
            k = j
            while k < n and s[k] in ' \t\r\n':
                k += 1
            return k >= n or _STRUCT.get(s[k], s[k]) in ',:}]"\'' or bool(_KEY_AHEAD.match(s, k))
        if c == '/' and s.startswith(('//', '/*'), j):
            return True
        return False

    def key(self) -> str:
        raw = self.s[self.i]
        if raw in _OPEN_QUOTES:
            return self.string(raw)
        match = _NUMBER.match(self.s, self.i)
        word = _BARE.match(self.s, self.i)
        if word:
            self.i = word.end()
            self.fix('给没加引号的键名加上了引号')
            return word.group()
        if match and match.group():
            self.i = match.end()
            self.fix('给没加引号的键名加上了引号')
            return match.group()
        raise RepairError(f'第 {locate(self.s, self.i)["line"]} 行该写键名的地方是「{raw}」')

    def obj(self, depth: int) -> dict:
        self.i += 1
        out: dict = {}
        expecting = True
        while True:
            c = self.peek()
            if not c:
                self.fix('补上了缺的右括号（文件可能被截断）')
                raise _Truncated(out)
            if c == '}':
                self.i += 1
                if self.s[self.i - 1] != '}':
                    self.fix('把全角括号、冒号或逗号换成了英文的')
                return out
            if c == ',':
                self.i += 1
                self.fix('去掉了多余的逗号')
                continue
            if c == ']':
                self.i += 1
                self.fix('把配错的 ] 当成了 }')
                return out
            if not expecting:
                self.fix('补上了缺的逗号')
            try:
                name = self.key()
            except _Truncated:
                self.fix('补上了缺的右括号（文件可能被截断）')
                raise _Truncated(out)
            if not self.take(':'):
                if self.peek() == '=':
                    self.i += 1
                    self.fix('把 = 换成了冒号')
                elif not self.peek():
                    raise _Truncated(out)
                else:
                    self.fix('补上了缺的冒号')
            try:
                out[name] = self.value(depth + 1)
            except _Truncated as cut:
                partial = cut.args[0] if cut.args else None
                if partial not in (None, '', [], {}):
                    out[name] = partial
                raise _Truncated(out)
            expecting = False
            if self.take(','):
                expecting = True
                if self.peek() == '}':
                    self.fix('去掉了结尾多余的逗号')

    def arr(self, depth: int) -> list:
        self.i += 1
        out: list = []
        expecting = True
        while True:
            c = self.peek()
            if not c:
                self.fix('补上了缺的右括号（文件可能被截断）')
                raise _Truncated(out)
            if c == ']':
                self.i += 1
                if self.s[self.i - 1] != ']':
                    self.fix('把全角括号、冒号或逗号换成了英文的')
                return out
            if c == ',':
                self.i += 1
                self.fix('去掉了多余的逗号')
                continue
            if c == '}':
                self.i += 1
                self.fix('把配错的 } 当成了 ]')
                return out
            if not expecting:
                self.fix('补上了缺的逗号')
            try:
                item = self.value(depth + 1)
            except _Truncated as cut:
                partial = cut.args[0] if cut.args else None
                if partial not in (None, '', [], {}):
                    out.append(partial)
                    self.fix('文件在最后一项中间断了：那一项可能不完整')
                raise _Truncated(out)
            out.append(item)
            expecting = False
            if self.take(','):
                expecting = True
                if self.peek() == ']':
                    self.fix('去掉了结尾多余的逗号')

    def document(self):
        self.skip()
        if self.s.startswith(')]}\'', self.i):
            self.i += 4
        # A JSON pasted inside a code fence or after a few words: start at the first bracket.
        first = min((p for p in (self.s.find(mark, self.i) for mark in '{[｛［') if p >= 0), default=-1)
        if first < 0:
            raise RepairError('文件里找不到 { 或 [，看起来不是 JSON')
        if self.s[self.i:first].strip():
            self.fix('去掉了 JSON 前面的多余文字')
        self.i = first
        try:
            result = self.value()
        except _Truncated as cut:
            result = cut.args[0] if cut.args else None
            if result is None:
                raise RepairError('文件在开头就断了，里面没有能救回来的内容') from None
            return result, []
        rest = []
        while True:
            self.skip()
            if self.i >= self.n:
                break
            if self.s[self.i] in '{[':
                try:
                    rest.append(self.value())
                except _Truncated as cut:
                    if cut.args and cut.args[0] not in (None, [], {}):
                        rest.append(cut.args[0])
                    break
                continue
            self.fix('去掉了 JSON 后面的多余文字')
            break
        return result, rest


def repair_text(text: str) -> tuple[object, list[str]]:
    """(parsed value, fixes in words). Strict JSON comes back untouched with no fixes."""
    value, error = _strict(text)
    if error is None:
        return value, []
    parser = _Lenient(text)
    try:
        result, rest = parser.document()
    except RecursionError:
        raise RepairError('JSON 嵌套太深，兔白修不了') from None
    fixes = parser.fixes
    if rest:
        fixes['把后面多出来的几段 JSON 合在了一起'] += 1
        if isinstance(result, list):
            for extra in rest:
                result.extend(extra if isinstance(extra, list) else [extra])
        elif isinstance(result, dict) and all(isinstance(extra, dict) for extra in rest):
            result = [result, *rest]
    if not fixes:
        fixes['按宽松规则重新读了一遍'] += 1
    return result, [f'{what}（{count} 处）' if count > 1 else what for what, count in fixes.most_common()]


# ---------------------------------------------------------------------------- subtitles
_START_KEYS = ('start_ms', 'startMs', 'start_time_ms', 'begin_ms', 'start', 'begin', 'from', 'start_time',
               'startTime', 'start_sec', 'start_seconds', 'st', 'bg', 'offset', 'time', 'timestamp', 'in')
_END_KEYS = ('end_ms', 'endMs', 'end_time_ms', 'stop_ms', 'end', 'to', 'end_time', 'endTime', 'stop', 'end_sec',
             'end_seconds', 'et', 'ed', 'out')
_DURATION_KEYS = ('duration_ms', 'durationMs', 'duration', 'dur', 'length')
_TEXT_KEYS = ('text', 'original_text', 'content', 'sentence', 'line', 'transcript', 'caption', 'subtitle', 'txt',
              'body', 'value', 'words', 'string', 'utterance', '字幕', '文本', '内容')
_SPEAKER_KEYS = ('speaker_name', 'speaker', 'speaker_id', 'spk', 'role', 'actor', 'name')
_LIST_KEYS = ('cues', 'subtitles', 'segments', 'items', 'lines', 'events', 'captions', 'sentences', 'utterances',
              'body', 'results', 'transcripts', 'data', 'list', 'entries', 'chunks')
_CLOCK = re.compile(r'^\s*(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,:](\d{1,3}))?\s*$')
_SECONDS_TEXT = re.compile(r'^\s*(\d+(?:\.\d+)?)\s*(ms|s|秒)?\s*$')


def _pick(entry: dict, keys) -> tuple[str, object]:
    for key in keys:
        if key in entry and entry[key] not in (None, ''):
            return key, entry[key]
    lowered = {str(name).casefold(): name for name in entry}
    for key in keys:
        name = lowered.get(key.casefold())
        if name is not None and entry[name] not in (None, ''):
            return name, entry[name]
    return '', None


def _clock_ms(value) -> int | None:
    match = _CLOCK.match(str(value))
    if not match:
        return None
    hours, minutes, seconds, fraction = match.groups()
    fraction = (fraction or '0').ljust(3, '0')[:3]
    return ((int(hours or 0) * 60 + int(minutes)) * 60 + int(seconds)) * 1000 + int(fraction)


def _text_of(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):                    # words: [{"word": "你"}, …] or ["你", "好"]
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                _key, word = _pick(item, ('text', 'word', 'w', 'token', 'char'))
                if isinstance(word, str):
                    parts.append(word)
        joined = ''.join(parts)
        return joined if not re.search(r'[A-Za-z]{2}', joined) else ' '.join(part.strip() for part in parts)
    if isinstance(value, dict):
        _key, inner = _pick(value, ('text', 'original', 'zh', 'content'))
        return inner if isinstance(inner, str) else ''
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return ''


def _timed(entry) -> bool:
    return isinstance(entry, dict) and bool(_pick(entry, _START_KEYS)[0]) and bool(_pick(entry, _TEXT_KEYS)[0])


def find_cues(value, depth: int = 0) -> tuple[list | None, str]:
    """The list of timed lines in ``value`` and where it was ('' for the top level)."""
    if isinstance(value, list):
        hits = sum(1 for item in value[:200] if _timed(item))
        if hits and hits >= max(1, min(len(value), 200) // 3):
            return value, ''
        if depth < 4:
            for index, item in enumerate(value[:20]):
                found, where = find_cues(item, depth + 1)
                if found is not None:
                    return found, f'[{index}]' + (f'.{where}' if where and not where.startswith('[') else where)
        return None, ''
    if not isinstance(value, dict) or depth >= 4:
        return None, ''
    keys = [key for key in _LIST_KEYS if key in value] + [key for key in value if key not in _LIST_KEYS]
    best = None
    for key in keys:
        found, where = find_cues(value[key], depth + 1)
        if found is not None and (best is None or len(found) > len(best[0])):
            best = (found, key + (('.' + where) if where and not where.startswith('[') else where))
    return best if best is not None else (None, '')


def _number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(value) else None
    return None


def _unit_scale(rows: list[dict], key_start: str, key_end: str) -> tuple[float, str]:
    """Milliseconds per unit of the bare numbers: 1 (ms) or 1000 (s), with the reason."""
    for key in (key_start, key_end):
        lowered = key.casefold()
        if lowered.endswith('ms') or '_ms' in lowered:
            return 1.0, '键名带 ms'
        if lowered.endswith(('_sec', '_seconds', '_s')):
            return 1000.0, '键名是秒'
    numbers = []
    durations = []
    for row in rows:
        start, end = _number(row.get('_s')), _number(row.get('_e'))
        if start is not None:
            numbers.append(start)
        if start is not None and end is not None and end > start:
            durations.append(end - start)
    if not numbers:
        return 1000.0, '没有数字时间'
    if any(not float(value).is_integer() for value in numbers):
        return 1000.0, '时间带小数，按秒算'
    durations.sort()
    typical = durations[len(durations) // 2] if durations else 0
    if max(numbers) > 200000 or typical >= 150:
        return 1.0, '整数时间，按毫秒算'
    return 1000.0, '整数时间很小，按秒算'


def to_subtitles(value, *, language: str = '') -> tuple[dict, list[str]]:
    """A 2ByteASR subtitle JSON built from ``value`` and the changes in words; RepairError when there is
    no list of timed lines in it."""
    found, where = find_cues(value)
    if found is None:
        raise RepairError('里面没找到带时间和文字的字幕列表（要有开始时间和文字，例如 start/end/text）')
    notes = []
    already = isinstance(value, dict) and value.get('kind') == SUBTITLE_KIND
    if not already:
        notes.append(f'从{("「" + where + "」") if where else "最外层"}的列表里读出字幕，'
                     '改写成 2ByteASR 字幕 JSON（kind / schema_version / cues）')
    elif value.get('schema_version') != 1:
        notes.append('schema_version 改成 1')
    rows = []
    start_key = end_key = ''
    for entry in found:
        if not isinstance(entry, dict):
            continue
        skey, start = _pick(entry, _START_KEYS)
        ekey, end = _pick(entry, _END_KEYS)
        _dkey, duration = _pick(entry, _DURATION_KEYS)
        _tkey, text = _pick(entry, _TEXT_KEYS)
        start_key, end_key = start_key or skey, end_key or ekey
        rows.append({'entry': entry, '_s': start, '_e': end, '_d': duration, 'text': _text_of(text)})
    # A start/end pair given as [start, end] in one key (FunASR 'timestamp').
    for row in rows:
        if isinstance(row['_s'], list) and len(row['_s']) >= 2 and row['_e'] is None:
            row['_s'], row['_e'] = row['_s'][0], row['_s'][-1]
            if isinstance(row['_s'], list):
                row['_s'] = row['_s'][0] if row['_s'] else None
            if isinstance(row['_e'], list):
                row['_e'] = row['_e'][-1] if row['_e'] else None
    clock_seen = False
    numeric_rows = []
    for row in rows:
        for slot in ('_s', '_e', '_d'):
            raw = row[slot]
            if isinstance(raw, str) and slot == '_s' and '-->' in raw and row['_e'] is None:
                raw, end_text = (part.strip() for part in raw.split('-->', 1))
                row['_e'] = ('ms', _clock_ms(end_text)) if _clock_ms(end_text) is not None else None
            if isinstance(raw, str):
                ms = _clock_ms(raw)
                if ms is not None:
                    row[slot] = ('ms', ms)
                    clock_seen = True
                    continue
                match = _SECONDS_TEXT.match(raw)
                if match:
                    amount, unit = float(match.group(1)), match.group(2)
                    row[slot] = ('ms', amount) if unit == 'ms' else ('ms', amount * 1000) if unit in ('s', '秒') else amount
                else:
                    row[slot] = None
        numeric_rows.append(row)
    scale, why = _unit_scale([{'_s': r['_s'] if not isinstance(r['_s'], tuple) else None,
                               '_e': r['_e'] if not isinstance(r['_e'], tuple) else None} for r in rows],
                             start_key, end_key)
    if clock_seen:
        notes.append('把「时:分:秒,毫秒」写法的时间换成了毫秒')
    if not already and any(_number(r['_s']) is not None for r in rows):
        notes.append(f'数字时间按{"毫秒" if scale == 1 else "秒"}换算（{why}）')

    def ms(raw):
        if isinstance(raw, tuple):
            return float(raw[1])
        number = _number(raw)
        return None if number is None else number * scale

    dropped_empty = dropped_time = swapped = filled = negative = rounded = 0
    cues = []
    for row in rows:
        text = row['text']
        if not isinstance(text, str) or not text.strip():
            dropped_empty += 1
            continue
        start, end, duration = ms(row['_s']), ms(row['_e']), ms(row['_d'])
        if start is None:
            dropped_time += 1
            continue
        if end is None and duration is not None and duration > 0:
            end = start + duration
        if end is None:
            filled += 1
        elif end < start:
            start, end = end, start
            swapped += 1
        if start < 0:
            negative += 1
            start = 0.0
        entry = row['entry']
        if already and (not float(start).is_integer() or (end is not None and not float(end).is_integer())):
            rounded += 1
        cues.append({'entry': entry, 'start': start, 'end': end, 'text': text})
    cues.sort(key=lambda cue: (cue['start'], cue['end'] if cue['end'] is not None else cue['start']))
    trimmed = 0
    for index, cue in enumerate(cues):
        nxt = cues[index + 1]['start'] if index + 1 < len(cues) else None
        if cue['end'] is None:
            cue['end'] = min(cue['start'] + DEFAULT_CUE_MS, nxt) if nxt is not None and nxt > cue['start'] else cue['start'] + DEFAULT_CUE_MS
        if cue['end'] - cue['start'] < 1:
            cue['end'] = cue['start'] + MIN_CUE_MS
            trimmed += 1
    if not cues:
        raise RepairError('字幕列表里没有一条同时有时间和文字的字幕')
    out_cues = []
    used = set()
    for number, cue in enumerate(cues, 1):
        entry = cue['entry']
        start, end = int(round(cue['start'])), int(round(cue['end']))
        if end <= start:
            end = start + MIN_CUE_MS
        ident = str(entry.get('id') or '').strip() or f'c{number:05d}'
        if ident in used:
            ident = f'{ident}-{number}'
        used.add(ident)
        skey, speaker = _pick(entry, _SPEAKER_KEYS)
        if isinstance(speaker, dict):
            speaker = speaker.get('name') or speaker.get('id') or ''
        speaker_id = str(entry.get('speaker_id') or (speaker if skey in ('speaker_id', 'spk') else '') or '').strip()
        speaker_name = str(speaker or '').strip() if not isinstance(speaker, (list, dict)) else ''
        row = {'id': ident, 'start_ms': start, 'end_ms': end, 'text': cue['text']}
        if speaker_id:
            row['speaker_id'] = speaker_id
        if speaker_name:
            row['speaker_name'] = speaker_name
        if already:
            for key, item in entry.items():                # an export's own extra fields stay
                if key not in row and key not in ('start_ms', 'end_ms', 'duration_ms'):
                    row[key] = item
            row['duration_ms'] = end - start
        out_cues.append(row)
    for count, words in ((dropped_empty, '去掉了 {} 条没有文字的字幕'), (dropped_time, '去掉了 {} 条没有开始时间的字幕'),
                         (swapped, '{} 条字幕的开始和结束时间颠倒了，已对调'), (filled, '{} 条字幕没有结束时间，按下一条开始补上'),
                         (negative, '{} 条字幕的时间是负数，改成从 0 开始'), (trimmed, '{} 条字幕开始等于结束，补成 0.3 秒'),
                         (rounded, '{} 条字幕的毫秒带小数，已取整')):
        if count:
            notes.append(words.format(count))
    order = [id(cue['entry']) for cue in cues]
    kept = set(order)
    if len(order) > 1 and [id(entry) for entry in found if id(entry) in kept] != order:
        notes.append('按开始时间重新排了顺序')
    payload: dict = {}
    if already:
        payload.update({key: item for key, item in value.items() if key != 'cues'})
    payload['schema_version'] = 1
    payload['kind'] = SUBTITLE_KIND
    if not payload.get('original_language') and language:
        payload['original_language'] = language
    payload['cues'] = out_cues
    return payload, notes


def import_check(path: Path) -> str:
    """'' when 「导入字幕」 reads ``path`` (the program's own importer), else why not."""
    try:
        from ..projects.subtitle_import import read_subtitles
        parsed = read_subtitles(Path(path))
    except Exception as exc:  # noqa: BLE001 - every refusal is the answer
        return str(exc) or type(exc).__name__
    return '' if getattr(parsed, 'rows', None) else '没有读取到有效字幕'


def subtitle_problems(value) -> list[str]:
    """Why 「导入字幕」 would refuse ``value`` as a 2ByteASR subtitle JSON ([] when it would take it)."""
    problems = []
    if not isinstance(value, dict):
        return ['最外层不是 { } 对象（软件要的是带 kind / schema_version / cues 的对象）']
    if value.get('kind') != SUBTITLE_KIND:
        problems.append(f'缺 "kind": "{SUBTITLE_KIND}"' if 'kind' not in value else f'kind 不是 {SUBTITLE_KIND}')
    if value.get('schema_version') != 1:
        problems.append('schema_version 不是 1')
    cues = value.get('cues')
    if not isinstance(cues, list):
        problems.append('没有 cues 列表')
        return problems
    bad = []
    for number, entry in enumerate(cues, 1):
        if not isinstance(entry, dict):
            bad.append(f'第 {number} 条不是对象')
            continue
        start, end, text = entry.get('start_ms'), entry.get('end_ms'), entry.get('text')
        if type(start) is not int or type(end) is not int:
            bad.append(f'第 {number} 条 start_ms / end_ms 不是整数毫秒')
        elif not 0 <= start < end:
            bad.append(f'第 {number} 条开始 {start} 不小于结束 {end}')
        elif not isinstance(text, str):
            bad.append(f'第 {number} 条 text 不是文字')
    if bad:
        problems.append(f'{len(bad)} 条字幕不合格：' + '；'.join(bad[:5]) + ('……' if len(bad) > 5 else ''))
    if not cues:
        problems.append('cues 是空的')
    return problems


def looks_project(value) -> bool:
    return isinstance(value, dict) and 'media' in value and 'cues' in value and 'project_id' in value


def project_problem(value) -> str:
    """'' when the program can build a project from ``value``, else why not."""
    try:
        import copy
        from ..projects.studio_project import SubtitleProject
        project = SubtitleProject.from_dict(copy.deepcopy(value))
        validate = getattr(project, 'validate', None)
        if callable(validate):
            validate()
    except Exception as exc:  # noqa: BLE001
        return str(exc) or type(exc).__name__
    return ''


# ---------------------------------------------------------------------------- reports
def _context_text(where: dict) -> str:
    lines = [f'  {number:>5} | {body}' for number, body in where['context']]
    for index, (number, _body) in enumerate(where['context']):
        if number == where['line']:
            lines.insert(index + 1, '        | ' + ' ' * max(0, where.get('caret', where['column']) - 1) + '^ 这里')
            break
    return '\n'.join(lines)


def diagnose_text(text: str, name: str = '这个 JSON') -> str:
    """What is wrong with ``text`` in words (read only)."""
    value, error = _strict(text)
    parts = []
    if error is not None:
        where = locate(text, error.pos)
        parts.append(f'「{name}」不是合格的 JSON：第 {where["line"]} 行第 {where["column"]} 列，{explain(error)}。')
        parts.append(_context_text(where))
        try:
            value, fixes = repair_text(text)
            parts.append('宽松读取能读出来，修复时会做：' + '；'.join(fixes[:12]))
        except RepairError as exc:
            parts.append(f'宽松读取也读不出来：{exc}')
            return '\n'.join(parts)
    else:
        parts.append(f'「{name}」的 JSON 语法没问题。')
    if looks_project(value):
        problem = project_problem(value)
        parts.append('这是 2ByteASR 工程文件；' + ('软件能读出工程结构。' if not problem else f'工程结构有问题：{problem}'))
        return '\n'.join(parts)
    found, where_cues = find_cues(value)
    if found is None:
        parts.append('里面没有带时间和文字的字幕列表，不是字幕 JSON。')
        return '\n'.join(parts)
    problems = subtitle_problems(value)
    if problems:
        parts.append(f'当作字幕看：有 {len(found)} 条带时间的字幕，但「导入字幕」不会收，因为：' + '；'.join(problems)
                     + '。用 repair_json 能改写成软件能导入的 2ByteASR 字幕 JSON。')
    else:
        parts.append(f'是 2ByteASR 字幕 JSON，{len(found)} 条字幕，格式合格，「导入字幕」能读。')
    return '\n'.join(parts)


def read_bytes(path: Path) -> bytes:
    size = path.stat().st_size
    if size > MAX_BYTES:
        raise RepairError(f'文件太大（{size // 1024 // 1024} MB），兔白只修 {MAX_BYTES // 1024 // 1024} MB 以内的 JSON')
    return path.read_bytes()


def diagnose_file(path: Path, shown: str = '') -> str:
    text, encoding = decode(read_bytes(path))
    head = f'（编码 {encoding}，{len(text)} 字）'
    return diagnose_text(text, shown or path.name) + '\n' + head


def output_path(path: Path) -> Path:
    stem = path.name[:-len(path.suffix)] if path.suffix else path.name
    suffix = path.suffix if path.suffix.casefold() in ('.json', '.2byteproj') else '.json'
    candidate = path.with_name(f'{stem}.修复{suffix}')
    number = 2
    while candidate.exists():
        candidate = path.with_name(f'{stem}.修复 ({number}){suffix}')
        number += 1
        if number > 999:
            raise RepairError('同名的修复文件太多了')
    return candidate


def repair_data(data: bytes, *, mode: str = 'auto', language: str = '') -> tuple[object, list[str], str]:
    """(fixed value, changes in words, kind: 'subtitle' / 'project' / 'plain')."""
    text, encoding = decode(data)
    changes = []
    if encoding not in ('utf-8',):
        changes.append(f'原文件编码是 {encoding}，改存为 UTF-8')
    value, fixes = repair_text(text)
    changes += fixes
    mode = (mode or 'auto').casefold()
    if mode not in ('auto', 'subtitle', 'plain'):
        mode = 'auto'
    if looks_project(value) and mode != 'subtitle':
        return value, changes, 'project'
    if mode == 'plain':
        return value, changes, 'plain'
    found, _where = find_cues(value)
    if found is None:
        if mode == 'subtitle':
            raise RepairError('里面没找到带时间和文字的字幕列表（要有开始时间和文字，例如 start/end/text）')
        return value, changes, 'plain'
    if not subtitle_problems(value) and mode == 'auto':
        # Already importable: only the syntax changed (if anything).
        return value, changes, 'subtitle'
    fixed, notes = to_subtitles(value, language=language)
    return fixed, changes + notes, 'subtitle'


def serialise(value, kind: str) -> bytes:
    indent = 2 if kind != 'project' else None
    text = json.dumps(value, ensure_ascii=False, indent=indent, allow_nan=False)
    return (text + '\n').encode('utf-8')


def verify(path: Path, kind: str, value) -> str:
    """'' when the written file reads back as expected, else why not."""
    try:
        again = json.loads(path.read_bytes().decode('utf-8'))
    except (ValueError, OSError) as exc:
        return f'写好的文件读回不是合格 JSON：{exc}'
    if again != value:
        return '写好的文件读回内容不一致'
    if kind == 'subtitle':
        refusal = import_check(path)
        return f'软件的「导入字幕」仍然不收：{refusal}' if refusal else ''
    if kind == 'project':
        problem = project_problem(again)
        return f'JSON 修好了，但工程结构仍有问题：{problem}' if problem else ''
    return ''


__all__ = ['RepairError', 'SUBTITLE_KIND', 'decode', 'diagnose_file', 'diagnose_text', 'explain', 'find_cues',
           'import_check', 'locate', 'output_path', 'read_bytes', 'repair_data', 'repair_text', 'serialise',
           'subtitle_problems', 'to_subtitles', 'verify']
