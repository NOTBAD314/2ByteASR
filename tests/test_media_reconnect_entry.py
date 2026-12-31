"""Legacy probes and acknowledged media changes must preserve the active edit."""
import copy
from types import SimpleNamespace as NS

import pytest
from PySide6.QtWidgets import QApplication

from tests.test_media_reconnect_safety import project, row
from twobyteasr.media import media_availability as health
from twobyteasr.projects.studio_runtime_state import DirtyDomain, StateDelta
from twobyteasr.studio.studio_cue_controller import StudioCueController
from twobyteasr.studio.studio_media_flow import StudioMediaFlowMixin as Flow
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import relink_media_asset
from twobyteasr.timeline.studio_sequence_mapper import map_playhead_between_sequences, timeline_to_source


@pytest.mark.parametrize('pts',[1000,3000])
def test_legacy_probe_cannot_change_a_known_take_before_the_health_timer(tmp_path,pts):
    app=QApplication.instance() or QApplication([])
    path=tmp_path/'same.mov'
    path.write_bytes(b'x'*48)
    p=project(path)
    key=p.media_pool[0].asset_id
    original=p.media.fingerprint
    p.media_pool[0].video_metadata.pop('has_video',None)
    # Same path, same open generation. A drive letter was reused while the file was being checked.
    stat=dict(status='available',path=str(path),signature=row(path)['signature'],reason='')
    health.apply_availability(p,{str(path):stat})
    seen=[]
    def publish(doc,paths,results):
        assert doc is p and tuple(paths)==(str(path),)
        seen.append('published')
        health.apply_availability(doc,results)
    page=NS(project=p,project_path='owned.2byteproj',_project_probe_generation=3,
            _studio_trace=lambda *_a,**_k:None,timeline=NS(refresh_media_graph=lambda **kw:None,playhead_ms=500),
            _refresh_edit_playback_state=lambda:None,_sync_multitrack_preview_at=lambda ms:None,
            media_availability=NS(apply=publish))
    incoming=row(path,pts)
    Flow._project_media_probe_ready(page,3,page.project_path,
        dict(source=str(path),identity=incoming['identity'],binding=0,owner=id(p)))
    print('legacy response',pts,'expected',original,'actual',p.media.fingerprint,'offline',p.media_pool[0].offline,
          'verdict',p._media_availability[str(path)]['status'])
    assert p.media_pool[0].asset_id==key and p.media.fingerprint==p.media_pool[0].fingerprint==original
    if pts==1000:
        assert p.media_pool[0].video_metadata['has_video'] and health.media_available(p,str(path))
    else:
        assert p.media_pool[0].offline and not health.media_available(p,str(path))
        with pytest.raises(ValueError,match='重新链接'):health.require_available(p._media_availability)


def test_relink_does_not_map_a_retained_segment_as_deleted(tmp_path):
    app=QApplication.instance() or QApplication([])
    old=tmp_path/'D'/'same.mov'
    new=tmp_path/'F'/'same.mov'
    p=project(old)
    uid=p.media_pool[0].asset_id
    command=media_graph_command(p,'重新链接素材',lambda work:relink_media_asset(
        work,uid,str(new),identity=row(new)['identity']))
    (_,before),(_,after)=command.relink
    assert before.segments[0].id==after.segments[0].id
    assert timeline_to_source(before,1760).source_ms==timeline_to_source(after,1760).source_ms==1760
    timeline=NS(playhead_ms=1760,drop_gone_clips=lambda p:None)
    seeks=[]
    def structural(one,two,**kw):
        here=map_playhead_between_sequences(one,two,timeline.playhead_ms)
        timeline.playhead_ms=here.timeline_ms
        seeks.append(here.timeline_ms)
    owner=NS(session=NS(project=p,selected_cue_id=''),page=NS(timeline=timeline,_sequence_changed=structural))
    def send(action,first,last):
        delta=StateDelta(action,DirtyDomain.SEQUENCE_STRUCTURE,frozenset(),frozenset(),(),
                         '', '', 1,sequence_before=first,sequence_after=last)
        StudioCueController.consume_state_delta(owner,delta)
        print('structural targets',action,seeks,'playhead',timeline.playhead_ms)
    for a,b in ((before,after),(after,before),(before,after)):
        send('media_relink',a,b)
        assert timeline.playhead_ms==1760 and not seeks
    # Preserve structural mapping when there really is a ripple.
    cut=copy.deepcopy(after)
    cut.segments[0].source_in_ms=300
    cut.segments[0].timeline_out_ms-=300
    send('ripple_start',after,cut)
    assert seeks==[1460]


