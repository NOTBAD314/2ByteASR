"""Typed JSON boundaries. Error summaries never contain model/user text."""
from collections.abc import Mapping
import json
import re


def object_value(value, path='$', *, pairs=False):
    if isinstance(value, str):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', value.strip())
        try:
            value = json.loads(text)
        except json.JSONDecodeError:
            raise ValueError(f'{path}: expected JSON object; received str (length={len(value)})') from None
    if isinstance(value, Mapping):
        return dict(value)
    if pairs and isinstance(value, (list, tuple)):
        result = {}
        for index, item in enumerate(value):
            if not isinstance(item, (list, tuple)) or len(item) != 2 or not isinstance(item[0], str):
                raise ValueError(f'{path}[{index}]: expected [string key, value]; received {type(item).__name__}')
            if item[0] in result:
                raise ValueError(f'{path}[{index}]: duplicate key')
            result[item[0]] = item[1]
        return result
    size = f' (length={len(value)})' if isinstance(value, (list, tuple, str)) else ''
    raise ValueError(f'{path}: expected object; received {type(value).__name__}{size}')


def response_object(raw, path='$'):
    """Accept one object or typed JSONL with exactly one terminal result.

    Progress/warnings cannot become content, and arbitrary lists are not maps.
    """
    if not isinstance(raw, str):
        return object_value(raw, path)
    try:
        return object_value(raw, path)
    except ValueError as original:
        lines = raw.strip().splitlines()
        if len(lines) < 2:
            raise original
        finals = []
        for index, line in enumerate(lines):
            packet = object_value(line, f'{path}.jsonl[{index}]')
            kind = packet.get('type', packet.get('event'))
            if kind in {'progress', 'warning', 'thread.started', 'turn.started', 'turn.completed'}:
                continue
            if kind in {'result', 'final', 'response.completed'}:
                finals.append(packet.get('result', packet.get('response', packet.get('data'))))
            elif kind == 'item.completed' and isinstance(packet.get('item'), Mapping):
                if packet['item'].get('type') == 'agent_message':
                    finals.append(packet['item'].get('text'))
            elif kind is None and index == len(lines)-1:
                # Some text transports emit progress JSONL followed by the
                # unwrapped final theme object. Only the last line qualifies.
                finals.append(packet)
            else:
                raise ValueError(f'{path}.jsonl[{index}]: unsupported message type') from None
        if len(finals) != 1:
            raise ValueError(f'{path}: expected one final JSONL result; received {len(finals)}') from None
        return object_value(finals[0], path+'.result')
