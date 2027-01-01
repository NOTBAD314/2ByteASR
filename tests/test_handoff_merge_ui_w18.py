"""UI choices, locked rows, concurrent edits and one undo boundary."""
from pathlib import Path
from time import monotonic

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

from tests.w18_handoff_sample import check_result, exchange, sample
from twobyteasr.projects.semantic_merge import payload, revision_digest, three_way_merge
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio.handoff_merge_ui import HandoffMergeDialog, apply_merge
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.subtitle_rules import subtitle_translation as tr


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def wait(check, seconds=15):
    end = monotonic() + seconds
    while not check() and monotonic() < end:
        QTest.qWait(10)
    assert check()


def test_widgets_roundtrip_commit_undo_and_redo(app, tmp_path, monkeypatch):
    path, ours, returned, _ = exchange(tmp_path)
    page = QWidget()
    page.project, page.project_path = ours, path
    page.undo_stack = HistoryStack(page)
    dialog = HandoffMergeDialog(page)
    dialog.show()
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *_: (str(returned), ''))
    dialog.import_button.click()
    wait(lambda: not dialog.busy)
    assert dialog.listing.count() == 5, dialog.status.text()
    assert not dialog.apply_button.isEnabled()
    before = revision_digest(ours)
    dialog.actions['ours'].click()
    dialog.actions['theirs'].click()
    dialog.manual.setPlainText('夜幕降临了')
    dialog.fuse.click()
    dialog.actions['theirs'].click()
    dialog.actions['ours'].click()
    dialog.listing.setCurrentRow(2)
    assert dialog.manual.toPlainText() == '夜幕降临了'
    dialog.manual.setPlainText('还在输入')
    assert not dialog.apply_button.isEnabled()
    dialog.manual.setPlainText('夜幕降临了')
    dialog.fuse.click()
    assert dialog.apply_button.isEnabled() and revision_digest(ours) == before
    dialog.apply_button.click()
    assert dialog.result() == dialog.DialogCode.Accepted, dialog.status.text()
    assert page.undo_stack.count() == 1
    check_result(ours)
    page.undo_stack.undo()
    assert revision_digest(ours) == before
    page.undo_stack.redo()
    check_result(ours)
    page.close()
    page.deleteLater()
    app.processEvents()


def test_inflight_translation_intents_locks_and_unrelated_state(app, tmp_path):
    p = sample(tmp_path / 'clip.mp4', 3)
    other = SubtitleProject.from_dict(payload(p))
    tr.set_manual(other, 'cue-1', 'Adopted')
    page = QWidget()
    page.project = p
    page.undo_stack = QUndoStack(page)
    plan = three_way_merge(p, p, other)
    p.studio_state['unrelated'] = 'preserve'
    p.generation_metadata['language'] = {'code': 'ja'}
    p.render_settings['fps'] = 59
    p.media_pool[0].audio_metadata['has_audio'] = True
    assert apply_merge(page, plan, {})
    assert p.studio_state['unrelated'] == 'preserve'
    assert p.generation_metadata['language']['code'] == 'ja'
    assert p.render_settings['fps'] == 59 and p.media_pool[0].audio_metadata['has_audio']
    assert tr.translation_revisions(p)['cue-1'] >= 1
    page.undo_stack.undo()
    assert tr.translation_revisions(p)['cue-1'] >= 2 and not tr.records_of(p)
    p.studio_state['locked_cue_ids'] = ['cue-1']
    with pytest.raises(ValueError, match='锁定'):
        apply_merge(page, three_way_merge(p, p, other), {})
    assert not tr.records_of(p)
    page.close()


def test_graph_tab_saves_and_reopens_real_graph(app, tmp_path, monkeypatch):
    page = QWidget()
    movie = tmp_path / 'film.mp4'
    movie.write_bytes(b'stub')
    page.project = sample(movie, 3)
    page.project_path = tmp_path / 'take.2byteproj'
    dialog = HandoffMergeDialog(page)
    dialog.show()
    graph = tmp_path / 'master.delivery.json'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_: (str(graph), ''))
    dialog.baseline_button.click()
    wait(lambda: not dialog.busy)
    assert graph.is_file(), dialog.status.text()
    page.project.cues[0].text = '人名更正'
    dialog.scan_button.click()
    wait(lambda: not dialog.busy)
    assert dialog.table.rowCount() == 6 and dialog.deliver_button.isEnabled(), dialog.status.text()
    dialog.clean_masters['bilibili'] = Path('stale.mp4')
    dialog.scan_button.click()
    wait(lambda: not dialog.busy)
    assert not dialog.clean_masters
    page.close()
    page.deleteLater()
    app.processEvents()

def test_node_pairing_lifetime_and_invalid_inputs(app, tmp_path):
    from twobyteasr.studio.handoff_merge_ui import _Nodes
    page = QWidget()
    page.project = sample(tmp_path / 'film.mp4', 3)
    page.project_path = tmp_path / 'main.2byteproj'
    owner = HandoffMergeDialog(page)
    panel = _Nodes(owner)
    assert not panel.clients
    for port in (9010, 9011, 9011):
        panel.address.setText(f'http://127.0.0.1:{port}')
        panel.key.setText('test-session-only')
        panel._add()
    assert len(panel.clients) == panel.listing.count() == 2
    assert 'test-session-only' not in panel.listing.item(0).text()
    assert not list(tmp_path.iterdir())
    panel.listing.setCurrentRow(0)
    panel._remove()
    assert panel.clients[0].port == 9011 and not owner.clients
    panel.reject()
    owner.close()
    page.close()
    page.deleteLater()
    app.processEvents()
