"""W1: durable paths, genuine product projections and process boundaries."""
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_studio_manual_save import _Page, drain
from twobyteasr.projects import project_disk, studio_project as sp
from twobyteasr.projects.studio_save import request_formal_save
from twobyteasr.projects.project_read_cache import identity

APP = QApplication.instance() or QApplication([])


def manuscript(tmp_path):
    project = sp.SubtitleProject(sp.StudioMedia(str(tmp_path / 'source.mp4'), duration_ms=6000),
                                 cues=[sp.StudioCue('cue', 100, 900, '手工原稿')])
    return sp.save_project(project, tmp_path / 'a.2byteproj')


@pytest.mark.parametrize('external', ['a', 'b', 'neither'])
def test_save_as_fences_shortcuts_and_export_completion(tmp_path, monkeypatch, external):
    from PySide6.QtGui import QUndoCommand
    a, b = manuscript(tmp_path), tmp_path / 'b.2byteproj'
    initial = a.read_bytes()
    page = _Page(sp.load_project(a), a)
    page.undo_stack.push(QUndoCommand('dirty'))
    page.project.cues[0].text = '副本'
    entered, release = threading.Event(), threading.Event()
    original = sp._atomic_json_blob_write
    results, refused = [], []

    def held(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(sp, '_atomic_json_blob_write', held)
    try:
        assert request_formal_save(page.project_controller, save_project_fn=sp.save_project,
                                   message_box_fn=None, destination=b,
                                   on_finished=lambda *args: results.append(args))
        assert entered.wait(3)
        page.project.cues[0].text = '后续修改'
        page.undo_stack.push(QUndoCommand('more'))
        for _ in range(8):
            page.save()
        page.project_controller.save(on_finished=lambda *args: refused.append(args))
        page.project_controller.save_after_video_export(page.project, page.session.generation)
        assert refused[0][0] is None and refused[0][1]
        assert page._persistence_queue.pending is None
        if external != 'neither':
            (a if external == 'a' else b).write_bytes(initial.replace('手工原稿'.encode(), '外部修改'.encode()))
    finally:
        release.set()
        drain(page)
        page.deleteLater()
    assert not page.undo_stack.isClean()
    assert sp.load_project(a).cues[0].text == ('外部修改' if external == 'a' else '手工原稿')
    if external == 'b':
        assert results[0][1] and page.session.project_path == a and sp.load_project(b).cues[0].text == '外部修改'
    else:
        assert results == [(b, None)] and page.session.project_path == b
        assert page.project._studio_disk_version == identity(b)
        assert sp.load_project(b).cues[0].text == '副本'


def test_publication_refuses_another_targets_disk_base(tmp_path):
    path = manuscript(tmp_path)
    other = tmp_path / 'b.2byteproj'
    with pytest.raises(project_disk.SaveConflictError):
        with project_disk.writing(path, (project_disk.path_key(other), *identity(path)[1:])):
            pytest.fail('wrong owner')


def test_old_ownership_requires_bytes_even_when_timestamp_is_restored(tmp_path, monkeypatch):
    from twobyteasr.system import studio_mode
    from twobyteasr.projects import before_upgrade
    monkeypatch.setattr(studio_mode, '_daily', True)
    monkeypatch.setattr(studio_mode, '_imported', {})
    monkeypatch.setattr(studio_mode, '_own_files', lambda: tmp_path / 'owned')
    monkeypatch.setattr(before_upgrade, '_own_files', lambda: tmp_path / 'version')
    path = manuscript(tmp_path)
    studio_mode.remember_import(path)
    before_upgrade.written(path)
    stat = path.stat()
    assert studio_mode.editable(path) and before_upgrade._is_own(path)
    path.write_bytes(path.read_bytes().replace('手工原稿'.encode(), '外部修改'.encode()))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert path.stat().st_size == stat.st_size and not studio_mode.editable(path)
    assert not before_upgrade._is_own(path)


@pytest.mark.parametrize('wrong', [True, False])
def test_unmigrated_captions_keep_path_mismatch_distinct_from_cut(tmp_path, wrong):
    from twobyteasr.projects.project_open_preparation import prepare
    from twobyteasr.timeline.studio_caption_timeline import CaptionPathMismatch, KEY
    from twobyteasr.timeline.studio_edit_sequence import sequence_of, VideoSegment, store_sequence
    path = manuscript(tmp_path)
    project = sp.load_project(path)
    seq = sequence_of(project)
    other = str(tmp_path / 'other.mp4') if wrong else project.media.path
    start = 0 if wrong else 2000
    seq.segments = [VideoSegment('cut', other, start, start + 2000, 0, 2000)]
    store_sequence(project, seq)
    project.render_settings.pop('_cue_domain', None)
    if wrong:
        with pytest.raises(CaptionPathMismatch, match='重新链接'):
            prepare(project)
        assert project.cues[0].text == '手工原稿' and '_cue_domain' not in project.render_settings
    else:
        prepare(project)
        assert not project.cues and project.render_settings['_cue_domain'] == 'timeline'
        assert project.studio_state[KEY]['source_archive'][0]['text'] == '手工原稿'
    assert sp.load_project(path).cues[0].text == '手工原稿'


@pytest.mark.skipif(sys.platform != 'win32', reason='uses real Windows DPAPI')
def test_two_processes_merge_styles_dpapi_and_memory(tmp_path, monkeypatch):
    from twobyteasr.app import bunny_memory
    from twobyteasr.caption_style.style_presets import StylePresetStore
    from twobyteasr.providers import llm_config
    worker = """
import sys,time
from pathlib import Path
from twobyteasr.app import bunny_memory
from twobyteasr.caption_style.style_presets import StylePresetStore
from twobyteasr.projects.studio_project import SubtitleStyle
from twobyteasr.providers import llm_config
root, key = Path(sys.argv[1]), sys.argv[2]
llm_config.secrets_path = lambda: root/'keys.dat'
bunny_memory.store_path = lambda: root/'memory.json'
store = StylePresetStore(root)
store.load_user()
bunny_memory.load()
llm_config._read_secrets()
(root/key).touch()
until = time.monotonic()+12
while not (root/'go').exists():
    assert time.monotonic()<until
    time.sleep(.01)
for n in range(3):
    name = key+str(n)
    store.upsert(SubtitleStyle(name, name))
    llm_config.save_api_key_for('custom', 'https://'+name+'.invalid', 'fixture-'+name)
    bunny_memory.add(name)
"""
    jobs = []
    try:
        for key in 'ab':
            env = dict(os.environ, TWOBYTEASR_TEST_ROOT=str(tmp_path / ('child-' + key)))
            env['2BYTEASR_USER_DATA_ROOT'] = str(tmp_path / ('profile-' + key))
            jobs.append(subprocess.Popen([sys.executable, '-B', '-c', worker, str(tmp_path), key], env=env))
        until = time.monotonic() + 16
        while not all((tmp_path / key).exists() for key in 'ab'):
            assert all(job.poll() is None for job in jobs) and time.monotonic() < until
            time.sleep(.02)
        (tmp_path / 'go').touch()
        for job in jobs:
            assert job.wait(20) == 0
    finally:
        for job in jobs:
            if job.poll() is None:
                job.kill()
                job.wait(5)
    names = {key + str(n) for key in 'ab' for n in range(3)}
    monkeypatch.setattr(llm_config, 'secrets_path', lambda: tmp_path / 'keys.dat')
    monkeypatch.setattr(bunny_memory, 'store_path', lambda: tmp_path / 'memory.json')
    assert set(StylePresetStore(tmp_path).load_user()) == names
    assert {row['text'] for row in bunny_memory.load()} == names
    assert len({row['id'] for row in bunny_memory.load()}) == len(names)
    assert all(llm_config.read_api_key('custom', 'https://' + name + '.invalid')[0] == 'fixture-' + name
               for name in names)
    assert all(b'fixture-' not in file.read_bytes() for file in tmp_path.glob('keys.dat*'))

@pytest.mark.parametrize('unrelated', [True, False])
def test_recognition_mapping_needs_the_path_of_the_spoken_clip(tmp_path, unrelated):
    from twobyteasr.timeline.studio_caption_timeline import CaptionPathMismatch, ensure_independent_captions
    from twobyteasr.timeline.studio_edit_sequence import sequence_of, VideoSegment, store_sequence
    project = sp.load_project(manuscript(tmp_path))
    seq = sequence_of(project)
    path = project.media.path
    seq.segments = [VideoSegment('a', path, 0, 2000, 0, 2000)]
    if unrelated:
        seq.segments.append(VideoSegment('b', str(tmp_path / 'b.mp4'), 0, 2000, 2000, 4000))
    project.generation_metadata['timeline_recognition'] = {'sequence': seq.to_dict()}
    seq.segments[0].source_path = (str(tmp_path / 'other.mp4') if unrelated else
                                   (path.replace(chr(92), '/') if os.name == 'nt' else path.upper()))
    store_sequence(project, seq)
    project.render_settings.pop('_cue_domain', None)
    with pytest.raises(CaptionPathMismatch):
        ensure_independent_captions(project)
    assert project.cues[0].text == '手工原稿' and '_cue_domain' not in project.render_settings


def test_first_new_file_and_queued_manual_save_share_the_new_receipt(tmp_path, monkeypatch):
    original = sp._atomic_json_blob_write
    path = tmp_path / 'first.2byteproj'
    page = _Page(sp.SubtitleProject(sp.StudioMedia('', duration_ms=2000),
                                  cues=[sp.StudioCue('x', 0, 900, '第一版')]), path)
    entered, release = threading.Event(), threading.Event()

    def held(*args, **kwargs):
        entered.set()
        assert release.wait(4)
        return original(*args, **kwargs)

    monkeypatch.setattr(sp, '_atomic_json_blob_write', held)
    try:
        page.save()
        assert entered.wait(2)
        page.project.cues[0].text = '第二版'
        page.save()
    finally:
        release.set()
        drain(page)
        page.deleteLater()
    assert not page.errors and sp.load_project(path).cues[0].text == '第二版'


def test_public_preset_batch_preserves_unseen_ids_and_detects_external_change(tmp_path, monkeypatch):
    from twobyteasr.caption_style.style_presets import StylePresetStore
    first, other = StylePresetStore(tmp_path), StylePresetStore(tmp_path)
    first.upsert(sp.SubtitleStyle('mine', '早'))
    known = first.load_user()
    other.upsert(sp.SubtitleStyle('theirs', '晚'))
    first.save_user(known.values())
    assert set(first.load_user()) == {'mine', 'theirs'}
    publish = first._write_payload
    edited = first.path.read_bytes().replace('晚'.encode(), '新'.encode())

    def intercept(payload):
        first.path.write_bytes(edited)
        publish(payload)

    monkeypatch.setattr(first, '_write_payload', intercept)
    with pytest.raises(OSError, match='更改'):
        first.rename('mine', '改名')
    assert first.path.read_bytes() == edited


def test_new_file_appearing_after_last_check_is_not_replaced(tmp_path, monkeypatch):
    path = tmp_path / 'new.2byteproj'
    project = sp.load_project(manuscript(tmp_path))
    check = project_disk.before_replace

    def race(candidate, target):
        check(candidate, target)
        if target == path:
            target.write_bytes(b'external')

    monkeypatch.setattr(project_disk, 'before_replace', race)
    with pytest.raises(FileExistsError), project_disk.writing(path, None, exclusive=True):
        sp.save_project(project, path)
    assert path.read_bytes() == b'external'


@pytest.mark.parametrize('clock', [None, '', 'legacy', 'source'])
def test_range_on_empty_legacy_project_reopens_and_undo_restores_explicit_clock(tmp_path, clock):
    from twobyteasr.recognition.range_recognition import range_payload, splice_range, apply_plan
    from twobyteasr.timeline.range_replace import ReplaceRangeCuesCommand
    result = sp.load_project(manuscript(tmp_path))
    project = sp.SubtitleProject(sp.StudioMedia('', duration_ms=6000))
    project.validate()
    project.render_settings['_cue_domain'] = clock
    payload = range_payload(result, 0, 2000, prefix='retried')
    plan = splice_range(project, (0, 2000), payload, foreign_speakers=False)
    command = ReplaceRangeCuesCommand(project, plan)
    command.redo()
    assert project.render_settings['_cue_domain'] == 'timeline'
    command.undo()
    assert project.render_settings['_cue_domain'] == clock and not project.cues
    apply_plan(project, plan)
    path = sp.save_project(project, tmp_path / 'range.2byteproj')
    assert sp.load_project(path).cues[0].text == '手工原稿'
