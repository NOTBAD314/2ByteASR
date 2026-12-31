"""Companions with project data, old drive decisions and a licensed local typeface."""
import hashlib
import json
from pathlib import Path
import shutil

import pytest

from twobyteasr.media.reference_identity import stamp
from twobyteasr.projects import recognition_evidence_store as evidence
from twobyteasr.projects.portable_project import KEY
from twobyteasr.projects.project_snapshot import document_snapshot
from twobyteasr.projects.studio_project import detached_snapshot_payload, load_project
from twobyteasr.studio.unified_open import editable_copy
from .test_portable_archive import fixture, copy, manifest


def test_external_recognition_evidence_is_materialized_in_the_copy(tmp_path):
    raw, source, _ = fixture(tmp_path)
    rows = {f'word-{i}': {'text': f'字词证据 {i}', 'start_ms': i, 'end_ms': i+1, 'token': f'w{i}'}
            for i in range(1600)}
    raw['asr_evidence'] = rows
    raw['generation_metadata']['translation_records'] = {
        'version': 1, 'records': {'c': {'origin': 'manual', 'cleared': True, 'text': '',
                                       'previous': [{'text': '之前', 'provider': 'synthetic'}]}}}
    raw['cues'][0]['evidence_refs'] = ['word-1']
    refs = evidence.externalize(raw, source)
    assert 'asr_evidence' in refs[evidence.KEY]['fields']
    source.write_text(json.dumps(refs), encoding='utf8')
    doc = load_project(source)
    material = detached_snapshot_payload(document_snapshot(doc))
    before = {p.name: p.read_bytes() for p in source.parent.rglob('*') if p.is_file()}
    target = copy(tmp_path/'out', material, source, mode='lean')
    assert before == {p.name: p.read_bytes() for p in source.parent.rglob('*') if p.is_file()}
    source.parent.rename(tmp_path/'off')
    moved = load_project(target)
    assert moved.asr_evidence == rows and moved.cues[0].evidence_refs == ['word-1']
    assert moved.generation_metadata['translation_records'] == raw['generation_metadata']['translation_records']
    assert evidence.KEY not in json.loads(target.read_bytes())


def test_cross_project_stamp_is_checked_before_link_is_detached(tmp_path):
    raw, source, asset = fixture(tmp_path)
    original = raw['media_pool'][0]
    original['video_metadata']['projectReference'] = {
        'kind': 'asset', 'project': 'R:/Users/Other/Unrelated.2byteproj',
        'source_id': 'other-asset', 'stamp': stamp(asset)}
    copied = copy(tmp_path/'full', raw, source)
    assert 'Unrelated' not in copied.read_text('utf8')
    assert 'projectReference' not in load_project(copied).media_pool[0].video_metadata
    assert 'projectReference' in original['video_metadata']
    old = asset.stat()
    with asset.open('r+b') as f:
        f.seek(old.st_size//2)
        f.write(b'changed')
    import os
    os.utime(asset, ns=(old.st_atime_ns, old.st_mtime_ns))
    with pytest.raises(ValueError, match='跨工程引用已变化'):
        copy(tmp_path/'bad', raw, source)


def test_refused_take_is_explicit_in_the_report(tmp_path):
    raw, source, _ = fixture(tmp_path)
    blocked = [raw['media_pool'][0]['asset_id']]
    report = copy(tmp_path/'inventory', raw, source, mode='report', refused=blocked)
    assert any(i['status'] == 'missing' and i['owner'] in blocked for i in manifest(report.parent)['entries'])
    assert '工作台判定' in (report.parent/'缺失报告.txt').read_text('utf8')
    with pytest.raises(ValueError, match='离线'):
        copy(tmp_path/'wrong', raw, source, refused=blocked)


def test_recipient_can_import_twice_without_shared_media_or_source_repair(tmp_path):
    raw, source, _ = fixture(tmp_path)
    main = copy(tmp_path/'archive', raw, source)
    originals = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in main.parent.iterdir() if f.is_file()}
    first, second = editable_copy(main, register=True), editable_copy(main, register=True)
    docs = [load_project(p) for p in (main, first, second)]
    files = [Path(p.media.path) for p in docs]
    assert len({p.stat().st_ino for p in files}) == 3
    files[1].write_bytes(b'isolated')
    assert files[0].read_bytes() == files[2].read_bytes()
    assert originals == {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in main.parent.iterdir() if f.is_file()}


