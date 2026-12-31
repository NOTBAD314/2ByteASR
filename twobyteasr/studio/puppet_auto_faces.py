"""「照字幕排表情」: the user's text AI picks a face for the lines under a puppet clip; they become acts in one undo step.

``start(page, clip_id=..., speaker=..., ui=..., done=...)`` checks what it can on the GUI thread and says why not (a
translated sentence; '' when it started). The subtitles are read there (``face_lines.lines``); the requests run on a
thread that holds nothing of the page; a timer fetches the answer and writes the acts into the clip's record as it is
then (``face_lines.placed``: lines that have an act already are left alone). The clip moved, trimmed or given another
puppet meanwhile, or another project opened: nothing is written. ``done(result)`` gets a dict: placed, skipped, left
(lines not sent because there were too many), lines, error (''), and message (a translated summary).

With ``ui`` a busy window with 「取消」 shows the progress and a notice tells the result; without it (兔白's tool) only
``done`` hears of it. ``FacesButton`` is the card's button.
"""
from __future__ import annotations

import logging
import queue
import threading
from contextlib import nullcontext

from PySide6.QtCore import QTimer

from ..i18n import tr
from ..playback.puppet_layer import KEY, has_puppet
from ..timeline.ai_review import Locked
from ..timeline.studio_media_pool import primary_video_track_id
from .puppet_stage_widgets import GlyphButton

_log = logging.getLogger(__name__)
_RUNNING = '_puppet_auto_faces'
LABEL = '照字幕排表情'
ABOUT = '照字幕排表情：用你设好的文字 AI 读片段底下的字幕，给有情绪的句子配表情；已经有表演的地方不动'


def busy(page) -> bool:
    return bool(getattr(page, _RUNNING, False))


def puppet_clips(project) -> list:
    """(track, clip) of every clip with a puppet, the topmost track's last."""
    return [(track, clip) for track in getattr(project, 'video_tracks', ()) or () for clip in track.clips
            if has_puppet(clip.effects)]


def target(page, clip_id: str = ''):
    """(track, clip) the run is for: the clip named, else the selected one when it has a puppet, else the only puppet
    clip there is; or a translated reason."""
    project = getattr(page, 'project', None)
    if project is None:
        return tr('先打开一个工程')
    found = puppet_clips(project)
    if clip_id:
        hit = next(((track, clip) for track, clip in found if clip.id == clip_id), None)
        return hit or tr('找不到这个木偶片段：{clip}', clip=clip_id)
    _track, selected = page._selected_video_clip() if hasattr(page, '_selected_video_clip') else (None, None)
    hit = next(((track, clip) for track, clip in found if selected is not None and clip.id == selected.id), None)
    if hit is not None:
        return hit
    if len(found) == 1:
        return found[0]
    return tr('时间轴上还没有木偶') if not found else tr('有好几个木偶，先选中要排表情的那一个')


def _speaker_id(project, value) -> str | None:
    text = str(value or '').strip()
    if not text:
        return ''
    for speaker in getattr(project, 'speakers', ()) or ():
        if text in (speaker.id, str(speaker.name or '')):
            return speaker.id
    return text if any(cue.speaker_id == text for cue in project.cues) else None


def _timing(clip) -> tuple:
    return clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms


