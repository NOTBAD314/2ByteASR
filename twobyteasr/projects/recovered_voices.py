"""Speech filled into gaps is one lane to check, not a person per gap (user, 2026-12-23).

Recognition fills each gap under a label of its own (``RECOVERY_<sample>_…``), because nothing says
who spoke there. A two-hour recording had well over a hundred of them: they were most of its 141
"speakers". Voiceprints have already moved every one they could prove to its person. Those with a
voiceprint candidate stay apart, for the user to confirm. The rest share one lane that is named for
what it is. It claims nobody's identity: each label keeps its captions and its own role record, so
any of them can be split off again, and nothing is hidden or deleted.
"""
from __future__ import annotations

import re

from ..i18n import tr

PREFIX = 'RECOVERY_'
_PLACE = re.compile(r'RECOVERY_(\d+)_')
_RATE = 16_000                      # the labels count samples of the recognizer's audio
LEAST = 3
OVERLAP_MS = 200                    # two voices at once cannot share a lane


def _candidates(project) -> set:
    """Labels a voiceprint review still offers as somebody."""
    state = project.generation_metadata.get('speaker_recovery') or {}
    report = (state.get('processing') or {}).get('voiceprint_review') or {}
    present = {speaker.id for speaker in project.speakers}
    return {label for group in report.get('groups') or () if len(set(group) & present) > 1 for label in group}


def lanes(project) -> list[str]:
    """The labels that can share the lane; the one that says most first."""
    state = project.generation_metadata.get('speaker_recovery') or {}
    if not state.get('raw_segments') or state.get('confirmed_by'):
        return []
    roles, kept = state.get('roles') or {}, _candidates(project)
    spans: dict[str, list] = {}
    for cue in project.cues:
        if (str(cue.speaker_id).startswith(PREFIX) and roles.get(cue.speaker_id) == 'unconfirmed'
                and cue.speaker_id not in kept):
            spans.setdefault(cue.speaker_id, []).append((cue.start_ms, cue.end_ms))
    ordered = sorted(spans, key=lambda key: (-sum(end - start for start, end in spans[key]), spans[key][0], key))
    taken, chosen = [], []
    for key in ordered:
        if any(min(end, b) - max(start, a) > OVERLAP_MS for start, end in spans[key] for a, b in taken):
            continue
        taken.extend(spans[key])
        chosen.append(key)
    return chosen if len(chosen) >= LEAST else []


def place_ms(label):
    """Where in the recording this gap was, which is all its label says; None for any other label."""
    found = _PLACE.match(str(label))
    return round(int(found[1]) * 1000 / _RATE) if found else None


def place_name(label) -> str:
    """「02:21 补回的话」 instead of RECOVERY_2256000_S00; '' for a label that is no filled gap."""
    ms = place_ms(label)
    if ms is None:
        return ''
    minutes, seconds = divmod(ms // 1000, 60)
    hours, minutes = divmod(minutes, 60)
    return tr('{time} 补回的话', time=f'{hours}:{minutes:02d}:{seconds:02d}' if hours else f'{minutes:02d}:{seconds:02d}')


def gather(project) -> bool:
    """New recognition projects only: the recovered speech nobody could place shares one lane."""
    from ..recognition.scoped_voiceprint import cue_signature
    from ..recognition.speaker_recovery import apply_candidate_roles
    chosen = lanes(project)
    if not chosen:
        return False
    target, state = chosen[0], project.generation_metadata['speaker_recovery']
    before = {key: state.get(key) for key in ('confirmed_by',)}
    review = (state.get('processing') or {}).get('voiceprint_review')
    current = isinstance(review, dict) and review.get('cue_signature') == cue_signature(project.cues)
    result = apply_candidate_roles(project, state, [(key, 'merge:' + target) for key in chosen[1:]],
                                   decision_source='recovered_voice')
    if result is None:
        return False
    state = result.generation_metadata['speaker_recovery']
    for key, value in before.items():           # nobody confirmed anything
        state.pop(key, None) if value is None else state.update({key: value})
    if current:
        state['processing']['voiceprint_review']['cue_signature'] = cue_signature(result.cues)
    name = str(tr('补识别·待确认'))         # plain text: this is saved in the project
    entries = result.generation_metadata.setdefault('speaker_names', {'version': 1, 'entries': {}})['entries']
    entries[target] = dict(entries.get(target) or {}, name=name, automatic=False, raw_label=target)
    next(speaker for speaker in result.speakers if speaker.id == target).name = name
    state.setdefault('reasons', {})[target] = str(tr('补识别补回的话，声纹比不出是谁；各处原来的标签都保留，可以拆开。'))
    state['recovered_voices'] = dict(version=1, target=target, labels=chosen)
    result.generation_metadata.setdefault('speaker_organization', {})['needs_manual_host_selection'] = len(result.speakers) > 1
    project.cues, project.speakers = result.cues, result.speakers
    project.generation_metadata, project.studio_state = result.generation_metadata, result.studio_state
    return True


__all__ = ['gather', 'lanes', 'place_ms', 'place_name']
