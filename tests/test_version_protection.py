"""Backup retention under slow/offline replicas, root diffs and per-caption recovery."""
from copy import deepcopy
import json
import threading

import pytest

from tests.test_unified_document import session  # noqa: F401
from twobyteasr.projects import version_service as service
from twobyteasr.projects import version_vault as vaults
from twobyteasr.projects.project_fields import table
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.projects.unified_background import capture_background
from twobyteasr.projects.unified_storage import _Encoder
from twobyteasr.storage.studio_checkpoint import _scan
from twobyteasr.studio.studio_cue_table import _cue_status


def first_version(session, v):
    page, project, _ = session
    first = v.capture(capture_background(page, project, 0, storage=True), "sample", "first")
    v.safeguard(first)
    return first


def test_slow_replica_cannot_be_pruned_by_a_second_catalog(session, tmp_path, monkeypatch):
    v = vaults.Vault(tmp_path / 'local')
    remote = tmp_path / 'remote'
    remote.mkdir()
    policy = v.options(dict(external=str(remote), count=1))
    frozen = capture_background(session[0], session[1], 0, storage=True)
    entered, release = threading.Event(), threading.Event()
    raw_mirror = service.mirror
    def slow(*args):
        entered.set()
        assert release.wait(10)
        return raw_mirror(*args)
    monkeypatch.setattr(service, 'mirror', slow)
    monkeypatch.setattr(service, 'Vault', lambda: v)
    try:
        key = service.enqueue(lambda db: db.capture(frozen, 'sample', 'slow')).result(10)
        assert entered.wait(3)
        raw = v.read(key)[0]
        latest = service.enqueue(lambda db: db.archive(raw, 'sample', '快照', 'newer')).result(10)
        reopened = vaults.Vault(v.root)
        reopened.prune(policy)
        assert reopened.pending_mirrors() == {key: str(remote), latest: str(remote)}
        assert reopened.read(key)[0] == raw and reopened.standby().read(key)[0] == raw
        assert all(not row['pinned'] for row in reopened.list())
    finally:
        release.set()
        service._replica.submit(lambda: None).result(15)
    assert not v.pending_mirrors()
    assert vaults.external_vault(remote).read(key)[0] == raw
    v.prune(policy)
    assert [row['id'] for row in v.list()] == [latest]
    assert v.list() == v.standby().list()


def test_offline_or_damaged_mirror_stays_protected_and_resumes_only_to_original_folder(session, tmp_path):
    v = vaults.Vault(tmp_path / 'local')
    offline = tmp_path / 'unplugged'
    policy = v.options(dict(external=str(offline), count=1))
    key = first_version(session, v)
    with pytest.raises(OSError):
        vaults.mirror(v, key, offline)
    v.options(dict(external=''))
    later = v.archive(v.read(key)[0], 'sample', '快照')
    v.safeguard(later)
    v.prune(policy)
    assert v.pending_mirrors() == {key: str(offline)}
    service.retry_mirrors(v)
    assert not offline.exists()
    offline.mkdir()
    # Reconfirm the now-reachable volume before testing the actual corrupt replica.
    v.options(dict(external=str(offline)))
    dest = vaults.external_vault(offline)
    vaults.replicate(v, key, dest)
    with dest.connect(True) as db:
        db.execute("UPDATE blocks SET data=x'00' WHERE k=(SELECT k FROM refs LIMIT 1)")
    with pytest.raises((ValueError, vaults.zlib.error)):
        vaults.mirror(v, key, offline)
    assert key in v.pending_mirrors()
    v.prune(policy)
    assert v.read(key)[1] == v.standby().read(key)[1]
    with pytest.raises(ValueError, match='不存在'):
        vaults.mirror(v, 'missing', offline)


def test_all_named_roots_have_a_diff_and_volatile_fields_do_not(session):
    _, project, _ = session
    before = project.to_dict()
    after = deepcopy(before)
    after.update(render_settings={'quality': 7}, glossary_ids=['a'], original_outputs={'srt': 'out.srt'},
                 report_path='elsewhere', project_id='other', updated_at='other')
    after['studio_state']['playhead_ms'] = 83
    after['asr_evidence'] = {'raw': 'unrelated evidence'}
    rows = vaults.compare(before, after)
    changed = {row[1].split('/')[0] for row in rows}
    assert changed == {'render_settings', 'glossary_ids', 'original_outputs', 'report_path'}
    for name in table()['root']['formal']:
        if name in ('cues', 'generation_metadata', 'studio_state'):
            continue
        assert vaults.compare({name: 1}, {name: 2})[0][1] == name


