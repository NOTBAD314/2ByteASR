"""Project-clock projection and undoable coverage updates for range recognition."""
from __future__ import annotations

import copy
import os

from .speech_coverage import KEY, pending, update_gap, classify_state


def audio_version(project, state):
    from ..subtitle_rules.current_issues import digest
    paths = sorted({os.path.normcase(s.source_path) for s in _input_segments(project, state)}
                   | {os.path.normcase(project.media.path)})
    files = []
    for path in paths:
        try:
            info = os.stat(path)
            files.append((path, info.st_size, info.st_mtime_ns))
        except OSError:
            files.append((path, None, None))
    return digest([state.get('identity'), files,
                   state.get('input_sequence'), state.get('input_offset_ms', 0)])


def _input_segments(project, state):
    from ..timeline.studio_edit_sequence import EditSequence, identity_segment
    snapshot = state.get('input_sequence')
    if snapshot:
        return EditSequence.from_dict(snapshot).segments
    return [identity_segment(project.media.path, round(state['duration']*1000)+state.get('input_offset_ms', 0))]


def _project_to_input(project, state, start, end):
    from ..timeline.studio_edit_sequence import sequence_of
    offset = state.get('input_offset_ms', 0)
    for current in sequence_of(project).segments:
        low, high = max(start, current.timeline_in_ms), min(end, current.timeline_out_ms)
        if high <= low or not current.duration_ms:
            continue
        rate = current.source_duration_ms/current.duration_ms
        a = current.source_in_ms+(low-current.timeline_in_ms)*rate
        b = current.source_in_ms+(high-current.timeline_in_ms)*rate
        for original in _input_segments(project, state):
            if os.path.normcase(original.source_path) != os.path.normcase(current.source_path):
                continue
            c, d = max(a, original.source_in_ms), min(b, original.source_out_ms)
            if d > c and original.source_duration_ms:
                scale = original.duration_ms/original.source_duration_ms
                yield ((original.timeline_in_ms+(c-original.source_in_ms)*scale-offset)/1000,
                       (original.timeline_in_ms+(d-original.source_in_ms)*scale-offset)/1000)


def overlapping_cues(cues, start, end):
    return sorted((cue for cue in cues if cue.start_ms < end and start < cue.end_ms),
                  key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))


def captioned_text_loss(gap, overlaps, start, end):
    from .speech_coverage import _content, subtract
    if gap.get('reason') != 'downstream_text_loss':
        return False
    evidence = gap.get('text_evidence') or ()
    wanted = ''.join(_content(row.get('raw_text') or row.get('text')) for row in evidence)
    if not wanted or not overlaps:
        return False
    # Several cues can jointly contain the original sentence. Never join
    # different speakers to manufacture a match.
    by_speaker = {}
    for cue in overlaps:
        by_speaker.setdefault(cue.speaker_id, []).append(cue)
    owners = {str(row['speaker']) for row in evidence if row.get('speaker')}
    for speaker, cues in by_speaker.items():
        if owners and owners != {speaker}:
            continue
        visible = ''.join(_content(cue.text) for cue in cues)
        if wanted == visible:
            return True
        missing = subtract([(start, end)], [(cue.start_ms, cue.end_ms) for cue in cues])
        if (sum(b-a for a, b in missing) <= max(100, .2 * (end-start))
                and wanted in visible):
            return True
    return False


OPEN_REST_MS = 1000


def _still_open(cues, start, end, heard=''):
    """What a gap still lacks after the captions written into it, [(start, end)] ms.

    A caption counts when its middle lies in the gap and it starts there. A
    neighbour that only stays on screen longer says nothing about the gap,
    unless the words ``heard`` there were added to it. Less than a second left beside such a
    caption is its own edge, eleven seconds are not (one line over 60 % used to
    close all of it).
    """
    from .speech_coverage import _content, subtract
    heard = _content(heard)
    written = [(c.start_ms, c.end_ms) for c in cues
               if start <= (c.start_ms+c.end_ms)/2 <= end and str(c.text or '').strip()
               and (c.start_ms >= start-300 or heard and heard in _content(c.text))]
    if not written:
        return [(start, end)]
    return subtract([(start, end)], written, minimum=min(OPEN_REST_MS, .4*(end-start)))


