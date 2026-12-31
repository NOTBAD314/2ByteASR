"""A resumed collection item must neither relabel a different film nor adopt an unrelated cover."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import time

import pytest
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from tests.test_output_workspace import load_project, sample
from twobyteasr.exports import output_delivery, studio_render_queue
from twobyteasr.exports.output_collection import Collection
from twobyteasr.exports.studio_render import RenderSettings
from twobyteasr.system.platform_media import ffmpeg_tool


def _identity(file):
    return file.stat().st_mtime_ns, sha256(file.read_bytes()).hexdigest()


@pytest.mark.parametrize('foreign', [False, True])
def test_cover_retry_after_completed_segmented_film(tmp_path, monkeypatch, foreign):
    app = QApplication.instance() or QApplication([])
    source, media = sample(tmp_path)
    originals = _identity(source), _identity(media)
    bookfile = tmp_path / 'mix.outputs.json'
    book = Collection(load_project(source), bookfile)
    key = book.add('Recording')
    book.edit(start=0, end=3000, width=320, height=180, cover=450, size=55)
    opts = RenderSettings(encoder='libx264', audio_codec='aac', fps=30, quality=18, gop=30,
                          incremental=True)
    tool = ffmpeg_tool()
    monkeypatch.setattr(studio_render_queue, '_QUEUE', None)
    original = output_delivery.run_hidden_subprocess
    refused = []

    def fail_cover(*args, **kwargs):
        if kwargs.get('purpose') == 'film cover' and not refused:
            refused.append(True)
            raise PermissionError('injected cover write failure')
        return original(*args, **kwargs)

    monkeypatch.setattr(output_delivery, 'run_hidden_subprocess', fail_cover)

    def deliver(collection, retry=None):
        transport = output_delivery.StudioDelivery(source, tool, opts, parallel=1)
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                task = executor.submit(collection.batch, tool, tmp_path/'exports', transport, retry=retry)
                end = time.monotonic()+40
                while not task.done():
                    if time.monotonic() > end:
                        transport.stop.set()
                        raise TimeoutError('batch did not finish')
                    app.processEvents()
                    time.sleep(.025)
                receipt = task.result()[key]
                row, = [r for r in transport.queue.summaries() if r['id'] == receipt['job_id']]
                assert Path(row['output_path']).is_relative_to(tmp_path)
                print('result', receipt['status'], receipt['issues'], row['status'], row['delta_summary'])
                return receipt, row
        finally:
            transport.queue.stop(cancel_current=True)
            monkeypatch.setattr(studio_render_queue, '_QUEUE', None)

    bad, first = deliver(book)
    assert refused and bad['status']=='failed' and not bad['output']
    assert first['status']=='Completed' and first['total_segments'] == 3
    film = Path(first['output_path'])
    before = _identity(film)
    cover = film.with_suffix('.cover.png')
    assert not cover.exists()
    if foreign:
        other = QImage(320, 180, QImage.Format.Format_RGB32)
        other.fill(QColor('#098040'))
        assert other.save(str(cover))
        protected = _identity(cover)
    outcome, current = deliver(Collection(load_project(source), bookfile), retry=key)
    assert first['id'] == current['id'] and _identity(film) == before
    assert originals == (_identity(source), _identity(media))
    if foreign:
        assert outcome['status'] == 'failed' and not outcome['output'] and outcome['issues']
        assert _identity(cover) == protected
    else:
        assert outcome['status'] == 'done' and Path(outcome['output']) == film
        assert cover.is_file() and cover.stat().st_size


def test_movie_replaced_at_first_completed_handoff(tmp_path, monkeypatch):
    """Replace only the path after queue completion, before the book can sign it."""
    import os
    import threading
    from twobyteasr.system.processes import run_hidden_subprocess
    app = QApplication.instance() or QApplication([])
    source, media = sample(tmp_path)
    originals = _identity(source), _identity(media)
    book = Collection(load_project(source), tmp_path/'ledger.outputs.json')
    key = book.add('One')
    book.edit(start=0, end=3000, width=320, height=180, cover=450, size=55)
    opts = RenderSettings(encoder='libx264', audio_codec='aac', fps=30, quality=18, gop=30,
                          incremental=True)
    tool = ffmpeg_tool()
    monkeypatch.setattr(studio_render_queue, '_QUEUE', None)
    transport = output_delivery.StudioDelivery(source, tool, opts, parallel=1)
    q = transport.queue
    wrong = tmp_path/'substitute.mp4'
    run_hidden_subprocess([str(tool), '-v', 'error', '-nostdin', '-f', 'lavfi', '-i',
        'color=c=0x253c5a:s=320x180:r=30:d=3', '-f', 'lavfi', '-i', 'sine=frequency=780:duration=3',
        '-c:v', 'libx264', '-threads', '1', '-c:a', 'aac', '-b:a', '64k', str(wrong)],
        purpose='synthetic other delivery', timeout=15, check=True, capture_output=True)
    swapped = []
    real = q.summaries
    caller = []
    def change_after_completion():
        rows = real()
        matching = [r for r in rows if Path(r['output_path']).is_relative_to(tmp_path)
                    and Path(r['output_path']).parent.name.startswith(key+'-')]
        if caller and threading.get_ident() == caller[0] and matching and matching[0]['status']=='Completed' and not swapped:
            assert len(matching) == 1
            target = Path(matching[0]['output_path'])
            stat = target.stat()
            original = target.with_name('original.mp4')
            target.rename(original)
            extra = stat.st_size-wrong.stat().st_size
            assert extra >= 8
            with wrong.open('ab') as out:
                out.write(extra.to_bytes(4,'big')+b'free'+bytes(extra-8))
            wrong.rename(target)
            os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            assert _identity(target)[1] != _identity(original)[1]
            assert target.stat().st_size == stat.st_size and target.stat().st_mtime_ns == stat.st_mtime_ns
            swapped.append((target, _identity(target), _identity(original)))
        return rows
    def deliver():
        caller.append(threading.get_ident())
        return book.batch(tool,tmp_path/'exports',transport)
    monkeypatch.setattr(q, 'summaries', change_after_completion)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            run = pool.submit(deliver)
            deadline = time.monotonic()+40
            while not run.done():
                if time.monotonic() > deadline:
                    transport.stop.set()
                    raise TimeoutError('handoff timeout')
                app.processEvents()
                time.sleep(.025)
            result = run.result()[key]
        assert len(swapped) == 1, result
        target, foreign, original = swapped[0]
        print('replacement after notification',original,foreign,result['status'],result['issues'],flush=True)
        assert _identity(target) == foreign and _identity(target.with_name('original.mp4')) == original
        assert originals == (_identity(source),_identity(media))
        assert result['status']=='failed' and not result['output'] and result['issues']
        assert not target.with_suffix('.cover.png').exists()
    finally:
        q.stop(cancel_current=True)