def start(page, *, clip_id: str = '', speaker: str | None = None, ui: bool = False, done=None, provider=None,
          write=nullcontext) -> str:
    """Begin a run; '' when it started, else why not (translated). ``speaker`` None: whom the clip's speech follows.
    ``write``: as for ``puppet_import.import_file``."""
    from ..puppet import face_lines, store
    if busy(page):
        return tr('上一次的表情还没排完')
    found = target(page, clip_id)
    if isinstance(found, str):
        return found
    track, clip = found
    project = page.project
    if track.id == primary_video_track_id(project) and 'nestedEditor' not in (project.studio_state or {}):
        return tr('主画面轨道上的木偶不会动，先把它移到上层轨道')
    from ..timeline.studio_clip_edit import video_track_locked
    if video_track_locked(project, track):
        return tr('轨道已锁定，请先解锁')
    record = clip.effects[KEY]
    try:
        document = store.get_document(record['doc'])
    except Exception:  # noqa: BLE001 - a missing or broken file is said, not raised
        return tr('这个木偶的文件找不到了，或者坏了')
    offered = face_lines.faces(document)
    if not offered:
        return tr('这个木偶没有表情可以排')
    if speaker is None:
        speech = record.get('speech') if isinstance(record, dict) else None
        speaker = speech.get('speaker', '') if isinstance(speech, dict) else ''
    who = _speaker_id(project, speaker)
    if who is None:
        known = '、'.join(str(item.name or item.id) for item in project.speakers) or tr('没有说话人')
        return tr('找不到说话人「{name}」（现在有：{known}）', name=speaker, known=known)
    lines = face_lines.lines(project, clip, who)
    if not lines:
        return tr('这个木偶片段底下没有字幕。先识别语音或写好字幕，或者把片段拉长到有字幕的地方。')
    if provider is None:
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        from ..providers.llm_config import text_ai_key_missing
        settings = GLOBAL_PROVIDER_REGISTRY.settings()
        if text_ai_key_missing(settings, 'polish'):
            return tr('还没有设置文字 AI。先在设置的「AI 服务」里填好，再来排表情。')
        from ..providers.ai_providers import provider_for_stage
        try:
            provider = provider_for_stage(settings, 'polish')
        except Exception as error:  # noqa: BLE001 - shown to the user
            return tr('文字 AI 用不了：{error}', error=str(error) or type(error).__name__)
    groups, left = face_lines.batches(lines)
    names = {item.id: str(item.name or item.id) for item in project.speakers}
    name = names.get(who, who) if who else str(document.get('name') or '')
    cancel, mailbox = threading.Event(), queue.Queue()
    setattr(page, _RUNNING, True)
    dialog = None
    if ui:
        from PySide6.QtCore import Qt
        from ..app.busy_dialog import BusyDialog
        dialog = BusyDialog(tr('AI 正在读 {count} 句字幕，挑表情…', count=len(lines)), tr('取消'), 0, len(groups), page)
        dialog.setWindowTitle(tr(LABEL))
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.setMinimumDuration(0)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.canceled.connect(lambda: cancel.set())  # not the bound method: the thread lets go last

    def work():
        picks, error = [], ''
        try:
            from ..providers.ai_providers import _extract_json_object
            for number, batch in enumerate(groups):
                if cancel.is_set():
                    error = '已取消'
                    break
                asked = face_lines.messages(batch, offered, name)
                raw = provider.complete(asked, max_tokens=2000, temperature=.4, timeout=(10, 90), enable_thinking=False,
                                        response_format={'type': 'json_object'}, stage='studio_puppet_faces',
                                        structured_retry_system_prompt=asked[0]['content'], json_schema=face_lines.SCHEMA,
                                        cancel_check=cancel.is_set)
                answer = _extract_json_object(raw) if isinstance(raw, str) else raw
                picks += face_lines.picked(answer, batch, offered)
                mailbox.put(('progress', number + 1))
        except Exception as exc:  # noqa: BLE001 - told to the user, never raised into Qt
            error = str(exc) or type(exc).__name__
        mailbox.put(('done', (picks, error)))

    timer = QTimer(page)
    timer.setInterval(120)
    seen = project, track.id, clip.id, record['doc'], _timing(clip)

    def finish(picks, error):
        timer.stop()
        timer.deleteLater()
        setattr(page, _RUNNING, False)
        if dialog is not None:
            dialog.close()
        result = dict(placed=0, skipped=0, left=left, lines=len(lines), error='', message='')
        if error == '已取消':
            result.update(error=tr('已取消'), message=tr('已取消，没有改动'))
        elif error and not picks:
            from ..media.link_download import redact
            result.update(error=redact(error), message=tr('AI 没有回答：{error}', error=redact(error)))
        else:
            result.update(_write(page, seen, picks, lines, write))
            if error:
                from ..media.link_download import redact
                result['error'] = redact(error)
                result['message'] += ' ' + tr('后面几批没问成：{error}', error=redact(error))
        if left and not result['error']:
            result['message'] += ' ' + tr('字幕太多，只排了前 {count} 句。', count=len(lines) - left)
        if ui:
            from .puppet_entry import notice
            notice(page, tr(LABEL), result['message'])
        if done is not None:
            done(result)

    def poll():
        while True:
            try:
                kind, value = mailbox.get_nowait()
            except queue.Empty:
                return
            if kind == 'progress' and dialog is not None:
                dialog.setValue(value)
            elif kind == 'done':
                finish(*value)
                return

    timer.timeout.connect(poll)
    timer.start()
    threading.Thread(target=work, daemon=True, name='puppet-auto-faces').start()
    if dialog is not None:
        dialog.show()
    return ''


