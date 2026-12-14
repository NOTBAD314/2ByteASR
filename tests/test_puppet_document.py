"""Puppet document model and content-addressed store (twobyteasr/puppet, no Qt)."""
import copy
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

import pytest

from tests import puppet_chain_cases as chain_cases
from tests import puppet_rig_cases as rig_cases
from twobyteasr.puppet import store
from twobyteasr.puppet.document import (
    PuppetDocumentError, canonical_bytes, digest, new_document, revision, validate)
from twobyteasr.puppet.store import PuppetStoreError

ROOT = Path(__file__).resolve().parents[1]
PNG = b'\x89PNG\r\n\x1a\n' + b'fixture-texture'
OLD = time.time() - 30 * 86400


@pytest.fixture(autouse=True)
def data_root(tmp_path, monkeypatch):
    root = tmp_path / 'data'
    monkeypatch.setattr('twobyteasr.projects.studio_project.studio_data_root', lambda: root)
    monkeypatch.setattr(store, '_TEXTURE_CHECKS', {})
    monkeypatch.setattr(store, '_EXPORT_FAILURES', {}, raising=False)
    return root


def _doc(png=PNG, name='兔白', puppet_id='pup-1', width=640, height=480):
    sha = hashlib.sha256(png).hexdigest()
    return new_document(puppet_id=puppet_id, name=name, width=width, height=height, texture_sha=sha)


def _rigged():
    doc = _doc()
    doc['meshes'] = [{'id': 'm0', 'part': 'p0', 'vertices': [0, 0, 10, 0, 0, 10],
                      'uvs': [0, 0, 1, 0, 0, 1], 'triangles': [0, 1, 2],
                      'generator': {'kind': 'alpha_contour', 'threshold': 0.5}, 'weights': None}]
    doc['pins'] = [{'id': 'q0', 'mesh': 'm0', 'position': [1, 1], 'kind': 'position', 'stiffness': 1.0},
                   {'id': 'q1', 'mesh': 'm0', 'position': [9, 1], 'kind': 'bend'}]
    doc['chains'] = [{'id': 'c0', 'name': '头发', 'kind': 'pins', 'nodes': ['q0', 'q1'],
                      'preset': 'breeze', 'params': {'stiffness': 300, 'wind': {'gust': 0.2}}, 'seed': 7}]
    return doc


def _project_copy(folder, doc, png=PNG):
    puppets = folder / store.PROJECT_FOLDER
    (puppets / 'textures').mkdir(parents=True, exist_ok=True)
    sha = digest(doc)
    (puppets / f'{sha}{store.DOC_SUFFIX}').write_bytes(canonical_bytes(doc))
    (puppets / 'textures' / f'{hashlib.sha256(png).hexdigest()}.png').write_bytes(png)
    return sha


def test_new_document_validates_and_round_trips(data_root):
    doc = _doc()
    assert validate(doc) == doc
    assert doc['format'] == '2bpuppet' and doc['version'] == 1
    assert doc['canvas'] == {'width': 640, 'height': 480}
    texture_sha = hashlib.sha256(PNG).hexdigest()
    assert doc['textures'] == [{'id': 't0', 'file': f'textures/{texture_sha}.png', 'sha256': texture_sha,
                                'width': 640, 'height': 480}]
    part = doc['parts'][0]
    assert (part['id'], part['texture'], part['rect'], part['origin'], part['order'], part['visible'],
            part['tags']) == ('p0', 't0', [0, 0, 640, 480], [0, 0], 0, True, [])
    assert doc['meshes'] == doc['pins'] == doc['chains'] == []
    assert doc['provenance']['source'] == 'png'

    sha = store.put_document(doc)
    assert sha == digest(doc) == hashlib.sha256(canonical_bytes(doc)).hexdigest()
    assert (store.library_root() / f'{sha}.2bpuppet.json').is_file()
    assert store.library_root() == data_root / 'puppet-docs'
    assert store.get_document(sha) == doc
    assert revision(sha) == sha[:16]

    rigged = _rigged()
    assert validate(rigged) == rigged
    rigged['chains'][0].update(kind='bones', nodes=['bone-not-checked-in-v1'])
    validate(rigged)


