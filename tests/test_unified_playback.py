"""Real Rust worker, Studio command stack and preview layer inputs, without decoding."""
import os
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication, QWidget

from twobyteasr.playback.playback_plan import PlaybackPlan, playback_plan
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.unified_document import bind, release
from twobyteasr.studio.history_drawer_ui import HistoryStack
from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin
from twobyteasr.studio.studio_video_flow import StudioVideoFlowMixin
from twobyteasr.timeline.studio_edit_sequence import sequence_of
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import (
    add_audio_clip, add_media_asset, add_video_clip, create_audio_track, create_video_track,
    set_audio_master_mode,
)
from twobyteasr.timeline.studio_transitions import set_transition


@pytest.fixture
def studio(monkeypatch, tmp_path):
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('Use unified_sandbox with Rust worker')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    p = page.project = SubtitleProject(
        StudioMedia(str(tmp_path/'main.mp4'), duration_ms=6000, width=160, height=90),
        cues=[StudioCue('a', 100, 850, 'first'), StudioCue('b', 700, 900, 'second', speaker_id='S01'),
              StudioCue('hidden', 1100, 1400, 'hidden', transform={'hidden': True}),
              StudioCue('chosen', 4100, 4500, 'manual')])
    p.validate()
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    p.audio_tracks[0].locked = False
    asset = add_media_asset(p, tmp_path/'second.mp4', duration_ms=6000,
                            video_metadata={'has_video': True, 'width': 160, 'height': 90},
                            audio_metadata={'has_audio': True})
    lane = create_video_track(p)
    clip = add_video_clip(p, lane.id, asset.asset_id, timeline_in_ms=500, source_in_ms=101,
                          source_out_ms=2051, audio_enabled=False)
    clip.playback_rate = 1.5
    clip.timeline_out_ms = 1800
    sound = create_audio_track(p)
    bg = add_audio_clip(p, sound.id, asset.asset_id, timeline_in_ms=900,
                        source_in_ms=103, source_out_ms=2103)
    bg.gain_db = -2.
    p.studio_state['audio_track_gain_db'] = {sound.id: -3.}
    set_audio_master_mode(p, 'mix_all')
    set_transition(p, 'audio', sound.id, right_clip_id=bg.id, edge='in', duration_ms=300)
    for item in p.media_pool:
        item.offline = False
    page.undo_stack = HistoryStack(page)
    compat = playback_plan(p)
    assert compat.unified is None
    core = bind(p)
    try:
        yield p, core, page.undo_stack
    finally:
        release(p)
        page.close()


def test_studio_video_and_audio_layers_share_one_rust_sample(studio, monkeypatch):
    p, session, _ = studio
    plan = playback_plan(p)
    legacy = PlaybackPlan(p, plan.revision)
    view = SimpleNamespace(project=p, _video_transform_preview_overrides={}, _video_effects_preview_overrides={},
                           _preview_media_path=lambda path: path, _overlay_playback_path=lambda path, **kw: path,
                           _past_verified_source_end=lambda asset, source: False)
    def forbidden(*args):
        pytest.fail('Rust layer resolution must not call the old video index or mapper')
    for _, index, _ in plan.tracks:
        monkeypatch.setattr(index, 'at', forbidden)
    monkeypatch.setattr('twobyteasr.timeline.clip_time_mapper.map_project_time', forbidden)
    times = [0, 499, 500, 501, 899, 900, 1100, 1799, 1800, 2899, 2900, 5999, 900]
    for at in times:
        video = StudioVideoFlowMixin._multitrack_preview_layers(view, at)
        audio = StudioVideoFlowMixin._multitrack_audio_layers(view, at)
        assert [(v['track_id'], v['clip_id']) for v in video] == [(t.id, c.id) for t, c in legacy.video_at(at)]
        if 500 <= at < 1800:
            assert video[-1]['source_ms'] == round(101 + (at - 500) * 1.5)
        assert audio == legacy.audio_at(at, decoder_spans=True)
        if at == 900:
            assert len(audio) == 2 and audio[-1]['gain_db'] == -5.
            assert audio[-1]['audio_envelopes'] and audio[-1]['source_ms'] == 103
    counts = plan.unified.counts
    assert counts['rust_video'] == counts['rust_audio'] == counts['queries'] == len(times), counts


