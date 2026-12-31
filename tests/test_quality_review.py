"""Offline evidence and Qt operation replay for the shared quality dialog."""
from types import SimpleNamespace as NS

from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoCommand, QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget

from tests.test_proofread_controls import review
from tests.test_listen_check_ui import studio, enter, sample
from tests.test_listen_candidates import (
    project, issue_project, words, evidence_row, save_project, load_project,
    QCIssue, QCResult, QCSeverity, QCCategory, QCEvidence,
)
from twobyteasr.studio import quality_review_ui as ui
from twobyteasr.studio.caption_editor import CaptionEditorMixin
from twobyteasr.studio.studio_review_ui import StudioReviewMixin


class Text(QUndoCommand):
    def __init__(self, cue, value):
        super().__init__()
        self.cue, self.before, self.after = cue, cue.text, value

    def redo(self):
        self.cue.text = self.after

    def undo(self):
        self.cue.text = self.before


class Page(QWidget):
    _resolve_caption_edit_target = CaptionEditorMixin._resolve_caption_edit_target
    _commit_target_text_patch = CaptionEditorMixin._commit_target_text_patch
    _review_suggestions_for = StudioReviewMixin._review_suggestions_for
    _review_term_resolver = StudioReviewMixin._review_term_resolver

    def __init__(self, p):
        super().__init__()
        self.project = p
        self.session = NS(generation=7)
        self.timeline = NS(locked_speakers=set())
        self.undo_stack = QUndoStack(self)
        self._cue_lookup = {c.id: c for c in p.cues}
        self.cue_controller = self

    def set_text(self, key, value, **_):
        self.undo_stack.push(Text(self._cue_lookup[key], value))
        return True

    def _caption_issue_decisions_changed(self, *_):
        pass

    def _undo_interactive(self):
        self.undo_stack.undo()

    def _go_to_listed_cue(self, cue):
        self.selected = cue.id


def test_operations(tmp_path):
    app = QApplication.instance() or QApplication([])
    page = Page(issue_project())
    dialog = ui.QualityReview(page)
    dialog.open()
    app.processEvents()
    item = dialog.current()
    print('first', item['id'], dialog.options.currentText(), dialog.message.text())
    from twobyteasr.app.bunny_ui_control import _in_listen_check
    assert all(_in_listen_check(button) for button in dialog.buttons)
    assert item['cue_id'] == 'c0' and '第二句话' in dialog.notes.toPlainText()
    assert dialog.available and dialog.available[0][2] == '名称对了'
    cue = page.project.cues[0]
    dialog.preview()
    preview = dialog.findChild(QDialog)
    assert '名称对了' in preview.findChild(ui.QPlainTextEdit).toPlainText()
    preview.reject()
    dialog.activateWindow()
    dialog.rows.setFocus()
    app.processEvents()
    def key(code):
        QTest.keyClick(dialog.rows, code, Qt.ControlModifier)
        app.processEvents()
    key(Qt.Key_K)
    assert dialog.current()['cue_id'] != cue.id and not page.undo_stack.count()
    key(Qt.Key_Z)
    assert dialog.current()['id'] == item['id']
    for field, value in [('manual_caption_text', {cue.id: ''}), ('locked_speakers', [cue.speaker_id]),
                         ('locked_cue_ids', [cue.id]), ('review_confirmations', {cue.id: True})]:
        page.project.studio_state[field] = value
        dialog.adopt()
        assert not page.undo_stack.count()
        del page.project.studio_state[field]
    page.timeline.locked_speakers.add(cue.speaker_id)
    dialog.adopt()
    page.timeline.locked_speakers.clear()
    assert cue.text == '名称错了'
    key(Qt.Key_Return)
    assert cue.text == '名称对了' and page.undo_stack.index() == 1
    key(Qt.Key_Z)
    assert cue.text == '名称错了' and page.undo_stack.index() == 0
    print('Qt Ctrl+K/Z/Return/Z: skip, restore, apply, undo; 4 key chords')
    dialog.locate()
    assert page.selected == cue.id
    dialog = ui.QualityReview(page)
    page.project = issue_project()
    dialog.adopt()
    assert not dialog.isVisible() and page.project.cues[0].text == '名称错了'
    page = Page(issue_project())
    dialog = ui.QualityReview(page)
    page.project.asr_evidence['segment:1']['firered_text'] = '新证据'
    dialog.adopt()
    assert not page.undo_stack.count() and '证据已变化' in dialog.message.text()
    page = Page(issue_project())
    dialog = ui.QualityReview(page)
    page.session.generation += 1
    dialog.adopt()
    assert not page.undo_stack.count()
    page = Page(issue_project())
    dialog = ui.QualityReview(page)
    page.project.cues[0].text = ''
    dialog.adopt()
    assert not page.undo_stack.count() and not page.project.cues[0].text
    p = project(['这个东西很好', '接下来继续'], rows={
        0: evidence_row(0, '这个东西很好', word_rows=words(0, '这个东西很好', 东=(.5, 2.)))})
    path = save_project(p, tmp_path/'reopen.2byteproj')
    original = ui.QualityReview(Page(p))
    expected = original.current()['id']
    original.skip()
    reopened = ui.QualityReview(Page(load_project(path)))
    assert reopened.current()['id'] == expected and not reopened.history
    print('reopened', expected)