def test_validate_returns_a_deep_copy():
    doc = _rigged()
    checked = validate(doc)
    checked['meshes'][0]['vertices'].append(5)
    checked['parts'][0]['tags'].append('x')
    assert doc == _rigged()


def test_stage_margin():
    doc = _doc(width=2048, height=1024)
    assert doc['stage'] == {'x': -512, 'y': -256, 'width': 3072, 'height': 1536}
    assert new_document(puppet_id='p', name='n', width=100, height=40, texture_sha='a' * 64,
                        margin=0.5)['stage'] == {'x': -50, 'y': -20, 'width': 200, 'height': 80}


def test_unknown_sections_survive(data_root):
    doc = _doc()
    doc['physics'] = [{'id': 'b'}]
    doc['x_future'] = {'a': 1}
    checked = validate(doc)
    assert checked['physics'] == [{'id': 'b'}]
    assert checked['x_future'] == {'a': 1}
    assert store.get_document(store.put_document(doc)) == doc


def _set(path, value):
    def mutate(doc):
        target = doc
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
    return mutate


def _duplicate_part(doc):
    doc['parts'].append(copy.deepcopy(doc['parts'][0]))


def _mesh(**changes):
    return _set(('meshes', 0), dict(_rigged()['meshes'][0], **changes))


@pytest.mark.parametrize('mutate, code, mentions', [
    (_set(('format',), 'x'), 'bad_format', ('format',)),
    (_set(('version',), 2), 'newer_version', ('version',)),
    (_set(('version',), 0), 'bad_format', ('version',)),
    (_set(('version',), '1'), 'bad_format', ('version',)),
    (_set(('parts', 0, 'texture'), 'nope'), 'bad_reference', ('parts', 'p0', 'nope')),
    (_duplicate_part, 'bad_reference', ('parts', 'p0')),
    (_set(('meshes', 0, 'part'), 'nope'), 'bad_reference', ('meshes', 'm0')),
    (_set(('pins', 0, 'mesh'), 'nope'), 'bad_reference', ('pins', 'q0')),
    (_set(('chains', 0, 'nodes'), ['q0', 'nope']), 'bad_reference', ('chains', 'c0')),
    (_set(('pins', 0, 'kind'), 'glue'), 'bad_value', ('pins', 'q0')),
    (_set(('pins', 0, 'stiffness'), float('inf')), 'bad_value', ('pins', 'q0')),
    (_set(('meshes', 0, 'triangles'), [0, 1, 99]), 'bad_value', ('meshes', 'm0')),
    (_set(('meshes', 0, 'triangles'), [0, 1]), 'bad_value', ('meshes', 'm0')),
    (_mesh(vertices=[0, 0, 10, 0, 0], uvs=[0, 0, 1, 0, 0], triangles=[]), 'bad_value', ('meshes', 'm0')),
    (_set(('meshes', 0, 'uvs'), [0, 0, 1, 0]), 'bad_value', ('meshes', 'm0')),
    (_set(('canvas', 'width'), float('nan')), 'bad_value', ('canvas',)),
    (_set(('stage', 'height'), 0), 'bad_value', ('stage',)),
    (_set(('parts', 0, 'rect'), [0, 0, -5, 10]), 'bad_value', ('parts', 'p0')),
    (_set(('textures', 0, 'sha256'), 'abc'), 'bad_value', ('textures', 't0')),
    (_set(('canvas', 'width'), 10 ** 400), 'bad_value', ('canvas',)),
    (_set(('parts', 0, 'order'), 10 ** 400), 'bad_value', ('parts', 'p0')),
    (_set(('meshes', 0, 'generator', 'threshold'), 10 ** 400), 'bad_value', ('meshes', 'm0')),
    (_set(('pins', 0, 'x_extra'), {'deep': [1, -10 ** 400]}), 'bad_value', ('pins', 'q0')),
    (_set(('canvas', 'height'), 10 ** 5000), 'bad_value', ('canvas', '极大的整数')),
    (_set(('version',), 10 ** 5000), 'newer_version', ('version',)),
], ids=['format', 'newer', 'version-0', 'version-str', 'part-texture', 'duplicate-part', 'mesh-part',
        'pin-mesh', 'chain-nodes', 'pin-kind', 'pin-stiffness', 'triangle-index', 'triangle-count',
        'odd-vertices', 'uv-length', 'canvas-nan', 'stage-height', 'part-rect', 'texture-sha',
        'canvas-huge-int', 'part-order-huge-int', 'nested-generator-huge-int', 'nested-unknown-key-huge-int',
        'unprintable-int', 'unprintable-version'])
