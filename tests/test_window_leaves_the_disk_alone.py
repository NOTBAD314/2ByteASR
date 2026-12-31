"""What the window's own thread no longer writes (45-minute run of 2026-12-26: one stuck disk write held it for 12 s)."""
import sqlite3
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.projects import request_log
from twobyteasr.studio import clipboard_history
from twobyteasr.studio.studio_video_canvas import MpvCanvas


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def card(color):
    image = QImage(64, 32, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(color))
    return image


def test_the_gap_card_is_written_once_for_all_gaps(app, tmp_path, monkeypatch):
    canvas = MpvCanvas()
    canvas._compositor_overlay_dir, canvas._media_attached = tmp_path, True
    asked, written, real = [], [], Path.write_bytes

    class Player:
        running = True

        def post_raw_overlay(self, overlay_id, path, **kwargs):
            asked.append((Path(path), Path(path).read_bytes(), kwargs['on_applied']))
            return True

        def post_remove_overlay(self, overlay_id):
            return True
    canvas.controller = Player()
    monkeypatch.setattr(Path, 'write_bytes', lambda path, data: written.append(path.name) or real(path, data))

    def gap(image):
        return canvas.publish_compositor_overlay(canvas.VIDEO_OVERLAY_ID, image, QRect(0, 0, 64, 32), source_bounds=image.rect(),
                                                 context={'caller': 'offline_placeholder'})

    def leave():
        canvas.remove_compositor_overlay(canvas.VIDEO_OVERLAY_ID, force=True)
    try:
        empty, offline = card('#202124'), card('#803030')
        for _ in range(3):
            assert gap(empty)
            asked[-1][2](True)
            leave()
        assert len(asked) == 3 and len(written) == 1
        assert all(data == bytes(empty.constBits()) for _path, data, _done in asked)
        assert gap(empty)
        assert not gap(offline)                     # the player still reads the card: it is not written over
        asked[-1][2](True)
        assert gap(offline) and asked[-1][1] == bytes(offline.constBits()) and len(written) == 2
        asked[-1][0].unlink()
        asked[-1][2](False)                         # the player could not read it
        leave()
        assert gap(offline) and len(written) == 3 and asked[-1][0].exists()
        asked[-1][2](True)
        leave()

        def full(path, data):
            real(path, bytes(data)[:100])
            raise OSError(28, 'No space left on device')
        monkeypatch.setattr(Path, 'write_bytes', full)
        with pytest.raises(OSError):
            gap(empty)
        monkeypatch.setattr(Path, 'write_bytes', lambda path, data: real(path, data))
        assert gap(offline) and asked[-1][1] == bytes(offline.constBits())     # not half of the card before
        asked[-1][2](True)
    finally:
        canvas.controller = None
        canvas.close()


def test_what_was_copied_is_kept_by_another_thread(app, tmp_path, monkeypatch):
    page = QWidget()
    said = []
    page._show_studio_hint = said.append
    store = clipboard_history.ClipboardStore(tmp_path/'clips.sqlite3')
    listener = clipboard_history.ClipboardListener(page, store)
    monkeypatch.setattr(clipboard_history.QApplication, 'activeWindow', lambda: page)
    monkeypatch.setattr(page, 'isVisible', lambda: True)
    threads, real = [], sqlite3.connect
    monkeypatch.setattr(clipboard_history.sqlite3, 'connect', lambda path: threads.append(threading.current_thread()) or real(path))
    clip = QApplication.clipboard()
    try:
        clip.setText('a copied line')
        drawer = clipboard_history.ClipboardDrawer(store, lambda identity: True, page)
        assert drawer.matches[0]['title'] == 'a copied line'        # opened at once: it is there
        stuck = threading.Event()                                   # a disk that does not answer
        request_log.run(stuck.wait)
        clip.setText('copied meanwhile')
        begun = time.monotonic()
        drawer = clipboard_history.ClipboardDrawer(store, lambda identity: True, page)
        for letter in 'cop':
            drawer.query.insert(letter)
        assert time.monotonic() - begun < 1 and not drawer.matches[1:]
        stuck.set()
        until = time.monotonic()+2
        while 'copied meanwhile' not in [row['title'] for row in drawer.matches] and time.monotonic() < until:
            app.processEvents()
        assert 'copied meanwhile' in [row['title'] for row in drawer.matches]
        del threads[:]
        clip.setImage(card('red'))
        assert request_log.flush()
        kind, mime = store.mime(store.rows()[0]['id'])
        assert kind == 'image' and mime.imageData().pixelColor(3, 3) == QColor('red')
        mine = threading.main_thread()
        assert threads[0] is not mine                               # kept elsewhere, read here
        monkeypatch.setattr(store, '_open', lambda: (_ for _ in ()).throw(sqlite3.OperationalError('disk full')))
        clip.setText('another')
        assert request_log.flush()
        until = time.monotonic()+2
        while not said and time.monotonic() < until:
            app.processEvents()
        assert said and 'disk full' in said[0]
    finally:
        clip.dataChanged.disconnect(listener.changed)
        clip.clear()


def test_the_film_strip_paints_with_the_file_it_knows_and_another_thread_looks_again(app, tmp_path, monkeypatch):
    from twobyteasr.studio import video_filmstrip
    film, looks, real = tmp_path / 'film.mp4', [], Path.stat
    film.write_bytes(b'one')
    strip = video_filmstrip.FilmstripCache(cache_root=tmp_path / 'cache')
    try:
        first = strip.identity(str(film))
        monkeypatch.setattr(Path, 'stat', lambda path, **k: (path == film and looks.append(threading.current_thread().name),
                                                             real(path, **k))[1])

        def a_second_later():
            strip.identities[str(film)] = (time.monotonic() - 2, strip.identities[str(film)][1])
            return strip.identity(str(film))
        assert a_second_later() == first and request_log.flush()
        assert looks and threading.main_thread().name not in looks
        film.write_bytes(b'another film')                       # rendered anew under the same name
        assert a_second_later() == first and request_log.flush()
        assert strip.identity(str(film)) not in (first, '')     # seen, and the next painting asks for its pictures
    finally:
        strip.close()


def test_work_that_fails_does_not_end_the_thread(capsys):
    done = []

    def short_of_memory():
        raise MemoryError
    request_log.run(short_of_memory)
    assert request_log.flush()
    request_log.run(lambda: done.append(1))
    assert request_log.flush() and done == [1] and 'MemoryError' in capsys.readouterr().err
