"""Review notes in the active recognition context and per-batch capture."""
from contextlib import contextmanager
import threading

from .run_context import get_runtime_context
from ..subtitle_rules.text_cleanup import clean_subtitle_text


_REVIEW_ITEM_LOCAL = threading.local()


def _active_review_items():
    return getattr(_REVIEW_ITEM_LOCAL, "items", get_runtime_context().review_items)


def extend_review_items(items):
    _active_review_items().extend(items or [])


@contextmanager
def capture_review_items():
    """Isolate review messages produced by one concurrent stage or API batch."""
    previous = getattr(_REVIEW_ITEM_LOCAL, "items", None)
    captured = []
    _REVIEW_ITEM_LOCAL.items = captured
    try:
        yield captured
    finally:
        if previous is None:
            try:
                del _REVIEW_ITEM_LOCAL.items
            except AttributeError:
                pass
        else:
            _REVIEW_ITEM_LOCAL.items = previous


def resolve_review_items(*, categories, segment_ids):
    """Remove pre-polish review notes only for segments successfully adjudicated."""
    category_set = {str(item) for item in categories}
    id_set = {int(item) for item in segment_ids}
    if not category_set or not id_set:
        return 0
    runtime_items = get_runtime_context().review_items
    before = len(runtime_items)
    runtime_items[:] = [
        item
        for item in runtime_items
        if not (
            str(item.get("category") or "") in category_set
            and int(item.get("segment_id") or -1) in id_set
        )
    ]
    return before - len(runtime_items)


_REVIEW_SEVERITIES = {"error", "warning", "review", "info", "debug"}
_REVIEW_CATEGORY_SEVERITY = {
    "校对回退": "warning",
    "断句回退": "warning",
    "主力转写提前结束": "warning",
    "时间轴模型失败": "warning",
    "Whisper失败": "warning",
    "漏句回退": "warning",
    "多模型文本冲突": "review",
    "多模型争议": "review",
    "低置信度": "review",
    "ASR分歧": "review",
    "说话人重叠": "review",
    "疑似重复": "review",
    "显示过短": "review",
    "阅读较快": "review",
    "边界待看": "review",
    "孤立实义单字": "review",
    "Qwen骨架缺口": "info",
    "时间锚覆盖低": "info",
    "句首VAD校准": "debug",
    "MOSS重叠副本去重": "debug",
    "临时说话人找回": "info",
    "FireRed-LLM跳过": "info",
    "成片省略语气词": "info",
    "单字护栏回滚": "info",
}


def review_item_severity(item_or_category, priority=1):
    if isinstance(item_or_category, dict):
        explicit = str(item_or_category.get("severity") or "").lower()
        if explicit in _REVIEW_SEVERITIES:
            return explicit
        category = str(item_or_category.get("category") or "")
        priority = int(item_or_category.get("priority", priority) or priority)
    else:
        category = str(item_or_category or "")
    if category in _REVIEW_CATEGORY_SEVERITY:
        return _REVIEW_CATEGORY_SEVERITY[category]
    return "review" if int(priority) >= 2 else "info"


def add_review_item(
    timestamp,
    category,
    detail,
    text="",
    priority=1,
    severity=None,
    **diagnostics,
):
    resolved_severity = str(severity or "").lower()
    if resolved_severity not in _REVIEW_SEVERITIES:
        resolved_severity = review_item_severity(category, priority)
    item = {
        "timestamp": max(0.0, float(timestamp)),
        "category": str(category),
        "detail": str(detail),
        "text": clean_subtitle_text(text) if text else "",
        "priority": int(priority),
        "severity": resolved_severity,
    }
    for key, value in diagnostics.items():
        if key not in item:
            item[str(key)] = value
    _active_review_items().append(
        item
    )
