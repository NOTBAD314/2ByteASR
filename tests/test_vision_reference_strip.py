import base64
from pathlib import Path

import pytest
from PIL import Image
from PySide6.QtCore import QMimeData, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from tests.test_vision_design_ui import ready, wait_checked
from twobyteasr.studio import vision_reference_ui as ui
from twobyteasr.caption_design import vision_review


@pytest.fixture
def refs(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ui.vision_settings_ui, 'status', ready)
    monkeypatch.setattr(vision_review, 'reference_status', lambda s: dict(ready({}), target='b'*64, model='reader'), raising=False)
    monkeypatch.setenv('TMPDIR', str(tmp_path))
    field = ui.VisionReferences()
    field.refresh({})
    yield field
    field.close()
    app.processEvents()


def test_paste_stays_local_and_has_own_target(refs, monkeypatch):
    editor = QPlainTextEdit()
    refs.watch_prompt(editor)
    mime = QMimeData()
    one = QImage(111, 52, QImage.Format_RGB32)
    one.fill(Qt.cyan)
    mime.setImageData(one)
    monkeypatch.setattr(refs, '_clipboard', lambda: mime)
    editor.show()
    refs.show()
    QTest.keyClick(editor, Qt.Key_V, Qt.ControlModifier)
    wait_checked(refs)
    assert len(refs.paths()) == 1 and not editor.toPlainText()
    payload = refs.snapshot()
    assert payload['ai_design_reference_target']=='b'*64
    assert payload['ai_design_vision_target']=='a'*64
    assert Image.open(refs.paths()[0]).size==(111,52)
    refs.purpose.setCurrentIndex(2)
    refs.judge.click()
    assert refs.snapshot()['ai_design_reference_purpose']=='typography'
    assert refs.snapshot()['ai_design_vision_mode']=='off' and refs.paths()
    refs.reader.click()
    assert not refs.paths() and refs.snapshot()['ai_design_reference_mode']=='off'
    mime.clear()
    mime.setText('test')
    assert not refs.paste(mime)
    editor.close()


def test_strip_three_remove_one(refs, tmp_path):
    photos = [tmp_path / f'{i}.png' for i in range(4)]
    for i, path in enumerate(photos):
        Image.new('RGB',(81,22),(i*10,20,30)).save(path)
    assert refs.add(photos[:3])
    wait_checked(refs)
    assert not refs.add(photos[3:])
    refs.remove(1)
    assert refs.paths()==[str(photos[0]),str(photos[2])]
    assert len(refs.snapshot()['ai_design_reference_hashes'])==2


def test_research_is_data_only(refs, tmp_path):
    from twobyteasr.caption_design.reference_plate import ReferencePlate, safe_page
    for url in ('javascript:alert(1)','file:///tmp','https://a@bad.example/','https://127.0.0.1/', 'https://a.local/'):
        assert safe_page(url) is None
    path=tmp_path/'tiny.png'
    Image.new('RGB',(48,30),'cyan').save(path)
    plate=ReferencePlate()
    plate.present(dict(thumbnails=[dict(png=base64.b64encode(path.read_bytes()).decode(),palette=['#fe1100'],page_url='https://example.org/path')]))
    assert not plate.isHidden()
    plate.present(dict(thumbnails=[dict(png=str(path)),dict(png='javascript:1')]))
    assert plate.isHidden()


def test_paste_file_lives_exactly_as_long_as_the_worker(refs):
    mime = QMimeData()
    image = QImage(100,50,QImage.Format_RGB32)
    image.fill(Qt.red)
    mime.setImageData(image)
    assert refs.paste(mime)
    wait_checked(refs)
    path = Path(refs.paths()[0])
    lease = refs.keep_alive()
    refs.clear()
    assert path.is_file()
    del lease
    assert not path.exists()


def test_settings_return_does_not_undo_explicit_opt_out(refs):
    from types import SimpleNamespace
    if refs.reader.isChecked():
        refs.reader.click()
    refs._page=SimpleNamespace(runtime_settings={},window=lambda: SimpleNamespace(
        _open_ai_settings_dialog=lambda on_finished:on_finished()))
    refs.open_settings()
    assert not refs.reader.isChecked()
    assert refs.snapshot()['ai_design_reference_mode']=='off'
