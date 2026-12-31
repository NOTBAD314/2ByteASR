"""Schema checks use untrusted disk records, never a simplified replacement writer."""
from __future__ import annotations

import json

import pytest

from scripts.verify_document_matched import fixture
from twobyteasr.projects import studio_project as disk
from twobyteasr.projects import unified_storage
from twobyteasr.storage import studio_checkpoint as sealed


def sample(folder, modify):
    path = folder/'legacy.2byteproj'
    data = fixture(folder/'missing.mp4', 3, 3)
    modify(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')
    return path


@pytest.mark.parametrize('change', [
    lambda d: d['audio_tracks'][0]['clips'].append('new clip record'),
    lambda d: d['av_track_groups'][0].update(video_track_id='deleted'),
    lambda d: d['video_tracks'][0]['clips'][0].update(effects={'chromaKey': {'future': [0, 1]}}),
    lambda d: d['video_tracks'][0]['clips'][0].update(effects={'blendMode': 'not-installed'}),
    lambda d: d['edit_sequence'].update(clip_candidates=[{'id': 'protected', 'recommended_range': {'anchors': [3]}}]),
    lambda d: d.update(edit_history=[{'label': 'first'}, 'opaque']),
    lambda d: d.update(generation_metadata={'model_info': {'evidence_number': (1 << 91) + 1}}),
])
def test_no_silent_normalization_of_unreadable_records(tmp_path, change):
    path = sample(tmp_path, change)
    before = path.read_bytes()
    with pytest.raises(disk.ProjectValidationError):
        disk.load_project(path)
    assert path.read_bytes() == before and not disk.project_backup_path(path).exists()


def test_unknown_integer_is_exact_even_when_nested_in_an_opaque_record(tmp_path):
    expected = {'ids': [2**94+75, -(2**95+31), None, False, 0, 1.5]}
    path = sample(tmp_path, lambda d: d.update(other_editor=expected))
    for _ in range(2):
        project = disk.load_project(path)
        fields = json.loads(project._checkpoint_extensions)['fields']
        assert fields['other_editor'] == expected
        assert all(type(n) is int for n in fields['other_editor']['ids'][:2])


def test_unknown_disabled_effect_remains_data(tmp_path):
    plug = {'enabled': False, 'strength': .25, 'anchors': [0, 15], 'missing': None}
    path = sample(tmp_path, lambda d: d['video_tracks'][0]['clips'][0].update(effects={'not-installed': plug}))
    project = disk.load_project(path)
    assert project.video_tracks[0].clips[0].effects['not-installed'] == plug


@pytest.mark.parametrize('addition', [{'min_reader': True}, {'min_reader': 1.0}, {'newer_metadata': 17}])
def test_unreadable_future_tail_is_not_a_power_cut(addition):
    # Valid chain, directories and block table. Only the last header changes.
    encoder = unified_storage._Encoder({})
    index = dict(project_id='fixture', head='root', revision=0, count=0, live_bytes=1, cues=[])
    base = encoder.frame(index, bytes(32))
    raw = base + encoder.frame(dict(index, **addition), base[-32:])
    with pytest.raises(sealed.NewerProject):
        sealed._scan(raw)
    assert sealed.complete_part(raw) is None


def test_old_range_names_still_load(tmp_path):
    def legacy(d):
        for row in d['edit_sequence']['segments']:
            for field in ('timeline_in', 'timeline_out', 'source_in', 'source_out'):
                row[field] = row.pop(field + '_ms')
        d['edit_sequence']['markers'] = [dict(id='note', time=500, label='片頭')]
    path = sample(tmp_path, legacy)
    project = disk.load_project(path)
    assert project.edit_sequence['markers'][0]['time_ms'] == 500
    assert len(project.edit_sequence['segments']) == 3


def test_same_changed_time_is_not_required_for_identical_hardlinked_bytes(tmp_path):
    import os
    from twobyteasr.projects.project_read_cache import identity
    path = sample(tmp_path, lambda data: None)
    seen = identity(path)
    os.link(path, tmp_path/'second-name.2byteproj')
    assert identity(path) == seen
