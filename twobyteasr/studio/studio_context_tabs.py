"""Stable tool page identities and migration of the former six-tab layout."""
# 2026-12-03 (design ③): 蒙版 / 调色 / 关键帧 are appended after the original
# six so every existing index keeps its page; display order lives in the
# tab selector (tool_panel_pages.DEFAULT_ORDER). 2026-12-10: 素材库 ('library') is drawer page 8;
# 'keyframes' (retired 2026-12-04, never a drawer page since) moves to 9. Settings and projects store
# the ids, never these numbers.
CONTEXT_TAB_IDS = ('ai', 'style', 'motion', 'video', 'highlight', 'media', 'mask', 'color', 'library', 'keyframes')
LEGACY_TAB_IDS = ('ai', 'checks', 'style', 'video', 'highlight', 'media')


def context_tab_state(index):
    """Persist one stable identity; unknown/closed tabs fall back to Style.

    Numeric values retain the pre-motion meaning for older project readers.
    """
    try:
        index = int(index)
    except (TypeError, ValueError):
        index = 1
    value = CONTEXT_TAB_IDS[index] if 0 <= index < len(CONTEXT_TAB_IDS) else 'style'
    return {'context_tab_id': value,
            'context_tab': LEGACY_TAB_IDS.index(value) if value in LEGACY_TAB_IDS else 2}


def restored_context_tab(layout):
    value = layout.get('context_tab_id')
    if value is None:
        try:
            index = int(layout.get('context_tab', 2))
            value = LEGACY_TAB_IDS[index] if 0 <= index < len(LEGACY_TAB_IDS) else 'style'
        except (TypeError, ValueError):
            value = 'style'
    return CONTEXT_TAB_IDS.index(value) if value in CONTEXT_TAB_IDS else CONTEXT_TAB_IDS.index('style')
