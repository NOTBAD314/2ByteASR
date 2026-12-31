"""Acceptance of the general caption design (2026-12-31): what the author chose is what is drawn, for any subject.

The answers in caption_subjects.py were written by hand; no provider is called here."""
import json

import pytest

from tests.caption_subjects import ALL, FAST, JAPANESE
from twobyteasr.caption_design import open_design as od
from twobyteasr.caption_design.motion_ownership import motion_ownership_issues, phase_windows
from twobyteasr.caption_design.open_scene import contrast

COLOURS = ('light', 'metal', 'deep', 'energy', 'accent')
# What the five fixed scenes put into every work, whatever its subject was.
OLD_SCENES = ('ax-', 'altar', 'chapeau', 'wand', 'flask', 'cassette', '#BD342B', '#101325', '#F5FEFF', '#0B0B10')


def drawn(case, cap=96):
    notes, context = [], dict(subject=case['subject'], text=case['text'])
    rows = od.read_layers(case['layers'], notes)
    style = od.read_style(case['style'], rows, context, cap, notes)
    score = od.read_score(case['score'], rows, notes)
    return rows, style, score, od.compile_work(dict(name='样片', design=case['subject']), rows, style, score), notes


@pytest.mark.parametrize('name', ALL)
def test_the_authors_things_colours_and_face_are_kept(name):
    case = ALL[name]
    rows, style, _, doc, notes = drawn(case)
    assert [r['kind'] for r in rows] == [r['kind'] for r in case['layers']]
    assert {k: style[k].upper() for k in COLOURS} == {k: case['style'][k].upper() for k in COLOURS}
    wanted = case['style'].get('titleFace') or case['style']['face']
    assert style['face'] == wanted
    assert not notes, 'an ordinary answer needs no correction'
    page = json.dumps(doc.to_dict(), ensure_ascii=False)
    chosen = {v.upper() for v in case['style'].values() if isinstance(v, str)}
    assert not [mark for mark in OLD_SCENES if mark in page and mark not in chosen]


@pytest.mark.parametrize('name', ALL)
def test_every_subject_moves_and_nothing_fights_over_a_layer(name):
    case = ALL[name]
    doc = drawn(case)[3]
    assert doc.motion_spec['version'] == 4 and len(doc.motion_spec['tracks']) <= 128
    assert {t['phase'] for t in doc.motion_spec['tracks']} >= {'build', 'resolve'}
    for milliseconds in (600, 800, 1200, 4000):
        assert not motion_ownership_issues(doc.motion_spec, doc.cue_html, milliseconds)


@pytest.mark.parametrize('name', ALL)
def test_particles_are_the_authors_and_the_users(name):
    case = ALL[name]
    asked = case['style'].get('atmosphere', 'off')
    air = drawn(case)[1]['atmosphere']
    assert air['mode'] == asked and (air['count'] > 0) == (asked != 'off')
    assert drawn(case, cap=0)[1]['atmosphere']['count'] == 0          # the user's own switch stays above the author's choice


def test_a_light_ground_with_dark_letters_stays_light():
    style = drawn(JAPANESE)[1]
    assert style['light'] == '#2F3B45' and style['deep'] == '#FBF8F1' and style['plate'] == 'soft'
    assert contrast(style['light'], style['deep']) >= 4.5


@pytest.mark.parametrize('light,deep', [('#8C98A0', '#A5AEB4'), ('#FFFFFF', '#FDFDF8'), ('#101318', '#1B1F26')])
def test_only_the_edge_of_unreadable_letters_is_moved(light, deep):
    case = dict(JAPANESE, style=dict(JAPANESE['style'], light=light, deep=deep, plate='none', edge=0))
    style, notes = drawn(case)[1], drawn(case)[4]
    assert contrast(style['light'], style['deep']) >= 3 and style['edge'] > 0
    assert style['light'] == light and {k: style[k] for k in ('metal', 'energy', 'accent')} == {k: case['style'][k] for k in ('metal', 'energy', 'accent')}
    assert notes, 'a correction is written down'


def test_a_caption_of_eight_tenths_comes_in_stays_and_leaves():
    doc = drawn(FAST)[3]
    windows = phase_windows(doc.motion_spec, 800)[2]
    build, hold, leave = (windows[k] for k in ('build', 'breathe', 'resolve'))
    assert 100_000 <= build[1]-build[0] <= 290_000, 'a quick, visible entrance'
    assert hold[1]-hold[0] >= 250_000, 'time to read it'
    assert 80_000 <= leave[1]-leave[0] <= 210_000 and leave[1] <= 800_000


@pytest.mark.parametrize('milliseconds', (600, 800, 1000, 1200, 2500, 6000))
def test_the_pace_follows_the_length_of_the_sentence(milliseconds):
    for case in ALL.values():
        spec = drawn(case)[3].motion_spec
        windows = phase_windows(spec, milliseconds)[2]
        assert windows['build'][1]-windows['build'][0] <= .37*milliseconds*1000 and windows['resolve'][1] <= milliseconds*1000
        if milliseconds == 6000:
            assert windows['build'][1]-windows['build'][0] == spec['buildMs']*1000, 'with room, the author decides'


def test_a_face_that_cannot_write_the_sentence_is_named_before_and_replaced_after():
    from types import SimpleNamespace
    job = SimpleNamespace(context=dict(subject='青綠山水', text='只此青綠'), adjustments=[])
    question = od.lettering_task(job, [])[0]
    assert '用不了的字体' in question and 'mashan' in question.split('用不了的字体')[1]
    assert 'zhuque' not in question.split('用不了的字体')[1]
    case = dict(ALL['green_landscape'], style=dict(ALL['green_landscape']['style'], titleFace='mashan'))
    _, style, _, _, notes = drawn(case)
    assert style['face'] != 'mashan' and [n['path'] for n in notes] == ['style.titleFace']


def test_everything_at_once_stays_within_the_players_limits():
    """The most an answer can ask for: ten layers, every light and every extra."""
    case = dict(ALL['cyber_sakura'], layers=[dict(ALL['cyber_sakura']['layers'][i % 6], x=40*i-200) for i in range(12)])
    case['style'] = dict(case['style'], effects=['sheen', 'echo', 'sparks'], glow='beam', plate='slant')
    case['score'] = dict(case['score'], parts=[dict(i=i, action='float', at=.1, span=.5, turn=20, pulse=True) for i in range(12)], launch='project')
    for glow in ('soft', 'beam', 'scan'):
        case['style']['glow'] = glow
        rows, _, _, doc, _ = drawn(case)
        assert len(rows) == od.MOST and len(doc.motion_spec['tracks']) <= 128
        assert sum(t['phase'] == 'breathe' for t in doc.motion_spec['tracks']) <= 24
