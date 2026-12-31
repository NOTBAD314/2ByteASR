"""Source-backed clip suggestions. All times here are original-media milliseconds.

The existing HighlightCandidate remains the persisted and undoable object. This
module builds its evidence and validates editorial proposals; it never cuts media.
"""
from __future__ import annotations

import copy
import hashlib
import json
import re
import bisect
import unicodedata

from ..media.danmaku_binding import analysis_media, normalized_source
from ..timeline.studio_edit_sequence import HighlightCandidate, sequence_of
from ..projects.studio_project import StudioCue, analysis_transcript_cues
from ..i18n import tr


def source_project(project, *, count_only=False):
    """Use only captions whose source clock and source recording are known."""
    from functools import cache
    from ..projects.save_ownership import access
    cached_path = cache(normalized_source)
    def normalize(value):
        return cached_path(str(value or ''))
    with access(project):
        view = copy.copy(project)
    view.media = analysis_media(project)
    source = normalize(view.media.path)
    transcript = project.studio_state.get('analysis_transcript') or {}
    fast_source = transcript.get('source_path') or project.media.path
    fast = analysis_transcript_cues(project) if normalize(fast_source) == source else []
    if fast:
        view.cues = fast
        return len(view.cues) if count_only else view
    if project.render_settings.get('_cue_domain') != 'timeline':
        view.cues = list(project.cues) if normalize(project.media.path) == source else []
        return len(view.cues) if count_only else view
    from ..timeline.studio_edit_sequence import recording_sequence
    sequence = recording_sequence(project)[1]
    mapped = {}
    segments = [s for s in sequence.segments if normalize(s.source_path) == source]
    starts = [s.timeline_in_ms for s in segments]
    ordered = all(a.timeline_out_ms <= b.timeline_in_ms for a, b in zip(segments, segments[1:]))
    # Immutable source captions remain available after generating a shorter edit.
    from ..projects.document_read import read_cues, read_records_only, read_value
    receipt = read_value(project, 'studio_state', 'caption_timeline') or {}
    if normalize(project.media.path) == source:
        for raw in receipt.get('source_archive') or []:
            try:
                # The range worker archives its inserted cues in timeline time.
                # Only the live projection below can supply their source clock.
                if isinstance(raw, dict) and re.match(r'^range-[a-f0-9]{12}-', str(raw.get('id', ''))):
                    continue
                cue = StudioCue(**raw)
                mapped[(cue.start_ms, cue.end_ms, cue.text)] = cue
            except (TypeError, ValueError):
                continue
    # IndexedDictionary truth testing would materialize the entire receipt
    # directory. Count directly from the immutable records where available.
    instances = receipt.get('instances')
    if instances is None:
        instances = {}
    if count_only:
        from ..projects.document_read import published_root, IndexedDictionary
        root = published_root(project)
        if root is not None and root.parent is None and isinstance(instances, IndexedDictionary):
            # The unedited root already holds the individual receipts. No need
            # to unpack, pair and repack word overrides for a source count.
            instances = root.receipts
    rows = read_records_only(project) if count_only else read_cues(project)
    for cue in rows:
        ownership = instances.get(cue.id) or {}
        known={normalize(span.get('source_path','')) for span in ownership.get('source_spans',[])
               if isinstance(span,dict) and span.get('source_path')}
        if not known and ownership.get('source_path'):
            known={normalize(ownership['source_path'])}
        if known and known!={source}:
            continue
        if not known and normalize(project.media.path)!=source:
            continue  # timing overlap alone cannot attribute old captions to new footage
        if ordered:
            index = bisect.bisect_right(starts, cue.start_ms) - 1
            matches = (segments[index],) if index >= 0 else ()
        else:
            matches = segments
        for segment in matches:
            if not segment.timeline_in_ms <= cue.start_ms < cue.end_ms <= segment.timeline_out_ms:
                continue
            scale = segment.source_duration_ms / max(1, segment.duration_ms)
            start = segment.source_in_ms + round((cue.start_ms - segment.timeline_in_ms) * scale)
            end = segment.source_in_ms + round((cue.end_ms - segment.timeline_in_ms) * scale)
            clone = None
            if not count_only:
                clone = copy.copy(cue)
                clone.start_ms, clone.end_ms = start, end
            mapped[(start, end, cue.text)] = clone
    if count_only:
        return len(mapped)
    view.cues = sorted(mapped.values(), key=lambda cue: (cue.start_ms, cue.end_ms))
    return view


