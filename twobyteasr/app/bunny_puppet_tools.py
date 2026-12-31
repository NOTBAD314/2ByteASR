"""兔白's puppet tools (2026-12-13, 「想要兔白在程式裡幫你做」): she sees the puppets on the timeline, brings a
character in, puts its clip over a speaker's lines, makes it speak with them and lets the user's text AI give it faces
from the subtitles, or places and clears faces herself.

They do what the card does, through the same code (``studio/puppet_import``, ``puppet_speech``, ``puppet_auto_faces``)
and the same undo steps. Nothing of ``twobyteasr.puppet`` is imported before a tool runs (tests/test_puppet_zero_burden.py);
without the core pack she is told so and the app's own prompt asks the user, never a silent download.

What takes a while (reading a file in, the speech, the AI's faces) is started here; ``report(page)`` tells how it went
once it is done, and the chat asks for it once a second (``bunny_chat.watch_tick``).
"""
from __future__ import annotations

WATCH = '_bunny_puppet_watch'       # on the page: what she started and has not told yet
EVERYBODY_WORDS = ('', '所有人', '全部', '大家', 'everybody', 'all', '*')
LAST_MS = 10 ** 12


# ---------------------------------------------------------------- what there is
def _page(window):
    from .bunny_tools import _studio
    return _studio(window)


def _off_locks(page, clip):
    """What takes a while is written when nobody looks at the locks any more (``ai_review``): it is not started on a clip
    that is seen while one lasts."""
    from ..timeline.ai_review import stretches
    from .bunny_tools import ToolError
    for row in stretches(page.project):
        if row['start_ms'] < clip.timeline_out_ms and clip.timeline_in_ms < row['end_ms']:
            raise ToolError(f'用户锁住了 {row["start_ms"] / 1000:.1f}–{row["end_ms"] / 1000:.1f} 秒的「{row["what"]}」，这个片段那时也看得到，'
                            '所以没有开始。要先由他在「AI 剪辑」窗口里解锁')


def _kept(page):
    """What is written later is hers too: the locks as they are then hold for it (one may be new, and a character that is
    read in has no place before it is there)."""
    from ..timeline.ai_review_commands import held
    return lambda: held(page.project, page.undo_stack)


def _target(page, args):
    """(track, clip) the call is about: ``clip`` by id, else the selected puppet, else the only one."""
    from ..studio.puppet_auto_faces import target
    from .bunny_tools import ToolError
    found = target(page, str(args.get('clip') or '').strip())
    if isinstance(found, str):
        raise ToolError(found + ('；先用 puppet_status 看有哪些木偶' if '好几个' in found else ''))
    return found


def _document(clip):
    from ..puppet import store
    try:
        return store.get_document(clip.effects['puppet']['doc'])
    except Exception:  # noqa: BLE001 - a missing file is said, not raised
        return None


def _record(clip):
    from ..puppet.clip_binding import binding
    return binding(clip.effects) or {}


def _speaker(project, value) -> tuple[str, str]:
    """(id, name) of a speaker named by id or name; ('', '所有人') for everybody."""
    from .bunny_tools import ToolError
    text = str(value if value is not None else '').strip()
    if text.casefold() in EVERYBODY_WORDS:
        return '', '所有人'
    for speaker in project.speakers:
        if text in (speaker.id, str(speaker.name or '')):
            return speaker.id, str(speaker.name or speaker.id)
    if any(cue.speaker_id == text for cue in project.cues):
        return text, text
    known = '、'.join(str(speaker.name or speaker.id) for speaker in project.speakers) or '没有'
    raise ToolError(f'找不到说话人「{text}」（现在有：{known}）')


def _clock(ms) -> str:
    from .bunny_tools import clock
    return clock(max(0, int(ms)))


def _to_timeline(clip, source_ms) -> int:
    from ..timeline.clip_time_mapper import clip_timing_from, source_to_project
    found = source_to_project(clip_timing_from(clip), int(source_ms))
    return clip.timeline_in_ms if found is None else int(found)


