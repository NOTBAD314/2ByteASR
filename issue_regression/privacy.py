"""Keep only what an analysis needs: no names, addresses, account ids or local paths in the records.

``scrub`` replaces what it recognises. It cannot recognise a person's name in running text, so
intake output still needs a human look before it is committed.
"""
from __future__ import annotations

import json
import re

# Order matters: an address inside a link is removed with the link.
PATTERNS = (
    ('attachment', re.compile(r'(?:!\[[^\]]*\]\()?https?://(?:github\.com/user-attachments|user-images\.githubusercontent\.com|'
                              r'private-user-images\.githubusercontent\.com)/[^\s)"\'>]+\)?'), '〔附件〕'),
    ('image', re.compile(r'<img\b[^>]*>', re.IGNORECASE), '〔圖片〕'),
    ('email', re.compile(r'[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+'), '〔電子郵件〕'),
    ('home-folder', re.compile(r'(?i)(?:[a-z]:)?[\\/]+(?:users|home|用户|使用者)[\\/]+[^\\/\s"\'<>|]+'), '〔使用者資料夾〕'),
    ('group-id', re.compile(r'(?i)(?:QQ|微信|WeChat|群号|群號|群|WhatsApp|Telegram)\s*(?:群|号|號|id)?\s*[:：]?\s*\d{5,12}'), '〔聯絡方式〕'),
    ('phone', re.compile(r'(?<![\d.])(?:\+?\d{1,3}[- ])?1[3-9]\d{9}(?!\d)'), '〔電話〕'),
    ('secret', re.compile(r'\b(?:sk-[A-Za-z0-9_-]{16,}|hf_[A-Za-z0-9]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|'
                          r'AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{30,})'), '〔金鑰〕'),
    ('ip', re.compile(r'(?<![\d.])(?!127\.|0\.0\.0\.0)(?:\d{1,3}\.){3}\d{1,3}(?![\d.])'), '〔IP〕'),
    ('mention', re.compile(r'(?<![\w/@.])@[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?\b(?!\.)'), '〔帳號〕'),
)
# A made-up address or folder in a test of this very module.
ALLOWED = ('example.com', 'example.invalid')


def scrub(text: str) -> tuple[str, list[str]]:
    """The cleaned text and the kinds of thing that were removed."""
    removed, text = [], str(text or '')
    for name, pattern, label in PATTERNS:
        text, count = pattern.subn(label, text)
        removed += [name] * bool(count)
    return text, removed


def findings(text: str) -> list[str]:
    found = []
    for name, pattern, _label in PATTERNS:
        for match in pattern.finditer(text):
            if not any(allowed in match.group() for allowed in ALLOWED):
                line = text.count('\n', 0, match.start()) + 1
                found.append(f'line {line}: {name}')
    return found


def check_files(paths) -> list[str]:
    """Findings in files that are about to be shared; the matched text itself is never printed."""
    found = []
    for path in paths:
        text = path.read_text(encoding='utf-8', errors='replace')
        if path.suffix == '.json':
            # Escapes such as \n would hide or invent matches.
            text = '\n'.join(_strings(json.loads(text)))
        found += [f'{path.name}: {finding}' for finding in findings(text)]
    return found


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