def test_no_stale_plan_during_edit_checkout_or_release(studio):
    p, core, stack = studio
    old = playback_plan(p)
    assert len(old.audio_at(950)) == 2
    stack.beginMacro('mute')
    stack.push(media_graph_command(p, 'mute', lambda q: setattr(q.audio_tracks[-1], 'muted', True)))
    editing = playback_plan(p)
    assert len(editing.audio_at(950)) == 1
    assert editing.unified.counts['queries'] == 0
    stack.endMacro()
    for move, expected in ((lambda: None, 1), (stack.undo, 2), (stack.redo, 1)):
        move()
        plan = playback_plan(p)
        assert len(plan.audio_at(950)) == expected
        assert plan.unified.counts['rust_audio'] == 1, plan.unified.counts
    assert core.client.revision == 3
    assert old.unified.video(old, 950) is None
    release(p)
    assert plan.unified.video(plan, 950) is None
    assert playback_plan(p).unified is None


def test_playback_highlight_tracks_observed_frame_without_manual_selection(studio):
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    p, core, stack = studio
    table, timeline, targets = [], [], []
    session = SimpleNamespace(runtime=state_for(p), active_cue_ids=frozenset(),
                              active_cue_id='', selected_cue_id='chosen')
    view = SimpleNamespace(
        session=session, project=p, _cue_lookup={c.id: c for c in p.cues},
        cue_model=SimpleNamespace(set_active_cues=table.append),
        timeline=SimpleNamespace(set_active_cues=timeline.append),
        cue_controller=SimpleNamespace(sync_playhead_target=lambda ms, rule: targets.append(ms)),
        _playhead_target_rule=lambda: 'current', _caption_sample_ms=lambda ms: ms - 10,
        _follow_caption_editor=lambda ms, clock_sample: None)
    plan = playback_plan(p)
    for at in (100, 700, 800, 850, 900, 1100):
        plan.video_at(at)
        StudioPlaybackFlowMixin._update_active_cues(view, at + 10)
    assert table == timeline == [{'a'}, {'a', 'b'}, {'b'}, set()]
    assert session.selected_cue_id == 'chosen'
    assert targets == [110, 710, 810, 860, 910, 1110]
    assert plan.unified.counts['queries'] == 6
    assert plan.unified.counts['rust_cues'] == 5
    assert plan.unified.counts['python_cue_projection'] == 1
    StudioPlaybackFlowMixin._update_active_cues(view, 110)
    reads = plan.unified.counts['queries']
    hits = plan.unified.counts['rust_cues']
    stack.push(SetCueFieldsCommand(p, 'a', {'text': 'edited'}, 'edit'))
    StudioPlaybackFlowMixin._update_active_cues(view, 110)
    assert session.active_cue_ids == {'a'}
    updated = playback_plan(p)
    assert core.client.revision == 1
    assert updated.unified.counts['queries'] == (reads + 1 if updated is plan else 1)
    assert updated.unified.counts['rust_cues'] == (hits + 1 if updated is plan else 1)


def test_solo_locked_track_relink_and_visibility(studio, tmp_path):
    from twobyteasr.playback.audio_playback_graph import set_audio_track_solo
    p, core, stack = studio
    path = str(tmp_path/'replaced.mp4')
    def edit(q):
        set_audio_track_solo(q, q.audio_tracks[-1].id, True)
        q.audio_tracks[-1].locked = True
        q.media_pool[-1].canonical_source = path
        q.video_tracks[-1].enabled = False
    stack.push(media_graph_command(p, 'solo', edit))
    plan = playback_plan(p)
    assert [t.id for t, _ in plan.video_at(1050)] == ['V1']
    assert [a['source_path'] for a in plan.audio_at(1050)] == [path]
    assert plan.unified.counts['rust_audio'] == plan.unified.counts['rust_video'] == 1
    stack.undo()
    restored = playback_plan(p)
    assert len(restored.video_at(1050)) == len(restored.audio_at(1050)) == 2
    assert restored.unified.counts['queries'] == 1