def _to_source(clip, timeline_ms) -> int:
    from ..timeline.clip_time_mapper import clip_timing_from, project_to_source
    ms = min(max(int(timeline_ms), clip.timeline_in_ms), clip.timeline_out_ms)
    found = project_to_source(clip_timing_from(clip), min(ms, clip.timeline_out_ms - 1))
    return clip.source_out_ms if ms >= clip.timeline_out_ms else int(found if found is not None else clip.source_in_ms)


def _core_state() -> str:
    try:
        from ..local_models import optional_components
        return optional_components.status('puppet-core-pack')
    except Exception:  # noqa: BLE001 - a broken registry reads as unavailable
        return 'unavailable'


def _status(window, _args):
    from ..studio.puppet_auto_faces import puppet_clips
    from .bunny_tools import _built
    state = _core_state()
    rows = ['木偶核心包：' + {'ready': '已装好', 'unavailable': '这个版本没有，木偶用不了'}.get(
        state, '还没装（用 puppet_import 时软件会问要不要下载，由小兔纸按「下载」）')]
    page = _built(window, 'studio')
    project = getattr(page, 'project', None)
    if project is None:
        return '\n'.join(rows + ['字幕工作台还没有打开工程'])
    found = puppet_clips(project)
    if not found:
        rows.append('时间轴上还没有木偶：puppet_import 导入分层角色（PSD / Spine），或者选中一张图片后 puppet_import {"from":"selected"}')
    else:
        rows.append(f'时间轴上的木偶 {len(found)} 个：')
    from ..puppet import acts as puppet_acts
    for track, clip in found:
        document, record = _document(clip), _record(clip)
        name = str((document or {}).get('name') or clip.id)
        faces = '、'.join(f'{item.get("name") or item["id"]}({item["id"]})' for item in (document or {}).get('expressions') or ())
        speech = record.get('speech')
        speaking = (_speaker_name(project, speech.get('speaker', '')) if isinstance(speech, dict) else '没有')
        listed = puppet_acts.listed(record)
        shown = '、'.join(f'{puppet_acts.title(document, act) if document else "表演"} {_clock(_to_timeline(clip, act["start_ms"]))}'
                         f'–{_clock(_to_timeline(clip, act["end_ms"]))}' for act in listed[:8])
        rows.append(f'- clip {clip.id}「{name}」在 {track.name or track.id}，{_clock(clip.timeline_in_ms)}–{_clock(clip.timeline_out_ms)}'
                    + ('（文件找不到了）' if document is None else '')
                    + f'；表情：{faces or "没有"}；跟着说话：{speaking}；表演 {len(listed)} 段' + (f'：{shown}' if shown else '')
                    + ('…' if len(listed) > 8 else ''))
    counts = {}
    for cue in project.cues:
        counts[cue.speaker_id] = counts.get(cue.speaker_id, 0) + 1
    rows.append('说话人：' + ('、'.join(f'{speaker.name or speaker.id}（{counts.get(speaker.id, 0)} 句）'
                                      for speaker in project.speakers) or '没有'))
    return '\n'.join(rows)


def _speaker_name(project, speaker_id) -> str:
    if not speaker_id:
        return '所有人'
    return next((str(item.name or item.id) for item in project.speakers if item.id == speaker_id), speaker_id)


