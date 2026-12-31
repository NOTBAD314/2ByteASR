"""Background-music lyrics recognized as subtitles go to a hidden speaker (2026-11-22).

User (1 h 洛克王国 stream): the recognizer wrote the songs playing behind the
streamer into the subtitles (今晚可将你未来交给我么, 最美的相遇, 像雨滴 渗入我,
feel it in my body …), and they had to be deleted by hand.

After the final caption text is fixed, the grouping model reads the captions
with their start times and lists the lines sung by a song rather than spoken.
It reads twice, the second time with batches shifted by half, and a line is
lyrics when both readings say so, or when one does and it sits next to a line
both chose. Paid run on that job: 38 lines chosen by both readings, all of
them song lyrics; a few lyric lines were missed, no speech was taken.

Nothing is deleted. The new project puts those captions on their own speaker
「背景歌词」, hidden: the editor still shows them, preview and every export leave
them out, and showing the speaker again brings them back.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from ..providers import ai_journal

PROMPT_VERSION = 'background-lyrics-v1'
SPEAKER_ID = 'BACKGROUND_LYRICS'
SPEAKER_NAME = '背景歌词'
METADATA_KEY = 'background_lyrics'
BATCH = 80
NEIGHBOUR_SECONDS = 8.

SYSTEM = (
    "下面是一段直播视频的字幕，每行带开始秒数。直播时常放背景音乐，语音识别会把歌曲的歌词也写成字幕。"
    "找出哪些行是背景音乐里的歌词：是歌手在唱，不是主播或连麦的人在说话。"
    "歌词的特点：书面、抒情或押韵的句子，和前后的对话、游戏内容无关，常常几行连在一起，也可能是外语。"
    "主播说话、念游戏里的技能或角色名、读弹幕、跟着哼一两个字都不算歌词。不确定就不要选。"
    '只输出JSON对象{"lyrics":[行号,...]}，没有就给空数组；无Markdown或解释。')
SCHEMA = {'type': 'object', 'properties': {'lyrics': {'type': 'array', 'items': {'type': 'integer'}}},
          'required': ['lyrics']}


def _ask(provider, snapshot, rows, cancel_check):
    body = dict(prompt_version=PROMPT_VERSION, lines=[dict(id=i, t=round(start, 1), text=text)
                                                      for i, start, text in rows])
    messages = [dict(role='system', content=SYSTEM),
                dict(role='user', content=json.dumps(body, ensure_ascii=False, separators=(',', ':')))]
    with ai_journal.keeping('background_lyrics', stage='grouped'):
        response = provider.complete(messages, stage='grouped', operation_kind='group', batch_index='lyrics',
                                     max_tokens=2048, temperature=0., timeout=snapshot.timeout_policy.total,
                                     _timeout_policy=snapshot.timeout_policy, cancel_check=cancel_check,
                                     enable_thinking=False, thinking_protocol=snapshot.thinking_protocol,
                                     response_format={'type': 'json_object'}, json_schema=SCHEMA,
                                     structured_retry_system_prompt=None, structured_retry_max_tokens=())
        from ..providers.response_json import final_content, loads
        raw = final_content(str(response or ''))
        if raw.startswith('```'):
            raw = '\n'.join(raw.splitlines()[1:-1])
        ids = {i for i, _s, _t in rows}
        answer = loads(raw)
        selected = answer.get('lyrics') if isinstance(answer, dict) else None
        if (not isinstance(selected, list) or any(type(x) is not int or x not in ids for x in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError('背景分类回执的字幕编号无效')
        return set(selected)


def classify(lines, snapshot, *, provider, cancel_check=lambda: False, failed_batches=None):
    """Indices of lyric lines among ``lines`` = [(start_seconds, text)]; None when a request failed."""
    rows = [(i, float(start), str(text).strip()) for i, (start, text) in enumerate(lines)]
    if not rows:
        return set()

    def reading(offset):
        starts = range(-offset, len(rows), BATCH)
        chunks = [rows[max(0, s):s+BATCH] for s in starts if rows[max(0, s):s+BATCH]]
        from .run_context import ContextExecutor
        from .service import CancelledError
        def ask(chunk):
            for attempt in range(2):
                if cancel_check():
                    raise CancelledError('歌词检测已取消')
                try:
                    return _ask(provider,snapshot,chunk,cancel_check), set()
                except CancelledError:
                    raise
                except Exception:
                    if attempt:
                        return set(), {r[0] for r in chunk}
        unavailable = set()
        with ContextExecutor(max_workers=min(8, len(chunks))) as pool:
            found = set()
            for got, failed in pool.map(ask, chunks):
                unavailable.update(failed)
                if failed and failed_batches is not None:
                    failed_batches.append([min(failed),max(failed)])
                found |= got
        return found,unavailable

    (first,failed1), (second,failed2) = reading(0), reading(BATCH // 2)
    both = first & second
    single = (first | second) - both - failed1 - failed2
    chosen = set(both)
    for i in single:
        if any(j in both and abs(rows[j][1]-rows[i][1]) <= NEIGHBOUR_SECONDS for j in (i-1, i+1)):
            chosen.add(i)
    return chosen


def mark_background_lyrics(cues, runtime_context, legacy):
    """Classify the delivered cues; the result goes into the new project's metadata."""
    from .service import CancelledError

    snapshot = getattr(runtime_context, 'provider_snapshot', None)
    language = str(getattr(runtime_context, 'task_language', '') or '')
    switches = (getattr(runtime_context, 'asr_settings_snapshot', None) or {}).get('switches') or {}
    if (snapshot is None or not cues or language.split('-')[0] != 'zh'
            or not switches.get('use_ai_grouping', False) or switches.get('background_lyrics') is False
            or str(getattr(runtime_context, 'recognition_purpose', 'final') or 'final') == 'analysis'):
        return None
    from ..providers.ai_providers import provider_for_stage
    from ..providers.llm_adapter import post_chat_completion
    try:
        provider = provider_for_stage(snapshot.execution_settings(), 'group', sender=post_chat_completion)
        token = getattr(runtime_context, 'cancellation_token', None)
        chosen = classify([(c.start, c.text) for c in cues], snapshot, provider=provider,
                          cancel_check=lambda: bool(getattr(token, 'is_cancelled', False)))
    except CancelledError:
        raise
    except Exception as exc:  # captions stay where they are
        legacy.record_run_event('background_lyrics_failed', error=str(exc)[:200])
        return None
    lines = [dict(start_ms=round(float(cues[i].start)*1000), end_ms=round(float(cues[i].end)*1000),
                  text=str(cues[i].text)) for i in sorted(chosen)]
    metadata = dict(version=PROMPT_VERSION, speaker_id=SPEAKER_ID, lines=lines)
    legacy.record_run_event('background_lyrics', prompt_version=PROMPT_VERSION, cues=len(cues), lyrics=len(lines))
    if lines:
        legacy.add_review_item(lines[0]['start_ms']/1000, '背景歌词已隐藏',
                               f'{len(lines)} 行判断为背景音乐歌词，放在隐藏的「{SPEAKER_NAME}」说话人里；'
                               '工作台的说话人管理里显示它就会回到字幕。',
                               priority=1, severity='info')
    return metadata