def worker_snapshot(project):
    """Detach only analysis inputs, not the project's large recognition cache."""
    from ..projects.studio_project import SubtitleProject
    view=source_project(project)
    return SubtitleProject(media=copy.deepcopy(view.media), cues=copy.deepcopy(view.cues),
                           speakers=copy.deepcopy(view.speakers), styles=copy.deepcopy(view.styles),
                           render_settings={'_cue_domain':'source'})


def stable_id(source, start, end):
    key = f'{normalized_source(source)}|{int(start)}|{int(end)}'
    return 'hl-' + hashlib.sha256(key.encode('utf-8')).hexdigest()[:20]


def clock(ms):
    sec = max(0, int(ms)) // 1000
    return f'{sec // 3600}:{sec // 60 % 60:02}:{sec % 60:02}' if sec >= 3600 else f'{sec // 60:02}:{sec % 60:02}'


def comment_key(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    return re.sub(r'(.)\1{2,}', r'\1', re.sub(r'[\W_]+', '', text))


def informative(text):
    key = comment_key(text)
    return (len(key) >= 4 and len(set(key)) >= 3 and not re.fullmatch(
        r'(?:笑死(?:我了)?|太好笑了|真的假的|太厉害了|好家伙|卧槽|怎么回事|什么情况|啊|哈|草|艹|w|6|233)+', key))


def prepare_evidence(project, locals_, document=None, *, offset_ms=0):
    from .studio_highlight_analyzer import signal_context_range
    event_times=[e.time_ms for e in document.events] if document else []
    for local in locals_:
        start, end = signal_context_range(project, local.start_ms, local.end_ms)
        rows = []
        for cue in project.cues:
            if cue.end_ms > start and cue.start_ms < end and cue.text.strip():
                rows.append(dict(id=f's:{cue.id}:{cue.start_ms}:{cue.end_ms}', kind='subtitle',
                                 start_ms=cue.start_ms, end_ms=cue.end_ms, text=cue.text,
                                 source_path=project.media.path))
        if document:
            seen = set()
            events = document.events[bisect.bisect_left(event_times,start):bisect.bisect_left(event_times,end)]
            # Keep actual comments, selected for reaction/diversity, with their
            # original timestamps. Never store an AI summary as a quotation.
            from .studio_danmaku import REACTION_PATTERNS, _is_promotional, _is_routine
            peak=local.danmaku.start_ms if local.danmaku else local.start_ms
            events.sort(key=lambda e: (abs(e.time_ms-peak)>30000, not informative(e.text),
                                      -sum(bool(p.search(e.text)) for _, p in REACTION_PATTERNS),
                                      abs(e.time_ms-peak)))
            for event in events:
                key = comment_key(event.text) or event.text[:1]
                if key in seen or _is_promotional(event.text) or _is_routine(event.text):
                    continue
                seen.add(key)
                digest = hashlib.sha256(f'{document.path}|{event.time_ms}|{event.text}'.encode('utf-8')).hexdigest()[:20]
                rows.append(dict(id='d:' + digest,
                                 kind='danmaku', start_ms=event.time_ms, end_ms=event.time_ms,
                                 raw_time_ms=event.time_ms-offset_ms, text=event.text,
                                 source_path=project.media.path, file_path=document.path))
                if len(seen) >= 16:
                    break
        if getattr(local, "episode", None) is not None:
            from .highlight_links import annotate
            rows = annotate(project, local, rows)
        local.evidence_rows = rows


def reaction_copy(local):
    rows = [r for r in getattr(local, 'evidence_rows', []) if r['kind'] == 'danmaku']
    focus = local.danmaku.start_ms if local.danmaku else local.start_ms
    useful = [r for r in rows if informative(r['text']) and abs(r['start_ms'] - focus) <= 30000]
    if useful:
        lead = useful[0]
        return (tr('观众提到「{quote}」', quote=lead['text'][:42]),
                tr('从 {time} 前的铺垫看起，核对这条评论指的内容，再决定在哪里收尾。', time=clock(lead['start_ms'])))
    return (tr('{time} · 暂无线索说明观众为何起反应', time=clock(focus)),
            tr('这段只有简短反应，先补字幕以定位触发反应的台词。'))


def dialogue_range(project, local):
    """An extractive fallback: a complete, bounded speaking turn, never a
    guessed visual event. A long unbroken transcript stays a pending lead."""
    from .studio_highlight_analyzer import SEMANTIC_SUBTITLE_PATTERN
    rows = [r for r in getattr(local, 'evidence_rows', []) if r['kind'] == 'subtitle']
    if hasattr(local, 'anchor'):
        story = [r for r in rows if r['start_ms'] < local.end_ms and r['end_ms'] > local.start_ms]
        anchor = next((r for r in story if r['start_ms'] == local.anchor), None)
        if anchor and all(local.start_ms <= r['start_ms'] < r['end_ms'] <= local.end_ms for r in story):
            return story, anchor
        return None, None
    groups = []
    for row in rows:
        if not groups or row['start_ms'] - groups[-1][-1]['end_ms'] >= 2000:
            groups.append([row])
        else:
            groups[-1].append(row)
    relevant = [g for g in groups if g[-1]['end_ms'] > local.start_ms and g[0]['start_ms'] < local.end_ms
                and any(SEMANTIC_SUBTITLE_PATTERN.search(r['text']) for r in g)]
    relevant.sort(key=lambda g: (-sum(bool(SEMANTIC_SUBTITLE_PATTERN.search(r['text'])) for r in g), g[0]['start_ms']))
    for group in relevant:
        start, end = group[0]['start_ms'], group[-1]['end_ms']
        if not 1500 <= end-start <= 180000 or end > project.media.duration_ms:
            continue
        # A context edge can cut a longer speaking turn. Require actual silence
        # outside both ends (or the source boundary), not a sampling boundary.
        before = [c for c in project.cues if c.start_ms < start]
        after = [c for c in project.cues if c.end_ms > end]
        if not before and start>250:
            continue
        if not after and end<project.media.duration_ms-250:
            continue
        if before and start-max(c.end_ms for c in before) < 2000:
            continue
        if after and min(c.start_ms for c in after)-end < 2000:
            continue
        core = next(r for r in group if SEMANTIC_SUBTITLE_PATTERN.search(r['text']))
        return group, core
    return None, None


def local_candidate(project, local):
    from .studio_highlight_analyzer import _danmaku_signal, signal_context_range
    start, end = signal_context_range(project, local.start_ms, local.end_ms)
    title, reason = reaction_copy(local)
    group, core = dialogue_range(project, local)
    if core:
        core_index=group.index(core)
        # Recognition splits a sentence across cues. Join adjacent fragments
        # before quoting a title, so it does not end at "感觉离真相".
        phrase=core['text'].strip()
        for following in group[core_index+1:core_index+3]:
            if (re.search(r'[。！？!?]$',phrase) or len(phrase)>=12
                    or following['text'].startswith(('尤其','然后','所以','接下来'))):break
            phrase+=following['text'].strip()
        title = tr('谈到「{quote}」',quote=phrase[:35])
        first, last = group[0]['text'][:22], group[-1]['text'][:22]
        reason = (tr('从「{first}」说到「{last}」，可保留这轮完整对话。',first=first,last=last) if len(group) > 1
                  else tr('「{quote}」表达了明确反应，可先看这句前后的现场。',quote=core['text'][:42]))
    elif local.danmaku is None:
        rows = [r for r in getattr(local, 'evidence_rows', []) if r['kind'] == 'subtitle']
        title = tr('字幕提到「{quote}」',quote=rows[0]['text'][:30]) if rows else tr('{time} 附近有对话线索',time=clock(local.start_ms))
        reason = tr('前后对话尚不能分成完整片段，请先查看现场并设置起止。')
    episode = getattr(local, "episode", None)
    if core and episode is not None:
        opening = project.cues[episode.setup if episode.setup is not None else episode.first]
        def fragment(text):
            text = text.strip().rstrip("。.")
            return text if len(text)<=24 else text[:23]+"…"
        title = "「" + fragment(core["text"]) + "」"
        reason = f"从「{fragment(opening.text)}」接到「{fragment(group[-1]['text'])}」。"
    if core and getattr(local, 'local_reason', ''):
        reason = local.local_reason + '。' + reason
    if core and getattr(local, 'sound', None) is not None:
        reason += f' {clock(local.sound)} 附近音量突升，可能是环境声，请试听。'
    if core and getattr(local, 'delay', None) is not None:
        reason += f' 弹幕反应约晚 {local.delay/1000:.1f} 秒。'
    candidate = HighlightCandidate(
        id=stable_id(project.media.path, local.start_ms, local.end_ms), title=title,
        source_path=project.media.path, source_duration_ms=int(project.media.duration_ms or 0),
        source_in_ms=group[0]['start_ms'] if group else start,
        source_out_ms=group[-1]['end_ms'] if group else end,
        range_status='suggested' if group else 'unconfirmed', origin='local',
        score=local.score, reason=reason, clip_reason=reason,
        signal_in_ms=local.start_ms, signal_out_ms=local.end_ms,
        context_in_ms=start, context_out_ms=end, danmaku_signal=_danmaku_signal(local, local.danmaku),
        evidence=copy.deepcopy(getattr(local, 'evidence_rows', [])),
        boundary_refs=[group[0]['id'], group[-1]['id']] if group else [],
        key_moment_ms=core['start_ms'] if core else None,
        key_moment_ref=core['id'] if core else '',
        risk_notes=([tr('字幕描述的是话语，画面动作及结果仍需观看确认。')] if core else
                    [tr('请确认触发观众反应的内容，并设置实际剪辑起止。'),
                     tr('弹幕到达可能晚于事件；查看范围不是已确定的成片范围。')]))
    candidate.validate()
    if local.danmaku is not None:
        candidate.danmaku_signal['peak_in_ms']=local.danmaku.start_ms
        candidate.danmaku_signal['peak_out_ms']=local.danmaku.end_ms
    return candidate


def evidence_payload(project, local):
    from .studio_highlight_analyzer import signal_context_range
    start, end = signal_context_range(project, local.start_ms, local.end_ms)
    rows = getattr(local, 'evidence_rows', [])
    # A complete window may be long. Never silently label a sampled transcript
    # complete; the model must cite real rows for both editorial boundaries.
    selected = [r for r in rows if r['kind'] == 'subtitle' or informative(r['text'])]
    if len(selected) > 80:
        # Sending only the head and tail dropped the actual event. Keep one
        # contiguous spoken window centred on the signal, plus its reactions.
        dialogue = [r for r in rows if r['kind'] == 'subtitle']
        reactions = [r for r in selected if r['kind'] == 'danmaku'][:16]
        budget = 80 - len(reactions)
        peak = getattr(local, 'anchor', local.danmaku.start_ms if local.danmaku
                       else (local.start_ms + local.end_ms) // 2)
        i = min(range(len(dialogue)), key=lambda n: abs(dialogue[n]['start_ms'] - peak), default=0)
        left = max(0, min(i - budget // 2, len(dialogue) - budget))
        selected = dialogue[left:left+budget] + reactions
    # Absolute local paths and repeated provenance stay in the project, not in
    # every LLM evidence row. IDs, original text and source times suffice.
    selected=[{key:row[key] for key in ('id','kind','start_ms','end_ms','text')}
              for row in selected]
    return dict(candidate_id=stable_id(project.media.path, local.start_ms, local.end_ms),
                context_range={'start_ms': start, 'end_ms': end},
                reaction_range={'start_ms': local.danmaku.start_ms if local.danmaku and hasattr(local, 'anchor') else local.start_ms,
                                'end_ms': local.danmaku.end_ms if local.danmaku and hasattr(local, 'anchor') else local.end_ms},
                transcript_complete=sum(r['kind']=='subtitle' for r in selected) == sum(r['kind']=='subtitle' for r in rows), evidence=selected)


def parse_proposals(content, project, locals_):
    """Reject unsupported types, invented references and guessed milliseconds.
    Only subtitle references can set automatic cuts; human confirmation is UI-only.
    """
    text = str(content).strip()
    if text.startswith('```'):
        text = re.sub(r'^```(?:json)?\s*|\s*```$', '', text)
    data = json.loads(text)
    proposals = data.get('candidates') if isinstance(data, dict) else None
    if not isinstance(proposals, list):
        raise ValueError('剪辑建议没有有效候选列表')
    lookup = {stable_id(project.media.path, item.start_ms, item.end_ms): item for item in locals_}
    result, seen = [], set()
    for row in proposals:
        if not isinstance(row, dict) or not isinstance(row.get('candidate_id'), str):
            continue
        key = row['candidate_id']
        if key in seen or key not in lookup:
            continue
        seen.add(key)
        local = lookup[key]
        candidate = local_candidate(project, local)
        supplied = evidence_payload(project, local)['evidence']
        refs = {r['id']: r for r in supplied}
        citations = row.get('evidence_refs')
        valid_refs = (isinstance(citations, list) and bool(citations)
                      and all(isinstance(r, str) and r in refs for r in citations))
        has_subtitles = valid_refs and any(refs[r]['kind'] == 'subtitle' for r in citations)
        audience = (valid_refs and not has_subtitles and len(set(citations)) >= 2
                    and row.get('recommended_range') is None and not row.get('key_moment_ref'))
        title, reason = row.get('title'), row.get('clip_reason')
        if (not (has_subtitles or audience) or not isinstance(title, str) or not 1 <= len(title.strip()) <= 90
                or not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 240
                or '弹幕集中' in title):
            candidate.range_status = 'unconfirmed'
            candidate.key_moment_ms = None
            candidate.validate()
            result.append(candidate)
            continue
        cited = list(dict.fromkeys(citations))
        cited_comments = sorted((refs[r] for r in cited if refs[r]['kind']=='danmaku'), key=lambda r:r['start_ms'])
        candidate.danmaku_evidence = [r['text'] for r in cited_comments[:5]]
        candidate.subtitle_evidence = [refs[r]['text'] for r in cited if refs[r]['kind']=='subtitle'][:3]
        for field in ('hook', 'edit_direction'):
            value = row.get(field)
            if isinstance(value, str):
                setattr(candidate, field, value.strip()[:90])
        if audience:
            title = tr('弹幕讨论 · {topic}', topic=title.strip())
            # A nearby line of unrelated dialogue is not evidence for this topic.
            candidate.evidence = [r for r in candidate.evidence if r['id'] in cited]
        elif not cited_comments:
            candidate.evidence = [r for r in candidate.evidence if r['kind'] == 'subtitle']
        candidate.origin = 'ai'
        candidate.title, candidate.clip_reason, candidate.reason = title.strip(), reason.strip(), reason.strip()
        candidate.event_summary = title.strip()
        candidate.range_status = 'unconfirmed'
        candidate.key_moment_ms, candidate.key_moment_ref = None, ''
        candidate.boundary_refs = []
        bounds = row.get('recommended_range')
        if isinstance(bounds, dict):
            a, b = bounds.get('start_ref'), bounds.get('end_ref')
            first, last = refs.get(a) if isinstance(a, str) else None, refs.get(b) if isinstance(b, str) else None
            if first and last and first['kind'] == last['kind'] == 'subtitle':
                start, end = first['start_ms'], last['end_ms']
                # Explicit milliseconds, if supplied, must match cited cues.
                exact = all(name not in bounds or type(bounds[name]) is int and bounds[name] == value
                            for name, value in [('start_ms', start), ('end_ms', end)])
                contiguous = all(r['id'] in refs for r in getattr(local,'evidence_rows',[])
                                 if r['kind']=='subtitle' and r['end_ms']>start and r['start_ms']<end)
                if exact and contiguous and 0 <= start < end <= project.media.duration_ms and end-start >= 40:
                    candidate.source_in_ms, candidate.source_out_ms = start, end
                    candidate.range_status = 'suggested'
                    candidate.boundary_refs = [a, b]
                    k = row.get('key_moment_ref')
                    key_row = refs.get(k) if isinstance(k, str) else None
                    cited_inside = {ref for ref in citations if refs[ref]['kind'] == 'subtitle'
                                    and start <= refs[ref]['start_ms'] < end}
                    # key_moment_ref is itself a citation. Some providers put it
                    # only there and list the setup and response in evidence_refs.
                    if (key_row and key_row['kind']=='subtitle' and len(cited_inside | {k}) >= 2
                            and start <= key_row['start_ms'] < end):
                        candidate.key_moment_ref, candidate.key_moment_ms = k, key_row['start_ms']
                    else:
                        candidate.range_status, candidate.boundary_refs = 'unconfirmed', []
        candidate.risk_notes = [tr('AI 根据字幕提出建议，尚未经过人工观看确认。')]
        if audience:
            candidate.risk_notes = [tr('仅归纳观众说法，尚未核对画面。')]
        if not candidate.clip_range:
            candidate.risk_notes.append(tr('边界引用缺失或无效，请在现场设置起止。'))
        candidate.validate()
        result.append(candidate)
    if proposals and not result:
        raise ValueError('剪辑建议没有可追溯的来源引用')
    return result


def ranked_unique(candidates):
    """Never union context ranges into a cut. Keep different spoken events."""
    for candidate in candidates:candidate.validate()
    ordered = sorted(candidates, key=lambda c: (bool(c.clip_range), 'subtitle' in c.evidence_kinds,
                                               bool(c.boundary_refs), c.score, -c.source_in_ms), reverse=True)
    kept = []
    for item in ordered:
        duplicate = False
        for old in kept:
            if normalized_source(item.source_path) != normalized_source(old.source_path):
                continue
            a, b = item.clip_range or (item.signal_in_ms, item.signal_out_ms)
            c, d = old.clip_range or (old.signal_in_ms, old.signal_out_ms)
            overlap = max(0, min(b, d)-max(a, c)) / max(1, min(b-a, d-c))
            same_key = item.key_moment_ref and item.key_moment_ref == old.key_moment_ref
            shared = set(item.boundary_refs) & set(old.boundary_refs)
            if same_key or (overlap >= .65 and (shared or not item.clip_range or not old.clip_range
                                                or not item.evidence and not old.evidence)):
                duplicate = True
                break
        if not duplicate:
            kept.append(item)
    return kept
