"""Captions of an ignored speaker, and a film that is cut while they are put aside.

An ignored speaker's captions leave the project and wait in ``cue_cache`` until the speaker is taken back. Cutting the film
moves the captions of the project only, so the waiting ones came back at the times they had before the cut: late by all that
was cut in front of them, over other people's words, and in the finished film as well.

Now the arrangement of the film is kept with them, and they come back where their own picture plays today, by the same rule
as a film that is replaced as a whole (``remap_captions_to_sequence``): a caption whose picture is gone does not come back,
one that was cut through keeps the words that are still heard.
"""
from __future__ import annotations

import copy
from dataclasses import asdict

from .studio_caption_timeline import DISABLED_KEY, KEY, independent_captions, remap_captions_to_sequence

FILM = 'cue_cache_film'


def film_of(project):
    """``[[file, from, to, starts, ends], ...]``: which moment of which file is seen when."""
    from .studio_edit_sequence import caption_projection_sequence
    sequence = caption_projection_sequence(project)
    return [[s.source_path or sequence.source_path, s.source_in_ms, s.source_out_ms, s.timeline_in_ms, s.timeline_out_ms]
            for s in sequence.segments]


def _sequence(rows):
    from .studio_edit_sequence import EditSequence, VideoSegment
    sequence = EditSequence(source_path=rows[0][0] if rows else '')
    sequence.segments = [VideoSegment(f'aside-{index}', *row) for index, row in enumerate(rows)]
    return sequence


def put_aside(project, state, label):
    """The film as it is now, kept with the captions that leave."""
    if independent_captions(project):
        state[FILM] = {**(state.get(FILM) or {}), label: film_of(project)}


def taken_back(project, state, label, rows):
    """The waiting rows at the times of today's film. The times of their words go into ``project``."""
    from ..projects.studio_project import StudioCue
    films = dict(state.get(FILM) or {})
    film = films.pop(label, None)
    if films:
        state[FILM] = films
    else:
        state.pop(FILM, None)
    if not rows or not independent_captions(project) or label in (project.studio_state.get(DISABLED_KEY) or ()):
        return rows
    if film is None:
        if (state.get('role_decisions') or {}).get(label) == 'manual':
            return rows                     # put aside by an older version: nobody knows how the film was cut then
        end = max([int(project.media.duration_ms or 0), *(row['end_ms'] for row in rows)])
        film = [[project.media.path, 0, end, 0, end]]       # put aside by recognition, before anything was cut
    today = film_of(project)
    if film == today:
        return rows
    timeline = project.studio_state.get(KEY) or {}
    instances = timeline.get('instances') or {}
    side = copy.copy(project)
    side.cues = [StudioCue(**copy.deepcopy(row)) for row in rows]
    side.studio_state = {KEY: dict(version=1, instances={row['id']: copy.deepcopy(instances[row['id']]) for row in rows if row['id'] in instances}),
                         'cue_statuses': {}}
    remap_captions_to_sequence(side, _sequence(film), _sequence(today))
    kept = {cue.id for cue in side.cues}
    words = {key: row for key, row in side.studio_state[KEY]['instances'].items() if key in kept}
    if words:
        project.studio_state[KEY] = {**timeline, 'instances': {**instances, **words}}
    if side.studio_state['cue_statuses']:
        project.studio_state['cue_statuses'] = {**(project.studio_state.get('cue_statuses') or {}), **side.studio_state['cue_statuses']}
    return [asdict(cue) for cue in side.cues]
