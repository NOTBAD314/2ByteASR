from dataclasses import replace

import numpy as np
import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_mix_quality import report, tone
from tests.test_mix_quality_scan import project_for, add_bed
from twobyteasr.media.vocal_studio_bridge import JobControl
from twobyteasr.studio import highlight_mix
from twobyteasr.studio.mix_quality import diagnose
from twobyteasr.studio.mix_quality_plan import PRESETS, plan, adopt, with_curves
from twobyteasr.studio.mix_quality_scan import freeze, measure
from twobyteasr.timeline.audio_keyframes import GainCurve, Keyframe, track_curve
from twobyteasr.projects.studio_project import load_project, save_project


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def lines():
    voice = tone(4000, .06)
    voice[:24000] = voice[48000:50880] = voice[120000:] = 0
    return report(dict(v='voice', bgm='music', game='game', fx='effect'),
                  v=voice, bgm=tone(amp=.2, freq=123), game=tone(amp=.09, freq=655),
                  fx=tone(amp=.045, freq=73))


@pytest.mark.parametrize('name', PRESETS)
def test_five_distinct_schemes_attack_short_break_hold_release(name):
    scheme = PRESETS[name]
    result = plan(lines(), scheme)
    assert result.voices['v','v'] > 0
    assert 0 < result.duck['fx'] < result.duck['game'] < result.duck['bgm'] <= scheme.depth
    curve = result.curves['bgm']
    target = -result.duck['bgm']
    assert curve.at(500) == 0
    assert curve.at(500 + scheme.attack/2) == pytest.approx(target/2)
    assert curve.at(500 + scheme.attack) == pytest.approx(target)
    recovery = 2500 + scheme.hold
    assert [curve.at(t) for t in (900, 1020, 1100, 2500, recovery)] == pytest.approx([target]*5)
    assert curve.at(recovery+scheme.release/2) == pytest.approx(target/2)
    assert curve.at(recovery+scheme.release) == pytest.approx(0)
    assert result.advice and result.advice['true_peak'] <= -1.


def test_selection_never_changes_samples_before_or_after_it():
    scheme = PRESETS['访谈']
    result = plan(lines(), scheme, (741, 1681))
    assert set(result.curves) == {'v','bgm','game','fx'}
    for curve in result.curves.values():
        assert [curve.at(t) for t in (0, 700, 740.999, 741, 1681, 1720, 4000)] == [0.]*7
        assert curve.at(1200)
    with pytest.raises(ValueError):
        plan(lines(), scheme, (200,200))
    with pytest.raises(ValueError):
        replace(scheme, release=1)


def test_already_quiet_bed_no_chatter_and_no_speech():
    silent = report(dict(v='voice',m='music'), v=tone(amp=0), m=tone(amp=.13))
    assert not plan(silent, PRESETS['多人聊天']).curves
    mixed = report(dict(v='voice',m='music'), v=tone(amp=.17), m=tone(amp=.004))
    assert 'm' not in plan(mixed, PRESETS['配音']).curves
    with pytest.raises(ValueError):
        list(with_curves(replace(mixed.measured.snapshot,identity='other'), plan(mixed, PRESETS['配音'])))


def test_turns_cut_and_peak_protection():
    x = tone(4000, .028)
    x[96000:] *= 12.
    x[144000] = 1.26
    r = report(dict(v='voice'), speech=((0,2250,'安'),(1750,4000,'林')), cuts=(('v', 2500),), v=x)
    proposal = plan(r, PRESETS['多人聊天'])
    curve = proposal.curves['v']
    assert curve.at(500)>0 and curve.at(3499)<0
    assert curve.at(2000) == pytest.approx(0.)
    assert curve.at(2500) < -40
    assert curve.at(2494) > -12 and curve.at(2506) > -12
    assert proposal.trim == 0  # The speaker correction already leaves enough room.
    assert 1.26*10**(curve.at(3000)/20) <= .89
    x[144000] = 2.1
    louder = report(dict(v='voice'), speech=((0,2250,'安'),(1750,4000,'林')), cuts=(('v', 2500),), v=x)
    spike = plan(louder, PRESETS['多人聊天'])
    assert spike.trim < 0
    assert 2.1*10**(spike.curves['v'].at(3000)/20) <= .89
    assert spike.curves['v'].at(2750) == curve.at(2750)


def test_locked_or_existing_automation_and_unknown_lane_are_not_changed():
    x = report(dict(v='voice', bgm='music', g='game', extra='other'),
               protected=dict(v='已锁定',bgm='已有自动包络'), v=tone(amp=.06),
               bgm=tone(amp=.2),g=tone(amp=.14),extra=tone(amp=.2))
    proposed = plan(x, PRESETS['游戏精华'])
    assert set(proposed.curves) == {'g'}
    assert '已有自动包络' in ''.join(proposed.warnings)


