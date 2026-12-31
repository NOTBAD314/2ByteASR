"""A virus scanner, or for a moment the writer itself, still holds a file of the frozen copy when the save tidies up (QA, 2026-12-26).

Python takes a file it may not delete for a folder and says NotADirectoryError. The copy had been read and checked by then,
yet the whole save was reported as failed."""
import sys

import pytest

from tests.writer_desk import Desk, needs_writer, spoken
from twobyteasr.projects.studio_project import load_project
from twobyteasr.projects.unified_document import FrozenTicket
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.mark.skipif(sys.platform != 'win32', reason='only Windows refuses to delete a file somebody has open')
def test_a_file_held_by_a_scanner_does_not_fail_the_save(tmp_path, monkeypatch):
    needs_writer()
    movie = tmp_path/'film.mp4'
    movie.write_bytes(b'x')
    desk = Desk(spoken(movie, [(f'c{i}', 100*i, 100*i+90, []) for i in range(120)]), tmp_path/'film.2byteproj', rust=True)
    ready, scanner = FrozenTicket._ready, []

    def scanned(ticket):
        digest = ready(ticket)
        if digest is not None and ticket._path.is_dir():
            scanner.append(open(ticket._path/'sha256', 'rb'))
        return digest
    monkeypatch.setattr(FrozenTicket, '_ready', scanned)
    try:
        desk.push(lambda project: SetCueFieldsCommand(project, 'c3', {'text': 'new words'}, 'text'))
        desk.save()
        assert scanner
        assert next(c.text for c in load_project(desk.path).cues if c.id == 'c3') == 'new words'
    finally:
        for file in scanner:
            file.close()
        desk.close()