def edited_frame(raw, state, metadata):
    idx, blocks, _, _ = _scan(raw)
    encoder = _Encoder({})
    for key, (start, size, n) in blocks.items():
        encoder.data.extend(raw[start:start+size])
        encoder.blocks[key] = (size, n)
    for group, updates in [('studio_state', state), ('generation_metadata', metadata)]:
        for name, value in updates.items():
            idx[group][name] = encoder.put(value)
    idx['live_bytes'] = len(encoder.data)
    return encoder.frame(idx, bytes(32))


@pytest.mark.parametrize("missing", [False, True])
def test_partial_restore_uses_the_selected_word_clock_review_and_manual_translation(session, tmp_path, monkeypatch, missing):
    v = vaults.Vault(tmp_path / 'versions')
    base = v.read(first_version(session, v))[0]

    def make(title, include):
        ids = ['a', 'b'] if include else ['b']
        manual = {i: f'{title}-{i}' for i in ids}
        words = {i: [{'text': title, 'start_ms': 100, 'end_ms': 850}] for i in ids}
        receipts = {i: dict(source_cue_id=i, source_start_ms=32, source_end_ms=782,
                            word_clock_offset_ms=68, word_base_interval=[32, 782],
                            words=words[i], word_base_words=words[i], word_alignment=title) for i in ids}
        state = dict(manual_caption_text=manual, term_word_overrides={i: {'words': words[i]} for i in ids},
                     caption_timeline={'version': 1, 'instances': receipts},
                     cue_statuses={i: 'issue' if title == 'selected' else 'pending' for i in ids},
                     review_confirmations=manual, current_issue_legacy_inputs={i: [title, i] for i in ids},
                     current_issue_legacy_scopes=manual,
                     current_issue_decisions={'reviewed:' + i: {'input_version': title} for i in ids})
        metadata = dict(translations=manual,
                        translation_records=dict(target='en', records={i: {'text': manual[i], 'origin': 'manual'}
                                                                      for i in ids}, history=[]))
        return v.archive(edited_frame(base, state, metadata), 'sample', '快照', title)
    old, now = make('selected', not missing), make('present', True)
    source, present = v.read(old)[1], v.read(now)[1]
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '0')
    out = vaults.restore(v, old, tmp_path / 'new.2byteproj', base=now, field='cues', item='a')
    recovered = json.loads(out.read_bytes())
    assert present['project_id'] != recovered['project_id']
    assert v.read(old)[1] == source and v.read(now)[1] == present

    def fields(doc, i):
        state, meta = doc['studio_state'], doc['generation_metadata']
        return ([state[k].get(i) for k in ('manual_caption_text', 'term_word_overrides', 'cue_statuses',
                'review_confirmations', 'current_issue_legacy_inputs', 'current_issue_legacy_scopes')],
                state['caption_timeline']['instances'].get(i), state['current_issue_decisions'].get('reviewed:' + i),
                meta['translations'].get(i), meta['translation_records']['records'].get(i))
    assert fields(recovered, 'a') == fields(source, 'a')
    assert fields(recovered, 'b') == fields(present, 'b')
    project = SubtitleProject.from_dict(recovered)
    assert _cue_status(project, project.cues[0], {}) == ('pending' if missing else 'issue')


@pytest.mark.parametrize('label', ['轉換字形', '表記の変換', '문자 변환', 'Convert script', 'A'])
def test_real_script_conversion_takes_before_snapshot_in_any_language(session, monkeypatch, label):
    from twobyteasr.studio.studio_chinese_script import ConvertChineseScriptCommand, ScriptChange, TRADITIONAL
    page, p, _ = session
    page._versions_enabled = True
    seen = []
    monkeypatch.setattr(service, 'snapshot', lambda page, title: seen.append((p.cues[0].text, title)))
    cmd = ConvertChineseScriptCommand(p, TRADITIONAL, [ScriptChange('a', 'alpha', '轉換', 'alpha', '轉換')])
    cmd.setText(label)
    page.undo_stack.push(cmd)
    assert seen == [('alpha', label + '前')] and p.cues[0].text == '轉換'


