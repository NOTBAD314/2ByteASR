"""The Looks tool chain: contract, what each tool does to a picture, and its limits (looksV1)."""
import numpy as np
import pytest

from twobyteasr.playback import looks_engine as looks
from twobyteasr.playback.color_grading_engine import grade_frame

W, H = 320, 180


def flat(value=128, size=(W, H)):
    return np.full((size[1], size[0], 3), value, np.uint8)


def scene(size=(W, H)):
    """Smooth colour, a lamp, a dark block and a skin-coloured disc."""
    width, height = size
    x, y = np.meshgrid((np.arange(width)+.5)/width, (np.arange(height)+.5)/height)
    rgb = np.stack([50+120*x, 60+80*y, 150-90*x*y], -1)
    rgb[(x-.75)**2*(width/height)**2+(y-.25)**2 < .01] = 255
    rgb[(x > .1) & (x < .25) & (y > .55) & (y < .85)] = (14, 16, 22)
    rgb[(x-.45)**2*(width/height)**2+(y-.6)**2 < .02] = (214, 164, 138)
    return rgb.astype(np.uint8)


def look(strength=1., **tools):
    return dict(version=1, strength=strength, tools=tools)


def draw(frame, spec, ms=0, **values):
    return looks.render(frame, spec, ms, backend='numpy', **values)


def light(picture):
    return picture[..., :3].astype(float) @ np.array([.2126, .7152, .0722])


# ---- the contract

def test_the_stored_look_is_sparse_and_survives_json():
    import json
    raw = look(vignette=dict(amount=.5, midpoint=looks.TOOLS['vignette'].default('midpoint')), grain=dict(on=False, amount=.3))
    spec = looks.look_spec(raw)
    assert spec['tools']['vignette'] == {'amount': .5}, 'values at their default are not stored'
    assert spec['tools']['grain'] == {'on': False, 'amount': .3}
    assert looks.look_spec(json.loads(json.dumps(spec))) == spec
    assert list(looks.look_spec(look(grain={}, primary={}))['tools']) == ['primary', 'grain'], 'kept in the order of the chain'


@pytest.mark.parametrize('raw', [dict(version=2, tools={}), look(laser={}), look(grain=dict(amonut=1)), look(grain=dict(amount=9)),
                                 look(grain=dict(amount=float('nan'))), look(strength=2.), look(grain=dict(strength=-1)),
                                 look(print=dict(stock='unknown')), look(grade=dict(grade=dict(exposure=99))), [], dict(tools=[])])
def test_unknown_or_impossible_values_are_refused(raw):
    with pytest.raises(ValueError):
        looks.look_spec(raw)


def test_every_stage_has_tools_and_every_tool_a_name():
    assert [stage for stage, _name in looks.STAGES] == ['subject', 'matte', 'lens', 'camera', 'post']
    for stage, _name in looks.STAGES:
        assert [tool for tool in looks.TOOLS.values() if tool.stage == stage]
    order = [stage for stage, _name in looks.STAGES]
    places = [order.index(tool.stage) for tool in looks.TOOLS.values()]
    assert places == sorted(places) and all(tool.name and all(p.name for p in tool.params) for tool in looks.TOOLS.values())


def test_an_empty_or_switched_off_look_changes_nothing():
    frame = scene()
    for spec in (None, {}, look(), look(0., vignette={}), look(vignette=dict(on=False)), look(vignette=dict(strength=0)),
                 dict(look(vignette={}), on=False)):
        out = draw(frame, spec)
        assert out is not frame and np.array_equal(out, frame)
        assert not looks.active(spec)


def visible(tool):
    """Settings under which a tool certainly shows on ``scene``."""
    special = dict(primary=dict(grade=dict(exposure=.5)), grade=dict(grade=dict(saturation=.5)), object=dict(exposure=1., side='background'),
                   radial=dict(exposure=1.), gradient=dict(exposure=-1.), qualifier=dict(exposure=1.))
    return special.get(tool, {})


TOOLS = [name for name in looks.TOOLS if name != 'lut']


@pytest.mark.parametrize('tool', TOOLS)
def test_each_tool_shows_and_leaves_alpha_alone(tool):
    frame = np.dstack([scene(), np.tile(np.linspace(40, 255, W).astype(np.uint8), (H, 1))])
    out = draw(frame, look(**{tool: visible(tool)}), 400)
    assert out.dtype == np.uint8 and out.shape == frame.shape and np.array_equal(out[..., 3], frame[..., 3])
    assert np.abs(out[..., :3].astype(int)-frame[..., :3]).max() >= 4


