"""Explicit preview/adjustment actions for the existing clip-assistant bin."""
from __future__ import annotations
import copy

from ..media.danmaku_binding import normalized_source, analysis_media
from ..timeline.studio_edit_sequence import sequence_of
from ..timeline.studio_edit_commands import replace_candidates_command
from ..i18n import tr, bind_text


def candidate_of(page, candidate_id):
    return next((c for c in sequence_of(page.project).clip_candidates if c.id == candidate_id), None) if page.project else None


def timeline_range(project, source_path, start, end):
    """Map a whole source interval through an unbroken occurrence in V1.

    Source identity, duplicate occurrences, deleted material and clip rates are
    checked before seeking. A raw source timestamp is never a project seek.
    """
    from ..timeline.studio_edit_sequence import recording_sequence
    segments=recording_sequence(project)[1].segments
    key=normalized_source(source_path)
    for index, first in enumerate(segments):
        if normalized_source(first.source_path)!=key or not first.source_in_ms <= start < first.source_out_ms:
            continue
        left=first.timeline_in_ms+round((start-first.source_in_ms)*first.duration_ms/max(1,first.source_duration_ms))
        cursor=start
        prior=None
        for segment in segments[index:]:
            if normalized_source(segment.source_path)!=key or (prior and (
                    prior.timeline_out_ms!=segment.timeline_in_ms or prior.source_out_ms!=segment.source_in_ms)):
                break
            if not segment.source_in_ms <= cursor < segment.source_out_ms:
                break
            if end<=segment.source_out_ms:
                right=segment.timeline_in_ms+round((end-segment.source_in_ms)*segment.duration_ms/max(1,segment.source_duration_ms))
                return left,right
            cursor=segment.source_out_ms
            prior=segment
    return None


def recognize_lead(page, candidate_id):
    """Open a range sheet without changing the editor's existing In/Out marks."""
    from ..recognition.range_recognition import range_problem, recognition_window
    from ..timeline.studio_caption_timeline import locked_caption_speakers
    from .studio_range_recognition import _has_protected_captions
    candidate = candidate_of(page, candidate_id)
    if not candidate or candidate.clip_range or candidate.evidence_kinds != {'danmaku'}:
        return
    project = page.project
    points = timeline_range(project, candidate.source_path, *candidate.view_range)
    problem = '这段在当前时间轴上不完整，无法局部识别。'
    if points:
        problem = range_problem(project, points=points, running=bool(getattr(page, '_recognition_running', False)),
                                locked=locked_caption_speakers(project, page))
        if not problem and _has_protected_captions(page, project, recognition_window(project, *points)[2]):
            problem = '这一段有已确认或受保护的字幕'
    if problem:
        page.highlight_panel.status.setText(tr(problem))
        page.highlight_panel.status.show()
        return
    page._open_recognition_sheet(range_ms=points)


def source_at_playhead(page, candidate):
    from ..timeline.studio_sequence_mapper import timeline_to_source
    from ..timeline.studio_edit_sequence import recording_sequence
    mapped=timeline_to_source(recording_sequence(page.project)[1],page.timeline.playhead_ms)
    source=candidate.source_path or analysis_media(page.project).path
    if mapped is None or normalized_source(mapped.source_path)!=normalized_source(source):
        raise ValueError('播放头不在这条建议的原素材上，请先查看现场。')
    return mapped.source_ms


