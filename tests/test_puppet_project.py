"""Puppet documents travel with the project: save, open, undo, recovery points and cleanup.

A clip names its puppet by the document's sha in ``clip.effects['puppet']``; the documents live in
the library under the studio data folder and are copied next to the project when it is saved.
"""
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from twobyteasr.puppet import store
from twobyteasr.puppet.clip_binding import KEY, binding, bound, has_puppet, referenced_docs
from twobyteasr.puppet.document import PuppetDocumentError, canonical_bytes, digest, new_document
from twobyteasr.puppet.store import DOC_SUFFIX, PuppetStoreError

ROOT = Path(__file__).resolve().parents[1]
OLD = time.time() - 30 * 86400
LABEL = '换木偶'


@pytest.fixture(autouse=True)
def data_root(tmp_path, monkeypatch):
    return _machine(tmp_path, monkeypatch, 'data')


def _machine(tmp_path, monkeypatch, name):
    """The studio data folder (and so the puppet library) of a computer of its own."""
    root = tmp_path / name
    monkeypatch.setattr('twobyteasr.projects.studio_project.studio_data_root', lambda base=None: root)
    monkeypatch.setattr(store, '_TEXTURE_CHECKS', {})
    monkeypatch.setattr(store, '_EXPORT_FAILURES', {}, raising=False)
    return root


def _png(tag):
    return b'\x89PNG\r\n\x1a\n' + f'puppet-texture-{tag}'.encode()


def _puppet(tag, *, padding=0):
    """A stored document and its texture: (document sha, texture sha)."""
    texture = store.put_texture(_png(tag))
    doc = new_document(puppet_id='pup-1', name=f'兔白 {tag}', width=64, height=48, texture_sha=texture)
    if padding:
        doc['provenance'] = {'source': 'png', 'notes': 'x' * padding}
    return store.put_document(doc), texture