def test_long():
    lines = [f'第{i}个普通例子' for i in range(3000)]
    qc, rows, truth = {}, {}, set()
    for n in range(0, len(lines), 100):
        lines[n:n+6] = ['名称错了', '这句断得不', '术语写成了甲骨文', '这个东西很好', '我们先走这', '这边看一下']
        rows[n] = evidence_row(n*4, lines[n], firered='名称对了')
        for offset, kind, group, label in (
            (0, 'model_disagreement', QCCategory.ASR, '模型分歧'),
            (1, 'merge_fragment', QCCategory.TEXT, '断句异常'),
            (2, 'terminology_mismatch', QCCategory.TERMINOLOGY, '人名与术语'),
        ):
            key = f'c{n+offset}'
            issue = QCIssue(kind, QCSeverity.WARNING, group, key, label, '埋错',
                           (QCEvidence('FireRed', '名称对了', 'firered'),) if not offset else (),
                           fix_metadata=dict(surface='甲骨文', canonical='Oracle') if offset == 2 else {})
            qc[key] = (issue, issue)
            truth.add((key, label))
        t = (n+3)*4
        rows[n+3] = evidence_row(t, lines[n+3], word_rows=words(t, lines[n+3], 东=(t+.5,t+2.)))
        rows[n+4] = evidence_row(t+4, lines[n+4], word_rows=words(t+4, lines[n+4], 这=(t+5,t+5.2)))
        truth.update([(f'c{n+3}', '时序异常'), (f'c{n+4}', '疑似重字')])
    p = project(lines, rows=rows)
    from twobyteasr.recognition import speech_coverage
    regions, tokens = [], []
    for n in range(10, len(lines), 100):
        start = n*4
        p.cues[n].start_ms += 2300
        regions.append(dict(start=start, end=start+2, detector='firered_vad', confidence=.95))
        tokens.extend(dict(text=c, start=start+j*.2, end=start+j*.2+.2, confidence=.9)
                      for j, c in enumerate('漏了三个字'))
        truth.add((f'c{n}', '疑似漏字'))
    state = speech_coverage.make_state(regions, [], duration=len(lines)*4)
    speech_coverage.corroborate(state, tokens)
    p.generation_metadata['speech_coverage'] = state
    p._qc_result = QCResult(qc)
    data = ui.ranked(ui.lc.build(p).items)
    actual = {(r['cue_id'] or r['next_cue_id'], ui.categories(r)[0]) for r in data}
    print('cues', len(lines), 'truth', len(truth), 'rows', len(data), 'TP',len(actual & truth),
          'FP',len(actual-truth), 'FN',len(truth-actual), 'duplicates',len(data)-len(actual))
    print('extras',sorted(actual-truth)[:5], 'missing',sorted(truth-actual)[:5])
    assert actual == truth and len(data) == len(actual)
    assert ui.support(dict(data[0], evidence={})) == (0, '无可核对资料')
    assert ui.ranked(data + data) == data
    app = QApplication.instance() or QApplication([])
    page = Page(p)
    dialog = ui.QualityReview(page)
    dialog.open()
    app.processEvents()
    visited = set()
    for _ in range(len(data)):
        visited.add(dialog.current()['id'])
        QTest.keyClick(dialog.rows, Qt.Key_K, Qt.ControlModifier)
    print('Qt long review', len(visited), 'unique rows,', len(data), 'skip chords, edits', page.undo_stack.count())
    assert len(visited) == len(data) and not dialog.current() and not page.undo_stack.count()
    dialog.reject()


def test_studio_entry(studio):
    page = studio(sample())
    control, view = enter(page)
    menu = control.options_menu()
    menu.actions()[0].trigger()
    dialog = page.findChild(ui.QualityReview)
    assert dialog and dialog.current()
    print('listen menu opened', len(dialog.data), 'pending')
    dialog.reject()
    page._set_listen_mode(False)
    p = issue_project()
    page = studio(p, name='models')
    page.project._qc_result = p._qc_result
    dialog = ui.QualityReview(page)
    print('Studio options', dialog.options.currentText(), dialog.message.text())
    assert dialog.available
    dialog.adopt()
    print('Studio edit', page.project.cues[0].text, page.undo_stack.index(), dialog.message.text())
    assert page.project.cues[0].text == '名称对了'
    dialog.undo()
    assert page.project.cues[0].text == '名称错了'
    dialog.reject()


