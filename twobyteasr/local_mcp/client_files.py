"""Add or remove one server entry in another program's config, as a text edit (2026-12-23).

The config belongs to the user and to their AI client, so it is never
re-serialized: comments, order, spacing, trailing commas and line endings stay
as they are, and only the characters of our own entry change. JSON (with or
without comments) and TOML are both read here by small span-keeping readers,
because the standard library of Python 3.10 has no TOML reader and no JSON
reader that knows where a value sits in the text.

The promise is checked, not assumed: after every edit the new text is parsed
again and must equal the old content plus (or minus) our entry. Anything else,
an unreadable file or a layout this module does not edit raises
``ConfigError`` before a byte is written; the page then offers the copy.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from json.decoder import JSONDecodeError, scanstring


class ConfigError(Exception):
    """The client's config file cannot be changed safely (left untouched)."""


class ParseError(ValueError):
    def __init__(self, message: str, text: str, at: int):
        self.line = text.count("\n", 0, max(0, at)) + 1
        super().__init__(f"{message}（第 {self.line} 行）")


# --------------------------------------------------------------------- JSON
@dataclass
class _Node:
    start: int
    end: int = 0
    value: object = None
    members: list = field(default_factory=list)      # objects: (key, key start, value node)

    def child(self, key):
        found = [m for m in self.members if m[0] == key]
        return found[-1] if found else None


_JSON_LITERAL = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?|true|false|null")
_JSON_BLANK = re.compile(r"[ \t\r\n]*")


class _Json:
    def __init__(self, text: str, comments: bool):
        self.text, self.comments = text, comments

    def skip(self, i: int) -> int:
        text = self.text
        while True:
            i = _JSON_BLANK.match(text, i).end()
            if self.comments and text.startswith("//", i):
                i = text.find("\n", i)
                i = len(text) if i < 0 else i
            elif self.comments and text.startswith("/*", i):
                end = text.find("*/", i + 2)
                if end < 0:
                    raise ParseError("注释没有结束", text, i)
                i = end + 2
            else:
                return i

    def string(self, i: int):
        if self.text[i:i + 1] != '"':
            raise ParseError("缺少引号", self.text, i)
        try:
            return scanstring(self.text, i + 1, True)
        except JSONDecodeError as exc:
            raise ParseError("字符串写法有误", self.text, exc.pos) from exc

    def value(self, i: int, depth: int = 0) -> _Node:
        text = self.text
        if depth > 200:
            raise ParseError("嵌套太深", text, i)
        i = self.skip(i)
        node, first = _Node(i), text[i:i + 1]
        if first == '"':
            node.value, node.end = self.string(i)
            return node
        if first not in ("{", "["):
            match = _JSON_LITERAL.match(text, i)
            if not match:
                raise ParseError("看不懂的内容", text, i)
            node.value, node.end = json.loads(match.group()), match.end()
            return node
        is_object, close = first == "{", "}" if first == "{" else "]"
        node.value = {} if is_object else []
        i = self.skip(i + 1)
        while text[i:i + 1] != close:
            if is_object:
                at = i
                key, i = self.string(i)
                i = self.skip(i)
                if text[i:i + 1] != ":":
                    raise ParseError("缺少冒号", text, i)
                item = self.value(i + 1, depth + 1)
                if key in node.value:
                    raise ParseError(f"“{key}”写了两次", text, at)
                node.members.append((key, at, item))
                node.value[key] = item.value
            else:
                item = self.value(i, depth + 1)
                node.value.append(item.value)
            i = self.skip(item.end)
            if text[i:i + 1] == ",":
                i = self.skip(i + 1)
                if text[i:i + 1] == close and not self.comments:
                    raise ParseError("最后一项后面多了逗号", text, i)
            elif text[i:i + 1] != close:
                raise ParseError("缺少逗号或括号", text, i)
        node.end = i + 1
        return node


def _json_root(text: str, comments: bool) -> tuple[_Json, _Node]:
    reader = _Json(text, comments)
    root = reader.value(0)
    rest = reader.skip(root.end)
    if rest != len(text):
        raise ParseError("后面还有多余的内容", text, rest)
    if not isinstance(root.value, dict):
        raise ParseError("内容不是 JSON 对象", text, 0)
    return reader, root


def _line_indent(text: str, at: int) -> str:
    start = text.rfind("\n", 0, at) + 1
    return re.match(r"[ \t]*", text[start:at]).group()


def _own_line(text: str, at: int) -> bool:
    return not text[text.rfind("\n", 0, at) + 1:at].strip(" \t")


