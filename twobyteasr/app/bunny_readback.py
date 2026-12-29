"""Check the live project before handing Bunny a success receipt."""
from __future__ import annotations

from dataclasses import replace
from .bunny_tools import ToolError, _cues, _pushed, _speaker_by, undo_records


def checked(page, before, what, matches):
    record = _pushed(page, before, what)
    try:
        if matches():
            return record
    except (KeyError, ValueError, TypeError, AttributeError, StopIteration):
        pass
    _, why = undo_records([record])
    raise ToolError(f'{what}未核实。' + (why or '已撤回此次操作。'))


MAX_CUTS = 30


def _spans(page, args):
    """The stretches to cut, all in the times on screen now. The model writes them in several shapes."""
    from ..timeline.studio_clip_edit import merge_ranges
    from .bunny_tools import _within, parse_time
    rows = args.get('ranges')
    rows = [rows] if isinstance(rows, dict) else rows or [args]
    if not isinstance(rows, list) or len(rows) > MAX_CUTS:
        raise ToolError(f'ranges 要像 [{{"start": "0:08", "end": "0:10"}}]，一次最多 {MAX_CUTS} 段')
    spans = []
    for row in rows:
        a, b = (row.get('start'), row.get('end')) if isinstance(row, dict) else (
            row if isinstance(row, (list, tuple)) and len(row) == 2 else (None, None))
        a, b = _within(page, parse_time(a), '开始'), _within(page, parse_time(b), '结束')
        if a >= b:
            raise ToolError('开始要早于结束')
        spans.append((a, b))
    return merge_ranges(spans)


def cut_twice(calls):
    """Two cuts in one round: after the first, the second one's times mean another place."""
    if sum(name == 'cut_range' for name, _ in calls) > 1:
        return '剪掉第一段后时间会变，所以都没剪。把这几段一起放进一次 cut_range 的 ranges，都用现在的时间。'
    return ''


def cut(page, args):
    """Take named stretches out of the film, its sound and its subtitles, and close the gaps (one undo step)."""
    from collections import Counter
    from ..studio.studio_autocut import rough_cut_apply_command
    from ..timeline.studio_edit_sequence import projected_cues, timeline_duration_ms
    from .bunny_tools import clock
    project = page.project
    spans = _spans(page, args)
    removed = sum(b-a for a, b in spans)
    cues = list(projected_cues(project))
    touched = [c for c in cues if any(c.start_ms < b and c.end_ms > a for a, b in spans)]
    inside = {c.id for c in touched if any(a <= c.start_ms and c.end_ms <= b for a, b in spans)}
    split = {c.id: c.text for c in touched if c.id not in inside}
    whole = set(inside) | set(split)

    def moved(ms):
        return ms - sum(max(0, min(ms, b)-a) for a, b in spans)

    expected = Counter((moved(c.start_ms), moved(c.end_ms)) for c in cues if c.id not in whole)
    length = timeline_duration_ms(project)
    try:
        command = rough_cut_apply_command(project, spans, cue_ids=inside, page=page,
                                          label=f'剪掉 {len(spans)} 段，共 {removed/1000:g} 秒',
                                          changed=getattr(page, '_sequence_changed', None))
    except (ValueError, KeyError) as exc:
        raise ToolError(str(exc).replace('粗剪', '这次剪辑')) from None
    before = page.undo_stack.index()
    restore = capture(page)
    page.undo_stack.push(command)

    def matches():
        now = Counter((c.start_ms, c.end_ms) for c in projected_cues(project))
        return abs(length-timeline_duration_ms(project)-removed) <= 40 and not expected-now

    record = checked(page, before, '剪掉这段', matches)
    record.restore = restore
    page.timeline.update()
    where = '、'.join(f'{clock(a)}–{clock(b)}' for a, b in spans[:6]) + (' 等' if len(spans) > 6 else '')
    said = (f'剪掉了 {where}，共 {removed/1000:g} 秒，画面、声音和字幕一起往前接，'
            f'现在全长 {clock(timeline_duration_ms(project))}')
    if inside:
        said += f'。有 {len(inside)} 条字幕整条在里面，一起剪掉了'
    if split:
        left = [c.text for c in projected_cues(project) if c.id in split]
        said += (f'。切口碰到 {len(split)} 条字幕，请核对剩下的字：' + ' / '.join(text[:24] for text in left[:4]))
    return said + '（Ctrl+Z 可以撤销）', record