def test_proofread(review, monkeypatch):
    w, p = review
    captured = []
    monkeypatch.setattr(w, '_show_menu', lambda menu, pos: captured.append(menu))
    w._context_menu('mixed', None, None)
    captured[0].actions()[0].trigger()
    dialog = w.findChild(ui.QualityReview)
    assert dialog
    print('proofread rows', [(x['cue_id'], ui.categories(x)) for x in dialog.data])
    row = next(i for i, x in enumerate(dialog.data) if '人名与术语' in ui.categories(x))
    dialog.rows.setCurrentRow(row)
    assert dialog.available[0][2] == '那 那骨龙很赚'
    p.studio_state['manual_caption_text'] = {'mixed': p.cues[-1].text}
    dialog.adopt()
    assert p.cues[-1].text == '那 那古龙很赚'
    del p.studio_state['manual_caption_text']
    dialog.adopt()
    assert p.cues[-1].text == '那 那骨龙很赚'
    dialog.undo()
    assert p.cues[-1].text == '那 那古龙很赚'
    dialog.reject()


def test_neighbours(tmp_path, monkeypatch):
    from tests.test_listen_clip import _project
    from twobyteasr.playback import listen_clip
    app = QApplication.instance() or QApplication([])
    p = _project(tmp_path, [('prev', 10000, 10800, '上句'), ('cur', 11000, 12000, '看这'),
                            ('next', 12200, 13000, '这里')], domain='source')
    page = Page(p)
    page._listen_check = lambda: NS(_pause_main=lambda: None, player=None)
    windows = []
    from PySide6.QtCore import Signal
    class Sink(ui.QDialog):
        failed = Signal(str, str)
        state = ''
        def play(self, project, item, *, scope):
            windows.append(listen_clip.source_window(project, item, scope))
        def shutdown(self):
            pass
    monkeypatch.setattr(listen_clip, 'ListenPlayer', Sink)
    dialog = ui.QualityReview(page)
    dialog.play()
    window, = windows
    print('silent synthetic window', window['scope'], window['start_s'], window['end_s'])
    assert window['scope'] == 'neighbours'
    assert (window['start_s'], window['end_s']) == (9.75, 13.25)
    dialog.reject()
def test_redo_from_studio_menu(studio, monkeypatch):
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMenu
    page = studio(issue_project())
    page.project._qc_result = issue_project()._qc_result
    app = QApplication.instance()
    def pick():
        menu = app.activePopupWidget()
        if isinstance(menu, QMenu):
            action = next(a for a in menu.actions() if '智慧复核' in a.text())
            QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
    QTimer.singleShot(80, pick)
    QTest.mouseClick(page.cue_filter_button, Qt.LeftButton)
    QTest.qWait(120)
    dialog = app.activeModalWidget()
    assert isinstance(dialog, ui.QualityReview) and dialog.available
    before = page.project.cues[0].text
    QTest.keyClick(dialog.rows, Qt.Key_Return, Qt.ControlModifier)
    assert page.project.cues[0].text == '名称对了'
    QTest.keyClick(dialog.rows, Qt.Key_Z, Qt.ControlModifier)
    assert page.project.cues[0].text == before
    QTest.keyClick(dialog.rows, Qt.Key_Y, Qt.ControlModifier)
    assert page.project.cues[0].text == '名称对了'
    dialog.reject()



def test_stale_menu_and_interrupted_adoption(studio, monkeypatch):
    """Delayed Studio actions and failed commands must not leak writes into the next file."""
    from pathlib import Path
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QMenu
    app = QApplication.instance()
    page = studio(issue_project())
    page.project._qc_result = issue_project()._qc_result
    captured = []
    def capture():
        menu = app.activePopupWidget()
        if isinstance(menu, QMenu):
            captured.append(next(a for a in menu.actions() if '智慧复核' in a.text()))
            menu.close()
    QTimer.singleShot(60, capture)
    QTest.mouseClick(page.cue_filter_button, Qt.LeftButton)
    original = page.project
    path = save_project(issue_project(), Path(page.project_path).parent / 'other.2byteproj')
    page.open_project(path)
    QTest.qWait(200)
    assert page.project is not original
    captured[0].trigger()
    QTest.qWait(50)
    assert not isinstance(app.activeModalWidget(), ui.QualityReview)
    page.project._qc_result = issue_project()._qc_result
    def choose():
        menu = app.activePopupWidget()
        if isinstance(menu, QMenu):
            action = next(a for a in menu.actions() if '智慧复核' in a.text())
            QTest.mouseClick(menu, Qt.LeftButton, pos=menu.actionGeometry(action).center())
    QTimer.singleShot(60, choose)
    QTest.mouseClick(page.cue_filter_button, Qt.LeftButton)
    QTest.qWait(90)
    dialog = app.activeModalWidget()
    assert isinstance(dialog, ui.QualityReview) and dialog.available
    calls = []
    def interrupt(*args, **kwargs):
        calls.append(args)
        raise OSError('simulated failure')
    monkeypatch.setattr(page, '_commit_target_text_patch', interrupt)
    QTest.keyClick(dialog.rows, Qt.Key_Return, Qt.ControlModifier)
    assert '写入中断' in dialog.message.text() and len(calls) == 1
    assert page.project.cues[0].text == original.cues[0].text == '名称错了'
    assert not page.undo_stack.index() and not dialog.history
    dialog.reject()
