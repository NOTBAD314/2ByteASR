from PySide6.QtWidgets import QApplication
from twobyteasr.studio import nested_sequence_ui as ui
from twobyteasr.timeline import nested_sequences as nests, studio_transitions
from .test_nested_sequence_ui import boxes, await_gui


def test_transition_only_survives_close_and_undo(boxes):
    page, red, green = boxes
    info = ui.nest_selection(page, {red,green})
    window = ui.open_nested_sequence(page, info['track_id'], info['clip_id'])
    try:
        await_gui(lambda:window.ready,seconds=10)
        inner = window.page.project
        track = next(t for t in inner.video_tracks if any(c.id==red for c in t.clips))
        edge = studio_transitions.set_transition(inner, 'video', track.id, right_clip_id=red,edge='in',duration_ms=280)
        before = page.undo_stack.count()
        assert window.close()
        saved = lambda: nests.record_of(page.project,info['sequence_id'])[nests.TRANSITIONS]
        assert saved() == [edge] and page.undo_stack.count()==before+1
        page.undo_stack.undo()
        assert saved()==[]
    finally:
        if not window.finished:
            window.close()
        QApplication.processEvents()
