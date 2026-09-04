"""Web visual themes: AI-authored HTML+CSS subtitle skins for Remotion.

A web theme is a *declarative* document — structure (whitelisted HTML),
styling (CSS) and time-scrubbed CSS animations.  It carries no executable
code: the fixed runtime in ``renderer/src/components/WebThemeSubtitle.tsx``
substitutes the cue placeholders, injects the project's text-appearance
tokens as CSS variables and drives every CSS animation through the Web
Animations ``currentTime`` so renders are deterministic per frame.

Contract (v1)
-------------
Placeholders inside ``cue_html``:
  ``{{text}}``    escaped cue text (newlines become <br>)
  ``{{words}}``   per-character ``<span class="wt-w">…</span>`` for staggered
                   reveals (CJK-friendly)
  ``{{speaker}}`` escaped speaker label (empty string when absent)

Required CSS variables consumed by the theme (injected by the runtime):
  ``--wt-font/-size/-color/-weight/-slant``        project text appearance
  ``--wt-stroke/-stroke-w/-stroke2/-stroke2-w``    outline layers
  ``--wt-w/--wt-h/--wt-u``                         stage size and scaled unit
  ``--wt-dur``                                     cue duration in seconds
  ``--wt-t``                                       cue-relative time in seconds
  ``--wt-at``                                      absolute stage time in seconds

Animation scrubbing: the runtime pauses every animation inside the stage and
sets ``animation.currentTime`` each frame (stage-scoped animations advance
with absolute time, cue-scoped with cue-relative time), which makes plain CSS
keyframes — including infinite loops and negative delays — deterministic for
both still previews and ProRes export.
"""

from __future__ import annotations

import copy
import json
import os
import re
from dataclasses import dataclass, field
from html import escape as html_escape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any, Iterable, Mapping


WEB_THEME_SCHEMA = "2byte.web-visual-theme"
WEB_THEME_VERSION = 1

_MAX_HTML_CHARS = 8192
_MAX_CSS_CHARS = 32768
_MAX_HTML_NODES = 400
_PLACEHOLDER_RE = re.compile(r"\{\{\s*(text|words|speaker|translation)\s*\}\}")

# Structural tags only; styling lives in the CSS sections.  SVG gives the AI
# gradients, shapes and filters without scripting or external references.
_ALLOWED_TAGS: frozenset[str] = frozenset({
    "div", "span", "p", "br", "i", "b", "em", "strong",
    "svg", "g", "defs", "mask", "clipPath", "pattern", "linearGradient",
    "radialGradient", "stop", "filter", "feGaussianBlur", "feColorMatrix",
    "feOffset", "feBlend", "feTurbulence", "feDisplacementMap", "feFlood",
    "feComposite", "path", "circle", "rect", "ellipse", "line", "polyline",
    "polygon", "text",
})
_VOID_TAGS: frozenset[str] = frozenset({"br", "stop", "circle", "rect", "ellipse", "line", "path", "polygon", "polyline"})

_ALLOWED_ATTRS: frozenset[str] = frozenset({
    "class",
    # SVG geometry / paint.  Values are checked for forbidden substrings.
    "d", "cx", "cy", "r", "rx", "ry", "x", "y", "width", "height", "viewBox",
    "points", "transform", "fill", "stroke", "stroke-width", "stroke-linecap",
    "stroke-linejoin", "stroke-dasharray", "stroke-dashoffset", "opacity",
    "fill-opacity", "stroke-opacity", "offset", "stop-color", "stop-opacity",
    "x1", "y1", "x2", "y2", "gradientUnits", "patternUnits", "patternTransform",
    "preserveAspectRatio", "mask", "clip-path", "filter", "font-size",
    "font-family", "text-anchor", "font-weight", "letter-spacing",
    "stdDeviation", "flood-color", "flood-opacity", "in", "in2", "result",
    "values", "type", "mode", "dx", "dy", "baseFrequency", "numOctaves",
    "scale", "xChannelSelector", "yChannelSelector", "operator",
})
_FORBIDDEN_ATTR_VALUE_TOKENS: tuple[str, ...] = (
    "javascript:", "url(http", "url(https", "url('//", 'url("//', "<", ">",
)
_FORBIDDEN_CSS_TOKENS: tuple[str, ...] = (
    "@import", "expression(", "behavior:", "-moz-binding", "javascript:",
    "url(data:", "url(http", "url(https", "url('//", 'url("//', "</",
)


class WebThemeValidationError(ValueError):
    """Raised when a theme document violates the v1 contract."""


