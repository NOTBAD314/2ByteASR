"""Map marker and chapter times without importing the cut-sheet compiler."""


def after_cut(ms, ranges) -> int:
    """Where a moment of the timeline is once ``ranges`` (merged, in order) are cut out."""
    return ms - sum(min(end, ms) - start for start, end in ranges if ms > start)


def chapters_follow(working, moved) -> None:
    """The chapter bar once the film got shorter or longer: a chapter begins at the picture it began at, and one that was cut
    out whole is gone. ``moved``: where a moment of the timeline is now."""
    bar = working.studio_state.get('chapter_bar')
    if isinstance(bar, dict) and bar.get('chapters'):
        rows = [dict(row, start_ms=moved(row['start_ms']), end_ms=moved(row['end_ms'])) for row in bar['chapters']]
        working.studio_state['chapter_bar'] = dict(bar, chapters=[row for row in rows if row['end_ms'] > row['start_ms']])