def test_explicit_ofl_font_retains_license_and_resolves_after_move(tmp_path):
    from twobyteasr.caption_style.font_metadata import resolve_local_face
    raw, source, _ = fixture(tmp_path)
    assets = Path(__file__).resolve().parents[1]/'assets/fonts'
    font = source.parent/'custom.ttf'
    shutil.copyfile(assets/'JetBrainsMono-Regular.ttf', font)
    raw['styles'][0].update(font_family='JetBrains Mono', font_file=str(font), font_weight=400, bold=False)
    no = copy(tmp_path/'default', raw, source)
    assert not list(no.parent.glob('*.ttf'))
    target = copy(tmp_path/'licensed', raw, source, fonts=[font])
    source.parent.rename(tmp_path/'original-offline')
    final = tmp_path/'new'
    target.parent.rename(final)
    got = load_project(final/target.name)
    style = got.styles[0]
    family, warning = resolve_local_face(style.font_family, style.font_weight, filename=style.font_file)
    assert not warning and Path(family.file).parent == final
    note, = (final/'licenses').glob('*.txt')
    assert note.read_bytes() == (assets/'JetBrainsMono-OFL.txt').read_bytes()
    assert note.relative_to(final).as_posix() in got.studio_state[KEY]['files']


def test_earlier_font_consent_cannot_be_reused_for_replaced_bytes(tmp_path):
    data, original, _ = fixture(tmp_path)
    font = original.parent/'selected.ttf'
    font.write_bytes(b'licensed-on-first-review')
    data['styles'][0]['font_file'] = str(font)
    from twobyteasr.projects.portable_inventory import Inventory
    review = Inventory(data, original, 'full', fonts=[font])
    font.write_bytes(b'different-font-after-review')
    with pytest.raises(ValueError, match='重新核对授权'):
        copy(tmp_path/'replaced', data, original, fonts=review.notices)
    assert not list((tmp_path/'replaced').iterdir())


def test_moved_donor_is_read_only_and_browsable_without_adopting_it(tmp_path):
    from twobyteasr.studio.project_references import read_shelf
    raw, source, _ = fixture(tmp_path)
    target = copy(tmp_path/'bundle', raw, source)
    new = tmp_path/'moved'
    target.parent.rename(new)
    source.parent.rename(tmp_path/'old-volume-offline')
    before = {p.name: p.read_bytes() for p in new.iterdir() if p.is_file()}
    shelf = read_shelf(new/target.name)
    assert len(shelf.assets) == 3
    assert all(Path(a.canonical_source).parent == new for a in shelf.assets.values())
    assert before == {p.name: p.read_bytes() for p in new.iterdir() if p.is_file()}


def test_alignments_follow_source_while_dialogue_and_spans_stay_exact(tmp_path):
    data, original, main = fixture(tmp_path)
    data['render_settings']['_cue_domain'] = 'timeline'
    info = {'source_path': str(main), 'source_cue_id': 'c', 'source_start_ms': 100, 'source_end_ms': 1200,
            'source_spans': [{'start_ms': 105, 'end_ms': 1196}], 'text': data['cues'][0]['text']}
    data['studio_state']['caption_timeline'] = {'version': 1, 'instances': {'c': info}}
    target = copy(tmp_path/'hand', data, original)
    assert str(main) not in target.read_text('utf8')
    moved = tmp_path/'elsewhere'
    target.parent.rename(moved)
    doc = load_project(moved/target.name)
    got = doc.studio_state['caption_timeline']['instances']['c']
    assert got == dict(info, source_path=doc.media.path)
    assert doc.media.path != str(main)


def test_wrong_stream_identity_before_initial_collection_refuses_new_binding(tmp_path, monkeypatch):
    data, original, _ = fixture(tmp_path)
    from twobyteasr.media.relocation_identity import FINGERPRINT_FIELDS
    data['media_pool'][0]['fingerprint'] = '0'*20
    def wrong(paths, **kw):
        return {p: {'status': 'available', 'identity': dict.fromkeys(FINGERPRINT_FIELDS, 1)} for p in paths}
    monkeypatch.setattr('twobyteasr.media.media_availability.probe_sources', wrong)
    with pytest.raises(ValueError, match='来源与工程记录不符'):
        copy(tmp_path/'new', data, original)
    assert not list((tmp_path/'new').glob('*.2byteproj'))