def sanitize_html(source: str, *, section: str) -> str:
    """Rebuild HTML with a tag/attribute whitelist; comments are dropped."""
    text = str(source or "").strip()
    if not text:
        raise WebThemeValidationError(f"{section} HTML 不能为空")
    if len(text) > _MAX_HTML_CHARS:
        raise WebThemeValidationError(
            f"{section} HTML 超过 {_MAX_HTML_CHARS} 字符上限"
        )

    class _Rebuilder(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.parts: list[str] = []
            self.depth = 0
            self.nodes = 0

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            self._emit(tag, attrs, self_closing=False)

        def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            self._emit(tag, attrs, self_closing=True)

        def _emit(self, tag: str, attrs: list[tuple[str, str | None]], *, self_closing: bool) -> None:
            if tag not in _ALLOWED_TAGS and tag not in {name.casefold() for name in _ALLOWED_TAGS}:
                raise WebThemeValidationError(
                    f"{section} HTML 含不允许的标签 <{tag}>（白名单：结构与 SVG）"
                )
            self.nodes += 1
            if self.nodes > _MAX_HTML_NODES:
                raise WebThemeValidationError(f"{section} HTML 节点数超过 {_MAX_HTML_NODES}")
            keep: list[str] = []
            for name, value in attrs:
                if name not in _ALLOWED_ATTRS:
                    continue
                cleaned = str(value if value is not None else "").strip()
                lowered = cleaned.casefold()
                if any(token in lowered for token in _FORBIDDEN_ATTR_VALUE_TOKENS):
                    raise WebThemeValidationError(
                        f"{section} HTML 属性 {name} 含禁止的值：{cleaned[:80]}"
                    )
                keep.append(name + '="' + cleaned.replace("&", "&amp;").replace('"', "&quot;") + '"')
            attributes = (" " + " ".join(keep)) if keep else ""
            if tag in _VOID_TAGS or self_closing:
                self.parts.append(f"<{tag}{attributes}/>")
            else:
                self.depth += 1
                self.parts.append(f"<{tag}{attributes}>")

        def handle_endtag(self, tag: str) -> None:
            # html.parser 会把标签名小写化：白名单里的 SVG 驼峰标签
            # （linearGradient/clipPath…）必须同样 casefold 匹配，否则闭合
            # 标签被跳过 → depth 泄漏 → 误报"未闭合标签"（二十七轮实测）。
            allowed = _ALLOWED_TAGS | {name.casefold() for name in _ALLOWED_TAGS}
            if tag in _VOID_TAGS or tag not in allowed:
                return
            self.depth = max(0, self.depth - 1)
            self.parts.append(f"</{tag}>")

        def handle_data(self, data: str) -> None:
            self.parts.append(
                str(data)
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )

    rebuilder = _Rebuilder()
    try:
        rebuilder.feed(text)
        rebuilder.close()
    except WebThemeValidationError:
        raise
    except Exception as exc:  # malformed markup
        raise WebThemeValidationError(f"{section} HTML 解析失败：{exc}") from exc
    if rebuilder.depth != 0:
        raise WebThemeValidationError(f"{section} HTML 存在未闭合标签")
    return "".join(rebuilder.parts)


def sanitize_css(source: str, *, section: str) -> str:
    """Reject CSS with external references or scripting hooks."""
    text = str(source or "").strip()
    if not text:
        raise WebThemeValidationError(f"{section} CSS 不能为空")
    if len(text) > _MAX_CSS_CHARS:
        raise WebThemeValidationError(f"{section} CSS 超过 {_MAX_CSS_CHARS} 字符上限")
    comments = re.compile(r"/\*.*?\*/", re.DOTALL)
    cleaned = comments.sub(" ", text)
    lowered = cleaned.casefold()
    for token in _FORBIDDEN_CSS_TOKENS:
        if token in lowered:
            raise WebThemeValidationError(
                f"{section} CSS 含禁止结构 {token!r}（禁止外链/脚本钩子）"
            )
    if "url(" in lowered and not re.search(r"url\(\s*#", lowered):
        raise WebThemeValidationError(f"{section} CSS 仅允许 url(#内部引用)")
    return text


_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")

# 十九轮：AI 常把 {{words}} 再包一层 .wt-w——运行时替换后变成嵌套双重渲染
# （外层+内层都套渐变/描边/逐字动画），文字糊成一团。直接拒收。
_WORDS_WRAPPER_RE = re.compile(
    r"<[a-zA-Z]+[^>]*class\s*=\s*[\"'][^\"']*\bwt-w\b[^\"']*[\"'][^>]*>\s*\{\{\s*words\s*\}\}",
)


def _reject_words_wrapper(cue_html: str) -> None:
    if _WORDS_WRAPPER_RE.search(cue_html or ""):
        raise WebThemeValidationError(
            "{{words}} 必须直接放在行容器里，不能再包进 .wt-w span（会嵌套双重渲染糊字）"
        )


# 二十一轮：CONCEPT=承诺清单的机械化——概念里每个 `.classname` 标注都必须
# 真的出现在 stage/cue HTML 里（"只写不做=未完成"从口号变成校验）。
_CONCEPT_CLASS_RE = re.compile(r"\.([a-zA-Z][a-zA-Z0-9_-]{1,40})")

# 二十一轮：舞台层不得有不透明全屏背景——视频可见性优先。只查全幅表面
# （.wt-stage/html/body/:root）的 background 声明，启发式覆盖最常见的翻车形态
# （模型给舞台刷白灰渐变=整个视频被盖住）。
_STAGE_SURFACE_RE = re.compile(
    r"(?:^|\})\s*(\.wt-stage|html|body|:root)\s*\{[^}]*\}",
    re.DOTALL,
)
_OPAQUE_BG_RE = re.compile(
    r"background(?:-color)?\s*:\s*[^;]*?(?:"
    r"#[0-9a-fA-F]{6}(?![0-9a-fA-F]{2})"       # #RRGGBB（无 alpha=不透明）
    r"|#[0-9a-fA-F]{8}"                          # #RRGGBBAA 后面再判 alpha
    r"|rgb\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)"    # rgb() 无 alpha
    r")",
)


def _reject_opaque_stage_surface(stage_css: str) -> None:
    for block in _STAGE_SURFACE_RE.finditer(stage_css or ""):
        body = block.group(0)
        for hit in _OPAQUE_BG_RE.finditer(body):
            value = hit.group(0)
            hex8 = re.search(r"#[0-9a-fA-F]{8}", value)
            if hex8 is not None:
                alpha = int(hex8.group(0)[7:9], 16) / 255.0
                if alpha < 0.35:
                    continue
            raise WebThemeValidationError(
                "舞台层（.wt-stage/html/body）不得有不透明全屏背景——视频画面必须可见；"
                f"纹理/氛围请用低透明度叠加（当前：{value[:60]}）"
            )


_GENERIC_PROMISE_CLASSES = {
    "wt-w", "wt-cue", "wt-stage", "line", "tag", "plate", "card", "box",
    "text", "face", "wrap",
}
_PLATE_HINTS = ("plate", "card", "box", "bar", "board", "case", "cabinet", "hud")
_GLASS_WORDS = ("玻璃", "glass", "透明框", "半透明框")


def _reject_thin_scene(document: "WebThemeDocument") -> None:
    """二十二轮：承诺核验管"写了的"，管不了"写太少"——最低场景丰富度。

    ≥4 个具体物件类（排除 wt-w/tag/line/plate 等通用名），且其中 ≥2 个
    的 CSS 规则带 infinite（持续动效：卷轴滚动/灯牌闪烁/机柜灯…）。
    """
    concept = str(document.concept or "")
    promised = [
        name for name in dict.fromkeys(_CONCEPT_CLASS_RE.findall(concept))
        if name.lower() not in _GENERIC_PROMISE_CLASSES
    ]
    if len(promised) < 4:
        raise WebThemeValidationError(
            f"场景物件太少（{len(promised)} 个具体物件，至少 4 个）：CONCEPT 需要"
            "至少承诺 4 个场景物件类（如 卷轴 .reel / 机柜 .cabinet / 灯牌 .marquee /"
            " 帽子 .hat），每个都有 DOM 与动画"
        )
    css_all = document.stage_css + "\n" + document.cue_css
    looping = 0
    for name in promised:
        # 该类的规则块里是否有 infinite 动画（含选择器本体或后代）
        for block in re.findall(r"[^{}]*\." + re.escape(name) + r"[^{}]*\{[^}]*\}", css_all):
            if "infinite" in block:
                looping += 1
                break
    if looping < 2:
        raise WebThemeValidationError(
            f"持续动效太少（{looping}/≥2 个物件带 infinite 循环动画）：卷轴滚动/"
            "灯牌闪烁/机柜灯等物件应有各自的 infinite 动画"
        )


def _reject_washed_out_plate(document: "WebThemeDocument", instruction: str) -> None:
    """二十二轮：字幕框/状态条要结实——透明规则只针对舞台全屏层。"""
    context = f"{instruction} {document.concept}"
    if any(word in context for word in _GLASS_WORDS):
        return  # 用户点名玻璃/透明框效果
    for block in re.findall(r"[^{}]*\{[^}]*\}", document.cue_css):
        selector = block.split("{", 1)[0]
        if not any(hint in selector.lower() for hint in _PLATE_HINTS):
            continue
        for hit in re.finditer(r"background(?:-color)?\s*:\s*rgba?\(([^)]*)\)", block):
            parts = [part.strip() for part in hit.group(1).split(",")]
            if len(parts) == 4:
                try:
                    alpha = float(parts[3])
                except ValueError:
                    continue
                if alpha < 0.55:
                    raise WebThemeValidationError(
                        "字幕框/状态条底板太透（rgba alpha "
                        f"{alpha:.2f} < 0.55）——透明规则只针对舞台全屏层；"
                        "字幕框应当结实可读（除非用户点名玻璃效果）"
                    )


def _reject_looping_text_layers(document: "WebThemeDocument") -> None:
    """二十四轮：时间轴铁律——字幕文字层不得 infinite，字幕框氛围循环要慢。

    用户实测"字幕 3 秒而动画 1 秒=连续重复 3 次"的机制面根因之一是模型把
    入场/文字动画写成 infinite 短周期循环。规则：
    - ``.wt-text`` / ``.wt-w`` 选择器的规则块禁止任何 infinite；
    - ``.wt-cue`` 直挂 infinite 仅允许慢周期（≥2.5s，呼吸/漂浮类氛围）。
    """
    for block in re.findall(r"[^{}]*\{[^}]*\}", document.cue_css or ""):
        if "infinite" not in block:
            continue
        selector = block.split("{", 1)[0]
        is_text = ".wt-text" in selector or ".wt-w" in selector
        is_cue = ".wt-cue" in selector and not is_text
        if not (is_text or is_cue):
            continue
        if is_text:
            raise WebThemeValidationError(
                "字幕文字层（.wt-text/.wt-w）动画不得 infinite——入场/出场/逐字都"
                "是一次性动画；持续氛围放在场景物件（灯珠/筹码/帽子…）上"
            )
        for decl in re.finditer(r"animation\s*:[^;]*infinite[^;]*", block):
            duration = re.search(r"([\d.]+)s", decl.group(0))
            if duration is None or float(duration.group(1)) < 2.5:
                raise WebThemeValidationError(
                    "字幕框（.wt-cue）直挂的 infinite 动画必须是慢周期（≥2.5s，"
                    "呼吸/漂浮类）——短周期循环在字幕时长内反复重播（用户实测"
                    "'3 秒字幕重复 3 次'）；入场/出场用一次性动画"
                )


def _require_dur_anchored_exit(document: "WebThemeDocument") -> None:
    """二十四轮：出场必须锚定字幕时长——cue_css 引用 var(--wt-dur)。"""
    if "var(--wt-dur)" not in (document.cue_css or ""):
        raise WebThemeValidationError(
            "CUE_CSS 必须用 var(--wt-dur) 锚定出场（animation-delay: "
            "calc(var(--wt-dur) - Ns)）——否则出场时机与字幕时长脱节"
        )


def _reject_flat_plate(document: "WebThemeDocument", instruction: str) -> None:
    """二十七轮：字幕底板禁止平涂——必须有渐变/纹理材质。

    用户实测（死亡搁浅主题）："很简单的字幕框和描边颜色，单调且难看"——
    平涂 rgba 底板+描边就是全部观感，装置再多家底也是"一个框"。底板
    （plate 类选择器）的 background 声明里必须出现 gradient。玻璃/透明框
    点名豁免（与 二十二轮 washed-out 门同款豁免词）。
    """
    context = f"{instruction} {document.concept}"
    if any(word in context for word in _GLASS_WORDS):
        return
    for block in re.findall(r"[^{}]*\{[^}]*\}", document.cue_css or ""):
        selector = block.split("{", 1)[0]
        if not any(hint in selector.lower() for hint in _PLATE_HINTS):
            continue
        # 只检查底板本体（简单选择器）：后代/伪元素规则（如 .plate .screw::after
        # 这类小零件）常合法地用平涂色，不该被门拦。先 strip 再判（选择器与
        # 花括号之间的空白不算后代组合器）。
        selector = selector.strip()
        if " " in selector or "::" in selector or ">" in selector:
            continue
        body = block.split("{", 1)[1]
        for hit in re.finditer(r"background(?:-image)?\s*:\s*([^;}]+)", body):
            value = hit.group(1)
            if "gradient" in value:
                break
        else:
            # 该块有 background 声明但无渐变 → 平涂底板。
            if "background" in body:
                raise WebThemeValidationError(
                    "字幕底板（plate 类）背景禁止平涂纯色——必须用渐变"
                    "（linear/radial/conic）或 repeating-* 微纹理叠出材质"
                    "（深-中-亮 ≥3 档明度），否则整个画面只是'一个描边框'"
                    "（用户实测单调难看）。用户点名玻璃效果时才可通透平涂"
                )


def _reject_unbalanced_css(document: "WebThemeDocument") -> None:
    """二十五轮：CSS 括号必须配对——一个未闭合的 ``calc(`` 会把后续声明整段
    吞掉（用户实测：死亡搁浅主题 .wt-w 少一个右括号 → animation 被吞 →
    文字永远 opacity:0 隐形）。剥离注释后按段落计数配对。
    """
    for section, css in (("STAGE_CSS", document.stage_css), ("CUE_CSS", document.cue_css)):
        clean = re.sub(r"/\*.*?\*/", "", str(css or ""), flags=re.S)
        for open_ch, close_ch in (("{", "}"), ("(", ")")):
            depth = 0
            first_line = -1
            for index, ch in enumerate(clean):
                if ch == open_ch:
                    depth += 1
                    if first_line < 0:
                        first_line = clean.count("\n", 0, index) + 1
                elif ch == close_ch:
                    depth -= 1
            if depth != 0:
                raise WebThemeValidationError(
                    f"{section} 的 {open_ch}{close_ch} 括号不配对"
                    f"（差 {depth} 个 {close_ch}，首个 {open_ch} 约在第 {first_line} 行）"
                    "——未闭合的括号会让浏览器把后续声明整段丢弃（如 animation 被吞"
                    "=元素永久隐形）。请逐个检查 calc()/translateY()/clip-path() 的闭合"
                )


def validate_generated_theme(
    document: "WebThemeDocument", *, instruction: str = "",
) -> "WebThemeDocument":
    """生成期硬门（二十一轮+二十二轮+二十四轮+二十五轮）。

    只在 AI 生成/修改主题后调用——存量工程与内置金样例不做追溯（否则
    旧主题连重套都会被拒，破坏用户数据）。
    """
    _reject_opaque_stage_surface(document.stage_css)
    _reject_unfulfilled_promises(document)
    _reject_thin_scene(document)
    _reject_washed_out_plate(document, instruction)
    _reject_looping_text_layers(document)
    _require_dur_anchored_exit(document)
    _reject_flat_plate(document, instruction)
    _reject_unbalanced_css(document)
    return document


def _reject_unfulfilled_promises(document: "WebThemeDocument") -> None:
    concept = str(document.concept or "")
    promised = _CONCEPT_CLASS_RE.findall(concept)
    if not promised:
        raise WebThemeValidationError(
            "CONCEPT 必须给每个点名物件标注实现它的类名（例：老虎机三格卷轴 .reel；"
            "红黑筹码堆 .chips）——类名会与 HTML 对照核验"
        )
    html_all = f"{document.stage_html} {document.cue_html}"
    css_all = f"{document.stage_css} {document.cue_css}"
    missing = [
        name for name in dict.fromkeys(promised)
        if name not in html_all and name not in css_all
    ]
    if missing:
        raise WebThemeValidationError(
            "CONCEPT 点名的物件未实现（承诺清单核验失败）：" + ", ".join(f".{n}" for n in missing[:6])
        )


def _clean_palette(payload: Mapping[str, Any] | None) -> dict[str, str]:
    data = dict(payload or {})
    palette: dict[str, str] = {}
    for key in ("primary", "secondary", "background", "accent", "text"):
        raw = str(data.get(key) or "").strip()
        if raw and not _HEX_COLOR_RE.match(raw):
            raise WebThemeValidationError(
                f"palette.{key} 必须是 #RRGGBB 颜色，收到 {raw[:20]!r}"
            )
        palette[key] = raw
    if not palette.get("primary") or not palette.get("text"):
        raise WebThemeValidationError("palette 至少需要 primary 与 text 两个 #RRGGBB 颜色")
    return palette


# Theme-owned text-appearance design intent (2026-09-02 十八轮)：主题自带
# 字体栈/文字颜色/描边，优先于工程快照（快照只补缺）。全部键可缺省。
_DEFAULT_APPEARANCE: dict[str, Any] = {
    "fontFamily": '"Microsoft YaHei UI", "PingFang SC", sans-serif',
    "fontSize": 58,
    "bold": True,
    "italic": False,
    "color": "#FFFFFF",
    "strokeColor": "#000000",
    "strokeWidth": 3.0,
    "stroke2Color": "#000000",
    "stroke2Width": 0.0,
    "letterSpacing": 0.0,
}
_APPEARANCE_FONT_MAX = 160


def _clean_appearance(payload: Mapping[str, Any] | None) -> dict[str, Any]:
    """Validate the optional theme-owned appearance block (all keys optional)."""
    data = payload if isinstance(payload, Mapping) else {}
    appearance: dict[str, Any] = {}
    family = str(data.get("fontFamily") or "").strip()
    if family:
        if len(family) > _APPEARANCE_FONT_MAX or any(
            token in family.casefold()
            for token in ("javascript:", "url(", "@import", "<", ">")
        ):
            raise WebThemeValidationError("appearance.fontFamily 含非法字体栈")
        appearance["fontFamily"] = family
    for key, low, high in (
        ("fontSize", 16.0, 200.0),
        ("strokeWidth", 0.0, 30.0),
        ("stroke2Width", 0.0, 30.0),
        ("letterSpacing", -8.0, 40.0),
    ):
        if key not in data:
            continue
        try:
            value = float(data.get(key))
        except (TypeError, ValueError):
            raise WebThemeValidationError(f"appearance.{key} 必须是数字")
        appearance[key] = min(high, max(low, value))
    for key in ("bold", "italic"):
        if key in data:
            appearance[key] = bool(data.get(key))
    for key in ("color", "strokeColor", "stroke2Color"):
        raw = str(data.get(key) or "").strip()
        if not raw:
            if key in data:
                appearance[key] = ""
            continue
        if not _HEX_COLOR_RE.match(raw):
            raise WebThemeValidationError(
                f"appearance.{key} 必须是 #RRGGBB 颜色，收到 {raw[:20]!r}"
            )
        appearance[key] = raw
    return appearance


def effective_appearance(
    theme: Mapping[str, Any] | None,
    fallback: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Merge appearance tokens theme-first: theme design wins, fallback gaps.

    ``fallback`` is the project text-appearance snapshot (or preview
    defaults). Keys the theme does not pin keep the fallback value, so
    pre-appearance themes render exactly as before.
    """
    merged: dict[str, Any] = dict(_DEFAULT_APPEARANCE)
    if fallback is not None:
        for key in _DEFAULT_APPEARANCE:
            if key in fallback and fallback.get(key) not in (None, ""):
                merged[key] = fallback.get(key)
    own = theme.get("appearance") if isinstance(theme, Mapping) else None
    own = own if isinstance(own, Mapping) else {}
    for key in _DEFAULT_APPEARANCE:
        if key in own and own.get(key) not in (None, ""):
            merged[key] = own.get(key)
    return merged


@dataclass
class WebThemeDocument:
    """Validated, sanitized web visual theme."""

    name: str
    concept: str = ""
    palette: dict[str, str] = field(default_factory=dict)
    stage_html: str = ""
    stage_css: str = ""
    cue_html: str = ""
    cue_css: str = ""
    notes: str = ""
    appearance: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> "WebThemeDocument":
        self.name = str(self.name or "").strip()[:80]
        if not self.name:
            raise WebThemeValidationError("主题缺少 name")
        self.concept = str(self.concept or "").strip()[:600]
        self.notes = str(self.notes or "").strip()[:600]
        self.palette = _clean_palette(self.palette)
        self.appearance = _clean_appearance(self.appearance)
        self.stage_html = sanitize_html(self.stage_html, section="stage")
        self.stage_css = sanitize_css(self.stage_css, section="stage")
        self.cue_html = sanitize_html(self.cue_html, section="cue")
        self.cue_css = sanitize_css(self.cue_css, section="cue")
        if not _PLACEHOLDER_RE.search(self.cue_html):
            raise WebThemeValidationError(
                "cue_html 必须包含 {{text}} 或 {{words}} 占位符"
            )
        _reject_words_wrapper(self.cue_html)
        for token in ("var(--wt-font",):
            # 二十轮：--wt-color 不再强制（theme-first 下主题可自带完整配色；
            # 曾把 Grok 富创意首版拒掉——模型用自带金色渐变+var(--wt-stroke)
            # 完全合法）。字体耦合仍必须：外观调整入口靠它。
            if token not in self.cue_css:
                raise WebThemeValidationError(
                    f"cue_css 必须通过 {token}…) 消费字体 token（颜色 token 可选：主题可自带配色）"
                )
        return self

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "schema": WEB_THEME_SCHEMA,
            "version": WEB_THEME_VERSION,
            "name": self.name,
            "concept": self.concept,
            "palette": dict(self.palette),
            "stageHtml": self.stage_html,
            "stageCss": self.stage_css,
            "cueHtml": self.cue_html,
            "cueCss": self.cue_css,
            "notes": self.notes,
        }
        if self.appearance:
            payload["appearance"] = dict(self.appearance)
        return payload

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "WebThemeDocument":
        if not isinstance(payload, Mapping):
            raise WebThemeValidationError("web theme 根必须是对象")
        if str(payload.get("schema") or WEB_THEME_SCHEMA) != WEB_THEME_SCHEMA:
            raise WebThemeValidationError(
                f"web theme schema 不受支持：{payload.get('schema')!r}"
            )
        version = int(payload.get("version") or WEB_THEME_VERSION)
        if version != WEB_THEME_VERSION:
            raise WebThemeValidationError(f"web theme 版本不受支持：{version}")
        return cls(
            name=str(payload.get("name") or ""),
            concept=str(payload.get("concept") or ""),
            palette=dict(payload.get("palette") or {}),
            stage_html=str(payload.get("stageHtml") or payload.get("stage_html") or ""),
            stage_css=str(payload.get("stageCss") or payload.get("stage_css") or ""),
            cue_html=str(payload.get("cueHtml") or payload.get("cue_html") or ""),
            cue_css=str(payload.get("cueCss") or payload.get("cue_css") or ""),
            notes=str(payload.get("notes") or ""),
            appearance=dict(payload.get("appearance") or {}),
        ).validate()

    def clone(self) -> "WebThemeDocument":
        return WebThemeDocument.from_dict(self.to_dict())

    def native_mirror_style(self) -> dict[str, Any]:
        """Appearance fallback values for mpv ASS / native mirror styles."""
        palette = self.palette
        own = self.appearance or {}
        family = str(own.get("fontFamily") or "")
        # The mirror wants ONE family name (ASS/libass has no stack syntax):
        # take the first entry of the theme's stack.
        if family:
            family = family.split(",")[0].strip().strip('"').strip("'")
        mirror: dict[str, Any] = {
            "primary_color": own.get("color") or palette.get("text") or "#FFFFFF",
            "outline_color": (
                own.get("strokeColor")
                or palette.get("primary") or "#000000"
            ),
            "outline_width": 3,
            "outline2_color": own.get("stroke2Color") or palette.get("accent")
            or palette.get("secondary") or "#000000",
            "outline2_width": 1,
            "back_color": palette.get("background") or "#000000",
        }
        if own.get("strokeWidth") is not None:
            try:
                mirror["outline_width"] = min(
                    8.0, max(0.5, float(own.get("strokeWidth", 3)))
                )
            except (TypeError, ValueError):
                pass
        if family:
            mirror["font_family"] = family
        if own.get("fontSize") is not None:
            try:
                mirror["font_size"] = min(200.0, max(12.0, float(own.get("fontSize"))))
            except (TypeError, ValueError):
                pass
        return mirror


# ---------------------------------------------------------------------------
# Built-in golden themes
# ---------------------------------------------------------------------------

_CLEAN_STAGE_HTML = (
    '<div class="wt-backdrop"></div>'
    '<div class="wt-sheen"></div>'
)

_CLEAN_STAGE_CSS = """
.wt-stage { position: absolute; inset: 0; overflow: hidden; pointer-events: none; }
.wt-backdrop {
  position: absolute; inset: 0;
  background: linear-gradient(160deg, rgba(10, 14, 22, 0.00) 40%, rgba(10, 14, 22, 0.32) 100%);
}
.wt-sheen {
  position: absolute; left: -20%; bottom: -30%; width: 140%; height: 70%;
  background: radial-gradient(closest-side, rgba(120, 160, 255, 0.10), transparent 70%);
  animation: wt-clean-breathe 5.2s ease-in-out infinite;
}
@keyframes wt-clean-breathe {
  0%, 100% { transform: translateY(0) scale(1); opacity: 0.75; }
  50% { transform: translateY(-2.4% ) scale(1.05); opacity: 1; }
}
"""

_CLEAN_CUE_HTML = (
    '<div class="wt-sub">{{translation}}</div>'
    '<div class="wt-card"><div class="wt-text">{{words}}</div></div>'
)

_CLEAN_CUE_CSS = """
.wt-sub:empty { display: none; }
.wt-sub {
  font-family: var(--wt-font); font-size: calc(var(--wt-size) * 0.6);
  color: var(--wt-stroke); opacity: 0.92; text-align: center;
  margin-bottom: calc(0.5 * var(--wt-u)); letter-spacing: 0.02em;
}
.wt-cue {
  position: absolute; left: 50%; bottom: 8.5%;
  transform: translateX(-50%);
  animation: wt-clean-in .38s cubic-bezier(.2, .9, .3, 1) both,
             wt-clean-out .3s ease-in both;
  animation-delay: 0s, calc(var(--wt-dur) - 0.3s);
}
.wt-card {
  padding: calc(1.1 * var(--wt-u)) calc(2.2 * var(--wt-u));
  background: rgba(12, 16, 24, 0.42);
  border: calc(0.12 * var(--wt-u)) solid rgba(255, 255, 255, 0.14);
  border-radius: calc(0.9 * var(--wt-u));
  backdrop-filter: blur(6px);
}
.wt-text {
  font-family: var(--wt-font);
  font-size: var(--wt-size);
  font-weight: var(--wt-weight);
  font-style: var(--wt-slant);
  color: var(--wt-color);
  letter-spacing: 0.02em;
  text-shadow:
    calc(var(--wt-stroke-w) * 1) 0 0 var(--wt-stroke),
    calc(var(--wt-stroke-w) * -1) 0 0 var(--wt-stroke),
    0 calc(var(--wt-stroke-w) * 1) 0 var(--wt-stroke),
    0 calc(var(--wt-stroke-w) * -1) 0 var(--wt-stroke),
    calc(var(--wt-stroke-w) * 0.7) calc(var(--wt-stroke-w) * 0.7) 0 var(--wt-stroke),
    calc(var(--wt-stroke-w) * -0.7) calc(var(--wt-stroke-w) * 0.7) 0 var(--wt-stroke),
    calc(var(--wt-stroke-w) * 0.7) calc(var(--wt-stroke-w) * -0.7) 0 var(--wt-stroke),
    calc(var(--wt-stroke-w) * -0.7) calc(var(--wt-stroke-w) * -0.7) 0 var(--wt-stroke),
    calc(0.16 * var(--wt-u)) calc(0.22 * var(--wt-u)) calc(0.5 * var(--wt-u)) rgba(0, 0, 0, 0.45);
}
.wt-text .wt-w { display: inline-block; }
.wt-text .wt-w:nth-child(odd) { animation: wt-clean-word .26s cubic-bezier(.2, .9, .3, 1) both; }
.wt-text .wt-w:nth-child(even) { animation: wt-clean-word .26s cubic-bezier(.2, .9, .3, 1) both; animation-delay: 0.035s; }
@keyframes wt-clean-word {
  from { opacity: 0; transform: translateY(18%); }
  to { opacity: 1; transform: none; }
}
@keyframes wt-clean-in {
  from { opacity: 0; transform: translate(-50%, 26%); }
  to { opacity: 1; transform: translate(-50%, 0); }
}
@keyframes wt-clean-out {
  from { opacity: 1; transform: translate(-50%, 0); }
  to { opacity: 0; transform: translate(-50%, -14%); }
}
"""

_CLEAN_THEME = WebThemeDocument(
    name="Clean Glass",
    concept="低干扰玻璃卡片：可读性优先，轻呼吸光晕与逐字入场。",
    palette={
        "primary": "#1B2A41",
        "secondary": "#3E5C76",
        "background": "#0C1018",
        "accent": "#9FB4C7",
        "text": "#FFFFFF",
    },
    stage_html=_CLEAN_STAGE_HTML,
    stage_css=_CLEAN_STAGE_CSS,
    cue_html=_CLEAN_CUE_HTML,
    cue_css=_CLEAN_CUE_CSS,
    notes="兜底主题：任何网页主题生成失败时使用。",
)


def _balatro_theme() -> WebThemeDocument:
    # 二十四轮重建：落实用户 Grok 草稿的八物件与入/出场编排——
    # 全屏牌桌（花色花纹地毯 .felt-pattern、四角旋转小丑帽 .joker-hat、漂浮红黑
    # 筹码 .chip-float）+ 字幕卡（跑马灯花色灯珠 .suit-marquee、斜切小丑卡框
    # .joker-card、卡面镭射光扫 .foil-sweep、底部筹码堆垛 .chip-stack、右侧
    # 小丑徽章 .joker-badge）。入场=卡牌左侧甩入旋转摊开 → 筹码从顶抛落叠成
    # 底板 → 灯珠逐格点亮 → 字幕从卡面箔层刮出；出场=卡牌合拢翻面吸回、灯珠
    # 熄灭、筹码被收走；持住=四角帽与花色灯珠持续晃闪。时间轴遵守二十四轮
    # 铁律：文字层全 finite、出场锚定 calc(var(--wt-dur) - Ns)。
    stage_html = (
        '<div class="felt-pattern">'
        '<span class="felt-suit">♠</span><span class="felt-suit">♥</span>'
        '<span class="felt-suit">♣</span><span class="felt-suit">♦</span>'
        '<span class="felt-suit">♠</span><span class="felt-suit">♥</span>'
        '<span class="felt-suit">♣</span><span class="felt-suit">♦</span>'
        '</div>'
        '<div class="table-lamp"></div>'
        '<i class="joker-hat c1"><b></b><em></em><em></em><em></em></i>'
        '<i class="joker-hat c2"><b></b><em></em><em></em><em></em></i>'
        '<i class="joker-hat c3"><b></b><em></em><em></em><em></em></i>'
        '<i class="joker-hat c4"><b></b><em></em><em></em><em></em></i>'
        '<i class="chip-float f1"></i>'
        '<i class="chip-float f2"></i>'
        '<i class="chip-float f3"></i>'
        '<i class="chip-float f4"></i>'
    )
    stage_css = """
.wt-stage { position: absolute; inset: 0; overflow: hidden; pointer-events: none; }
.felt-pattern {
  position: absolute; inset: 0;
  background:
    repeating-linear-gradient(45deg, rgba(214, 255, 229, 0.017) 0 2px, transparent 2px 5px),
    repeating-linear-gradient(-45deg, rgba(0, 0, 0, 0.05) 0 2px, transparent 2px 6px),
    radial-gradient(120% 92% at 50% 36%, rgba(15, 72, 54, 0.20) 0%, rgba(8, 44, 33, 0.23) 55%, rgba(4, 22, 17, 0.30) 100%);
  animation: wt-felt-drift 17s linear infinite;
}
@keyframes wt-felt-drift {
  0% { background-position: 0 0, 0 0, 0 0; }
  100% { background-position: 60px 60px, -48px 48px, 0 0; }
}
.felt-suit {
  position: absolute; font-family: Georgia, serif; font-weight: 700;
  color: #d7fbe8; opacity: 0.065;
  animation: wt-suit-pulse 9s ease-in-out infinite;
}
.felt-suit:nth-child(1) { left: 12%; top: 12%; font-size: calc(6.4 * var(--wt-u)); animation-delay: -0.3s; }
.felt-suit:nth-child(2) { right: 15%; top: 20%; font-size: calc(5.2 * var(--wt-u)); animation-delay: -2.4s; }
.felt-suit:nth-child(3) { left: 24%; top: 44%; font-size: calc(4.4 * var(--wt-u)); animation-delay: -4.8s; }
.felt-suit:nth-child(4) { right: 9%; top: 55%; font-size: calc(6.8 * var(--wt-u)); animation-delay: -6.2s; }
.felt-suit:nth-child(5) { left: 6%; top: 66%; font-size: calc(4.8 * var(--wt-u)); animation-delay: -1.6s; }
.felt-suit:nth-child(6) { right: 26%; top: 9%; font-size: calc(3.8 * var(--wt-u)); animation-delay: -7.4s; }
.felt-suit:nth-child(7) { left: 42%; top: 16%; font-size: calc(5.6 * var(--wt-u)); animation-delay: -3.1s; }
.felt-suit:nth-child(8) { left: 63%; top: 40%; font-size: calc(4.2 * var(--wt-u)); animation-delay: -5.5s; }
@keyframes wt-suit-pulse {
  0%, 100% { opacity: 0.045; transform: translateY(0) rotate(0deg); }
  50% { opacity: 0.09; transform: translateY(calc(-0.8 * var(--wt-u))) rotate(6deg); }
}
.table-lamp {
  position: absolute; left: 50%; top: 12%; width: 130%; height: 92%;
  transform: translateX(-50%);
  background: radial-gradient(closest-side, rgba(255, 176, 66, 0.10), rgba(255, 120, 40, 0.035) 52%, transparent 74%);
  animation: wt-lamp-breathe 6.2s ease-in-out infinite;
}
@keyframes wt-lamp-breathe {
  0%, 100% { opacity: 0.72; } 50% { opacity: 1; }
}
.joker-hat { position: absolute; width: calc(7.2 * var(--wt-u)); height: calc(6.4 * var(--wt-u));
  transform-origin: 50% 96%; }
.joker-hat b { position: absolute; left: 20%; bottom: 0; width: 60%; height: 46%;
  transform-origin: 50% 100%;
  animation: wt-hat-tremble 1.9s steps(3, end) infinite;
  background: linear-gradient(180deg, #e2402f 0%, #a82417 78%, #7c170e 100%);
  border-radius: 52% 48% 10% 10%;
  box-shadow: inset 0 calc(0.3 * var(--wt-u)) calc(0.6 * var(--wt-u)) rgba(255, 210, 130, 0.35);
}
.joker-hat b::before, .joker-hat b::after {
  content: ""; position: absolute; bottom: 12%; width: 46%; height: 96%;
  background: linear-gradient(180deg, #e2402f, #93200f);
  border-radius: 88% 30% 46% 60%;
}
.joker-hat b::before { left: -34%; transform: rotate(-26deg); }
.joker-hat b::after { right: -34%; transform: rotate(26deg) scaleX(-1); border-radius: 88% 30% 46% 60%; }
.joker-hat em { position: absolute; width: calc(1.15 * var(--wt-u)); height: calc(1.15 * var(--wt-u));
  animation: wt-bell-pulse 2.4s ease-in-out infinite;
  border-radius: 50%;
  background: radial-gradient(circle at 34% 30%, #fff6d0, #ffd86b 46%, #d99a26 78%, #8a5c12);
  box-shadow: 0 0 calc(0.7 * var(--wt-u)) rgba(255, 214, 107, 0.55);
  text-decoration: none;
}
.joker-hat em:nth-of-type(1) { left: -8%; bottom: 66%; }
.joker-hat em:nth-of-type(2) { right: -8%; bottom: 66%; }
.joker-hat em:nth-of-type(3) { left: 44%; bottom: 116%; }
.joker-hat.c1 { left: 2.6%; top: 3.4%; animation: wt-hat-sway-a 3.1s ease-in-out infinite; }
.joker-hat.c2 { right: 2.6%; top: 3.4%; animation: wt-hat-sway-b 2.7s ease-in-out infinite; }
.joker-hat.c3 { left: 3.2%; bottom: 5.2%; animation: wt-hat-sway-b 2.9s ease-in-out infinite; }
.joker-hat.c4 { right: 3.2%; bottom: 5.2%; animation: wt-hat-sway-a 3.5s ease-in-out infinite; }
@keyframes wt-hat-tremble {
  0%, 100% { transform: rotate(0deg); }
  33% { transform: rotate(-1.6deg); }
  66% { transform: rotate(1.4deg); }
}
@keyframes wt-bell-pulse {
  0%, 100% { filter: brightness(0.9); }
  50% { filter: brightness(1.5); }
}
@keyframes wt-hat-sway-a {
  0%, 100% { transform: rotate(-4.5deg) translateY(0); }
  50% { transform: rotate(4deg) translateY(calc(-0.35 * var(--wt-u))); }
}
@keyframes wt-hat-sway-b {
  0%, 100% { transform: rotate(4deg) translateY(0); }
  50% { transform: rotate(-4.5deg) translateY(calc(-0.3 * var(--wt-u))); }
}
.chip-float { position: absolute; width: calc(3.6 * var(--wt-u)); height: calc(3.6 * var(--wt-u));
  border-radius: 50%;
  border: calc(0.42 * var(--wt-u)) dashed rgba(245, 239, 224, 0.85);
  box-sizing: border-box;
}
.chip-float::before { content: ""; position: absolute; inset: 12%; border-radius: 50%;
  border: calc(0.14 * var(--wt-u)) solid rgba(245, 239, 224, 0.55); }
.chip-float::after { content: ""; position: absolute; inset: 30%; border-radius: 50%;
  background: rgba(245, 239, 224, 0.22); }
.chip-float.f1 { left: 8%; top: 34%; background: #b32318; animation: wt-chip-bob-a 5.2s ease-in-out infinite; }
.chip-float.f2 { right: 10%; top: 30%; background: #23222a; animation: wt-chip-bob-b 4.4s ease-in-out infinite; }
.chip-float.f3 { left: 16%; top: 62%; background: #b32318; animation: wt-chip-bob-b 6.0s ease-in-out infinite; }
.chip-float.f4 { right: 19%; top: 66%; background: #23222a; animation: wt-chip-bob-a 4.8s ease-in-out infinite; }
@keyframes wt-chip-bob-a {
  0%, 100% { transform: translateY(0) rotate(-8deg); }
  50% { transform: translateY(calc(-1.6 * var(--wt-u))) rotate(10deg); }
}
@keyframes wt-chip-bob-b {
  0%, 100% { transform: translateY(calc(-0.8 * var(--wt-u))) rotate(9deg); }
  50% { transform: translateY(calc(0.8 * var(--wt-u))) rotate(-9deg); }
}
"""
    cue_html = (
        '<div class="joker-card">'
        '<div class="suit-marquee">'
        '<i>♠</i><i>♥</i><i>♣</i><i>♦</i><i>♠</i><i>♥</i>'
        '<i>♣</i><i>♦</i><i>♠</i><i>♥</i><i>♣</i><i>♦</i>'
        '</div>'
        '<div class="face">'
        '<span class="tag">{{speaker}}</span>'
        '<div class="wt-text">{{words}}</div>'
        '<i class="foil-sweep"></i>'
        '</div>'
        '<div class="chip-stack">'
        '<div class="row r1"><i></i><i></i><i></i><i></i><i></i><i></i></div>'
        '<div class="row r2"><i></i><i></i><i></i><i></i></div>'
        '</div>'
        '<i class="joker-badge">J</i>'
        '</div>'
    )
    cue_css = """
.wt-cue { position: absolute; left: 50%; bottom: 10.5%; transform: translateX(-50%);
  pointer-events: none; }
.tag { position: absolute; left: calc(1.6 * var(--wt-u)); top: calc(-2.6 * var(--wt-u));
  padding: 0 calc(1.0 * var(--wt-u)); font-family: var(--wt-font);
  font-size: calc(var(--wt-size) * 0.38); font-weight: 700; color: #2c070d;
  background: linear-gradient(180deg, #ffe9a8, #f2c14e);
  border-radius: calc(0.5 * var(--wt-u));
  box-shadow: calc(0.22 * var(--wt-u)) calc(0.22 * var(--wt-u)) 0 rgba(20, 4, 8, 0.8);
  animation: wt-tag-in 0.3s ease-out 0.62s both, wt-tag-out 0.22s ease-in both;
  animation-delay: 0.62s, calc(var(--wt-dur) - 0.45s);
}
.tag:empty { display: none; }
@keyframes wt-tag-in { from { opacity: 0; transform: translateY(40%); } to { opacity: 1; transform: none; } }
@keyframes wt-tag-out { from { opacity: 1; } to { opacity: 0; transform: translateY(-30%); } }
.joker-card {
  position: relative; max-width: 74vw;
  padding: calc(2.6 * var(--wt-u)) calc(4.2 * var(--wt-u)) calc(3.0 * var(--wt-u));
  background: linear-gradient(165deg, rgba(163, 28, 46, 0.95) 0%, rgba(97, 15, 32, 0.95) 56%, rgba(66, 10, 24, 0.96) 100%);
  border: calc(0.3 * var(--wt-u)) solid #f2c14e;
  border-radius: calc(1.3 * var(--wt-u));
  box-shadow:
    inset 0 0 0 calc(0.42 * var(--wt-u)) rgba(245, 239, 224, 0.92),
    inset 0 0 0 calc(0.62 * var(--wt-u)) rgba(44, 7, 13, 0.9),
    0 calc(0.5 * var(--wt-u)) calc(2.4 * var(--wt-u)) rgba(0, 0, 0, 0.55),
    0 0 calc(5.2 * var(--wt-u)) rgba(242, 193, 78, 0.22);
  animation: wt-card-in 0.62s cubic-bezier(0.16, 0.9, 0.24, 1.05) both,
             wt-card-out 0.6s cubic-bezier(0.5, -0.15, 0.8, 0.4) both;
  animation-delay: 0s, calc(var(--wt-dur) - 0.6s);
}
@keyframes wt-card-in {
  0% { transform: translateX(-128vw) rotate(-540deg) scale(0.72); opacity: 0; }
  38% { opacity: 1; }
  74% { transform: translateX(3.2%) rotate(2.2deg) skewX(-2deg) scale(1.03); }
  100% { transform: translateX(0) rotate(-2deg) skewX(-2deg) scale(1); opacity: 1; }
}
@keyframes wt-card-out {
  0% { transform: translateX(0) rotate(-2deg) skewX(-2deg) scale(1); opacity: 1; }
  34% { transform: translateX(2%) rotate(-2deg) skewX(-2deg) rotateY(46deg) scale(1.02); opacity: 1; }
  100% { transform: translateX(-118vw) rotate(24deg) rotateY(88deg) scale(0.8); opacity: 0; }
}
.face { position: relative; overflow: hidden;
  background: linear-gradient(180deg, rgba(30, 5, 10, 0.4), rgba(16, 3, 6, 0.55));
  border-radius: calc(0.7 * var(--wt-u));
  padding: calc(1.2 * var(--wt-u)) calc(2.0 * var(--wt-u));
}
.face::before { content: ""; position: absolute; inset: 0; z-index: 0;
  pointer-events: none; mix-blend-mode: screen; opacity: 0.9;
  background: linear-gradient(115deg,
    rgba(255, 80, 120, 0.38) 0%, rgba(255, 214, 80, 0.34) 18%,
    rgba(80, 255, 170, 0.32) 36%, rgba(80, 170, 255, 0.34) 54%,
    rgba(200, 110, 255, 0.36) 72%, rgba(255, 80, 120, 0.38) 90%);
  background-size: 240% 100%;
  animation: wt-holo-drift 7.5s linear infinite;
}
@keyframes wt-holo-drift { 0% { background-position: 0% 0; } 100% { background-position: 240% 0; } }
.face .tag, .face .wt-text { position: relative; z-index: 1; }
.foil-sweep { position: absolute; top: -14%; bottom: -14%; left: 0; width: 64%;
  z-index: 3; pointer-events: none; mix-blend-mode: color-dodge;
  filter: saturate(1.5);
  background: linear-gradient(100deg,
    transparent 0%,
    rgba(255, 255, 255, 0.62) 26%,
    rgba(255, 70, 120, 0.5) 38%,
    rgba(255, 214, 80, 0.48) 47%,
    rgba(80, 255, 170, 0.46) 56%,
    rgba(80, 170, 255, 0.46) 66%,
    rgba(200, 110, 255, 0.5) 76%,
    rgba(255, 255, 255, 0.55) 86%,
    transparent 100%);
  transform: translateX(-130%) skewX(-14deg);
  animation: wt-foil-in 0.7s cubic-bezier(0.25, 0.6, 0.2, 1) 0.5s both,
             wt-foil-loop 4.6s linear 2.3s infinite,
             wt-foil-out 0.38s ease-in both;
  animation-delay: 0.5s, 2.3s, calc(var(--wt-dur) - 0.5s);
}
@keyframes wt-foil-in { 0% { transform: translateX(-130%) skewX(-14deg); } 100% { transform: translateX(240%) skewX(-14deg); } }
@keyframes wt-foil-loop { 0% { transform: translateX(-130%) skewX(-14deg); opacity: 0.8; } 17% { transform: translateX(240%) skewX(-14deg); } 17.1% { opacity: 0; } 100% { transform: translateX(240%) skewX(-14deg); opacity: 0; } }
@keyframes wt-foil-out { 0% { transform: translateX(240%) skewX(-14deg); } 100% { transform: translateX(-130%) skewX(-14deg); } }
.wt-text {
  position: relative; display: flex; flex-wrap: wrap; justify-content: center;
  font-family: var(--wt-font); font-size: var(--wt-size);
  font-weight: var(--wt-weight, 700); font-style: var(--wt-slant, normal);
  color: var(--wt-color, #ffe9b8); letter-spacing: var(--wt-spacing, 0.04em);
  animation: wt-text-unfoil 0.55s ease-out 0.55s both, wt-text-foilout 0.3s ease-in both;
  animation-delay: 0.55s, calc(var(--wt-dur) - 0.45s);
}
@keyframes wt-text-unfoil {
  0% { clip-path: inset(-20% 102% -20% -4%); }
  100% { clip-path: inset(-20% -8% -20% -4%); }
}
@keyframes wt-text-foilout {
  0% { clip-path: inset(-20% -8% -20% -4%); opacity: 1; }
  100% { clip-path: inset(-20% -8% -20% 104%); opacity: 0; }
}
.wt-text .wt-w { display: inline-block;
  filter: drop-shadow(calc(var(--wt-stroke-w, 3px) * 0.9) 0 0 var(--wt-stroke, #7a1420))
    drop-shadow(calc(var(--wt-stroke-w, 3px) * -0.9) 0 0 var(--wt-stroke, #7a1420))
    drop-shadow(0 calc(var(--wt-stroke-w, 3px) * 0.9) 0 var(--wt-stroke, #7a1420))
    drop-shadow(0 calc(var(--wt-stroke-w, 3px) * -0.9) 0 var(--wt-stroke, #7a1420))
    drop-shadow(calc(0.26 * var(--wt-u)) calc(0.3 * var(--wt-u)) 0 rgba(14, 2, 6, 0.85));
  animation: wt-joker-word 0.3s cubic-bezier(0.2, 0.9, 0.3, 1.2) both;
}
.wt-text .wt-w:nth-child(1) { animation-delay: 0.6s; }
.wt-text .wt-w:nth-child(2) { animation-delay: 0.63s; }
.wt-text .wt-w:nth-child(3) { animation-delay: 0.66s; }
.wt-text .wt-w:nth-child(4) { animation-delay: 0.69s; }
.wt-text .wt-w:nth-child(5) { animation-delay: 0.72s; }
.wt-text .wt-w:nth-child(6) { animation-delay: 0.75s; }
.wt-text .wt-w:nth-child(7) { animation-delay: 0.78s; }
.wt-text .wt-w:nth-child(8) { animation-delay: 0.81s; }
.wt-text .wt-w:nth-child(9) { animation-delay: 0.84s; }
.wt-text .wt-w:nth-child(10) { animation-delay: 0.87s; }
.wt-text .wt-w:nth-child(n+11) { animation-delay: 0.9s; }
@keyframes wt-joker-word {
  0% { opacity: 0; transform: translateY(52%) scale(0.62) rotate(-6deg); }
  62% { opacity: 1; transform: translateY(-7%) scale(1.09) rotate(2deg); }
  100% { opacity: 1; transform: none; }
}
.suit-marquee {
  position: absolute; left: 6%; right: 6%; top: calc(-2.1 * var(--wt-u)); height: calc(2.0 * var(--wt-u));
  display: flex; align-items: center; justify-content: space-between;
  padding: 0 calc(1.1 * var(--wt-u));
  background: linear-gradient(180deg, rgba(28, 8, 14, 0.92), rgba(14, 4, 8, 0.92));
  border: calc(0.12 * var(--wt-u)) solid rgba(242, 193, 78, 0.75);
  border-radius: calc(1.1 * var(--wt-u));
  opacity: 0;
  animation: wt-marquee-in 0.26s ease-out 0.24s both, wt-marquee-out 0.3s ease-in both;
  animation-delay: 0.24s, calc(var(--wt-dur) - 0.5s);
}
@keyframes wt-marquee-in { from { opacity: 0; transform: translateY(34%); } to { opacity: 1; transform: none; } }
@keyframes wt-marquee-out { from { opacity: 1; } to { opacity: 0; transform: translateY(-40%); } }
.suit-marquee i {
  display: flex; align-items: center; justify-content: center;
  font-family: Georgia, serif; font-weight: 700;
  font-size: calc(0.6 * var(--wt-u)); line-height: 1; color: rgba(44, 7, 13, 0.85);
  width: calc(1.35 * var(--wt-u)); height: calc(1.35 * var(--wt-u)); border-radius: 50%;
  background: radial-gradient(circle at 36% 32%, #fff3c4, #ffd86b 55%, #d99a26);
  box-shadow: 0 0 calc(0.55 * var(--wt-u)) rgba(255, 214, 107, 0.7);
  animation: wt-bulb-on 0.28s cubic-bezier(0.2, 1.5, 0.4, 1) both,
             wt-bulb-chase 1.9s ease-in-out infinite,
             wt-bulb-off 0.2s ease-in both;
}
.suit-marquee i:nth-child(odd) { background: radial-gradient(circle at 36% 32%, #ffd6c8, #e2402f 58%, #8e1a10); box-shadow: 0 0 calc(0.55 * var(--wt-u)) rgba(255, 96, 80, 0.7); }
.suit-marquee i:nth-child(1) { --on: 0.26s; --ph: 0; }
.suit-marquee i:nth-child(2) { --on: 0.3s; --ph: 0.158; }
.suit-marquee i:nth-child(3) { --on: 0.34s; --ph: 0.316; }
.suit-marquee i:nth-child(4) { --on: 0.38s; --ph: 0.474; }
.suit-marquee i:nth-child(5) { --on: 0.42s; --ph: 0.632; }
.suit-marquee i:nth-child(6) { --on: 0.46s; --ph: 0.79; }
.suit-marquee i:nth-child(7) { --on: 0.5s; --ph: 0.948; }
.suit-marquee i:nth-child(8) { --on: 0.54s; --ph: 1.106; }
.suit-marquee i:nth-child(9) { --on: 0.58s; --ph: 1.264; }
.suit-marquee i:nth-child(10) { --on: 0.62s; --ph: 1.422; }
.suit-marquee i:nth-child(11) { --on: 0.66s; --ph: 1.58; }
.suit-marquee i:nth-child(12) { --on: 0.7s; --ph: 1.738; }
.suit-marquee i {
  animation-delay: var(--on, 0.3s), calc(var(--ph, 0) * -1s), calc(var(--wt-dur) - 0.55s);
}
@keyframes wt-bulb-on {
  0% { opacity: 0; transform: scale(0); }
  70% { opacity: 1; transform: scale(1.3); }
  100% { opacity: 1; transform: scale(1); }
}
@keyframes wt-bulb-chase {
  0%, 100% { filter: brightness(0.82); transform: scale(1); }
  12% { filter: brightness(2.1); transform: scale(1.22); }
  26% { filter: brightness(0.82); transform: scale(1); }
}
@keyframes wt-bulb-off {
  0% { opacity: 1; filter: brightness(2.4); }
  100% { opacity: 0; transform: scale(0.2); }
}
.chip-stack { position: absolute; left: 50%; bottom: calc(-1.55 * var(--wt-u));
  width: calc(30 * var(--wt-u)); height: calc(3.6 * var(--wt-u));
  transform: translateX(-50%);
  animation: wt-stack-sheen 3.2s ease-in-out infinite; }
.chip-stack .row { position: absolute; left: 0; right: 0;
  display: flex; justify-content: center; }
.chip-stack .r1 { bottom: 0; }
.chip-stack .r2 { bottom: calc(0.56 * var(--wt-u)); }
.chip-stack .row i { position: relative; width: calc(4.7 * var(--wt-u)); height: calc(1.12 * var(--wt-u));
  margin: 0 calc(-0.12 * var(--wt-u)); }
@keyframes wt-stack-sheen {
  0%, 100% { filter: brightness(0.94); }
  50% { filter: brightness(1.18); }
}
.chip-stack .row i { border-radius: 50%;
  background:
    repeating-linear-gradient(90deg, rgba(245, 239, 224, 0.0) 0 calc(0.55 * var(--wt-u)), rgba(245, 239, 224, 0.85) calc(0.55 * var(--wt-u)) calc(0.95 * var(--wt-u))),
    linear-gradient(180deg, #c22b1e, #8e1a10);
  box-shadow: 0 calc(0.1 * var(--wt-u)) calc(0.3 * var(--wt-u)) rgba(0, 0, 0, 0.5), inset 0 calc(0.12 * var(--wt-u)) 0 rgba(255, 255, 255, 0.22);
  animation: wt-chip-drop 0.46s cubic-bezier(0.2, 0.9, 0.3, 1.25) both,
             wt-chip-collect 0.45s ease-in both;
}
.chip-stack .row i:nth-child(even) {
  background:
    repeating-linear-gradient(90deg, rgba(245, 239, 224, 0.0) 0 calc(0.55 * var(--wt-u)), rgba(245, 239, 224, 0.7) calc(0.55 * var(--wt-u)) calc(0.95 * var(--wt-u))),
    linear-gradient(180deg, #34323c, #17161c);
}
.chip-stack .r1 i:nth-child(1) { animation-delay: 0.08s, calc(var(--wt-dur) - 0.6s); }
.chip-stack .r1 i:nth-child(2) { animation-delay: 0.16s, calc(var(--wt-dur) - 0.58s); }
.chip-stack .r1 i:nth-child(3) { animation-delay: 0.24s, calc(var(--wt-dur) - 0.56s); }
.chip-stack .r1 i:nth-child(4) { animation-delay: 0.32s, calc(var(--wt-dur) - 0.54s); }
.chip-stack .r1 i:nth-child(5) { animation-delay: 0.4s, calc(var(--wt-dur) - 0.52s); }
.chip-stack .r1 i:nth-child(6) { animation-delay: 0.48s, calc(var(--wt-dur) - 0.5s); }
.chip-stack .r2 i:nth-child(1) { animation-delay: 0.56s, calc(var(--wt-dur) - 0.48s); }
.chip-stack .r2 i:nth-child(2) { animation-delay: 0.63s, calc(var(--wt-dur) - 0.46s); }
.chip-stack .r2 i:nth-child(3) { animation-delay: 0.7s, calc(var(--wt-dur) - 0.44s); }
.chip-stack .r2 i:nth-child(4) { animation-delay: 0.77s, calc(var(--wt-dur) - 0.42s); }
@keyframes wt-chip-drop {
  0% { transform: translateY(-58vh) rotate(-16deg); opacity: 0; }
  22% { opacity: 1; }
  78% { transform: translateY(6%) scaleY(0.72); }
  100% { transform: translateY(0) scaleY(1); opacity: 1; }
}
@keyframes wt-chip-collect {
  0% { transform: translateY(0); opacity: 1; }
  100% { transform: translateY(-64vh) rotate(10deg); opacity: 0; }
}
.joker-badge {
  position: absolute; right: calc(-2.8 * var(--wt-u)); top: calc(-3.2 * var(--wt-u));
  width: calc(4.6 * var(--wt-u)); height: calc(4.6 * var(--wt-u)); border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  font-family: var(--wt-font); font-style: italic; font-weight: 900;
  font-size: calc(2.6 * var(--wt-u)); color: #a82417;
  background: radial-gradient(circle at 34% 28%, #fff6d0, #ffd86b 44%, #e8a92f 68%, #916018);
  border: calc(0.2 * var(--wt-u)) solid #7c4a0e;
  box-shadow: 0 0 0 calc(0.3 * var(--wt-u)) rgba(44, 7, 13, 0.85),
    0 calc(0.3 * var(--wt-u)) calc(0.9 * var(--wt-u)) rgba(0, 0, 0, 0.55),
    0 0 calc(2.2 * var(--wt-u)) rgba(255, 214, 107, 0.5);
  animation: wt-badge-stamp 0.32s cubic-bezier(0.2, 1.4, 0.4, 1) 0.4s both,
             wt-badge-wobble 3.4s ease-in-out 1s infinite,
             wt-badge-out 0.35s ease-in both;
  animation-delay: 0.4s, 1s, calc(var(--wt-dur) - 0.42s);
}
@keyframes wt-badge-stamp {
  0% { opacity: 0; transform: scale(2.4) rotate(-14deg); }
  70% { opacity: 1; transform: scale(0.92) rotate(2deg); }
  100% { opacity: 1; transform: scale(1) rotate(-4deg); }
}
@keyframes wt-badge-wobble {
  0%, 100% { transform: scale(1) rotate(-4deg); }
  50% { transform: scale(1.04) rotate(4deg); }
}
@keyframes wt-badge-out {
  0% { transform: scale(1) rotate(-4deg); opacity: 1; }
  100% { transform: scale(0.1) rotate(-160deg); opacity: 0; }
}
"""
    return WebThemeDocument(
        name="Balatro Joker",
        concept=(
            "Balatro 全屏牌桌：花色花纹地毯 .felt-pattern；四角旋转小丑帽 .joker-hat；"
            "漂浮红黑筹码 .chip-float；跑马灯花色灯珠 .suit-marquee；斜切小丑卡框 "
            ".joker-card；卡面镭射光扫 .foil-sweep；底部筹码堆垛 .chip-stack；"
            "右侧小丑徽章 .joker-badge。入场：卡牌从左侧甩入旋转摊开、筹码从顶抛落"
            "叠成底板、灯珠逐格点亮后字幕从卡面箔层刮出；出场：卡牌合拢翻面吸回、"
            "灯珠熄灭、筹码被收走；持住期四角帽与花色灯珠持续晃闪。"
        ),
        palette={
            "primary": "#E8372F",
            "secondary": "#FFD86B",
            "background": "#0F4836",
            "accent": "#F5EFE0",
            "text": "#FFE9B8",
        },
        stage_html=stage_html,
        stage_css=stage_css,
        cue_html=cue_html,
        cue_css=cue_css,
        notes=(
            "金样例（二十四轮按用户 Grok 草稿重建）：八物件全实现；"
            "时间轴铁律范本——文字层全 finite、出场锚定 var(--wt-dur)。"
        ),
        appearance={
            # 只钉文字主色（主题金色身份）；描边/字号/字体走工程外观 token，
            # 保持 B3 外观互通（theme-first 只在主题显式钉键时生效）。
            "color": "#FFE9B8",
        },
    )


# ---------------------------------------------------------------------------
# DOOM95 HUD（十八轮用户点名重制）：像素字体（Cubic 11 类）+ 枪灰渐变字 +
# 红点泼溅（DOOM 标题血溅）+ 绿色 CRT HUD 扫描框 + 硬切白闪入场。
# ---------------------------------------------------------------------------

_DOOM95_STAGE_HTML = (
    '<div class="vignette"></div>'
    '<div class="scanlines"></div>'
    '<div class="sweep"></div>'
    '<div class="ember e1"></div>'
    '<div class="ember e2"></div>'
    '<div class="ember e3"></div>'
    '<div class="ember e4"></div>'
    '<div class="ember e5"></div>'
    '<div class="ember e6"></div>'
    '<div class="hudgrid"></div>'
    '<div class="pulse"></div>'
)

_DOOM95_STAGE_CSS = """
.wt-stage .vignette{position:absolute;inset:0;pointer-events:none;background:radial-gradient(ellipse 58% 42% at 50% 86%,rgba(46,204,113,.10) 0%,transparent 60%),radial-gradient(ellipse at center,transparent 46%,rgba(0,0,0,.5) 100%)}
.wt-stage .scanlines{position:absolute;inset:0;opacity:.16;background:repeating-linear-gradient(0deg,rgba(46,204,113,.5) 0 2px,transparent 2px 5px);animation:wt-doom-scan 5s linear infinite}
.wt-stage .sweep{position:absolute;top:70%;left:0;width:26%;height:16%;pointer-events:none;background:linear-gradient(105deg,transparent 0%,rgba(220,255,230,.16) 48%,transparent 62%);transform:translateX(-130%) skewX(-16deg);animation:wt-doom-sweep 6.4s linear infinite}
.wt-stage .ember{position:absolute;width:calc(1.6 * var(--wt-u));height:calc(1.6 * var(--wt-u));background:#C22B1E;opacity:.4;animation:wt-doom-flick 4.8s steps(3,end) infinite}
.wt-stage .e1{left:9%;top:76%;animation-delay:-.5s}
.wt-stage .e2{left:21%;top:88%;animation-delay:-1.4s;background:#E8A33D;animation-duration:6.2s}
.wt-stage .e3{left:38%;top:72%;animation-delay:-2.3s;background:#2ECC71;opacity:.32}
.wt-stage .e4{left:57%;top:84%;animation-delay:-.9s;animation-duration:7s}
.wt-stage .e5{left:76%;top:74%;animation-delay:-3.1s;background:#E8A33D}
.wt-stage .e6{left:90%;top:87%;animation-delay:-1.9s;background:#2ECC71;opacity:.3}
.wt-stage .hudgrid{position:absolute;left:4%;right:4%;bottom:3.4%;height:calc(.9 * var(--wt-u));background:repeating-linear-gradient(90deg,rgba(46,204,113,.4) 0 calc(2.4 * var(--wt-u)),transparent calc(2.4 * var(--wt-u)) calc(5 * var(--wt-u)));opacity:.4;animation:wt-doom-grid 3.2s steps(2,end) infinite}
.wt-stage .pulse{position:absolute;left:30%;right:30%;bottom:0;height:calc(9 * var(--wt-u));pointer-events:none;background:radial-gradient(ellipse closest-side at 50% 100%,rgba(194,43,30,.22),transparent 78%);animation:wt-doom-pulse 3.6s ease-in-out infinite}
@keyframes wt-doom-scan{0%{transform:translateY(0)}100%{transform:translateY(calc(3 * var(--wt-u)))}}
@keyframes wt-doom-sweep{0%{transform:translateX(-130%) skewX(-16deg)}100%{transform:translateX(430%) skewX(-16deg)}}
@keyframes wt-doom-flick{0%,100%{opacity:.18;transform:translate(0,0)}50%{opacity:.55;transform:translate(calc(1.2 * var(--wt-u)),calc(-2.4 * var(--wt-u)))}}
@keyframes wt-doom-grid{0%,100%{opacity:.22}50%{opacity:.44}}
@keyframes wt-doom-pulse{0%,100%{opacity:.5}50%{opacity:1}}
"""

_DOOM95_CUE_HTML = (
    '<div class="plate">'
    '<i class="corner c1"></i><i class="corner c2"></i>'
    '<i class="corner c3"></i><i class="corner c4"></i>'
    '<i class="splat s1"></i><i class="splat s2"></i><i class="splat s3"></i>'
    '<span class="tag">{{speaker}}</span>'
    '<div class="face"><span class="line">{{words}}</span></div>'
    '<i class="blood b1"></i><i class="blood b2"></i><i class="blood b3"></i>'
    '<i class="blood b4"></i><i class="blood b5"></i><i class="blood b6"></i>'
    '</div>'
)

_DOOM95_CUE_CSS = """
.wt-cue{position:absolute;left:8%;right:8%;bottom:8%;top:auto;display:flex;justify-content:center;pointer-events:none}
.wt-cue .plate{position:relative;max-width:86%;padding:calc(2.4 * var(--wt-u)) calc(3.6 * var(--wt-u)) calc(2.6 * var(--wt-u));background:repeating-linear-gradient(0deg,rgba(46,204,113,.06) 0 2px,transparent 2px 4px),linear-gradient(180deg,#0D1A11 0%,#0A140D 58%,#08100A 100%);border:calc(.42 * var(--wt-u)) solid #2E8B4F;box-shadow:0 0 0 calc(.28 * var(--wt-u)) #071209,0 0 0 calc(.62 * var(--wt-u)) #1E4D31,calc(.66 * var(--wt-u)) calc(.66 * var(--wt-u)) 0 #000,inset 0 0 calc(2.6 * var(--wt-u)) rgba(46,204,113,.16),0 0 calc(12 * var(--wt-u)) rgba(194,43,30,.25);animation:wt-doom-in .4s steps(5,end) both,wt-doom-out .3s steps(3,end) both;animation-delay:0s,calc(var(--wt-dur) - .3s)}
.wt-cue .corner{position:absolute;width:calc(1.8 * var(--wt-u));height:calc(1.8 * var(--wt-u));border:calc(.34 * var(--wt-u)) solid #58E88C;opacity:.85}
.wt-cue .c1{left:calc(-.9 * var(--wt-u));top:calc(-.9 * var(--wt-u));border-right:none;border-bottom:none}
.wt-cue .c2{right:calc(-.9 * var(--wt-u));top:calc(-.9 * var(--wt-u));border-left:none;border-bottom:none}
.wt-cue .c3{left:calc(-.9 * var(--wt-u));bottom:calc(-.9 * var(--wt-u));border-right:none;border-top:none}
.wt-cue .c4{right:calc(-.9 * var(--wt-u));bottom:calc(-.9 * var(--wt-u));border-left:none;border-top:none}
.wt-cue .tag{position:absolute;left:calc(1.4 * var(--wt-u));top:calc(-2.7 * var(--wt-u));padding:0 calc(1.1 * var(--wt-u));font-family:var(--wt-font);font-size:calc(var(--wt-size) * .4);font-weight:700;color:#06120A;background:#58E88C;letter-spacing:var(--wt-spacing,calc(.12 * var(--wt-u)));box-shadow:calc(.28 * var(--wt-u)) calc(.28 * var(--wt-u)) 0 #000}
.wt-cue .tag:empty{display:none}
.wt-cue .face{position:relative;z-index:2}
.wt-cue .line{display:flex;flex-wrap:wrap;justify-content:center;gap:0 .04em}
.wt-cue .wt-w{display:inline-block;font-family:var(--wt-font);font-size:var(--wt-size);font-weight:var(--wt-weight,700);font-style:var(--wt-slant,normal);letter-spacing:var(--wt-spacing,calc(.1 * var(--wt-u)));background:linear-gradient(180deg,#FBFCFD 0%,var(--wt-color,#C9D1D9) 30%,#9AA4AE 58%,#66717C 90%);-webkit-background-clip:text;background-clip:text;color:transparent;-webkit-text-fill-color:transparent;filter:drop-shadow(calc(var(--wt-stroke-w,3px) * .9) 0 0 var(--wt-stroke,#10181E)) drop-shadow(calc(var(--wt-stroke-w,3px) * -.9) 0 0 var(--wt-stroke,#10181E)) drop-shadow(0 calc(var(--wt-stroke-w,3px) * .9) 0 var(--wt-stroke,#10181E)) drop-shadow(0 calc(var(--wt-stroke-w,3px) * -.9) 0 var(--wt-stroke,#10181E)) drop-shadow(calc(.3 * var(--wt-u)) calc(.3 * var(--wt-u)) 0 #04070A) drop-shadow(0 0 calc(.5 * var(--wt-u)) rgba(194,43,30,.4));animation:wt-doom-glyph .15s steps(2,end) both}
.wt-cue .line .wt-w:nth-child(1){animation-delay:.00s}
.wt-cue .line .wt-w:nth-child(2){animation-delay:.04s}
.wt-cue .line .wt-w:nth-child(3){animation-delay:.08s}
.wt-cue .line .wt-w:nth-child(4){animation-delay:.12s}
.wt-cue .line .wt-w:nth-child(5){animation-delay:.16s}
.wt-cue .line .wt-w:nth-child(6){animation-delay:.20s}
.wt-cue .line .wt-w:nth-child(7){animation-delay:.24s}
.wt-cue .line .wt-w:nth-child(8){animation-delay:.28s}
.wt-cue .line .wt-w:nth-child(9){animation-delay:.32s}
.wt-cue .line .wt-w:nth-child(10){animation-delay:.36s}
.wt-cue .line .wt-w:nth-child(n+11){animation-delay:.40s}
.wt-cue .splat{position:absolute;background:#C22B1E;opacity:.62;animation:wt-doom-splat 2.8s steps(3,end) infinite}
.wt-cue .s1{left:calc(-2.6 * var(--wt-u));top:calc(-1.2 * var(--wt-u));width:calc(2 * var(--wt-u));height:calc(2.6 * var(--wt-u));border-radius:46% 54% 52% 48% / 60% 42% 58% 40%;animation-delay:-.4s}
.wt-cue .s2{right:calc(-2.2 * var(--wt-u));top:calc(24%);width:calc(1.7 * var(--wt-u));height:calc(1.7 * var(--wt-u));border-radius:58% 42% 46% 54% / 46% 58% 42% 54%;background:#8E1A10;animation-delay:-1.3s}
.wt-cue .s3{left:calc(12%);bottom:calc(-2 * var(--wt-u));width:calc(1.4 * var(--wt-u));height:calc(1.4 * var(--wt-u));border-radius:52% 48% 58% 42% / 44% 56% 44% 56%;animation-delay:-2.1s}
.wt-cue .blood{position:absolute;top:42%;left:50%;width:calc(1.5 * var(--wt-u));height:calc(1.5 * var(--wt-u));background:#D44830;box-shadow:calc(.4 * var(--wt-u)) calc(.4 * var(--wt-u)) 0 #8E1A10;animation:wt-doom-burst .5s steps(4,end) both;opacity:0}
.wt-cue .b1{--bx:calc(-19 * var(--wt-u));--by:calc(-11 * var(--wt-u));animation-delay:.02s}
.wt-cue .b2{--bx:calc(17 * var(--wt-u));--by:calc(-13 * var(--wt-u));animation-delay:.06s;background:#C22B1E}
.wt-cue .b3{--bx:calc(-15 * var(--wt-u));--by:calc(9 * var(--wt-u));animation-delay:.10s}
.wt-cue .b4{--bx:calc(21 * var(--wt-u));--by:calc(7 * var(--wt-u));animation-delay:.14s;background:#8E1A10}
.wt-cue .b5{--bx:calc(5 * var(--wt-u));--by:calc(-17 * var(--wt-u));animation-delay:.08s}
.wt-cue .b6{--bx:calc(-7 * var(--wt-u));--by:calc(15 * var(--wt-u));animation-delay:.12s;background:#C22B1E}
@keyframes wt-doom-in{0%{transform:translateX(calc(-46 * var(--wt-u))) rotate(-7deg);filter:brightness(4)}55%{transform:translateX(calc(1.6 * var(--wt-u))) rotate(1.2deg);filter:brightness(1.7)}100%{transform:translateX(0) rotate(0);filter:brightness(1)}}
@keyframes wt-doom-out{0%{transform:translateX(0);opacity:1;filter:brightness(1)}60%{filter:brightness(2.4) saturate(2)}100%{transform:translateX(calc(30 * var(--wt-u))) rotate(5deg);opacity:0}}
@keyframes wt-doom-glyph{0%{transform:translateY(calc(3.4 * var(--wt-u)));filter:brightness(5)}100%{transform:none;filter:none}}
@keyframes wt-doom-burst{0%{opacity:1;transform:translate(0,0) rotate(0)}100%{opacity:0;transform:translate(var(--bx),var(--by)) rotate(90deg)}}
@keyframes wt-doom-splat{0%,100%{opacity:.5;transform:scale(1)}50%{opacity:.72;transform:scale(1.12)}}
"""


def _doom95_theme() -> WebThemeDocument:
    return WebThemeDocument(
        name="DOOM95 HUD",
        concept=(
            "1995 DOS FPS 的绿色 CRT HUD：像素字、枪灰金属渐变字、血红泼溅点缀，"
            "绿色扫描线框+琥珀火花+底部弹药格；字幕像状态条一样硬切甩入，白闪一下。"
        ),
        palette={
            "primary": "#C22B1E",
            "secondary": "#8A949E",
            "background": "#0A140D",
            "accent": "#2ECC71",
            "text": "#C9D1D9",
        },
        stage_html=_DOOM95_STAGE_HTML,
        stage_css=_DOOM95_STAGE_CSS,
        cue_html=_DOOM95_CUE_HTML,
        cue_css=_DOOM95_CUE_CSS,
        notes="像素字体优先：Cubic 11/俐方体11号 → Cascadia/Consolas 等宽兜底。",
        appearance={
            "fontFamily": '"Cubic 11", "俐方体11号", "Cascadia Mono", "Consolas", monospace',
            "fontSize": 54,
            "bold": True,
            "italic": False,
            "color": "#C9D1D9",
            "strokeColor": "#10181E",
            "strokeWidth": 3.4,
            "stroke2Color": "",
            "stroke2Width": 0.0,
            "letterSpacing": 1.2,
        },
    )


def _chiral_port_theme() -> WebThemeDocument:
    """二十七轮金样例重建（agy 评审迭代版 v2）：遵从用户死亡搁浅视觉方案。

    首轮 agy 评审 3.0/10 的批评逐条落实：手印潮从"模糊光斑"改为 SVG 贝塞尔
    五指手印（金渐变+辉光）；奥德拉德克从"甲烷分子模型"改为两段式关节臂
    （上臂+肘关节+前臂+探头锤）+conic 伺服核+扫描灯（蓝→金呼吸）；Q-pid 从
    "隐形细线"改为双半环差速旋转（出场真的开环分离）+反向刻度内环+透视倾斜；
    金尘 8 粒加量提亮带拖尾；雨幕提亮+近景亮丝；焦油加粗为高光黑亮粘稠滴挂
    （下坠带 scaleY 拉伸）；底板换货箱材质（斜纹磨损+垂直渐变+中心光泽+顶部
    警示条纹+底部刻度+沉头螺丝+切角缺口）；手印压印带冲击波环+底板下沉回弹；
    **stage 氛围层整体在 calc(var(--wt-dur) - .3s) 淡出**（首轮尾帧残留
    "发霉暗斑"批评——条带模型下每个 cue 独立录带，stage 随 cue 退场即清屏）。
    """
    hand_svg = (
        '<svg class="hand" viewBox="0 0 100 120" preserveAspectRatio="none"><path fill="url(#wtHandGold)" d="M38 112 C28 108 20 95 24 82 C20 78 8 68 12 58 C15 50 24 55 28 64 C29 50 28 30 33 22 C37 15 44 16 45 25 C47 36 46 48 46 55 C49 44 48 18 53 10 C57 3 64 5 65 14 C66 28 65 46 64 55 C68 46 68 25 73 20 C77 15 84 18 83 27 C82 39 80 54 79 64 C84 58 87 42 92 40 C96 38 98 44 95 52 C90 68 86 84 80 98 C74 112 55 116 38 112 Z"/></svg>'
    )
    hand_defs = (
        '<svg width="0" height="0" style="position:absolute"><defs><linearGradient id="wtHandGold" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#F8F0D0" stop-opacity=".95"/><stop offset=".5" stop-color="#E8D48A" stop-opacity=".75"/><stop offset="1" stop-color="#B98F1E" stop-opacity=".5"/></linearGradient></defs></svg>'
    )
    stage_html = (
        hand_defs
        + '<div class="amb">'
        + '<div class="port-glow"></div>'
        + '<div class="rain"><i></i><i></i><i></i><i></i><i></i><i></i>'
          '<i></i><i></i><i></i><i></i><i></i><i></i><b class="near n1"></b>'
          '<b class="near n2"></b><b class="near n3"></b></div>'
        + '<i class="handprint hp1">' + hand_svg + '</i>'
        + '<i class="handprint hp2">' + hand_svg + '</i>'
        + '<i class="handprint hp3">' + hand_svg + '</i>'
        + '<i class="tar td1"></i>'
        + '<i class="tar td2"></i>'
        + '<i class="tar td3"></i>'
        + '</div>'
        + '<div class="vignette"></div>'
    )
    stage_css = '\n.wt-stage { position: absolute; inset: 0; overflow: hidden; pointer-events: none; }\n.amb { animation: wt-amb-out .3s ease-in calc(var(--wt-dur) - .3s) forwards; }\n@keyframes wt-amb-out { to { opacity: 0; } }\n.vignette {\n  position: absolute; left: 0; right: 0; bottom: 0; height: 32%;\n  background: radial-gradient(ellipse 78% 98% at 50% 100%, rgba(5,8,11,.34), transparent 72%);\n  animation: wt-amb-out .3s ease-in calc(var(--wt-dur) - .3s) forwards;\n}\n.port-glow {\n  position: absolute; left: 50%; bottom: 3%; width: 94%; height: 40%;\n  transform: translateX(-50%);\n  background: radial-gradient(58% 84% at 50% 90%, rgba(201,162,39,.22) 0%, rgba(74,107,122,.10) 46%, transparent 74%);\n  filter: blur(calc(.3 * var(--wt-u)));\n  animation: wt-glow-breathe 6.5s ease-in-out infinite;\n}\n@keyframes wt-glow-breathe { 0%,100% { opacity: .8; } 50% { opacity: 1; } }\n.rain {\n  position: absolute; left: 2%; right: 2%; bottom: 1%; height: 52%;\n  overflow: hidden; opacity: .52;\n  filter: blur(calc(.05 * var(--wt-u)));\n}\n.rain i {\n  position: absolute; top: -26%; width: calc(.13 * var(--wt-u)); height: 34%;\n  background: linear-gradient(180deg, transparent, rgba(240,226,160,.62) 55%, transparent);\n  animation: wt-rain-fall 1.9s linear infinite;\n}\n.rain i:nth-child(1) { left: 4%; animation-delay: -.15s; }\n.rain i:nth-child(2) { left: 11%; animation-delay: -.9s; height: 26%; }\n.rain i:nth-child(3) { left: 19%; animation-delay: -1.5s; }\n.rain i:nth-child(4) { left: 28%; animation-delay: -.55s; height: 22%; }\n.rain i:nth-child(5) { left: 37%; animation-delay: -1.2s; }\n.rain i:nth-child(6) { left: 46%; animation-delay: -.35s; height: 28%; }\n.rain i:nth-child(7) { left: 55%; animation-delay: -1.75s; }\n.rain i:nth-child(8) { left: 64%; animation-delay: -.7s; height: 24%; }\n.rain i:nth-child(9) { left: 73%; animation-delay: -1.35s; }\n.rain i:nth-child(10) { left: 82%; animation-delay: -.25s; height: 30%; }\n.rain i:nth-child(11) { left: 90%; animation-delay: -1.05s; }\n.rain i:nth-child(12) { left: 96%; animation-delay: -.5s; height: 20%; }\n.rain .near {\n  position: absolute; top: -30%; width: calc(.24 * var(--wt-u)); height: 44%;\n  background: linear-gradient(180deg, transparent, rgba(248,240,216,.8) 50%, transparent);\n  animation: wt-rain-fall 1.35s linear infinite;\n}\n.rain .n1 { left: 24%; animation-delay: -.4s; }\n.rain .n2 { left: 58%; animation-delay: -1.1s; }\n.rain .n3 { left: 84%; animation-delay: -.8s; }\n@keyframes wt-rain-fall {\n  0% { transform: translateY(-34%) skewX(-8deg); opacity: 0; }\n  16% { opacity: .9; }\n  100% { transform: translateY(160%) skewX(-8deg); opacity: 0; }\n}\n.handprint {\n  position: absolute; bottom: 11%;\n  width: calc(5.8 * var(--wt-u)); height: calc(7 * var(--wt-u));\n  opacity: .5;\n  filter: drop-shadow(0 0 calc(.9 * var(--wt-u)) rgba(201,162,39,.5));\n  animation: wt-hand-crawl 9s ease-in-out infinite;\n}\n.handprint .hand { display: block; width: 100%; height: 100%; }\n.hp1 { left: 5.5%; }\n.hp2 { left: 33%; bottom: 19.5%; --hp-scale: .72; --hp-rot: -8deg; animation-delay: -3.1s; }\n.hp3 { right: 6.5%; --hp-scale: .8; --hp-rot: 8deg; animation-delay: -6.2s; }\n@keyframes wt-hand-crawl {\n  0%,100% { transform: translateX(0) scale(var(--hp-scale,1)) rotate(var(--hp-rot,0deg)); opacity: .55; }\n  45% { transform: translateX(calc(1.8 * var(--wt-u))) scale(var(--hp-scale,1)) rotate(var(--hp-rot,0deg)); opacity: .88; }\n}\n.tar {\n  position: absolute; bottom: 4%;\n  width: calc(.7 * var(--wt-u)); height: calc(4.4 * var(--wt-u));\n  border-radius: 48% 48% 58% 58%;\n  background: linear-gradient(90deg, rgba(8,7,5,.85) 0%, rgba(22,19,14,.9) 45%, rgba(5,4,3,.88) 100%);\n  box-shadow: inset calc(.12 * var(--wt-u)) 0 0 rgba(232,212,138,.14), 0 0 calc(.5 * var(--wt-u)) rgba(0,0,0,.6);\n  animation: wt-tar-drip 4.6s cubic-bezier(.6,0,.9,.4) infinite;\n}\n.td1 { left: 16%; }\n.td2 { left: 63%; height: calc(3 * var(--wt-u)); animation-delay: -1.7s; }\n.td3 { right: 15%; animation-delay: -3s; }\n@keyframes wt-tar-drip {\n  0% { transform: translateY(-56%) scaleY(.5); opacity: 0; }\n  30% { opacity: .92; }\n  100% { transform: translateY(92%) scaleY(1.35); opacity: 0; }\n}\n'
    cue_html = (
        '<i class="odradek">'
        '<b class="shadow"></b>'
        '<b class="scan"></b>'
        '<b class="arm a1"><b class="joint"></b><b class="fore"></b></b>'
        '<b class="arm a2"><b class="joint"></b><b class="fore"></b></b>'
        '<b class="arm a3"><b class="joint"></b><b class="fore"></b></b>'
        '<b class="hub"></b><b class="eye"></b></i>'
        '<i class="qpid">'
        '<b class="half h1"></b><b class="half h2"></b><b class="tick"></b>'
        '</i>'
        '<i class="chiral k1"></i><i class="chiral k2"></i><i class="chiral k3"></i>'
        '<i class="chiral k4"></i><i class="chiral k5"></i><i class="chiral k6"></i>'
        '<i class="chiral k7"></i><i class="chiral k8"></i>'
        '<div class="strap"></div>'
        '<div class="plate">'
        '<b class="hazard"></b><b class="ruler"></b>'
        '<i class="screw s1"></i><i class="screw s2"></i>'
        '<i class="screw s3"></i><i class="screw s4"></i>'
        '<span class="tag">{{speaker}}</span>'
        '<div class="line">{{words}}</div>'
        '</div>'
        '<i class="splash sp1"></i><i class="splash sp2"></i><i class="splash sp3"></i>'
        '<i class="stamp">' + hand_svg + '</i>'
        '<b class="shock"></b>'
        '<div class="tar-swell"></div>'
    )
    cue_css = '\n.wt-cue { position: absolute; inset: 0; pointer-events: none; font-family: var(--wt-font); font-size: var(--wt-size); }\n.odradek {\n  z-index: 3;\n  position: absolute; right: 4.2%; bottom: 10%;\n  width: calc(14 * var(--wt-u)); height: calc(14 * var(--wt-u));\n  animation: wt-odr-in .62s cubic-bezier(.18,1.35,.32,1) both,\n             wt-odr-out .45s ease-in calc(var(--wt-dur) - .45s) forwards;\n}\n.odradek .shadow {\n  position: absolute; left: 50%; bottom: calc(-.9 * var(--wt-u));\n  width: calc(9 * var(--wt-u)); height: calc(1.5 * var(--wt-u));\n  margin-left: calc(-4.5 * var(--wt-u));\n  border-radius: 50%;\n  background: radial-gradient(50% 50%, rgba(0,0,0,.55), transparent 70%);\n  filter: blur(calc(.3 * var(--wt-u)));\n  animation: wt-shadow-breathe 4.4s ease-in-out infinite;\n}\n@keyframes wt-shadow-breathe { 0%,100% { transform: scaleX(1); opacity: .8; } 50% { transform: scaleX(.82); opacity: .5; } }\n@keyframes wt-odr-in {\n  0% { transform: translate(calc(9 * var(--wt-u)), calc(-8 * var(--wt-u))) rotate(-160deg) scale(.35); opacity: 0; }\n  60% { opacity: 1; }\n  100% { transform: none; opacity: 1; }\n}\n@keyframes wt-odr-out { to { transform: translateY(calc(5 * var(--wt-u))) rotate(60deg) scale(.7); opacity: 0; } }\n.odradek .hub {\n  position: absolute; left: 50%; top: 50%;\n  width: calc(2.5 * var(--wt-u)); height: calc(2.5 * var(--wt-u));\n  margin-left: calc(-1.25 * var(--wt-u)); margin-top: calc(-1.25 * var(--wt-u));\n  border-radius: 50%;\n  background:\n    radial-gradient(circle at 36% 30%, rgba(244,235,208,.85), transparent 42%),\n    conic-gradient(from 210deg, #8A7018, #4A3F12, #C9A227, #6B5A1F, #8A7018);\n  box-shadow: 0 0 calc(1.8 * var(--wt-u)) rgba(232,212,138,.5),\n              inset 0 0 calc(.6 * var(--wt-u)) rgba(244,235,208,.35);\n}\n.odradek .scan {\n  position: absolute; left: 50%; top: 50%;\n  width: calc(7 * var(--wt-u)); height: calc(9.5 * var(--wt-u));\n  margin-left: calc(-3.5 * var(--wt-u)); margin-top: calc(.6 * var(--wt-u));\n  background: linear-gradient(180deg, rgba(232,212,138,.24), transparent 78%);\n  clip-path: polygon(46% 0, 54% 0, 100% 100%, 0 100%);\n  transform-origin: 50% 0;\n  animation: wt-scan-sweep 3.6s ease-in-out infinite;\n}\n@keyframes wt-scan-sweep {\n  0%,100% { transform: rotate(-17deg); opacity: .3; }\n  50% { transform: rotate(11deg); opacity: .6; }\n}\n.odradek .eye {\n  position: absolute; left: 50%; top: 50%;\n  width: calc(.6 * var(--wt-u)); height: calc(.6 * var(--wt-u));\n  margin-left: calc(-.3 * var(--wt-u)); margin-top: calc(-.3 * var(--wt-u));\n  border-radius: 50%;\n  background: #7FD8E8;\n  box-shadow: 0 0 calc(.8 * var(--wt-u)) #7FD8E8, 0 0 calc(2 * var(--wt-u)) rgba(127,216,232,.45);\n  animation: wt-eye-scan 2.4s ease-in-out infinite;\n}\n@keyframes wt-eye-scan {\n  0%,100% { opacity: .45; }\n  50% { opacity: 1; background: #E8D48A; box-shadow: 0 0 calc(1 * var(--wt-u)) #E8D48A, 0 0 calc(2.4 * var(--wt-u)) rgba(232,212,138,.6); }\n}\n.odradek .arm {\n  position: absolute; left: 50%; top: 50%;\n  width: calc(.4 * var(--wt-u)); height: calc(4.9 * var(--wt-u));\n  margin-left: calc(-.2 * var(--wt-u));\n  transform-origin: 50% 0;\n  background: linear-gradient(90deg, #2E3439 0%, #C9A227 40%, #E8D48A 52%, #4A6B7A 100%);\n  border-radius: 2px;\n  box-shadow: 0 0 calc(.5 * var(--wt-u)) rgba(201,162,39,.4);\n  transform: rotate(var(--base, 0deg));\n  animation: wt-arm-in .62s cubic-bezier(.2,.85,.3,1) both,\n             wt-arm-sway 4.4s ease-in-out .62s infinite;\n}\n.odradek .joint {\n  position: absolute; top: calc(4.4 * var(--wt-u)); left: 50%;\n  width: calc(.72 * var(--wt-u)); height: calc(.72 * var(--wt-u));\n  margin-left: calc(-.36 * var(--wt-u));\n  border-radius: 50%;\n  background: radial-gradient(circle at 35% 30%, #F4EBD0, #8A7018 70%);\n  box-shadow: 0 0 calc(.5 * var(--wt-u)) rgba(232,212,138,.5), inset 0 0 calc(.2 * var(--wt-u)) rgba(0,0,0,.6);\n}\n.odradek .fore {\n  position: absolute; top: calc(4.72 * var(--wt-u)); left: 50%;\n  width: calc(.24 * var(--wt-u)); height: calc(3.2 * var(--wt-u));\n  margin-left: calc(-.12 * var(--wt-u));\n  transform-origin: 50% 0;\n  transform: rotate(38deg);\n  background: linear-gradient(180deg, #E8D48A, #4A6B7A);\n  border-radius: 2px;\n}\n.odradek .fore::after {\n  content: ""; position: absolute; left: 50%; bottom: calc(-.62 * var(--wt-u));\n  width: calc(1.05 * var(--wt-u)); height: calc(.56 * var(--wt-u));\n  margin-left: calc(-.52 * var(--wt-u));\n  border-radius: 26%;\n  background: linear-gradient(180deg, #F4EBD0, #8A7018);\n  box-shadow: 0 0 calc(.7 * var(--wt-u)) rgba(232,212,138,.7), inset 0 calc(.1 * var(--wt-u)) 0 rgba(255,255,255,.4);\n}\n.odradek .a1 { --base: 8deg; }\n.odradek .a2 { --base: 128deg; }\n.odradek .a3 { --base: 248deg; }\n@keyframes wt-arm-in {\n  from { transform: rotate(calc(var(--base, 0deg) + 680deg)); }\n  to { transform: rotate(var(--base, 0deg)); }\n}\n@keyframes wt-arm-sway {\n  0%,100% { transform: rotate(var(--base, 0deg)); }\n  50% { transform: rotate(calc(var(--base, 0deg) + 12deg)); }\n}\n.qpid {\n  z-index: 3;\n  mix-blend-mode: screen;\n  position: absolute; left: 50%; bottom: 16.5%;\n  width: calc(8.6 * var(--wt-u)); height: calc(8.6 * var(--wt-u));\n  margin-left: calc(-4.3 * var(--wt-u));\n  transform: perspective(30 * var(--wt-u)) rotateX(52deg);\n  animation: wt-qpid-in .7s cubic-bezier(.2,1.3,.3,1) both,\n             wt-qpid-open .45s ease-in calc(var(--wt-dur) - .45s) forwards;\n}\n@keyframes wt-qpid-in {\n  0% { opacity: 0; transform: perspective(30 * var(--wt-u)) rotateX(52deg) scale(2.4) rotate(-130deg); }\n  60% { opacity: 1; }\n  100% { opacity: 1; transform: perspective(30 * var(--wt-u)) rotateX(52deg); }\n}\n@keyframes wt-qpid-open { to { opacity: 0; transform: perspective(30 * var(--wt-u)) rotateX(64deg) scale(1.5); } }\n.qpid .half {\n  position: absolute; inset: 0;\n  border: calc(.32 * var(--wt-u)) solid rgba(201,162,39,.96);\n  border-radius: 50%;\n  box-shadow: 0 0 calc(1.4 * var(--wt-u)) rgba(232,212,138,.55), inset 0 0 calc(1.1 * var(--wt-u)) rgba(232,212,138,.3);\n  animation: wt-qpid-orbit 9s linear infinite;\n}\n.qpid .h1 { clip-path: inset(0 0 50% 0); }\n.qpid .h2 { clip-path: inset(50% 0 0 0); animation-direction: reverse; animation-duration: 7s; }\n@keyframes wt-qpid-orbit { to { transform: rotate(360deg); } }\n.qpid .tick {\n  position: absolute; inset: 20%;\n  border: 1px dashed rgba(232,212,138,.6);\n  border-radius: 50%;\n  animation: wt-tick-spin 3.4s linear infinite reverse;\n}\n@keyframes wt-tick-spin { to { transform: rotate(-360deg); } }\n.chiral {\n  z-index: 4;\n  position: absolute;\n  width: calc(1.15 * var(--wt-u)); height: calc(1.45 * var(--wt-u));\n  background: linear-gradient(165deg, #FBF4DC 0%, #E8D48A 38%, #C9A227 72%, #7A621A 100%);\n  clip-path: polygon(50% 0, 100% 36%, 76% 100%, 24% 100%, 0 36%);\n  filter: drop-shadow(0 0 calc(.8 * var(--wt-u)) rgba(251,244,220,.95));\n  opacity: 0;\n  animation: wt-chiral-in .78s cubic-bezier(.25,.9,.3,1) both,\n             wt-chiral-float 3.8s ease-in-out .95s infinite,\n             wt-chiral-out .4s ease-in calc(var(--wt-dur) - .42s) forwards;\n}\n.chiral::after {\n  content: ""; position: absolute; left: 50%; top: 12%;\n  width: calc(1.6 * var(--wt-u)); height: calc(.14 * var(--wt-u));\n  margin-left: calc(-.8 * var(--wt-u));\n  background: linear-gradient(90deg, transparent, rgba(232,212,138,.55), transparent);\n}\n.chiral.k1 { left: 16.5%; bottom: 15%; --cx: calc(-24 * var(--wt-u)); --cy: calc(-6 * var(--wt-u)); animation-delay: .26s, .95s, calc(var(--wt-dur) - .42s); }\n.chiral.k2 { left: 21.5%; bottom: 20%; --cx: calc(-19 * var(--wt-u)); --cy: calc(4 * var(--wt-u)); animation-delay: .33s, 1.05s, calc(var(--wt-dur) - .42s); }\n.chiral.k3 { left: 27.5%; bottom: 11%; --cx: calc(-14 * var(--wt-u)); --cy: calc(7 * var(--wt-u)); animation-delay: .4s, 1.15s, calc(var(--wt-dur) - .42s); }\n.chiral.k4 { left: 34%; bottom: 17%; --cx: calc(-9 * var(--wt-u)); --cy: calc(-8 * var(--wt-u)); animation-delay: .47s, 1s, calc(var(--wt-dur) - .42s); }\n.chiral.k5 { right: 33%; bottom: 14%; --cx: calc(12 * var(--wt-u)); --cy: calc(-7 * var(--wt-u)); animation-delay: .3s, 1s, calc(var(--wt-dur) - .42s); }\n.chiral.k6 { right: 27%; bottom: 19%; --cx: calc(17 * var(--wt-u)); --cy: calc(5 * var(--wt-u)); animation-delay: .37s, 1.1s, calc(var(--wt-dur) - .42s); }\n.chiral.k7 { right: 21.5%; bottom: 11%; --cx: calc(22 * var(--wt-u)); --cy: calc(7 * var(--wt-u)); animation-delay: .44s, 1.2s, calc(var(--wt-dur) - .42s); }\n.chiral.k8 { right: 16.5%; bottom: 16%; --cx: calc(27 * var(--wt-u)); --cy: calc(-5 * var(--wt-u)); animation-delay: .51s, 1.08s, calc(var(--wt-dur) - .42s); }\n@keyframes wt-chiral-in {\n  0% { transform: translate(var(--cx, 0px), var(--cy, 0px)) scale(.3) rotate(-55deg); opacity: 0; }\n  100% { transform: none; opacity: .95; }\n}\n@keyframes wt-chiral-float {\n  0%,100% { transform: translateY(0) rotate(0deg); }\n  50% { transform: translateY(calc(-.55 * var(--wt-u))) rotate(10deg); }\n}\n@keyframes wt-chiral-out { to { transform: translateY(calc(3.2 * var(--wt-u))) scale(.22); opacity: 0; } }\n.strap {\n  position: absolute; left: 12.2%; right: 12.2%; bottom: 13.6%;\n  height: calc(.55 * var(--wt-u));\n  background: linear-gradient(180deg, #8A7A2E 0%, #E8D48A 28%, #C9A227 55%, #6B5A1F 100%);\n  box-shadow: 0 calc(.16 * var(--wt-u)) calc(.5 * var(--wt-u)) rgba(0,0,0,.55),\n              0 0 calc(.9 * var(--wt-u)) rgba(201,162,39,.4);\n  clip-path: polygon(.4% 0, 99.6% 0, 99.3% 100%, .7% 100%);\n  animation: wt-strap-in .55s cubic-bezier(.2,1,.3,1) .2s both,\n             wt-strap-out .4s ease-in calc(var(--wt-dur) - .46s) forwards;\n}\n@keyframes wt-strap-in { from { transform: scaleX(0); opacity: 0; } to { transform: none; opacity: 1; } }\n@keyframes wt-strap-out { to { transform: scaleX(.02); opacity: 0; } }\n.plate {\n  z-index: 2;\n  position: absolute; left: 13%; right: 13%; bottom: 8%;\n  padding: calc(1.6 * var(--wt-u)) calc(2.7 * var(--wt-u)) calc(1.8 * var(--wt-u));\n  box-sizing: border-box;\n  background:\n    repeating-linear-gradient(46deg, rgba(255,255,255,.016) 0 1px, transparent 1px 4px),\n    radial-gradient(120% 150% at 50% -18%, rgba(232,212,138,.10) 0%, transparent 52%),\n    linear-gradient(180deg, rgba(46,52,58,.94) 0%, rgba(22,26,30,.965) 34%, rgba(10,12,14,.975) 100%);\n  box-shadow:\n    0 0 calc(3 * var(--wt-u)) rgba(201,162,39,.24),\n    0 calc(.55 * var(--wt-u)) calc(2.4 * var(--wt-u)) rgba(0,0,0,.6),\n    inset 0 calc(.14 * var(--wt-u)) 0 rgba(232,212,138,.32),\n    inset 0 calc(-.16 * var(--wt-u)) 0 rgba(138,112,24,.55),\n    inset 0 0 calc(2 * var(--wt-u)) rgba(74,107,122,.18);\n  clip-path: polygon(1.1% 0, 6% 0, 8% 5%, 92% 5%, 94% 0, 98.9% 0, 100% 15%, 100% 88%, 97% 100%, 3% 100%, 0 88%, 0 15%);\n  animation: wt-plate-in .72s cubic-bezier(.2,1.15,.3,1) .28s both,\n             wt-plate-impact .32s cubic-bezier(.3,1.6,.5,1) .74s,\n             wt-plate-out .5s ease-in calc(var(--wt-dur) - .5s) forwards;\n}\n@keyframes wt-plate-in {\n  0% { clip-path: polygon(48.5% 44%, 51.5% 44%, 51.5% 100%, 48.5% 100%); opacity: 0; filter: brightness(2.4) saturate(.35); }\n  55% { opacity: 1; filter: brightness(1.45); }\n  100% { clip-path: polygon(1.1% 0, 6% 0, 8% 5%, 92% 5%, 94% 0, 98.9% 0, 100% 15%, 100% 88%, 97% 100%, 3% 100%, 0 88%, 0 15%); opacity: 1; filter: none; }\n}\n@keyframes wt-plate-impact {\n  0% { transform: translateY(0); }\n  38% { transform: translateY(calc(.4 * var(--wt-u))); }\n  100% { transform: translateY(0); }\n}\n@keyframes wt-plate-out {\n  to { transform: translateY(calc(1.6 * var(--wt-u))) scaleY(.8); opacity: 0; filter: brightness(.3) sepia(.4); }\n}\n.plate .hazard {\n  position: absolute; top: 0; left: 12%; width: 76%; height: calc(.42 * var(--wt-u));\n  background: repeating-linear-gradient(100deg, rgba(232,194,39,.85) 0 calc(.55 * var(--wt-u)), rgba(16,13,9,.9) calc(.55 * var(--wt-u)) calc(1.1 * var(--wt-u)));\n  opacity: .8;\n  filter: drop-shadow(0 1px 0 rgba(0,0,0,.5));\n}\n.plate .ruler {\n  position: absolute; bottom: calc(.5 * var(--wt-u)); left: 6%; width: 88%; height: calc(.3 * var(--wt-u));\n  background: repeating-linear-gradient(90deg, rgba(232,212,138,.38) 0 2px, transparent 2px calc(.9 * var(--wt-u)));\n  opacity: .7;\n}\n.plate .screw {\n  position: absolute;\n  width: calc(.66 * var(--wt-u)); height: calc(.66 * var(--wt-u));\n  border-radius: 50%;\n  background: radial-gradient(circle at 34% 28%, #9AA4AD 0%, #4A525A 48%, #171B1F 100%);\n  box-shadow: inset calc(.1 * var(--wt-u)) calc(.08 * var(--wt-u)) 0 rgba(255,255,255,.22),\n              inset 0 0 calc(.2 * var(--wt-u)) rgba(0,0,0,.8),\n              0 0 calc(.35 * var(--wt-u)) rgba(0,0,0,.7);\n}\n.plate .screw::after {\n  content: ""; position: absolute; left: 18%; top: 46%; width: 64%; height: calc(.09 * var(--wt-u));\n  background: rgba(5,6,8,.9); border-radius: 2px; transform: rotate(38deg);\n}\n.plate .s1 { left: 2.6%; top: 24%; }\n.plate .s2 { right: 2.6%; top: 24%; }\n.plate .s3 { left: 2.6%; bottom: 8%; }\n.plate .s4 { right: 2.6%; bottom: 8%; }\n.stamp {\n  z-index: 5;\n  position: absolute; left: 11%; bottom: 12.2%;\n  width: calc(11 * var(--wt-u)); height: calc(13.2 * var(--wt-u));\n  opacity: 0;\n  filter: drop-shadow(0 0 calc(1.5 * var(--wt-u)) rgba(232,212,138,.85))\n          drop-shadow(0 0 calc(.4 * var(--wt-u)) rgba(255,248,223,.9));\n  animation: wt-stamp-in .5s cubic-bezier(.3,1.2,.4,1) .72s both,\n             wt-stamp-out .45s ease-in calc(var(--wt-dur) - .45s) forwards;\n}\n.stamp .hand { display: block; width: 100%; height: 100%; }\n.stamp .hand path { stroke: #FFF4D0; stroke-width: 2.2; stroke-opacity: .85; }\n@keyframes wt-stamp-in {\n  0% { transform: scale(1.8) rotate(-10deg); opacity: 0; }\n  55% { opacity: 1; }\n  100% { transform: rotate(-10deg); opacity: .72; }\n}\n@keyframes wt-stamp-out { to { transform: translateY(calc(-6.5 * var(--wt-u))) rotate(14deg) scale(1.15); opacity: 0; } }\n.shock {\n  z-index: 5;\n  position: absolute; left: 14.5%; bottom: 15.5%;\n  width: calc(6 * var(--wt-u)); height: calc(6 * var(--wt-u));\n  border: calc(.14 * var(--wt-u)) solid rgba(232,212,138,.85);\n  border-radius: 50%;\n  opacity: 0;\n  animation: wt-shock .5s cubic-bezier(.2,.8,.4,1) .74s both;\n}\n@keyframes wt-shock {\n  0% { transform: scale(.2); opacity: .95; }\n  100% { transform: scale(2.3); opacity: 0; }\n}\n.splash {\n  z-index: 3;\n  position: absolute; bottom: 21.6%;\n  width: calc(.55 * var(--wt-u)); height: calc(.16 * var(--wt-u));\n  background: radial-gradient(50% 50% at 50% 50%, rgba(248,240,216,.9), rgba(232,212,138,.35) 60%, transparent);\n  border-radius: 50%;\n  opacity: 0;\n  animation: wt-splash 1.8s ease-out infinite;\n}\n.splash::after {\n  content: ""; position: absolute; left: 50%; top: 100%;\n  width: calc(.1 * var(--wt-u)); height: calc(.32 * var(--wt-u));\n  margin-left: calc(-.05 * var(--wt-u));\n  background: linear-gradient(180deg, rgba(248,240,216,.7), transparent);\n}\n.splash.sp1 { left: 24%; animation-delay: .2s; }\n.splash.sp2 { left: 52%; animation-delay: .9s; }\n.splash.sp3 { left: 76%; animation-delay: 1.4s; }\n@keyframes wt-splash {\n  0% { transform: scaleX(.3); opacity: 0; }\n  15% { transform: scaleX(1.45); opacity: .9; }\n  45% { transform: scaleX(.7); opacity: 0; }\n  100% { opacity: 0; }\n}\n.tar-swell {\n  z-index: 6;\n  position: absolute; left: 11.2%; right: 11.2%; bottom: 6.9%;\n  height: calc(13 * var(--wt-u));\n  transform: scaleY(0); transform-origin: 50% 100%;\n  background:\n    repeating-radial-gradient(circle at 50% 0, rgba(232,212,138,.05) 0 1px, transparent 1px calc(.8 * var(--wt-u))),\n    linear-gradient(180deg, rgba(20,15,10,0) 0%, rgba(12,9,6,.92) 46%, rgba(4,3,2,.98) 100%);\n  box-shadow: 0 calc(-.5 * var(--wt-u)) calc(2 * var(--wt-u)) rgba(0,0,0,.75),\n              0 calc(-.2 * var(--wt-u)) calc(.6 * var(--wt-u)) rgba(232,212,138,.18);\n  border-radius: 46% 42% 4% 4% / 22% 18% 4% 4%;\n  clip-path: polygon(0 12%, 6% 5%, 13% 9%, 21% 3%, 29% 8%, 37% 2%, 45% 7%, 53% 3%, 61% 8%, 69% 2%, 77% 7%, 85% 3%, 92% 8%, 100% 12%, 100% 100%, 0 100%);\n  animation: wt-swell-rise .5s cubic-bezier(.5,0,.8,.6) calc(var(--wt-dur) - .52s) forwards,\n             wt-swell-fade .13s ease-out calc(var(--wt-dur) - .1s) forwards;\n}\n@keyframes wt-swell-rise { to { transform: scaleY(1); } }\n@keyframes wt-swell-fade { to { opacity: 0; } }\n.tag:empty { display: none; }\n.tag {\n  display: inline-block;\n  margin: 0 0 calc(.5 * var(--wt-u)) calc(.9 * var(--wt-u));\n  padding: calc(.14 * var(--wt-u)) calc(.75 * var(--wt-u));\n  font-size: calc(var(--wt-size) * .3);\n  letter-spacing: .22em; font-weight: 600;\n  color: #E8D48A;\n  background: linear-gradient(90deg, rgba(28,24,16,.9), rgba(38,32,20,.72));\n  border: 1px solid rgba(201,162,39,.62);\n  box-shadow: inset 0 0 calc(.6 * var(--wt-u)) rgba(201,162,39,.2);\n  clip-path: polygon(3% 0, 100% 0, 97% 100%, 0 100%);\n}\n.line {\n  position: relative;\n  font-weight: 800;\n  letter-spacing: calc(.14 * var(--wt-u));\n  line-height: 1.3;\n  filter:\n    drop-shadow(0 calc(.12 * var(--wt-u)) 0 rgba(14,11,6,.9))\n    drop-shadow(0 calc(-.1 * var(--wt-u)) 0 rgba(14,11,6,.8))\n    drop-shadow(calc(.1 * var(--wt-u)) 0 0 rgba(14,11,6,.75))\n    drop-shadow(calc(-.1 * var(--wt-u)) 0 0 rgba(14,11,6,.75))\n    drop-shadow(0 0 calc(.8 * var(--wt-u)) rgba(232,212,138,.45));\n  animation: wt-text-fade .42s ease-in calc(var(--wt-dur) - .42s) forwards;\n}\n@keyframes wt-text-fade {\n  to { opacity: 0; transform: translateY(calc(-.7 * var(--wt-u))); filter: sepia(.75) brightness(.45); }\n}\n.wt-w {\n  display: inline-block;\n  background: linear-gradient(180deg, #FFF8DF 4%, #EDDA96 36%, #C9A227 70%, #96741B 100%);\n  -webkit-background-clip: text;\n  background-clip: text;\n  color: transparent;\n  animation: wt-glyph-in .6s cubic-bezier(.16,1.3,.3,1) both;\n}\n.wt-w:nth-child(1) { animation-delay: .78s; }\n.wt-w:nth-child(2) { animation-delay: .83s; }\n.wt-w:nth-child(3) { animation-delay: .88s; }\n.wt-w:nth-child(4) { animation-delay: .93s; }\n.wt-w:nth-child(5) { animation-delay: .98s; }\n.wt-w:nth-child(6) { animation-delay: 1.03s; }\n.wt-w:nth-child(7) { animation-delay: 1.08s; }\n.wt-w:nth-child(8) { animation-delay: 1.13s; }\n.wt-w:nth-child(9) { animation-delay: 1.18s; }\n.wt-w:nth-child(10) { animation-delay: 1.23s; }\n.wt-w:nth-child(n+11) { animation-delay: 1.28s; }\n@keyframes wt-glyph-in {\n  0% { transform: translateY(calc(1.1 * var(--wt-u))) scaleY(.3) skewX(14deg); opacity: 0; filter: blur(calc(.4 * var(--wt-u))); }\n  62% { transform: translateY(calc(-.12 * var(--wt-u))) scaleY(1.06); opacity: 1; filter: blur(0) brightness(1.55); }\n  100% { transform: none; opacity: 1; filter: none; }\n}\n'
    return WebThemeDocument(
        name="Chiral Port（死亡搁浅·金痕口岸）",
        concept=(
            "死亡搁浅底层口岸：金色手印潮 .handprint（SVG 五指）沿字幕带爬行；"
            "Q-pid 腕环 .qpid 双半环锁死对焦；奥德拉德克传感器 .odradek 两段式"
            "三臂旋转锁定；手印金尘 .chiral 从两侧汇入货箱底板；焦油垂滴 .tar "
            "沿框缘下滑；窄雨幕 .rain 贴字幕带刷过；大手印压印 .stamp 拍出字幕；"
            "口岸光斑 .port-glow 打亮字幕带。入场=传感器急转锁定→金尘拼合底板"
            "→手印压印出字；出场=Q-pid 开环、底板被焦油吞没、字随手印褪金。"
        ),
        palette={
            "primary": "#C9A227",
            "secondary": "#4A6B7A",
            "background": "#0B1014",
            "accent": "#E8D48A",
            "text": "#F4EBD0",
        },
        stage_html=stage_html,
        stage_css=stage_css,
        cue_html=cue_html,
        cue_css=cue_css,
        notes=(
            "死亡搁浅风格：金色手印压印出字，奥德拉德克传感器旋转锁定，"
            "出场时焦油吞没底板、字幕随金褪去。"
        ),
        appearance={
            "fontFamily": '"Source Han Sans CN", "Noto Sans SC", "Microsoft YaHei UI", sans-serif',
            "fontSize": 56,
            "bold": True,
            "italic": False,
            "color": "#F4EBD0",
            "strokeColor": "#14100A",
            "strokeWidth": 3.4,
            "stroke2Color": "",
            "stroke2Width": 0.0,
            "letterSpacing": 1.6,
        },
    )


_BUILTIN_THEME_BUILDERS = {
    "balatro-joker": _balatro_theme,
    "clean-glass": lambda: _CLEAN_THEME,
    "doom95": lambda: _doom95_theme(),
    "chiral-port": _chiral_port_theme,
}


def builtin_web_themes() -> dict[str, WebThemeDocument]:
    return {key: builder() for key, builder in _BUILTIN_THEME_BUILDERS.items()}


def fallback_web_theme(instruction: str = "") -> WebThemeDocument:
    """Deterministic offline fallback picked from the user instruction."""
    text = str(instruction or "").casefold()
    for token, key in (
        ("小丑", "balatro-joker"), ("balatro", "balatro-joker"),
        ("赌", "balatro-joker"), ("卡牌", "balatro-joker"), ("joker", "balatro-joker"),
        ("doom", "doom95"), ("像素", "doom95"), ("pixel", "doom95"),
        ("复古", "doom95"), ("retro", "doom95"), ("fps", "doom95"),
        ("死亡搁浅", "chiral-port"), ("death stranding", "chiral-port"),
        ("手印", "chiral-port"), ("chiral", "chiral-port"), ("搁浅", "chiral-port"),
    ):
        if token in text:
            return builtin_web_themes()[key]
    return builtin_web_themes()["clean-glass"]


_SECTION_MARKER_RE = re.compile(r"^\s*={2,}\s*([A-Za-z_]+)\s*={2,}\s*$")
_SECTION_KEYS = {
    "NAME": "name",
    "CONCEPT": "concept",
    "PALETTE": "palette",
    "APPEARANCE": "appearance",
    "STAGE_HTML": "stageHtml",
    "STAGE_CSS": "stageCss",
    "CUE_HTML": "cueHtml",
    "CUE_CSS": "cueCss",
    "NOTES": "notes",
}


def parse_web_theme_sections(text: str) -> dict[str, Any]:
    """Parse the ===SECTION=== plain-text protocol into a theme payload.

    Transport for theme generation: HTML/CSS sections live verbatim between
    markers instead of being JSON-escaped — embedding big HTML/CSS inside a
    JSON string is the single most common way for structured-output models
    (DeepSeek et al.) to produce an invalid payload. Accepts leading prose
    before the first marker; fenced blocks at section edges are stripped.
    """
    payload: dict[str, Any] = {}
    current: str | None = None
    buffer: list[str] = []
    for line in str(text or "").splitlines():
        match = _SECTION_MARKER_RE.match(line)
        if match is not None:
            if current is not None:
                payload[current] = _clean_section("\n".join(buffer))
            current = _SECTION_KEYS.get(str(match.group(1)).upper())
            buffer = []
            continue
        if current is not None:
            buffer.append(line)
    if current is not None:
        payload[current] = _clean_section("\n".join(buffer))
    if "palette" in payload:
        payload["palette"] = _parse_palette_entries(payload["palette"])
    if "appearance" in payload:
        payload["appearance"] = _parse_appearance_entries(payload["appearance"])
    return payload


def _parse_appearance_entries(body: str) -> dict[str, Any]:
    """`fontFamily=...` / `fontSize=58` style k=v lines (one key per line)."""
    appearance: dict[str, Any] = {}
    for line in str(body or "").splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        raw = value.strip()
        if key == "fontFamily":
            appearance["fontFamily"] = raw
        elif key in ("fontSize", "strokeWidth", "stroke2Width", "letterSpacing"):
            try:
                appearance[key] = float(raw)
            except ValueError:
                continue
        elif key in ("bold", "italic"):
            appearance[key] = raw.strip().lower() not in {"0", "false", "no", "否", "off"}
        elif key in ("color", "strokeColor", "stroke2Color"):
            appearance[key] = raw
    return appearance


def _clean_section(body: str) -> str:
    text = str(body or "").strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().casefold() in {"```", "```html", "```css", "```text"}:
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _parse_palette_entries(body: str) -> dict[str, str]:
    palette: dict[str, str] = {}
    for token in str(body or "").replace(",", " ").replace(";", " ").split():
        if "=" not in token:
            continue
        key, _, value = token.partition("=")
        palette[key.strip().lower()] = value.strip()
    return palette


def substitute_placeholders(
    cue_html: str,
    *,
    text: str,
    speaker: str = "",
    translation: str = "",
) -> str:
    """Fill the v1 placeholders (Python side mirrors the TSX runtime)."""
    escaped = (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("\n", "<br>")
    )
    words = "".join(
        f'<span class="wt-w">{char.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")}</span>'
        if not char.isspace() else " "
        for char in str(text or "")
    )
    speaker_escaped = (
        str(speaker or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    translation_escaped = (
        str(translation or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    html = _PLACEHOLDER_RE.sub(
        lambda match: {
            "text": escaped,
            "words": words,
            "speaker": speaker_escaped,
            "translation": translation_escaped,
        }[match.group(1)],
        str(cue_html or ""),
    )
    return html


# ---------------------------------------------------------------------------
# Theme archives — standalone, drag-anywhere asset files (2026-09-02)
# ---------------------------------------------------------------------------

ARCHIVE_DIR_SUFFIX = ".2byte-theme"
ARCHIVE_DEMO_SECONDS = 3.4

# Live 预览驱动（十九轮起；二十四轮修订）。关键纪律与 TSX 运行时相同——WAAPI
# pause() 是异步 pending，必须 await ready 再写 currentTime，否则帧内容会被
# pending pause 结算覆盖。二十四轮两修：
# ① __2bytePlay 不再把 play() 打到已完成的有限动画上——WAAPI 语义是 play()
#   作用于 finished 的正向动画会把 currentTime 回卷到 0 重播（"1s 入场在 3s
#   字幕里重复 3 次"的根因：每次重同步都重播入场）。已完成的动画钉在末态。
# ② __2byteSeek 同步 --wt-t/--wt-at/--wt-p token（与 TSX 运行时对齐，供
#   用 calc(var(--wt-t)) 表达时间的主题在 live 页同样成立）。
_LIVE_DRIVER_SCRIPT = """
window.__2byteSeek = async function (cueMs, stageMs) {
  // 二十一轮：ready 等待 60ms 封顶——Animation.ready 在动画被取消/替换时
  // 可能永不结算，整页 evaluate 挂死=播放冻成静止帧（用户实测重播十几次
  // 后卡死）。scrub 精度损失可忽略（后续帧会覆盖）。
  var capped = function (p) {
    return Promise.race([p, new Promise(function (res) { setTimeout(res, 60); })]);
  };
  var stage = document.querySelector('.wt-stage');
  var cue = document.getElementById('wt-cue');
  async function scrub(root, tMs) {
    if (!root) return;
    var anims = root.getAnimations({subtree: true});
    for (var i = 0; i < anims.length; i++) { try { anims[i].pause(); } catch (e) {} }
    for (var j = 0; j < anims.length; j++) {
      try { await capped(anims[j].ready); } catch (e) {}
      try { anims[j].currentTime = tMs; } catch (e) {}
    }
  }
  await scrub(stage, stageMs);
  await scrub(cue, cueMs);
  // 二十四轮：与 TSX 运行时同款 token——部分主题用 var(--wt-t) 参与计算。
  try {
    var scope = document.querySelector('.wt-scope');
    if (scope) {
      var dRaw = getComputedStyle(scope).getPropertyValue('--wt-dur') || '0s';
      var durMs = (parseFloat(dRaw) || 0) * 1000;
      var progress = durMs > 0 ? Math.max(0, Math.min(1, cueMs / durMs)) : 0;
      var s = scope.style;
      s.setProperty('--wt-t', Math.max(0, cueMs) + 'ms');
      s.setProperty('--wt-at', Math.max(0, stageMs) + 'ms');
      s.setProperty('--wt-p', String(Math.round(progress * 1000) / 1000));
    }
  } catch (e) {}
};
// 二十轮引入自由播放；二十四轮修正 play() 语义：已完成的有限动画（入场/
// 出场这类一次性 keyframes）钉在末态，只有未完成/无限动画继续走。
window.__2bytePlay = async function (cueMs, stageMs, rate) {
  await window.__2byteSeek(cueMs, stageMs);
  var stage = document.querySelector('.wt-stage');
  var cue = document.getElementById('wt-cue');
  function play(root, r) {
    if (!root) return;
    var anims = root.getAnimations({subtree: true});
    for (var i = 0; i < anims.length; i++) {
      var a = anims[i];
      try {
        a.playbackRate = r;
        var end = Infinity;
        try {
          var timing = a.effect && a.effect.getComputedTiming();
          if (timing && Number.isFinite(timing.endTime)) end = timing.endTime;
        } catch (e) {}
        if (Number.isFinite(end) && end > 0 && (a.currentTime == null || a.currentTime >= end)) {
          a.currentTime = end;  // 钉末态：play() 会回卷 finished 动画重播
          a.pause();
        } else {
          a.play();
        }
      } catch (e) {}
    }
  }
  play(stage, rate);
  play(cue, rate);
};
// 二十二轮（换字快速路径）：同主题换文案不重载页面——用内嵌模板重建 cue 层
// DOM（Python 侧 substitute_placeholders 的 JS 镜像）；重建后由调用方重新
// __2bytePlay/__2byteSeek 同步动画（新 DOM = 新动画实例）。换页 1-2s vs 换字
// ~50ms——cue 切换不再丢入场首帧。
window.__2byteSetCue = function (text, speaker) {
  var cue = document.getElementById('wt-cue');
  var template = window.__2byteCueTemplate;
  if (!cue || typeof template !== 'string') return false;
  function esc(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  var s = String(text == null ? '' : text);
  var escaped = esc(s).replace(/\\n/g, '<br>');
  var words = '';
  for (var i = 0; i < s.length; i++) {
    var ch = s[i];
    words += /\s/.test(ch) ? ' ' : '<span class="wt-w">' + esc(ch) + '</span>';
  }
  var html = template
    .replace(/\{\{\s*text\s*\}\}/g, escaped)
    .replace(/\{\{\s*words\s*\}\}/g, words)
    .replace(/\{\{\s*speaker\s*\}\}/g, esc(String(speaker || '')))
    .replace(/\{\{\s*translation\s*\}\}/g, '');
  cue.innerHTML = html;
  return true;
};
"""


def theme_archive_html(
    theme: Mapping[str, Any],
    *,
    sample_text: str = "这是字幕特效的动画演示",
    speaker: str = "",
    duration_seconds: float = ARCHIVE_DEMO_SECONDS - 1.0,
    auto_replay: bool = True,
) -> str:
    """Self-contained HTML archive: theme CSS + sample cue + auto-replay loop.

    Any browser plays the real animation on double-click (no Remotion, no
    build). The full theme JSON rides along in a data island so the app (and
    users) can re-import the exact theme later. ``auto_replay=False`` plus
    the embedded ``__2byteSeek`` driver turns the same document into the
    live preview page (round 19: real-time frame pump for the video layer).
    """
    document = WebThemeDocument.from_dict(dict(theme))
    payload = json.dumps(document.to_dict(), ensure_ascii=False).replace("</", "<\\/")
    # 二十二轮：内嵌原始 cue 模板（含占位符），__2byteSetCue 换字不换页。
    cue_template_json = json.dumps(document.cue_html, ensure_ascii=False).replace("</", "<\\/")
    cue_html = substitute_placeholders(
        document.cue_html, text=sample_text, speaker=speaker,
    )
    # 十八轮：档案演示注入主题自带外观（像素字体栈/主题文字色），
    # 双击浏览器打开就是主题设计本貌，而不是工程默认外观。
    look = effective_appearance(document.to_dict())
    duration = max(0.2, float(duration_seconds))
    replay_script = (
        f"setInterval(replay, {int(ARCHIVE_DEMO_SECONDS * 1000)});\n"
        "  frame.addEventListener('click', replay);"
        if auto_replay
        else ""
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{html_escape(document.name)} · 2ByteASR 字幕特效档案</title>
<style>
  html, body {{ margin: 0; height: 100%; background: transparent; overflow: hidden; }}
  .wt-frame {{ position: relative; width: 100%; height: 100%; overflow: hidden; }}
  .wt-scope {{ position: absolute; inset: 0;
    --wt-font: {look["fontFamily"]};
    --wt-size: {float(look["fontSize"]):.0f}px; --wt-weight: {"700" if look["bold"] else "400"}; --wt-slant: {"italic" if look["italic"] else "normal"}; --wt-color: {look["color"]};
    --wt-stroke: {look["strokeColor"]}; --wt-stroke-w: {float(look["strokeWidth"]):.1f}px; --wt-stroke2: {look["stroke2Color"]}; --wt-stroke2-w: {float(look["stroke2Width"]):.1f}px;
    --wt-spacing: {float(look["letterSpacing"]):.1f}px; --wt-u: 12px; --wt-dur: {duration:.3f}s; --wt-t: 0s; --wt-at: 3; --wt-p: 0;
    display: flex; align-items: flex-end; justify-content: center;
    padding-bottom: 10vh; box-sizing: border-box;
  }}
  .wt-stage {{ position: absolute; inset: 0; }}
  .wt-cue {{ position: relative; }}
{document.stage_css}
{document.cue_css}
</style>
</head>
<body>
<div class="wt-frame" id="wt-frame">
  <div class="wt-scope">
    <div class="wt-stage">{document.stage_html}</div>
    <div class="wt-cue" id="wt-cue">{cue_html}</div>
  </div>
</div>
<script type="application/json" id="wt-theme-data">{payload}</script>
<script>window.__2byteCueTemplate = {cue_template_json};</script>
<script>
{_LIVE_DRIVER_SCRIPT}
</script>
<script>
(function () {{
  var frame = document.getElementById('wt-frame');
  var cue = document.getElementById('wt-cue');
  if (!frame || !cue) return;
  function replay() {{
    var clone = cue.cloneNode(true);
    cue.parentNode.replaceChild(clone, cue);
    cue = clone;
  }}
  {replay_script}
}})();
</script>
</body>
</html>
"""


def export_theme_archive(
    theme: Mapping[str, Any],
    dest_dir: str | os.PathLike[str],
    *,
    sample_text: str = "这是字幕特效的动画演示",
    speaker: str = "",
) -> Path:
    """Write `<name>.2byte-theme/` with theme.html (animated) + theme.json."""
    document = WebThemeDocument.from_dict(dict(theme))
    safe = re.sub(r"[^0-9A-Za-z_-]+", "_", document.name).strip("_") or "theme"
    folder = Path(dest_dir) / f"{safe}{ARCHIVE_DIR_SUFFIX}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "theme.json").write_text(
        json.dumps(document.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8",
    )
    page = folder / "theme.html"
    page.write_text(
        theme_archive_html(document.to_dict(), sample_text=sample_text, speaker=speaker),
        encoding="utf-8",
    )
    return folder


def import_theme_archive(source: str | os.PathLike[str]) -> dict[str, Any]:
    """Load a theme back from an archive folder / theme.html / theme.json.

    Returns the validated theme dict; raises WebThemeValidationError on
    anything that is not a 2ByteASR web theme archive.
    """
    path = Path(source)
    candidates: list[Path] = []
    if path.is_dir():
        candidates.extend([path / "theme.json", path / "theme.html"])
    else:
        candidates.append(path)
    for candidate in candidates:
        if not candidate.is_file():
            continue
        text = candidate.read_text(encoding="utf-8", errors="replace")
        if candidate.suffix.lower() == ".html":
            match = re.search(
                r'<script[^>]*id="wt-theme-data"[^>]*>(.*?)</script>',
                text, flags=re.DOTALL,
            )
            if not match:
                raise WebThemeValidationError(
                    f"{candidate.name} 里没有 wt-theme-data 数据岛，不是 2ByteASR 字幕特效档案。"
                )
            text = match.group(1).replace("<\\/", "</")
        payload = json.loads(text)
        if not isinstance(payload, Mapping):
            raise WebThemeValidationError("档案数据不是 JSON 对象。")
        return WebThemeDocument.from_dict(dict(payload)).to_dict()
    raise WebThemeValidationError(f"找不到可导入的档案文件：{path}")


__all__ = [
    "WEB_THEME_SCHEMA",
    "WEB_THEME_VERSION",
    "ARCHIVE_DIR_SUFFIX",
    "WebThemeDocument",
    "WebThemeValidationError",
    "builtin_web_themes",
    "fallback_web_theme",
    "parse_web_theme_sections",
    "sanitize_css",
    "sanitize_html",
    "substitute_placeholders",
    "export_theme_archive",
    "import_theme_archive",
    "theme_archive_html",
]
