"""Looks on the GPU against the NumPy engine: the same picture to a rounding step, and a way back to the CPU."""
import numpy as np
import pytest

from twobyteasr.playback import effect_gpu, looks_catalog as catalog, looks_engine as looks

from .test_effect_gpu import gpu  # noqa: F401 - the module's GPU process
from .test_looks_engine import TOOLS, look, masks, scene, visible

SIZE = 403, 227                     # no multiple of any reduction


def both(gpu, frame, spec, ms=400, **values):
    cpu = looks.render(frame, spec, ms, backend='numpy', **values).astype(int)
    card = looks.render(frame, spec, ms, backend='gpu', session=gpu, **values).astype(int)
    assert card.shape == cpu.shape
    if frame.shape[2] == 4:
        assert np.array_equal(card[..., 3], frame[..., 3])
        shown = frame[..., 3] > 0
        return np.abs(card-cpu)[..., :3][shown]
    return np.abs(card-cpu)


def close(gap):
    assert gap.mean() < .35 and np.percentile(gap, 99.9) <= 2, (gap.mean(), np.percentile(gap, 99.9), gap.max())


@pytest.mark.parametrize('tool', TOOLS)
def test_each_tool_matches(gpu, tool):
    close(both(gpu, scene(SIZE), look(**{tool: visible(tool)}), masks=masks(), source_ms=0))


@pytest.mark.parametrize('spec', [
    look(radial=dict(x=.3, y=.7, radius=.4, stretch=.7, feather=.1, invert=True, exposure=-1., temperature=.3, tint=.2, saturation=-.4, contrast=.3)),
    look(gradient=dict(angle=-125, offset=.3, softness=.2, hue=30, color=.8, saturation=.5)),
    look(qualifier=dict(hue=20, hue_width=25, low=.2, high=.8, softness=.3, hue_shift=120, saturation=.4)),
    look(object=dict(side='subject', whole=True, feather=.6, exposure=.5), fade=dict(amount=1.), bloom=dict(amount=1.)),
    look(object=dict(side='background', feather=0., saturation=-1.)),
    look(vignette=dict(amount=-.7, roundness=.8, midpoint=.1), leak=dict(speed=1., amount=1.)),
    look(vignette=dict(amount=.9, roundness=-1., feather=.1)),
    look(grain=dict(amount=1., size=5., roughness=1., color=1.)), look(grain=dict(amount=1., size=.5, color=0.)),
    look(.4, clarity=dict(amount=-1., radius=1.), halation=dict(amount=1., radius=1.), diffusion=dict(strength=.5, blacks=0.)),
])
def test_unusual_settings_match(gpu, spec):
    close(both(gpu, scene(SIZE), spec, 1234, masks=masks(), source_ms=0))


@pytest.mark.parametrize('look_id', [item.id for item in catalog.LOOKS])
def test_each_built_in_look_matches(gpu, look_id):
    close(both(gpu, scene(SIZE), catalog.spec_of(look_id)))


def test_transparent_pictures_match(gpu):
    alpha = np.tile(np.linspace(0, 255, SIZE[0]).astype(np.uint8), (SIZE[1], 1))
    alpha[:, :60] = 0
    every = {name: visible(name) for name in TOOLS}
    close(both(gpu, np.dstack([scene(SIZE), alpha]), look(**every), masks=masks(), source_ms=0))


def test_automatic_choice_uses_the_gpu_only_when_it_is_ready(gpu, monkeypatch):
    frame, spec = scene((640, 360)), look(vignette={}, grain={})
    want = looks.render(frame, spec, 0, backend='numpy').astype(int)
    monkeypatch.setattr(effect_gpu, 'shared', lambda: gpu)
    before = gpu.rendered
    assert np.abs(looks.render(frame, spec, 0)-want).max() <= 3 and gpu.rendered == before+1
    looks.render(scene((160, 90)), spec, 0)
    assert gpu.rendered == before+1, 'a thumbnail is not worth the trip'

    class Off:
        def ready(self):
            return False
    monkeypatch.setattr(effect_gpu, 'shared', Off)
    assert np.array_equal(looks.render(frame, spec, 0), want)

    class Lost:
        def ready(self):
            return True

        def render(self, *_args, **_values):
            return None
    monkeypatch.setattr(effect_gpu, 'shared', Lost)
    assert np.array_equal(looks.render(frame, spec, 0), want), 'a lost driver does not stop the film'


def test_a_changed_cube_file_is_noticed_on_the_gpu_too(tmp_path):
    from twobyteasr.playback.color_grading_engine import load_cube
    from twobyteasr.playback.looks_shaders import look_plan
    path = tmp_path/'look.cube'
    rows = [f'{r} {g} {b}' for b in (0, 1) for g in (0, 1) for r in (0, 1)]
    path.write_text('LUT_3D_SIZE 2\n'+'\n'.join(rows))
    record = load_cube(path)[0]
    spec = looks.look_spec(dict(version=1, tools=dict(lut=dict(path=record['path'], sha256=record['sha256']))))
    work = looks._working(spec)
    look_plan((64, 36), spec, work, 0, None, None)
    path.write_text('LUT_3D_SIZE 2\n# another one\n'+'\n'.join(reversed(rows)))
    with pytest.raises(ValueError):
        look_plan((64, 36), spec, work, 0, None, None)