def playhead(page, target):
    actual = getattr(page.timeline, 'playhead_ms', None)
    if actual is None or abs(actual-target) > 1:
        raise ToolError(f'跳转未核实，目标 {target} 毫秒，播放头读回 {actual} 毫秒。')
    return int(actual)


def targets(page, args):
    cues = _cues(page.project)
    scope = str(args.get('scope') or ('speaker' if 'speaker' in args else 'current')).strip()
    if 'number' in args:
        n = args['number']
        if type(n) is not int or not 1 <= n <= len(cues) or scope != 'current' or 'speaker' in args:
            raise ToolError('单句请只给一个有效的字幕编号。')
        return [cues[n-1]], f'第 {n} 条'
    if 'speaker' in args:
        speaker = _speaker_by(page.project, args['speaker'])
        if not speaker or scope != 'speaker':
            raise ToolError('说话人不存在或范围冲突。')
        return [c for c in cues if c.speaker_id == speaker.id], speaker.name or speaker.id
    if scope == 'all':
        return cues, '全片'
    if scope == 'selected':
        ids = set(page.selected_cue_ids())
        return [c for c in cues if c.id in ids], '选中字幕'
    current = next((c for c in cues if c.id == page.selected_cue_id), None)
    if current is None:
        raise ToolError('请先选中一条字幕，或明确指定范围。')
    if scope == 'speaker':
        return [c for c in cues if c.speaker_id == current.speaker_id], current.speaker_id
    return [current], '当前字幕'


def style(page, args, changes):
    from ..caption_style.style_field_patch import style_fields_command
    from ..caption_style.style_resolution import resolve_cue_visual
    cues, scope = targets(page, args)
    if not cues:
        raise ToolError('范围内没有字幕。')
    ids = {c.id for c in cues}
    if 'fill_color' in changes:
        changes['primary_color'] = changes.pop('fill_color')
    op = style_fields_command(page.project, ids, changes, changed=page._changed)
    op.saved_generations = {c.id: c.appearance_generation for c in cues}
    before = page.undo_stack.index()
    restore = capture(page)
    page.undo_stack.push(op)

    def matches():
        found = [c for c in page.project.cues if c.id in ids]
        if len(found) != len(ids):
            return False
        for cue in found:
            current = resolve_cue_visual(page.project, cue).style
            if any(getattr(current, name) != value for name, value in changes.items()):
                return False
        return True

    undo = checked(page, before, '改样式', matches)
    undo.restore = restore
    labels = dict(primary_color='文字颜色', outline_color='描边颜色', outline_width='描边宽度',
                  font_size='字号', bold='粗体')
    report = '、'.join(f'{labels[k]} {v}' for k,v in changes.items())
    return f'「{scope}」{len(ids)} 条字幕，{report}（Ctrl+Z 可以撤销）', undo