def _json_member(key: str, value, indent: str, unit: str, newline: str) -> str:
    body = json.dumps(value, ensure_ascii=False, indent=unit or None)
    return f"{json.dumps(key, ensure_ascii=False)}: " + body.replace("\n", newline + indent)


def _json_insert(reader: _Json, node: _Node, key: str, value, unit: str, newline: str) -> tuple[str, str]:
    """``node``'s text with one member more at its end, and the member as written."""
    text, close = reader.text, node.end - 1
    outer = _line_indent(text, node.start)
    if not node.members:
        inner = outer + unit
        kept = text[node.start + 1:close].rstrip(" \t\r\n")      # a comment may end in a wide space
        member = _json_member(key, value, inner, unit, newline)
        return text[:node.start + 1] + kept + newline + inner + member + newline + outer + text[close:], member
    _name, first_at, _item = node.members[0]
    last = node.members[-1][2]
    tail = text[last.end:close]
    kept = tail.rstrip(" \t\r\n")
    # A trailing comma is somebody's style: ours gets one too, so taking it out gives the same text back.
    trailing = text.startswith(",", reader.skip(last.end))
    comma, end = ("", ",") if trailing else (",", "")
    if _own_line(text, first_at):
        inner = _line_indent(text, first_at)
        member = _json_member(key, value, inner, unit, newline)
        return text[:last.end] + comma + kept + newline + inner + member + end + tail[len(kept):] + text[close:], member
    member = _json_member(key, value, "", "", newline)      # a one-line object stays on one line
    gap = newline if "//" in kept else " "
    return text[:last.end] + comma + kept + gap + member + end + tail[len(kept):] + text[close:], member


def json_set(text: str, group: str, key: str, value: dict, *, comments: bool) -> tuple[str, str]:
    """(new text, the member as written) with ``group[key] = value``."""
    newline = "\r\n" if "\r\n" in text else "\n"
    if not text.strip():
        member = _json_member(key, value, "    ", "  ", newline)
        return (f'{{{newline}  {json.dumps(group)}: {{{newline}    {member}{newline}  }}{newline}}}{newline}', member)
    reader, root = _json_root(text, comments)
    unit = next((_line_indent(text, at) for _k, at, _n in root.members if _own_line(text, at)), "") or "  "
    held = root.child(group)
    if held is None:
        new, _written = _json_insert(reader, root, group, {key: value}, unit, newline)
        reader, root = _json_root(new, comments)
        _k, at, item = root.child(group)[2].child(key)
        return new, new[at:item.end]
    servers = held[2]
    if not isinstance(servers.value, dict):
        raise ParseError(f"{group} 不是对象", text, servers.start)
    present = servers.child(key)
    if present is None:
        return _json_insert(reader, servers, key, value, unit, newline)
    _k, at, item = present
    inner = _line_indent(text, at) if _own_line(text, at) else ""
    member = _json_member(key, value, inner, unit if _own_line(text, at) else "", newline)
    return text[:at] + member + text[item.end:], member


def json_remove(text: str, group: str, key: str, *, comments: bool) -> str:
    reader, root = _json_root(text, comments)
    servers = root.child(group)[2]
    index = next(i for i, m in enumerate(servers.members) if m[0] == key)
    _k, start, item = servers.members[index]
    end = item.end
    after = reader.skip(end)
    has_comma = text[after:after + 1] == ","
    if has_comma:
        end = after + 1
    if _own_line(text, start):                      # take the whole line(s), not the neighbours'
        line_end = re.compile(r"[ \t]*(\r?\n|$)").match(text, end)
        if line_end:
            start, end = text.rfind("\n", 0, start) + 1, line_end.end()
    elif has_comma:
        end = re.compile(r"[ \t]*").match(text, end).end()
    if index and not has_comma:                     # ours was the last one: its separator goes too
        previous = servers.members[index - 1][2].end
        comma = reader.skip(previous)
        between = text[comma + 1:start]
        return text[:previous] + text[previous:comma] + (between if between.strip(" \t") else "") + text[end:]
    return text[:start] + text[end:]


# --------------------------------------------------------------------- TOML
_TOML_BARE = re.compile(r"[A-Za-z0-9_-]+")
_TOML_SCALAR = re.compile(
    r"true|false|[+-]?(?:inf|nan)|0x[0-9A-Fa-f_]+|0o[0-7_]+|0b[01_]+"
    r"|\d{4}-\d\d-\d\d(?:[Tt ]\d\d:\d\d(?::\d\d(?:\.\d+)?)?(?:[Zz]|[+-]\d\d:\d\d)?)?|\d\d:\d\d(?::\d\d(?:\.\d+)?)?"
    r"|[+-]?\d[\d_]*(?:\.\d[\d_]*)?(?:[eE][+-]?\d[\d_]*)?")