def is_lyrics_speaker(sid):
    """The reserved lyric lane can be namespaced by a range or audio track."""
    import re
    return bool(re.search(r'(?:^|-)BACKGROUND_LYRICS(?:~\d+)?$', str(sid)))


def apply_to_project(project):
    """Move the classified captions of a new project to the hidden lyrics speaker."""
    metadata = (project.generation_metadata or {}).get(METADATA_KEY) or {}
    wanted = {(row.get('start_ms'), row.get('end_ms'), row.get('text')) for row in metadata.get('lines', ())}
    if not wanted:
        return 0
    from ..projects.studio_project import StudioSpeaker
    moved = 0
    for cue in project.cues:
        if (cue.start_ms, cue.end_ms, cue.text) in wanted and cue.speaker_id != SPEAKER_ID:
            cue.speaker_id = SPEAKER_ID
            moved += 1
    if moved and SPEAKER_ID not in {s.id for s in project.speakers}:
        style = project.speakers[0].style_id if project.speakers else 'default'
        project.speakers.append(StudioSpeaker(SPEAKER_ID, name=SPEAKER_NAME, style_id=style, hidden=True))
    metadata['moved_cues'] = moved
    return moved


def pending_request(context):
    switches = (getattr(context,'asr_settings_snapshot',None) or {}).get('switches') or {}
    return bool(not (getattr(context,"recognition_snapshot",None) or {}).get("range_ms")
                and getattr(context,"provider_snapshot",None) is not None and switches.get('use_ai_grouping')
                and switches.get('background_lyrics') is not False and str(getattr(context,'task_language','')).split('-')[0]=='zh'
                and getattr(context,'recognition_purpose','final')!='analysis')


def schedule(path, project_id, request, records, snapshot, token):
    """Only publish an annotation file. Never overwrite a possibly open document."""
    import threading
    from pathlib import Path
    from ..storage.atomic_files import write_text_atomic
    from ..providers.ai_providers import provider_for_stage
    from ..providers.llm_adapter import post_chat_completion
    from .service import CancelledError
    from .run_context import get_runtime_context,local_runtime_context
    from dataclasses import replace
    parent = get_runtime_context()
    context = replace(parent,review_items=[],primary_ready_callback=None,task_journal=None,
                      aligner_sessions={},long_pipeline=None,input_session=None)
    def work():
        try:
            with local_runtime_context(context):
                provider = provider_for_stage(snapshot.execution_settings(),'group',sender=post_chat_completion)
                failed = []
                chosen = classify([(r['start_ms']/1000,r['text']) for r in records],snapshot,provider=provider,
                    cancel_check=lambda: bool(token and token.is_cancelled),failed_batches=failed)
                receipt = dict(status='partial' if failed else 'completed',failed_batches=failed,
                               lines=[records[i] for i in sorted(chosen)])
        except CancelledError:
            return
        except Exception as exc:
            receipt = dict(status='failed',error_type=type(exc).__name__,lines=[])
        if token and token.is_cancelled:
            return
        destination = Path(path).parent / ('background_lyrics.'+request+'.json')
        write_text_atomic(destination,json.dumps(dict(receipt,request=request,project_id=project_id),ensure_ascii=False))
    threading.Thread(target=work,name='background-lyrics',daemon=True).start()