# ---------------------------------------------------------------- bringing one in
def _import(window, args):
    from ..studio import puppet_entry
    from .bunny_tools import ToolError
    page = _page(window)
    if getattr(page, puppet_entry.RUNNING, False):
        raise ToolError('上一个木偶还没做好，等它做完')
    state = _core_state()
    if state == 'unavailable':
        raise ToolError('这个版本没有木偶核心包，木偶用不了')
    if str(args.get('from') or '') == 'selected':
        track, clip = page._selected_video_clip()
        if clip is None:
            raise ToolError('先选中时间轴上的一张图片')
        if 'puppet' in (clip.effects or {}):
            raise ToolError('选中的已经是木偶了')
        found = puppet_entry.located(page.project, clip.id)
        why = puppet_entry.refusal(page.project, found[0], found[2]) if found else '找不到这个片段'
        if why:
            raise ToolError(str(why))
        _off_locks(page, clip)
        puppet_entry.open_entry(page, clip.id)
        if state != 'ready':
            return '木偶核心包还没装，软件在问小兔纸要不要下载；装好以后再叫兔白做一次'
        _watch(page, {'kind': 'make', 'clip': clip.id})
        return f'开始把「{puppet_entry.picture_name(found[2])}」做成木偶，做好了兔白会说（Ctrl+Z 可以撤销）'
    path = str(args.get('path') or '').strip().strip('"')
    if not path:
        puppet_entry.open_import(page)
        return ('软件在问小兔纸要不要下载木偶核心包' if state != 'ready'
                else '打开了「导入分层角色」，等小兔纸挑好文件；导入后再叫兔白接着做')
    from pathlib import Path
    from . import bunny_files
    file, _ = bunny_files.resolve(path)
    if not file.is_file():
        raise ToolError(f'找不到这个文件：{path}')
    if file.suffix.casefold() not in ('.psd', '.psb', '.json', '.skel', '.bytes', '.txt'):
        raise ToolError('木偶能导入 PSD / PSB 分层图和 Spine 角色；单张图片先放上时间轴，选中后用 {"from":"selected"}')
    if state != 'ready':
        puppet_entry.open_import(page)       # asks for the pack; the file is asked for again once it is there
        return '木偶核心包还没装，软件在问小兔纸要不要下载；装好以后再叫兔白导入一次'
    from ..studio import puppet_import
    if not puppet_import.import_file(page, file, done=lambda clip_id: _watch(page, {'kind': 'made', 'clip': clip_id}),
                                     write=_kept(page)):
        raise ToolError('上一个木偶还没做好，等它做完')
    return f'开始导入「{file.name}」，放在播放头的位置，好了兔白会说（Ctrl+Z 可以撤销）'


# ---------------------------------------------------------------- its time
def _fit(window, args):
    from ..timeline.studio_clip_edit import clip_edit_command
    from ..timeline.studio_media_pool import primary_video_track_id
    from .bunny_tools import ToolError, _pushed, parse_time
    page = _page(window)
    track, clip = _target(page, args)
    project = page.project
    if track.id == primary_video_track_id(project):
        raise ToolError('主画面轨道上的木偶不会动，先把它移到上层轨道')
    if args.get('speaker') not in (None, ''):
        from ..puppet.speech_motion import _cues
        speaker, name = _speaker(project, args.get('speaker'))
        said = _cues(project, speaker, 0, LAST_MS)
        if not said:
            raise ToolError(f'{name}还没有字幕')
        start, end = min(cue.start_ms for cue in said), max(cue.end_ms for cue in said)
        what = f'盖住{name}的 {len(said)} 句字幕'
    else:
        start, end = parse_time(args.get('start')), parse_time(args.get('end'))
        what = f'{_clock(start)}–{_clock(end)}'
    if end - start < 200:
        raise ToolError('结束要在开始之后')
    if clip.timeline_in_ms == start and clip.timeline_out_ms == end:
        return f'木偶片段已经是 {_clock(start)}–{_clock(end)}，不用改'
    before = page.undo_stack.index()
    from ..studio.rehearsal import one_step
    try:
        with one_step(page.undo_stack, project, '木偶片段对准' if '盖住' in what else '木偶片段改时间') as step:
            if clip.timeline_in_ms != start:
                step.push(clip_edit_command(step.project, track.id, 'move', clip_id=clip.id, start=start, page=page))
            moved = next(item for lane in step.project.video_tracks if lane.id == track.id
                         for item in lane.clips if item.id == clip.id)
            if moved.timeline_out_ms != end:
                step.push(clip_edit_command(step.project, track.id, 'trim', clip_id=clip.id, start=start, end=end, page=page))
    except (ValueError, StopIteration) as error:
        raise ToolError(f'没改成：{error}') from None
    return (f'木偶片段改成 {_clock(start)}–{_clock(end)}（{what}）；跟着说话和排表情要再做一次才会盖到新的时间（Ctrl+Z 可以撤销）',
            _pushed(page, before, '改木偶片段'))


