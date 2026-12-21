"""Hy-MT (腾讯混元翻译) speaks plain text, not the workbench's JSON contract.

2026-12-20, measured with Hy-MT3 1.8B on 60 Japanese captions: given the JSON prompt it
returned valid JSON for every caption, but translated the read-only context lines too, so
every batch after the first was shifted by three captions. Nothing in the answer looks
wrong to a validator. Its own documented prompt with numbered lines kept every caption in
its place, so ``translate()`` wraps the provider here whenever the model is a Hy-MT one,
whoever runs it (this app's local service or the user's own server).

The model only translates: it gets the lines and the matching glossary rows. Tone styles,
knowledge bases and 精翻 are instructions for a chat model and are not sent.
"""
from __future__ import annotations

import json
import re

PROMPT_VERSION = 'hymt-numbered-v1'
MAX_ITEMS = 20
WORKERS = 2
TIMEOUT = 600.0         # seconds for one batch: 20 lines on a processor alone can take minutes
_MODEL = re.compile(r'(?:hy|hunyuan)[-_. ]?mt', re.IGNORECASE)
_NUMBERED = re.compile(r'^\s*[\[【［]\s*(\d{1,3})\s*[\]】］][ \t:：]*(.*)$')

# The names the model was trained with: Chinese names in its Chinese prompt, English in the other.
_NAMES = {
    'zh-Hans': ('简体中文', 'Simplified Chinese'), 'zh-Hant': ('繁体中文', 'Traditional Chinese'),
    'en': ('英语', 'English'), 'ja': ('日语', 'Japanese'), 'ko': ('韩语', 'Korean'),
    'es': ('西班牙语', 'Spanish'), 'de': ('德语', 'German'), 'fr': ('法语', 'French'),
    'pt': ('葡萄牙语', 'Portuguese'), 'pt-BR': ('葡萄牙语', 'Portuguese'), 'pt-PT': ('葡萄牙语', 'Portuguese'),
    'it': ('意大利语', 'Italian'), 'ru': ('俄语', 'Russian'),
}


def is_hymt(model) -> bool:
    """'Hy-MT3-7B-Q8_0', 'tencent/Hunyuan-MT-7B', a file path: any name a server may report."""
    return bool(_MODEL.search(str(model or '')))


def build_prompt(lines, target, *, chinese=True, terms=()) -> str:
    """One user message; more than one line is numbered so each answer finds its caption."""
    name = _NAMES[target][0 if chinese else 1]
    numbered = '\n'.join(f'[{i}] {text}' for i, text in enumerate(lines, 1)) if len(lines) > 1 else lines[0]
    if chinese:
        head = '参考下面的翻译：\n' + ''.join(f'{a} 翻译成 {b}\n' for a, b in terms) if terms else ''
        return f'{head}将以下文本翻译为 {name}，注意只需要输出翻译后的结果，不要额外解释：\n\n{numbered}'
    head = 'Refer to the following translations:\n' + ''.join(f'{a} is translated as {b}\n' for a, b in terms) if terms else ''
    return (f'{head}Translate the following text into {name}. Note that you should only output the translated '
            f'result without any additional explanation:\n\n{numbered}')


def parse_lines(text, count) -> dict[int, str]:
    """{line number: translation}. A number that comes back twice is dropped: which one is right is unknown."""
    text = str(text or '').strip()
    if count == 1:
        match = _NUMBERED.match(text)
        single = (match.group(2) if match else text).strip()
        return {1: single} if single else {}
    found, twice, current = {}, set(), None
    for row in text.splitlines():
        match = _NUMBERED.match(row)
        if match:
            current = int(match.group(1))
            if current in found:
                twice.add(current)
            found[current] = match.group(2).strip()
        elif current is not None and row.strip():
            found[current] = (found[current] + ' ' + row.strip()).strip()
    return {n: value for n, value in found.items() if 1 <= n <= count and n not in twice and value}


def _ending(source, text) -> str:
    """Batches differ in whether they end a caption with 「。」; a caption without one stays without."""
    return text[:-1] if text.endswith('。') and source[-1:] not in '。.!?！？…' else text


class HyMTTranslator:
    """The provider it wraps, with ``structured_complete`` translated to and from plain text."""

    def __init__(self, provider):
        self._provider = provider

    def __getattr__(self, name):
        return getattr(self._provider, name)

    def concurrent_client(self):
        fork = getattr(self._provider, 'concurrent_client', None)
        return HyMTTranslator(fork() if callable(fork) else self._provider)

    def structured_complete(self, messages, schema, **kwargs):
        body = json.loads(messages[-1]['content'])
        wanted = [row for row in body['lines'] if row.get('translate')]
        lines = [' '.join(str(row['text']).split()) for row in wanted]
        terms = {}
        for rows in (body.get('required_terms_by_id') or {}).values():
            terms.update((row['source'], row['target']) for row in rows)
        policies = body.get('language_policies') or {}
        languages = [str((policies.get(side) or {}).get('language') or '') for side in ('source', 'target')]
        prompt = build_prompt(lines, body['target'], terms=tuple(terms.items()),
                              chinese=any(code.casefold().startswith('zh') for code in languages))
        kwargs.update(temperature=0.7, enable_thinking=False)
        answer = self._provider.complete([{'role': 'user', 'content': prompt}], **kwargs)
        found = parse_lines(answer, len(lines))
        return {'items': [{'id': row['id'], 'translation': _ending(line, found[i])}
                          for i, (row, line) in enumerate(zip(wanted, lines), 1) if i in found]}
