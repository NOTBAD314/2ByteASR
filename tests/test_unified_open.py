"""Exercise source-only full Studio startup without launching a window."""
import json
import hashlib
import os
from pathlib import Path
import runpy
import sys
from unittest.mock import Mock
import zlib

import pytest

from twobyteasr.projects import studio_project
from twobyteasr.studio import unified_open as entry


TREE = Path(__file__).resolve().parents[1]


@pytest.fixture
def trial(tmp_path, monkeypatch):
    if not os.environ.get("TWOBYTE_UNIFIED_HOME"):
        pytest.skip("Use scripts/unified_sandbox.py")
    from twobyteasr import runtime_paths
    home, outside = tmp_path / 'trial', tmp_path / 'external'
    outside.mkdir()
    home.mkdir()
    (home/f'roots-{os.getpid()}.json').write_text('[]')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    monkeypatch.setenv('TWOBYTE_UNIFIED_HOME', str(home))
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(home/'local'))
    monkeypatch.setattr(runtime_paths, 'user_data_root', lambda: home/'local/2ByteASR')
    return home, outside


def test_reject_external_settings_and_stale_library(trial, monkeypatch):
    from twobyteasr.app import application_settings as settings
    home, outside = trial
    path = studio_project.studio_settings_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'project_root':str(outside)}))
    original = path.read_bytes()
    assert studio_project.project_library_root() == home/'local/2ByteASR/Projects'
    with pytest.raises(PermissionError):
        settings.save_hub_preferences(str(outside), True, 60, 4, True, True)
    assert original == path.read_bytes()
    with pytest.raises(PermissionError):
        studio_project.project_library_root(outside)
    assert studio_project.project_archive_path(outside/'media.srt').is_relative_to(home)
    assert not list(outside.iterdir())
    monkeypatch.delenv('TWOBYTE_UNIFIED_STUDIO')
    assert studio_project.project_library_root() == outside


