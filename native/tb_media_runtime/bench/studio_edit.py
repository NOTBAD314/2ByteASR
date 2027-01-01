"""Diagnostic-only paused edit/undo. Run after the timed Studio trial."""
from __future__ import annotations

import hashlib
import json
import time


def verify(page, out, pump, capture, status):
    import numpy as np
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest

    ctl = page.video.controller
    cue_id = "cue-0"
    original = page._cue_lookup[cue_id].text
    translated = page.project.generation_metadata["translations"][cue_id]
    replacement = "W15 REVIEW 2027"
    index_before = page.undo_stack.index()
    records = {}
    edit = dict(measurement="Diagnostic 4K BGRA readbacks after the timed run",
                original=original, replacement=replacement, translation=translated, records=records)

    def flush():
        (out/"edit.json").write_text(json.dumps(edit, indent=1, ensure_ascii=False, default=str), encoding="utf8")

    def ready():
        state = ctl.state
        return (ctl.backend == "tb_media_runtime" and not state["playing"] and state["ready"]
                and not state["error"] and state["presented_window"]
                and state["presented_revision"] == state["plan_epoch"]
                and state["epoch"] == state["presented_epoch"])

    def record(key, expected_text, prior_revision=None):
        t = time.perf_counter()
        if not pump(8, lambda: ready() and page._cue_lookup[cue_id].text == expected_text
                    and (prior_revision is None or ctl.state["presented_revision"] > prior_revision)):
            records[key] = dict(status=status(page), text=page._cue_lookup[cue_id].text,
                                error="No matching presented revision")
            flush()
            raise RuntimeError(f"No updated caption frame after {key}")
        updated_ms = (time.perf_counter()-t)*1000
        # Clicking the list can move the playhead to the start of the cue.
        # Wait for genuine revision adoption first, then compare at the same
        # local phase if the editor navigated during the command.
        moved = ctl.state["presented_frame"] != 78
        if moved:
            page._seek(1.3)
            if not pump(6, lambda: ready() and ctl.state["presented_frame"] == 78):
                raise RuntimeError("Could not seek to the fixed 1.3 s reference")
        pump(.15)
        s = status(page)
        w,h,frame = ctl.engine.grab_frame(video_only=False)
        cw,ch,clean = ctl.engine.grab_frame(video_only=True)
        if (w,h) != (3840,2160) or (cw,ch) != (w,h):
            raise RuntimeError(f"Unexpected diagnostic size {(w,h,cw,ch)}")
        if not QImage(frame,w,h,4*w,QImage.Format_RGB32).save(str(out/f"edit-{key}.png")):
            raise RuntimeError("Diagnostic image not saved")
        capture(f"studio-{key}.png")
        observed = s["state"]
        stamp,requested,pts,actual,ms,follow = s["timeline"]
        lost,batch = ctl.engine.drain_traces()
        current = [tr for tr in batch if tr["stamp"]["revision"] == observed["presented_revision"]
                   and tr["stamp"]["generation"] == observed["epoch"] and tr["stamp"]["frame"] == 78]
        records[key] = dict(status=s, trace=current[-1] if current else None,
                            revision=observed["presented_revision"], navigation=moved,
                            wait_after_command_ms=updated_ms,
                            frame_sha256=hashlib.sha256(frame).hexdigest(),
                            video_sha256=hashlib.sha256(clean).hexdigest(),
                            active_text=page._cue_lookup[cue_id].text,
                            undo_index=page.undo_stack.index())
        flush()
        if not (ready() and not lost and current and current[-1]["caption_drawn"]
                and not current[-1]["video_uploads"] and ctl.owns_captions and not ctl.caption_uploads
                and not s["legacy_text"] and not s["caption_slots"]
                and observed["presented_frame"] == actual == 78 and ms == 1300
                and stamp[2] == observed["presented_revision"] and stamp[3] == observed["epoch"]
                and stamp[4] == observed["presented"] and pts == observed["pts_us"] and not follow
                and page.project.generation_metadata["translations"][cue_id] == translated):
            raise RuntimeError(f"Caption ownership or W9 revision mismatch during {key}")
        return np.frombuffer(frame,np.uint8).reshape(h,w,4)

    page.select_cue(cue_id)
    page._seek(1.3)
    if not pump(8, lambda: ready() and ctl.state["presented_frame"] == 78):
        raise RuntimeError("Could not load edit baseline")
    baseline = record("before",original)
    index = page.cue_model.index(page.cue_model.row_for_cue_id(cue_id),3)
    page.cue_table.scrollTo(index)
    pump(.08)
    point = page.cue_table.visualRect(index).center()
    QTest.mouseClick(page.cue_table.viewport(), Qt.LeftButton, pos=point)
    QTest.mouseDClick(page.cue_table.viewport(), Qt.LeftButton, pos=point)
    if not pump(2, lambda: getattr(getattr(page,"_list_inline_editor",None),"is_open",False)):
        raise RuntimeError("Real list double-click did not open editor")
    editor = page._list_inline_editor
    field = editor.fields["original"]
    if editor.cue_id != cue_id or not field.isVisible() or field.toPlainText() != original:
        raise RuntimeError("Editor bound to the wrong original cue")
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, replacement)
    if field.toPlainText() != replacement:
        raise RuntimeError("Qt text entry failed")
    QTest.keyClick(field, Qt.Key_Return)
    if not pump(3, lambda: not editor.is_open and page.undo_stack.index()==index_before+1):
        raise RuntimeError("Enter did not commit one document command")
    changed = record("changed",replacement,records["before"]["revision"])
    page.undo_stack.undo()
    restored = record("undo",original,records["changed"]["revision"])
    edit["checks"] = dict(
        fixed_video=len({r["video_sha256"] for r in records.values()})==1,
        text_visible=all(r["video_sha256"]!=r["frame_sha256"] for r in records.values()),
        pixels_change_in_subtitles=bool(np.any(baseline[1500:]!=changed[1500:])),
        pixels_stable_above_subtitles=bool(np.array_equal(baseline[:1400],changed[:1400])),
        undo_exact=bool(np.array_equal(restored,baseline)) and page.undo_stack.index()==index_before)
    edit["changed_bytes"] = int(np.count_nonzero(changed != baseline))
    edit["undo_different_bytes"] = int(np.count_nonzero(restored != baseline))
    flush()
    if not all(edit["checks"].values()):
        raise RuntimeError(f"Edit pixels or undo failed: {edit['checks']}")
    return edit["checks"]