def _project(tmp_path, name='picture'):
    """A project whose one video clip is a picture."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    picture = tmp_path / f'{name}.png'
    picture.write_bytes(_png(name))
    project = SubtitleProject(media=StudioMedia(str(picture), picture.name, 1000, 'puppet', width=64, height=48),
                              cues=[StudioCue('cue', 0, 900, '木偶')])
    project.validate()
    return project


def _clip(project):
    return project.video_tracks[0].clips[0]


def _bind(project, sha):
    clip = _clip(project)
    clip.effects = dict(clip.effects, **{KEY: bound(clip.effects, puppet_id='pup-1', doc_sha=sha)})


def _saved_doc(folder, sha):
    return folder / store.PROJECT_FOLDER / f'{sha}{DOC_SUFFIX}'


def _saved_texture(folder, sha):
    return folder / store.PROJECT_FOLDER / store.TEXTURE_FOLDER / f'{sha}.png'


def _library_docs():
    return {path.name[:-len(DOC_SUFFIX)] for path in store.library_root().glob(f'*{DOC_SUFFIX}')}


# ---------------------------------------------------------------- the binding itself

def test_binding_reads_only_well_formed_values():
    sha = 'a' * 64
    assert binding({KEY: {'id': 'pup-1', 'doc': sha, 'physics': {'wind': 1}}}) == {
        'id': 'pup-1', 'doc': sha, 'physics': {'wind': 1}}
    for effects in ('junk', None, [], {}, {KEY: 'junk'}, {KEY: None}, {KEY: {'id': 'pup-1'}}, {KEY: {'doc': sha}},
                    {KEY: {'id': '', 'doc': sha}}, {KEY: {'id': 7, 'doc': sha}}, {KEY: {'id': 'p', 'doc': 'A' * 64}},
                    {KEY: {'id': 'p', 'doc': sha[:-1]}}, {KEY: {'id': 'p', 'doc': sha + 'b'}}, {KEY: ['id', 'doc']}):
        assert binding(effects) is None, effects


def test_bound_keeps_the_other_keys_and_refuses_bad_values():
    old = {KEY: {'id': 'pup-1', 'doc': 'a' * 64, 'keys': [[0, 1]], 'physics': {'wind': 1}}}
    new = bound(old, puppet_id='pup-2', doc_sha='b' * 64)
    assert new == {'id': 'pup-2', 'doc': 'b' * 64, 'keys': [[0, 1]], 'physics': {'wind': 1}}
    new['keys'].append([2, 3])
    assert old[KEY]['keys'] == [[0, 1]]                    # the old value (an undo step's) is not shared
    assert bound({KEY: 'junk'}, puppet_id='p', doc_sha='c' * 64) == {'id': 'p', 'doc': 'c' * 64}
    assert bound(None, puppet_id='p', doc_sha='c' * 64) == {'id': 'p', 'doc': 'c' * 64}
    for puppet_id, doc_sha in (('', 'c' * 64), ('p', 'nope'), ('p', 'C' * 64)):
        with pytest.raises(ValueError):
            bound({}, puppet_id=puppet_id, doc_sha=doc_sha)


def test_has_puppet_and_referenced_docs_look_inside_nests_and_survive_junk():
    a, b = 'a' * 64, 'b' * 64
    payload = {
        'video_tracks': [{'clips': [{'effects': {KEY: {'id': 'p', 'doc': a}}}, {'effects': {KEY: 'junk'}}, 'junk', {}]},
                         {'clips': None}, 'junk'],
        'studio_state': {'nestedSequences': {
            'nest-1': {'video_tracks': [{'clips': [{'effects': {KEY: {'id': 'q', 'doc': b}}}]}]},
            'nest-2': 'junk'}},
    }
    assert has_puppet(payload) and referenced_docs(payload) == {a, b}
    only_nested = dict(payload, video_tracks=[])
    assert has_puppet(only_nested) and referenced_docs(only_nested) == {b}
    for junk in ({}, {'video_tracks': 'junk'}, {'video_tracks': [{'clips': [{'effects': 'junk'}]}]},
                 {'studio_state': 'junk'}, {'studio_state': {'nestedSequences': ['junk']}}):
        assert not has_puppet(junk) and referenced_docs(junk) == set()


# ---------------------------------------------------------------- undo

@pytest.fixture
def page(tmp_path, monkeypatch):
    """A Studio page on a saved project: the film, and the film again on a track above, where the puppet goes."""
    from .studio_layers import studio
    from twobyteasr.projects.studio_project import VideoTrack
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    from twobyteasr.timeline.studio_media_pool import add_video_clip
    with studio(tmp_path, monkeypatch) as page:
        def above(working):
            working.video_tracks.append(VideoTrack('V2', 'V2', [], z_index=1))
            add_video_clip(working, 'V2', working.media_pool[0].asset_id, timeline_in_ms=0, audio_enabled=False)
        page.undo_stack.push(media_graph_command(page.project, '上层', above))
        page.undo_stack.clear()
        yield page


def _clip_now(page, clip_id):
    """The clip as it is now: a write replaces the track list with copies."""
    return next(clip for track in page.project.video_tracks for clip in track.clips if clip.id == clip_id)


def _push(page, sha, label=LABEL):
    from twobyteasr.studio.puppet_commands import set_puppet_command
    track = page.project.video_tracks[1]
    clip = track.clips[0]
    value = None if sha is None else bound(clip.effects, puppet_id='pup-1', doc_sha=sha)
    page.undo_stack.push(set_puppet_command(page.project, track.id, clip.id, value, label))
    return clip.id


def test_bind_change_undo_redo(page):
    shas = [_puppet(tag)[0] for tag in 'abcd']
    stack = page.undo_stack
    for sha in shas:                                       # bind, then change the document three times
        clip_id = _push(page, sha)
    assert stack.count() == 4 and all(stack.text(index) == LABEL for index in range(4))

    def doc_now():
        found = binding(_clip_now(page, clip_id).effects)
        if found is not None:
            assert store.get_document(found['doc'])['format'] == '2bpuppet'
        return found and found['doc']
    assert doc_now() == shas[3]
    for expected in reversed(shas[:3]):
        stack.undo()
        assert doc_now() == expected
    for expected in shas[1:]:
        stack.redo()
        assert doc_now() == expected
    _push(page, None, '去掉木偶')                           # None takes the key away, in one step
    assert KEY not in _clip_now(page, clip_id).effects and stack.undoText() == '去掉木偶'
    stack.undo()
    assert doc_now() == shas[3]
    for _ in range(4):
        stack.undo()
    assert KEY not in _clip_now(page, clip_id).effects     # before the first binding: no key at all


def test_set_puppet_command_refuses_a_malformed_value(tmp_path):
    from twobyteasr.studio.puppet_commands import set_puppet_command
    project = _project(tmp_path)
    track = project.video_tracks[0]
    with pytest.raises(ValueError):
        set_puppet_command(project, track.id, track.clips[0].id, {'id': 'pup-1', 'doc': 'nope'}, LABEL)


def test_structure_change_is_small_in_history(page):
    from twobyteasr.studio.history_drawer_ui import journal
    first, _ = _puppet('a', padding=210_000)
    second, _ = _puppet('b', padding=210_000)
    assert len(canonical_bytes(store.get_document(second))) > 200_000
    _push(page, first)
    _push(page, second)
    graph = journal(page.project)
    text = json.dumps(list(graph['nodes'][graph['head']]['delta']), ensure_ascii=False)
    assert second in text and len(text.encode('utf-8')) <= 4096


# ---------------------------------------------------------------- save

def test_save_writes_docs_next_to_project(page, tmp_path):
    from twobyteasr.projects.studio_project import save_project
    earlier, _ = _puppet('earlier')
    current, texture = _puppet('current')
    _push(page, earlier)
    _push(page, current)                                   # the undo history still names ``earlier``
    folder = tmp_path / 'project'
    save_project(page.project, folder / 'p.2byteproj')
    assert _saved_doc(folder, current).read_bytes() == canonical_bytes(store.get_document(current))
    assert _saved_texture(folder, texture).read_bytes() == _png('current')
    assert _saved_doc(folder, earlier).is_file()           # what the undo history names is copied too


def test_formal_save_from_the_studio_writes_docs_too(tmp_path):
    """The Studio's own save (a frozen revision on the writer thread) copies the documents as well."""
    from twobyteasr.projects.studio_project import save_project_revision
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    project = _project(tmp_path)
    sha, texture = _puppet('formal')
    _bind(project, sha)
    folder = tmp_path / 'formal'
    for compact in (False, True):
        revision = StudioRevisionStore(project).refresh_persistence(1, deep=True)
        target, phases = save_project_revision(revision, folder / 'p.2byteproj', compact=compact)
        assert _saved_doc(folder, sha).is_file() and _saved_texture(folder, texture).is_file()
        assert 'puppet_export_failures' not in phases
        shutil.rmtree(folder / store.PROJECT_FOLDER)


