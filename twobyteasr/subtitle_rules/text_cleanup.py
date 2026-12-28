"""Language-aware display cleanup, also used for catalog labels before ASR loads."""
import re

from ..recognition.run_context import get_runtime_context


def clean_subtitle_text(text):
    """保留问号、叹号、数字分隔符和省略号，去掉普通句读。"""
    from .segmentation_profiles import current_profile
    if current_profile().code in ('ar','hi','vi','th','und'):
        return str(text or '').strip()
    from twobyteasr.subtitle_rules.language_rules import is_english, is_korean
    if is_english():
        # 2026-10-14: English keeps commas, periods, apostrophes (don't) and one
        # space between words; the Chinese rules below would strip them.
        from twobyteasr.subtitle_rules.english_text import clean as english_clean
        return english_clean(str(text).replace("\r", " ").replace("\n", " "))
    if is_korean():
        # 2026-10-19: Korean keeps the spaces between words and its punctuation.
        from twobyteasr.subtitle_rules.korean_text import clean as korean_clean
        return korean_clean(str(text).replace("\r", " ").replace("\n", " "))
    from twobyteasr.subtitle_rules.language_rules import is_european
    if is_european():
        # 2026-10-19: Spanish/German/French/Portuguese/Italian/Russian: spacing only;
        # accents, case and punctuation (French "Quoi ?") stay as recognized.
        from twobyteasr.subtitle_rules.european_text import clean as european_clean
        return european_clean(str(text).replace("\r", " ").replace("\n", " "))
    from twobyteasr.subtitle_rules.chinese_punctuation import clean as chinese_clean
    from twobyteasr.subtitle_rules.language_rules import is_japanese
    if is_japanese():
        # 12,800円 keeps its comma; the Chinese rules write every comma between digits as ，.
        text = re.sub(r"(?<=[0-9]),(?=[0-9]{3}(?![0-9]))", "\ue002", str(text))
        return chinese_clean(text, keep=_glossary_spellings_to_keep()).replace("\ue002", ",")
    return chinese_clean(text, keep=_glossary_spellings_to_keep())


def _glossary_spellings_to_keep():
    """2026-10-25: the run's confirmed terms written with symbols (漂泊者·男) stay as written."""
    context = get_runtime_context()
    snapshot = getattr(context, "glossary_snapshot", None)
    if snapshot is None or not context.enable_domain_terms:
        return None
    from twobyteasr.glossary.terminology import symbol_spellings_pattern
    return symbol_spellings_pattern(snapshot)
