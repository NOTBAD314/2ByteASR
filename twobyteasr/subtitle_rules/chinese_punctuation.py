"""The Chinese subtitle cleanup: ordinary punctuation removed, meaningful marks kept.

Moved out of ``text_rules.clean_subtitle_text`` on 2026-10-25 so glossary code
can ask how a spelling looks after cleanup without importing ``subtitle_core``.
``clean`` keeps question and exclamation marks, number separators and ellipses.

``keep`` (2026-10-25): a compiled pattern of spellings to keep exactly as
written, e.g. confirmed glossary terms with symbols (漂泊者·男, Re:Zero) that
the cleanup would otherwise turn into 漂泊者男 / ReZero.
"""
from __future__ import annotations

import re

DROPPED = """《》〈〉【】[]（）(){}“”‘’\"`·・•、，。；：:;,—~～"""
_DROP_TABLE = str.maketrans("", "", DROPPED)
# Each kept span becomes one character from Supplementary Private Use Area-A
# while the rules run; no rule removes or joins on such a character.
_KEPT_BASE = 0xF0000
_KEPT_RANGE = re.compile("[\U000F0000-\U000FFFFD]")
# Kept whole without a glossary (2026-12-23): addresses lost their colon, 1,000 became 1，000.
_ALWAYS_KEPT = re.compile(
    r'(?:https?://|www\.)[^\s，。！？；：、“”「」（）()<>]*[^\s，。！？；：、“”「」（）()<>.,;:!?]'
    r'|(?<![\d,.])\d{1,3}(?:,\d{3})+(?:\.\d+)?(?![\d,])')
_NUMBER = '零〇一二两三四五六七八九十百千万亿0-9０-９'


def clean(text, keep: re.Pattern | None = None) -> str:
    text = str(text).replace("\r", " ").replace("\n", " ")
    kept: list[str] = []
    if not _KEPT_RANGE.search(text):
        def hold(match):
            kept.append(match.group(0))
            return chr(_KEPT_BASE + len(kept) - 1)

        text = _ALWAYS_KEPT.sub(hold, keep.sub(hold, text) if keep is not None else text)
    # Deleting a comma between spoken numbers concatenated independent events
    # before the Chinese parser (二十，二十 -> 二十二十 -> 40).
    text = re.sub(rf'(?<=[{_NUMBER}])[，,、](?=[{_NUMBER}])', '\ue000', text)
    # A ratio separator belongs to the numerical expression. Removing it
    # before number formatting turns 二:三 into the ambiguous event 二三.
    text = re.sub(rf'(?<=[{_NUMBER}])[:：](?=[{_NUMBER}])', '\ue001', text)
    # A spoken range is two quantities. Keep the original separator even
    # when the provider put spaces on either side of it.
    if re.search(r'[~～—]', text):
        quantity = r'[0-9０-９零〇一二两三四五六七八九十百千万亿]'
        # 10%—20% and 5元~10元 are ranges too: without the sign they read 10%20%, 5元10元.
        text = re.sub(rf'(?<={quantity})([%％℃°][ \t]*[~～—]|[^\W\d_]{{1,2}}[~～])(?={quantity})',
                      lambda match: match.group()[:-1] + {'~': '\ue002', '～': '\ue003', '—': '\ue004'}[match.group()[-1]], text)
        parts = re.split(rf'(?<={quantity})([ \t]*[~～—][ \t]*)(?={quantity})', text)
        text = ''.join(part if i % 2 else part.translate(_DROP_TABLE) for i, part in enumerate(parts))
    else:
        text = text.translate(_DROP_TABLE)
    text = text.replace('\ue000', '，')
    text = text.replace('\ue001', ':')
    text = text.replace('\ue002', '~').replace('\ue003', '～').replace('\ue004', '—')
    text = text.replace("……", "...").replace("…", "...")
    text = re.sub(r"\.{4,}", "...", text)
    text = re.sub(r"(?<![A-Za-z0-9.\s−-])(?<!^)\.(?!\.)|(?:(?<=\s)|^)\.(?![.\d])", "", text)     # .5 keeps its point
    text = re.sub(r"(?<!\.)\.(?![A-Za-z0-9.])", "", text)
    text = re.sub(r"(?<![A-Za-z0-9])(?:'|-(?!\.?\d))|['-](?![A-Za-z0-9.])|-(?=\.(?!\d))", "", text)      # -0.5 keeps its sign
    text = re.sub(r"\s+", " ", text).strip()
    if kept:
        text = _KEPT_RANGE.sub(lambda match: kept[ord(match.group(0)) - _KEPT_BASE], text)
    return text
