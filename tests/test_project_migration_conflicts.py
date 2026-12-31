"""Conflicting legacy representations must not compete on load order."""
from __future__ import annotations

import json

import pytest

from scripts.verify_document_matched import fixture
from twobyteasr.projects import recognition_evidence_store as blobs
from twobyteasr.projects import studio_project as disk


def read(folder, data, *, accepted=False):
    path = folder/'dual.2byteproj'
    original = json.dumps(data, ensure_ascii=False).encode()
    path.write_bytes(original)
    if accepted:
        return disk.load_project(path)
    with pytest.raises(disk.ProjectValidationError):
        disk.load_project(path)
    assert path.read_bytes() == original and not disk.project_backup_path(path).exists()


def test_saved_blank_and_nonempty_render_alias_cannot_both_be_current(tmp_path):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    blank = dict(text='', origin='manual', cleared=True, previous=[{'text': 'earlier'}])
    data['generation_metadata'] = dict(
        translation_records=dict(version=1, records={'c0': blank}),
        translations={'c0': 'edited elsewhere'},
    )
    read(tmp_path, data)
    data['generation_metadata']['translations'].clear()
    loaded = read(tmp_path, data, accepted=True)
    assert loaded.generation_metadata['translation_records']['records']['c0'] == blank


@pytest.mark.parametrize('part', ['reference', 'manifest', 'inline', 'same'])
def test_ambiguous_evidence_sources(tmp_path, part):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    evidence = {'line': {'text': 'fixed', 'trace': 'original' * 10_000}}
    ref = blobs.write_blob(tmp_path, evidence)
    assert ref
    sidecar = blobs.field_path(tmp_path, ref)
    original = sidecar.read_bytes()
    data[blobs.KEY] = dict(version=1, fields={'asr_evidence': ref})
    if part == 'reference':
        ref['new_owner'] = 'other'
    if part == 'manifest':
        data[blobs.KEY]['undisplayed'] = {'important': True}
    if part == 'inline':
        data['asr_evidence'] = {'line': {'text': 'independent'}}
    if part == 'same':
        data['asr_evidence'] = evidence
        assert read(tmp_path, data, accepted=True).asr_evidence == evidence
    else:
        read(tmp_path, data)
    assert sidecar.read_bytes() == original


@pytest.mark.parametrize('kind', ['marker', 'segment', 'candidate', 'journal', 'speaker'])
def test_conflicting_milliseconds_and_unsupported_records(tmp_path, kind):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    seq = data['edit_sequence']
    if kind == 'marker':
        seq['markers'] = [{'id': 'm', 'time': 1300, 'time_ms': 1800}]
    elif kind == 'segment':
        seq['segments'][0]['timeline_out'] = 55
    elif kind == 'candidate':
        seq['clip_candidates'] = [{'id': 'clip', 'source_in': 0, 'source_in_ms': 400}]
    elif kind == 'speaker':
        data['speakers'][0]['unrecognized_alias'] = ['new']
    else:
        data['studio_state']['editor_branch_journal_v1'] = {'head': 'new', 'nodes': 'unreadable'}
    read(tmp_path, data)


@pytest.mark.parametrize('effect', [
    {'redactions': [dict(id='m', keyframes=[dict(t=7, x=.4, y=.3, w=.2, h=.1, future_curve=[5, 8])])]},
    {'redactions': [dict(id='m', kind='future', keyframes=[dict(t=7, w=.3, h=.2)])]},
    {'redactions': [dict(id='m', keyframes=[dict(t=7, x=.1), dict(t=7, x=.3)])]},
    {'layer3d': dict(enabled=True, keys={'new_axis': [[100, 3.1, 'linear']]})},
    {'camera3d': dict(enabled=True, dof={'focal_target': 'manual-target'})},
    {'camera3d': dict(enabled=False, focal_length=35, keys={'poi_x': [[100, .1]]})},
])
def test_unsupported_effect_projection_cannot_discard_creator_controls(tmp_path, effect):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    data['video_tracks'][0]['clips'][0]['effects'] = effect
    read(tmp_path, data)


