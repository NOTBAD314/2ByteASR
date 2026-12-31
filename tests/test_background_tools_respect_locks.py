"""What comes back after a track was locked is not written into it, and the rest is (QA F81, 2026-12-26)."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QObject, Signal

from tests import translation_layers as walk
from twobyteasr.subtitle_rules import subtitle_translation as translations

LINES = {f'c{n}': f'this is line number {n}' for n in range(8)}         # c0 c2 c4 c6 belong to S00


@pytest.fixture
def page(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project
    from twobyteasr.projects.studio_project_controller import save_project
    path = walk.film(tmp_path, LINES)
    project = load_project(path)
    for cue in project.cues:                                            # each line ends where the next of the same speaker begins
        cue.end_ms = cue.start_ms + 2400
    for key in ('c0', 'c1'):
        translations.set_manual(project, key, 'a long translated line of ' + key)
    save_project(project, path)
    with walk.opened(path, monkeypatch) as page:
        yield page


def lock(page, *tracks):
    page.timeline.locked_speakers = set(tracks)


@pytest.mark.parametrize('when', ['before', 'while the request is out'])
def test_lively_marks_leave_a_locked_track_alone_and_mark_the_rest(page, monkeypatch, when):
    from twobyteasr.studio import lively_marks
    said, sent = [], []
    monkeypatch.setattr('twobyteasr.design.studio_theme.studio_message_box', lambda parent, icon, title, text, *a, **k: said.append(text))
    monkeypatch.setattr('twobyteasr.providers.llm_config.text_ai_key_missing', lambda *a, **k: False)

    def answer(rows, **_):
        sent.extend(key for key, _text in rows)
        if when != 'before':
            lock(page, 'S00')
        return lively_marks.LivelyResult({key: [dict(start=0, end=4, text=text[:4], kind='bold', color='#FFD54A')] for key, text in rows})
    monkeypatch.setattr(lively_marks, 'request_lively_marks', answer)
    monkeypatch.setattr(lively_marks, 'with_marks', lambda cue, marks: dict(cue.appearance_override, textMarks=marks))
    if when == 'before':
        lock(page, 'S00')
    index = page.undo_stack.index()
    lively_marks.run_lively_marks(page, scope='all')
    assert walk.pump(10, lambda: bool(said))
    marked = {cue.id for cue in page.project.cues if cue.appearance_override.get('textMarks')}
    assert marked == {'c1', 'c3', 'c5', 'c7'}, said
    assert '4' in said[-1] and page.undo_stack.index() == index + 1
    if when == 'before':
        assert set(sent) == marked, 'what nobody may change is not paid for'


def test_cuts_of_a_locked_track_stay_where_they_are(page, monkeypatch):
    from twobyteasr.studio import studio_cut_refine
    changes = [SimpleNamespace(left_id='c0', right_id='c2', old_ms=2400, new_ms=2300), SimpleNamespace(left_id='c1', right_id='c3', old_ms=3600, new_ms=3500)]
    monkeypatch.setattr(studio_cut_refine, 'measure', lambda *a, **k: changes)
    lock(page, 'S00')
    before = {cue.id: (cue.start_ms, cue.end_ms) for cue in page.project.cues}
    studio_cut_refine.start_snap_cuts(page)
    assert walk.pump(10, lambda: page._cut_refine_signals is None)
    after = {cue.id: (cue.start_ms, cue.end_ms) for cue in page.project.cues}
    assert {key for key in after if after[key] != before[key]} == {'c1', 'c3'}, page.save_state.text()


def test_line_breaks_are_not_written_into_locked_translations(page, monkeypatch):
    from twobyteasr.studio import studio_sentence_refine_ui, translation_sentence_refine
    monkeypatch.setattr('twobyteasr.providers.llm_config.text_ai_key_missing', lambda *a, **k: False)
    monkeypatch.setattr('twobyteasr.subtitle_rules.sentence_refine_ranges.build_range_replacement',
                        lambda unit, action, working, used: [SimpleNamespace(id=unit.cue.id, text='a long\ntranslated line')])

    class Worker(QObject):
        progress, finished_ok, failed, finished = Signal(object), Signal(object), Signal(str), Signal()

        def __init__(self, cues, working, settings):
            super().__init__()
            self.cues = cues

        def start(self):
            lock(page, 'translation')
            units = [SimpleNamespace(cue=cue, originals=[cue]) for cue in self.cues]
            self.finished_ok.emit(SimpleNamespace(ranges=units, results={u.cue.id: dict(range_id=u.cue.id, cue_ids=[u.cue.id]) for u in units},
                                                  actions=[SimpleNamespace(cue_id=u.cue.id, action='wrap') for u in units]))
            self.finished.emit()

        def requestInterruption(self): pass
        def isRunning(self): return False
        def wait(self, *_): return True
    monkeypatch.setattr(studio_sentence_refine_ui, 'SentenceRefineWorker', Worker)
    translation_sentence_refine.start(page, whole_project=True)
    walk.pump(.3)
    assert page.project.generation_metadata['translations']['c0'] == 'a long translated line of c0'
