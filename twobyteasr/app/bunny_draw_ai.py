"""兔白's own drawings (2026-12-21): she says what to draw, and a second request writes it as HTML.

Two requests on purpose. Her words are readable at once, and the one that writes HTML gets rules about drawing
instead of her whole persona. What comes back is cleaned here and shown by ``app/bunny_drawing`` in a browser
without network or files; when the page is broken or cut off she gets one try to repair it.
"""
from __future__ import annotations

import re
from functools import lru_cache

from PySide6.QtCore import QThread, Signal

from . import bunny_draw_data as draw_data

MAX_FRAGMENT = 60_000
WIDTH = 540
BUDGET, READ_SECONDS = 12_000, 150
_FENCE = re.compile(r'^\s*```[a-zA-Z]*\s*\n?|\n?\s*```\s*$')
_THOUGHT = re.compile(r'<think(?:ing)?>.*?</think(?:ing)?>', re.S | re.I)
_BODY = re.compile(r'<body[^>]*>(.*?)(?:</body>|$)', re.S | re.I)
_HEAD = re.compile(r'<head[^>]*>(.*?)</head>', re.S | re.I)
_KEPT_FROM_HEAD = re.compile(r'<(style|script)(?![^>]*\ssrc=)[^>]*>.*?</\1>', re.S | re.I)
_WRAPPERS = re.compile(r'<!doctype[^>]*>|</?html[^>]*>|</?body[^>]*>|<meta[^>]*>|<link[^>]*>|<base[^>]*>|<title>.*?</title>|'
                       r'<script[^>]*\ssrc=[^>]*>\s*</script>|<iframe[^>]*>.*?</iframe>', re.S | re.I)


@lru_cache(maxsize=4)
def guide(width: int = WIDTH) -> str:
    from ..runtime_paths import detect_install_root
    path = detect_install_root() / 'assets' / 'bunny-draw' / 'guide.md'
    return path.read_text(encoding='utf-8').replace('{width}', str(width))


def fragment_from(text: str) -> str:
    """The HTML in an AI's answer: fences, thoughts, a page's wrapping and anything loaded from outside are dropped."""
    text = _THOUGHT.sub('', str(text or ''))
    fenced = re.search(r'```(?:html)?\s*\n(.*?)\n?\s*```', text, re.S)
    text = fenced.group(1) if fenced else _FENCE.sub('', text)
    head, body = _HEAD.search(text), _BODY.search(text)
    if body:
        kept = ''.join(found.group(0) for found in _KEPT_FROM_HEAD.finditer(head.group(1))) if head else ''
        text = kept + body.group(1)
    text = _WRAPPERS.sub('', text).strip()
    start = text.find('<')
    if start < 0:
        return ''
    text = text[start:text.rfind('>') + 1]          # a sentence before or after it is not part of the drawing
    return text if len(text) <= MAX_FRAGMENT and re.search(r'<(div|svg|canvas|button|input|p|table|ul|section|figure|span)\b', text, re.I) else ''


def cut_off(fragment: str) -> bool:
    """The answer ended in the middle: a script or a style that never closes would swallow the rest of the page."""
    lowered = fragment.casefold()
    return any(lowered.count(f'<{name}') != lowered.count(f'</{name}>') for name in ('script', 'style'))


def problems(facts: dict) -> list:
    """What is wrong with a drawing that was shown (``DrawingView.ready``), in words an AI can act on."""
    found = [f'程序出错：{error}' for error in facts.get('errors', ())[:4]]
    if not facts.get('seen') or facts.get('height', 0) < 30:
        found.append('画面上什么都没有')
    if facts.get('over', 0) > 6:
        found.append(f'有内容超出右边 {facts["over"]} px 被切掉了：「{facts.get("cut", "")}」')
    if facts.get('height', 0) > 900:
        found.append(f'太高了（{facts["height"]} px），请控制在 460 px 左右')
    return found


def messages(task: str, *, question: str = '', said: str = '', data: dict | None = None, may_read: bool = False,
             dark: bool = False, width: int = WIDTH) -> list[dict]:
    asked = [f'【要画的】\n{task}']
    if question:
        asked.append(f'【用户问的】\n{" ".join(question.split())[:600]}')
    if said:
        asked.append(f'【兔白已经用文字说了（不要重复）】\n{said[:1200]}')
    asked.append('【tubai.data 现在的样子】\n' + draw_data.shape(data or draw_data.EMPTY, with_text=may_read))
    asked.append(f'现在的界面是{"深色" if dark else "浅色"}。只输出 HTML 片段。')
    return [{'role': 'system', 'content': guide(width)}, {'role': 'user', 'content': '\n\n'.join(asked)}]


def repair_messages(before: list[dict], fragment: str, wrong: list) -> list[dict]:
    return [*before, {'role': 'assistant', 'content': fragment[:MAX_FRAGMENT]},
            {'role': 'user', 'content': '【程序试画了一次，有这些问题】\n' + '\n'.join(f'- {one}' for one in wrong)
             + '\n改好它，重新输出完整的 HTML 片段，不要解释。'}]


class DrawWorker(QThread):
    """One request for a drawing. ``drawn`` carries the cleaned fragment, ``failed`` a reason to show."""
    drawn = Signal(str)
    failed = Signal(str)

    def __init__(self, settings: dict, asked: list[dict], parent=None, *, effort: str = 'off'):
        super().__init__(parent)
        self._settings, self._asked, self._effort = settings, asked, effort

    def run(self):  # noqa: D401 - QThread override
        from .bunny_chat import AI_STAGE
        try:
            from ..providers.ai_providers import provider_for_stage
            provider = provider_for_stage(self._settings, AI_STAGE)
            text = provider.complete(self._asked, max_tokens=BUDGET, temperature=0.6, timeout=(15, READ_SECONDS),
                                     cancel_check=self.isInterruptionRequested, stage='bunny_chat',
                                     enable_thinking=False if self._effort == 'off' else self._effort,
                                     reasoning_user_override=True, operation_kind='bunny_chat')
        except Exception as error:  # noqa: BLE001 - a drawing that fails never costs the answer
            if not self.isInterruptionRequested():
                self.failed.emit(' '.join(f'{error}'.split())[:160] or type(error).__name__)
            return
        if self.isInterruptionRequested():
            return
        fragment = fragment_from(text)
        if not fragment or cut_off(fragment):
            self.failed.emit('AI 没有画完' if fragment else 'AI 没有画出东西')
        else:
            self.drawn.emit(fragment)


__all__ = ['DrawWorker', 'cut_off', 'fragment_from', 'guide', 'messages', 'problems', 'repair_messages']
