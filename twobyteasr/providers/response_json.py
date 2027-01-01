"""JSON objects at model response boundaries must have a single reading."""
import json
import re

from ..storage.half_characters import whole


class AmbiguousResponse(ValueError):
    """Never retry by selecting another key, nested object or strict-tool path."""


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            # The decoder has already unescaped the keys. Do not log model data.
            raise AmbiguousResponse('模型 JSON 含有重复字段，无法确定唯一结果。')
        result[key] = value
    return result


def _invalid_number(_):
    raise AmbiguousResponse('模型 JSON 含有非法数字。')


def decoder():
    return json.JSONDecoder(object_pairs_hook=unique_object, parse_constant=_invalid_number)


def loads(text):
    return json.loads(text, object_pairs_hook=unique_object, parse_constant=_invalid_number)


_THOUGHT = re.compile(r"<(/?)(think|thinking|reasoning)\s*>", re.IGNORECASE)


def reasoning_markup(value):
    return isinstance(value, str) and _THOUGHT.search(value) is not None


def final_content(content):
    """Only a completed, leading reasoning block can precede a separate answer.

    Do not scan a JSON string for model delimiters: verbatim subtitle text
    and code examples may contain literal tags.
    """
    value = content.lstrip("\ufeff").strip()
    pos = 0
    while True:
        tag = _THOUGHT.match(value, pos)
        if tag is None:
            break
        close = _THOUGHT.search(value, tag.end())
        if (tag[1] or not close or not close[1] or close[2].lower() != tag[2].lower()):
            raise AmbiguousResponse("模型推理标记不完整，未取得独立正文。")
        pos = close.end()
        while pos < len(value) and value[pos].isspace():
            pos += 1
    answer = value[pos:]
    # A permissive JSON extractor may otherwise find a complete example
    # inside an unterminated thought, even after a prose prefix.
    opening = re.search(r'[\[{"]', answer)
    if not answer or reasoning_markup(answer[:opening.start()] if opening else answer):
        raise AmbiguousResponse("只有推理内容，没有可采用的独立正文。")
    return answer


def subtitle_content(text):
    """Unwrap a single final answer without mining reasoning or repairing truncation."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("没有收到字幕正文。")
    answer = final_content(text)
    fence = chr(96) * 3
    if answer.startswith(fence) or answer.endswith(fence):
        lines = answer.splitlines()
        if (len(lines) < 3 or lines[0].strip().casefold() not in {fence, fence + "json"}
                or lines[-1].strip() != fence):
            raise ValueError("字幕 JSON 代码块没有完整返回。")
        answer = "\n".join(lines[1:-1]).strip()
    return answer


def subtitle_object(text):
    """Only the requested object is authoritative, including for local chat services."""
    try:
        obj = loads(subtitle_content(text))
    except RecursionError as exc:
        raise ValueError("字幕回复层数过多。") from exc
    if not isinstance(obj, dict):
        raise ValueError("字幕回复必须为一个 JSON 对象。")
    return obj


def http_json(response):
    """Read the original bytes before a client can discard duplicate keys."""
    raw = getattr(response, "content", None)
    if isinstance(raw, (str, bytes, bytearray)):
        return whole(loads(raw))        # a whole reply; one piece of a stream may end inside an emoji
    return whole(response.json())


def task_identifier(payload, *, expected=None, aliases=("task_id",)):
    """A reply cannot select a different remote task via a duplicate or alias."""
    if not isinstance(payload, dict):
        raise AmbiguousResponse("任务回执不是对象。")
    supplied = [payload[key] for key in aliases if key in payload]
    if expected is not None and not supplied:
        # Some poll endpoints identify the job only in the URL.
        return expected
    if not supplied or any(type(v) not in (str, int) or not str(v).strip() for v in supplied):
        raise AmbiguousResponse("任务回执缺少有效任务编号。")
    value = str(supplied[0])
    if any(str(v) != value for v in supplied) or (expected is not None and value != str(expected)):
        raise AmbiguousResponse("任务回执编号不一致。")
    return value


def check_review_ids(value, expected):
    """Check ownership before recording the answer or rewriting legacy aliases."""
    from .ai_providers import AIProviderError

    checked = value.get('checked_ids') if isinstance(value, dict) else None
    if checked != list(expected) or any(type(key) is not int for key in checked):
        raise AIProviderError('校对检查回执缺失、重复、调序或含有未知 ID。', category='coverage_mismatch')
    flat = 'edits' in value
    if flat and 'cues' in value:
        raise AIProviderError('校对同时返回两种修改列表。', category='ambiguous_response')
    rows = value.get('edits' if flat else 'cues')
    if not isinstance(rows, list):
        raise AIProviderError('校对缺少修改列表。', category='structured_schema_error')
    allowed = set(expected)
    seen = set()
    for row in rows:
        # In flat format several edits can refer to the same cue.
        ids = [row[k] for k in ('id', 'cue_id') if k in row] if isinstance(row, dict) else []
        if (not ids or any(type(key) is not int or key != ids[0] for key in ids)
                or ids[0] not in allowed or (not flat and ids[0] in seen)):
            raise AIProviderError('校对返回缺失、冲突或未知的字幕 ID。', category='semantic_validation')
        seen.add(ids[0])