@pytest.mark.parametrize('group,flat', [
    ('recommended_range', 'source_in_ms'), ('signal_range', 'signal_in_ms'), ('context_range', 'context_in_ms'),
])
def test_highlight_range_must_agree_with_individual_points(tmp_path, group, flat):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    row = dict(id='m', source_in_ms=300, source_out_ms=1800, range_status='manual')
    row.update({flat: 300, group: dict(start_ms=400, end_ms=1800)})
    data['edit_sequence']['clip_candidates'] = [row]
    read(tmp_path, data)
    row[group]['start_ms'] = 300
    read(tmp_path, data, accepted=True)


@pytest.mark.parametrize('unexpected', [
    {'asr_evidence': [{'text': 'spoken source'}]},
    {'original_outputs': {'srt': {'paths': ['x.srt', 'y.srt']}}},
    {'style_recipes': [{'name': 'caption', 'font': 'offline'}]},
])
def test_unsupported_field_shape_is_not_coerced_to_empty_or_string(tmp_path, unexpected):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    data.update(unexpected)
    read(tmp_path, data)


def test_supported_effect_records_and_unknown_plugin_data_can_coexist(tmp_path):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    controls = dict(layer3d=dict(enabled=True, rotation_x=270, keys={'rotation_x': [[10, 45], [15, 270]]}),
                    redactions=[dict(id='m', kind='blur', keyframes=[dict(t=7, x=.4, y=.3, w=.2, h=.1)])],
                    external_disabled={'params': [1, False, None, 'manual']})
    data['video_tracks'][0]['clips'][0]['effects'] = controls
    saved = read(tmp_path, data, accepted=True).video_tracks[0].clips[0].effects
    assert saved['redactions'][0]['keyframes'] == controls['redactions'][0]['keyframes']
    assert saved['layer3d']['keys']['rotation_x'][0] == [10., 45., 'linear']
    assert saved['external_disabled'] == controls['external_disabled']


@pytest.mark.parametrize('source', ['manual', 'ai', 'foreign', 'history', 'container'])
def test_import_must_not_invent_a_winner_or_erase_receipts(tmp_path, source):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    old = dict(text='first', origin=source, offline_receipt={'ref': 'source'},
               reviewer_selection={'confirmed': True})
    group = dict(version=1, records={'c0': old}, history=[])
    rendered = {'c0': 'second'}
    if source == 'foreign':
        group['records']['c0'] = ['source']
    elif source == 'history':
        group['history'] = {'decisions': ['paid']}
        rendered = {'c1': 'unrecorded'}
    elif source == 'container':
        group['archived'] = group.pop('records')
    data['generation_metadata'] = dict(translations=rendered, translation_records=group)
    read(tmp_path, data)


@pytest.mark.parametrize('domain', ['undeclared', 'unrecognized', 'receipt'])
def test_independent_caption_data_is_not_replaced_by_reprojection(tmp_path, domain):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    data['render_settings'].pop('_cue_domain', None)
    saved = dict(version=1, instances={})
    data['studio_state']['caption_timeline'] = saved
    if domain == 'undeclared':
        saved['instances']['c0'] = {'words': [{'end_ms': 340, 'manual': True}]}
    elif domain == 'unrecognized':
        data['render_settings']['_cue_domain'] = 'newer'
    else:
        saved['confirmed'] = {'c0': True}
    read(tmp_path, data)


def test_legacy_spans_and_single_translation_view_can_still_open(tmp_path):
    data = fixture(tmp_path/'absent.mp4', 3, 3)
    data['render_settings'].pop('_cue_domain', None)
    data['studio_state']['caption_timeline'] = dict(version=1, instances={'c0': {'source_spans': [{'a': 3}]}})
    data['generation_metadata'] = {'translations': {'c0': 'kept'}}
    restored = read(tmp_path, data, accepted=True)
    assert restored.generation_metadata['translations']['c0'] == 'kept'
    assert restored.studio_state['caption_timeline']['instances']['c0']['source_spans'] == [{'a': 3}]
