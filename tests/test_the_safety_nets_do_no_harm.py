"""What a second reader found wrong with the protections of 2026-12-25 themselves, each one tried in both versions."""
import json
import os
from pathlib import Path
import time
import wave

import pytest

from twobyteasr.storage import kept_copy


@pytest.fixture
def root(tmp_path, monkeypatch):
    from twobyteasr import runtime_paths
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(runtime_paths, 'user_data_root', lambda *_a: tmp_path / 'data')
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda *_a: tmp_path / 'studio')
    return tmp_path


# ---- the attachments kept on this computer
def _with_evidence(root):
    from twobyteasr.projects.studio_project import save_project
    from tests.test_project_recovery_inspection import fixture
    path, project, candidate = fixture(root)
    candidate.unlink()
    project.asr_evidence = {'segments': [f'{n} ' + '字' * 60 for n in range(900)]}
    save_project(project, path)
    return path


def _kept(root):
    folder = root / 'studio' / 'evidence-kept'
    return sorted(folder.rglob('*.json.gz')) if folder.is_dir() else []


def _wait(condition):
    for _ in range(150):
        if condition():
            return True
        time.sleep(.02)
    return False


def test_reading_a_project_keeps_nothing_and_closing_it_leaves_nothing(root):
    from twobyteasr.projects import recognition_evidence_store as store
    from twobyteasr.projects.studio_project import load_project
    path = _with_evidence(root)
    project = load_project(path)                            # the library, a check, an export
    assert not _kept(root) and not any(thread.name == 'evidence-kept' for thread in __import__('threading').enumerate())
    store.keep_while_open(project)
    assert _wait(lambda: _kept(root))
    store.let_go(project.project_id, path)
    assert not _kept(root)


def test_a_recovery_point_keeps_what_it_needs(root):
    from twobyteasr.projects import recognition_evidence_store as store
    from twobyteasr.projects.studio_project import load_project, save_autosave
    path = _with_evidence(root)
    project = load_project(path)
    store.keep_while_open(project)
    assert _wait(lambda: _kept(root))
    save_autosave(project, path)
    store.let_go(project.project_id, path)
    assert _kept(root)


def test_closing_never_removes_the_last_copy_of_an_attachment(root):
    """A clean-up tool took the files beside an open project; nothing was changed, and it was closed."""
    from twobyteasr.projects import recognition_evidence_store as store
    from twobyteasr.projects.studio_project import load_project, save_project
    project = load_project(_with_evidence(root))
    path = root / 'drive' / 'film.2byteproj'
    path.parent.mkdir()
    save_project(project, path)
    project = load_project(path)
    assert project.asr_evidence                             # the window has read it already
    store.keep_while_open(project)
    assert _wait(lambda: _kept(root))
    for beside in path.parent.glob('recognition_evidence.*.json.gz'):
        beside.unlink()
    store.let_go(project.project_id, path)
    assert load_project(path).asr_evidence['segments'] and not _kept(root)
    # The drive is away: nothing can be put back, so the copy stays.
    store.keep_while_open(load_project(path))
    assert _wait(lambda: _kept(root))
    path.parent.rename(root / 'away')
    store.let_go(project.project_id, path)
    assert _kept(root)


def test_a_second_program_does_not_take_the_copy_of_the_first(root):
    import os
    from twobyteasr.projects import recognition_evidence_store as store
    from twobyteasr.projects.studio_project import load_project
    path = _with_evidence(root)
    project = load_project(path)
    folder = root / 'studio' / 'evidence-kept'
    running, killed = folder / store._kept_name(project.project_id, os.getppid()), folder / store._kept_name(project.project_id, 4294967)
    for other in (running, killed):
        other.mkdir(parents=True)
        (other / 'recognition_evidence.x.json.gz').write_bytes(b'x')
    store.keep_while_open(project)
    assert _wait(lambda: len(_kept(root)) == 3)
    store.let_go(project.project_id, path)
    assert [kept.parent for kept in _kept(root)] == [running]


def test_the_last_good_save_can_be_put_back_with_its_attachments(root):
    from twobyteasr.projects import damaged_project
    from twobyteasr.projects.studio_project import load_project, save_autosave
    from tests.test_project_recovery_inspection import fixture
    path, project, candidate = fixture(root)
    candidate.unlink()
    for _ in range(3):
        project.asr_evidence = {'segments': [os.urandom(1 << 20).hex() for _ in range(6)]}
        save_autosave(project, path)                    # recognised, not saved yet: these attachments are beside no project
        path.write_bytes(b'\0' * 5000)
        damaged_project.put_back(path, damaged_project.newest_readable(path))
        assert load_project(path).asr_evidence['segments'] == project.asr_evidence['segments']