def test_unified_history_checkout_retains_the_media_relink_event(tmp_path):
    """The document projects the accepted graph, bypassing MediaGraphCommand.redo."""
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.timeline.studio_edit_sequence import replace_runtime_sequence
    old = tmp_path/'old'/'same.mov'
    new = tmp_path/'moved'/'same.mov'
    p = project(old)
    uid = p.media_pool[0].asset_id
    health.apply_availability(p, {str(old): dict(path=str(old), status='missing', reason='detached')})
    move = media_graph_command(p, '重新链接素材', lambda w: relink_media_asset(
        w, uid, str(new), identity=row(new)['identity']))
    runtime = state_for(p)
    timeline = NS(playhead_ms=1760, drop_gone_clips=lambda project: None)
    def structural(before, after, **kw):
        result = map_playhead_between_sequences(before, after, timeline.playhead_ms)
        timeline.playhead_ms = result.timeline_ms
    owner = NS(session=NS(project=p, selected_cue_id=''), page=NS(timeline=timeline, _sequence_changed=structural))
    flags = DirtyDomain.SEQUENCE_STRUCTURE | DirtyDomain.MEDIA_POOL | DirtyDomain.MEDIA_TIMING
    for expected_generation, forward in enumerate((True, False, True), 1):
        media, seq = move.relink[int(forward)]
        with runtime.transaction(p, action_id='history_checkout', dirty=flags,
                                 replace_media=True, snapshot_cues=False):
            p.media = copy.deepcopy(media)
            p.media_pool = copy.deepcopy(move.after_pool if forward else move.before_pool)
            replace_runtime_sequence(p, copy.deepcopy(seq))
        change = runtime.last_delta
        assert change.action_id == 'history_checkout'
        assert change.sequence_before and change.sequence_after
        StudioCueController.consume_state_delta(owner, change)
        print('document change', change.action_id, 'forward', forward, 'cursor', timeline.playhead_ms)
        assert timeline.playhead_ms == 1760
        assert getattr(p, '_media_binding_generation', 0) == expected_generation
        assert health.media_available(p, p.media.path) is forward
    # A display name or a caption change does not reopen the decoder.
    with runtime.transaction(p, action_id='history_checkout', dirty=flags,
                             replace_media=True, snapshot_cues=False):
        p.media_pool = copy.deepcopy(p.media_pool)
        p.media_pool[0].display_name = 'renamed only'
    assert not getattr(runtime.last_delta, 'relinked_asset_ids', ())
    assert getattr(p, '_media_binding_generation', 0) == 3


@pytest.mark.parametrize('suppressed', [True, False])
def test_reconnect_preserves_audio_choice_before_first_new_request(tmp_path, suppressed):
    from twobyteasr.studio.studio_media_availability import StudioMediaAvailability

    p = project(tmp_path/'same.mov')
    events = []
    class Output:
        def unload(self):
            self._output_suppressed = False
            events.append('unload')

        def set_output_suppressed(self, value):
            self._output_suppressed = value
            events.append('muted')

    engine = Output()
    engine._output_suppressed = suppressed
    timeline = NS(playhead_ms=1760, _project_duration_ms=4000, waveform_caches={}, waveform_clip_keys={},
                  set_cache=lambda c: None, refresh_media_graph=lambda: None, set_playhead=lambda t: None)
    host = NS(project=p, timeline=timeline, video=NS(), audio_engine=engine,
              _cancel_waveform_jobs=lambda: None, _reset_av_sync_map=lambda: None,
              _silence_mix_audio_engines=lambda: None, _multitrack_preview_target=lambda t: None,
              _refresh_edit_playback_state=lambda: None, _generate_project_waveforms=lambda: None,
              _sync_multitrack_preview_at=lambda t: events.append((t, engine._output_suppressed)),
              ensure_active_subtitle_renderer=lambda **kw: None)
    StudioMediaAvailability.reload_project_sources(host)
    assert events == ['unload', *(['muted'] if suppressed else []), (1760, suppressed)]
    assert engine._output_suppressed is suppressed