def test_errors(mutate, code, mentions):
    doc = _rigged()
    mutate(doc)
    with pytest.raises(PuppetDocumentError) as caught:
        validate(doc)
    assert caught.value.code == code
    assert isinstance(caught.value, ValueError)
    for word in mentions:
        assert word in str(caught.value)


def chained(chains) -> dict:
    """A document with ``puppet_chain_cases.PINS`` on two meshes (part p1 hidden) and these chains."""
    doc = _doc(width=96, height=72)
    doc['parts'].append(dict(doc['parts'][0], id='p1', visible=False))
    doc['meshes'] = [{'id': mesh, 'part': part, 'vertices': [0, 0, 96, 0, 0, 72], 'uvs': [0, 0, 1, 0, 0, 1],
                      'triangles': [0, 1, 2]} for mesh, part in (('m0', 'p0'), ('m1', 'p1'))]
    doc['pins'] = copy.deepcopy(chain_cases.PINS)
    doc['chains'] = copy.deepcopy(chains)
    return doc


@pytest.mark.parametrize('chains, verdict', [case[1:] for case in chain_cases.CASES],
                         ids=[case[0] for case in chain_cases.CASES])
def test_chains_are_checked_as_the_engine_checks_them(chains, verdict):
    """Each rule of puppet/README.md's chains, accepted and refused; tests/test_puppet_engine_parity.py hands the
    same chains to the engine's open, which must agree."""
    doc = chained(chains)
    if verdict is None:
        assert validate(doc) == doc
        return
    code, words = verdict
    with pytest.raises(PuppetDocumentError) as caught:
        validate(doc)
    assert caught.value.code == code, str(caught.value)
    for word in words:
        assert word in str(caught.value), (word, str(caught.value))


@pytest.mark.parametrize('change, verdict', [pytest.param(change, verdict, id=name)
                                             for name, change, verdict, _shared in rig_cases.CASES])
def test_the_rig_is_checked(change, verdict, data_root):
    """Bones, weights, parameters, shapes and animations: a valid document comes back as it was given and from the
    library as well; a refused one says which section and item. tests/test_puppet_engine_parity.py gives the same
    documents to the engine."""
    doc = rig_cases.document()
    change(doc)
    if verdict is None:
        assert validate(doc) == doc
        assert store.get_document(store.put_document(doc)) == doc
        return
    with pytest.raises(PuppetDocumentError) as caught:
        validate(doc)
    code, mentions = verdict
    assert caught.value.code == code, str(caught.value)
    assert all(word in str(caught.value) for word in mentions), str(caught.value)


def _engine_ranges() -> dict:
    """The TOP / WIND / BREATH tables of puppet/engine/presets.ts: {name: {field: (low, high, off)}}."""
    text = (ROOT / 'puppet' / 'engine' / 'presets.ts').read_text(encoding='utf-8')
    number = {'-Infinity': -math.inf, 'Infinity': math.inf}
    tables = {}
    for name, body in re.findall(r'const (TOP|WIND|BREATH): Record<string, Range> = \{(.*?)\n\};', text, re.S):
        rows = re.findall(r'(\w+): \{ low: ([-\w.]+), high: ([-\w.]+)(?:, off: ([-\w.]+))? \}', body)
        tables[name] = {field: tuple(None if value == '' else number.get(value) or float(value) for value in row)
                        for field, *row in rows}
    return tables


