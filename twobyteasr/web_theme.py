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

    def validate(self) -> "WebThemeDocument":
        self.name = str(self.name or "").strip()[:80]
        if not self.name:
            raise WebThemeValidationError("主题缺少 name")
        self.concept = str(self.concept or "").strip()[:600]
        self.notes = str(self.notes or "").strip()[:600]
        self.palette = _clean_palette(self.palette)
        self.stage_html = sanitize_html(self.stage_html, section="stage")
        self.stage_css = sanitize_css(self.stage_css, section="stage")
        self.cue_html = sanitize_html(self.cue_html, section="cue")
        self.cue_css = sanitize_css(self.cue_css, section="cue")
        if not _PLACEHOLDER_RE.search(self.cue_html):
            raise WebThemeValidationError(
                "cue_html 必须包含 {{text}} 或 {{words}} 占位符"
            )
        for token in ("var(--wt-font", "var(--wt-color"):
            if token not in self.cue_css:
                raise WebThemeValidationError(
                    f"cue_css 必须通过 {token}…) 消费工程文字外观 token"
                )
        return self

    def to_dict(self) -> dict[str, Any]:
        return {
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
        ).validate()

    def clone(self) -> "WebThemeDocument":
        return WebThemeDocument.from_dict(self.to_dict())

    def native_mirror_style(self) -> dict[str, Any]:
        """Appearance fallback values for mpv ASS / native mirror styles."""
        palette = self.palette
        return {
            "primary_color": palette.get("text") or "#FFFFFF",
            "outline_color": palette.get("primary") or "#000000",
            "outline_width": 3,
            "outline2_color": palette.get("accent") or palette.get("secondary") or "#000000",
            "outline2_width": 1,
            "back_color": palette.get("background") or "#000000",
        }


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


_BUILTIN_THEME_BUILDERS = {
    "balatro-joker": _balatro_theme,
    "clean-glass": lambda: _CLEAN_THEME,
}


def builtin_web_themes() -> dict[str, WebThemeDocument]:
    return {key: builder() for key, builder in _BUILTIN_THEME_BUILDERS.items()}


def fallback_web_theme(instruction: str = "") -> WebThemeDocument:
    """Deterministic offline fallback picked from the user instruction."""
    text = str(instruction or "").casefold()
    for token, key in (
        ("小丑", "balatro-joker"), ("balatro", "balatro-joker"),
        ("赌", "balatro-joker"), ("卡牌", "balatro-joker"), ("joker", "balatro-joker"),
    ):
        if token in text:
            return builtin_web_themes()[key]
    return builtin_web_themes()["clean-glass"]


_SECTION_MARKER_RE = re.compile(r"^\s*={2,}\s*([A-Za-z_]+)\s*={2,}\s*$")
_SECTION_KEYS = {
    "NAME": "name",
    "CONCEPT": "concept",
    "PALETTE": "palette",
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
    return payload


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


def theme_archive_html(theme: Mapping[str, Any], *, sample_text: str = "这是字幕特效的动画演示", speaker: str = "") -> str:
    """Self-contained HTML archive: theme CSS + sample cue + auto-replay loop.

    Any browser plays the real animation on double-click (no Remotion, no
    build). The full theme JSON rides along in a data island so the app (and
    users) can re-import the exact theme later.
    """
    document = WebThemeDocument.from_dict(dict(theme))
    payload = json.dumps(document.to_dict(), ensure_ascii=False).replace("</", "<\\/")
    cue_html = substitute_placeholders(
        document.cue_html, text=sample_text, speaker=speaker,
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{html_escape(document.name)} · 2ByteASR 字幕特效档案</title>
<style>
  html, body {{ margin: 0; height: 100%; background: #0b0d12; }}
  .wt-frame {{ position: relative; width: 100%; height: 100%; overflow: hidden; }}
  .wt-scope {{ position: absolute; inset: 0;
    --wt-font: "Microsoft YaHei UI", "PingFang SC", sans-serif;
    --wt-size: 58px; --wt-weight: 700; --wt-slant: normal; --wt-color: #FFFFFF;
    --wt-stroke: #000000; --wt-stroke-w: 3px; --wt-stroke2: #000000; --wt-stroke2-w: 0px;
    --wt-spacing: 0px; --wt-u: 12px; --wt-dur: 2.4s; --wt-t: 0s; --wt-at: 3; --wt-p: 0;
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
  setInterval(replay, {int(ARCHIVE_DEMO_SECONDS * 1000)});
  frame.addEventListener('click', replay);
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
