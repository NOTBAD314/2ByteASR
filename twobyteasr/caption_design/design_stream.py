"""Small read-only views of public design output. These are never generation inputs."""
from __future__ import annotations

import json
import re

from ..providers.provider_diagnostics import redact_diagnostics

TAIL = 4096
_COLOR = re.compile(r'#[a-fA-F0-9]{3,8}(?![\w-])')
_PRIVATE = re.compile(
    r'(?i)<\s*/?\s*(?:think(?:ing)?|analysis|reasoning)\b|'
    r'\b(?:thinking|reasoning(?:_content)?|api[_-]?key|password|cookie|authorization|'
    r'(?:access_|refresh_|id_)?token|secret|signature)["\x27\s\\]*[:=]|'
    r'\b(?:bearer\s|sk-|xai-|ghp_|glpat-|ya29\.|AIza|gsk_|LTAI)')
_CODE = re.compile(r'[<>{}]|```|===|2BYTE-|(?:^|\s)(?:var|function|const|let|import|return)\s|'
                   r'(?:url|calc|rgb|rgba|var)\(|(?<![\w-])[a-z-]{1,48}\s*:[^\n;]*;', re.I)
_FIELDS = ('preview','previews','raw_tail')


def receipt_state(value):
    """Strip only ephemeral view data. Leave artwork/renderer preview paths alone."""
    if isinstance(value, dict):
        transient = ('raw_tail' in value and 'output_chars' in value
                     and isinstance(value.get('preview'), dict) and 'previews' in value)
        return {k: receipt_state(v) for k, v in value.items() if not transient or k not in _FIELDS}
    if isinstance(value, (list, tuple)):
        return type(value)(receipt_state(v) for v in value)
    return value


def append_summary(previous, detail):
    # Redacting fragments individually would expose the value after a split
    # credential name. A suspect summary stays hidden for this provider call.
    if previous == '[已隐藏]':
        return previous
    text = detail if isinstance(detail, str) else str(redact_diagnostics(detail))
    if _PRIVATE.search(previous[-128:] + text):
        return '[已隐藏]'
    return (previous + _safe(text))[-12000:]


def _safe(text):
    if _PRIVATE.search(text):
        return '[已隐藏]'
    try:
        return redact_diagnostics(text)
    except (ValueError, TypeError, RecursionError):
        return '[已隐藏]'


def _natural(text, limit):
    text = text.strip()
    if not text or _CODE.search(text) or _PRIVATE.search(text):
        return ''
    return _safe(text).replace('\r\n','\n')[:limit]


def _colors(text):
    return list(dict.fromkeys(m.group() for m in _COLOR.finditer(text)
                              if len(m.group()) in (4,5,7,9)))[:8]


def _view(name='', text='', colors=()):
    name, text = _natural(name, 80), _natural(text, 1800)
    terms = re.split(r'[\s，。、；：,;:！!?？|+／/]+', _COLOR.sub('', text))
    keywords = list(dict.fromkeys(word for word in terms if 1 < len(word) <= 14))[:6]
    return dict(name=name, text=text, keywords=keywords, colors=list(colors) or _colors(name+' '+text))


def _decode(raw):
    # A delta can stop inside an escape, or between UTF-16 surrogate halves.
    try:
        value = json.loads('"' + raw + '"')
    except json.JSONDecodeError as error:
        if error.pos < len(raw) - 5:
            return ''
        try:
            value = json.loads('"' + raw[:raw.rfind('\\')] + '"')
        except json.JSONDecodeError:
            return ''
    return value.encode('utf8', 'ignore').decode('utf8')


class _Directions:
    """Read each character once, retaining only the two public strings per direction."""
    def __init__(self):
        self.stack = []
        self.rows = []
        self.envelope = {}
        self.is_array = False
        self.key = ''
        self.token = []
        self.quoted = self.escaped = self.value = False
        self.row = None

    def feed(self, text):
        for ch in text:
            if self.quoted:
                if self.escaped or ch != '"':
                    if len(self.token) < 11000:
                        self.token.append(ch)
                    self.escaped = not self.escaped and ch == '\\'
                    continue
                self.quoted = False
                if self.value:
                    if self.row is not None and self.key in ('name', 'design'):
                        self.row[self.key] = _decode(''.join(self.token))
                    self.key = ''
                else:
                    self.key = _decode(''.join(self.token[:80]))
                self.value = False
            elif ch == '"':
                self.quoted = True
                self.token.clear()
            elif ch == ':':
                self.value = True
            elif ch == ',':
                self.value = False
                self.key = ''
            elif ch in '{[':
                if len(self.stack) >= 48:
                    return
                self.stack.append((self.row, self.is_array))
                if ch == '[':
                    self.is_array = len(self.stack) == 1 or (len(self.stack) == 2 and self.key in ('candidates', 'directions', 'ideas'))
                    self.row = None
                elif self.is_array and len(self.rows) < 3:
                    self.row = {}
                    self.rows.append(self.row)
                elif len(self.stack) == 1:
                    self.row = self.envelope
                elif self.key != 'design_spec':
                    self.row = None
                if ch == '{':
                    self.is_array = False
                self.key = ''
                self.value = False
            elif ch in '}]' and self.stack:
                self.row, self.is_array = self.stack.pop()
                self.value = False
                self.key = ''

    def views(self):
        result = []
        for row in self.rows or [self.envelope]:
            fields = dict(row)
            if row is self.row and self.quoted and self.value and self.key in ('name', 'design'):
                fields[self.key] = _decode(''.join(self.token))
            if fields:
                result.append(_view(fields.get('name',''), fields.get('design','')))
        return result


class StreamPreview:
    """Batch deltas until an actual UI update. Never rescan an entire artifact."""
    def __init__(self):
        self.pending = []
        self.head = self.tail = self.overlap = ''
        self.colors = []
        self.directions = None
        self.blocked = False

    def add(self, delta):
        if not self.blocked:
            self.pending.append(delta)

    def snapshot(self):
        if self.pending:
            chunk = ''.join(self.pending)
            self.pending.clear()
            combined = self.overlap + chunk
            if _PRIVATE.search(combined):
                # Fail closed even if the start of a credential later leaves the tail.
                self.blocked = True
                self.head = self.tail = self.overlap = ''
                self.directions = None
                self.colors.clear()
            else:
                self.tail = (self.tail + chunk)[-TAIL-512:]
                self.overlap = combined[-128:]
                if len(self.colors) < 8:
                    for m in _COLOR.finditer(combined):
                        if m.end() < len(combined) and len(m.group()) in (4,5,7,9) and m.group() not in self.colors:
                            self.colors.append(m.group())
                            if len(self.colors) == 8:
                                break
                if self.directions is not None:
                    self.directions.feed(chunk)
                else:
                    before = self.head
                    self.head = (before + chunk)[:2048]
                    if re.match(r'^\s*(?:```(?:json)?\s*)?[\[{]', self.head, re.I):
                        self.directions = _Directions()
                        self.directions.feed(before + chunk)
        rows = self.directions.views() if self.directions else []
        if not rows and not self.blocked and self.head:
            text = '' if self.directions or self.head.lstrip().startswith(('<','=', '`','2BYTE')) else self.head
            colors = list(dict.fromkeys(self.colors + _colors(self.overlap)))[:8]
            view = _view(text=text, colors=colors)
            if view['text'] or colors:
                rows.append(view)
        return dict(previews=rows, preview=rows[-1] if rows else _view(),
                    raw_tail='[已隐藏]' if self.blocked else _safe(self.tail)[-TAIL:])
