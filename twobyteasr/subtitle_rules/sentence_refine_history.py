"""Recover recognition fallback windows against the open project's source evidence."""

import json
from pathlib import Path

from ..projects.document_read import read_cues, read_value


def _repair_key(row):
    return (row.get('content_start'), row.get('content_end'), row.get('origin'),
            tuple(row.get('before', ())), tuple(row.get('after', ())))


def recover_grouping_windows(project, report=None):
    """Return one receipt per historic window. Historic row indices are evidence only."""
    from subtitle_core import content_exact
    if report is None:
        if not project.report_path:
            return []
        try:
            report = json.loads(Path(project.report_path).read_bytes())
        except (OSError, ValueError):
            return []
    metadata = project.generation_metadata
    identity = metadata.get('media_identity', {})
    result = report.get('result', {}).get('outputs', {})
    try:
        ref = json.loads(result.get('result_ref_json') or '{}')
    except (TypeError, ValueError):
        return []
    if (not ref.get('project_id') or ref['project_id'] != project.project_id
            or not identity.get('fingerprint') or identity['fingerprint'] != ref.get('media_fingerprint')
            or report.get('job_id') != metadata.get('job_id')):
        return []
    if not any(e.get('event') in {'grouping_minimal_fallback','grouping_source_range_retained'} for e in report.get('events',())):
        return []
    from ..recognition.reporting import detail_events
    traces = {}
    for event in detail_events(report,project.report_path,'grouping_trace'):
        if event.get('event') == 'grouping_trace' and event.get('job_id') == report['job_id']:
            traces.setdefault(str(event.get('batch_id')), []).append(event)
    current = metadata.get('segmentation_source_spans', {}).get('cues', {})
    receipts = []
    for event in report.get('events', []):
        if event.get('event') not in {'grouping_minimal_fallback', 'grouping_source_range_retained'} or event.get('job_id') != report['job_id']:
            continue
        a, b = event['content_start'], event['content_end']
        matches = [trace for trace in traces.get(str(event['batch_id']), ())
                   if any(_repair_key(repair) == _repair_key(event) for repair in trace.get('boundary_receipts', ()))]
        trace = matches[0] if len(matches) == 1 else {}
        sources = set(trace.get('source_segment_ids', ()))
        historical_text = []
        historic_times = []
        cursor = 0
        for edge, cue in zip(trace.get('final_boundaries', ()), trace.get('cues', ())):
            if cursor < b and a < edge:
                historical_text.append(cue['text'])
                historic_times.extend((round(cue['start']*1000), round(cue['end']*1000)))
            cursor = edge
        matched = []
        if historical_text:
            left, right = min(historic_times), max(historic_times)
            for cue in read_cues(project):
                if cue.start_ms >= right + 350 or cue.end_ms <= left - 350:
                    continue
                info = current.get(cue.id, {})
                old = info.get('boundary_receipt', {})
                if (set(part.get('source_id') for part in info.get('parts', ())) & sources
                        and any(_repair_key(repair) == _repair_key(event) for repair in old.get('repairs', ()))):
                    matched.append(cue)
            if content_exact(''.join(c.text for c in matched)) != content_exact(''.join(historical_text)):
                matched = []
        receipts.append(dict(project_id=project.project_id, media_fingerprint=identity['fingerprint'],
            job_id=report['job_id'], batch_id=event['batch_id'], index_unit=trace.get('index_unit'),
            range_id=f"history:{report['job_id']}:{event['batch_id']}:{a}:{b}",
            source_ids=sorted(sources), source_span=[a, b], input_text=''.join(historical_text),
            start_ms=min(historic_times, default=None), end_ms=max(historic_times, default=None),
            category=event.get('reason'), status='matched' if matched else 'unmapped',
            last_candidate=event.get('after', []), cue_ids=[cue.id for cue in matched]))
    return receipts