# ---------------------------------------------------------------- speech
def _say_into(session, said):
    from ..i18n import tr
    session.say = lambda message, **values: said.append(tr(message).format(**values) if values else str(tr(message)))


def _speech(window, args):
    from ..studio import puppet_session, puppet_speech
    from .bunny_tools import ToolError, _pushed
    page = _page(window)
    track, clip = _target(page, args)
    page._video_clip_selected(track.id, clip.id)
    session = puppet_session.of(page)
    session.refresh()
    if session.clip() is None or session.clip().id != clip.id:
        raise ToolError('选不中这个木偶片段')
    if puppet_speech.busy(page):
        raise ToolError('上一次的说话动作还在生成，等它做完')
    said = []
    _say_into(session, said)
    try:
        if args.get('off'):
            before = page.undo_stack.index()
            if puppet_speech.spoken(session) is None:
                return '这个木偶本来就没跟着说话'
            puppet_speech.wipe(session)
            return '清掉了木偶的说话动作（Ctrl+Z 可以撤销）', _pushed(page, before, '清掉说话动作')
        _off_locks(page, clip)
        speaker, name = _speaker(page.project, args.get('speaker', puppet_speech.chosen(session)[0]))
        settings = dict(puppet_speech.chosen(session)[1])
        if args.get('strength') not in (None, ''):
            try:
                settings['strength'] = min(max(float(args['strength']), .1), 1.)
            except (TypeError, ValueError):
                raise ToolError('strength 填 0.1 到 1 之间的数') from None
        if not puppet_speech.generate(session, speaker, settings, _kept(page)):
            raise ToolError('、'.join(said) or '没开始生成')
    finally:
        del session.say
    _watch(page, {'kind': 'speech', 'clip': clip.id, 'speaker': speaker, 'name': name, 'index': page.undo_stack.index()})
    return f'开始让木偶跟着{name}的字幕说话，几秒就好，好了兔白会说（Ctrl+Z 可以撤销）'


# ---------------------------------------------------------------- faces
def _auto_faces(window, args):
    from ..studio import puppet_auto_faces
    from .bunny_tools import ToolError
    page = _page(window)
    track, clip = _target(page, args)
    _off_locks(page, clip)
    speaker = None if args.get('speaker') in (None,) else _speaker(page.project, args.get('speaker'))[0]
    why = puppet_auto_faces.start(page, clip_id=clip.id, speaker=speaker,
                                  done=lambda result: _watch(page, {'kind': 'faces', 'result': result}), write=_kept(page))
    if why:
        raise ToolError(why)
    return '开始让文字 AI 读字幕挑表情（用小兔纸的 Key，按服务商计费），排好了兔白会说；已经有表演的地方不会动（Ctrl+Z 可以撤销）'


def _expression(document, value) -> str:
    from .bunny_tools import ToolError
    text = str(value or '').strip()
    for item in document.get('expressions') or ():
        if text in (item['id'], str(item.get('name') or '')):
            return item['id']
    known = '、'.join(str(item.get('name') or item['id']) for item in document.get('expressions') or ()) or '没有'
    raise ToolError(f'这个木偶没有「{text}」这个表情（有：{known}）')