_TOML_ESCAPE = re.compile(r'\\(?:([btnfre"\\])|x([0-9A-Fa-f]{2})|u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8}))')
_TOML_ESCAPES = {"b": "\b", "t": "\t", "n": "\n", "f": "\f", "r": "\r", "e": "\x1b", '"': '"', "\\": "\\"}


class _Closed(dict):
    """An inline table: TOML does not let anything be added to it later."""


@dataclass
class _Table:
    path: tuple
    start: int                                   # of the header line
    end: int                                     # just after the last line that belongs to it
    keys: list = field(default_factory=list)     # (relative path, line start, value start, value end, line end)


class _Toml:
    """Enough TOML to read a config completely and to know where each key sits."""

    def __init__(self, text: str):
        self.text, self.data = text, {}
        self.tables = [_Table((), 0, 0)]
        self._defined = set()
        self._arrays = set()
        self._read()

    def fail(self, message: str, at: int):
        raise ParseError(message, self.text, at)

    def blank(self, i: int, lines: bool = False) -> int:
        text = self.text
        while True:
            i = re.compile(r"[ \t\r\n]*" if lines else r"[ \t]*").match(text, i).end()
            if lines and text[i:i + 1] == "#":
                i = text.find("\n", i)
                i = len(text) if i < 0 else i
            else:
                return i

    def line_end(self, i: int) -> int:
        """Only a comment may follow on this line; returns the start of the next one."""
        i = self.blank(i)
        if self.text[i:i + 1] == "#":
            stop = self.text.find("\n", i)
            return len(self.text) if stop < 0 else stop + 1
        match = re.compile(r"\r?\n|$").match(self.text, i)
        if not match or (not match.group() and i != len(self.text)):
            self.fail("这一行后面有多余的内容", i)
        return match.end()

    def string(self, i: int):
        text, quote = self.text, self.text[i]
        if text.startswith(quote * 3, i):
            begin = i + 3
            begin = re.compile(r"\r?\n").match(text, begin).end() if re.compile(r"\r?\n").match(text, begin) else begin
            stop = begin
            while True:
                stop = text.find(quote * 3, stop)
                if stop < 0:
                    self.fail("多行字符串没有结束", i)
                slashes = len(text[begin:stop]) - len(text[begin:stop].rstrip("\\"))
                if quote == '"' and slashes % 2:
                    stop += 1
                    continue
                break
            while text.startswith(quote, stop + 3) and stop - begin < len(text) and text[stop + 3:stop + 4] == quote:
                stop += 1                        # up to two quotes may touch the closing ones
            raw, end = text[begin:stop], stop + 3
            if quote == '"':
                raw = re.sub(r"\\[ \t]*\r?\n[ \t\r\n]*", "", raw)
        else:
            stop = i + 1
            while text[stop:stop + 1] not in (quote, "", "\n"):
                stop += 2 if quote == '"' and text[stop] == "\\" else 1
            if text[stop:stop + 1] != quote:
                self.fail("字符串没有结束", i)
            raw, end = text[i + 1:stop], stop + 1
        if quote == "'":
            return raw, end
        rest = _TOML_ESCAPE.sub("", raw)
        if "\\" in rest:
            self.fail("字符串里有不认识的转义", i)

        def unescape(match):
            if match.group(1):
                return _TOML_ESCAPES[match.group(1)]
            code = int(match.group(2) or match.group(3) or match.group(4), 16)
            if code > 0x10FFFF:
                self.fail("字符串里有不认识的转义", i)
            return chr(code)
        return _TOML_ESCAPE.sub(unescape, raw), end

    def key(self, i: int) -> tuple[tuple, int]:
        parts = []
        while True:
            i = self.blank(i)
            if self.text[i:i + 1] in ('"', "'") and not self.text.startswith(self.text[i] * 3, i):
                part, i = self.string(i)
            else:
                match = _TOML_BARE.match(self.text, i)
                if not match:
                    self.fail("键名写法有误", i)
                part, i = match.group(), match.end()
            parts.append(part)
            i = self.blank(i)
            if self.text[i:i + 1] != ".":
                return tuple(parts), i
            i += 1

    def value(self, i: int, depth: int = 0):
        text, first = self.text, self.text[i:i + 1]
        if depth > 100:
            self.fail("嵌套太深", i)
        if first in ('"', "'"):
            return self.string(i)
        if first == "[":
            items, i = [], self.blank(i + 1, True)
            while text[i:i + 1] != "]":
                item, i = self.value(i, depth + 1)
                items.append(item)
                i = self.blank(i, True)
                if text[i:i + 1] == ",":
                    i = self.blank(i + 1, True)
                elif text[i:i + 1] != "]":
                    self.fail("数组缺少逗号或括号", i)
            return items, i + 1
        if first == "{":
            table, i = {}, self.blank(i + 1, True)
            while text[i:i + 1] != "}":
                path, i = self.key(i)
                if text[i:i + 1] != "=":
                    self.fail("缺少等号", i)
                item, i = self.value(self.blank(i + 1), depth + 1)
                self.put(table, path, item, i)
                i = self.blank(i, True)
                if text[i:i + 1] == ",":
                    i = self.blank(i + 1, True)
                elif text[i:i + 1] != "}":
                    self.fail("内联表缺少逗号或括号", i)
            return _Closed(table), i + 1
        match = _TOML_SCALAR.match(text, i)
        if not match or re.compile(r"[A-Za-z0-9_.+:-]").match(text, match.end()):
            self.fail("看不懂的值", i)
        token = match.group()
        if token in ("true", "false"):
            return token == "true", match.end()
        try:
            return int(token.replace("_", ""), 0 if token[:2] in ("0x", "0o", "0b") else 10), match.end()
        except ValueError:
            return ("raw", token), match.end()

    def put(self, table: dict, path: tuple, value, at: int) -> None:
        for part in path[:-1]:
            table = table.setdefault(part, {})
            if not isinstance(table, dict) or isinstance(table, _Closed):
                self.fail(f"“{part}”已经有别的内容", at)
        if path[-1] in table:
            self.fail(f"“{path[-1]}”写了两次", at)
        table[path[-1]] = value

    def _header(self, i: int):
        text = self.text
        array = text.startswith("[[", i)
        path, end = self.key(i + (2 if array else 1))
        if not text.startswith("]]" if array else "]", end):
            self.fail("表头缺少括号", end)
        target = self.data
        for depth, part in enumerate(path[:-1], 1):
            target = target.setdefault(part, {})
            if isinstance(target, list) and path[:depth] in self._arrays:
                target = target[-1]
            if not isinstance(target, dict) or isinstance(target, _Closed):
                self.fail(f"“{part}”不能再加内容", i)
        last = path[-1]
        if array:
            rows = target.setdefault(last, [])
            if not isinstance(rows, list) or (rows and path not in self._arrays):
                self.fail(f"“{last}”已经有别的内容", i)
            self._arrays.add(path)
            self._defined = {p for p in self._defined if p[:len(path)] != path}
            rows.append({})
            current = rows[-1]
        else:
            current = target.setdefault(last, {})
            if not isinstance(current, dict) or isinstance(current, _Closed) or path in self._defined:
                self.fail(f"“{'.'.join(path)}”写了两次", i)
            self._defined.add(path)
        return path, current, self.line_end(end + (2 if array else 1))

    def _read(self) -> None:
        text, i, current = self.text, 0, self.data
        while True:
            line = i
            i = self.blank(i)
            if i >= len(text):
                return
            if text[i] == "#" or text[i] in "\r\n":
                i = self.line_end(i)
                continue
            if text[i] == "[":
                path, current, i = self._header(i)
                self.tables.append(_Table(path, line, i))
                continue
            path, i = self.key(i)
            if text[i:i + 1] != "=":
                self.fail("缺少等号", i)
            begin = self.blank(i + 1)
            value, end = self.value(begin)
            self.put(current, path, value, line)
            i = self.line_end(end)
            self.tables[-1].keys.append((path, line, begin, end, i))
            self.tables[-1].end = i