def test_the_params_ranges_are_the_engines():
    from twobyteasr.puppet import document
    engine = _engine_ranges()
    assert set(engine) == {'TOP', 'WIND', 'BREATH'} and engine['TOP'] and engine['WIND'] and engine['BREATH']
    ours = {'TOP': document.PARAM_RANGES, 'WIND': document.NESTED_PARAM_RANGES['wind'],
            'BREATH': document.NESTED_PARAM_RANGES['breath']}
    assert set(document.NESTED_PARAM_RANGES) == {'wind', 'breath'}
    for name, table in engine.items():
        assert {field: tuple(None if v is None else float(v) for v in row) for field, row in ours[name].items()} == table, name


def test_canonical_bytes_is_key_order_independent():
    first = {'a': 1, 'b': {'y': [1, 2], 'x': '兔'}}
    second = {'b': {'x': '兔', 'y': [1, 2]}, 'a': 1}
    assert canonical_bytes(first) == canonical_bytes(second) == '{"a":1,"b":{"x":"兔","y":[1,2]}}'.encode()
    assert digest(first) == digest(second) == hashlib.sha256(canonical_bytes(first)).hexdigest()
    assert len(digest(first)) == 64


def test_put_document_keeps_matching_file_and_repairs_a_damaged_one(data_root, monkeypatch):
    doc = _doc()
    sha = store.put_document(doc)
    path = store.library_root() / f'{sha}.2bpuppet.json'
    os.utime(path, (OLD, OLD))
    writes = []
    real_write = store.write_bytes_atomic
    monkeypatch.setattr(store, 'write_bytes_atomic', lambda *args: writes.append(args) or real_write(*args))
    assert store.put_document(doc) == sha
    assert writes == []
    assert path.stat().st_mtime > OLD + 86400  # refreshed so prune treats it as recent
    path.write_bytes(path.read_bytes().replace(b'640', b'641', 1))
    assert store.put_document(doc) == sha
    assert len(writes) == 1
    assert store.get_document(sha) == doc


def test_get_prefers_project_folder_and_adopts(tmp_path, data_root):
    doc = _doc()
    project = tmp_path / 'proj'
    sha = _project_copy(project, doc)
    library_doc = store.library_root() / f'{sha}.2bpuppet.json'
    texture_sha = hashlib.sha256(PNG).hexdigest()
    assert not library_doc.exists()
    assert store.get_document(sha, project_folder=project) == doc
    assert library_doc.is_file()
    assert (store.library_root() / 'textures' / f'{texture_sha}.png').read_bytes() == PNG
    assert store.get_document(sha) == doc


def test_get_falls_back_when_one_copy_is_damaged(tmp_path, data_root):
    doc = _doc()
    project = tmp_path / 'proj'
    sha = _project_copy(project, doc)
    store.put_document(doc)
    project_doc = project / 'puppets' / f'{sha}.2bpuppet.json'
    project_doc.write_bytes(b'{' + project_doc.read_bytes())
    assert store.get_document(sha, project_folder=project) == doc


def test_missing_and_corrupt(data_root):
    with pytest.raises(PuppetStoreError) as caught:
        store.get_document('0' * 64)
    assert caught.value.code == 'missing' and '0' * 64 in str(caught.value)
    with pytest.raises(PuppetStoreError) as caught:
        store.get_document('../../escape')
    assert caught.value.code == 'missing'

    doc = _doc()
    sha = store.put_document(doc)
    path = store.library_root() / f'{sha}.2bpuppet.json'
    raw = path.read_bytes()
    path.write_bytes(raw.replace('兔白'.encode(), '兔黑'.encode(), 1))
    with pytest.raises(PuppetStoreError) as caught:
        store.get_document(sha)
    assert caught.value.code == 'corrupt' and sha in str(caught.value)
    assert isinstance(caught.value, RuntimeError)
    path.write_bytes(raw[:-1])
    with pytest.raises(PuppetStoreError) as caught:
        store.get_document(sha)
    assert caught.value.code == 'corrupt'