def _face(window, args):
    from ..puppet import acts
    from ..studio.puppet_commands import set_puppet_command
    from .bunny_tools import ToolError, _pushed, parse_time
    page = _page(window)
    track, clip = _target(page, args)
    document = _document(clip)
    if document is None:
        raise ToolError('这个木偶的文件找不到了，或者坏了')
    expression = _expression(document, args.get('expression'))
    start = parse_time(args.get('start'))
    end = parse_time(args.get('end')) if args.get('end') not in (None, '') else start + acts.FACE_MS
    if not clip.timeline_in_ms <= start < clip.timeline_out_ms:
        raise ToolError(f'木偶片段在 {_clock(clip.timeline_in_ms)}–{_clock(clip.timeline_out_ms)}，开始时间要在里面')
    first, last = _to_source(clip, start), _to_source(clip, max(end, start + acts.LEAST_MS))
    record = _record(clip)
    if any(act['start_ms'] < last and act['end_ms'] > first for act in acts.listed(record)):
        raise ToolError('这段时间里已经有一段表演，先用 puppet_clear_faces 清掉，或者换个时间')
    try:
        strength = min(max(float(args.get('strength', 1.)), .1), 1.)
    except (TypeError, ValueError):
        raise ToolError('strength 填 0.1 到 1 之间的数') from None
    made, name = acts.placed(record, first, last, expression=expression)
    made = acts.timed(made, name, first, last, first, last)
    made = acts.strengthened(made, name, strength)
    act = acts.act_of(made, name)
    before = page.undo_stack.index()
    try:
        page.undo_stack.push(set_puppet_command(page.project, track.id, clip.id, made, '兔白放表情'))
    except ValueError as error:
        raise ToolError(str(error)) from None
    title = acts.title(document, act)
    return (f'放了一段「{title}」：{_clock(_to_timeline(clip, act["start_ms"]))}–{_clock(_to_timeline(clip, act["end_ms"]))}'
            '（Ctrl+Z 可以撤销）', _pushed(page, before, '放表情'))


def _clear_faces(window, args):
    from ..puppet import acts
    from ..studio.puppet_commands import set_puppet_command
    from .bunny_tools import ToolError, _pushed, parse_time
    page = _page(window)
    track, clip = _target(page, args)
    record = _record(clip)
    low = _to_source(clip, parse_time(args['start'])) if args.get('start') not in (None, '') else -1
    high = _to_source(clip, parse_time(args['end'])) if args.get('end') not in (None, '') else LAST_MS
    gone = [act for act in acts.listed(record) if act['start_ms'] < high and act['end_ms'] > low]
    if not gone:
        return '这段时间里没有表演，不用清'
    made = record
    for act in gone:
        made = acts.removed(made, act['id'])
    before = page.undo_stack.index()
    try:
        page.undo_stack.push(set_puppet_command(page.project, track.id, clip.id, made, '兔白清掉表演'))
    except ValueError as error:
        raise ToolError(str(error)) from None
    return f'清掉了 {len(gone)} 段表演（Ctrl+Z 可以撤销）', _pushed(page, before, '清掉表演')


# ---------------------------------------------------------------- telling how it went
def _watch(page, item) -> None:
    page.__dict__.setdefault(WATCH, []).append(item)


def report(page) -> list[str] | None:
    """Lines for the chat about what she started and is done now; None while something still runs, [] for nothing."""
    from ..studio import puppet_entry
    waiting = getattr(page, WATCH, None)
    if not waiting:
        return []
    lines, left = [], []
    for item in waiting:
        told = _told(page, item, puppet_entry)
        if told is None:
            left.append(item)
        else:
            lines += told
    page.__dict__[WATCH] = left
    return lines or (None if left else [])