def test_risk_uses_metadata_not_display_words(monkeypatch):
    from types import SimpleNamespace
    seen = []
    page = SimpleNamespace(_versions_enabled=True)
    monkeypatch.setattr(service, 'snapshot', lambda page, title: seen.append(title))
    for meta in (dict(command_id='delete'), dict(operation_type='ripple'), dict(risk_flags={'destructive'}),
                 dict(affected_cue_count=2), dict(cue_ids=['a', 'b'])):
        service.before_command(page, SimpleNamespace(**meta), label='neutral')
    service.before_command(page, SimpleNamespace(affected_cue_count=1), label='删除 translate')
    assert seen == ['neutral前'] * 5

def test_a_slow_disk_inside_replication_holds_no_local_read_lock(session, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    v = vaults.Vault(tmp_path / 'local')
    remote = tmp_path / 'volume'
    remote.mkdir()
    policy = v.options(dict(external=str(remote), count=1))
    first = first_version(session, v)
    raw = v.read(first)[0]
    started, release = threading.Event(), threading.Event()
    original = vaults._replicate_row
    def wait(src, dest, key):
        if key == first:
            src.execute("SELECT checksum FROM versions WHERE id=?", (key,)).fetchone()
            assert not src.in_transaction
            started.set()
            assert release.wait(8)
        return original(src, dest, key)
    monkeypatch.setattr(vaults, '_replicate_row', wait)
    with ThreadPoolExecutor(1) as thread:
        task = thread.submit(vaults.mirror, v, first, remote)
        try:
            assert started.wait(3)
            second = v.archive(raw, 'sample', '快照')
            v.safeguard(second)
            v.prune(policy)
            assert v.read(first)[0] == raw
        finally:
            release.set()
        task.result(8)
    assert first not in v.pending_mirrors() and vaults.external_vault(remote).read(first)[0] == raw


def test_restore_rebinds_only_verified_decisions_through_the_real_vault(session, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QWidget
    from tests.test_version_review import reviewed, reopened
    from twobyteasr.projects.unified_document import bind, release
    from twobyteasr.studio.history_drawer_ui import HistoryStack
    page = QWidget()
    project = page.project = SubtitleProject.from_dict(reviewed())
    page.undo_stack = HistoryStack(page)
    v = vaults.Vault(tmp_path / 'local')
    bind(project)
    try:
        old = v.capture(capture_background(page, project, 0, storage=True), 'same', 'original')
        current = v.archive(v.read(old)[0], 'same', '快照')
        monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '0')
        target = vaults.restore(v, old, tmp_path / 'partial.2byteproj', base=current, field='cues', item='a')
        full = vaults.restore(v, old, tmp_path / 'full.2byteproj', fork=True)
        for path in (target, full):
            restored = json.loads(path.read_bytes())
            assert restored['project_id'] != project.project_id
            assert not reopened(restored).by_cue
    finally:
        release(project)
        page.close()


def test_whole_track_retime_and_single_rename_are_different_risks():
    from twobyteasr.timeline.caption_retime import RetimeCuesCommand
    from twobyteasr.timeline.studio_commands import SetSpeakerCommand
    assert service.command_risk(RetimeCuesCommand.__new__(RetimeCuesCommand))['protect']
    assert not service.command_risk(SetSpeakerCommand.__new__(SetSpeakerCommand))['protect']

def test_discard_verifies_existing_shared_blocks_before_success(session, tmp_path, monkeypatch):
    vault = vaults.Vault(tmp_path / 'local')
    first = first_version(session, vault)
    raw = vault.read(first)[0]
    with vault.standby().connect(True) as db:
        db.execute("UPDATE blocks SET data=x'00' WHERE k=(SELECT k FROM refs WHERE id=? LIMIT 1)", (first,))
    monkeypatch.setattr(service, 'Vault', lambda: vault)
    events = []
    task = service.enqueue(lambda v: v.archive(raw, 'sample', '快照'), progress=events.append)
    with pytest.raises((ValueError, vaults.zlib.error)):
        task.result(timeout=10)
    assert events[-1] == '正在验证两份本机版本…'
    assert vault.read(first)[0] == raw