def test_project_folder_for_backup(tmp_path):
    project = tmp_path / 'proj'
    assert store.project_folder_for(None) is None
    assert store.project_folder_for(project / 'backup' / 'a.previous.2byteproj') == project
    assert store.project_folder_for(str(project / 'a.2byteproj')) == project
    assert store.project_folder_for(project / 'backup' / 'a.2byteproj') == project / 'backup'


def test_project_folder_for_a_recovery_point_in_the_project_folder(tmp_path):
    from twobyteasr.projects.studio_project import session_autosave_path
    project = tmp_path / 'proj'
    (project / 'autosave').mkdir(parents=True)
    for session in ('', 's1', uuid.uuid4().hex):          # the Studio's own session id is uuid4().hex
        point = session_autosave_path('project-id', project / 'film.2byteproj', session)
        assert point.parent.name == 'autosave' and store.project_folder_for(point) == point.parent.parent
    key = '0123456789abcdef01234567'
    assert store.project_folder_for(project / 'autosave' / f'{key}.2byteproj') == project
    assert store.project_folder_for(str(project / 'autosave' / f'{key}.{"a" * 32}.2byteproj')) == project
    # A user's own project that merely sits in a folder named autosave keeps that folder.
    assert store.project_folder_for(project / 'autosave' / 'film.2byteproj') == project / 'autosave'
    assert store.project_folder_for(project / 'autosave' / 'x.2byteproj') == project / 'autosave'
    assert store.project_folder_for(project / 'autosave' / f'{key[:-1]}.2byteproj') == project / 'autosave'
    assert store.project_folder_for(project / 'autosaves' / f'{key}.2byteproj') == project / 'autosaves'


def test_export_writes_doc_and_textures_and_skips_matching(tmp_path, data_root):
    texture_sha = store.put_texture(PNG)
    assert texture_sha == hashlib.sha256(PNG).hexdigest()
    doc = _doc()
    sha = store.put_document(doc)
    project = tmp_path / 'proj'
    assert store.export_to_project([sha, sha], project) == []
    project_doc = project / 'puppets' / f'{sha}.2bpuppet.json'
    project_texture = project / 'puppets' / 'textures' / f'{texture_sha}.png'
    assert json.loads(project_doc.read_bytes()) == doc
    assert project_texture.read_bytes() == PNG
    os.utime(project_doc, (OLD, OLD))
    assert store.export_to_project([sha], project) == []
    assert project_doc.stat().st_mtime == pytest.approx(OLD, abs=2)
    project_texture.write_bytes(b'damaged')
    assert store.export_to_project([sha], project) == []
    assert project_texture.read_bytes() == PNG
    assert list((project / 'puppets').rglob('*.tmp')) == []


def test_export_reports_failures_without_raising(tmp_path, data_root):
    store.put_texture(PNG)
    sha = store.put_document(_doc())
    blocker = tmp_path / 'not-a-folder'
    blocker.write_text('x', encoding='utf-8')
    assert store.export_to_project([sha], blocker) == [sha]
    missing = 'f' * 64
    assert store.export_to_project([missing, sha], tmp_path / 'proj') == [missing]


def test_export_records_its_failures_per_project_folder(tmp_path, data_root):
    store.put_texture(PNG)
    sha = store.put_document(_doc())
    project, other = tmp_path / 'proj', tmp_path / 'other'
    project.mkdir()
    (project / 'puppets').write_text('a file where the folder should be', encoding='utf-8')
    assert store.export_failures(None) == () and store.export_failures(project) == ()
    assert store.export_to_project([sha], project) == [sha]
    assert store.export_failures(project) == (sha,)
    assert store.export_failures(f'{project}/.') == (sha,)       # the same folder however it is spelled
    assert store.export_failures(other) == ()
    missing = 'f' * 64
    assert store.export_to_project([missing], project) == [missing]
    assert store.export_failures(project) == (missing,)          # the latest export replaces the record
    (project / 'puppets').unlink()
    assert store.export_to_project([sha], project) == []
    assert store.export_failures(project) == ()


def _blocked(folder):
    """A project folder whose ``puppets`` is a file, so nothing can be copied into it."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'puppets').write_text('blocked', encoding='utf-8')
    return folder


def _age_library():
    for path in store.library_root().rglob('*'):
        os.utime(path, (OLD, OLD))


def _lacking(sha):
    """The folders a document's keep marker lists."""
    return json.loads((store.library_root() / f'{sha}.keep').read_bytes())