def apply_range(page, candidate_id, start, end, confirmed=False):
    candidate=candidate_of(page,candidate_id)
    if candidate is None:return False
    source=candidate.source_path or analysis_media(page.project).path
    assets=[a for a in page.project.media_pool if normalized_source(a.canonical_source)==normalized_source(source)]
    duration=assets[0].duration_ms if assets else candidate.source_duration_ms or analysis_media(page.project).duration_ms
    if type(start) is not int or type(end) is not int or not 0<=start<end<=duration or end-start<40:
        raise ValueError('起止必须在原素材内，且出点至少晚于入点 40 毫秒。')
    items=copy.deepcopy(sequence_of(page.project).clip_candidates)
    row=next(c for c in items if c.id==candidate_id)
    row.source_in_ms,row.source_out_ms=start,end
    row.source_path,row.source_duration_ms=source,duration
    row.range_status='manual'
    row.boundary_refs=[]
    row.user_adjusted=True
    row.user_confirmed=bool(confirmed)
    from .highlight_links import event_trace, source_ranges
    if event_trace(candidate) and (len(source_ranges(candidate))>1 or
            not start<=candidate.source_in_ms<candidate.source_out_ms<=end):
        row.reason = row.clip_reason = "人工调整过起止，只使用当前范围。原始引文供核对上下文。"
    row.validate()
    if row.to_dict()==candidate.to_dict():return False
    page.undo_stack.push(replace_candidates_command(page.project,items,'调整建议片段起止',page._sequence_changed))
    page._highlight_preview = None
    page._highlight_active_candidate = candidate_id
    page.timeline._highlight_preview_range = timeline_range(page.project,source,start,end)
    page._refresh_danmaku_status()
    page.timeline.update()
    panel = getattr(page, "highlight_panel", None)
    if hasattr(panel, "offer_taste"):
        panel.offer_taste(page.project, candidate_id, "trim", page.undo_stack, candidate)
    return True


def preview(page, candidate_id, *, play=True, context=False):
    candidate=candidate_of(page,candidate_id)
    if candidate is None:return
    if not context and hasattr(page.highlight_panel, "displayed_candidate"):
        candidate = page.highlight_panel.displayed_candidate(page.project, candidate)
        if candidate is None:
            return
    from .highlight_links import event_trace, source_ranges, verify_source
    if event_trace(candidate):
        from .highlight_evidence import source_project
        try:
            verify_source(source_project(page.project),candidate)
        except ValueError as exc:
            page.highlight_panel.show_edit_result(str(exc),ok=False)
            return
    source=candidate.source_path or analysis_media(page.project).path
    page._highlight_active_candidate = candidate_id
    bounds=(candidate.context_in_ms,candidate.context_out_ms) if context else candidate.view_range
    parts = source_ranges(candidate) if not context and play else ()
    follow = None
    if len(parts)==2:
        bounds,follow = parts
    start,end=bounds
    if start is None or end is None or end<=start:
        page.highlight_panel.show_edit_result(tr('没有可查看的有效范围。'),ok=False)
        return
    page.video.set_paused(True)
    page._sync_play_button(True)
    page._highlight_preview=None
    page._highlight_followup = None
    mapped=timeline_range(page.project,source,start,end)
    second=timeline_range(page.project,source,*follow) if follow else None
    if mapped is None or (follow and (second is None or second[0]<mapped[1])):
        # The original footage may already have been cut out. Inspect it with
        # the existing canvas in a separate, read-only source viewer.
        if follow:
            open_source_preview(page,candidate,start,end,play=play,temporary=True,follow=follow)
        else:
            open_source_preview(page,candidate,start,end,play=play)
        return
    page.timeline._highlight_preview_range=mapped
    page.timeline._highlight_key_moment=None
    if candidate.key_moment_ms is not None:
        key=timeline_range(page.project,source,candidate.key_moment_ms,candidate.key_moment_ms+1)
        if key:page.timeline._highlight_key_moment=key[0]
    page.timeline.update()
    page._highlight_seeking=True
    try:
        page._seek(mapped[0]/1000)
    finally:
        page._highlight_seeking=False
    if play:
        page._highlight_preview=(page.project.project_id,candidate_id,mapped[0],mapped[1])
        if follow:
            page._highlight_followup = (page._highlight_preview,page.project,candidate.to_dict(),second)
        page.video.set_paused(False)
        page._sync_play_button(False)
    bind_text(page.highlight_panel.edit_result,
              '先播前因，再跳到回收和反应。' if follow else
              '正在查看前后内容，待加入范围保持不变。' if context else
              '到片段终点会暂停；可用「更多操作 → 调整起止」修改范围。')
    page.highlight_panel.edit_result.show()


