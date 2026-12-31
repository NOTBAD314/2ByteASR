"""Speech gaps and the task report of several separately recognized audio tracks.

Each track is recognized and reported on its own. The combined project kept the
first track's gap list and the first track's report, so words missing on another
track were shown nowhere and the task said 完成 (2026-12-23).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from .speech_coverage import KEY, counts


def _shifted(gap, seconds):
    if not seconds:
        return gap
    for key in ('start', 'end'):
        gap[key] = gap[key]+seconds
    for key in ('remaining_ranges', 'recovered_ranges', 'short_ranges'):
        if gap.get(key):
            gap[key] = [[a+seconds, b+seconds] for a, b in gap[key]]
    return gap


def combined_state(lanes, *, kept=None, kept_sources=frozenset(), primary=''):
    """One gap list for the project: every gap says which track it belongs to.

    ``lanes``: ``(source, label, state)`` of the tracks just recognized;
    ``kept``: the earlier project's state, of which the gaps of tracks in
    ``kept_sources`` (not recognized now) stay.
    """
    states = [row for row in lanes if row[2]]
    if not states and not (kept or {}).get('gaps'):
        return None
    base = states[0][2] if states else kept
    result = {key: copy.deepcopy(value) for key, value in base.items() if key not in ('gaps', 'decisions')}
    result['gaps'], result['decisions'] = [], {}

    def add(state, prefix, source, label):
        if state.get('input_sequence') != base.get('input_sequence'):
            return  # another cut of the timeline: its seconds do not name the same places
        shift = (state.get('input_offset_ms', 0)-base.get('input_offset_ms', 0))/1000
        ids = {}
        for gap in state.get('gaps', ()):
            lane = str(gap.get('audio_lane') or source or primary)
            if source is None and lane not in kept_sources:
                continue
            row = _shifted(copy.deepcopy(gap), shift)
            ids[gap['id']] = gap['id'] if gap.get('audio_lane') else f"{prefix}:{gap['id']}"
            row.update(id=ids[gap['id']], audio_lane=lane)
            row.setdefault('audio_lane_label', label)
            result['gaps'].append(row)
        for key, decision in (state.get('decisions') or {}).items():
            # A place marked as no speech was heard on one track only.
            if key in ids:
                result['decisions'][ids[key]] = {k: copy.deepcopy(v) for k, v in decision.items()
                                                 if k not in ('start', 'end')}
    if kept:
        add(kept, 'kept', None, '')
    for source, label, state in states:
        add(state, str(source.get('lane_id') or ''), str(source.get('source_key') or ''), label)
    result['gaps'].sort(key=lambda g: (g['start'], g['end'], g['id']))
    result['duration'] = max([float(s[2].get('duration') or 0) for s in states] or [float(base.get('duration') or 0)])
    if not result['decisions']:
        result.pop('decisions')
    return result


def _merged(rows):
    """Counts add up, lists follow each other, one unfinished track leaves the whole unfinished."""
    rows = [row for row in rows if row not in (None, '')]
    if not rows:
        return None
    first = rows[0]
    if isinstance(first, bool) or not isinstance(first, (int, float, list, dict)):
        return first
    if isinstance(first, (int, float)):
        return sum(row for row in rows if isinstance(row, (int, float)))
    if isinstance(first, list):
        return [item for row in rows if isinstance(row, list) for item in row]
    rows = [row for row in rows if isinstance(row, dict)]
    result = {}
    for key in dict.fromkeys(key for row in rows for key in row):
        values = [row[key] for row in rows if key in row]
        if key == 'status':
            result[key] = next((v for v in values if v in ('failed', 'partial')), values[0])
        else:
            result[key] = _merged(values)
    return result


def write_combined_report(target, tracks, *, job_id, status, state, cue_count, notes=()):
    """The task's report over every track; ``tracks``: ``(label, report path)`` in order.

    Returns ``(json path, text path)``, or empty strings when a track left no
    readable report (the caller keeps what it had).
    """
    from . import reporting
    reports = []
    for label, path in tracks:
        try:
            reports.append((label, json.loads(Path(path).read_text(encoding='utf-8-sig'))))
        except (OSError, ValueError, TypeError):
            return '', ''
    first = reports[0][1]
    report = copy.deepcopy(first)
    named = lambda label, text: f'{label} · {text}'
    # The first track's steps stay last: pages read the newest step of a name.
    report['stages'] = [dict(row, label=named(label, row.get('label') or '')) for label, r in reports[1:]
                        for row in r.get('stages', ())] + list(report.get('stages') or ())
    report['events'] = [dict(row, audio_lane_label=label) for label, r in reports for row in r.get('events', ())
                        if row.get('event') != 'speech_coverage_final']
    gaps = reporting.completion_events([dict(state or {}, event='speech_coverage_final')])
    report['events'].extend(gaps)
    report['review_items'] = [dict(row, audio_lane_label=label) for label, r in reports for row in r.get('review_items', ())]
    for label, note in notes:
        report['review_items'].append(dict(timestamp=0., category='音轨识别未完成', detail=named(label, note), text='',
                                           priority=3, severity='warning'))
    for key in ('polishing_summary', 'terminology_summary', 'review_severity_counts', 'api_usage'):
        value = _merged([r.get(key) for _label, r in reports])
        if value is not None:
            report[key] = value
    if notes and report.get('review_severity_counts'):
        report['review_severity_counts']['warning'] = report['review_severity_counts'].get('warning', 0)+len(notes)
    result = report['result'] = dict(report.get('result') or {})
    for key in ('transcript_counts', 'elapsed_seconds', 'segment_count', 'grouping_pending', 'review_classification'):
        value = _merged([(r.get('result') or {}).get(key) for _label, r in reports])
        if value is not None:
            result[key] = value
    counted = counts(state)
    result['cue_count'] = cue_count
    result['speech_coverage_summary'] = counted
    result['transcript_counts'] = dict(result.get('transcript_counts') or {}, final_cue_count=cue_count, **counted)
    result['outputs'] = dict(project=str(target))
    report.update(status=status, job_id=job_id, audio_lanes=[label for label, _r in reports],
                  finished_at=max((str(r.get('finished_at') or '') for _label, r in reports), default=''))
    folder = Path(target).parent/'reports'
    name = Path(str((report.get('media') or {}).get('path') or 'media')).stem
    paths = str(folder/f'{name}_字幕任务报告.json'), str(folder/f'{name}_字幕任务报告.txt')
    try:
        reporting._write_report(report, paths)
    except (OSError, KeyError, TypeError, ValueError):
        # A track's report without its settings still leaves the readable JSON.
        return (paths[0], '') if Path(paths[0]).is_file() else ('', '')
    return paths


__all__ = ['KEY', 'combined_state', 'write_combined_report']
