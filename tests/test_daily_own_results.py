"""2026-12-31 (user): every recognition in the 2.0 daily ended as 「不能覆盖旧版工程」, in a project made minutes before.

The recognition process writes its result as JSON and reads it back. The rule that protects projects of an
older version refused that read, so the captions stayed on the disk and never reached the Studio.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.test_r2_daily_entry import daily  # noqa: F401
from tests.test_recognition_result_identity import create, media
from twobyteasr.projects import project_read_cache, studio_project as sp
from twobyteasr.recognition.recognition_result import verify_result_reference
from twobyteasr.system import studio_mode


@pytest.fixture
def library(tmp_path, monkeypatch, daily):  # noqa: F811
    root = tmp_path/'Projects'
    root.mkdir()
    monkeypatch.setattr(sp, 'project_library_root', lambda *a, **k: root)
    return root


def another_process(monkeypatch):
    """What the recognition process knew is gone; only the disk is left."""
    monkeypatch.setattr(studio_mode, '_imported', {})
    project_read_cache.clear()


def old_project(folder, name='old'):
    folder.mkdir()
    path = folder/f'{name}.2byteproj'
    path.write_text(json.dumps(sp.SubtitleProject(sp.StudioMedia(path='missing.mp4')).to_dict()), 'utf8')
    return path


def files(folder):
    return {str(p.relative_to(folder)): (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.rglob('*') if p.is_file()}


def test_a_result_is_read_back_and_corrected_by_the_other_process(tmp_path, monkeypatch, library):
    result = create(media(tmp_path), 'job-1')
    path = Path(result['project'])
    assert not path.read_bytes().startswith(b'2BYTES')
    assert verify_result_reference(result['result_ref_json']).cues[0].text == '本次字幕'
    another_process(monkeypatch)
    project = verify_result_reference(result['result_ref_json'])
    project.cues[0].text = '校对后的字幕'          # the completion page and the proofreading page save onto it
    sp.save_project(project, path)
    another_process(monkeypatch)
    assert sp.load_project(path).cues[0].text == '校对后的字幕'
    assert studio_mode.editable(path)


def test_the_result_of_a_studio_run_is_read_back(tmp_path, monkeypatch, library):
    from twobyteasr.recognition.recognition_input import capture_recognition_snapshot
    from twobyteasr.studio.unified_open import prepare_open
    from twobyteasr.projects.studio_project_controller import new_blank_project
    source = media(tmp_path)
    blank = new_blank_project()
    another_process(monkeypatch)
    assert Path(prepare_open(None, blank)) == blank         # no second copy of a project this Studio made
    project = sp.load_project(blank)
    project.media = sp.StudioMedia(path=str(source), display_name='same.wav', duration_ms=1000)
    sp.save_project(project, blank)
    target = blank.parent/'recognition-results/job-2/识别结果.2byteproj'
    result = create(source, 'job-2', target=target,
                    snapshot=capture_recognition_snapshot(sp.load_project(blank), str(blank)))
    another_process(monkeypatch)
    assert verify_result_reference(result['result_ref_json'], project_path=target).cues[0].text == '本次字幕'


def test_a_result_delivered_before_this_repair_is_handed_over_again(tmp_path, monkeypatch, library, daily):  # noqa: F811
    source = media(tmp_path)
    first = create(source, 'job-3')
    path = Path(first['project'])
    (daily/'StudioWriter/own-projects.txt').unlink()
    another_process(monkeypatch)
    before = path.read_bytes(), path.stat().st_mtime_ns
    assert create(source, 'job-3') == first                 # continuing the task pays for nothing again
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_an_older_project_is_read_but_never_changed(tmp_path, library):
    from twobyteasr.projects.unified_document import check_destination
    path = old_project(tmp_path/'v1')
    pending = sp._pending_previous(path, path)              # a save the older version could not finish
    pending.write_bytes(b'{"kept": 1}')
    before = files(path.parent)
    project = sp.load_project(path)
    with pytest.raises(PermissionError):
        sp.save_project(copy.deepcopy(project), path)
    with pytest.raises(PermissionError):
        check_destination(path)
    assert files(path.parent) == before


def test_a_result_another_program_wrote_to_is_protected_again(tmp_path, monkeypatch, library):
    path = Path(create(media(tmp_path), 'job-4')['project'])
    another_process(monkeypatch)
    assert studio_mode.editable(path)
    path.write_bytes(path.read_bytes() + b'\n')
    assert not studio_mode.editable(path)
    with pytest.raises(PermissionError):
        sp.save_project(sp.load_project(path), path)
