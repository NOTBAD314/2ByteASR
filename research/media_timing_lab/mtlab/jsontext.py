"""JSON that can be read and compared: one line per record instead of one per number."""
from __future__ import annotations

import json


def dump(data, depth: int = 2) -> str:
    return _lines(data, depth, '') + '\n'


def _lines(data, depth, pad) -> str:
    flat = json.dumps(data, ensure_ascii=False, default=str)
    if not depth or not isinstance(data, (dict, list, tuple)) or len(flat) + len(pad) < 120:
        return flat
    inner = pad + ' '
    if isinstance(data, dict):
        rows = [f'{inner}{json.dumps(str(k), ensure_ascii=False)}: {_lines(v, depth - 1, inner)}' for k, v in data.items()]
        return '{\n' + ',\n'.join(rows) + f'\n{pad}}}'
    return '[\n' + ',\n'.join(inner + _lines(v, depth - 1, inner) for v in data) + f'\n{pad}]'
