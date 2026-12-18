"""Local inspector history must replay the same records as full capture."""
import copy

from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import edit_journal_capture as scoped
from twobyteasr.studio.history_drawer_ui import HistoryStack, _capture, _changes, _diff, journal
from twobyteasr.timeline.studio_commands import SetCuesPresentationCommand


def test_style_fields_match_full_diff_across_merge_and_branch():
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    p = page.project = SubtitleProject(StudioMedia('clip.mp4', duration_ms=6000),
        cues=[StudioCue(str(i), i*500, i*500+300, 'text') for i in range(10)])
    p.validate()
    stack = HistoryStack(page)

    def change(size):
        styles = copy.deepcopy(p.styles)
        styles[0].font_size = size
        return SetCuesPresentationCommand(p, ['5', '7'], style_id=p.cues[5].style_id,
            effect_id=p.cues[5].effect_id, styles=styles, text='字号',
            appearance_override={'font_size': size}, transform_overrides={'7': {'position_x': 200}})

    command = change(61)
    spec = scoped.scope(command)
    assert spec[0] == {'5', '7'}
    before, narrow = _capture(p), scoped.capture(p, spec)
    stack.push(command)
    delta = scoped.delta(narrow, scoped.capture(p, spec, narrow), _changes)
    assert sorted(delta, key=repr) == sorted(_diff(before, _capture(p)), key=repr)
    stack.push(change(65))
    first = journal(p)['head']
    assert stack.count() == 1
    assert stack.checkout("root")
    stack.push(change(72))
    second = journal(p)['head']
    assert stack.checkout(first) and p.styles[0].font_size == 65
    assert stack.checkout(second) and p.styles[0].font_size == 72
    assert p.cues[7].appearance_override['font_size'] == 72
    assert not p.cues[3].appearance_override
    page.close()


def test_style_scope_preserves_history_with_native_undo_and_restore_generation():
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    p = page.project = SubtitleProject(StudioMedia('clip.mp4', duration_ms=4000),
        cues=[StudioCue("a", 50, 350, 'sample')])
    p.validate()
    stack = HistoryStack(page)
    def change(size):
        return SetCuesPresentationCommand(p, ['a'], style_id=p.cues[0].style_id,
            effect_id=p.cues[0].effect_id, text='字号', restore_generation=True,
            appearance_override={'font_size': size})
    stack.push(change(63))
    first = journal(p)['head']
    stack.undo()
    stack.push(change(77))
    assert stack.checkout(first)
    assert p.cues[0].appearance_override['font_size'] == 63
    page.close()