def assign(page, cue, value):
    from ..timeline.studio_commands import AssignSpeakerCommand, SpeakerStateCommand
    from ..projects.studio_project import StudioSpeaker
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 40:
        raise ToolError('请给出有效的说话人名称。')
    target = _speaker_by(page.project, value)
    if target is not None:
        operation = None if target.id == cue.speaker_id else AssignSpeakerCommand(
            page.project, [cue.id], target.id, page._speaker_structure_changed)
    else:
        import re
        if re.fullmatch(r'S\d+', value.strip(), re.I):
            raise ToolError('找不到该说话人编号。')
        from itertools import count
        from ..projects.settings_by_id import speaker_setting_paths
        project = page.project
        # A number that still means someone is not given to a new person: one merged into another speaker, or
        # one whose settings stayed behind (a merged speaker's, or a project saved before 2026-12-27).
        merged = (project.generation_metadata.get('speaker_organization') or {}).get('current_speaker_ids') or {}
        occupied = {s.id for s in project.speakers} | {c.speaker_id for c in project.cues} | {*merged, *merged.values()}
        key = next(key for key in (f'S{i:02}' for i in count()) if key not in occupied and not speaker_setting_paths(project, [key]))
        target = StudioSpeaker(id=key, name=value.strip())
        updated = [replace(c, speaker_id=key) if c.id == cue.id else c for c in page.project.cues]
        operation = SpeakerStateCommand(page.project, [*page.project.speakers,target], updated,
                                        '修改单句说话人', page._speaker_structure_changed)
    return target, operation


def capture(page, *, timing=(), speaker=None, generation=None):
    """Keep only the fields whose inverse command normally leaves bookkeeping behind.

    The live HistoryStack retains all its original branches, including the redo
    nodes. Publish the earlier journal view only if no other branch was added
    or bookmarked since consent. Redo and subsequent edits republish the graph.
    """
    from copy import deepcopy
    from ..projects.document_read import read_value
    from ..projects.studio_revisions import EDIT_JOURNAL_KEY as key
    from ..projects.studio_runtime_state import DirtyDomain, state_for
    from ..timeline.studio_caption_timeline import KEY as timeline
    project = page.project
    stack = page.undo_stack
    prior = read_value(project, 'studio_state', key)        # as it is held: asking the state would write out every step
    before_auto = getattr(page,'_last_autosave_view',None)
    view = page._live_view_fields() if hasattr(page,'_live_view_fields') else {}
    absent = {k for k in view if k not in project.studio_state}
    version = getattr(project,'_studio_disk_version',None)
    baseline = dict(prior, nodes=dict(prior['nodes'])) if prior else None
    prior_ids = set(baseline['nodes']) if baseline else set()
    known = set(getattr(stack, 'graph', {}).get('nodes', {})) | prior_ids
    index = stack.index()
    instances = project.studio_state.get(timeline, {}).get('instances', {}) if timing else {}
    clocks = {n:{k:deepcopy(instances[n][k]) for k in ('word_clock_offset_ms','display_interval')
                 if k in instances[n]} for n in timing if n in instances}
    speaker_record = (deepcopy(project.generation_metadata.get('speaker_names',{}).get('entries',{}).get(speaker))
                      if speaker is not None else None)
    epoch = (generation.id,generation.appearance_generation) if generation is not None else None

    def restore():
        if page.project is not project or stack.index() != index:
            return
        graph = getattr(stack,'graph',{})
        nodes = graph.get('nodes',{})
        recent = set(nodes) - known
        route = getattr(stack, 'route', ())
        publish = (graph.get('head') == (baseline or {}).get('head','root')
                   and recent and recent.issubset(route[index+1:])
                   and not any(nodes[n].get('star') for n in recent)
                   and all(nodes.get(n) == baseline['nodes'][n] for n in prior_ids))
        auto = getattr(page,'_last_autosave_view',None)
        added = []
        if (absent and auto and auto is not before_auto and auto[0]==id(project)
                and version==getattr(project,'_studio_disk_version',None) and stack.isClean()):
            now=page._live_view_fields()
            added=[k for k in absent if k in project.studio_state
                   and project.studio_state[k]==auto[1].get(k)==view[k]==now.get(k)]
        if not (publish or clocks or speaker is not None or epoch or added):
            return
        keys = ([key] if publish else []) + ([timeline] if clocks else []) + added
        with state_for(project).transaction(project, action_id='bunny.restore',
                dirty=DirtyDomain.AUTOSAVE, affected_cue_ids=[epoch[0]] if epoch else (),
                studio_state_keys=keys, replace_state_keys=keys,
                generation_metadata_keys=['speaker_names'] if speaker is not None else ()):
            for field in added:
                project.studio_state.pop(field,None)
            if publish:
                if baseline is None:
                    project.studio_state.pop(key,None)
                else:
                    project.studio_state[key] = baseline
            if clocks:
                saved = project.studio_state[timeline]
                records = dict(saved['instances'])
                for n, fields in clocks.items():
                    item = dict(records[n])
                    item.pop('word_clock_offset_ms',None)
                    item.pop('display_interval',None)
                    records[n] = dict(item,**fields)
                project.studio_state[timeline] = dict(saved, instances=records)
            if speaker is not None:
                names = project.generation_metadata['speaker_names']
                entries = dict(names['entries'])
                if speaker_record is None:
                    entries.pop(speaker,None)
                else:
                    entries[speaker] = speaker_record
                project.generation_metadata['speaker_names'] = dict(names,entries=entries)
            if epoch:
                cue = next(c for c in project.cues if c.id == epoch[0])
                cue.appearance_generation = epoch[1]
    return restore