def test_a_failed_export_keeps_the_document_until_that_folder_has_it(tmp_path, data_root):
    texture_sha = store.put_texture(PNG)
    sha = store.put_document(_doc())
    root = store.library_root()
    marker = root / f'{sha}.keep'
    project, elsewhere = _blocked(tmp_path / 'proj'), tmp_path / 'elsewhere'
    assert store.export_to_project([sha], project) == [sha]
    assert _lacking(sha) == [store._folder_key(project)]         # which folders still lack it
    assert store.export_to_project([sha], elsewhere) == []
    assert _lacking(sha) == [store._folder_key(project)]         # another project has it; this one still lacks it
    store._EXPORT_FAILURES.clear()                               # the program restarted: only the marker remembers
    assert store.export_to_project([sha], elsewhere) == []
    assert _lacking(sha) == [store._folder_key(project)]
    assert store.export_to_project(['f' * 64], project) == ['f' * 64]
    assert not (root / f'{"f" * 64}.keep').exists()               # nothing in the library to keep

    _age_library()
    assert store.prune(set(), days=1) == []                      # the library holds the only copy
    assert (root / f'{sha}.2bpuppet.json').is_file() and (root / 'textures' / f'{texture_sha}.png').is_file()
    (project / 'puppets').unlink()
    assert store.export_to_project([sha], f'{project}/.') == []  # the same folder however it is spelled
    assert not marker.exists()
    _age_library()
    assert root / f'{sha}.2bpuppet.json' in store.prune(set(), days=1)


def test_the_keep_marker_lists_every_folder_that_lacks_the_document(tmp_path, data_root):
    store.put_texture(PNG)
    sha = store.put_document(_doc())
    first, second = _blocked(tmp_path / 'first'), _blocked(tmp_path / 'second')
    assert store.export_to_project([sha], first) == [sha]
    assert store.export_to_project([sha], second) == [sha]
    assert store.export_to_project([sha], first) == [sha]         # listed once however often it fails
    assert sorted(_lacking(sha)) == sorted([store._folder_key(first), store._folder_key(second)])
    (first / 'puppets').unlink()
    assert store.export_to_project([sha], first) == []
    assert _lacking(sha) == [store._folder_key(second)]
    (second / 'puppets').unlink()
    assert store.export_to_project([sha], second) == []
    assert not (store.library_root() / f'{sha}.keep').exists()


@pytest.mark.parametrize('content', [b'', b'["unfinished', b'"one folder"', b'[1, 2]', b'\xff\xfe'],
                         ids=['empty-older-marker', 'broken-json', 'not-a-list', 'not-folder-names', 'not-utf8'])
def test_an_unreadable_keep_marker_keeps_the_document_for_unknown_folders(tmp_path, data_root, content):
    texture_sha = store.put_texture(PNG)
    sha = store.put_document(_doc())
    root = store.library_root()
    marker = root / f'{sha}.keep'
    marker.write_bytes(content)
    assert store.export_to_project([sha], tmp_path / 'proj') == []
    assert marker.read_bytes() == content                        # some folder nobody knows may still lack it
    assert store.export_to_project([sha], _blocked(tmp_path / 'blocked')) == [sha]
    assert marker.read_bytes() == content                        # not narrowed to the one folder known now
    _age_library()
    assert store.prune(set(), days=1) == []
    assert (root / f'{sha}.2bpuppet.json').is_file() and (root / 'textures' / f'{texture_sha}.png').is_file()


def test_an_explicit_empty_keep_marker_goes_with_the_next_export(tmp_path, data_root):
    store.put_texture(PNG)
    sha = store.put_document(_doc())
    marker = store.library_root() / f'{sha}.keep'
    marker.write_bytes(b'[]')
    assert store.export_to_project([sha], tmp_path / 'proj') == []
    assert not marker.exists()