def import_grouping_history(project):
    """Keep the verified source windows with the project after the report moves."""
    state = project.studio_state.get('ai_sentence_refine', {})
    metadata = project.generation_metadata
    job_id = metadata.get('job_id')
    if not job_id:
        return
    windows = list(state.get('historical_windows') or recover_grouping_windows(project))
    known = {row['range_id'] for row in windows}
    fingerprint = metadata.get('media_identity', {}).get('fingerprint')
    spans = metadata.get('segmentation_source_spans', {}).get('cues', {}) if metadata.get('grouping_pending') else {}
    from ..providers.asr_provider_snapshot import strip_boundary_space
    for index, pending in enumerate(metadata.get('grouping_pending') or (), 1):
        if not isinstance(pending, dict):
            continue
        batch = pending.get('batch_id')
        sources = set(pending.get('source_segment_ids') or ())
        key = f"recognition:{job_id}:{batch}:{index}"
        if key in known or not sources or not fingerprint:
            continue
        matched = []
        for cue in read_cues(project):
            info = spans.get(cue.id, {})
            parts = info.get('parts', ())
            if not parts or not {part.get('source_id') for part in parts} <= sources:
                continue
            if info.get('origin') in {'ai_accepted', 'ai_targeted_correction'}:
                continue
            raw = ''.join(part.get('raw_text', '') for part in parts)
            if strip_boundary_space(raw) == strip_boundary_space(cue.text):
                matched.append(cue)
        windows.append(dict(project_id=project.project_id, media_fingerprint=fingerprint, job_id=job_id,
            range_id=key, batch_id=batch, source_ids=sorted(sources), source_span=pending.get('content_span'),
            start_ms=min((cue.start_ms for cue in matched), default=None),
            end_ms=max((cue.end_ms for cue in matched), default=None), input_text=''.join(cue.text for cue in matched),
            category=pending.get('reason'), status='matched' if matched else 'unmapped',
            cue_ids=[cue.id for cue in matched]))
    if windows:
        project.studio_state.setdefault('ai_sentence_refine', {})['historical_windows'] = windows


def map_grouping_window(project, window, candidates=None):
    from subtitle_core import content_exact

    start, end = window.get('start_ms'), window.get('end_ms')
    if start is None or end is None:
        return ()
    expected = content_exact(window.get('input_text', ''))
    if not expected:
        return ()
    spans = read_value(project, 'generation_metadata', 'segmentation_source_spans', {}).get('cues', {})
    sources = set(window.get('source_ids', ()))
    eligible = []
    for cue in read_cues(project) if candidates is None else candidates:
        if cue.start_ms >= end + 350 or cue.end_ms <= start - 350:
            continue
        parts = spans.get(cue.id, {}).get('parts', ())
        source_ids = {part.get('source_id') for part in parts}
        for ref in cue.evidence_refs:
            row = project.asr_evidence.get(ref, {})
            if row.get('segment_id') is not None:
                source_ids.add(row['segment_id'])
            if str(ref).startswith(('segment-', 'segment:')) and str(ref)[8:].isdigit():
                source_ids.add(int(str(ref)[8:]))
        if sources.intersection(source_ids):
            eligible.append(cue)
    # Without a unique full-text match keep the historical range unassigned.
    # Split and merged cues can own the whole range plus adjacent source text.
    eligible.sort(key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    hits = []
    for i in range(len(eligible)):
        combined = ''
        for j in range(i, len(eligible)):
            combined += content_exact(eligible[j].text)
            if combined == expected:
                hits.append(tuple(eligible[i:j+1]))
                break
            if not expected.startswith(combined):
                break
    if len(hits) == 1:
        return hits[0]
    if hits:
        return ()
    combined = ''.join(content_exact(cue.text) for cue in eligible)
    if (eligible and combined.count(expected) == 1 and eligible[0].start_ms <= start + 350
            and eligible[-1].end_ms >= end - 350):
        return tuple(eligible)
    return ()
