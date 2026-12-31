"""Instance actions and navigation for the existing nested Studio window."""
from __future__ import annotations

from copy import deepcopy

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton

from ..i18n import tr
from ..timeline import nested_instances as actions
from ..timeline import nested_sequences as nests
from ..timeline.clip_time_mapper import project_to_source
from ..timeline.studio_selection import ClipSelection


def add_actions(page, menu, track_id, clip_id):
    def change(kind):
        try:
            _, _, sid = actions.host(page.project, track_id, clip_id)
            if kind != 'reuse' and sid in getattr(page, '_nested_editors', {}):
                raise ValueError('请先完成正在编辑的子序列再修改此实例')
            at = int(page.timeline.playhead_ms)
            if kind == 'reuse':
                command, item = actions.reuse(page.project, sid, at)
                rows = [item]
            elif kind == 'unique':
                command, item = actions.unique(page.project, track_id, clip_id)
                rows = [item]
            else:
                reason = actions.caption_lock_reason(page.project, {clip_id}, page=page)
                if reason:
                    raise ValueError(reason)
                command, rows = actions.expand(page.project, track_id, clip_id)
            page.undo_stack.push(command)
            if hasattr(page, '_ensure_timeline_lane_space'):
                page._ensure_timeline_lane_space()
            page._video_clip_selected(*rows[0])
            page.timeline._publish_clip_selection(ClipSelection({cid for _, cid in rows}))
            page._sync_video_compositor(at)
            page.save_state.setText({'reuse': '已复用画面 · 修改会同步到共用实例，原声和字幕仍在父序列',
                                     'unique': '已独立此实例 · 双击编辑，不影响其他实例',
                                     'expand': '已展开此实例 · 父序列上的声音和字幕保留'}[kind])
        except (KeyError, ValueError, OSError, RuntimeError) as exc:
            page.save_state.setText(str(exc))
            notice = getattr(page, 'nested_notice', None)
            if notice is not None:
                notice(str(exc))

    for name, key, tip in (
        ('在播放头复用此序列', 'reuse', '复用完整子画面，声音和字幕保留在父序列'),
        ('仅此实例独立', 'unique', '复制子序列及下级定义，原媒体文件不复制'),
        ('展开此嵌套实例', 'expand', '按此实例的入出点展开到原位置，其他实例不变'),
    ):
        reason = actions.caption_lock_reason(page.project, {clip_id}, page=page) if key == 'expand' else ''
        action = menu.addAction(tr(name) if not reason else f'{tr(name)}（{tr(reason)}）')
        action.setEnabled(not reason)
        action.setToolTip(tr(reason or tip))
        action.triggered.connect(lambda _checked=False, op=key: change(op))


def remember(page, clip):
    point = int(page.timeline.playhead_ms)
    selected = deepcopy(page.timeline.clip_selection())
    active = page.timeline.selected_video_clip_id
    if not selected.count:
        selected.video_ids.add(clip.id)
        active = clip.id
    if getattr(page.video, 'controller', None) is not None:
        page.video.set_paused(True)
    inside = project_to_source(clip, min(clip.timeline_out_ms - 1, max(clip.timeline_in_ms, point)))
    return point, selected, active, inside if inside is not None else clip.source_in_ms


def breadcrumb(window, page, bar, name):
    above = getattr(page, 'nested_trail', '') or tr('主序列')
    bar.setSpacing(12)
    window.trail = QPushButton()
    window.trail.setObjectName('nestedTrail')
    visible = window.trail.fontMetrics().elidedText(above, Qt.ElideLeft, 260)
    window.trail.setText(visible.replace('&', '&&'))
    window.trail.setFlat(True)
    window.trail.setToolTip(above + '\n' + tr('完成编辑并返回父序列的原播放位置'))
    window.trail.clicked.connect(window.close)
    bar.addWidget(window.trail)
    here = QLabel()
    here.setTextFormat(Qt.PlainText)
    here.setText('›  ' + here.fontMetrics().elidedText(str(name), Qt.ElideMiddle, 230))
    here.setToolTip(str(name))
    bar.addWidget(here)
    rows, parents = actions.impact(page.project, window.sequence_id)
    window.impact = QLabel(impact_text(rows, parents))
    window.impact.setTextFormat(Qt.PlainText)
    window.impact.setWordWrap(True)
    bar.addWidget(window.impact, 1)
    return above + '  ›  ' + str(name)


def impact_text(rows, parents):
    uses = f'共用 · {len(rows)} 处' if parents or len(rows) > 1 else '仅此处'
    if parents:
        uses += f'，{len(parents)} 个上层序列'
    return uses + '  |  仅编辑画面，原声、配乐与字幕留在父序列。加长后父片保留原入出点。'


def confirm_shared(window):
    project = window.main.project
    sid = window.sequence_id
    rows, parents = actions.impact(project, sid, nests.changed_inside(window.page.project, sid))
    if len(rows) <= 1 and not parents:
        return True
    where = '\n'.join(f'{lane.name} · {c.timeline_in_ms}–{c.timeline_out_ms} ms' for lane, c in rows[:12])
    more = f'\n另有 {len(rows) - 12} 处' if len(rows) > 12 else ''
    affected = f'{len(rows)} 处实例' + (f'和 {len(parents)} 个上层序列' if parents else '')
    text = (f'修改会影响 {affected}。\n{where}{more}\n'
            '子片加长时保留原裁剪，缩短时超出的尾部会缩短。只想改一处，请先在父序列选择「仅此实例独立」。\n'
            '现在更新共用画面吗？')
    return QMessageBox.question(window, tr('更新共用嵌套'), text, QMessageBox.Yes | QMessageBox.Cancel,
                                QMessageBox.Cancel) == QMessageBox.Yes


def restore(window):
    page = window.main
    state = getattr(window, '_return_state', None)
    if (not state or page.project is not window._parent_project or getattr(page, '_close_requested', False)
            or page.session.generation != window._parent_generation):
        return
    point, picked, active, _ = state
    video = {c.id: t.id for t in page.project.video_tracks for c in t.clips}
    picked.video_ids.intersection_update(video)
    picked.audio_ids.intersection_update(c.id for t in page.project.audio_tracks for c in t.clips)
    if picked.cue_ids:
        picked.cue_ids.intersection_update(c.id for c in page.project.cues if c.id in picked.cue_ids)
    page._seek(point / 1000, preserve_subtitle_target=True)
    if active in picked.video_ids:
        page._video_clip_selected(video[active], active)
    page.timeline._publish_clip_selection(picked)
    page.timeline.setFocus()