def test_keep_markers_change_one_export_at_a_time(tmp_path, data_root, monkeypatch):
    store.put_texture(PNG)
    sha = store.put_document(_doc())
    folders = [_blocked(tmp_path / f'blocked-{index}') for index in range(4)]
    real_write = store.write_bytes_atomic

    def slow_write(path, content):
        if Path(path).suffix == '.keep':
            time.sleep(.05)                                      # widen the window between reading and writing
        return real_write(path, content)
    monkeypatch.setattr(store, 'write_bytes_atomic', slow_write)
    threads = [threading.Thread(target=store.export_to_project, args=([sha], folder)) for folder in folders]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    assert sorted(_lacking(sha)) == sorted(store._folder_key(folder) for folder in folders)


def test_export_hashes_an_unchanged_project_texture_once(tmp_path, data_root, monkeypatch):
    texture_sha = store.put_texture(PNG)
    sha = store.put_document(_doc())
    project = tmp_path / 'proj'
    assert store.export_to_project([sha], project) == []
    project_texture = project / 'puppets' / 'textures' / f'{texture_sha}.png'
    hashed = []
    real_file_sha = store._file_sha
    monkeypatch.setattr(store, '_file_sha', lambda path: hashed.append(Path(path)) or real_file_sha(path))
    assert store.export_to_project([sha], project) == []
    assert store.export_to_project([sha], project) == []
    assert hashed.count(project_texture) == 1


def test_adopt_from_project_copies_what_the_library_lacks(tmp_path, data_root):
    doc = _doc()
    project = tmp_path / 'proj'
    sha = _project_copy(project, doc)
    store.adopt_from_project([sha, 'e' * 64], project)
    assert store.get_document(sha) == doc
    assert store.texture_path(hashlib.sha256(PNG).hexdigest()).read_bytes() == PNG


def test_texture_path_prefers_project_folder(tmp_path, data_root):
    texture_sha = store.put_texture(PNG)
    library_texture = store.library_root() / 'textures' / f'{texture_sha}.png'
    assert store.texture_path(texture_sha) == library_texture
    project = tmp_path / 'proj'
    assert store.texture_path(texture_sha, project_folder=project) == library_texture
    _project_copy(project, _doc())
    assert store.texture_path(texture_sha, project_folder=project) == (
        project / 'puppets' / 'textures' / f'{texture_sha}.png')
    with pytest.raises(PuppetStoreError) as caught:
        store.texture_path('1' * 64)
    assert caught.value.code == 'missing'


def test_texture_path_reports_a_damaged_library_texture(data_root):
    texture_sha = store.put_texture(PNG)
    (store.library_root() / 'textures' / f'{texture_sha}.png').write_bytes(b'damaged')
    with pytest.raises(PuppetStoreError) as caught:
        store.texture_path(texture_sha)
    assert caught.value.code == 'corrupt' and texture_sha in str(caught.value)


def test_texture_path_skips_a_damaged_project_copy(tmp_path, data_root):
    texture_sha = store.put_texture(PNG)
    project = tmp_path / 'proj'
    _project_copy(project, _doc())
    (project / 'puppets' / 'textures' / f'{texture_sha}.png').write_bytes(b'damaged')
    assert store.texture_path(texture_sha, project_folder=project) == (
        store.library_root() / 'textures' / f'{texture_sha}.png')


def test_texture_path_hashes_an_unchanged_file_once(data_root, monkeypatch):
    texture_sha = store.put_texture(PNG)
    hashed = []
    real_file_sha = store._file_sha
    monkeypatch.setattr(store, '_file_sha', lambda path: hashed.append(path) or real_file_sha(path))
    path = store.texture_path(texture_sha)
    assert store.texture_path(texture_sha) == path
    assert hashed == [path]
    path.write_bytes(PNG + b'changed')
    with pytest.raises(PuppetStoreError) as caught:
        store.texture_path(texture_sha)
    assert caught.value.code == 'corrupt'
    assert hashed == [path, path]


def test_shas_in_text_lists_only_stored_documents(data_root):
    sha = store.put_document(_doc())
    unknown = 'a' * 64
    text = json.dumps({'puppet': {'doc': sha}, 'other': unknown, 'long': 'b' + sha, 'upper': sha.upper()})
    assert store.shas_in_text(text) == {sha}
    assert store.shas_in_text('') == set()