# Studio materializes these view settings at formal save, even for a new
# project whose editor never had to persist them. Nothing else is reversible
# here: in particular the file, its conflict token and Qt clean point stay put.
_SAVE_VIEW = ('zoom', 'layout', 'playhead_ms', 'bilingual_mode', 'follow_playhead',
              'timeline_snap_enabled', 'timeline_view', 'last_selected_cue', 'scroll_ms',
              'timeline_tool', 'timeline_track_heights')


def save_view(project):
    from copy import deepcopy
    from ..projects.document_read import read_value
    return {k: deepcopy(read_value(project, 'studio_state', k))
            for k in _SAVE_VIEW if k in project.studio_state}


def bind_save_undo(page, receipt, records):
    """Only a verified save following this batch can attach a view inverse."""
    from ..projects.project_disk import check_version
    from ..projects.studio_runtime_state import DirtyDomain, state_for
    from ..projects.save_ownership import access

    project = page.project
    stack = page.undo_stack
    version = receipt.get('version')
    if (not version or receipt.get('state') != 'saved' or receipt.get('project') is not project
            or receipt.get('index') != stack.index() or not stack.isClean()
            or getattr(page, '_bunny_formal_save', None) is not receipt):
        return
    edits = [r for r in records if r and r.kind == 'stack' and r.target is stack]
    if not edits or edits[-1].index != stack.index():
        return
    base = edits[0].index - edits[0].steps
    expected = tuple(map(id, edits))
    before, saved = receipt['before_view'], receipt['saved_view']
    stamp = receipt['stamp']
    previous = receipt['before_stamp']

    def after_undo(batch):
        if (tuple(id(r) for r in batch if r and r.kind == 'stack' and r.target is stack)[:len(expected)] != expected
                or page.project is not project or stack.index() != base
                or page.undo_stack is not stack or stack.isClean()
                or getattr(page, '_bunny_formal_save', None) is not receipt
                or getattr(page, '_save_conflict', None) or project.updated_at != stamp
                or getattr(project, '_studio_disk_version', None) != version):
            return
        try:
            check_version(page.session.project_path, version)
        except OSError:
            return
        current = save_view(project)
        fields = [k for k in saved if k in current and current[k] == saved[k]
                  and (k not in before or saved[k] != before[k])]
        with state_for(project).transaction(project, action_id='bunny.undo_save_view',
                dirty=DirtyDomain.AUTOSAVE, snapshot_cues=False, studio_state_keys=fields,
                replace_state_keys=fields):
            for key in fields:
                if key in before:
                    project.studio_state[key] = before[key]
                else:
                    project.studio_state.pop(key, None)
            with access(project):
                project.updated_at = previous

    edits[0].after_undo = after_undo