def tick(page, milliseconds):
    active=getattr(page,'_highlight_preview',None)
    if not active or not page.project:return
    if page.project.project_id!=active[0]:
        page._highlight_preview=None
        return
    if page.video._paused:return
    clock=getattr(page.video,'_playback_clock',None)
    if clock and clock.exact_seek_pending:return
    if milliseconds>=active[3]:
        page._highlight_preview=None
        page.video.set_paused(True)
        page._sync_play_button(True)
        follow = getattr(page,"_highlight_followup",None)
        page._highlight_followup = None
        if follow and follow[0] is active and page.project is follow[1]:
            from .highlight_links import verify_source
            from .highlight_evidence import source_project
            row = candidate_of(page,active[1])
            if row is not None and hasattr(page.highlight_panel,"displayed_candidate"):
                row = page.highlight_panel.displayed_candidate(page.project,row)
            if row is None or row.to_dict()!=follow[2]:
                return
            try:
                verify_source(source_project(page.project),row)
            except ValueError as exc:
                page.highlight_panel.show_edit_result(str(exc),ok=False)
                return
            target = timeline_range(page.project,row.source_path,*row.clip_range)
            if target!=follow[3]:
                return
            page.timeline._highlight_preview_range = target
            page.timeline.update()
            page._highlight_seeking = True
            try:
                page._seek(target[0]/1000)
            finally:
                page._highlight_seeking = False
            page._highlight_preview=(active[0],active[1],*target)
            page.video.set_paused(False)
            page._sync_play_button(False)
            return
        page._seek(active[3]/1000)


def edit_range(page,candidate_id,*,position=None):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QFormLayout,QLabel,QLineEdit,QPushButton,QHBoxLayout,QCheckBox
    from ..projects.project_range import clock_text,parse_clock
    from ..design.studio_theme import apply_secondary_surface_theme
    candidate=candidate_of(page,candidate_id)
    if candidate is None:return
    if hasattr(page.highlight_panel, "displayed_candidate"):
        candidate = page.highlight_panel.displayed_candidate(page.project, candidate)
        if candidate is None:
            return
    opened = candidate.to_dict()
    previous=getattr(page,'_highlight_range_editor',None)
    if previous:previous.close()
    dialog=QDialog(page)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setWindowTitle(tr('调整建议片段起止'))
    dialog.setObjectName('highlightRangeEditor')
    apply_secondary_surface_theme(dialog)
    dialog.resize(490,290)
    layout=QVBoxLayout(dialog)
    heading=QLabel(candidate.title)
    heading.setTextFormat(Qt.TextFormat.PlainText)
    heading.setWordWrap(True)
    layout.addWidget(heading)
    form=QFormLayout()
    fields=[QLineEdit(),QLineEdit()]
    for i,(label,field) in enumerate(zip(('入点','出点'),fields)):
        field.setObjectName('highlightRangeStart' if i==0 else 'highlightRangeEnd')
        if candidate.clip_range:field.setText(clock_text(candidate.clip_range[i]))
        field.setPlaceholderText('00:00:00.000')
        row=QHBoxLayout();row.addWidget(field)
        button=QPushButton(tr('使用播放头'))
        row.addWidget(button)
        button.clicked.connect(lambda _=False,index=i:mark(index))
        form.addRow(tr(label),row)
    layout.addLayout(form)
    hint=QLabel(tr('在时间轴定位后按 I / O，或输入原素材时间；应用后卡片、预览与待生成清单同步。'))
    hint.setWordWrap(True);layout.addWidget(hint)
    confirmed=QCheckBox(tr('我已观看并确认内容'))
    confirmed.setChecked(candidate.user_confirmed)
    layout.addWidget(confirmed)
    error=QLabel();error.setWordWrap(True);layout.addWidget(error)
    actions=QHBoxLayout()
    apply=QPushButton(tr('使用此范围'));apply.setObjectName('studioPrimary')
    cancel=QPushButton(tr('取消'));cancel.setObjectName('studioButton')
    actions.addWidget(cancel);actions.addWidget(apply);layout.addLayout(actions)
    def mark(index):
        try:
            fields[index].setText(clock_text(position() if position else source_at_playhead(page,candidate)))
            error.clear()
        except ValueError as exc:error.setText(tr(str(exc)))
    def save():
        if page.project is not project:
            dialog.close();return
        try:
            live = candidate_of(page, candidate_id)
            if live and hasattr(page.highlight_panel, "displayed_candidate"):
                live = page.highlight_panel.displayed_candidate(project, live)
            if not live or live.to_dict() != opened:
                raise ValueError("建议已改变，请关闭后重新调整。")
            apply_range(page,candidate_id,parse_clock(fields[0].text()),parse_clock(fields[1].text()),confirmed.isChecked())
        except ValueError as exc:
            error.setText(tr(str(exc)));return
        dialog.close()
    project=page.project
    dialog.mark_point=mark
    dialog.range_fields=fields
    apply.clicked.connect(save);cancel.clicked.connect(dialog.close)
    dialog.finished.connect(lambda: setattr(page,'_highlight_range_editor',None))
    page._highlight_range_editor=dialog
    dialog.show()


