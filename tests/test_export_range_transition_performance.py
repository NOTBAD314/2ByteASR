"""Read-only range selection retains only transitions that can affect video pixels."""
from copy import deepcopy

from twobyteasr.exports.effect_stream import has_video_effects
from twobyteasr.exports.export_filtergraph import direct_video_layout
from twobyteasr.exports.timeline_media import export_range_graph


def _graph():
    # A half-second look is centered on the four-second edit. Persisted bounds
    # are intentionally stale; the live constraints know the real seam.
    clips = [
        dict(id='before', asset_id='a', timeline_in_ms=0, timeline_out_ms=4000,
             source_in_ms=2000, source_out_ms=6000, enabled=True),
        dict(id='after', asset_id='a', timeline_in_ms=4000, timeline_out_ms=8000,
             source_in_ms=8000, source_out_ms=12000, enabled=True),
    ]
    seam = dict(id='s', media='video', track_id='V1', edge='seam',
                left_clip_id='before', right_clip_id='after', duration_ms=500,
                start_ms=0, end_ms=500, look={'id':'impact_glitch'})
    audio = dict(id='fa', media='audio', duration_ms=250)
    return dict(media_pool=[dict(asset_id='a', duration_ms=18000, canonical_source='clip.mp4',
                                video_metadata={'has_video':True})],
                width=1920,height=1080,fps=60,duration_ms=8000,
                video_tracks=[dict(id='V1',enabled=True,clips=clips)],
                audio_mix=[],clip_transitions=[seam,audio])


def test_range_before_or_after_seam_can_use_clean_direct_graph():
    graph = _graph()
    before = deepcopy(graph)
    for start, duration, clip in [(0, 3.75, 'before'), (4.25, 2, 'after')]:
        result = export_range_graph(graph, start, duration)
        assert [row['id'] for row in result['clip_transitions']] == ['fa']
        assert result['_out_of_range_video_transition'] is True
        assert [c['id'] for t in result['video_tracks'] for c in t['clips']] == [clip]
        assert not has_video_effects(result)
        assert direct_video_layout(result)
        assert result['duration_ms'] == graph['duration_ms']
    assert graph == before


def test_fractional_range_intersecting_seam_keeps_both_source_handles():
    graph = _graph()
    for start, duration in [(3.749, .002), (4.249, .002), (3.8, .4)]:
        result = export_range_graph(graph, start, duration)
        assert [row['id'] for row in result['clip_transitions']] == ['s', 'fa']
        assert '_out_of_range_video_transition' not in result
        assert [clip['id'] for track in result['video_tracks'] for clip in track['clips']] == ['before','after']
        assert has_video_effects(result)
        assert direct_video_layout(result) is None

def test_clean_range_does_not_silently_change_the_static_caption_output_clock():
    import pytest
    from twobyteasr.exports.cuda_effect_route import Unsupported
    from twobyteasr.exports.static_caption_cuda import plan
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    graph = export_range_graph(_graph(), 0, 3)
    settings = RenderSettings(container='mp4', encoder='h264_nvenc', width=1920,
                              height=1080, fps=60, pixel_format='yuv420p')
    job = RenderJob('clip.mp4', 'caption.ass', 'out.mp4', settings,
                    duration_seconds=3, direct_video_graph=graph,
                    export_context={'caption_layers': True})
    with pytest.raises(Unsupported) as refused:
        plan(job, 'ffmpeg.exe', {'spans': [(0, 10, 'caption.png')], 'scenes': 1})
    assert refused.value.code == 'range_clock'
