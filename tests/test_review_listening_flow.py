from types import SimpleNamespace
from PySide6.QtCore import Signal
from tests.test_review_flow import manuscript, Page, ui, Qt, QApplication, QTest, chord
from twobyteasr.playback import listen_clip
from twobyteasr.app.bunny_ui_control import _in_listen_check


def test_continuous(monkeypatch):
    app = QApplication.instance() or QApplication([])
    p = manuscript(3000, 120)
    page = Page(p)
    page._listen_check = lambda: SimpleNamespace(_pause_main=lambda: None, player=None)
    played = []

    class Sink(ui.QDialog):
        failed = Signal(str, str)
        state = ''

        def play(self, project, item, *, scope):
            assert not self.state and project is p
            self.state = 'playing'
            played.append((item['id'], scope))
            self.last_request = dict(scope=scope)
            return True

        def stop(self):
            self.state = ''

        def shutdown(self):
            self.stop()

    monkeypatch.setattr(listen_clip, 'ListenPlayer', Sink)
    d = ui.QualityReview(page)
    d.open()
    d.rows.setFocus()
    app.processEvents()
    assert all(_in_listen_check(button) for button in d.buttons)
    expected = [item['id'] for item in d.data]
    for key in expected:
        assert d.current()['id'] == key
        QTest.keyClick(d.rows, Qt.Key_F4)
        assert played[-1] == (key, 'neighbours')
        chord(d, Qt.Key_K)
        assert not d.player.state
    assert len(played) == len(set(played)) == 120
    assert d.current() is None and not page.undo_stack.count()
    assert all(c.text == ('名称错了' if i < 120 else f'普通句子{i}')
               for i, c in enumerate(p.cues))
    assert p.generation_metadata['translations'] == {f'c{i}': f'Line {i}' for i in range(3000)}
    print('F4 + skip', len(played), 'unique requests, no edits')
    d.reject()
    page.close()
