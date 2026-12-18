"""The light pass follows the approved drawing and never owns type layout."""
import pytest

from twobyteasr.caption_design.atelier_direction import build_score, palette
from twobyteasr.caption_design.motion_ownership import motion_ownership_issues
from twobyteasr.caption_design.precision_score import compile_scene


@pytest.mark.parametrize("mode,word,layer", [
    ("ornamental", "月夜", dict(kind="path", d="M0 -148L115 40L0 9L-115 40Z")),
    ("digital", "TURN ON", dict(kind="visor", width=199, r=101, antenna=1, brow=.9, bits=["11011","10101"])),
])
def test_light_pass_keeps_original_contour_and_timing(mode, word, layer):
    layers = [dict(layer, role="focus")]
    look = palette(dict(face="serif"), mode, word)
    idea = dict(name="测试", design="字与图共用明暗关系")
    spec = build_score(layers, dict(entry="slice", exit="cut", pulseMs=1370))
    plain = compile_scene(idea, layers, look, spec)
    styled = compile_scene(idea, layers, dict(look, lighting="pulse"), spec)
    assert "mg-field" not in plain.cue_html
    assert "mg-field" in styled.cue_html
    assert plain.cue_html.split('mg-vector')[1].split('</svg>')[0] in styled.cue_html
    assert "mix-blend-mode" not in styled.cue_css
    tracks = styled.motion_spec["tracks"]
    assert len(tracks) <= 128
    live = [t for t in tracks if t["phase"] == "breathe"]
    # The light uses a CSS variable for translation. A GSAP scale on that
    # same element writes an inline matrix at t=0 and freezes the sweep.
    assert not any(t["selector"] == ".mg-flux" and
                   set(t["from"]) & {"scaleX","scaleY","rotation","x","y"} for t in tracks)
    assert '<div class="mg-flux"><i></i></div>' in styled.cue_html
    assert len(live) <= 24
    assert {".mg-dust", ".mg-field", ".mg-flare", ".mg-glint"} <= {t["selector"] for t in live}
    assert any(t.get("durationMs") == 1370 for t in live)
    assert any(t["phase"]=="resolve" and t["selector"]==".mg-impact" for t in tracks)
    for t in (580, 1000, 6000):
        assert not motion_ownership_issues(styled.motion_spec, styled.cue_html, t)


def test_no_mechanical_dial_for_split_serif_and_hold_does_not_reset():
    look = palette(dict(face="serif", layout="bridge"), "ornamental", "月 夜")
    rows = [dict(kind="path", role="focus", d="M0 -90L96 50L-96 50Z")]
    doc = compile_scene(dict(name="晚", design="留白"), rows,
                        dict(look, lighting="pulse"), build_score(rows, {}))
    assert "conic-gradient" not in doc.cue_css
    tracks = doc.motion_spec["tracks"]
    for t in tracks:
        if t["phase"] == "breathe" and t.get("sustain"):
            for release in tracks:
                if release["phase"] == "resolve" and release["selector"] == t["selector"]:
                    assert not set(t["to"]).intersection(release["from"])


def test_optical_balance_does_not_reward_a_tipped_half_form_for_novelty():
    from twobyteasr.caption_design.focus_design import _choice
    row = [dict(kind="path", role="focus")]
    def rank(imbalance, similarity):
        return _choice(row, dict(metrics=dict(center=.3, solid=.28, aspect=1.6,
                        imbalance=imbalance, nearest=similarity)), 'ornamental')
    assert rank(.48,.47) > rank(.02,.75)


def test_repeated_collinear_strokes_do_not_turn_into_a_fence():
    from twobyteasr.caption_design.focus_design import _polar_pen
    with pytest.raises(ValueError, match='重合'):
        _polar_pen(dict(mirror=True, rays=[[0, 0, 250, 15], [0, 0, 135, 9], [0, 0, 82, 7]]))
    strokes = _polar_pen(dict(mirror=True, rays=[[0, 0, 275, 17], [0, -22, 144, 15], [0, 45, 96, 7]]))
    assert len({round(s[0]) for s in strokes}) == 3
    assert max(s[2] for s in strokes) > 100


def test_ornamental_rim_is_registered_from_either_half():
    from twobyteasr.caption_design.focus_design import _normalize
    def rim(sign):
        shape = dict(kind='path', role='focus', mirror=True,
                     rays=[[0, 0, 260, 16], [56, 34, 200, 14]])
        side = dict(kind='path', role='accent', fill='none',
                    d=f'M {sign*40} 12 Q {sign*68} -6 {sign*46} -23')
        return _normalize([shape, side], 'ornamental', '远山')[1]
    assert rim(1)['mirror'] and rim(1)['d'] == rim(-1)['d']


def test_single_accent_keeps_its_authored_registration():
    from twobyteasr.caption_design.focus_design import _polar_pen
    layer = dict(rays=[[52, 0, 65, 5, -23, .36]])
    with pytest.raises(ValueError):
        _polar_pen(layer)
    assert _polar_pen(dict(layer, role="accent"))[0][:5] == [52, -23, 52, -88, 5]


def test_polar_pen_recovers_cartesian_upright_convention():
    from twobyteasr.caption_design.focus_design import _polar_pen
    north = dict(mirror=True, rays=[[0, 0, 246, 19], [52, 38, 198, 15], [88, 55, 122, 10]])
    math_axes = dict(mirror=True, rays=[[0, 90, 246, 19], [52, 52, 198, 15], [88, 35, 122, 10]])
    assert _polar_pen(north)==_polar_pen(math_axes)
    # A genuinely horizontal gesture is not a crown.
    assert _polar_pen(dict(rays=[[0,90,155,14],[10,-90,135,7]]))[0][2]>100