def test_stale_menu_and_batch_cannot_delete_or_rename_external(trial, monkeypatch):
    from twobyteasr.studio import studio_hub as hub
    home, outside = trial
    external = outside/'project.2byteproj'
    inside = home/'ok.2byteproj'
    external.write_bytes(b'original')
    inside.write_bytes(b'private')
    warning = Mock(return_value=hub.QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(hub, 'studio_message_box', warning)
    monkeypatch.setattr(hub, 'load_project', Mock(side_effect=AssertionError))
    actions = tuple(object() for _ in range(5))
    page = Mock()
    for choice in (actions[1], actions[4]):
        hub.StudioHubMixin._run_recent_action(page, str(external), choice, actions)
    page._library_selected_paths = {str(inside), str(external)}
    page._hub_display_records = [{'path':name} for name in page._library_selected_paths]
    hub.StudioHubMixin._delete_selected_library_projects(page)
    assert warning.call_count == 3
    assert external.read_bytes() == b'original' and inside.read_bytes() == b'private'
    page._remove_recent_project_metadata_batch.assert_not_called()


def test_external_formal_backups_and_recovery_never_mutated(trial):
    home, outside = trial
    path = outside/'case.2byteproj'
    path.write_bytes(b'original')
    backup = outside/'case.2byteproj.bak'
    backup.write_bytes(b'previous')
    pending = studio_project._pending_previous(path, path)
    pending.write_bytes(b'pending')
    overlay = studio_project._autosave_overlay_path(path)
    overlay.write_bytes(b'overlay')
    (outside/'case.fingerprint.json').write_bytes(b'fingerprint')
    before = {p.name:p.read_bytes() for p in outside.iterdir()}
    for action in (
        lambda: studio_project.save_project(object(), path),
        lambda: studio_project.save_project_revision(object(), path),
        lambda: studio_project._atomic_json_write(path, {}),
        lambda: studio_project._atomic_json_blob_write(path, 'changed'),
        lambda: studio_project._finish_previous(path),
        lambda: studio_project.discard_autosave(path),
        lambda: studio_project._discard_autosave_overlay(path),
        lambda: studio_project.session_autosave_path('p', path, 's', base=outside),
        lambda: studio_project.repair_project_library_metadata(path),
        lambda: studio_project.load_project(path),
        lambda: studio_project.save_project(object(), home/'..'/'external'/'case.2byteproj'),
    ):
        with pytest.raises(PermissionError):
            action()
    assert {p.name:p.read_bytes() for p in outside.iterdir()} == before
    assert studio_project.session_autosave_path('p', path, 's').is_relative_to(home)
    safe = home/'private.2byteproj'
    studio_project._atomic_json_write(safe, {'safe':True})
    studio_project.discard_autosave(safe)
    assert not safe.exists()


def test_private_save_rotate_reopen_and_reject_redirected_backup(trial, monkeypatch):
    home, outside = trial
    path = home/'clip.2byteproj'
    project = studio_project.SubtitleProject(studio_project.StudioMedia('movie.mp4', duration_ms=1000),
                                            cues=[studio_project.StudioCue('a', 0, 900, 'before')])
    studio_project.save_project(project, path)
    original = path.read_bytes()
    project.cues[0].text = 'after'
    studio_project.save_project(project, path)
    assert studio_project.project_backup_path(path).read_bytes() == original
    assert studio_project.load_project(path).cues[0].text == 'after'
    committed = path.read_bytes()
    # Simulate a directory junction without requiring elevated symlink privileges.
    backup = home/'backup'
    backup.mkdir()
    resolve = Path.resolve
    def redirected(self, *args, **kwargs):
        if self.is_relative_to(backup):
            return outside/self.relative_to(backup)
        return resolve(self, *args, **kwargs)
    monkeypatch.setattr(Path, 'resolve', redirected)
    with pytest.raises(PermissionError):
        studio_project.save_project(project, path)
    assert path.read_bytes() == committed and not list(outside.iterdir())
    with pytest.raises(PermissionError):
        studio_project.load_project(path)
    backup = studio_project.studio_data_root() / 'code-clips/came'
    with pytest.raises(PermissionError):
        studio_project.load_project(path)
    assert not list(outside.iterdir())


def test_external_with_attachments_and_damaged_stroke(trial, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, 'warning', lambda _, title, details: pytest.fail(details))
    from twobyteasr.puppet.document import digest
    home, outside = trial
    (outside/'puppets/textures').mkdir(parents=True)
    texture = b'sample'
    sha = hashlib.sha256(texture).hexdigest()
    (outside/f'puppets/textures/{sha}.png').write_bytes(texture)
    doc = {'textures':[{'sha256':sha}]}
    key = digest(doc)
    (outside/f'puppets/{key}.2bpuppet.json').write_text(json.dumps(doc))
    (outside/'paints').mkdir()
    raw = json.dumps(dict(format='2bpaint', version=1, blocks=[], presets=[], strokes=[])).encode()
    strokes = hashlib.sha256(raw).hexdigest()
    file = outside/f'paints/{strokes}.2bpaint'
    file.write_bytes(zlib.compress(raw))
    page = b'<p>Hello</p>'
    code = hashlib.sha256(page).hexdigest()
    (outside/'codeclips').mkdir()
    (outside/f'codeclips/{code}.html').write_bytes(page)
    clips = [{'effects':{'puppet':{'id':'p', 'doc':key}}},
             {'effects':{'contentLayer':{'kind':'paint','doc':{'drawings':[{'strokes':strokes}]}}}}]
    source = outside/'original.2byteproj'
    source.write_text(json.dumps({'video_tracks':[{'clips':clips}],
                                  'studio_state':{'codeClips':{'id':{'source':code}}}}))
    copy = Path(entry.prepare_open(None, source))
    assert copy.is_relative_to(home) and source.read_bytes() == copy.read_bytes()
    for path in outside.rglob('*'):
        if path.is_file() and path != source:
            assert (copy.parent/path.relative_to(outside)).read_bytes() == path.read_bytes()
    file.write_bytes(b'broken')
    with pytest.raises(ValueError):
        entry.editable_copy(source)
    assert list(home.rglob('*.2byteproj')) == [copy]
    assert file.read_bytes() == b'broken'


@pytest.fixture
def library(monkeypatch, tmp_path):
    if not os.environ.get("TWOBYTE_UNIFIED_HOME"):
        pytest.skip("Use scripts/unified_sandbox.py -m pytest for unified mode")
    root = tmp_path / "Projects"
    monkeypatch.setattr(studio_project, "project_library_root", lambda: root)
    monkeypatch.setattr(studio_project, "studio_settings_path", lambda: tmp_path / "settings.json")
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    return root


def test_missing_sandbox_receipt_rejected(monkeypatch, tmp_path):
    monkeypatch.setenv("TWOBYTE_UNIFIED_HOME", str(tmp_path))
    monkeypatch.setenv("2BYTEASR_USER_DATA_ROOT", str(tmp_path / "data"))
    with pytest.raises(RuntimeError, match="独立"):
        entry.isolated_home()


def test_external_json_copy_retains_bytes_history_and_evidence(library, tmp_path):
    from twobyteasr.projects.recognition_evidence_store import write_blob, read_field
    evidence = {"words": ["語音"] * 24000}
    ref = write_blob(tmp_path, evidence)
    project = dict(studio_state={"edit_journal": {"head": "h3", "nodes": {}}},
                   unknown_version={"now": 12},
                   recognition_evidence_files=dict(version=1, fields=dict(asr_evidence=ref)))
    source = tmp_path / "untouched.2byteproj"
    before = json.dumps(project, indent=4).encode()
    source.write_bytes(before)
    target = entry.editable_copy(source)
    assert target.is_relative_to(library) and target.read_bytes() == before
    assert read_field(target.parent, ref) == evidence
    assert entry.prepare_open(None, target) == target
    target.write_bytes(b"edited")
    assert source.read_bytes() == before


def test_invalid_native_never_published_or_downgraded(library, tmp_path, monkeypatch):
    source = tmp_path / "broken.2byteproj"
    source.write_bytes(b"2BYTED01broken")
    monkeypatch.setenv("TWOBYTE_DOCUMENT_EXE", str(tmp_path / "missing.exe"))
    with pytest.raises(FileNotFoundError, match="Rust"):
        entry.editable_copy(source)
    monkeypatch.setenv("TWOBYTE_DOCUMENT_EXE", sys.executable)
    monkeypatch.setattr(entry, "DocumentClient", Mock(side_effect=RuntimeError("corrupt")))
    with pytest.raises(RuntimeError, match="corrupt"):
        entry.editable_copy(source)
    assert not list(library.rglob("*.2byteproj"))
    assert source.read_bytes() == b"2BYTED01broken"


def test_shortcut_uses_sandbox_and_normal_desktop(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(TREE / "scripts"))
    import unified_sandbox
    trial = tmp_path / "trials"
    worker = tmp_path / "twobyte-document.exe"
    worker.touch()
    monkeypatch.setattr(unified_sandbox, "TRIAL", trial)
    calls = []
    def install(folder):
        folder.mkdir(parents=True,exist_ok=True)
        calls.append(folder)
        return folder
    monkeypatch.setattr(unified_sandbox, "install", install)
    monkeypatch.setattr(entry, "editable_copy", lambda path, register: calls.append((path, register)))
    launch = runpy.run_path(str(TREE / "scripts/unified_trial.pyw"))["main"]
    monkeypatch.setattr(runpy, "run_path", lambda name, run_name: calls.append((name, run_name)))
    monkeypatch.setattr(sys, "argv", ["unified_trial.pyw"])
    for name in ("TWOBYTE_DOCUMENT_EXE", "TWOBYTE_UNIFIED_STUDIO", "TWOBYTEASR_SKIP_FIRST_RUN_WIZARD"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv(name, "")
    launch()
    assert calls[0].parent == trial
    assert calls[1][0].name == "S6-未編輯遷移副本.2byteproj" and calls[1][1]
    assert calls[2] == (str(TREE / "quick_start.py"), "__main__")
    assert os.environ["TWOBYTE_DOCUMENT_EXE"] == str(worker)
    assert os.environ["TWOBYTE_UNIFIED_STUDIO"] == "1"


def test_native_roundtrip_real_worker(library, tmp_path):
    worker = Path(os.environ.get("TWOBYTE_DOCUMENT_EXE", ""))
    if not worker.is_file():
        pytest.skip("Set TWOBYTE_DOCUMENT_EXE to the release worker")
    source = tmp_path / "original.2byteproj"
    cue = dict(id="s1", start_ms=0, end_ms=1000, text="原文", speaker_id="a")
    source.write_text(json.dumps(dict(schema_version=1, media=dict(path="test.mp4"), cues=[cue])))
    native = tmp_path / "native.2byteproj"
    with entry.DocumentClient(source, exe=worker) as doc:
        doc.save(native)
    data = native.read_bytes()
    assert data.startswith(b"2BYTED01")
    target = entry.editable_copy(native, register=True)
    assert json.loads(target.read_bytes())["cues"][0]["text"] == "原文"
    record = json.loads(studio_project.studio_settings_path().read_bytes())["recent_projects"][0]
    assert Path(record["path"]) == target and record["cue_count"] == 1
    second = Path(entry.prepare_open(None, native))
    assert second != target and second.read_bytes() == target.read_bytes()
    target.write_bytes(b"edited")
    assert native.read_bytes() == data


@pytest.mark.skipif(not os.environ.get("TWOBYTE_UNIFIED_S6"), reason="Local S6 fixture required")
def test_s6_full_studio_bind_and_close(library, monkeypatch):
    import hashlib
    import time
    from PySide6.QtWidgets import QApplication, QMessageBox
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.history_drawer_ui import journal
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    from twobyteasr.projects import unified_document
    from twobyteasr.projects import studio_project_controller

    def unexpected_dialog(*args, **kwargs):
        pytest.fail(str(args[1:]))

    app = QApplication.instance() or QApplication([])
    assert app.platformName() == "offscreen"
    # Original recognition reports are not part of the portable fixture.
    from twobyteasr.subtitle_rules import sentence_refine_history
    monkeypatch.setattr(sentence_refine_history, "recover_grouping_windows", lambda *_a, **_kw: [])
    monkeypatch.setattr(QMessageBox, "warning", unexpected_dialog)
    monkeypatch.setattr(studio_project_controller, "studio_message_box", unexpected_dialog)
    # This verifies data handoff to the full page, independent of the headed mpv test.
    monkeypatch.setattr(MpvCanvas, "load", lambda *_a, **_kw: None)
    source = Path(os.environ["TWOBYTE_UNIFIED_S6"])
    original = hashlib.sha256(source.read_bytes()).hexdigest()
    page = SubtitleStudioPage()
    monkeypatch.setattr(page, "_generate_waveform", lambda *_a, **_kw: None)
    try:
        start = time.monotonic()
        path = entry.editable_copy(source, register=True)
        print("S6 copy", path.stat().st_size, "bytes", time.monotonic() - start, flush=True)
        ready = []
        start = time.monotonic()
        page.open_project(path, on_ready=lambda: ready.append(unified_document.attached(page.project)))
        project = page.project
        doc = unified_document.attached(project)
        assert doc is not None and ready == [doc] and page.project_path == path
        graph = journal(project)
        print("S6 open", time.monotonic() - start, "head", doc.head, "nodes", len(graph["nodes"]),
              "cues", len(project.cues), "worker", doc.client.proc.pid, flush=True)
        assert page._project_view_state == "open" and len(project.cues) == 478
        assert len(graph["nodes"]) == 512 and doc.head == graph["head"]
        assert len(doc.client.request("studio_snapshot")["cues"]) == 478
        page._close_project_session("project_hub")
        # Studio detaches synchronously and reaps the displaced writer off thread.
        # Check ownership immediately, then require a clean exit of that exact PID.
        assert unified_document.attached(project) is None
        assert doc.client.proc.wait(timeout=10) == 0
        assert doc.client.proc.poll() == 0
        assert hashlib.sha256(source.read_bytes()).hexdigest() == original
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()

@pytest.mark.parametrize("damage", ["missing", "truncated", "same_size", "mismatch", "wrong_project"])
def test_backup_recovers_only_matching_evidence_inside_new_copy(trial, damage):
    from twobyteasr.projects import recognition_evidence_store as blobs
    home, outside = trial
    source=outside/'work.2byteproj'
    value={'e0': {'text':'保留', 'padding':'x'*66000}}
    ref=blobs.write_blob(outside,value)
    original_blob=blobs.field_path(outside,ref)
    good=original_blob.read_bytes()
    source.write_text(json.dumps({'schema_version':1,'project_id':'abc','cues':[],
        'generation_metadata':{},blobs.KEY:{'version':1,'fields':{'asr_evidence':ref}}}), 'utf8')
    backup=outside/'work.2byteproj.bak'
    backup.write_text(json.dumps({'project_id':'xyz' if damage=='wrong_project' else 'abc',
        'asr_evidence':{'e0':{'text':'不匹配'}} if damage=='mismatch' else value}), 'utf8')
    if damage=='missing':
        original_blob.unlink()
    elif damage=='same_size':
        original_blob.write_bytes(good[:-1]+bytes([good[-1]^1]))
    else:
        original_blob.write_bytes(good[:12])
    before={f.name:f.read_bytes() for f in outside.iterdir()}
    if damage in ('mismatch','wrong_project'):
        with pytest.raises((ValueError, OSError, EOFError)):
            entry.editable_copy(source)
        assert not list(home.rglob('*.2byteproj'))
    else:
        copy=entry.editable_copy(source)
        assert blobs.read_field(copy.parent,ref)==value
        assert copy.read_bytes()==source.read_bytes()
    assert {f.name:f.read_bytes() for f in outside.iterdir()}==before