def _write(page, seen, picks, lines, write=nullcontext) -> dict:
    """The picks as acts on the clip as it is now: one undo step. A dict with placed, skipped and message."""
    from ..puppet import face_lines
    from .puppet_commands import LOCKED, set_puppet_command
    project, track_id, clip_id, doc, timing = seen
    if page.project is not project:
        return dict(message=tr('工程换了，表情没有写进去'), error=tr('工程换了'))
    track = next((item for item in project.video_tracks if item.id == track_id), None)
    clip = next((item for item in (track.clips if track else ()) if item.id == clip_id), None)
    record = clip.effects.get(KEY) if clip is not None else None
    if clip is None or not isinstance(record, dict) or record.get('doc') != doc or _timing(clip) != timing:
        return dict(message=tr('木偶片段在这期间动过了，表情没有写进去，再排一次就好'), error=tr('片段动过了'))
    if not picks:
        return dict(message=tr('AI 觉得这段字幕没有需要配表情的句子'))
    changed, placed, skipped = face_lines.placed(record, picks, lines, clip.source_in_ms, clip.source_out_ms)
    if placed:
        try:
            with write():
                page.undo_stack.push(set_puppet_command(project, track_id, clip_id, changed, tr(LABEL)))
        except Locked:
            return dict(message=tr(LOCKED), error=tr(LOCKED))
        sync = getattr(page, '_sync_video_compositor', None)
        if sync is not None:
            sync(int(page.timeline.playhead_ms))
    words = tr('排了 {count} 段表情，在时间轴的「表演」那一行，可以一步撤销。', count=placed) if placed else \
        tr('这些句子都已经有表演了，没有改动')
    if skipped and placed:
        words += ' ' + tr('{count} 句已经有表演，没有动。', count=skipped)
    return dict(placed=placed, skipped=skipped, message=words)


class FacesButton(GlyphButton):
    """The card's 「照字幕排表情」: a mask in the line of 「跟着说话」 (a line of its own would make the card taller than the
    drawer), shown while the puppet has faces."""

    def __init__(self, session):
        super().__init__('fa5s.theater-masks', ABOUT, size=13, across=26)
        self.session = session
        self.setObjectName('video_puppet_auto_faces')
        self.clicked.connect(self._pressed)

    def refresh(self):
        document = self.session.document()
        self.setVisible(bool(document and document.get('expressions')))
        self.setEnabled(not busy(self.session.page))

    def _pressed(self):
        page, clip = self.session.page, self.session.clip()
        if clip is None:
            return
        why = start(page, clip_id=clip.id, ui=True, done=lambda _result: self.refresh())
        if why:
            from .puppet_entry import notice
            notice(page, tr(LABEL), why)
        self.refresh()
