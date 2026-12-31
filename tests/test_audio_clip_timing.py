"""Independent audio must not borrow a video clock or lose effects at save."""
import copy
from fractions import Fraction

import pytest
from tests.test_clip_speed import film
from tests.test_unified_native_lifecycle import shell
from twobyteasr.timeline.clip_speed import clip_timing_command, audio_timing_supported
from twobyteasr.projects.studio_project import load_project, save_project
from twobyteasr.playback.audio_graph import capture_audio_graph

PITCH = 'playbackPitchV1'


def audio(film):
    keys = [film.put('音乐.mp3', start, start+2000, '独立') for start in (0, 3000, 6000)]
    track = next(t for t in film.project.audio_tracks if t.name == '独立')
    return track.id, keys


def test_batch_atomic_undo_and_reopen(film):
    lane, ids = audio(film)
    other = film.put('音乐.mp3', 0, 12000, '背景')
    p = film.project
    film.find(ids[0]).effects['unknownV7'] = {'raw':[1, None, '保持']}
    before = film.everything()
    selected = [(lane, ids[1]), (lane, ids[0])]
    assert audio_timing_supported(p, selected)
    cmd = clip_timing_command(p, selected, rate=Fraction(2), pitch_cents=-300, formant=True)
    assert film.everything() == before
    film.stack.push(cmd)
    assert [film.when(k) for k in ids] == [(0,1000),(2000,3000),(4000,6000)]
    assert film.when(other) == (0,12000)
    expected = dict(mode='custom', cents=-300, formant=True)
    assert film.find(ids[0]).effects[PITCH] == expected
    assert film.find(ids[2]).playback_rate == 1 and not film.find(ids[2]).effects
    import json
    old, new = json.loads(before), p.to_dict()
    for key in ('video_tracks','cues','asr_evidence','edit_sequence','studio_state','av_track_groups'):
        assert old[key] == new[key]
    assert [t for t in old['audio_tracks'] if t['id']!=lane] == [t for t in new['audio_tracks'] if t['id']!=lane]
    film.stack.undo()
    assert film.everything() == before
    film.stack.redo()
    path = save_project(p,film.folder/'audio.2byteproj')
    restored = load_project(path)
    assert restored.schema_version == p.schema_version
    clips = next(t.clips for t in restored.audio_tracks if t.id==lane)
    assert clips[0].effects == {PITCH:expected,'unknownV7':{'raw':[1,None,'保持']}}
    assert clips[0].source_out_ms == 2000 and clips[0].playback_rate == 2
    next(a for a in restored.media_pool if a.asset_id==clips[0].asset_id).offline=False
    layers = capture_audio_graph(restored)['inputs']
    assert next(x for x in layers if x['clip_id']==ids[0])['effects'][PITCH]==expected
    assert all('effects' not in x for x in layers if x['clip_id'] not in ids[:2])


def test_duration_and_pitch_only(film):
    lane, ids = audio(film)
    p = film.project
    keys = [(lane,ids[0])]
    film.stack.push(clip_timing_command(p, keys, duration_ms=1333, ripple=False, preserve_pitch=False))
    assert film.when(ids[0]) == (0,1333) and film.when(ids[1]) == (3000,5000)
    assert film.find(ids[0]).playback_rate == 2000/1333
    assert film.find(ids[0]).effects[PITCH]['mode']=='natural'
    film.stack.push(clip_timing_command(p, keys, pitch_cents=800))
    assert film.when(ids[0]) == (0,1333) and film.find(ids[0]).effects[PITCH]['cents']==800
    film.stack.push(clip_timing_command(p, keys))
    assert PITCH not in film.find(ids[0]).effects
    assert all('effects' not in c for t in p.to_dict()['audio_tracks'] for c in t['clips'])


@pytest.mark.parametrize('case',['locked','linked','duplicate','missing','mix','follower','collision','overlap','rate'])
def test_reject_without_mutation(film,case):
    lane, ids = audio(film)
    p = film.project
    track = next(t for t in p.audio_tracks if t.id==lane)
    keys = [(lane,ids[0]),(lane,ids[1])]
    if case=='locked': track.locked=True
    if case=='linked': keys=[(p.audio_tracks[0].id,p.audio_tracks[0].clips[0].id)]
    if case=='duplicate':keys[1]=keys[0]
    if case=='missing':keys[1]=(lane,'gone')
    if case=='mix':keys[1]=('V1',film.main[0].id)
    if case=='follower':track.stream_ordinal=1
    if case=='overlap':track.clips[1].timeline_in_ms=1000;track.clips[1].timeline_out_ms=3000
    before=copy.deepcopy(vars(track))
    if case not in ('rate','collision'):
        assert not audio_timing_supported(p,keys)
    with pytest.raises(ValueError):
        clip_timing_command(p,keys,rate=9 if case=='rate' else .5,ripple=False)
    assert vars(track)==before