def test_prune_keeps_referenced_and_recent(data_root):
    shared, only_old, recent = b'shared-texture', b'only-old-texture', b'recent-texture'
    kept = _doc(png=shared, puppet_id='kept')
    old_shared = _doc(png=shared, puppet_id='old-shared')
    old_alone = _doc(png=only_old, puppet_id='old-alone')
    fresh = _doc(png=recent, puppet_id='fresh')
    for png in (shared, only_old, recent):
        store.put_texture(png)
    shas = {name: store.put_document(doc) for name, doc in
            (('kept', kept), ('old_shared', old_shared), ('old_alone', old_alone), ('fresh', fresh))}
    root = store.library_root()
    for name in ('kept', 'old_shared', 'old_alone'):
        os.utime(root / f'{shas[name]}.2bpuppet.json', (OLD, OLD))
    for png in (shared, only_old, recent):
        os.utime(root / 'textures' / f'{hashlib.sha256(png).hexdigest()}.png', (OLD, OLD))

    removed = store.prune({shas['kept']}, days=7)

    texture = {png: root / 'textures' / f'{hashlib.sha256(png).hexdigest()}.png'
               for png in (shared, only_old, recent)}
    assert sorted(removed) == sorted([root / f'{shas["old_shared"]}.2bpuppet.json',
                                      root / f'{shas["old_alone"]}.2bpuppet.json', texture[only_old]])
    assert sorted(p.name for p in root.glob('*.2bpuppet.json')) == sorted(
        f'{shas[name]}.2bpuppet.json' for name in ('kept', 'fresh'))
    assert texture[shared].is_file() and texture[recent].is_file()
    assert not texture[only_old].exists()


def test_prune_marks_what_it_keeps_as_used_now(data_root):
    texture_sha = store.put_texture(PNG)
    sha = store.put_document(_doc())
    root = store.library_root()
    doc_path, texture = root / f'{sha}.2bpuppet.json', root / 'textures' / f'{texture_sha}.png'
    for path in (doc_path, texture):
        os.utime(path, (OLD, OLD))
    assert store.prune({sha}, days=7) == []
    for path in (doc_path, texture):
        assert path.stat().st_mtime > time.time() - 600          # its retention starts again from now
    assert store.prune(set(), days=7) == []                      # so it is not "old" the next time either


def test_a_document_read_counts_as_used(tmp_path, data_root):
    texture_sha = store.put_texture(PNG)
    doc = _doc()
    sha = store.put_document(doc)
    root = store.library_root()
    doc_path, texture = root / f'{sha}.2bpuppet.json', root / 'textures' / f'{texture_sha}.png'
    two_days_ago = time.time() - 2 * 86400

    def made_two_days_ago():
        for path in (doc_path, texture):
            os.utime(path, (two_days_ago, two_days_ago))
    made_two_days_ago()
    assert store.get_document(sha) == doc                        # read from the library
    assert store.prune(set(), days=1) == []
    assert doc_path.is_file() and texture.is_file()

    made_two_days_ago()
    project = tmp_path / 'proj'
    _project_copy(project, doc)
    assert store.get_document(sha, project_folder=project) == doc   # read from the project, the library has it
    assert store.prune(set(), days=1) == []

    recent = time.time() - 3600
    os.utime(doc_path, (recent, recent))
    store.get_document(sha)
    assert doc_path.stat().st_mtime == pytest.approx(recent, abs=2)   # rewritten at most once a day


def test_module_is_qt_free():
    code = ('import sys; import twobyteasr.puppet.document, twobyteasr.puppet.store; '
            'bad = sorted(m for m in sys.modules if m.split(".")[0] in ("PySide6", "shiboken6", "qtawesome")); '
            'print(bad); raise SystemExit(1 if bad else 0)')
    completed = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True,
                               encoding='utf-8', errors='replace', timeout=120)
    assert completed.returncode == 0, completed.stdout + completed.stderr