def test_save_as_new_folder(tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = _project(tmp_path)
    sha, texture = _puppet('a')
    _bind(project, sha)
    first = save_project(project, tmp_path / 'first' / 'p.2byteproj')
    second = save_project(load_project(first), tmp_path / 'second' / 'p.2byteproj')
    for path in (first, second):
        assert _saved_doc(path.parent, sha).is_file() and _saved_texture(path.parent, texture).is_file()


def _nest_with(project, sha):
    """``studio_state['nestedSequences']`` with one nest whose clip shows the puppet ``sha``."""
    from dataclasses import asdict
    inner = asdict(project.video_tracks[0])
    inner['clips'][0]['effects'][KEY] = {'id': 'pup-1', 'doc': sha}
    return {'nest-1': {'version': 1, 'id': 'nest-1', 'name': '嵌套序列 1', 'video_tracks': [inner]}}


def test_puppet_inside_a_nest_is_saved_next_to_project(tmp_path):
    from twobyteasr.projects.studio_project import save_project
    project = _project(tmp_path)
    sha, _ = _puppet('nested')
    project.studio_state['nestedSequences'] = _nest_with(project, sha)
    assert KEY not in _clip(project).effects                # only the nest has a puppet
    folder = tmp_path / 'project'
    save_project(project, folder / 'p.2byteproj')
    assert _saved_doc(folder, sha).is_file()


def _blocked(folder):
    """A project folder whose ``puppets`` is a file, so no document can be copied into it."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / store.PROJECT_FOLDER).write_text('not a folder', encoding='utf-8')
    return folder


def test_unwritable_project_folder_still_saves(tmp_path, caplog):
    from twobyteasr.projects.studio_project import load_project, save_project, save_project_revision
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    project = _project(tmp_path)
    sha, _ = _puppet('a')
    _bind(project, sha)
    folder, studio = _blocked(tmp_path / 'project'), _blocked(tmp_path / 'studio-save')
    with caplog.at_level(logging.WARNING):
        path = save_project(project, folder / 'p.2byteproj')
    assert store.export_failures(folder) == (sha,)
    assert any(sha in record.getMessage() for record in caplog.records
               if record.levelno == logging.WARNING and record.name.startswith('twobyteasr.puppet'))
    assert binding(_clip(load_project(path)).effects)['doc'] == sha

    saved, _phases = save_project_revision(StudioRevisionStore(project).refresh_persistence(1, deep=True),
                                           studio / 'p.2byteproj', compact=True)
    assert saved.is_file() and store.export_failures(studio) == (sha,)     # the Studio's own save records it too

    (folder / store.PROJECT_FOLDER).unlink()
    save_project(project, path)
    assert store.export_failures(folder) == () and _saved_doc(folder, sha).is_file()
    assert store.export_failures(studio) == (sha,)
    for written in (path, saved, folder / 'backup' / 'p.previous.2byteproj', path.with_suffix('.2byteproj.bak')):
        if written.is_file():
            assert 'puppet_export_failures' not in written.read_text(encoding='utf-8')
    assert 'puppet_export_failures' not in project.studio_state


def test_a_save_after_a_failed_export_is_not_reused(tmp_path, monkeypatch):
    """Saving again without edits normally reuses the last file; not while documents are missing next to it."""
    from PySide6.QtGui import QUndoCommand
    from PySide6.QtWidgets import QApplication
    import twobyteasr.projects.studio_project as persistence
    from twobyteasr.projects.persistence_queue import puppet_export_incomplete
    from .test_studio_manual_save import _Page, drain
    app = QApplication.instance() or QApplication([])
    writes, original = [], persistence._atomic_json_blob_write
    monkeypatch.setattr(persistence, '_atomic_json_blob_write',
                        lambda path, content: writes.append(path) or original(path, content))
    project = _project(tmp_path)
    sha, _ = _puppet('a')
    _bind(project, sha)
    folder = _blocked(tmp_path / 'project')
    target = persistence.save_project(project, folder / 'p.2byteproj')
    page = _Page(project, target)
    try:
        page.undo_stack.push(QUndoCommand('dirty'))
        page.save()
        drain(page)
        assert store.export_failures(folder) == (sha,) and puppet_export_incomplete(target)
        count = len(writes)
        page.save()
        drain(page)
        assert len(writes) == count + 1                       # written again, and the export tried again
        (folder / store.PROJECT_FOLDER).unlink()
        page.save()
        drain(page)
        assert _saved_doc(folder, sha).is_file() and not puppet_export_incomplete(target)
        count = len(writes)
        page.save()
        drain(page)
        assert len(writes) == count and page._last_save_timeline['counters']['unchanged_file_reused'] == 1
    finally:
        page.deleteLater()
        app.processEvents()


# ---------------------------------------------------------------- open

def test_open_on_another_machine(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = _project(tmp_path)
    sha, texture = _puppet('a')
    _bind(project, sha)
    path = save_project(project, tmp_path / 'project' / 'p.2byteproj')
    _machine(tmp_path, monkeypatch, 'another-computer')
    assert _library_docs() == set()
    opened = load_project(path)
    assert binding(_clip(opened).effects)['doc'] == sha
    assert _library_docs() == {sha}
    assert store.get_document(sha)['format'] == '2bpuppet'
    assert store.texture_path(texture).parent.parent == store.library_root()


def test_unsaved_project_and_autosave(tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_autosave
    project = _project(tmp_path)
    sha, _ = _puppet('a')
    _bind(project, sha)
    assert store.get_document(sha)['id'] == 'pup-1'        # no path yet: the library has it
    recovery = save_autosave(project, None)
    assert recovery.parent == store.library_root().parent / 'autosaves'
    assert not list(store.library_root().parent.rglob(store.PROJECT_FOLDER))   # the library covers these
    recovered = load_project(recovery)
    assert binding(_clip(recovered).effects)['doc'] == sha and store.get_document(sha)['id'] == 'pup-1'


def test_recovery_point_in_the_project_folder_carries_its_documents(tmp_path, monkeypatch):
    """``<project>/autosave/`` is used whenever it exists; such a recovery point moves with the project."""
    from twobyteasr.projects.studio_project import load_project, save_autosave, save_autosave_revision, save_project
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    project = _project(tmp_path)
    folder = tmp_path / 'project'
    path = save_project(project, folder / 'p.2byteproj')     # no puppet yet: nothing next to it
    (folder / 'autosave').mkdir()
    sha, texture = _puppet('recovered')
    _bind(project, sha)
    recovery = save_autosave(project, path)
    assert recovery.parent == folder / 'autosave'
    assert _saved_doc(folder, sha).is_file() and _saved_texture(folder, texture).is_file()
    shutil.rmtree(folder / store.PROJECT_FOLDER)
    frozen, _phases = save_autosave_revision(StudioRevisionStore(project).refresh_persistence(2, deep=True),
                                             path, session_id='s1')
    assert frozen.parent == folder / 'autosave' and _saved_doc(folder, sha).is_file()   # the Studio's own writer
    _machine(tmp_path, monkeypatch, 'another-computer')
    for point in (recovery, frozen):
        opened = load_project(point)
        assert store.get_document(binding(_clip(opened).effects)['doc'])['id'] == 'pup-1'
    assert _library_docs() == {sha}


def _nests_decoded_by_autosave(project, path, monkeypatch, *, generation, blob):
    """Autosave ``project`` the Studio's way (a frozen revision) into its own ``autosave/`` folder and say
    whether its ``nestedSequences`` entry was decoded. ``blob``: hold that entry as a document's marshal blob."""
    import marshal
    from dataclasses import replace
    import twobyteasr.projects.studio_revisions as revisions
    from twobyteasr.projects.studio_project import save_autosave_revision
    revision = revisions.StudioRevisionStore(project).refresh_persistence(generation, deep=True)
    assert isinstance(revision.studio_state, revisions.FrozenMap)
    entries = dict(revision.studio_state.items)
    if blob:
        entries['nestedSequences'] = revisions.FrozenBlob(marshal.dumps(revisions.thaw_json(entries['nestedSequences'])))
        revision = replace(revision, studio_state=revisions.FrozenMap(tuple(sorted(entries.items()))))
    nests, decoded, real = entries['nestedSequences'], [], revisions.thaw_json
    monkeypatch.setattr(revisions, 'thaw_json', lambda value: decoded.append(value) or real(value))
    try:
        target, _phases = save_autosave_revision(revision, path, session_id='s1')
    finally:
        monkeypatch.setattr(revisions, 'thaw_json', real)
    assert target.parent == path.parent / 'autosave'
    return any(value is nests for value in decoded)


def test_frozen_autosave_does_not_decode_nests_without_a_puppet(tmp_path, monkeypatch):
    """Every new project has its own autosave/ folder: the check on each autosave must stay cheap."""
    from dataclasses import asdict
    from twobyteasr.projects.studio_project import save_project
    project = _project(tmp_path)
    project.studio_state['nestedSequences'] = {'nest-1': {
        'version': 1, 'id': 'nest-1', 'name': '嵌套序列 1', 'video_tracks': [asdict(project.video_tracks[0])]}}
    folder = tmp_path / 'project'
    path = save_project(project, folder / 'p.2byteproj')
    (folder / 'autosave').mkdir()
    for generation, blob in ((2, False), (3, True)):
        assert not _nests_decoded_by_autosave(project, path, monkeypatch, generation=generation, blob=blob)
    assert not (folder / store.PROJECT_FOLDER).exists()


def test_frozen_autosave_exports_a_puppet_inside_a_nest(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import save_project
    project = _project(tmp_path)
    folder = tmp_path / 'project'
    path = save_project(project, folder / 'p.2byteproj')
    (folder / 'autosave').mkdir()
    for generation, blob in ((2, False), (3, True)):
        sha, texture = _puppet(f'nested-{blob}')
        project.studio_state['nestedSequences'] = _nest_with(project, sha)
        assert KEY not in _clip(project).effects                # only the nest has a puppet
        assert _nests_decoded_by_autosave(project, path, monkeypatch, generation=generation, blob=blob)
        assert _saved_doc(folder, sha).is_file() and _saved_texture(folder, texture).is_file()


def test_nested_edit_copy_resolves(tmp_path, data_root):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = _project(tmp_path)
    sha, _ = _puppet('a')
    _bind(project, sha)
    saved = save_project(project, tmp_path / 'project' / 'p.2byteproj')
    working = data_root / 'nested-edit' / 'x' / 'nest.2byteproj'
    working.parent.mkdir(parents=True)
    shutil.copyfile(saved, working)
    assert not (working.parent / store.PROJECT_FOLDER).exists()
    opened = load_project(working)
    doc = binding(_clip(opened).effects)['doc']
    assert store.get_document(doc, project_folder=store.project_folder_for(working))['id'] == 'pup-1'


def test_backup_previous_resolves(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = _project(tmp_path)
    sha, _ = _puppet('a')
    _bind(project, sha)
    folder = tmp_path / 'project'
    (folder / 'backup').mkdir(parents=True)
    path = save_project(project, folder / 'p.2byteproj')
    save_project(project, path)
    previous = folder / 'backup' / 'p.previous.2byteproj'
    assert previous.is_file()
    _machine(tmp_path, monkeypatch, 'another-computer')
    opened = load_project(previous)
    assert store.get_document(binding(_clip(opened).effects)['doc'])['id'] == 'pup-1'
    assert _library_docs() == {sha}


def test_missing_doc_does_not_break_open(tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = _project(tmp_path)
    sha, _ = _puppet('a')
    _bind(project, sha)
    folder = tmp_path / 'project'
    path = save_project(project, folder / 'p.2byteproj')
    _saved_doc(folder, sha).unlink()
    (store.library_root() / f'{sha}{DOC_SUFFIX}').unlink()
    opened = load_project(path)
    assert binding(_clip(opened).effects)['doc'] == sha
    with pytest.raises(PuppetStoreError) as caught:
        store.get_document(sha, project_folder=folder)
    assert caught.value.code == 'missing'


def _newer_doc(folder):
    """A document from a later version of the program, stored under its own sha in ``folder``."""
    doc = dict(new_document(puppet_id='pup-9', name='新版', width=8, height=8, texture_sha='e' * 64), version=2)
    sha = digest(doc)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f'{sha}{DOC_SUFFIX}').write_bytes(canonical_bytes(doc))
    return sha


def test_damaged_or_newer_doc_does_not_break_saving_or_opening(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = _project(tmp_path)
    good, _ = _puppet('a')
    _bind(project, good)
    newer = _newer_doc(store.library_root())               # from a later version of the program
    project.studio_state['nestedSequences'] = _nest_with(project, newer)
    folder = tmp_path / 'project'
    path = save_project(project, folder / 'p.2byteproj')
    assert store.export_failures(folder) == (newer,) and _saved_doc(folder, good).is_file()
    _saved_doc(folder, good).write_bytes(b'{"broken": ')   # damaged on the way to the other computer
    _newer_doc(folder / store.PROJECT_FOLDER)
    _machine(tmp_path, monkeypatch, 'another-computer')
    opened = load_project(path)
    assert binding(_clip(opened).effects)['doc'] == good
    assert referenced_docs({'studio_state': opened.studio_state}) == {newer}
    assert _library_docs() == set()
    with pytest.raises(PuppetStoreError) as caught:
        store.get_document(good, project_folder=folder)
    assert caught.value.code == 'corrupt'
    with pytest.raises(PuppetDocumentError) as too_new:
        store.get_document(newer, project_folder=folder)
    assert too_new.value.code == 'newer_version'


def test_malformed_binding_is_ignored(tmp_path):
    from twobyteasr.projects.studio_project import load_project, save_project
    project = _project(tmp_path)
    clip = _clip(project)
    clip.effects = dict(clip.effects, **{KEY: 'junk'})
    assert binding(clip.effects) is None
    folder = tmp_path / 'project'
    path = save_project(project, folder / 'p.2byteproj')
    assert not (folder / store.PROJECT_FOLDER).exists()
    assert _clip(load_project(path)).effects[KEY] == 'junk'


def test_project_without_puppet_never_imports_puppet(tmp_path):
    code = r'''
import sys
from pathlib import Path
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, SubtitleProject, load_project,
                                                save_autosave, save_autosave_revision, save_project,
                                                save_project_revision)
from twobyteasr.projects.studio_revisions import StudioRevisionStore
folder = Path(sys.argv[1])
(folder / 'autosave').mkdir()
project = SubtitleProject(media=StudioMedia(str(folder / 'film.png'), 'film.png', 1000, 'plain', width=64, height=48),
                          cues=[StudioCue('cue', 0, 900, 'x')])
project.validate()
path = save_project(project, folder / 'plain.2byteproj')
again = load_project(save_project(project, path))
save_project_revision(StudioRevisionStore(again).refresh_persistence(1, deep=True), path, compact=True)
load_project(save_autosave(load_project(path), path))
save_autosave_revision(StudioRevisionStore(again).refresh_persistence(2, deep=True), path, session_id='s1')
from twobyteasr.projects.persistence_queue import puppet_export_incomplete
assert not puppet_export_incomplete(path)
loaded = sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet'))
print('puppet modules:', loaded)
raise SystemExit(1 if loaded or not path.is_file() else 0)
'''
    completed = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(tmp_path)], cwd=ROOT,
                               capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert 'puppet modules: []' in completed.stdout


# ---------------------------------------------------------------- cleanup

def _age_library():
    for path in store.library_root().rglob('*'):
        if path.is_file():
            os.utime(path, (OLD, OLD))


def test_prune_keeps_history_and_autosave_refs(page, tmp_path, data_root):
    from twobyteasr.projects.studio_project import save_autosave
    from twobyteasr.studio import nested_sequence_ui
    history, history_texture = _puppet('history')
    current, _ = _puppet('current')
    recovered, _ = _puppet('recovered')
    own, _ = _puppet('own-recovery')
    unused, unused_texture = _puppet('unused')
    _push(page, history)
    _push(page, current)                                   # only the undo history names ``history`` now
    shutil.rmtree(data_root / 'autosaves', ignore_errors=True)   # not kept by the page's own recovery point
    other = _project(tmp_path, 'other')
    _bind(other, recovered)
    save_autosave(other, None)                             # an unsaved project's recovery point names it
    own_folder = Path(page.project_path).parent / 'autosave'   # the open project's own recovery folder
    own_folder.mkdir()
    (own_folder / 'earlier.2byteproj').write_text(json.dumps({'puppet': {'id': 'pup-1', 'doc': own}}),
                                                 encoding='utf-8')
    _age_library()
    nested_sequence_ui.schedule_puppet_cleanup(days=7).join(30)
    assert _library_docs() == {history, current, recovered, own}
    assert store.texture_path(history_texture)
    assert not (store.library_root() / store.TEXTURE_FOLDER / f'{unused_texture}.png').exists()
    assert unused not in _library_docs()


class _Untouchable:
    """A ripple's caption root: reading it would write every caption out."""

    def field(self, name):
        raise AssertionError(f'the caption half was read ({name})')


def _ripple_node(nested_sha):
    """An undo-history node of a ripple whose changed studio_state (``CaptionChange.small``) names a
    puppet document only through a nest."""
    import marshal
    from twobyteasr.projects.edit_journal import CaptionChange, JournalRecords
    nest = {'nest-1': {'video_tracks': [{'clips': [{'effects': {KEY: {'id': 'pup-1', 'doc': nested_sha}}}]}]}}
    small = marshal.dumps(({'nestedSequences': {}}, {'nestedSequences': nest}), 2)
    captions = CaptionChange(_Untouchable(), _Untouchable(), small)
    return {'label': '波纹删除', 'delta': JournalRecords.of([[['edit_sequence'], {'a': 1}, {'a': 2}]], captions)}


def test_history_text_reads_a_ripples_state_but_not_its_captions(data_root):
    from twobyteasr.projects.edit_journal import CaptionChange, JournalRecords
    from twobyteasr.studio.nested_sequence_ui import _history_text
    nested, _ = _puppet('ripple-nest')
    assert nested in store.shas_in_text(_history_text([_ripple_node(nested)]))
    damaged = {'label': '波纹', 'delta': JournalRecords.of([[['edit_sequence'], {}, {'doc': nested}]],
                                                          CaptionChange(_Untouchable(), _Untouchable(), b'\x00junk'))}
    assert nested in store.shas_in_text(_history_text([damaged]))   # an unreadable state part is skipped


def test_prune_keeps_a_document_only_a_ripples_state_names(page, monkeypatch, data_root):
    from twobyteasr.studio import history_drawer_ui, nested_sequence_ui
    nested, nested_texture = _puppet('ripple-nest')
    unused, _ = _puppet('unused')
    real_journal = history_drawer_ui.journal

    def journal(project):
        graph = real_journal(project)
        return {**graph, 'nodes': {**graph['nodes'], 'ripple': _ripple_node(nested)}}
    monkeypatch.setattr(history_drawer_ui, 'journal', journal)
    shutil.rmtree(data_root / 'autosaves', ignore_errors=True)
    _age_library()
    nested_sequence_ui.schedule_puppet_cleanup(days=7).join(30)
    assert nested in _library_docs() and unused not in _library_docs()
    assert store.texture_path(nested_texture)


@pytest.fixture
def storage_policy():
    """The storage settings service; whatever a test changes in its policy is put back afterwards."""
    from twobyteasr.storage.storage_service import StorageService
    service = StorageService()
    before = service.policy()
    path = service.policy_path
    saved = path.read_bytes() if path.is_file() else None
    try:
        yield service
    finally:
        if saved is None:
            path.unlink(missing_ok=True)
        else:
            path.write_bytes(saved)
        assert StorageService().policy() == before


def test_puppet_cleanup_runs_with_the_nest_cleanup(page, monkeypatch, data_root, storage_policy):
    from twobyteasr.exports import nested_render
    from twobyteasr.studio import nested_sequence_ui
    calls, called = [], threading.Event()

    def prune(keep, *, days):
        calls.append((set(keep), days))
        called.set()
        return []
    monkeypatch.setattr(store, 'prune', prune)
    monkeypatch.setattr(nested_render, 'prune', lambda keep, **options: {})
    service = storage_policy
    service.save_policy(dict(service.policy(), enabled=True, retention_days=11))
    assert not store.library_root().exists()
    nested_sequence_ui.schedule_cleanup(page, force=True).join(10)
    assert not called.wait(1) and calls == []              # no library, no puppets: nothing at all
    assert nested_sequence_ui.schedule_puppet_cleanup(days=11) is None

    sha, _ = _puppet('a')
    _push(page, sha)
    nested_sequence_ui.schedule_cleanup(page, force=True).join(10)
    assert called.wait(30)
    (keep, days), = calls                                  # pages of earlier tests still alive add their own
    assert sha in keep and days == 30                      # the storage setting, but never under 30 days
    service.save_policy(dict(service.policy(), enabled=False))
    calls.clear()
    called.clear()
    assert nested_sequence_ui.schedule_cleanup(page, force=True) is None
    assert not called.wait(1) and calls == []


# ---------------------------------------------------------------- the undo history's documents travel too (2026-12-10)

def test_every_document_in_the_undo_history_is_saved(page, tmp_path):
    from twobyteasr.projects.studio_project import save_project
    made = [_puppet(tag) for tag in 'abc']
    for sha, _texture in made:
        _push(page, sha)
    folder = tmp_path / 'project'
    save_project(page.project, folder / 'p.2byteproj')
    for sha, texture in made:
        assert _saved_doc(folder, sha).is_file() and _saved_texture(folder, texture).is_file()


def test_history_only_documents_are_saved(page, tmp_path):
    from twobyteasr.projects.studio_project import save_project
    sha, texture = _puppet('a')
    _push(page, sha)
    _push(page, None, '去掉木偶')
    assert not any(KEY in clip.effects for track in page.project.video_tracks for clip in track.clips)
    folder = tmp_path / 'project'
    save_project(page.project, folder / 'p.2byteproj')
    assert _saved_doc(folder, sha).is_file() and _saved_texture(folder, texture).is_file()


def test_formal_save_carries_history_documents(page, tmp_path):
    from twobyteasr.projects.studio_project import save_project_revision
    from twobyteasr.projects.studio_revisions import StudioRevisionStore
    a, _ = _puppet('a')
    b, _ = _puppet('b')
    _push(page, a)
    _push(page, b)
    folder = tmp_path / 'formal'
    for compact in (False, True):
        revision = StudioRevisionStore(page.project).refresh_persistence(1, deep=True)
        save_project_revision(revision, folder / 'p.2byteproj', compact=compact)
        assert _saved_doc(folder, a).is_file() and _saved_doc(folder, b).is_file(), compact
        shutil.rmtree(folder / store.PROJECT_FOLDER)


def test_undo_target_readable_on_another_machine(page, tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_project
    a, _ = _puppet('a')
    b, _ = _puppet('b')
    _push(page, a)
    _push(page, b)
    folder = tmp_path / 'project'
    path = save_project(page.project, folder / 'p.2byteproj')
    _machine(tmp_path, monkeypatch, 'another-computer')
    load_project(path)
    assert _library_docs() == {a, b}
    assert store.get_document(a)['id'] == 'pup-1'                          # taken into this computer's library
    assert store.get_document(a, project_folder=folder)['id'] == 'pup-1'


def _history_node(label, delta, parent='root'):
    """An undo-history node shaped as history_drawer_ui writes one."""
    return {'parent': parent, 'time': '2026-12-10T08:00:00.000+00:00', 'label': label, 'delta': delta, 'star': False}


def test_project_without_puppet_history_reads_no_history(tmp_path, monkeypatch):
    """A computer that never had a puppet has neither folder: no save or open reads the undo history."""
    from twobyteasr.projects import edit_journal
    from twobyteasr.projects.studio_project import load_project, save_project, save_project_revision
    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, StudioRevisionStore
    calls, real = [], edit_journal.texts_mentioning
    monkeypatch.setattr(edit_journal, 'texts_mentioning', lambda graph, word: calls.append(word) or real(graph, word))
    project = _project(tmp_path)
    project.studio_state[EDIT_JOURNAL_KEY] = {'head': 'n1', 'nodes': {
        'n1': _history_node('改字幕', [[['cues', 0, 'text'], ['木偶'], ['兔白']]])}}
    folder = tmp_path / 'project'
    path = save_project(project, folder / 'p.2byteproj')
    save_project_revision(StudioRevisionStore(project).refresh_persistence(1, deep=True), path, compact=True)
    load_project(path)
    assert calls == [] and not store.library_root().exists() and not (folder / store.PROJECT_FOLDER).exists()

    code = r'''
import sys
from pathlib import Path
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, SubtitleProject, load_project, save_project,
                                                save_project_revision)
from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY, StudioRevisionStore
folder = Path(sys.argv[1])
project = SubtitleProject(media=StudioMedia(str(folder / 'film.png'), 'film.png', 1000, 'plain', width=64, height=48),
                          cues=[StudioCue('cue', 0, 900, 'x')])
project.validate()
project.studio_state[EDIT_JOURNAL_KEY] = {'head': 'n1', 'nodes': {'n1': {
    'parent': 'root', 'time': '2026-12-10T08:00:00.000+00:00', 'label': '改字幕',
    'delta': [[['cues', 0, 'text'], ['x'], ['y']]], 'star': False}}}
path = save_project(project, folder / 'plain.2byteproj')
save_project_revision(StudioRevisionStore(load_project(path)).refresh_persistence(1, deep=True), path, compact=True)
loaded = sorted(name for name in sys.modules if name.startswith('twobyteasr.puppet'))
print('puppet modules:', loaded)
raise SystemExit(1 if loaded or not path.is_file() else 0)
'''
    machine = tmp_path / 'fresh-machine'
    completed = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(tmp_path)], cwd=ROOT,
                               env=dict(os.environ, **{'2BYTEASR_USER_DATA_ROOT': str(machine)}),
                               capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert 'puppet modules: []' in completed.stdout


def test_texts_mentioning_reads_plain_frozen_and_packed(monkeypatch):
    from twobyteasr.projects import edit_journal
    from twobyteasr.projects.studio_revisions import FrozenBlob
    monkeypatch.setattr(edit_journal, '_LACKING', set())
    a, b = 'a' * 64, 'b' * 64
    nodes = {f'n{index}': _history_node(f'改字幕 {index}', [[['cues', index, 'text'], ['旧'], ['新']]])
             for index in range(4)}
    nodes['bound'] = _history_node('换木偶', [[['video_tracks', 0, 'clips', 0, 'effects', KEY], [],
                                              [{'id': 'pup-1', 'doc': a}]]])
    long_delta = [[['cues', index, 'start'], [index], [index + 1]] for index in range(edit_journal.PACK_FROM)]
    nodes['packed'] = edit_journal.compact_node(_history_node('波纹', long_delta + [
        [['video_tracks', 0, 'clips', 1, 'effects'], [{}], [{KEY: {'id': 'pup-2', 'doc': b}}]]]))
    assert isinstance(nodes['packed']['delta'], edit_journal.JournalRecords)
    graph = {'head': 'packed', 'nodes': nodes}
    frozen = edit_journal.JournalFreezer().freeze(graph)
    whole = FrozenBlob.capture(edit_journal.plain_graph(graph))
    assert any(isinstance(node, FrozenBlob) for _key, node in dict(frozen.items)['nodes'].items)
    assert dict(edit_journal.journal_nodes(frozen))['packed'] is nodes['packed']        # packed: the node itself
    for form in (graph, frozen, whole):
        assert sorted(key for key, _node in edit_journal.journal_nodes(form)) == sorted(nodes)
        texts = edit_journal.texts_mentioning(form, 'puppet')
        assert len(texts) == 2 and a in texts[0] + texts[1] and b in texts[0] + texts[1], form
    assert edit_journal.texts_mentioning(None, 'puppet') == []

    read, real = [], edit_journal.searchable
    monkeypatch.setattr(edit_journal, 'searchable', lambda node: read.append(node['label']) or real(node))
    monkeypatch.setattr(edit_journal, '_LACKING', set())
    first = edit_journal.texts_mentioning(graph, 'puppet')
    assert len(read) == len(nodes)
    read.clear()
    assert edit_journal.texts_mentioning(graph, 'puppet') == first
    assert sorted(read) == sorted(['换木偶', '波纹'])                   # the unchanged nodes without it are not read
    read.clear()
    assert edit_journal.texts_mentioning(frozen, 'puppet') == first and sorted(read) == sorted(['换木偶', '波纹'])
    read.clear()
    assert len(edit_journal.texts_mentioning(graph, '改字幕')) == 4 and len(read) == len(nodes)   # per word


def test_history_text_is_unchanged(page):
    from twobyteasr.projects.edit_journal import searchable
    from twobyteasr.studio import history_drawer_ui
    from twobyteasr.studio.nested_sequence_ui import _history_text
    a, _ = _puppet('a')
    b, _ = _puppet('b')
    _push(page, a)
    _push(page, b)
    nodes = list(history_drawer_ui.journal(page.project)['nodes'].values())
    text = _history_text(nodes)
    assert json.loads(text) == [json.loads(searchable(node)) for node in nodes]
    assert a in text and b in text


def _clip_documents_travel_despite_the_history(tmp_path, monkeypatch, caplog):
    """Save, then open on another computer, a project whose clip shows ``a`` while reading its undo history
    raises: ``a`` is copied and adopted all the same, each time with one log record and no exception."""
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.projects.studio_revisions import EDIT_JOURNAL_KEY
    project = _project(tmp_path)
    a, _ = _puppet('a')
    _bind(project, a)
    project.studio_state[EDIT_JOURNAL_KEY] = {'head': 'n1', 'nodes': {
        'n1': _history_node('改字幕', [[['cues', 0, 'text'], ['木偶'], ['兔白']]])}}
    folder = tmp_path / 'project'

    def logged():
        return [record.name for record in caplog.records if record.levelno >= logging.WARNING and (
            record.name.startswith('twobyteasr.puppet') or record.name == 'twobyteasr.projects.studio_project')]
    with caplog.at_level(logging.WARNING):
        path = save_project(project, folder / 'p.2byteproj')
        saved, save_log = _saved_doc(folder, a).is_file(), logged()
        store.export_to_project([a], folder)               # so the open below does not depend on the save above
        caplog.clear()
        _machine(tmp_path, monkeypatch, 'another-computer')
        load_project(path)
        adopted, open_log = _library_docs() == {a}, logged()
    one = ['twobyteasr.puppet.project_io']
    assert (saved, save_log, adopted, open_log) == (True, one, True, one)


def test_unreadable_history_still_carries_the_clips_documents(tmp_path, monkeypatch, caplog):
    from twobyteasr.projects import edit_journal

    def unreadable(graph, word):
        raise RuntimeError('the undo history cannot be read')
    monkeypatch.setattr(edit_journal, 'texts_mentioning', unreadable)
    _clip_documents_travel_despite_the_history(tmp_path, monkeypatch, caplog)


def test_corrupt_packed_history_node_still_carries_the_clips_documents(tmp_path, monkeypatch, caplog):
    import zlib
    import twobyteasr.projects.studio_project as persistence
    from twobyteasr.projects import edit_journal
    monkeypatch.setattr(edit_journal, '_LACKING', set())
    corrupt = {'head': 'packed', 'nodes': {
        'packed': _history_node('波纹', edit_journal.JournalRecords(b'\x78 not zlib data'))}}
    with pytest.raises(zlib.error):                       # the real reading code raises on it
        edit_journal.texts_mentioning(corrupt, 'puppet')
    # A file on disk holds no packed node and a frozen save would fail to write one, so hand it over here.
    monkeypatch.setattr(persistence, '_journal_in', lambda payload: corrupt)
    _clip_documents_travel_despite_the_history(tmp_path, monkeypatch, caplog)
