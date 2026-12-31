"""2026-12-25: a recovery point that was written has to be found again, and one odd value must not stop it being written."""
import datetime
import json
import os
from pathlib import Path
import time

import pytest

from tests.test_subtitle_translation import make_project
from twobyteasr.projects import studio_project as module
from twobyteasr.projects import recognition_evidence_store as evidence
from twobyteasr.projects.studio_revisions import StudioRevisionStore


@pytest.fixture
def place(tmp_path, monkeypatch):
    monkeypatch.setattr(module, 'studio_data_root', lambda *_a: tmp_path / 'studio')
    folder = tmp_path / 'film'
    folder.mkdir()
    return folder


def saved(folder, texts=('第一句', '第二句')):
    project = make_project(list(texts), language='zh')
    path = module.save_project(project, folder / 'film.2byteproj')
    os.utime(path, ns=(time.time_ns() - 10 ** 10,) * 2)
    return module.load_project(path), path


def autosave(project, path, session='s1', generation=1):
    return module.save_autosave_revision(StudioRevisionStore(project).refresh_persistence(generation), path, session_id=session)[0]


def test_what_was_written_here_while_the_drive_was_away_is_offered(place):
    project, path = saved(place)
    project.cues[0].text = '断线时改的'
    with module._autosaves_on_this_computer():
        kept = autosave(project, path)
    (place / 'autosave').mkdir()                       # every recognised project has this folder
    assert kept.parent == module._local_autosaves() and module.recoverable_autosave(path) == kept
    assert module.session_recovery_points(project.project_id, path, 's1') == [kept]


def test_a_full_or_read_only_drive_gets_its_recovery_point_on_this_computer(place, monkeypatch):
    project, path = saved(place)
    (place / 'autosave').mkdir()
    project.cues[0].text = '磁碟满了还在改'
    real = module._atomic_json_blob_write

    def full(target, *args, **kwargs):
        if Path(target).parent.name == 'autosave':
            raise OSError(28, 'No space left on device')
        return real(target, *args, **kwargs)
    monkeypatch.setattr(module, '_atomic_json_blob_write', full)
    kept = autosave(project, path)
    assert kept.parent == module._local_autosaves()
    assert module.load_project(module.recoverable_autosave(path)).cues[0].text == '磁碟满了还在改'
    monkeypatch.setattr(module, '_atomic_json_blob_write', lambda *_a, **_k: (_ for _ in ()).throw(OSError(28, 'full')))
    with pytest.raises(OSError):
        autosave(project, path, generation=2)


def test_an_unreadable_recovery_point_is_named_not_skipped(place):
    project, path = saved(place)
    project.cues[0].text = '当掉前改的'
    newest = autosave(project, path)
    newest.write_bytes(newest.read_bytes()[:200])
    newest.with_name(newest.stem + '.fingerprint.json').unlink(missing_ok=True)
    assert module.recoverable_autosave(path) is None   # nothing to restore
    from twobyteasr.projects.project_recovery_inspection import inspect_recovery
    found = inspect_recovery(path, module.load_project(path))
    assert found.invalid and Path(found.candidate) == newest.resolve()             # and the window names it
    older = autosave(project, path, session='s0')      # another session's still opens: that one is offered
    os.utime(older, ns=(newest.stat().st_mtime_ns - 1000,) * 2)
    older.with_name(older.stem + '.fingerprint.json').unlink(missing_ok=True)
    assert module.recoverable_autosave(path) == older


ODD = {'set': {1, 2}, 'date': datetime.datetime(2026, 1, 1), 'path': Path('a'), 'nan': float('nan'),
       'half': '\ud83d', 'mixed': {1: 'a', 'b': 2}}


@pytest.mark.parametrize('name', ODD)
@pytest.mark.parametrize('where', ['state', 'clip', 'evidence'])
def test_one_odd_value_does_not_stop_a_project_being_saved(place, name, where):
    project, path = saved(place)
    project.cues[1].text = '新的字'
    if where == 'state':
        project.studio_state['something'] = ODD[name]
    elif where == 'clip':
        project.video_tracks[0].clips[0].effects['something'] = ODD[name]
    else:
        project.asr_evidence['something'] = {'score': ODD[name]}
    assert module.load_project(autosave(project, path)).cues[1].text == '新的字'
    revision = StudioRevisionStore(project).refresh_persistence(2)
    module.save_project_revision(revision, path, compact=True)
    assert module.load_project(path).cues[1].text == '新的字'
    module.save_project(project, path)
    assert module.load_project(path).cues[1].text == '新的字'


@pytest.mark.parametrize('where', ['state', 'evidence', 'clip'])
def test_a_number_of_numpy_is_saved_as_that_number_or_refused(place, where):
    numpy = pytest.importorskip('numpy')
    project, path = saved(place)
    for value, plain in ((numpy.float32(1.5), 1.5), (numpy.int64(3), 3), (numpy.array([1, 2]), [1, 2])):
        target = {'state': project.studio_state, 'evidence': project.asr_evidence,
                  'clip': project.video_tracks[0].clips[0].effects}[where]
        target['something'] = value if where != 'evidence' else {'score': value}
        try:
            module.save_project_revision(StudioRevisionStore(project).refresh_persistence(3), path, compact=True)
        except TypeError:
            assert where != 'state'                    # marshal made bytes of it: no save, never a wrong value
            continue
        again = module.load_project(path)
        found = {'state': again.studio_state, 'evidence': again.asr_evidence, 'clip': again.video_tracks[0].clips[0].effects}[where]['something']
        assert (found if where != 'evidence' else found['score']) == plain


def test_storable_keeps_everything_it_can():
    from twobyteasr.storage.atomic_files import storable
    found = set()
    value = storable({1: {3, 1}, None: datetime.date(2026, 1, 2), 'a': (1, 2.5, True)}, found)
    assert value == {'1': [1, 3], 'null': '2026-01-02', 'a': [1, 2.5, True]} and found == {'set', 'date'}
    with pytest.raises(TypeError):
        storable([b'x'])
    deep = leaf = []
    for _ in range(3000):
        leaf.append([])
        leaf = leaf[0]
    json.dumps(storable(deep, found))
    assert 'nesting' in found


def test_a_damaged_attachment_is_written_again_from_the_copy_here(place):
    value = {'segments': ['字' * 60] * 900}
    ref = evidence.write_blob(place, value)
    evidence.keep_here('one', {'asr_evidence': place}, {'asr_evidence': ref})
    kept = module.studio_data_root() / 'evidence-kept' / evidence._kept_name('one') / ref['file']
    for _ in range(100):
        if kept.is_file():
            break
        time.sleep(.02)
    beside = place / ref['file']
    raw = beside.read_bytes()
    with beside.open('r+b') as stream:                 # cut in place, as a failing drive does: no other name may share it
        stream.truncate(100)
    assert kept.read_bytes() == raw and evidence.read_field(place, ref) == value
    assert evidence.EvidenceRef(place, evidence.encoded(ref)).publish(place / 'film.2byteproj') == ref
    assert beside.read_bytes() == raw and list(place.glob('*.damaged-*'))
    beside.write_bytes(raw[:100])
    kept.write_bytes(raw[:100])
    with pytest.raises(ValueError):                    # no whole copy anywhere: say so, change nothing
        evidence.EvidenceRef(place, evidence.encoded(ref)).publish(place / 'film.2byteproj')
    assert beside.read_bytes() == raw[:100]
