"""Bridge event thumbnails to the original source and to the Studio cover editor."""
from __future__ import annotations

from .story_chapters import frame_windows


def within_chapter(windows, row):
    """Limit sampling, retaining the original part for exact back projection."""
    from fractions import Fraction
    from math import ceil
    selection = []
    for win in windows:
        a,b = max(win["at"],row["start_ms"]),min(win["finish"],row["end_ms"])
        if a>=b:
            continue
        scale = Fraction(win["end"]-win["start"],win["finish"]-win["at"])
        start = win["start"]+ceil((a-win["at"])*scale)
        end = win["start"]+(b-win["at"])*scale
        if start<end:
            selection.append(dict(win,sample_range=(start,end),title=row["title"]))
    return selection


def open_recommendations(dialog):
    from ..studio.background_job import BackgroundJob
    from ..cover.cover_frame_picker import FramePicker, event_document, event_frames, media_stamp
    from ..timeline.studio_edit_sequence import sequence_of
    from ..media.danmaku_binding import normalized_source

    page = dialog.panel.page
    project = dialog.owner
    if not project or not sequence_of(project).is_identity():
        raise ValueError("请先回到对应的原录播，再定位来源画面")
    path = dialog.book.project(dialog.key).media.path
    if normalized_source(project.media.path)!=normalized_source(path):
        raise ValueError("当前录播已变化，请重新打开")
    windows = frame_windows(dialog.book,dialog.key)
    if dialog.cover_chapter.isChecked():
        windows = within_chapter(windows,dialog.rows[dialog.current])
    key = dialog.key
    project_id = project.project_id
    snapshot = dialog.snapshot
    source = media_stamp(path)
    dialog.cover.setEnabled(False)
    dialog.note.setText("正在事件附近选帧，可关闭取消。仅分析本地画面，未启用表情模型。")

    def check():
        dialog._check()
        if (dialog.snapshot!=snapshot or not sequence_of(project).is_identity()
                or normalized_source(project.media.path)!=normalized_source(path) or media_stamp(path)!=source):
            raise ValueError("录播或片单已变化，已丢弃旧画面")

    def reset(message):
        dialog.job = None
        dialog.cover.setEnabled(True)
        dialog.note.setText(message)

    def display(kind, document):
        if kind=="cancelled":
            return
        if kind!="done":
            reset("无法按原始时间戳读取画面，未修改封面")
            return
        try:
            check()
            if page.cover_controller.busy:
                raise ValueError("封面编辑器正在处理其他画面，请稍后再试")
            page.cover_controller.show_editor(document)
            dialog.accept()
        except (ValueError,RuntimeError,OSError) as exc:
            reset(str(exc))

    def picked(kind, options):
        if kind=="cancelled":
            return
        if kind!="done":
            reset("无法解码本地视频，未修改封面")
            return
        if not options:
            reset("没有足够清晰且不重复的画面，请从原片手选。无表情模型，仅分析画面。")
            return
        try:
            check()
        except (ValueError,RuntimeError,OSError) as exc:
            reset(str(exc))
            return
        dialog.job = None
        dialog.picker = picker = FramePicker(path,options,dialog)
        dialog.note.setText(f"本片找到 {len(options)} 张不同画面。选择后跳回原片，确认才交给封面编辑器。")
        last = [None]

        def locate(*_):
            try:
                check()
                frame = picker.current
                if last[0] != frame.pts:
                    page.video.set_paused(True)
                    page._sync_play_button(True)
                    page._seek(frame.source_ms/1000)
                    last[0] = frame.pts
                return True
            except (ValueError,RuntimeError,OSError) as exc:
                reset(str(exc))
                return False

        def accept():
            if not locate():
                return
            frame = picker.current
            dialog.note.setText(f"正在读取原始 PTS {frame.pts} 的画面…")
            def decode(cancelled, report):
                return event_document(path,frame,project_id=project_id,film_id=key)
            dialog.job = BackgroundJob(dialog,decode,display,name="story-full-frame")
        picker.strip.currentRowChanged.connect(locate)
        picker.strip.itemClicked.connect(locate)
        picker.accepted.connect(accept)
        picker.rejected.connect(lambda:reset("已取消，没有替换封面。"))
        picker.open()

    def sample(cancelled, report):
        return event_frames(path,windows,cancelled=cancelled)
    dialog.job = BackgroundJob(dialog,sample,picked,name="story-cover-frames")