class _Visible:
    """Captions by time; a gap asks for its own few instead of reading all of them."""
    def __init__(self, project, cues):
        self.cues = sorted(cues, key=lambda c: (c.start_ms, c.end_ms, c.id))
        self.starts = [c.start_ms for c in self.cues]
        self.longest = max((c.end_ms-c.start_ms for c in self.cues), default=0)
        self.sources = project.studio_state.get('speaker_audio_sources') or {}

    def over(self, start, end, lane=''):
        """Captions of another audio track do not say what this one lacks."""
        from bisect import bisect_left
        rows = self.cues[bisect_left(self.starts, start-self.longest):bisect_left(self.starts, end)]
        return [c for c in rows if c.end_ms > start and (
            not lane or (self.sources.get(c.speaker_id) or {}).get('source_key', lane) == lane)]


def current_state(project):
    """The saved gap state, judged by today's rule. Nothing is written back.

    Projects saved before 2026-12-23 kept a partly recovered gap at 疑似漏识 on
    words that had already been recovered. When every one of those words stands
    in a caption at the recovered place, the rest is voice activity only.
    """
    from .speech_coverage import _content
    state = dict(project.generation_metadata.get(KEY) or {})
    if 'gaps' in state:
        state['gaps'] = copy.deepcopy(state['gaps'])
    offset = state.get('input_offset_ms', 0)
    plain = not state.get('input_sequence')
    for gap in pending(state):
        evidence = gap.get('evidence') or {}
        heard = evidence.get('independent_text') or {}
        words = _content(heard.get('text'))
        # A short reply that was written since says nothing about the rest of its gap either.
        reply = _content(evidence.get('independent_hint'))
        if reply:
            words, heard = reply, dict(characters=len(reply))
        if (not plain or gap.get('remaining_evidence') or evidence.get('speech_verified')
                or not reply and not evidence.get('speech_corroborated') or not gap.get('recovered_ranges')
                or not gap.get('remaining_ranges') or gap.get('error_category') or not words
                or len(words) != int(heard.get('characters') or 0)
                or any(a.get('error') for a in gap.get('attempts', ()))):
            continue
        spans = [(round(a*1000)+offset-300, round(b*1000)+offset+300) for a, b in gap['recovered_ranges']]
        written = ''.join(_content(c.text) for c in sorted(project.cues, key=lambda c: c.start_ms)
                          if any(c.start_ms < b and a < c.end_ms for a, b in spans))
        if words not in written:
            continue
        evidence.pop('independent_hint', None)
        evidence['speech_corroborated'] = False
        evidence['corroboration_spent'] = 'words_already_recovered'
        gap.update(classification='uncertain_speech', status='needs_confirmation')
    return state


