import pytest
from scripts.verify_document_matched import fixture
from twobyteasr.playback import cut_preview, project_edl
from twobyteasr.playback.playback_plan import PlaybackPlan
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.projects import unified_document


@pytest.mark.parametrize('mode',['clean','gap','gain','overlap','muted','changed_stream','transform'])
def test_match_reference_graph(tmp_path,monkeypatch,mode):
    p=SubtitleProject.from_dict(fixture(tmp_path/'media.mp4',180,80))
    for asset in p.media_pool:
        asset.offline=False
    if mode in ('gap','overlap'):
        for lane in (p.video_tracks[0],p.audio_tracks[0]):
            clip=lane.clips[2]
            if mode=='gap':
                clip.timeline_in_ms+=40
                clip.source_in_ms+=40
            else:
                clip.timeline_in_ms-=40
                clip.source_out_ms+=40
    if mode=='gain':
        p.audio_tracks[0].clips[0].gain_db=-2.5
    if mode=='muted':
        p.audio_tracks[0].muted=True
    if mode=='changed_stream':
        p.audio_tracks[0].clips[-1].stream_index=1
    if mode=='transform':
        p.video_tracks[0].clips[40].transform.scale_x=.9
    expected=PlaybackPlan(p,1)
    monkeypatch.setattr(unified_document,'attached',lambda p:True)
    fast=PlaybackPlan(p,1)
    assert bool(fast.linked_preview)==(mode in ('clean','gap'))
    assert project_edl.describe(p,fast)==project_edl.describe(p,expected)
    assert cut_preview.describe_primary_cut_preview(p,fast)==cut_preview.describe_primary_cut_preview(p,expected)
    for t in (0,3999,4000,7999,8000,8039,8040,99999,100000,319999,320000):
        assert fast.audio_at(t,decoder_spans=True)==expected.audio_at(t,decoder_spans=True)
        assert fast.video_at(t)==expected.video_at(t)
        assert fast.next_video_boundary(t)==expected.next_video_boundary(t)
    assert fast.audio_graph==expected.audio_graph
    if fast.linked_preview:
        from twobyteasr.timeline.media_lane_index import LaneIndex, LinkedLaneIndex
        for track in (p.video_tracks[0], p.audio_tracks[0]):
            reference = LaneIndex(track.clips)
            shared = LinkedLaneIndex(track.clips, fast.tracks[0][1])
            for at in (-1, 0, 4000, 7999, 8000, 8020, 8040, 320000, 320001):
                for radius in (0, 3.5, 40, 4001, 1000000):
                    assert list(shared.near(at, radius)) == list(reference.near(at, radius))
                    assert shared.window(at-radius, at+radius) == reference.window(at-radius, at+radius)

