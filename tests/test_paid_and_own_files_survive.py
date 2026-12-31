"""2026-12-25: what cost money, and files the user made in other programs."""
import json
import os
from pathlib import Path

import pytest

from tests.test_subtitle_translation import make_project


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'data'))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setattr('tempfile.gettempdir', lambda: str(tmp_path / 'temp'))
    return tmp_path


def export(folder, project, formats=frozenset({'srt', 'ass'})):
    from twobyteasr.exports.studio_subtitle_export import SubtitleExportOptions, export_subtitle_artifacts
    return export_subtitle_artifacts(project, folder, 'film', SubtitleExportOptions(formats=formats))


def test_an_export_never_replaces_a_file_the_user_wrote(root):
    folder = root / 'out'
    folder.mkdir()
    (folder / 'film.ass').write_text('hours of work', 'utf-8')
    first = export(folder, make_project(['一', '二'], language='zh'))
    kept, = [a.kept for a in first if a.kept]
    assert kept.read_text('utf-8') == 'hours of work' and '原来的' in kept.name
    assert not [a.kept for a in export(folder, make_project(['一', '三'], language='zh')) if a.kept]      # our own file is replaced
    srt = folder / 'film.srt'
    srt.write_text(srt.read_text('utf-8') + '\n9\n00:01:00,000 --> 00:01:01,000\n我自己加的\n', 'utf-8')
    again, = [a.kept for a in export(folder, make_project(['一', '四'], language='zh')) if a.kept]
    assert '我自己加的' in again.read_text('utf-8') and '四' in srt.read_text('utf-8')
    assert not [a.kept for a in export(folder, make_project(['一', '四'], language='zh')) if a.kept]


def test_answers_of_a_run_are_on_the_disk_while_it_goes_on(root, monkeypatch):
    from twobyteasr.subtitle_rules import recognition_translation as module
    module.save_cache({'old': {'text': '旧'}})
    cache = module.load_cache()
    run = module.KeptAnswers(cache)
    for n in range(3):
        cache[f'k{n}'] = {'text': f'译{n}'}
        run.keep(cache)
    run.path.open('a', encoding='utf-8').write('{"k3": {"te')              # killed in the middle of the next line
    assert module.load_cache() == cache                                    # what the next start sees
    module.save_cache({'other': 1})                                        # another window saves: this run is still going
    assert run.path.is_file() and module.load_cache() == {**cache, 'other': 1}
    monkeypatch.setattr(module, '_running', lambda _path: False)           # and later, when its program is gone
    module.save_cache({})
    assert not run.path.exists() and json.loads(module.cache_path().read_text('utf-8')) == {**cache, 'other': 1}


def test_a_held_cache_is_not_written_over(root, monkeypatch):
    from twobyteasr.subtitle_rules import recognition_translation as module
    module.save_cache({f'k{n}': n for n in range(50)})
    real = Path.read_bytes
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'read_bytes', lambda self: (_ for _ in ()).throw(PermissionError(13, 'held')) if self == module.cache_path() else real(self))
        patch.setattr('time.sleep', lambda _s: None)
        with pytest.raises(OSError):
            module.save_cache({'new': 1})
    assert len(module.load_cache()) == 50
    cut = module.cache_path().read_bytes()[:300]
    module.cache_path().write_bytes(cut)
    module.save_cache({'new': 1})
    aside, = module.cache_path().parent.glob(module.cache_path().name + '.damaged-*')
    assert aside.read_bytes() == cut and module.load_cache() == {'new': 1}


def test_half_a_dubbed_line_is_made_again(root):
    import wave
    from twobyteasr.media import dubbing
    whole = root / 'a.wav'
    with wave.open(str(whole), 'wb') as clip:
        clip.setnchannels(1), clip.setsampwidth(2), clip.setframerate(24000), clip.writeframes(b'\1\0' * 48000)
    assert dubbing.whole_clip(whole)
    whole.write_bytes(whole.read_bytes()[:30000])
    assert not dubbing.whole_clip(whole)
    (root / 'b.mp3').write_bytes(b'ID3' + b'x' * 500)
    assert dubbing.whole_clip(root / 'b.mp3')


def test_the_list_of_downloads_comes_back(root):
    from twobyteasr.media.link_queue import DownloadQueue
    path = root / 'queue.json'
    task = dict(task_id='a', state='imported', url='u', directory='d')
    path.write_text(json.dumps(dict(version=1, tasks=[task])), 'utf-8')
    queue = DownloadQueue(path)
    assert [t['task_id'] for t in queue.snapshots()] == ['a']
    queue.close() if hasattr(queue, 'close') else None
    path.write_bytes(b'')
    again = DownloadQueue(path)
    assert [t['task_id'] for t in again.snapshots()] == ['a']
    again.close() if hasattr(again, 'close') else None


