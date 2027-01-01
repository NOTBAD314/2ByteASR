"""Map marker and chapter times without importing the cut-sheet compiler."""


def after_cut(ms, ranges) -> int:
    """Where a moment of the timeline is once ``ranges`` (merged, in order) are cut out."""
    return ms - sum(min(end, ms) - start for start, end in ranges if ms > start)


def chapters_follow(working, moved) -> None:
    """The chapter bar once the film got shorter or longer: a chapter begins at the picture it began at, and one that was cut
    out whole is gone. ``moved``: where a moment of the timeline is now."""
    bar = working.studio_state.get('chapter_bar')
    if isinstance(bar, dict) and isinstance(bar.get('chapters'), (list, tuple)):
        rows = []
        for row in bar['chapters']:
            if isinstance(row, dict) and all(type(row.get(key)) in (int, float) for key in ('start_ms', 'end_ms')):
                row = dict(row, start_ms=moved(row['start_ms']), end_ms=moved(row['end_ms']))
                if row['end_ms'] <= row['start_ms']:
                    continue
            rows.append(row)            # one without readable times is left as it is
        working.studio_state['chapter_bar'] = dict(bar, chapters=rows)


STEMS = 'audio_stem_replacements'       # separated voices that stand in for a sound track: their tracks and from when to when


def stand_ins(project, lanes) -> set:
    """Ids of the separated voices heard in place of these sound tracks: they are cut where those are."""
    voices = {lane for row in project.studio_state.get(STEMS) or () if row['source'] in lanes for lane in row['lanes']}
    return {clip.id for track in project.audio_tracks if track.id in voices for clip in track.clips}


def voices_follow(working, moved, lanes) -> None:
    """From when to when a separated voice is heard, once the sound tracks ``lanes`` it stands in for got shorter."""
    if rows := working.studio_state.get(STEMS):
        rows = [dict(row, start=moved(row['start']), end=moved(row['end'])) if row['source'] in lanes else row for row in rows]
        working.studio_state[STEMS] = [row for row in rows if row['end'] > row['start']]