def open_source_preview(page,candidate,start,end,*,play,temporary=False,search_hit=None,follow=None):
    from PySide6.QtCore import Qt,QTimer
    from PySide6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,QSlider
    from .studio_video_canvas import MpvCanvas
    from ..design.studio_theme import apply_secondary_surface_theme
    from ..projects.project_range import clock_text
    existing=getattr(page,'_highlight_source_view',None)
    if existing:existing.close()
    class SourceCanvas(MpvCanvas):
        def _studio_page(self):return None
    dialog=QDialog(page)
    dialog.setWindowTitle(tr('查看原片'))
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    apply_secondary_surface_theme(dialog)
    dialog.resize(880,570)
    layout=QVBoxLayout(dialog)
    label=QLabel(tr('这部分不在当前剪辑中；查看原片不会修改工程或待加入范围。'))
    label.setWordWrap(True);layout.addWidget(label)
    canvas=SourceCanvas(dialog);layout.addWidget(canvas,1)
    dialog.canvas=canvas
    if search_hit is not None:
        dialog.search_hit = search_hit
        label.setTextFormat(Qt.PlainText)
        label.setText(f"{search_hit.recording.path}   ·   {clock_text(start)} – {clock_text(end)}")
    canvas.error.connect(label.setText)
    slider=QSlider(Qt.Orientation.Horizontal);slider.setRange(start,end);layout.addWidget(slider)
    times=QLabel();layout.addWidget(times)
    actions=QHBoxLayout();layout.addLayout(actions)
    replay=QPushButton(tr('播放 / 暂停'));actions.addWidget(replay)
    adjust=QPushButton(tr('设置起止'));actions.addWidget(adjust)
    if temporary:
        adjust.hide()
        label.setText(tr('预览选中原片段，尚未生成剪辑。'))
    close=QPushButton(tr('关闭'));actions.addWidget(close)
    # Library search can own a standalone QWidget with no active project.
    # A follow-up, by contrast, belongs to one particular loaded project.
    owner = getattr(page, "project", None)
    source = search_hit.recording.path if search_hit is not None else candidate.source_path
    from ..media.recording_identity import file_identity
    controller = None
    chained = follow is not None
    follow_source = (source or analysis_media(owner).path) if chained and owner is not None else None
    stamp = file_identity(follow_source) if chained else None

    def valid_owner():
        return (getattr(page, "_highlight_source_view", None) is dialog and dialog.isVisible()
                and (controller is None or controller is canvas.controller)
                and getattr(page, "project", None) is owner
                and (follow is None or (owner is not None and search_hit is None)))

    def valid_source():
        if not valid_owner():
            return False
        if search_hit is not None:
            from .recording_find import current
            if source != candidate.source_path or not current(search_hit.recording):
                label.setText(tr("原片已更换，请重新搜索。"))
                return False
        elif chained:
            if not stamp or file_identity(follow_source) != stamp:
                label.setText(tr("原片已更换，请重新分析。"))
                return False
            from .highlight_links import verify_source
            from .highlight_evidence import source_project
            try:
                verify_source(source_project(owner), candidate)
            except (OSError, ValueError) as exc:
                label.setText(str(exc))
                return False
        return True

    def update(seconds):
        nonlocal start,end,follow
        if controller is not None and controller is not canvas.controller:
            return
        ms=round(seconds*1000)
        slider.blockSignals(True);slider.setValue(ms);slider.blockSignals(False)
        times.setText(clock_text(ms)+' / '+clock_text(end))
        if ms>=end and not canvas._paused:
            canvas.set_paused(True)
            if follow is not None:
                if not valid_source():
                    return
                start,end = follow
                follow = None
                slider.setRange(start,end)
                canvas.seek(start/1000)
                canvas.set_paused(False)
                label.setText("正在试看回收与后续反应，未修改工程。")
                return
            if search_hit is not None and end < search_hit.recording.duration:
                # mpv position notifications can arrive a frame late. Queue the
                # accurate out-point after pause, not during clock reconciliation.
                def settle():
                    if valid_owner() and canvas._paused and slider.value() == end:
                        canvas.seek(end / 1000)
                QTimer.singleShot(0, settle)
    def toggle():
        if canvas._paused and not valid_source():
            return
        if canvas.visual_position()*1000>=end:canvas.seek(start/1000)
        canvas.set_paused(not canvas._paused)
    slider.sliderMoved.connect(lambda ms:canvas.seek(ms/1000))
    canvas.position_changed.connect(update)
    replay.clicked.connect(toggle)
    if search_hit is None:
        adjust.clicked.connect(lambda:edit_range(page,candidate.id,position=lambda:round(canvas.visual_position()*1000)))
    else:
        adjust.hide()
    close.clicked.connect(dialog.close)
    def retire():
        canvas.close_player()
        if getattr(page, "_highlight_source_view", None) is dialog:
            page._highlight_source_view = None
    dialog.finished.connect(retire)
    page._highlight_source_view=dialog
    dialog.show()
    def load():
        if not valid_source():
            return
        canvas.load(source or analysis_media(owner).path,start_seconds=start/1000)
        # This isolated read-only viewer has no project audio engine. Its mpv
        # owns sound; the paused main project keeps its existing PCM owner.
        if search_hit is not None or follow is not None:
            # On Windows load() can return before the first controller exists.
            # The canvas resets play intent on load, so only arm the current
            # search viewer after it has a media clock. Closing retires the timer.
            from time import monotonic
            deadline = monotonic() + 20
            timer = QTimer(dialog)
            replay.setEnabled(False)
            slider.setEnabled(False)
            def ready():
                nonlocal controller
                if controller is None:
                    controller = canvas.controller
                if not valid_owner():
                    timer.stop()
                    return
                if monotonic() >= deadline:
                    timer.stop()
                    label.setText('原片尚未就绪，请关闭后重新试播')
                    return
                if canvas.controller is None or canvas.startup_state_snapshot()['state'] != 'READY':
                    return
                timer.stop()
                if not valid_source():
                    return
                replay.setEnabled(True)
                slider.setEnabled(True)
                canvas.controller.post_set_audio_enabled(True)
                if play:
                    canvas.set_paused(False)
            timer.timeout.connect(ready)
            dialog.finished.connect(timer.stop)
            timer.start(35)
            ready()
        else:
            if canvas.controller:canvas.controller.post_set_audio_enabled(True)
            if play:canvas.set_paused(False)
    QTimer.singleShot(0,load)