@pytest.mark.parametrize('mode', ['unchanged', 'unannounced', 'no_prior', 'slow', 'cancelled', 'no_tool'])
def test_first_reader_binds_the_project_take_even_if_the_device_notification_has_not_arrived(
        tmp_path, monkeypatch, mode):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    path = tmp_path/'short.mov'
    path.write_bytes(b'x'*48)
    doc = project(path)
    path = str(path)
    old = dict(row(path), file_revision='first')
    replacement = dict(row(path, 3000), file_revision='second')
    disk = old if mode == 'unchanged' else replacement
    raw = dict(path=path, status='available', signature=disk['signature'], file_revision=disk['file_revision'])
    before = doc.media_pool[0].fingerprint
    calls = []
    cancelled = [False]
    clock = [1.]
    ui = threading.get_ident()

    def probe(paths, *, cancel_check, timeout, decode=False):
        assert threading.get_ident() != ui and list(paths) == [path]
        calls.append(decode)
        if not decode:
            return {path: raw}
        if mode in ('slow', 'cancelled'):
            if mode == 'slow':
                clock[0] += 10.
            else:
                cancelled[0] = True
            assert cancel_check()
            raise InterruptedError
        if mode == 'no_tool':
            return {path: dict(raw, status='probe_unavailable', verified_available=True)}
        return {path: disk}

    monkeypatch.setattr(health, 'probe_sources', probe)
    monkeypatch.setattr(health, 'time', NS(monotonic=lambda: clock[0]))
    monkeypatch.setattr(health, 'recent_results', lambda *a, **kw: {} if mode == 'no_prior' else {path: old})
    with ThreadPoolExecutor(max_workers=1) as reader:
        rows = reader.submit(health.stat_sources_in_reader, [path], bindings=doc.media_pool,
                             cancel_check=lambda: cancelled[0]).result(timeout=3)
    assert raw['status'] == 'available' and 'identity' not in raw
    assert calls == ([False] if mode == 'unchanged' else [False, True])
    if mode == 'cancelled':
        assert not rows
        return
    health.apply_availability(doc, rows)
    state = doc._media_availability[path]
    assert doc.media_pool[0].fingerprint == before
    assert health.media_available(doc, path) == (mode == 'unchanged')
    if mode == 'unchanged':
        assert state['identity'] == old['identity']
    elif mode in ('slow', 'no_tool'):
        assert doc.media_pool[0].offline and health.probe_due(state)
        with pytest.raises(ValueError, match='重新链接'):
            health.require_available({path: state})
    else:
        assert state['status'] == 'identity_changed'


def test_first_reader_shares_one_verification_window_across_the_whole_project(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    paths = [str(tmp_path/f'media-{i}.mov') for i in range(90)]
    bindings = [NS(canonical_source=p, fingerprint=row(p)['identity']['fingerprint']) for p in paths]
    requests = []
    clock = [0.]

    def probe(sources, *, cancel_check, timeout, decode=False):
        if not decode:
            return {p: dict(path=p, status='available', reason='') for p in sources}
        requests.append(sources[0])
        clock[0] += health._OPEN_IDENTITY_WINDOW
        return {sources[0]: row(sources[0])}

    monkeypatch.setattr(health, 'time', NS(monotonic=lambda: clock[0]))
    monkeypatch.setattr(health, 'probe_sources', probe)
    with ThreadPoolExecutor(max_workers=1) as reader:
        result = reader.submit(health.stat_sources_in_reader, paths, bindings=bindings).result(timeout=3)
    assert requests == paths[:1]
    assert result[paths[0]]['identity']['fingerprint'] == bindings[0].fingerprint
    assert all(not health.availability_identity(result[p])[0] and health.probe_due(result[p]) for p in paths[1:])
    assert len(result) == len(paths)