def test_dissolve_keeps_both_compositor_handles_and_rust_elsewhere(studio):
    p, _, stack = studio
    def edit(q):
        lane = q.video_tracks[-1]
        def insert(at):
            return add_video_clip(q, lane.id, q.media_pool[-1].asset_id, timeline_in_ms=at,
                                  source_in_ms=1000, source_out_ms=2000, audio_enabled=False)
        left, right = insert(2500), insert(3500)
        set_transition(q, 'video', lane.id, left.id, right.id, duration_ms=400)
    stack.push(media_graph_command(p, 'dissolve', edit))
    plan = playback_plan(p)
    legacy = PlaybackPlan(p, plan.revision)
    for at in (1200, 2700, 3499, 3500, 3501, 3800, 5100):
        layers = plan.video_at(at)
        assert layers == legacy.video_at(at)
        assert len(layers) == (3 if 3300 <= at < 3700 else 2 if at < 4500 else 1)
        for track, clip in layers:
            assert plan.video_source_ms(track, clip, at) == legacy.video_source_ms(track, clip, at)
    assert plan.unified.counts['python_compositor'] == 3
    assert plan.unified.counts['rust_video'] == 4


def test_retained_razor_and_ripple_refresh_clip_identities(tmp_path, monkeypatch):
    from twobyteasr.timeline.studio_clip_edit import playhead_edit_command
    from twobyteasr.timeline.razor_splice import RazorSplice
    if not os.getenv('TWOBYTE_UNIFIED_HOME') or not os.getenv('TWOBYTE_DOCUMENT_EXE'):
        pytest.skip('Use unified_sandbox with Rust worker')
    monkeypatch.setenv('TWOBYTE_UNIFIED_STUDIO', '1')
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    p = page.project = SubtitleProject(StudioMedia(str(tmp_path/'main.mp4'), duration_ms=6000,
                                                  width=160, height=90))
    p.validate()
    p.video_tracks[0].locked = sequence_of(p).video_track_locked = False
    p.audio_tracks[0].locked = p.media_pool[0].offline = False
    p.render_settings['_cue_domain'] = 'timeline'
    stack = page.undo_stack = HistoryStack(page)
    core = bind(p)
    try:
        def check():
            plan = playback_plan(p)
            legacy = PlaybackPlan(p, plan.revision)
            for at in (2999, 3000, 2000, 1999, 3999, 4000, 4999, 5000):
                assert plan.video_at(at) == legacy.video_at(at)
                assert plan.audio_at(at, decoder_spans=True) == legacy.audio_at(at, decoder_spans=True)
            assert plan.unified.counts['rust_audio'] == plan.unified.counts['rust_video'] == 8
        check()
        for at in (2000, 4000):
            command = playhead_edit_command(p, 'split', at)
            assert isinstance(command, RazorSplice)
            stack.push(command)
            check()
        stack.push(playhead_edit_command(p, 'ripple_end', 3000))
        check()
        stack.undo()
        check()
        stack.redo()
        check()
        assert core.client.revision == 5
    finally:
        release(p)
        page.close()


@pytest.mark.parametrize('failure', ['revision', 'at', 'missing', 'clock', 'worker'])
def test_wrong_tick_or_incomplete_layers_fall_back(studio, monkeypatch, failure):
    p, core, _ = studio
    plan = playback_plan(p)
    legacy = PlaybackPlan(p, plan.revision)
    request = core.client.request

    def corrupt(op, **kwargs):
        assert op == 'playback'
        if failure == 'worker':
            raise RuntimeError('closed')
        result = request(op, **kwargs)
        if failure in ('revision', 'at'):
            result[failure] += 1
        for kind in ('video', 'audio'):
            if failure == 'missing':
                result[kind].pop()
            if failure == 'clock':
                result[kind][0]['source_us'] += 100000
        return result

    monkeypatch.setattr(core.client, 'request', corrupt)
    assert plan.audio_at(1001) == legacy.audio_at(1001)
    assert plan.video_at(1001) == legacy.video_at(1001)
    assert not (plan.unified.counts['rust_audio'] or plan.unified.counts['rust_video'])
