"""Regression coverage for request-local duplicates and short ECAPA probes."""
import numpy as np
import pytest

from twobyteasr.recognition.scoped_voiceprint import proposals, sample_windows


def _add_track(rows, embeddings, label, starts, whole, *, length=4., halves=None):
    rows.extend(dict(speaker=label,start=start,end=start+length) for start in starts)
    first,second = halves if halves is not None else (whole,whole)
    for suffix, vector in zip(('#w','#0','#1'),(whole,first,second)):
        if vector is not None:
            embeddings['0|'+label+suffix] = vector


def _compare(rows, embeddings):
    return proposals(rows,sample_windows(rows),embeddings)


def test_multichunk_accepts_nonoverlapping_anchor_duplicate_and_short_probe():
    rows, embeddings = [], {}
    primary, other = [1.,0.,0.,0.,0.], [.60,.80,0.,0.,0.]
    same_voice, competing_voice = set(),set()
    for request in range(1,5):
        offset = request * 100
        first,second = f'R{request:03d}_S00',f'R{request:03d}_S01'
        _add_track(rows,embeddings,first,[offset+1,offset+10],primary)
        _add_track(rows,embeddings,second,[offset+3.5,offset+18,offset+24],other)
        same_voice.add(first)
        competing_voice.add(second)
    duplicate = 'R002_S02'
    _add_track(rows,embeddings,duplicate,[240,248],[.98,0.,np.sqrt(1-.98**2),0.,0.])
    label = 'R002_S03'
    probe = np.array([.82,0.,0.,np.sqrt(1-.82**2),0.])
    perpendicular = np.array([0.,0.,0.,0.,1.])
    halves = [np.sqrt(.75)*probe + direction*.50*perpendicular for direction in (-1,1)]
    _add_track(rows,embeddings,label,[256],probe,halves=halves)
    same_voice.update((duplicate,label))
    report = _compare(rows,embeddings)
    assert report['self_consistency'][label] == .50
    assert {frozenset(group) for group in report['automatic_groups']} == {
        frozenset(same_voice),frozenset(competing_voice)}
    assert all(set(pair['labels']) != {'R002_S00',duplicate} for pair in report['conflicts'])
    assert any(step['kind']=='probe' and label in step['right'] for step in report['automatic_support'])


def test_real_overlap_keeps_confusable_people_separate_across_four_requests():
    rows, embeddings = [], {}
    for request in range(1,5):
        offset = request*100
        for speaker, shifts in enumerate(((0,8,16),(.31,24,32))):
            _add_track(rows,embeddings,f'R{request:03d}_S{speaker:02d}',
                       [offset+shift for shift in shifts],[1.,0.])
    report = _compare(rows,embeddings)
    assert report['automatic_groups'] == []
    for request in range(1,5):
        assert {'labels':[f'R{request:03d}_S00',f'R{request:03d}_S01'],'reason':'overlap'} in report['conflicts']


@pytest.mark.parametrize('scope',['API','R001'])
def test_single_request_and_multichunk_local_075_065_have_same_threshold(scope):
    rows,embeddings = [],{}
    start,other = f'{scope}_S01',f'{scope}_S02'
    _add_track(rows,embeddings,start,[0,6],[1.,0.,0.])
    whole = [.75,np.sqrt(1-.75**2),0.]
    half = [.65,np.sqrt(1-.65**2),0.]
    _add_track(rows,embeddings,other,[75,81],whole,halves=(half,half))
    # A second request makes R001 an actual multi-request input.
    if scope!='API':
        _add_track(rows,embeddings,'R002_S01',[1000,1100],[0.,0.,1.])
    report = _compare(rows,embeddings)
    assert report['automatic_groups'] == [[start,other]]
    pair = next(row for row in report['pair_scores'] if row['labels']==[start,other])
    assert (pair['whole'],pair['lowest']) == (.75,.65)


def test_probe_with_two_usable_halves_qualifies_like_shorter_single_half():
    rows, embeddings = [], {}
    _add_track(rows,embeddings,'R001_S01',[0,6],[1.,0.,0.,0.])
    single = [.73,np.sqrt(1-.73**2),0.,0.]
    whole = np.array([.73,0.,np.sqrt(1-.73**2),0.])
    perpendicular = np.array([0.,0.,0.,1.])
    halves = [np.sqrt(.74)*whole + direction*np.sqrt(.26)*perpendicular for direction in (-1,1)]
    _add_track(rows,embeddings,'R002_S01',[100],single,length=2.1,halves=(single,None))
    _add_track(rows,embeddings,'R003_S01',[200],whole,halves=halves)
    report = _compare(rows,embeddings)
    assert report['self_consistency']['R003_S01'] == .48
    assert report['automatic_groups'] == [['R001_S01','R002_S01','R003_S01']]


def test_overlapping_probes_compete_but_nonoverlapping_probes_can_both_attach():
    rows,embeddings = [],{}
    _add_track(rows,embeddings,'R001_S01',[0,6],[1.,0.])
    _add_track(rows,embeddings,'R002_S01',[100],[1.,0.],length=2.)
    _add_track(rows,embeddings,'R002_S02',[102.01],[1.,0.],length=2.)
    report = _compare(rows,embeddings)
    assert report['automatic_groups'] == [['R001_S01','R002_S01','R002_S02']]
    rows[-1]['start'] -= .3
    report = _compare(rows,embeddings)
    assert report['automatic_groups'] == []
    assert {'labels':['R002_S01','R002_S02'],'reason':'overlap'} in report['conflicts']