def _toml_key(key: str) -> str:
    return key if _TOML_BARE.fullmatch(key) else json.dumps(key, ensure_ascii=False)


def _toml_value(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{_toml_key(k)} = {_toml_value(v)}" for k, v in value.items()) + " }"
    if isinstance(value, (list, tuple)):
        if len(value) == 2 and value[0] == "raw":
            return value[1]
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return str(value)


def toml_block(group: str, key: str, value: dict, newline: str = "\n") -> str:
    lines = [f"[{_toml_key(group)}.{_toml_key(key)}]"] + [f"{_toml_key(k)} = {_toml_value(v)}" for k, v in value.items()]
    return newline.join(lines) + newline


def _toml_tables(document: _Toml, group: str, key: str) -> list[_Table]:
    return [t for t in document.tables if t.path[:2] == (group, key)]


def toml_set(text: str, group: str, key: str, value: dict) -> tuple[str, str]:
    newline = "\r\n" if "\r\n" in text else "\n"
    document = _Toml(text)
    held = document.data.get(group)
    if held is not None and (not isinstance(held, dict) or isinstance(held, _Closed)):
        raise ConfigError(f"{group} 写在一行里，兔白不改这种写法")
    if key not in (held or {}):
        block = toml_block(group, key, value, newline)
        gap = "" if not text.strip() else newline if text.endswith("\n") else newline * 2
        return text + gap + block, block
    own = next((t for t in document.tables if t.path == (group, key)), None)
    if own is None or len([t for t in _toml_tables(document, group, key) if t.path[2:3] == ("env",)]):
        raise ConfigError(f"{group}.{key} 用了兔白不改的写法")
    present, edits, fresh = held[key], [], []
    for name in {**present, **value}:
        spot = [k for k in own.keys if k[0] == (name,)]
        if present.get(name) == value.get(name) and (name in present) == (name in value):
            continue
        if name in present and not spot:
            raise ConfigError(f"{group}.{key}.{name} 用了兔白不改的写法")
        if name not in value:
            edits.append((spot[0][1], spot[0][4], ""))
        elif spot:
            edits.append((spot[0][2], spot[0][3], _toml_value(value[name])))
        else:
            fresh.append(f"{_toml_key(name)} = {_toml_value(value[name])}{newline}")
    if fresh:
        at = own.keys[-1][4] if own.keys else own.end
        lead = "" if text[:at].endswith("\n") else newline
        edits.append((at, at, lead + "".join(fresh)))
    for start, end, new in sorted(edits, reverse=True):
        text = text[:start] + new + text[end:]
    return text, toml_block(group, key, value, newline)


