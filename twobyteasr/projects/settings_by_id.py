"""Settings a project keeps under the number of a track or a speaker, and how to take them away with it.

Numbers are handed out again: a new sound lane is the highest number plus one, a new person the first
free S number. Whatever stays behind under a deleted number is therefore taken over by the next track or
speaker that gets it: an old volume curve, a separated stretch that plays nothing, a hidden caption track
whose eye looks open. A new setting kept per track or per speaker belongs in the lists below.

Nothing here changes a container in place: undo commands and saved revisions may hold the same object.
"""
from __future__ import annotations

from collections.abc import Mapping

STREAM_LANES_FOLDED = 'audio_stream_lanes_collapsed'

# Lists or maps of speaker ids. Not here, because they are a record of what was recognized or decided and
# not a setting: ``speaker_names`` (reserved names) and ``speaker_organization`` (who was merged into whom).
_SPEAKER_SETTINGS = (
    ('studio_state', 'subtitle_track_visibility'),
    ('studio_state', 'speaker_labels'),
    ('studio_state', 'speaker_roles', 'auto'),
    ('studio_state', 'speaker_roles', 'manual'),
    ('studio_state', 'speaker_roles', 'counts'),
    ('studio_state', 'speaker_categories'),
    ('studio_state', 'speaker_audio_sources'),
    ('studio_state', 'caption_ripple_disabled_speakers'),
    ('studio_state', 'locked_speakers'),
    ('generation_metadata', 'subtitle_imports', 'tracks'),
)


def state_without_tracks(state, gone):
    """``{studio_state key: new value}`` for the settings that name a track in ``gone``, without them."""
    changed = {}
    for key in ('audio_track_gain_db', 'audio_keyframes'):
        rows = state.get(key)
        if isinstance(rows, Mapping) and gone & rows.keys():
            changed[key] = {track: row for track, row in rows.items() if track not in gone}
    solo = state.get('audio_solo_track_ids') or ()
    if gone.intersection(solo):
        changed['audio_solo_track_ids'] = [track for track in solo if track not in gone]
    # "These seconds play the separated sounds": the lanes with the separated sounds stay as they are.
    stems = state.get('audio_stem_replacements') or ()
    if any(row['source'] in gone for row in stems):
        changed['audio_stem_replacements'] = [row for row in stems if row['source'] not in gone]
    # The speaker still comes from that file and stream; only the lane to listen to is no longer there.
    heard = state.get('speaker_audio_sources')
    if isinstance(heard, Mapping) and any((row or {}).get('lane_id') in gone for row in heard.values()):
        changed['speaker_audio_sources'] = {speaker: {**row, 'lane_id': ''} if (row or {}).get('lane_id') in gone else row
                                            for speaker, row in heard.items()}
    return changed


def audio_ids_with_settings(project):
    """Sound lanes the project still has a curve or a separation for, whether the lane exists or not."""
    state = project.studio_state
    return {*(state.get('audio_keyframes') or ()), *(row['source'] for row in state.get('audio_stem_replacements') or ())}


def _own_keys(path, speaker):
    """A speaker's own keys in the map or list at ``path``."""
    return (speaker, 'speaker:' + speaker) if path[-1] == 'subtitle_track_visibility' else (speaker,)


def _read(project, path):
    value = getattr(project, path[0])
    for key in path[1:]:
        value = value.get(key) if isinstance(value, Mapping) else None
    return value


def _write(project, path, value):
    owner = getattr(project, path[0])
    for key in path[1:-1]:
        copied = dict(owner.get(key) or {})
        owner[key] = copied
        owner = copied
    owner[path[-1]] = value


def speaker_setting_paths(project, speakers):
    """Where the project keeps a setting of one of ``speakers``."""
    return [path for path in _SPEAKER_SETTINGS
            if any(key in (_read(project, path) or ()) for speaker in speakers for key in _own_keys(path, speaker))]


def take_speaker_settings(project, paths, speakers):
    """Remove the settings of ``speakers`` at ``paths``; returns what ``put_back_speaker_settings`` needs."""
    taken = []
    for path in paths:
        rows, wanted = _read(project, path) or (), {key for speaker in speakers for key in _own_keys(path, speaker)}
        if isinstance(rows, Mapping):
            own = [(key, value) for key, value in rows.items() if key in wanted]
            rest = {key: value for key, value in rows.items() if key not in wanted}
        else:
            own = [(rank, value) for rank, value in enumerate(rows) if value in wanted]
            rest = [value for value in rows if value not in wanted]
        if own:
            taken.append((path, own, isinstance(rows, Mapping)))
            _write(project, path, rest)
    return taken


def put_back_speaker_settings(project, taken):
    """Undo ``take_speaker_settings``; what other speakers were given in the meantime stays."""
    for path, own, by_key in taken:
        rows = _read(project, path)
        if by_key:
            _write(project, path, {**(rows or {}), **dict(own)})
        else:
            rows = list(rows or ())
            for rank, value in own:
                rows.insert(rank, value)
            _write(project, path, rows)