def published(project,path):
    """Return only the receipt for this exact project and recognition request."""
    import re
    from pathlib import Path
    from ..projects.document_read import read_value
    mark = read_value(project,'generation_metadata',METADATA_KEY) or {}
    request = mark.get('request','')
    if mark.get('status')!='pending' or not re.fullmatch('[a-f0-9]{32}',request) or _taken_back(project):
        return None
    side = Path(path).parent / ('background_lyrics.'+request+'.json')
    try:
        receipt = json.loads(side.read_bytes())
    except (OSError,ValueError):
        return None
    return receipt if isinstance(receipt,dict) and receipt.get('project_id')==project.project_id and receipt.get('request')==request else None


STEP = '歌词分到单独的轨'


def _taken_back(project):
    """Whether the history has this step, done or undone. Undone, the note says pending again: the user had a look at it."""
    from ..projects.document_read import read_value
    from ..projects.edit_journal import KEY
    graph = read_value(project,'studio_state',KEY) or {}
    from ..i18n import tr
    return any(node.get('label') in (STEP,tr('歌词分到单独的轨')) for node in (graph.get('nodes') or {}).values())


def _to_move(project, cues, receipt):
    """``(rank, line)`` of the captions the classifier may still move."""
    from ..timeline.caption_locks import locked_ids
    proposed = {r['id']:r for r in receipt.get('lines',())}
    locked = locked_ids(project)
    found = []
    for n,c in enumerate(cues):
        r = proposed.get(str(c.id))
        if not r or any(getattr(c,k)!=r.get(k) for k in ('text','start_ms','end_ms','speaker_id')):
            continue
        if c.id in locked or c.speaker_id==SPEAKER_ID or c.transform.get('manual_timing'):
            continue
        found.append((n,r))
    return found


def adopt_as_step(page, project, receipt):
    """The late answer on an open project: one step of its history, decided by the writer. How many captions moved.

    An answer without any lyrics changes nothing the user sees. The next opening notes it, before there is a writer."""
    from PySide6.QtGui import QUndoCommand
    from ..i18n import tr
    from ..projects.document_read import read_cues, read_value
    if (SPEAKER_ID in (read_value(project,'studio_state','locked_speakers') or ())
            or not _to_move(project,read_cues(project),receipt)):
        return 0

    class Lyrics(QUndoCommand):
        moved = 0

        def __init__(self):
            super().__init__(tr('歌词分到单独的轨'))
            self.project = project

        def redo(self):
            self.moved = adopt(self.project,receipt)

        def on_screen(self):
            return lambda _undone: page._speaker_structure_changed()
    command = Lyrics()
    page.undo_stack.push(command)
    return command.moved


def adopt(project, receipt):
    """A later manual change of text, clock, lock or speaker wins."""
    from dataclasses import replace
    from ..projects.studio_project import StudioSpeaker
    speakers = {s.id:s for s in project.speakers}
    locked = project.studio_state.get('locked_speakers',())
    initial = project.generation_metadata.get(METADATA_KEY) or {}
    # A late classifier cannot resurrect a track the user deleted or move
    # text onto a locked track. A newly submitted job has no such history.
    if SPEAKER_ID in locked or (initial.get("local_policy") and initial.get("moved_cues")
                                and SPEAKER_ID not in speakers):
        project.generation_metadata[METADATA_KEY] = dict(initial, status="skipped",
                                                        reason="target_deleted_or_locked")
        return 0
    moved = []
    cues = list(project.cues)
    for n,r in _to_move(project,cues,receipt):
        cues[n] = replace(cues[n],speaker_id=SPEAKER_ID)
        moved.append(r)
    if moved:
        project.cues = cues
        if SPEAKER_ID not in speakers:
            project.speakers = [*project.speakers,StudioSpeaker(SPEAKER_ID,name=SPEAKER_NAME,hidden=True)]
    # The late text classifier must retain the reversible local acoustic
    # receipt. Exclude anything the user has edited or restored meanwhile.
    hidden = {(c.start_ms, c.end_ms, c.text) for c in cues if c.speaker_id == SPEAKER_ID}
    local = [r for r in initial.get('lines', ()) if initial.get('local_policy')
             and r.get('origin') and (r['start_ms'], r['end_ms'], r['text']) in hidden]
    project.generation_metadata[METADATA_KEY] = dict(initial, **receipt)
    project.generation_metadata[METADATA_KEY].update(
        lines=local + moved, moved_cues=len(local) + len(moved), speaker_id=SPEAKER_ID)
    return len(moved)
