"""What is left of the user's work when the file is hurt, held, put back or newer (data safety review of 2026-12-25, RS-1 to RS-10).

Real saves by the Rust writer; the damage is made on the bytes afterwards. Each test failed before its repair.
"""
import ctypes
import json
import os
import subprocess
import sys
import threading
import time
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.studio_layers import opened
from tests.test_everyday_actions import film, pump
from tests.test_writer_matches_editor import film as spoken_film, retype
from tests.writer_desk import Desk, needs_writer
from twobyteasr.projects import damaged_project, unified_storage as store
from twobyteasr.projects.studio_project import load_project, project_backup_path
from twobyteasr.storage import studio_checkpoint as sealed


def words(project):
    from twobyteasr.projects.document_read import read_cues
    return [cue.text for cue in read_cues(project)]


@pytest.fixture
def desk(tmp_path, monkeypatch):
    needs_writer()
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    desk = Desk(spoken_film(tmp_path/'film.mp4', 'plain'), tmp_path/'film.2byteproj', rust=True)
    desk.saves = []
    try:
        yield desk
    finally:
        desk.close()


def saved(desk, *texts):
    for text in texts:
        desk.push(lambda project, text=text: retype(project, 0, text))
        desk.save()
        desk.saves.append(desk.path.read_bytes())
    return desk.path


def recovery(desk, generation, session='one'):
    from twobyteasr.projects.unified_background import capture_background
    background = capture_background(desk.page, desk.project, generation, storage=True)
    request = SimpleNamespace(kind='recovery', revision=background.resolve(), path=desk.path, session_id=session)
    return Path(store.save(background, request, None)[0])


def frames(raw):
    ends, at = [], 0
    while at < len(raw):
        at += sealed._HEADER.size + sealed._HEADER.unpack(raw[at:at + sealed._HEADER.size])[1] + 32
        ends.append(at)
    return ends


