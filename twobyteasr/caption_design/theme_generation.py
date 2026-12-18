"""Generate one editable v1 theme, without touching the timeline or filesystem."""
from __future__ import annotations

import json

from ..timeline.agent_handoff import HandoffError, preflight_theme
from .web_theme import WEB_THEME_SCHEMA, WEB_THEME_VERSION


def _closed(**properties):
    return dict(type="object", properties=properties, required=list(properties), additionalProperties=False)


_STRING = {"type": "string"}
_NUMBER = {"type": "number"}
SCHEMA = _closed(
    schema={"type": "string", "enum": [WEB_THEME_SCHEMA]},
    version={"type": "integer", "enum": [WEB_THEME_VERSION]},
    name=_STRING, concept=_STRING, cueHtml=_STRING, cueCss=_STRING,
    palette=_closed(primary=_STRING, text=_STRING),
    appearance=_closed(fontSize=_NUMBER, color=_STRING, strokeColor=_STRING, strokeWidth=_NUMBER),
)

LAYOUT = """宿主掌管 .wt-cue，禁止给它写 left/top/right/bottom/transform/margin。
把字幕条放在自己的 .bar 内，如 .bar{position:absolute;left:50%;bottom:7%;transform:translateX(-50%);max-width:86%}。
文字用 font-family:var(--wt-font),sans-serif;font-size:var(--wt-size)，长句换行。
主色克制，文字和背景要有对比。颜色 #RRGGBB，字号 16–200，描边宽 0–30。
动画必须可随时间轴跳转，定位层与动画层分开，按字幕时长 var(--wt-dur) 播放有限次，禁止脚本和外部资源。"""
SYSTEM = """你是动效字幕设计师，只返回一个完整 JSON 对象，严格使用以下结构，勿写 Markdown。
{"schema":"2byte.web-visual-theme","version":1,"name":"墨蓝","concept":"轻盈的深色字幕条",
"palette":{"primary":"#182B47","text":"#FFFFFF"},
"appearance":{"fontSize":54,"color":"#FFFFFF","strokeColor":"#101620","strokeWidth":2},
"cueHtml":"<div class='bar'><span class='txt'>{{text}}</span></div>","cueCss":"请在这里实现完整 CSS"}
cueHtml 保留 {{text}} 或 {{words}}。修改时只返回示例列出的字段，其余旧字段由宿主保留。
""" + LAYOUT


def generate_theme(provider, prompt, current=None, *, cancel_check=None, progress=None):
    """Only malformed output is repaired. Transport errors never retry here."""
    current = preflight_theme(current) if current is not None else {}
    messages = [{"role": "system", "content": SYSTEM},
                {"role": "user", "content": json.dumps({"request": prompt, "current": current}, ensure_ascii=False)}]
    for attempt in range(3):
        if cancel_check and cancel_check():
            raise InterruptedError("已取消生成主题")
        if progress:
            progress({"message": f"修正主题 {attempt}/2" if attempt else "生成字幕主题"})
        raw = provider.complete(messages, stage="caption_theme", json_schema=SCHEMA,
                                response_format={"type": "json_object"}, max_tokens=8192,
                                temperature=0.6, timeout=(10, 120), cancel_check=cancel_check,
                                structured_retry_system_prompt=SYSTEM)
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
            if not isinstance(data, dict):
                raise HandoffError("webTheme 必须为 JSON 对象")
            from jsonschema import Draft202012Validator
            errors = ["webTheme" + "".join(f".{key}" for key in e.path) + ": " + e.message[:240]
                      for e in Draft202012Validator(SCHEMA).iter_errors(data)]
            if errors:
                raise HandoffError(errors)
            for key in ("appearance", "palette"):
                data[key] = {**current.get(key, {}), **data[key]}
            result = {**current, **data}
            result.pop("id", None)
            return {"theme": preflight_theme(result), "repairs": attempt, "applied": False}
        except (ValueError, TypeError) as error:
            problems = getattr(error, "problems", [f"webTheme JSON: {error}"])
            if attempt == 2:
                raise HandoffError(problems) from error
            messages = messages[:2] + [{"role": "user", "content": json.dumps({
                "previous": raw, "errors": problems,
                "request": "按字段修复上一版，保留设计和动作，返回完整 JSON。"}, ensure_ascii=False)}]
