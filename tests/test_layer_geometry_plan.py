"""2026-12-04: the remembered layer geometry plans exactly what the measuring planner plans."""
import copy
import random

import pytest

from twobyteasr.caption_style.caption_layer_transform import GEOMETRY
from twobyteasr.caption_style.layer_geometry import LAYERS, MISS, LayerGeometry, _World, carried, measure
from twobyteasr.caption_style.scoped_transform import transform_plan
from twobyteasr.projects.studio_project import SubtitleProject, StudioCue, StudioMedia, StudioSpeaker


def project(kind, count=9):
    cues = [StudioCue(f'c{i}', i * 2000, i * 2000 + 1800, '字幕' * (1 + i % 4) + f' 第 {i} 句', speaker_id='S01')
            for i in range(count)]
    cues[1].transform = {'language_layers': {'original': {'position_x': 700., 'position_y': 640.}}}
    cues[2].transform = {'language_layers': {'original': {'scale_x': 140., 'scale_y': 120., 'scale_link': False}}}
    metadata, state = {}, {}
    if kind != 'mono':
        metadata = {'translations': {f'c{i}': f'Caption number {i} ' + 'word ' * (i % 3) for i in range(count) if i != 4}}
        state = {'bilingual': {'mode': 'bilingual', 'layout': 'ink_v1',
                               'order': 'original_first' if kind == 'original_first' else 'translation_first'}}
        cues[3].transform = {'language_layers': {'translation': {'position_y': 300., 'rotation': 5.}}}
    return SubtitleProject(media=StudioMedia('missing.mp4', duration_ms=count * 2000), speakers=[StudioSpeaker('S01')],
                           cues=cues, generation_metadata=metadata, studio_state=state)


def request(rng, subject):
    language = rng.choice(['original', 'original', 'translation', 'linked'])
    mode = rng.choice(['absolute', 'absolute', 'delta', 'ratio'])
    fields = rng.choice([
        {'position_x': rng.uniform(200, 1700)}, {'position_y': rng.uniform(100, 1000)},
        {'position_x': rng.uniform(200, 1700), 'position_y': rng.uniform(100, 1000)},
        {'scale_x': rng.uniform(40, 260)}, {'scale_y': rng.uniform(40, 260)},
        {'scale_x': rng.uniform(40, 260), 'scale_y': rng.uniform(40, 260)},
        {'rotation': rng.uniform(-40, 40)}, {'anchor_x': rng.random(), 'anchor_y': rng.random()},
        {'font_size': rng.uniform(30, 90)}, {'scale_link': rng.random() < .5},
        {'position_x': rng.uniform(200, 1700), 'scale_x': rng.uniform(60, 200)}])
    ids = [cue.id for cue in subject.cues if rng.random() < .8] or [subject.cues[0].id]
    return ids, language, fields, dict(mode=mode, reference_id=rng.choice(ids), reset=rng.random() < .06)


def apply(subject, cache, transforms):
    """Publish a plan the way BulkTransformCommand does: new transform objects, carried knowledge."""
    installed, known = {}, {}
    for cue in subject.cues:
        if cue.id in transforms:
            installed[cue.id] = copy.deepcopy(transforms[cue.id])
            known[cue.id] = carried(cache.known(cue), cue.transform, installed[cue.id])
    cache.relink(subject, installed, known)
    for cue in subject.cues:
        if cue.id in installed:
            cue.transform = installed[cue.id]


@pytest.mark.parametrize('kind', ['mono', 'translation_first', 'original_first'])
@pytest.mark.parametrize('seed', [1, 2, 3])
def test_remembered_geometry_plans_what_the_measuring_planner_plans(kind, seed):
    rng = random.Random(seed * 97 + len(kind))
    subject = project(kind)
    cache = LayerGeometry().bind(subject)
    assert cache.plan(subject, [c.id for c in subject.cues], 'original', {'position_x': 5.}, mode='delta') is MISS
    cache.store(subject, measure(subject, subject.cues))
    measured_again = 0
    for step in range(40):
        ids, language, fields, options = request(rng, subject)
        before = copy.deepcopy([cue.transform for cue in subject.cues])
        expected = transform_plan(subject, ids, language, fields, **options)
        actual = cache.plan(subject, ids, language, fields, **options)
        if actual is MISS:
            measured_again += 1
            cache.store(subject, measure(subject, subject.cues))
            actual = cache.plan(subject, ids, language, fields, **options)
        assert actual is not MISS
        assert actual == expected, (step, language, fields, options)
        assert [cue.transform for cue in subject.cues] == before          # planning never edits the project
        if not actual:
            continue
        apply(subject, cache, actual)
        # What was carried over the edit agrees with a new measurement.
        fresh = measure(subject, subject.cues)
        world = _World(subject)
        for cue in subject.cues:
            for layer in LAYERS:
                kept = cache.everything(cue, layer, world)
                if kept is None:
                    assert fresh[cue.id][layer] is None
                    continue
                for key, value in kept.items():
                    if key in GEOMETRY - {'font_size'} or key == 'scale_link':
                        assert value == pytest.approx(fresh[cue.id][layer][key], abs=1e-6), (step, cue.id, layer, key)
    assert measured_again < 40


@pytest.mark.parametrize('kind', ['mono', 'translation_first'])
def test_moving_never_needs_a_new_measurement_after_the_first(kind):
    subject = project(kind)
    cache = LayerGeometry().bind(subject)
    ids = [cue.id for cue in subject.cues]
    for language in ('original', 'translation', 'linked'):
        # Scaling one line moves the other line's automatic position: measured once per layer here.
        cache.store(subject, measure(subject, subject.cues))
        for step, (mode, fields) in enumerate([('delta', {'position_x': 900., 'position_y': 500.}),
                                               ('absolute', {'position_x': 640.}),
                                               ('delta', {'position_y': 720.}),
                                               ('ratio', {'scale_x': 130., 'scale_y': 130.}),
                                               ('delta', {'position_x': 400., 'position_y': 880.})]):
            expected = transform_plan(subject, ids, language, fields, mode=mode, reference_id='c1')
            actual = cache.plan(subject, ids, language, fields, mode=mode, reference_id='c1')
            assert actual is not MISS, (language, step)
            assert actual == expected, (language, step, mode, fields)
            if not actual:
                continue
            apply(subject, cache, actual)


def test_a_foreign_edit_drops_what_was_remembered():
    from types import SimpleNamespace
    from twobyteasr.projects.studio_runtime_state import DirtyDomain
    subject = project('mono')
    cache = LayerGeometry().bind(subject)
    cache.store(subject, measure(subject, subject.cues))
    serial = cache.serial

    def delta(action, dirty, fields=frozenset()):
        return SimpleNamespace(action_id=action, dirty=dirty, generation_metadata_fields=fields)

    cache.note(delta('bulk_caption_transform', DirtyDomain.CUE_STYLE | DirtyDomain.TRANSFORM))
    cache.note(delta('history_head', DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE))
    cache.note(delta('select_cue', DirtyDomain.CUE_SELECTION | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.TRANSFORM))
    assert cache.entries and cache.serial == serial
    cache.note(delta('set_cue_text', DirtyDomain.CUE_CONTENT))
    assert not cache.entries and cache.serial != serial
    cache.store(subject, measure(subject, subject.cues))
    subject.cues[0].transform = {'position_x': 100}                    # replaced behind its back: not trusted
    assert cache.known(subject.cues[0]) == {} and cache.known(subject.cues[5])
    subject.cues[5].text = '改了字'
    assert cache.known(subject.cues[5]) == {}
    other = project('mono')
    assert cache.bind(other).entries == {}