@pytest.mark.parametrize('how', ['zeros', 'cut'])
def test_the_autosaves_before_a_power_cut_come_back(tmp_path, monkeypatch, how):
    """RS-1: one torn append made every sentence since Ctrl+S disappear, without a word."""
    needs_writer()
    from twobyteasr.projects.studio_project import discard_autosave
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    path = film(tmp_path)

    def type_in(page, cue, text):
        page.undo_stack.push(SetCueFieldsCommand(page.project, cue, {'text': text}, '编辑字幕'))
        pump(.1)

    def autosaved(page):
        from twobyteasr.projects.persistence_queue import queue_for
        page._capture_studio_state()
        page._start_autosave_worker(page._autosave_generation)
        assert pump(30, lambda: not queue_for(page).busy)
        found = sorted(autosaves(), key=lambda p: p.stat().st_mtime_ns)
        return found[-1], found[-1].read_bytes()

    def autosaves():
        root = Path(os.environ['TWOBYTE_UNIFIED_HOME'])
        return [p for p in root.rglob('*.2byteproj') if 'autosave' in str(p.parent).lower() and p not in before]

    before = set()
    before.update(autosaves())
    with opened(path, monkeypatch) as page:
        done = []
        type_in(page, 'one', 'saved')
        page.project_controller.save(on_finished=lambda p, error: done.append(error))
        assert pump(40, lambda: done) and done[0] is None
        pump(1.1)                                   # the clock of the recovery point counts whole seconds
        type_in(page, 'two', 'typed after the save')
        autosaved(page)
        type_in(page, 'three', 'typed last')
        point, raw = autosaved(page)
        page._autosave_timer.stop()
    ends = frames(raw)
    assert len(ends) > 1, 'nothing was appended'
    point.write_bytes(raw[:ends[-2]] + bytes(len(raw) - ends[-2]) if how == 'zeros' else raw[:(ends[-2] + len(raw)) // 2])
    from twobyteasr.studio.studio_widgets import StudioStatusLabel
    said, say = [], StudioStatusLabel.setText
    monkeypatch.setattr(StudioStatusLabel, 'setText', lambda label, text: (said.append(text), say(label, text))[1])
    try:
        with opened(path, monkeypatch) as page:
            pump(.5)
            texts = words(page.project)
            assert 'saved' in texts and 'typed after the save' in texts and 'typed last' not in texts
            assert any('没有写完' in text for text in said)
    finally:
        if point.exists():
            discard_autosave(point)


def test_a_file_held_for_a_moment_is_waited_for(desk):
    """RS-2: a virus scanner reading the project made Ctrl+S fail at once."""
    if sys.platform != 'win32':
        pytest.skip('share locks of Windows')
    path = saved(desk, 'one')
    create = ctypes.WinDLL('kernel32', use_last_error=True).CreateFileW
    create.restype = ctypes.c_void_p
    handle = create(str(path), 0x80000000, 1, None, 3, 0, None)
    threading.Timer(.3, ctypes.WinDLL('kernel32').CloseHandle, [ctypes.c_void_p(handle)]).start()
    saved(desk, 'two')
    assert words(load_project(path))[0] == 'two'


def test_a_project_put_back_to_an_older_state_keeps_the_newer_backup(desk):
    """RS-4: the next save threw away the only copy of the later work."""
    path = saved(desk, 'one', 'two', 'three')
    desk.close()
    later = project_backup_path(path)
    assert sealed.decode(later.read_bytes())['cues'][0]['text'] == 'two'
    path.write_bytes(desk.saves[0])
    assert store.newer_backup(path) == later
    desk._sit(load_project(path))
    saved(desk, 'four')
    kept = list(path.parent.glob(later.name + '.newer-*'))
    assert [sealed.decode(copy.read_bytes())['cues'][0]['text'] for copy in kept] == ['two']
    assert store.newer_backup(path) is None and words(load_project(path))[0] == 'four'


def test_the_whole_part_of_a_damaged_file_is_offered(desk):
    """RS-5, RS-8: with the backup gone as well there was no way out, though all but the last save was whole."""
    from twobyteasr.exports.subtitle_rescue import read_rescue_input
    path = saved(desk, 'one', 'two', 'three')
    desk.close()
    project, _raw, _domain, notes = read_rescue_input(path)
    assert words(project)[0] == 'three' and not notes
    path.write_bytes(path.read_bytes()[:-10])
    project_backup_path(path).unlink()
    assert damaged_project.state(path) == 'damaged'
    found = damaged_project.newest_readable(path)
    assert (found.path, found.kind, words(found.project)[0]) == (path.resolve(), damaged_project.WHOLE_PART, 'two')
    project, _raw, _domain, notes = read_rescue_input(path)
    assert words(project)[0] == 'two' and notes
    aside = damaged_project.put_back(path, found)
    assert words(load_project(path))[0] == 'two' and aside.read_bytes() == desk.saves[-1][:-10]


def test_a_recovery_point_that_went_bad_is_written_again(desk):
    """RS-6: every later autosave of the session failed."""
    saved(desk, 'one')
    desk.push(lambda project: retype(project, 0, 'two'))
    point = recovery(desk, 100)
    point.write_bytes(point.read_bytes()[:-10])
    desk.push(lambda project: retype(project, 0, 'three'))
    assert recovery(desk, 200) == point
    assert sealed.decode(point.read_bytes())['cues'][0]['text'] == 'three'


def test_a_project_that_went_bad_on_disk_is_a_conflict(desk):
    """RS-6: Ctrl+S failed for ever, and never offered a copy under another name."""
    from twobyteasr.projects.project_disk import SaveConflictError
    path = saved(desk, 'one', 'two')
    raw = bytearray(path.read_bytes())
    raw[-50] ^= 1
    path.write_bytes(raw)
    desk.project._studio_disk_version = None
    with pytest.raises(SaveConflictError):
        saved(desk, 'three')
    assert path.read_bytes() == raw


def seal(raw, **more):
    """The same project as a later version might write it: one more frame with these entries in its directory."""
    index, blocks, chain, _end = sealed._scan(raw)
    encoder = store._Encoder(blocks)
    index = {key: value for key, value in index.items() if key != 'blocks'}
    for name, value in more.items():
        if name == 'fields':
            index['fields'] = dict(index['fields'], **{key: encoder.put(item) for key, item in value.items()})
        else:
            index[name] = {key: encoder.put(item) for key, item in value.items()} if isinstance(value, dict) else value
    return raw + encoder.frame(index, chain)


def test_a_later_version_is_told_from_damage(desk):
    """RS-9: a newer file was called damaged and an old save offered in its place."""
    path = saved(desk, 'one', 'two')
    desk.close()
    raw = path.read_bytes()
    for newer in (seal(raw, min_reader=sealed.READER + 1), b'2BYTES02' + raw[8:],
                  json.dumps(dict(schema_version=2, cues=[])).encode()):
        path.write_bytes(newer)
        assert damaged_project.state(path) == 'newer'
        with pytest.raises(ValueError):
            load_project(path)
    with pytest.raises(sealed.NewerProject):
        sealed.decode(seal(raw, min_reader=sealed.READER + 1))
    path.write_bytes(seal(raw, min_reader=sealed.READER))
    assert words(load_project(path))[0] == 'two'


def test_pending_macro_cannot_become_a_recovery_point(desk):
    from twobyteasr.projects.unified_background import capture_recovery
    from twobyteasr.projects.studio_save import capture_manual_save
    saved(desk, 'one')
    old = desk.session.head
    desk.stack.beginMacro('edit together')
    try:
        desk.push(lambda project: retype(project, 0, 'pending'))
        assert words(desk.project)[0] == 'pending' and desk.session.head == old
        for capture in (capture_recovery, capture_manual_save):
            with pytest.raises(RuntimeError, match='事务提交前'):
                capture(desk.page, desk.project, 2)
    finally:
        desk.stack.endMacro()
    assert desk.session.head != old
    point = recovery(desk, 3)
    assert words(load_project(point))[0] == 'pending'


def test_later_frame_is_not_a_torn_append(desk):
    first = saved(desk, 'one').read_bytes()
    both = saved(desk, 'two').read_bytes()
    assert both.startswith(first)
    header = b'2BYTES02' + both[len(first) + 8:-32]
    newer = first + header + sha256(first[-32:] + header).digest()
    with pytest.raises(sealed.NewerProject):
        sealed.decode(newer)
    assert sealed.complete_part(newer) is None
    assert sealed.complete_part(both[:-1]) == first


@pytest.mark.parametrize('version', ['header', 'min_reader'])
def test_newer_recovery_is_never_rewritten_as_damaged(desk, version):
    saved(desk, 'one')
    point = recovery(desk, 100)
    old = point.read_bytes()
    newer = b'2BYTES02' + old[8:] if version == 'header' else seal(old, min_reader=2)
    point.write_bytes(newer)
    with pytest.raises(sealed.NewerProject):
        recovery(desk, 200)
    assert point.read_bytes() == newer


def test_copy_does_not_replace_a_file_created_just_before_publication(desk, monkeypatch):
    from twobyteasr.projects import project_disk
    from twobyteasr.projects.unified_background import capture_background
    saved(desk, 'one')
    target = desk.path.with_name('copy.2byteproj')
    background = capture_background(desk.page, desk.project, 2, storage=True)
    request = SimpleNamespace(kind='formal', revision=background.resolve(), path=target)
    before = project_disk.before_replace

    def race(temporary, path):
        before(temporary, path)
        path.write_bytes(b'another writer')

    monkeypatch.setattr(project_disk, 'before_replace', race)
    with project_disk.writing(target, None, exclusive=True) as ticket:
        with pytest.raises(FileExistsError):
            store.save(background, request, ticket)
    assert target.read_bytes() == b'another writer'


def test_first_checkpoint_retains_unknown_json_fields(desk):
    path = saved(desk, 'one')
    desk.close()
    payload = sealed.decode(path.read_bytes())
    payload['future'] = {'wide_integer': 1 << 82}
    path.write_text(json.dumps(payload), encoding='utf8')
    desk._sit(load_project(path))
    saved(desk, 'two')
    assert sealed.decode(path.read_bytes())['future'] == payload['future']


@pytest.mark.parametrize('exclusive', [True, False])
def test_copy_carries_extensions_from_opened_version(desk, exclusive):
    from twobyteasr.diagnostics.save_trace import SaveTrace
    from twobyteasr.projects.persistence_queue import SaveRequest, queue_for
    from twobyteasr.projects.unified_background import capture_background
    path = saved(desk, 'one')
    desk.close()
    old = path.read_bytes()
    path.write_bytes(seal(old, fields=dict(mood='happy'), weather=dict(monday='rain')))
    desk._sit(load_project(path))
    # A second reader must obtain the extensions from the cached project, too.
    desk.reopen()
    desk.push(lambda project: retype(project, 0, 'my edit'))
    other = seal(old, fields=dict(mood='angry'), weather=dict(monday='sun'))
    path.write_bytes(other)
    target = path.with_name('copy.2byteproj')
    background = capture_background(desk.page, desk.project, 2, storage=True)
    outcomes = []
    queue_for(desk.page).submit(SaveRequest('formal', background, target, SaveTrace(),
                                            exclusive=exclusive), outcomes.append)
    pump(6, until=lambda: bool(outcomes))
    assert outcomes and outcomes[0].error is None, outcomes
    assert path.read_bytes() == other
    assert words(load_project(target))[0] == 'my edit'
    raw = target.read_bytes()
    assert sealed.decode(raw)['mood'] == 'happy'
    index, blocks, *_ = sealed._scan(raw)
    key = index['weather']['monday']
    start, size, count = blocks[key]
    assert json.loads(sealed.unpack(raw[start:start + size], count, key)) == 'rain'


@pytest.mark.parametrize('again', ['appended', 'written whole'])
def test_what_a_later_version_added_stays_in_the_file(desk, monkeypatch, again):
    """RS-9: opened and saved here, the additions were gone without a word."""
    path = saved(desk, 'one')
    desk.close()
    path.write_bytes(seal(path.read_bytes(), fields=dict(mood='happy'), weather=dict(monday='rain', tuesday=[1, 2])))
    desk._sit(load_project(path))
    if again == 'written whole':
        os.link(path, path.with_name('linked'))
    saved(desk, 'two', 'three')
    raw = path.read_bytes()
    index, blocks, _chain, _end = sealed._scan(raw)

    def read(key):
        start, size, count = blocks[key]
        return json.loads(sealed.unpack(raw[start:start + size], count, key))
    assert read(index['fields']['mood']) == 'happy'
    assert {day: read(key) for day, key in index['weather'].items()} == dict(monday='rain', tuesday=[1, 2])
    assert words(load_project(path))[0] == 'three'


def test_what_killed_programs_left_is_removed(tmp_path):
    """RS-10, FI-8: a copy as large as the project stayed for every program that was killed."""
    from twobyteasr.projects.unified_document import _tidy_home
    from twobyteasr.storage.temporary_file import beside, sweep
    gone = subprocess.Popen([sys.executable, '-c', ''])
    gone.wait()
    for pid in (gone.pid, os.getpid()):
        (tmp_path/f'studio-ticket-{pid}-abc').mkdir()
        (tmp_path/f'document-{pid}-abc').mkdir()
        (tmp_path/f'document-{pid}-abc'/'base.2byteproj').write_bytes(b'x')
    log = tmp_path/'rust-transactions.jsonl'
    log.write_bytes(b'x' * (9 << 20))
    (tmp_path/'studio-ticket-unknown').mkdir()
    _tidy_home(log)
    assert {p.name for p in tmp_path.glob('studio-ticket-*')} == {f'studio-ticket-{os.getpid()}-abc', 'studio-ticket-unknown'}
    assert [p.name for p in tmp_path.glob('document-*')] == [f'document-{os.getpid()}-abc']
    assert not log.exists() and (tmp_path/'rust-transactions.previous.jsonl').exists()
    names = []
    for _ in range(2):
        handle, name = beside(tmp_path/'film.2byteproj')
        os.close(handle)
        names.append(Path(name))
    old = time.time() - 100_000
    os.utime(names[0], (old, old))
    (tmp_path/'.2byte-notes.tmp').write_text('mine')
    os.utime(tmp_path/'.2byte-notes.tmp', (old, old))
    sweep(tmp_path)
    assert [name.exists() for name in names] == [False, True] and (tmp_path/'.2byte-notes.tmp').exists()


def test_a_full_disk_is_named():
    """FI-7: the status line only said that it failed."""
    from twobyteasr.projects.studio_save import _why_not_saved
    assert '磁盘已满' in _why_not_saved(OSError(28, 'No space left on device'))
    assert '占用' in _why_not_saved(OSError(0, 'used by another process', 'x', 32) if sys.platform == 'win32' else SimpleNamespace(winerror=32))
    assert '不能写入' in _why_not_saved(PermissionError(13, 'denied'))
    assert 'Ctrl+S' in _why_not_saved(ValueError('x'))


def test_the_request_log_never_holds_the_window(tmp_path):
    """Opening it took 0.4 s on a busy disk, at every edit (2026-12-26)."""
    from twobyteasr.projects import request_log

    class Slow:
        def __init__(self, path):
            self.path = path

        def open(self, *args, **values):
            time.sleep(.3)
            return self.path.open(*args, **values)
    slow, other = Slow(tmp_path/'slow.jsonl'), tmp_path/'nowhere'/'other.jsonl'
    began = time.perf_counter()
    for number in range(50):
        request_log.write(slow, f'{number}\n')
        request_log.write(other, 'lost\n')
    assert time.perf_counter() - began < .15
    assert request_log.flush(10)
    assert slow.path.read_text('utf8').split() == [str(number) for number in range(50)]
    # An old caption file goes the same way; one the player still reads stays, and nothing else is lost by it.
    old, held = tmp_path/'old.ass', tmp_path/'held.ass'
    old.write_text('x'), held.write_text('x')
    with held.open() as _reader:
        request_log.run(held.unlink)
        request_log.run(old.unlink)
        request_log.write(slow, 'after\n')
        assert request_log.flush(10)
    assert not old.exists() and slow.path.read_text('utf8').endswith('after\n')


@pytest.mark.parametrize('alter_body', [False, True])
def test_torn_seal_never_acknowledges_an_older_save_or_replaces_edited_bytes(desk, alter_body):
    saved(desk, 'one')
    point = recovery(desk, 100)
    partial = bytearray(point.read_bytes()[:-10])
    if alter_body:
        partial[-39] ^= 1
    point.write_bytes(partial)
    with pytest.raises(OSError, match='更改' if alter_body else '较新的恢复文件'):
        recovery(desk, 200 if alter_body else 99)
    assert point.read_bytes() == partial