def test_preflight_rejects_all_if_a_later_lane_is_locked(app, tmp_path):
    p = project_for(tmp_path)
    bed = add_bed(p, tmp_path, 0, 2400)
    stack = QUndoStack()
    bed.locked = True
    curve = GainCurve((Keyframe(0, -2.),))
    with pytest.raises(ValueError):
        highlight_mix.commit(p, stack, dict(A1=curve, BGM=curve))
    assert not stack.count() and not track_curve(p,'A1','duck').points


def test_plan_commit_reopen_undo_and_late_result(app, tmp_path):
    p = project_for(tmp_path)
    bed = add_bed(p,tmp_path,0,2400)
    manual = [[0, -1., 'smooth'], [1000, -3., 'hold'], [2000, 0., 'linear']]
    p.studio_state['audio_keyframes'] = {'BGM':{'manual': manual}}
    before = p.to_dict()
    stack = QUndoStack()
    frozen = freeze(p)
    r = diagnose(measure(frozen, JobControl(), tmp_path), dict(A1='voice', BGM='music'))
    candidate = plan(r, PRESETS['游戏精华'])
    assert p.to_dict() == before and stack.count() == 0
    bed.locked = True
    with pytest.raises(ValueError):
        adopt(p,stack,candidate)
    assert not stack.count()
    bed.locked = False
    adopt(p,stack,candidate)
    assert stack.count() == 1
    assert track_curve(p,'BGM').rows() == manual
    assert track_curve(p,'BGM','duck') == candidate.curves['BGM']
    assert tuple(with_curves(frozen,candidate)) == freeze(p).layers
    assert set(freeze(p).protected) == {'A1', 'BGM'}
    save_project(p, tmp_path/'reopen.2byteproj')
    reopened = load_project(tmp_path/'reopen.2byteproj')
    assert track_curve(reopened,'BGM').rows() == manual
    assert track_curve(reopened,'BGM','duck') == candidate.curves['BGM']
    stack.undo()
    assert p.studio_state['audio_keyframes'] == {'BGM':{'manual': manual}}
    assert freeze(p).identity == frozen.identity
    stack.redo()
    assert track_curve(p,'BGM','duck') == candidate.curves['BGM']


def test_two_non_overlapping_adoptions_are_reversible_and_never_replace_manual_edits():
    from dataclasses import replace
    first = lines()
    preset = PRESETS['游戏精华']
    applied = plan(first, preset, (350,1000))
    protected = {k:'已有自动包络' for k in applied.curves}
    current = replace(first, measured=replace(first.measured,
                      snapshot=replace(first.measured.snapshot,protected=protected)))
    assert not plan(current,preset,(1400,2400)).curves
    assert not plan(current,preset,(600,1600),owned=applied.curves).curves
    after = plan(current,preset,(1400,2400),owned=applied.curves)
    assert set(after.curves) == set(applied.curves)
    for lane, merged in after.combined().items():
        assert merged.at(800) == applied.curves[lane].at(800)
        assert merged.at(1500) == after.curves[lane].at(1500)
        assert merged.at(1100)==0
    manual = GainCurve((Keyframe(0,-4.,'smooth'), Keyframe(300,0.)))
    assert 'v' not in plan(current,preset,(1400,2400),owned={'v':manual}).curves


def test_selecting_another_risk_and_adjusting_depth_reuse_the_activity(monkeypatch):
    from twobyteasr.studio import mix_quality_plan as mixing
    data = lines()
    calls = []
    original = mixing.ducking_curve

    def observed(samples, *args, **kwargs):
        calls.append(len(samples))
        return original(samples, *args, **kwargs)
    monkeypatch.setattr(mixing, 'ducking_curve', observed)
    base = PRESETS['游戏精华']
    full = plan(data, base)
    local = plan(data, base, (1000, 3400))
    for lane in ('bgm','game','fx'):
        for time in range(1050,3350,11):
            assert local.curves[lane].at(time) == pytest.approx(full.curves[lane].at(time))
    reduced = plan(data, replace(base,depth=5.))
    assert reduced.curves['bgm'].at(1300) == -5.
    assert len(calls)==1
    plan(data,replace(base,attack=120))
    assert len(calls)==2


def test_overloaded_locked_bed_never_gets_more_voice_on_top():
    data = report(dict(v='voice', music='music'), protected={'music': '已锁定'},
                  v=tone(amp=.04), music=tone(amp=.98, freq=169))
    item = plan(data, PRESETS['游戏精华'])
    assert 'music' not in item.curves
    assert all(point.db <= 0 for point in item.curves.get('v',GainCurve()).points)
    assert any('峰值' in text for text in item.warnings)
