"""Offline integration tests. No device, codec process or window is needed."""
from types import SimpleNamespace
from dataclasses import replace

import pytest


def test_recording_reaction_and_negation():
    from twobyteasr.studio.recording_intent import parse_intent
    intent = parse_intent('關門嚇到')
    assert intent.explain('你把門帶上幹嘛，嚇死我了')
    assert not intent.explain('你沒有關門，嚇死我了')


def test_portrait_motion_region():
    import numpy as np
    from twobyteasr.caption_style.dual_view import motion_region
    blank = np.zeros((180, 320, 3), dtype=np.uint8)
    frame = blank.copy()
    frame[100:170, 250:310] = 220
    assert motion_region([blank, frame, blank])[0] > .7
    assert motion_region([blank, blank]) is None


@pytest.mark.parametrize('lanes', [1, 2, 4])
def test_output_cache_scope_and_switch(monkeypatch, tmp_path, lanes):
    from twobyteasr.exports import studio_render, delta_export
    from twobyteasr.exports.output_delivery import StudioDelivery
    from twobyteasr.projects import studio_project
    monkeypatch.setattr(studio_render, '_encoder_devices', lambda: ['synthetic'])
    monkeypatch.setattr(studio_project, 'studio_data_root', lambda: tmp_path)
    settings = studio_render.RenderSettings(encoder='libx264', fps=25, incremental=True)
    path = tmp_path / 'fixture'
    path.write_bytes(b'synthetic')
    owner = StudioDelivery(tmp_path / 'book.2byteproj', path, settings, lanes)
    assert owner.settings.incremental and owner.parallel == lanes
    ctx = dict(project_path=owner.project_path, output_collection_id='one',
               delivery_mode=owner.delivery, parallel_decision=dict(segments=lanes))
    job = SimpleNamespace(settings=owner.settings, export_context=ctx, completion_metadata={},
                          composition_resolved=False, duration_seconds=4, start_seconds=0,
                          direct_video_graph=dict(media_pool=[], audio_mix=[]),
                          edit_segments=[], ass_path=None)
    def plan():
        return delta_export.plan(path, job, lambda: False)
    first = plan()
    assert first is not None and first.parts == [(0, 50), (50, 100)]
    first.save({'0': path, '1': path})
    warm = plan()
    assert warm.restore(0, tmp_path / 'copy')
    ctx['output_collection_id'] = 'two'
    assert plan().root != first.root and not plan().old
    ctx['output_collection_id'] = 'one'
    job.settings = replace(settings, incremental=False)
    assert plan() is None
    job.settings = replace(settings, width=720)
    assert plan().keys['0'] != first.keys['0']
    job.settings = settings
    job.direct_video_graph['audio_mix'] = [dict(source_path=str(path), gain_db=-6)]
    edited = plan()
    assert edited.keys['0'] == first.keys['0'] and edited.keys['audio'] != first.keys['audio']
    (first.root / (first.keys['0'] + '.bin')).write_bytes(b'broken')
    assert not edited.restore(0, tmp_path / 'bad')
    assert edited.restore(1, tmp_path / 'good')
    ctx['native_windows'] = {'cut_parallel': True}
    assert plan() is None and 'delta' in job.completion_metadata
    assert ctx['parallel_decision']['segments'] == lanes