def project_ranges(project, *, include_timing=False, include_written=False):
    from ..timeline.studio_edit_sequence import projected_cues, sequence_of
    if project is None:
        return []
    state = classify_state(current_state(project))
    result = []
    offset = state.get('input_offset_ms', 0)
    version = audio_version(project, state) if state.get('gaps') else ''
    decisions = state.get('decisions') or {}
    gaps=list(pending(state))
    if include_timing:
        gaps.extend(dict(gap,status='timing_confirmation',classification='timing_confirmation',
                         reason='text_retained_timing_contracted')
                    for gap in state.get('gaps',[]) if gap.get('status')=='excluded'
                    and gap.get('text_reconciliation',{}).get('reason')=='text_retained_timing_contracted')
    visible = _Visible(project, projected_cues(project) if gaps else [])
    originals = _input_segments(project, state) if gaps else []
    clips = sequence_of(project).segments if gaps else []
    for gap in gaps:
        lane = str(gap.get('audio_lane') or '')
        if any(d.get('status') == 'non_speech' and d.get('audio_version') == version
               and float(d.get('start', gap['start'])) <= gap['start']
               and float(d.get('end', gap['end'])) >= gap['end']
               for key, d in decisions.items() if key == gap['id'] or 'start' in d and 'end' in d):
            continue
        for low, high in gap.get('remaining_ranges', [[gap['start'], gap['end']]]):
            for original in originals:
                a = max(round(low*1000)+offset, original.timeline_in_ms)
                b = min(round(high*1000)+offset, original.timeline_out_ms)
                if b <= a or not original.duration_ms:
                    continue
                rate = original.source_duration_ms/original.duration_ms
                source_start = original.source_in_ms+(a-original.timeline_in_ms)*rate
                source_end = original.source_in_ms+(b-original.timeline_in_ms)*rate
                for current in clips:
                    if os.path.normcase(current.source_path) != os.path.normcase(original.source_path):
                        continue
                    start, end = max(source_start, current.source_in_ms), min(source_end, current.source_out_ms)
                    if end <= start or not current.source_duration_ms:
                        continue
                    scale = current.duration_ms/current.source_duration_ms
                    low_ms = current.timeline_in_ms + round((start-current.source_in_ms)*scale)
                    high_ms = current.timeline_in_ms + round((end-current.source_in_ms)*scale)
                    over = visible.over(low_ms, high_ms, lane)
                    if gap.get('reason') == 'downstream_text_loss' and captioned_text_loss(gap, over, low_ms, high_ms):
                        continue
                    pieces = [(low_ms, high_ms)]
                    if (not include_written and gap.get('reason') != 'downstream_text_loss'
                            and gap['status'] != 'timing_confirmation'):
                        # What the user wrote is no longer missing; the completion page and Studio agree.
                        heard = (gap.get('evidence') or {}).get('independent_text') or {}
                        pieces = _still_open(over, low_ms, high_ms, heard.get('text'))
                    whole = {} if pieces == [(low_ms, high_ms)] else dict(context_start_ms=low_ms, context_end_ms=high_ms)
                    result.extend(dict(gap, timeline_start_ms=round(a), timeline_end_ms=round(b), **whole)
                                  for a, b in pieces)
    return result


def merge_project_range(project, plan):
    state = project.generation_metadata.get(KEY)
    if not state:
        return
    rows = []
    inserted = set(plan.inserted_ids)
    sources = project.studio_state.get('speaker_audio_sources') or {}
    for cue in plan.cues:
        if cue.id in inserted:
            lane = str((sources.get(getattr(cue, 'speaker_id', '')) or {}).get('source_key') or '')
            rows.extend(dict(start=a, end=b, text=cue.text, lane=lane)
                        for a,b in _project_to_input(project, state, cue.start_ms, cue.end_ms))
    for gap in pending(state):
        # Words of one audio track do not fill what another one lacks.
        relevant = [row for row in rows if row['end'] > gap['start'] and row['start'] < gap['end']
                    and (not row['lane'] or not gap.get('audio_lane') or row['lane'] == gap['audio_lane'])]
        if relevant:
            update_gap(gap, relevant, source='studio_range_recognition')
    project.generation_metadata[KEY] = copy.deepcopy(state)


def failed_range_attempt(project, bounds, error):
    state = project.generation_metadata.get(KEY)
    if not state or not bounds:
        return False
    spans = list(_project_to_input(project, state, *bounds))
    changed = False
    for gap in pending(state):
        if any(min(b, gap['end']) > max(a, gap['start']) for a,b in spans):
            update_gap(gap, [], source='studio_range_recognition',
                       error='' if error == 'no_usable_captions' else error)
            changed = True
    return changed


def validate_range_backend(snapshot, backend):
    """A known safety refusal cannot re-enter a remote service as a crop."""
    bounds = (snapshot or {}).get('range_ms')
    data = (snapshot or {}).get('project') or {}
    state = (data.get('generation_metadata') or {}).get(KEY) or {}
    refused = [gap for gap in state.get('gaps', []) if gap.get('reason') == 'content_blocked']
    if backend != 'api' or not bounds or not refused:
        return
    from ..projects.studio_project import SubtitleProject
    from ..providers.qwen31_asr import ASRProtocolError
    project = SubtitleProject.from_dict(copy.deepcopy(data))
    state = copy.deepcopy(state)
    state['gaps'] = [dict(gap, status='pending', remaining_ranges=[[gap['start'], gap['end']]]) for gap in refused]
    project.generation_metadata[KEY] = state
    if any(row['timeline_end_ms'] > bounds[0] and row['timeline_start_ms'] < bounds[1]
           for row in project_ranges(project, include_written=True)):
        raise ASRProtocolError('此范围已有服务内容安全拒绝，请选择本地模型恢复。', 'content_blocked')