# ---- 不保存
def test_what_was_thrown_away_does_not_come_back_from_the_other_place(root, monkeypatch):
    import shutil
    from types import SimpleNamespace
    from tests.test_project_recovery_inspection import fixture
    from twobyteasr.projects import studio_project as module
    from twobyteasr.projects.project_dirty_guard import DirtyGuardChoice, ProjectDirtyGuard
    from twobyteasr.projects.project_read_cache import identity
    monkeypatch.setattr(module, '_isolated_recovery', lambda: False)        # a preview keeps to one place
    path, official, newer = fixture(root)
    older = root / 'studio' / 'autosaves' / newer.name
    if older == newer:
        older = path.parent / 'autosave' / newer.name
    older.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(newer, older)
    vars(official)['_loaded_recovery_source'] = newer, identity(newer), module.autosave_effective_mtime_ns(newer)
    page = SimpleNamespace(project=official, project_path=path, undo_stack=SimpleNamespace(isClean=lambda: False), _autosave_session_id='another',
                           _recovered_autosave_pending=True)
    assert ProjectDirtyGuard(page).confirm('退出', choice_provider=lambda _a: DirtyGuardChoice.DISCARD)
    assert not newer.exists() and not older.exists()


# ---- 知识库
def test_one_damaged_letter_costs_one_letter(root):
    from twobyteasr.glossary import knowledge_base as notes
    path = root / 'host' / 'a.md'
    path.parent.mkdir()
    words = '# 我的主播\n\n## 术语\n- 兔白字幕软件\n- 原神角色\n'
    raw = words.encode()
    for damaged in (raw[:-3], raw.replace('软'.encode(), '软'.encode()[:2]), raw + b'\xff'):
        path.write_bytes(damaged)
        assert '我的主播' in notes.read(path) and '兔白字幕' in notes.read(path)
        for _ in range(2):
            notes._atomic_write(path, notes.read(path))
        assert any(found.read_bytes() == damaged for found in path.parent.glob('a.md.damaged-*'))
    for encoding in ('gb18030', 'utf-16', 'utf-8', 'utf-8-sig'):
        path.write_bytes(words.encode(encoding))
        assert notes.read(path) == words


# ---- 配音
def _riff(form, body, extra=b''):
    fmt = form.to_bytes(2, 'little') + (1).to_bytes(2, 'little') + (24000).to_bytes(4, 'little') + (96000).to_bytes(4, 'little') + b'\4\0\x20\0' + extra
    chunks = b'fmt ' + len(fmt).to_bytes(4, 'little') + fmt + b'LIST' + (3).to_bytes(4, 'little') + b'abc\0' + b'data' + len(body).to_bytes(4, 'little') + body
    return b'RIFF' + (4 + len(chunks)).to_bytes(4, 'little') + b'WAVE' + chunks


def test_a_paid_clip_in_any_wav_format_is_whole(root):
    from twobyteasr.media.dubbing import whole_clip
    clip = root / 'a.wav'
    with wave.open(str(clip), 'wb') as writer:
        writer.setparams((1, 2, 24000, 0, 'NONE', ''))
        writer.writeframes(b'\1\0' * 24000)
    assert whole_clip(clip)
    clip.write_bytes(clip.read_bytes()[:20000])
    assert not whole_clip(clip)
    for form, extra in ((3, b''), (0xfffe, b'\x16\0' + b'\0' * 22), (7, b'\0\0')):         # float, extensible, mu-law
        clip.write_bytes(_riff(form, b'\1\0' * 9000, extra))
        assert whole_clip(clip), form
        clip.write_bytes(clip.read_bytes()[:-1000])
        assert not whole_clip(clip), form
    clip.write_bytes(b'ID3' + b'\1' * 5000)
    assert whole_clip(clip)                                 # an MP3 under this name
    clip.write_bytes(b'\0' * 5000)
    assert not whole_clip(clip)


def test_old_takes_go_only_when_nothing_leads_to_them(root):
    from types import SimpleNamespace
    from twobyteasr.media.dubbing import _TAKES_HERE, drop_old_takes
    folder, takes = root / 'film.dub', ['%012x' % n for n in range(6)]
    folder.mkdir()
    (root / 'backup').mkdir()
    (root / 'film.2byteproj').write_text(json.dumps({'media': f'dub-{takes[0]}.wav'}), 'utf-8')
    (root / 'backup' / 'film.previous.2byteproj').write_text(json.dumps({'media': f'dub-{takes[1]}.wav'}), 'utf-8')
    names = [folder / f'{kind}-{take}.wav' for take in takes for kind in ('dub', 'bed-ducked')]
    for path in (*names, folder / 'dub.wav', folder / 'mine.wav'):
        path.write_bytes(b'x')
        os.utime(path, (time.time() - 3 * 86400,) * 2)
    os.utime(folder / f'dub-{takes[4]}.wav')                                                # another window made it today
    os.utime(folder / f'bed-ducked-{takes[4]}.wav')
    pool = SimpleNamespace(media_pool=[SimpleNamespace(canonical_source=str(folder / f'dub-{takes[2]}.wav'))])
    now = folder / f'dub-{takes[3]}.wav'
    os.utime(now)
    _TAKES_HERE.add(takes[3])
    try:
        (root / 'other.2byteproj').write_bytes(b'2BYTES01\1\2')                             # nobody knows what this one names
        drop_old_takes(now, pool)
        assert all(path.exists() for path in names)
        (root / 'other.2byteproj').unlink()
        drop_old_takes(now, pool)
    finally:
        _TAKES_HERE.discard(takes[3])
    assert [path.name for path in names if not path.exists()] == [f'dub-{takes[5]}.wav', f'bed-ducked-{takes[5]}.wav']
    assert (folder / 'dub.wav').exists() and (folder / 'mine.wav').exists()


