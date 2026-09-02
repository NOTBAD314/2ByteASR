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
            if tag in _VOID_TAGS or tag not in _ALLOWED_TAGS:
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


def validate_generated_theme(
    document: "WebThemeDocument", *, instruction: str = "",
) -> "WebThemeDocument":
    """生成期硬门（二十一轮+二十二轮）。

    只在 AI 生成/修改主题后调用——存量工程与内置金样例不做追溯（否则
    旧主题连重套都会被拒，破坏用户数据）。
    """
    _reject_opaque_stage_surface(document.stage_css)
    _reject_unfulfilled_promises(document)
    _reject_thin_scene(document)
    _reject_washed_out_plate(document, instruction)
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
    stage_html = (
        '<div class="swirl"></div>'
        '<div class="felt"></div>'
        '<div class="lamp"></div>'
        '<div class="scan-sweep"></div>'
        '<div class="scanlines"></div>'
        '<div class="vignette"></div>'
        '<div class="coin f1"></div>'
        '<div class="coin f2"></div>'
        '<div class="coin f3"></div>'
        '<div class="coin f4"></div>'
        '<div class="coin f5"></div>'
        '<div class="spark s1"></div>'
        '<div class="spark s2"></div>'
        '<div class="spark s3"></div>'
    )
    stage_css = """
.wt-stage { position: absolute; inset: 0; overflow: hidden; pointer-events: none; }
.swirl {
  position: absolute; left: 50%; top: 30%;
  width: calc(170 * var(--wt-u)); height: calc(170 * var(--wt-u));
  margin: calc(-85 * var(--wt-u)) 0 0 calc(-85 * var(--wt-u));
  background: repeating-radial-gradient(circle at 50% 50%,
    rgba(64, 30, 109, 0.16) 0px,
    rgba(64, 30, 109, 0.05) calc(6 * var(--wt-u)),
    rgba(23, 10, 43, 0.14) calc(12 * var(--wt-u)),
    rgba(64, 30, 109, 0.16) calc(18 * var(--wt-u)));
  border-radius: 50%;
  filter: blur(calc(1.2 * var(--wt-u)));
  animation: wt-swirl-drift 11s linear infinite;
  opacity: 0.8;
}
@keyframes wt-swirl-drift {
  from { transform: rotate(0deg) scale(1); }
  50% { transform: rotate(180deg) scale(1.08); }
  to { transform: rotate(360deg) scale(1); }
}
.felt {
  position: absolute; inset: 0;
  background: radial-gradient(120% 90% at 50% 34%, rgba(53, 32, 77, 0.34) 0%, rgba(36, 21, 54, 0.22) 46%, rgba(21, 11, 35, 0.16) 78%, rgba(11, 6, 20, 0.22) 100%);
}
.lamp {
  position: absolute; left: 50%; top: 26%; width: 150%; height: 120%;
  transform: translateX(-50%);
  background: radial-gradient(closest-side, rgba(255, 170, 60, 0.13), rgba(255, 120, 40, 0.04) 55%, transparent 75%);
}
.scan-sweep {
  position: absolute; left: -10%; width: 120%; height: 7%;
  top: -10%;
  background: linear-gradient(180deg,
    rgba(255, 244, 214, 0) 0%,
    rgba(255, 244, 214, 0.05) 38%,
    rgba(255, 248, 230, 0.18) 50%,
    rgba(255, 244, 214, 0.05) 62%,
    rgba(255, 244, 214, 0) 100%);
  filter: blur(calc(0.35 * var(--wt-u)));
  animation: wt-scan-move 6.5s linear infinite;
}
@keyframes wt-scan-move {
  from { top: -12%; }
  to { top: 112%; }
}
.scanlines {
  position: absolute; inset: 0;
  background: repeating-linear-gradient(180deg,
    rgba(255, 255, 255, 0.045) 0px,
    rgba(255, 255, 255, 0.045) 1px,
    transparent 1px,
    transparent 3px);
  mix-blend-mode: overlay;
}
.vignette {
  position: absolute; inset: 0;
  background: radial-gradient(120% 100% at 50% 42%, transparent 58%, rgba(6, 3, 12, 0.28) 100%);
}
.coin {
  position: absolute; width: calc(4.6 * var(--wt-u)); height: calc(4.6 * var(--wt-u));
  border-radius: 50%;
  background: radial-gradient(circle at 34% 30%, #fff3c4 0%, #ffd86b 34%, #f0a92f 58%, #a35f16 82%, #6e3c0d 100%);
  box-shadow: 0 calc(0.25 * var(--wt-u)) calc(0.6 * var(--wt-u)) rgba(0, 0, 0, 0.45),
    0 0 calc(2.4 * var(--wt-u)) rgba(255, 214, 107, 0.5),
    inset 0 0 calc(0.4 * var(--wt-u)) rgba(255, 240, 180, 0.55);
  opacity: 0.85;
  animation: wt-coin-float 5.4s ease-in-out infinite;
}
.coin::after {
  content: "$";
  display: flex; align-items: center; justify-content: center;
  width: 100%; height: 100%;
  font-family: Georgia, serif; font-weight: 700;
  font-size: calc(2.6 * var(--wt-u));
  color: #7c4a10;
  text-shadow: 0 calc(0.08 * var(--wt-u)) 0 rgba(255, 235, 170, 0.7);
}
.coin.f1 { left: 6%; bottom: 18%; animation-duration: 6.1s; }
.coin.f2 { right: 8%; bottom: 26%; animation-duration: 7.3s; animation-delay: -2.1s; }
.coin.f3 { left: 16%; top: 20%; animation-duration: 5.6s; animation-delay: -1.2s; transform: scale(0.7); }
.coin.f4 { right: 20%; top: 16%; animation-duration: 6.8s; animation-delay: -3.4s; transform: scale(0.55); }
.coin.f5 { left: 46%; top: 9%; animation-duration: 8s; animation-delay: -0.7s; transform: scale(0.45); }
@keyframes wt-coin-float {
  0%, 100% { translate: 0 0; rotate: -6deg; }
  50% { translate: 0 calc(-1.6 * var(--wt-u)); rotate: 8deg; }
}
.spark {
  position: absolute; width: calc(0.8 * var(--wt-u)); height: calc(0.8 * var(--wt-u));
  border-radius: 50%;
  background: radial-gradient(circle, #fff7dd 0%, #ffd86b 45%, transparent 70%);
  animation: wt-spark 2.8s ease-in-out infinite;
}
.spark.s1 { left: 30%; top: 30%; animation-delay: -0.4s; }
.spark.s2 { right: 26%; bottom: 34%; animation-delay: -1.5s; }
.spark.s3 { left: 62%; top: 18%; animation-delay: -2.3s; }
@keyframes wt-spark {
  0%, 100% { opacity: 0.1; scale: 0.6; }
  50% { opacity: 0.9; scale: 1.25; }
}
"""
    cue_html = (
        '<div class="wt-sub">{{translation}}</div>'
        '<div class="flash"></div>'
        '<div class="card">'
        '<div class="card-face">'
        '<div class="corner tl"></div><div class="corner tr"></div>'
        '<div class="corner bl"></div><div class="corner br"></div>'
        '<div class="tag">{{speaker}}</div>'
        '<div class="wt-text">{{words}}</div>'
        '<div class="rule"></div>'
        '</div></div>'
        '<div class="burst">'
        '<i class="p"></i><i class="p"></i><i class="p"></i><i class="p"></i>'
        '<i class="p"></i><i class="p"></i><i class="p"></i><i class="p"></i>'
        '</div>'
    )
    cue_css = """
.wt-sub:empty { display: none; }
.wt-sub {
  position: relative; z-index: 2;
  font-family: var(--wt-font); font-size: calc(var(--wt-size) * 0.58);
  color: color-mix(in srgb, var(--wt-color) 72%, #ffffff);
  text-align: center; margin-bottom: calc(0.8 * var(--wt-u));
  text-shadow: 0 0 calc(0.35 * var(--wt-u)) rgba(10, 4, 2, 0.8);
  letter-spacing: 0.04em;
}
.wt-cue {
  position: absolute; left: 50%; bottom: 9%;
  width: max-content; max-width: 82%;
  animation: wt-cue-breathe 3.2s ease-in-out 0.55s infinite;
}
.card {
  animation: wt-card-in .55s cubic-bezier(.16, 1.1, .3, 1) both,
             wt-card-out .38s ease-in both;
  animation-delay: 0s, calc(var(--wt-dur) - 0.38s);
}
.card-face {
  position: relative;
  padding: calc(1.5 * var(--wt-u)) calc(3.4 * var(--wt-u)) calc(1.7 * var(--wt-u));
  background:
    linear-gradient(155deg, #e8372f 0%, #b6202a 42%, #8c1520 100%);
  border-radius: calc(1.4 * var(--wt-u));
  box-shadow:
    0 0 0 calc(0.22 * var(--wt-u)) #f5efe0,
    0 0 0 calc(0.42 * var(--wt-u)) #1c1030,
    calc(0.5 * var(--wt-u)) calc(1.1 * var(--wt-u)) calc(2.4 * var(--wt-u)) rgba(5, 2, 10, 0.55),
    inset 0 calc(0.3 * var(--wt-u)) calc(1.2 * var(--wt-u)) rgba(255, 210, 160, 0.25);
}
.corner {
  position: absolute; width: calc(1.5 * var(--wt-u)); height: calc(1.5 * var(--wt-u));
  border: calc(0.14 * var(--wt-u)) solid rgba(245, 239, 224, 0.85);
}
.corner.tl { left: calc(0.55 * var(--wt-u)); top: calc(0.55 * var(--wt-u)); border-right: none; border-bottom: none; border-radius: calc(0.5 * var(--wt-u)) 0 0 0; }
.corner.tr { right: calc(0.55 * var(--wt-u)); top: calc(0.55 * var(--wt-u)); border-left: none; border-bottom: none; border-radius: 0 calc(0.5 * var(--wt-u)) 0 0; }
.corner.bl { left: calc(0.55 * var(--wt-u)); bottom: calc(0.55 * var(--wt-u)); border-right: none; border-top: none; border-radius: 0 0 0 calc(0.5 * var(--wt-u)); }
.corner.br { right: calc(0.55 * var(--wt-u)); bottom: calc(0.55 * var(--wt-u)); border-left: none; border-top: none; border-radius: 0 0 calc(0.5 * var(--wt-u)) 0; }
.tag {
  position: absolute; top: calc(-1.05 * var(--wt-u)); left: calc(1.4 * var(--wt-u));
  padding: calc(0.15 * var(--wt-u)) calc(0.75 * var(--wt-u));
  background: linear-gradient(180deg, #ffd86b, #e8a02f);
  color: #5c2a08;
  font-size: calc(1.6 * var(--wt-u));
  font-weight: 700;
  border-radius: calc(0.5 * var(--wt-u));
  box-shadow: 0 calc(0.2 * var(--wt-u)) calc(0.5 * var(--wt-u)) rgba(0, 0, 0, 0.4);
  transform: rotate(-2deg);
}
.tag:empty { display: none; }
.wt-text {
  position: relative;
  font-family: var(--wt-font);
  font-size: var(--wt-size);
  font-weight: var(--wt-weight);
  font-style: var(--wt-slant);
  line-height: 1.22;
  text-align: center;
  color: var(--wt-color);
  letter-spacing: var(--wt-spacing);
}
.wt-text .wt-w {
  display: inline-block;
  background-image: linear-gradient(180deg,
    color-mix(in srgb, var(--wt-color) 45%, #ffffff) 0%,
    var(--wt-color) 42%,
    color-mix(in srgb, var(--wt-color) 62%, #8a4a00) 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  filter:
    drop-shadow(calc(var(--wt-stroke-w) * 0.9) 0 0 var(--wt-stroke))
    drop-shadow(calc(var(--wt-stroke-w) * -0.9) 0 0 var(--wt-stroke))
    drop-shadow(0 calc(var(--wt-stroke-w) * 0.9) 0 var(--wt-stroke))
    drop-shadow(0 calc(var(--wt-stroke-w) * -0.9) 0 var(--wt-stroke))
    drop-shadow(calc(0.14 * var(--wt-u)) calc(0.3 * var(--wt-u)) calc(0.6 * var(--wt-u)) rgba(20, 5, 2, 0.65))
    drop-shadow(calc(-0.22 * var(--wt-u)) 0 0 rgba(255, 40, 80, 0.34))
    drop-shadow(calc(0.22 * var(--wt-u)) 0 0 rgba(60, 180, 255, 0.34));
}
.wt-text .wt-w:nth-child(n) { animation: wt-joker-word .3s cubic-bezier(.2, 1.2, .3, 1) both; }
.wt-text .wt-w:nth-child(1) { animation-delay: 0.1s; }
.wt-text .wt-w:nth-child(2) { animation-delay: 0.14s; }
.wt-text .wt-w:nth-child(3) { animation-delay: 0.18s; }
.wt-text .wt-w:nth-child(4) { animation-delay: 0.22s; }
.wt-text .wt-w:nth-child(5) { animation-delay: 0.26s; }
.wt-text .wt-w:nth-child(6) { animation-delay: 0.3s; }
.wt-text .wt-w:nth-child(7) { animation-delay: 0.34s; }
.wt-text .wt-w:nth-child(8) { animation-delay: 0.38s; }
.wt-text .wt-w:nth-child(n+9) { animation-delay: 0.42s; }
@keyframes wt-joker-word {
  0% { opacity: 0; transform: translateY(60%) rotate(-8deg) scale(.6); }
  60% { opacity: 1; transform: translateY(-8%) rotate(2deg) scale(1.08); }
  100% { opacity: 1; transform: none; }
}
.rule {
  margin: calc(0.6 * var(--wt-u)) auto 0;
  width: 68%; height: calc(0.14 * var(--wt-u));
  border-radius: calc(0.2 * var(--wt-u));
  background: linear-gradient(90deg, transparent, rgba(245, 239, 224, 0.75), transparent);
}
.flash {
  position: absolute; left: 50%; bottom: 6%;
  width: calc(60 * var(--wt-u)); height: calc(34 * var(--wt-u));
  transform: translateX(-50%);
  background: radial-gradient(closest-side, rgba(255, 246, 214, 0.55), rgba(255, 230, 160, 0.18) 45%, transparent 72%);
  animation: wt-flash .4s ease-out both;
}
@keyframes wt-flash {
  0% { opacity: 0; }
  18% { opacity: 1; }
  100% { opacity: 0; }
}
.burst {
  position: absolute; left: 50%; top: 34%;
  width: 0; height: 0;
}
.burst .p {
  position: absolute; left: calc(-1.15 * var(--wt-u)); top: calc(-1.15 * var(--wt-u));
  width: calc(2.3 * var(--wt-u)); height: calc(2.3 * var(--wt-u));
  border-radius: 50%;
  background: radial-gradient(circle at 34% 30%, #fff3c4 0%, #ffd86b 36%, #e89b2a 62%, #91520f 100%);
  box-shadow: inset 0 0 calc(0.35 * var(--wt-u)) rgba(255, 240, 180, 0.6);
  animation: wt-burst .78s cubic-bezier(.12, .8, .3, 1) both;
}
.burst .p:nth-child(1) { --bx: calc(26 * var(--wt-u)); --by: calc(-15 * var(--wt-u)); }
.burst .p:nth-child(2) { --bx: calc(19 * var(--wt-u)); --by: calc(3 * var(--wt-u)); animation-delay: 0.04s; }
.burst .p:nth-child(3) { --bx: calc(10 * var(--wt-u)); --by: calc(-22 * var(--wt-u)); animation-delay: 0.08s; }
.burst .p:nth-child(4) { --bx: calc(-22 * var(--wt-u)); --by: calc(-13 * var(--wt-u)); animation-delay: 0.02s; }
.burst .p:nth-child(5) { --bx: calc(-16 * var(--wt-u)); --by: calc(6 * var(--wt-u)); animation-delay: 0.07s; }
.burst .p:nth-child(6) { --bx: calc(-7 * var(--wt-u)); --by: calc(-24 * var(--wt-u)); animation-delay: 0.11s; }
.burst .p:nth-child(7) { --bx: calc(24 * var(--wt-u)); --by: calc(-4 * var(--wt-u)); animation-delay: 0.05s; }
.burst .p:nth-child(8) { --bx: calc(2 * var(--wt-u)); --by: calc(-26 * var(--wt-u)); animation-delay: 0.09s; }
@keyframes wt-burst {
  0% { transform: translate(0, 0) scale(.25); opacity: 0; }
  16% { opacity: 1; }
  100% { transform: translate(var(--bx), var(--by)) scale(1) rotate(200deg); opacity: 0; }
}
@keyframes wt-card-in {
  0% { transform: translate(calc(var(--wt-w) * -0.72), 0) rotate(-11deg); opacity: 0; }
  46% { opacity: 1; }
  72% { transform: translate(2.2%, 0) rotate(1.6deg); }
  100% { transform: none; opacity: 1; }
}
@keyframes wt-card-out {
  0% { transform: none; opacity: 1; }
  30% { transform: rotate(2.6deg) scale(1.04); opacity: 1; }
  100% { transform: translate(calc(var(--wt-w) * 0.6), 6%) rotate(9deg) scale(.92); opacity: 0; }
}
@keyframes wt-cue-breathe {
  0%, 100% { translate: 0 0; rotate: -0.4deg; }
  50% { translate: 0 calc(-0.5 * var(--wt-u)); rotate: 0.5deg; }
}
"""
    return WebThemeDocument(
        name="Balatro Joker",
        concept=(
            "小丑牌字幕：赌桌深紫绒布 + 暖灯光，持续 CRT 扫描与金币漂浮；"
            "字幕入场为小丑牌卡从左侧甩入（过冲回弹 + 金币爆开 + 白闪），"
            "文字为暖金渐变、粗描边，出场时卡牌翻甩离场。"
        ),
        palette={
            "primary": "#E8372F",
            "secondary": "#FFD86B",
            "background": "#1C1030",
            "accent": "#F5EFE0",
            "text": "#FFE9B8",
        },
        stage_html=stage_html,
        stage_css=stage_css,
        cue_html=cue_html,
        cue_css=cue_css,
        notes="金样例：作为 AI 生成网页主题的 few-shot 基准与失败回退。",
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


_BUILTIN_THEME_BUILDERS = {
    "balatro-joker": _balatro_theme,
    "clean-glass": lambda: _CLEAN_THEME,
    "doom95": lambda: _doom95_theme(),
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

# Live 预览驱动（十九轮）：seek 到 (cue_ms, stage_ms)。关键纪律与 TSX 运行时
# 相同——WAAPI pause() 是异步 pending，必须 await ready 再写 currentTime，否则
# 帧内容会被 pending pause 结算覆盖（全部停在墙钟时刻）。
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
};
// 二十轮：播放模式——先确定性 scrub 到同步点，再按 rate 自由播放（screencast
// 持续推帧，无逐帧请求往返；漂移由调用方检测后重新 __2bytePlay）。
window.__2bytePlay = async function (cueMs, stageMs, rate) {
  await window.__2byteSeek(cueMs, stageMs);
  var stage = document.querySelector('.wt-stage');
  var cue = document.getElementById('wt-cue');
  function play(root, r) {
    if (!root) return;
    var anims = root.getAnimations({subtree: true});
    for (var i = 0; i < anims.length; i++) {
      try { anims[i].playbackRate = r; anims[i].play(); } catch (e) {}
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