def _told(page, item, puppet_entry):
    kind = item['kind']
    if kind == 'faces':
        result = item['result']
        return [result['message']] + (['想换掉哪一段就说，兔白可以清掉或换一张脸。'] if result.get('placed') else [])
    if kind in ('made', 'make'):
        if kind == 'make' and getattr(page, puppet_entry.RUNNING, False):
            return None
        project = getattr(page, 'project', None)
        clip = next((clip for track in getattr(project, 'video_tracks', ()) or () for clip in track.clips
                     if clip.id == item['clip']), None)
        if clip is None or 'puppet' not in (clip.effects or {}):
            if not item['clip']:
                from ..studio.puppet_commands import LOCKED
                return ['角色没有放上去。' + LOCKED]
            return ['木偶没做成，工作台的提示里写了原因。'] if kind == 'make' else []
        document = _document(clip) or {}
        faces = '、'.join(str(face.get('name') or face['id']) for face in document.get('expressions') or ())
        return [f'木偶「{document.get("name") or clip.id}」放好了：{_clock(clip.timeline_in_ms)}–{_clock(clip.timeline_out_ms)}'
                + (f'，表情有{faces}' if faces else '') + '。',
                '要它跟着谁说话、配上表情，跟兔白说一声就好。']
    if kind == 'speech':
        from ..studio import puppet_speech
        if puppet_speech.busy(page):
            return None
        project = getattr(page, 'project', None)
        clip = next((clip for track in getattr(project, 'video_tracks', ()) or () for clip in track.clips
                     if clip.id == item['clip']), None)
        speech = _record(clip).get('speech') if clip is not None else None
        if isinstance(speech, dict) and speech.get('speaker') == item['speaker'] and page.undo_stack.index() > item['index']:
            return [f'木偶跟着{item["name"]}说话好了，嘴和头会跟着字幕动。']
        return ['说话动作没做成，工作台底下的提示写了原因。']
    return []


def tools():
    from .bunny_tools import Tool
    return (
        Tool('puppet_status', '{}', '看时间轴上的木偶：每个木偶的 clip、时间、有哪些表情、跟着谁说话、已有的表演，'
             '还有核心包装没装、各说话人有几句字幕；做木偶的事之前先看这个', _status),
        Tool('puppet_import', '{"path": "D:/角色.psd"}', '【修改】导入分层角色（PSD / PSB / Spine）放到播放头；'
             'path 空着就打开「导入分层角色」让小兔纸挑；{"from":"selected"} 把选中的图片做成木偶。'
             '没装核心包时软件会问小兔纸要不要下载', _import, edit=True),
        Tool('puppet_fit', '{"clip": "", "speaker": "小美"}', '【修改】把木偶片段移过去、拉长到盖住某个说话人的全部字幕；'
             '也可以填 {"start": "0:05", "end": "0:30"}。clip 空着是选中的或唯一的木偶。一步可撤销', _fit, edit=True),
        Tool('puppet_follow_speech', '{"clip": "", "speaker": "小美", "strength": 0.6}',
             '【修改】让木偶跟着某个说话人的字幕张嘴、点头（speaker 填名字，空着是所有人）；{"off": true} 清掉。'
             '只盖到木偶片段的时间，先 puppet_fit。几秒后兔白会说好了', _speech, edit=True),
        Tool('puppet_auto_faces', '{"clip": "", "speaker": "小美"}', '【花 Key】【修改】照字幕排表情：用小兔纸的文字 AI '
             '读木偶片段底下的字幕，给有情绪的句子配表情，排进「表演」那一行；已经有表演的地方不动；做完兔白会说',
             _auto_faces, edit=True, paid=True),
        Tool('puppet_face', '{"clip": "", "expression": "开心", "start": "0:03.2", "end": "0:04.5", "strength": 0.8}',
             '【修改】在木偶片段里放一段表情（表情填名字或 id，end 空着是 2 秒），时间不能和已有的表演重叠', _face, edit=True),
        Tool('puppet_clear_faces', '{"clip": "", "start": "", "end": ""}', '【修改】清掉木偶在这段时间里的表演（时间空着是全部）',
             _clear_faces, edit=True),
    )


__all__ = ['WATCH', 'report', 'tools']