@pytest.mark.parametrize('tool', TOOLS)
def test_tool_strength_and_look_strength_fade_it_in(tool):
    frame, spec = scene(), visible(tool)
    full = draw(frame, look(**{tool: spec}), 400).astype(int)
    for half in (look(**{tool: dict(spec, strength=.5)}), look(.5, **{tool: spec})):
        some = draw(frame, half, 400).astype(int)
        assert 0 < np.abs(some-frame).mean() < np.abs(full-frame).mean()
    assert np.abs(draw(frame, look(.5, **{tool: spec}), 400)-(full+frame)/2).max() <= 1.01


# ---- Subject and Camera

@pytest.mark.parametrize('tool', ['primary', 'grade'])
def test_the_colour_tools_agree_with_the_grading_engine(tool):
    frame = scene()
    grade = dict(exposure=.3, contrast=.15, temperature=.2, saturation=.2, lift=[.02, 0, .03], hsl=dict(blue=[10, .1, 0]),
                 curves=dict(red=[[0, 0], [.5, .56], [1, 1]]))
    ours, theirs = draw(frame, look(**{tool: dict(grade=grade)})), grade_frame(frame, grade, backend='numpy')
    assert np.abs(ours.astype(int)-theirs).mean() < 1 and np.percentile(np.abs(ours.astype(int)-theirs), 99) <= 4


def test_a_cube_file_is_applied_and_checked(tmp_path):
    from twobyteasr.playback.color_grading_engine import load_cube
    path = tmp_path/'swap.cube'
    path.write_text('LUT_3D_SIZE 2\n'+'\n'.join(f'{b} {g} {r}' for b in (0, 1) for g in (0, 1) for r in (0, 1)), 'utf-8')
    record = load_cube(path)[0]
    spec = look(lut=dict(path=record['path'], sha256=record['sha256']))
    frame = scene()
    assert np.abs(draw(frame, spec).astype(int)-frame[..., ::-1]).max() <= 2
    path.write_text(path.read_text('utf-8').replace('1 1 1', '1 1 0.5'), 'utf-8')
    with pytest.raises(ValueError):
        draw(frame, spec)


@pytest.mark.parametrize('stock', looks.STOCKS)
def test_film_prints_are_smooth_and_keep_the_order_of_tones(stock):
    ramp = np.repeat(np.arange(256, dtype=np.uint8)[None, :, None], 3, 2)
    out = light(draw(ramp, look(print=dict(stock=stock, amount=1.))))[0]
    assert (np.diff(out) >= -.8).all() and np.abs(np.diff(out, 2)).max() < 3
    assert out[0] < 60 and out[-1] > 195


# ---- Matte