def toml_remove(text: str, group: str, key: str) -> str:
    document = _Toml(text)
    tables = _toml_tables(document, group, key)
    if not any(t.path == (group, key) for t in tables):
        raise ConfigError(f"{group}.{key} 用了兔白不改的写法")
    for table in reversed(tables):
        start, end = table.start, table.end
        before, after = text[:start], text[end:]
        blank = re.search(r"(?:\r?\n)([ \t]*\r?\n)$", before)
        if blank and (not after or re.match(r"[ \t]*\r?\n", after)):   # the blank line written with it
            before = before[:blank.start(1)]
        text = before + after
    return text


# ------------------------------------------------------------------ one door
def parse(text: str, kind: str) -> dict:
    """``kind``: json (strict), jsonc (comments and trailing commas) or toml."""
    if not text.strip():
        return {}
    if kind == "toml":
        return _Toml(text).data
    try:                                         # the C reader first: the page asks every second
        value = json.loads(text)
    except ValueError as exc:
        if kind == "json":
            raise ParseError("不是有效的 JSON", text, getattr(exc, "pos", 0)) from exc
        return _json_root(text, True)[1].value
    if not isinstance(value, dict):
        raise ParseError("内容不是 JSON 对象", text, 0)
    return value


def set_entry(text: str, kind: str, group: str, key: str, value: dict) -> tuple[str, str]:
    """(new text, our entry as written). ConfigError when the edit is not provably safe."""
    try:
        wanted = dict(parse(text, kind))
        wanted[group] = {**(wanted.get(group) or {}), key: value}
        new, written = (toml_set(text, group, key, value) if kind == "toml"
                        else json_set(text, group, key, value, comments=kind == "jsonc"))
        safe = parse(new, kind) == wanted
    except (ParseError, RecursionError) as exc:
        raise ConfigError(str(exc)) from exc
    if not safe:
        raise ConfigError("没法只改这一项而不动别的内容")
    return new, written


def remove_entry(text: str, kind: str, group: str, key: str) -> str:
    try:
        wanted = dict(parse(text, kind))
        servers = dict(wanted.get(group) or {})
        servers.pop(key, None)
        wanted[group] = servers
        new = toml_remove(text, group, key) if kind == "toml" else json_remove(text, group, key, comments=kind == "jsonc")
        left = parse(new, kind)
        safe = {**left, group: left.get(group) or {}} == wanted     # TOML drops an empty group with its last table
    except (ParseError, RecursionError) as exc:
        raise ConfigError(str(exc)) from exc
    if not safe:
        raise ConfigError("没法只移除这一项而不动别的内容")
    return new


__all__ = ["ConfigError", "ParseError", "parse", "remove_entry", "set_entry", "toml_block"]
