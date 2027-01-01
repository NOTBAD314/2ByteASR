"""Batch partition and JSON parsing shared by grouping, terminology and correction."""
import json
import re

from ..recognition.pipeline_defaults import API_BATCH_MAX_CHARS, API_BATCH_MAX_CUES
from .text_rules import BOUNDARY_COHESION_TERMS, content_exact


def split_boundary_cohesion_term(left_text, right_text):
    """返回被两段从中间切开的确定词语；只影响分批，不修改文字。"""
    left = content_exact(left_text)
    right = content_exact(right_text)
    for term in sorted(BOUNDARY_COHESION_TERMS, key=len, reverse=True):
        term = content_exact(term)
        for offset in range(1, len(term)):
            if left.endswith(term[:offset]) and right.startswith(term[offset:]):
                return term
    return ""


def _rows_for_the_next_batch(current, item, max_cues, max_chars, spoken_on):
    """How many rows at the end of a full batch belong with the row after it."""
    rows = [*current, item]
    if spoken_on is not None:
        for count in range(min(4, len(current))):
            if not spoken_on(rows[-2 - count], rows[-1 - count]):
                if count and count < max_cues and sum(len(row.text) + 32 for row in rows[-1 - count:]) <= max_chars:
                    return count
                break
    return int(len(current) > 1 and bool(split_boundary_cohesion_term(current[-1].text, item.text)))


def split_items_for_api(items, max_cues=API_BATCH_MAX_CUES, max_chars=API_BATCH_MAX_CHARS, *, spoken_on=None):
    """``spoken_on(left, right)``: nobody pauses between these rows. A batch then ends up to three rows earlier, at a pause."""
    batches = []
    current = []
    current_chars = 0

    for item in items:
        cost = len(item.text) + 32
        if current and (
            len(current) >= max_cues
            or current_chars + cost > max_chars
        ):
            kept = len(current) - _rows_for_the_next_batch(current, item, max_cues, max_chars, spoken_on)
            batches.append(current[:kept])
            current = current[kept:]
            current_chars = sum(len(row.text) + 32 for row in current)
        current.append(item)
        current_chars += cost

    if current:
        batches.append(current)
    return batches


def _decode_json_value(content):
    """Decode one complete JSON value, tolerating fences and short prose.

    ``find('{')/rfind('}')`` loses nested objects and rejects valid top-level
    arrays.  ``raw_decode`` lets the JSON decoder determine the real boundary
    while still accepting providers that prepend a short explanation.
    """
    text_value = str(content or "").lstrip("\ufeff").strip()
    if not text_value:
        raise ValueError("模型没有返回 JSON。")
    from ..providers import response_json
    text_value = response_json.final_content(text_value)
    # Decode one external value, never rescue a child of a broken parent.
    decoder = response_json.decoder()
    first = re.search(r'[\[{"]', text_value)
    if first:
        start = first.start()
        value, end = decoder.raw_decode(text_value, start)
        if any(c in text_value[end:] for c in '{['):
            raise response_json.AmbiguousResponse("模型返回多个 JSON 候选。")
        if isinstance(value, str) and value.lstrip().startswith(("{", "[")):
            value = response_json.loads(value)
        if isinstance(value, (dict, list)):
            return value
    if "{" in text_value or "[" in text_value:
        raise ValueError("模型 JSON 解析失败：响应不完整或格式损坏。")
    raise ValueError("模型没有返回 JSON。")


def extract_json_object_text(content):
    """从模型输出中提取完整 JSON 值的文本（兼容旧调用名）。"""
    value = _decode_json_value(content)
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def parse_qwen_object(content):
    data = _decode_json_value(content)
    if isinstance(data, dict):
        return data
    # A few OpenAI-compatible gateways ignore the requested object mode and
    # return the obvious schema array.  Coerce only unambiguous shapes; all
    # downstream schema validation remains in charge of the actual fields.
    if isinstance(data, list):
        if all(isinstance(item, dict) and "id" in item for item in data):
            return {"cues": data}
        if all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in data):
            return {"boundaries": data}
        if all(isinstance(item, dict) and {"from", "to"}.issubset(item) for item in data):
            return {"mappings": data}
    raise ValueError("模型 JSON 顶层类型不符合对象契约。")


def parse_qwen_json(content):
    data = parse_qwen_object(content)
    items = data.get("cues")
    if not isinstance(items, list):
        raise ValueError("模型 JSON 中缺少 cues 数组。")
    return items
