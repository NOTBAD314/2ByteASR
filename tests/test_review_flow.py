from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QInputMethodEvent, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest
from tests.test_proofread_controls import review

from tests.test_quality_review import (Page, ui, project, evidence_row, QCIssue,
                                       QCSeverity, QCCategory, QCEvidence, QCResult)


def manuscript(size=8, count=6):
    lines = ['名称错了'] * count + [f'普通句子{i}' for i in range(count, size)]
    p = project(lines, rows={i: evidence_row(i*4, lines[i], firered='名称对了')
                             for i in range(count)})
    qc = {}
    for i, cue in enumerate(p.cues):
        p.generation_metadata.setdefault('translations', {})[cue.id] = f'Line {i}'
        if i < count:
            qc[cue.id] = (QCIssue('model_disagreement', QCSeverity.WARNING, QCCategory.ASR,
                                  cue.id, '模型分歧', '埋错',
                                  (QCEvidence('FireRed', '名称对了', 'firered'),)),)
    p._qc_result = QCResult(qc)
    return p


@pytest.fixture
def queue():
    app = QApplication.instance() or QApplication([])
    page = Page(manuscript())
    page._redo_interactive = page.undo_stack.redo
    dialog = ui.QualityReview(page)
    dialog.open()
    dialog.rows.setFocus()
    app.processEvents()
    yield dialog
    dialog.reject()
    page.close()
    app.processEvents()


def chord(d, code):
    QTest.keyClick(d.focusWidget(), code, Qt.ControlModifier)
    QApplication.processEvents()


@pytest.mark.parametrize('code', [Qt.Key_K, Qt.Key_Return])
def test_middle(queue, code):
    d = queue
    QTest.keyClick(d.rows, Qt.Key_Down)
    here, after = d.data[1:3]
    assert d.current() == here and d.available
    chord(d, code)
    assert d.current()['id'] == after['id']
    chord(d, Qt.Key_Z)
    assert d.current()['id'] == here['id']
    chord(d, Qt.Key_Y)
    assert d.current()['id'] == after['id']


def test_preedit(queue):
    d = queue
    QApplication.sendEvent(d.rows, QInputMethodEvent('ming', []))
    chord(d, Qt.Key_Return)
    assert not d.page.undo_stack.count()
    QApplication.sendEvent(d.rows, QInputMethodEvent('', []))
    chord(d, Qt.Key_Return)
    assert d.page.undo_stack.index() == 1


def test_repeat_and_focus(queue):
    d = queue
    d.notes.setFocus()
    QApplication.sendEvent(d.notes, QKeyEvent(QEvent.KeyPress, Qt.Key_Return,
                                              Qt.ControlModifier, '', True, 2))
    assert not d.page.undo_stack.count()
    d.options.setFocus()
    chord(d, Qt.Key_K)
    assert len(d.skipped) == 1 and not d.page.undo_stack.count()


def test_focus_after_composition(queue):
    d = queue
    QApplication.sendEvent(d.rows, QInputMethodEvent('ming', []))
    chord(d, Qt.Key_K)
    assert not d.history
    d.notes.setFocus()
    chord(d, Qt.Key_K)
    assert len(d.skipped) == 1 and not d.page.undo_stack.count()


def test_empty_and_wrap(queue):
    d = queue
    QTest.keyClick(d.rows, Qt.Key_End)
    last = d.current()['id']
    chord(d, Qt.Key_K)
    assert d.current() == d.data[0]
    for _ in range(len(d.data)-1):
        chord(d, Qt.Key_K)
    assert not d.current() and not d.options.count() and not d.buttons[3].isEnabled()
    chord(d, Qt.Key_Return)
    assert not d.page.undo_stack.count()
    chord(d, Qt.Key_Z)
    assert d.current() and d.current()['id'] != last


def test_filter_cleared(review):
    from twobyteasr.glossary.quality_review import ProofreadHost
    w, p = review
    host = ProofreadHost(w, p, w._live_project()[1])
    d = ui.QualityReview(host, proof=True)
    d.open()
    visible = w.list.visible
    try:
        d.rows.setCurrentRow(next(i for i, x in enumerate(d.data) if host.choices(x)[0]))
        before = [c.text for c in p.cues]
        w.list.visible = []
        d.adopt()
        assert not d.current() and not d.options.count()
        assert [c.text for c in p.cues] == before
    finally:
        w.list.visible = visible
        d.reject()


@pytest.mark.parametrize('field', ['manual_caption_text', 'locked_cue_ids', 'review_confirmations'])
def test_late_protection(queue, field):
    d = queue
    cue = d.page.project.cues[0]
    d.page.project.studio_state[field] = {'c0': ''} if field == 'manual_caption_text' else (
        ['c0'] if field == 'locked_cue_ids' else {'c0': True})
    chord(d, Qt.Key_Return)
    assert cue.text == '名称错了' and not d.page.undo_stack.count()


def test_interrupted(queue, monkeypatch):
    calls = []

    def fail(*args, **kwargs):
        calls.append(args)
        raise OSError('interrupted')

    monkeypatch.setattr(queue.page, '_commit_target_text_patch', fail)
    chord(queue, Qt.Key_Return)
    assert len(calls) == 1 and not queue.history and not queue.page.undo_stack.count()
    assert queue.current()['cue_id'] == 'c0' and '中断' in queue.message.text()