# ---- 导出字幕
def test_a_failed_export_gives_the_users_file_its_name_back(root, monkeypatch):
    from twobyteasr.exports import own_exports
    target, candidate = root / 'mine.srt', root / 'new.tmp'
    target.write_text('我改了三小时', 'utf-8')
    candidate.write_text('new', 'utf-8')
    real = own_exports.replace_atomic
    monkeypatch.setattr(own_exports, 'replace_atomic', lambda a, b: (_ for _ in ()).throw(PermissionError(13, 'scanner')) if Path(b) == target else real(a, b))
    with pytest.raises(OSError):
        own_exports.publish(candidate, target)
    assert target.read_text('utf-8') == '我改了三小时' and len(list(root.glob('mine*'))) == 1


def test_a_very_long_film_name_can_be_exported_beside_the_users_file(root):
    from twobyteasr.exports import own_exports
    room = 250 - len(str(root))
    for ending in ('甲', '乙'):
        target, candidate = root / ('v' * (room - 6) + ending + '.srt'), root / 'new.tmp'
        target.write_text('mine' + ending, 'utf-8')
        candidate.write_text('new', 'utf-8')
        kept = own_exports.publish(candidate, target)
        assert kept.read_text('utf-8') == 'mine' + ending and target.read_text('utf-8') == 'new'


# ---- 用户要它消失的
def test_cleared_chats_and_downloads_leave_nothing(root, monkeypatch):
    from twobyteasr.app import bunny_memory as bunny
    monkeypatch.setattr(bunny, 'store_path', lambda: root / 'bunny' / 'memory.json')
    for clear in (lambda: bunny.clear_chat('film'), bunny.clear_chats):
        chat = bunny._chat_path('film')
        chat.parent.mkdir(parents=True, exist_ok=True)
        chat.write_text('{"items": [["user", "我的私事', 'utf-8')
        bunny.save_chat('film', [('user', '新的')])
        assert list(chat.parent.glob('*.damaged-*'))
        clear()
        assert not list(chat.parent.iterdir())

    from twobyteasr.media.link_queue import DownloadQueue
    queue = DownloadQueue(root / 'queue.json', engine=object())
    try:
        with queue._condition:
            queue.tasks.update({str(n): dict(task_id=str(n), state='imported', url='https://example.test/' + 'x' * 40) for n in range(40)})
            queue._save()
        queue.clear_finished()
        assert not [path.name for path in root.iterdir() if path.is_file() and b'example.test' in path.read_bytes()]
    finally:
        queue.close()


def test_a_deleted_habit_does_not_come_back_with_the_copy(root):
    from twobyteasr.glossary import memory_copies
    from twobyteasr.glossary.adaptive_memory import Store
    path = root / 'memory.sqlite3'
    with Store(path) as store:
        store.configure({'mode': 'auto'})
        for number, (source, target) in enumerate((('灵误', '灵石'), ('原身', '原神'))):
            with store.transaction() as db:
                db.execute("INSERT INTO rules(id,source,target,kind,scope,created,updated) VALUES(?,?,?,'term','{}',1,1)", (str(number), source, target))
        assert memory_copies.copy_today(store.db, path)
        older = path.with_name(path.name + '.copy-20200101')
        older.write_bytes(memory_copies.copies(path)[0].read_bytes())
        store.manage(['0'], 'delete')
        store.configure({'mode': 'off'})
        assert not older.exists() and len(memory_copies.copies(path)) == 1
    for suffix in ('', '-wal', '-shm'):
        Path(str(path) + suffix).unlink(missing_ok=True)
    with Store(path) as store:
        assert store.settings()['mode'] == 'off'
        assert [row[0] for row in store.db.execute('SELECT source FROM rules')] == ['原身']
        store.manage(['1'], 'delete')
        assert not memory_copies.copies(path)               # nothing left to keep


# ---- small ones
def test_the_saved_translation_is_the_later_word(root, monkeypatch):
    from twobyteasr.subtitle_rules import recognition_translation as module
    cache = root / 'cache.json'
    monkeypatch.setattr(module, 'cache_path', lambda: cache)
    cache.write_text(json.dumps({'k': '新译文'}), 'utf-8')
    cache.with_name(Path(module.CACHE_FILE).stem + '.run-1-a.jsonl').write_text(json.dumps({'k': '旧译文', 'only here': 'x'}), 'utf-8')
    assert module.load_cache() == {'k': '新译文', 'only here': 'x'}


def test_a_download_list_gone_with_a_damaged_copy_opens_empty(root):
    from twobyteasr.media.link_queue import DownloadQueue
    kept_copy.good_path(root / 'queue.json').write_bytes(b'\0' * 200)
    queue = DownloadQueue(root / 'queue.json', engine=object())
    try:
        assert queue.tasks == {}
    finally:
        queue.close()