def test_the_radial_matte_works_inside_or_outside():
    spec = dict(x=.5, y=.5, radius=.5, feather=.2, exposure=1.)
    inside, outside = draw(flat(80), look(radial=spec)), draw(flat(80), look(radial=dict(spec, invert=True)))
    assert inside[H//2, W//2, 0] >= 158 and inside[2, 2, 0] == 80
    assert outside[H//2, W//2, 0] == 80 and outside[2, 2, 0] >= 158


def test_the_gradient_follows_its_angle():
    top = light(draw(flat(120), look(gradient=dict(angle=0, exposure=-1.5, softness=.3))))
    assert top[3].mean() < 80 and top[-4].mean() == pytest.approx(120, abs=1)
    left = light(draw(flat(120), look(gradient=dict(angle=-90, exposure=-1.5, softness=.3))))
    assert left[:, 3].mean() < 80 and left[:, -4].mean() == pytest.approx(120, abs=1)


def test_the_qualifier_picks_by_hue_and_by_lightness():
    frame = flat(0)
    frame[:, :W//2], frame[:, W//2:] = (40, 70, 200), (200, 70, 40)
    out = draw(frame, look(qualifier=dict(hue=225, hue_width=30, saturation=-1.)))
    assert np.ptp(out[5, 5].astype(int)) < 6 and np.array_equal(out[5, -5], frame[5, -5])
    tones = flat(0)
    tones[:, :W//2], tones[:, W//2:] = 40, 210
    out = draw(tones, look(qualifier=dict(hue_width=180, low=.6, high=1., softness=.1, exposure=-1.)))
    assert out[5, 5, 0] == 40 and out[5, -5, 0] < 120


def masks(box=(.25, .25, .5, .75)):
    return [dict(id='m', use='none', feather=0, expand=0, invert=False, start_ms=0, end_ms=10000,
                 keys=[dict(ms=0, manual=False, shape=dict(kind='rect', coords=box))])]


def test_an_object_mask_limits_one_tool_or_the_whole_look():
    frame = flat(100)
    inner, outer = (slice(60, 120), slice(90, 150)), (slice(0, 40), slice(0, 60))
    subject = draw(frame, look(object=dict(side='subject', exposure=1., feather=0.)), masks=masks(), source_ms=0)
    assert subject[inner].min() > 190 and np.array_equal(subject[outer], frame[outer])
    background = draw(frame, look(object=dict(side='background', exposure=1., feather=0.)), masks=masks(), source_ms=0)
    assert np.array_equal(background[inner], frame[inner]) and background[outer].min() > 190
    whole = look(object=dict(side='subject', whole=True, feather=0.), fade=dict(amount=1.), grade=dict(grade=dict(exposure=.7)))
    limited = draw(frame, whole, masks=masks(), source_ms=0)
    assert limited[inner].min() > 130 and np.array_equal(limited[outer], frame[outer])


def test_a_look_for_a_missing_object_leaves_the_subject_side_alone():
    frame = flat(100)
    assert np.array_equal(draw(frame, look(object=dict(side='subject', exposure=1.)), masks=[], source_ms=0), frame)
    assert draw(frame, look(object=dict(side='background', exposure=1.)), masks=[], source_ms=0).min() > 190


# ---- Lens

def test_the_vignette_darkens_or_lightens_the_corners_only():
    dark, bright = draw(flat(), look(vignette=dict(amount=.8))), draw(flat(), look(vignette=dict(amount=-.8)))
    assert dark[H//2, W//2, 0] == bright[H//2, W//2, 0] == 128
    assert dark[0, 0, 0] < 70 and bright[0, 0, 0] > 180


def test_chromatic_aberration_moves_red_and_blue_apart_towards_the_edge():
    frame = flat(0)
    frame[:, int(W*.9):int(W*.9)+6] = 255
    out = draw(frame, look(aberration=dict(amount=1.))).astype(float)
    place = [(out[H//2, :, c]*np.arange(W)).sum()/out[H//2, :, c].sum() for c in range(3)]
    assert place[0] > place[1]+.8 and place[2] < place[1]-.8
    centre = flat(0)
    centre[:, W//2-3:W//2+3] = 255
    assert np.abs(draw(centre, look(aberration=dict(amount=1.))).astype(int)-centre).max() <= 10


def lamp(size=(W, H)):
    frame = flat(12, size)
    frame[size[1]//2-5:size[1]//2+5, size[0]//2-5:size[0]//2+5] = 255
    return frame


@pytest.mark.parametrize('tool', ['diffusion', 'bloom', 'halation', 'anamorphic'])
def test_glows_come_from_the_lights(tool):
    out = draw(lamp(), look(**{tool: dict(amount=1.)})).astype(int)
    assert out[H//2, W//2+12].max() > 24, 'next to the lamp'
    assert np.abs(draw(flat(12), look(**{tool: dict(amount=1.)})).astype(int)-12).max() <= 1, 'no lamp, no glow'


def test_halation_is_red_and_stays_around_the_light():
    out = draw(lamp(), look(halation=dict(amount=1.))).astype(int)
    near = out[H//2, W//2+9]
    assert near[0]-12 > 2.5*(near[2]-12) and near[0] > near[1] > near[2]-1
    assert out[H//2, W//2].min() > 245


def test_an_anamorphic_flare_is_a_horizontal_streak():
    out = light(draw(lamp(), look(anamorphic=dict(amount=1.))))
    assert out[H//2, W//2+60] > out[H//2+30, W//2]+6
    assert out[H//2, W//2+60] > 16


# ---- Post

def test_grain_is_the_same_for_one_moment_and_new_in_the_next_frame():
    frame, spec = flat(), look(grain=dict(amount=.6))
    first = draw(frame, spec, 1000)
    assert np.array_equal(first, draw(frame, spec, 1000)) and looks.dynamic(spec) and not looks.dynamic(look(vignette={}))
    for later in (1017, 1034, 1040, 1100):
        there = draw(frame, spec, later)
        a, b = (p.astype(float).ravel()-128 for p in (first, there))
        assert abs(np.corrcoef(a, b)[0, 1]) < .1
    assert abs(first.astype(float).mean()-128) < 1 and first.std() > 3


def test_grain_depends_on_lightness_and_can_have_colour():
    def noise(value, **values):
        return (draw(flat(value), look(grain=dict(amount=1., **values)), 40).astype(int)-value)
    only = dict(shadows=1., midtones=0., highlights=0.)
    assert noise(50, **only).std() > 3*noise(215, **only).std()
    grey, coloured = noise(128, color=0.), noise(128, color=1.)
    assert np.ptp(grey, axis=-1).max() <= 1 and np.ptp(coloured, axis=-1).mean() > 3


def test_bigger_grain_is_coarser():
    def neighbour(size):
        noise = draw(flat(), look(grain=dict(amount=1., size=size, roughness=0.)), 40)[..., 0].astype(float)-128
        return np.corrcoef(noise[:, :-1].ravel(), noise[:, 1:].ravel())[0, 1]
    assert neighbour(4.)*1. > neighbour(1.)  # at 180 lines both are fine; the coarse one is visibly smoother at 1080
    tall = np.full((1080, 480, 3), 128, np.uint8)
    noise = [draw(tall, look(grain=dict(amount=1., size=size, roughness=0.)), 40)[..., 0].astype(float)-128 for size in (1., 4.)]
    smooth = [np.corrcoef(n[:, :-1].ravel(), n[:, 1:].ravel())[0, 1] for n in noise]
    assert smooth[0] < .2 and smooth[1] > .7


def test_fade_lifts_black_and_clarity_raises_local_contrast():
    assert draw(flat(0), look(fade=dict(amount=1.))).min() > 25
    frame = flat(120)
    frame[:, W//2:] = 140
    crisp = light(draw(frame, look(clarity=dict(amount=1.))))
    assert crisp[H//2, W//2+2]-crisp[H//2, W//2-3] > 24
    assert crisp[H//2, 5] == pytest.approx(120, abs=1.5) and crisp[H//2, -5] == pytest.approx(140, abs=1.5)
    soft = light(draw(frame, look(clarity=dict(amount=-1.))))
    assert soft[H//2, W//2+2]-soft[H//2, W//2-3] < 16


def test_a_light_leak_moves_with_time():
    spec = look(leak=dict(amount=1., speed=1.))
    early, late = draw(flat(60), spec, 0).astype(int), draw(flat(60), spec, 2500).astype(int)
    assert early.max() > 100 and np.abs(early-late).max() > 10 and looks.dynamic(spec)
    assert not looks.dynamic(look(leak=dict(speed=0.)))


# ---- every picture

def test_hidden_colour_does_not_bleed_into_the_visible_part():
    """A cropped or keyed picture keeps colour under its transparent pixels."""
    frame = np.dstack([flat(40), np.full((H, W), 255, np.uint8)])
    frame[:, :W//2] = (255, 255, 255, 0)
    clean = frame.copy()
    clean[:, :W//2, :3] = 0
    spec = look(diffusion=dict(amount=1.), bloom=dict(amount=1.), halation=dict(amount=1.), clarity=dict(amount=1.), anamorphic=dict(amount=1.))
    assert np.abs(draw(frame, spec).astype(int)-draw(clean, spec))[:, W//2:].max() <= 1


def test_a_small_preview_looks_like_the_large_export():
    import cv2
    spec = look(diffusion=dict(amount=.6), bloom=dict(amount=.7), halation=dict(amount=.8), clarity=dict(amount=.5),
                vignette=dict(amount=.5), radial=dict(exposure=.6), leak=dict(amount=.5), aberration=dict(amount=.5))
    large, small = draw(scene((1920, 1080)), spec, 100), draw(scene((640, 360)), spec, 100)
    reduced = cv2.resize(large, (640, 360), interpolation=cv2.INTER_AREA)
    gap = np.abs(cv2.GaussianBlur(reduced.astype(np.float32), (0, 0), 2)-cv2.GaussianBlur(small.astype(np.float32), (0, 0), 2))
    assert gap.mean() < 1.2 and np.percentile(gap, 99) < 5


def test_odd_and_tiny_sizes_work():
    every = {name: visible(name) for name in TOOLS}
    for size in ((1, 1), (3, 2), (17, 9), (101, 57)):
        assert draw(scene(size), look(**every), 40).shape == (size[1], size[0], 3)
    strided = scene((200, 100))[:, ::2]
    assert draw(strided, look(**every), 40).shape == strided.shape