def test_the_users_changes_are_not_emptied_by_a_held_file(root, monkeypatch):
    from twobyteasr.app import user_overlay as module
    monkeypatch.setattr(module, 'root', lambda: root)
    kind = sorted(module.KINDS)[0]
    module.store_path().write_text(json.dumps(dict(module._empty(), entries=[{'id': f'u{n}', 'kind': kind} for n in range(9)])), 'utf-8')
    before, real = module.store_path().read_bytes(), Path.read_bytes
    with monkeypatch.context() as patch:
        patch.setattr(Path, 'read_bytes', lambda self: (_ for _ in ()).throw(PermissionError(13, 'held')) if self == module.store_path() else real(self))
        patch.setattr('time.sleep', lambda _s: None)
        assert module.load()['entries'] == []
        module.mark_seen_version('9.9')
    assert module.store_path().read_bytes() == before
    with pytest.raises(OSError):
        module._write(module._empty())                                     # defaults taken while it was held
    assert module.store_path().read_bytes() == before


def test_evidence_beside_a_project_that_went_away_is_still_here(root, monkeypatch):
    from twobyteasr.projects import recognition_evidence_store as store
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda *_a: root / 'studio')
    folder = root / 'stick'
    folder.mkdir()
    value = {'segments': ['x' * 100] * 900}
    ref = store.write_blob(folder, value)
    store.keep_here('project-1', {'asr_evidence': folder}, {'asr_evidence': ref})
    for _ in range(100):
        if store._kept_copy(ref):
            break
        __import__('time').sleep(.02)
    blob = folder / ref['file']
    raw = blob.read_bytes()
    blob.unlink()
    assert store.read_field(folder, ref) == value
    elsewhere = root / 'elsewhere'
    elsewhere.mkdir()
    assert store.EvidenceRef(folder, store.encoded(ref)).publish(elsewhere / 'film.2byteproj') == ref
    assert (elsewhere / ref['file']).read_bytes() == raw
    store.ensure_available(folder / 'film.2byteproj', 'project-1', {'asr_evidence': ref})                # opening puts it back
    assert blob.read_bytes() == raw
    for n in range(25):
        store.keep_here(f'later-{n}', {'asr_evidence': folder}, {'asr_evidence': ref})
        os.utime(root / 'studio' / 'evidence-kept' / store._kept_name(f'later-{n}'), ns=(10 ** 18 + n, 10 ** 18 + n))
        store._OPEN_HERE.discard(store._kept_name(f'later-{n}'))                                      # that program was killed
    names = {path.name for path in (root / 'studio' / 'evidence-kept').iterdir()}
    assert len(names) <= store.KEPT_PROJECTS + 2 and store._kept_name('project-1') in names           # still open: never pushed out


def test_every_cover_keeps_its_draft(root):
    from twobyteasr.cover.cover_library import CoverLibrary
    library = CoverLibrary(root / 'covers')
    for cover, last in (('one', 3), ('two', 5)):
        for n in range(1, last + 1):
            library.save_draft(f'{cover}-{n}'.encode(), kind='2bytecover', document=cover, filename=f'{cover}.2bytecover')
    assert [(library.root / row['file']).read_bytes() for row in library.drafts()] == [b'two-5', b'one-3']
    assert (library.root / library.draft()['file']).read_bytes() == b'two-5'
    for n in range(20):
        library.save_draft(b'x', kind='2bytecover', document=f'many-{n}')
    assert len(list(library.root.glob('draft-*.*'))) <= library.DRAFTS + 2 >= len(list(library.root.glob('about-*')))


def test_a_second_dub_leaves_the_first_one_for_undo(root):
    from types import SimpleNamespace
    from twobyteasr.media import dubbing
    from tests.test_dubbing import tone
    line = SimpleNamespace(speaker_id='S1', text='你好', start_ms=0, end_ms=900, next_ms=1000)
    asked = []

    def synth(_settings, text, _voice, target):
        asked.append(text)
        return tone(target, .4)
    settings, voices = SimpleNamespace(engine='x', url='', model='', speed=1., extra={}), {'S1': SimpleNamespace(name='a')}
    paid = root / 'old.dub' / 'clips'
    paid.mkdir(parents=True)
    from unittest.mock import patch
    with patch.object(dubbing, 'clip_key', lambda line, voice, _s: f'{voice.name}-{line.text}'):
        dubbing.synthesize_lines([line], voices, settings, paid, synth=synth)
        clips, _failures = dubbing.synthesize_lines([line], voices, settings, root / 'new.dub' / 'clips', synth=synth, also=[paid])
    assert asked == ['你好'] and clips[0][1].parent == paid        # saved under another name: not paid for twice