def test_writer_receipt_and_export_identity(film):
    import json
    import orjson
    from twobyteasr.exports.audio_export import capture_audio_mix
    from twobyteasr.projects.unified_document import _initial_bytes
    from twobyteasr.projects.unified_background import _verify_tracks, UnpublishedMedia
    from twobyteasr.studio.field_batches import prepare
    from twobyteasr.studio.history_drawer_ui import _replay
    lane, ids = audio(film)
    p = film.project
    p.studio_state['audio_master_mode'] = 'mix_all'
    for asset in p.media_pool:
        asset.offline = False
    before = json.loads(_initial_bytes(p))
    cmd = clip_timing_command(p, [(lane, ids[0])], rate=2, pitch_cents=300)
    rows, _ = prepare(p, cmd)
    assert rows and all(row[0][0] == 'audio_tracks' for row in rows)
    projected = copy.deepcopy(before)
    for record in rows:
        _replay(projected, record, False)
    assert json.loads(_initial_bytes(p)) == before
    film.stack.push(cmd)
    actual = json.loads(_initial_bytes(p))
    assert actual['audio_tracks'] == projected['audio_tracks']
    _verify_tracks({'audio_tracks':orjson.dumps(p.audio_tracks)}, actual, {})
    layers = capture_audio_mix(p)
    chosen = [r for r in layers if r.get('audio_clip_id') == ids[0]]
    assert chosen and all(r[PITCH]['cents']==300 for r in chosen)
    assert all(PITCH not in r for r in layers if r.get('audio_clip_id')!=ids[0])
    film.find(ids[0]).effects[PITCH]['cents'] = 301
    with pytest.raises(UnpublishedMedia):
        _verify_tracks({'audio_tracks':orjson.dumps(p.audio_tracks)}, actual, {})


def test_stale_batch_cannot_replace_newer_clip_state(film):
    from twobyteasr.studio.field_batches import prepare
    lane, ids = audio(film)
    p = film.project
    cmd = clip_timing_command(p, [(lane, ids[0]), (lane, ids[1])], rate=2)
    film.find(ids[1]).gain_db = -9.
    before = film.everything()
    with pytest.raises(ValueError):
        prepare(p, cmd)
    assert film.everything() == before


def test_rust_timing_transaction_reopens(shell, tmp_path, monkeypatch):
    from tests.test_media_proposals import build
    from twobyteasr.projects.studio_save import capture_manual_save
    from twobyteasr.projects.studio_project import save_project_revision
    from twobyteasr.projects.unified_document import bind, release, verify_export
    from twobyteasr.projects.save_ownership import bind_studio_reader
    monkeypatch.chdir(tmp_path)
    (tmp_path/'movie.mp4').touch()
    page, core = shell
    p, stack = page.project, page.undo_stack
    stack.push(build('audio', p, tmp_path, monkeypatch))
    lane = p.audio_tracks[-1]
    keys = [(lane.id, lane.clips[0].id)]
    before = core.head
    cmd = clip_timing_command(p, keys, rate=2, pitch_cents=300)
    monkeypatch.setattr(cmd, 'redo', lambda: pytest.fail('unverified live mutation'))
    stack.push(cmd)
    accepted = core.head
    assert accepted != before
    verify_export(p)
    stack.undo()
    assert core.head == before and not p.audio_tracks[-1].clips[0].effects
    stack.redo()
    verify_export(p)
    saved, _ = save_project_revision(capture_manual_save(page, p, 4), tmp_path/'audio.2byteproj', compact=True)
    release(p)
    page.project = p = load_project(saved, apply_annotations=False)
    bind_studio_reader(p)
    restored = bind(p)
    assert restored.head == accepted
    assert p.audio_tracks[-1].clips[0].effects[PITCH]['cents'] == 300
    verify_export(p)
    restored.checkout(before)
    restored.checkout(accepted)
    verify_export(p)
