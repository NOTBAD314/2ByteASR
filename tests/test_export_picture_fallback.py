from copy import deepcopy
from io import BytesIO
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .layer_parity import clip, graph_of, write_movie, FPS, SIZE
from .test_layer3d_render import deep


def sample(tmp_path, monkeypatch):
    from twobyteasr.playback import space_composer
    from twobyteasr.exports.video_export import export_tracks
    app = QApplication.instance() or QApplication([])
    movie = write_movie(tmp_path/'film.mkv', frames=4)
    end = round(4000/FPS)
    # Two spatial layers lose perspective in each output frame; still one bad picture.
    items = [clip(name,deep(rotation_y=30),source_out_ms=end,timeline_out_ms=end) for name in ('a','b')]
    graph = graph_of(movie,items,duration_ms=end)
    graph['video_tracks']=export_tracks(deepcopy(graph['video_tracks']), graph['media_pool'])
    monkeypatch.setattr(space_composer, '_engine', lambda *_,**kw: None)
    return movie,graph


def test_failed_3d_nest_cannot_be_published_under_original_digest(tmp_path, monkeypatch):
    from twobyteasr.exports import nested_render
    _,graph = sample(tmp_path,monkeypatch)
    monkeypatch.setattr(nested_render,'renders_root',lambda:tmp_path/'nest')
    path = nested_render.picture_path(graph)
    result = nested_render.render_graph(graph)
    assert not path.exists() and '-fallback-' in result['digest']
    assert Path(result['path']).is_file()


def test_published_effect_feed_counts_each_fallback_frame_once(tmp_path,monkeypatch):
    from twobyteasr.exports.effect_stream import prepared_effect_job
    from twobyteasr.exports.video_export import _STREAMS
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    movie,graph = sample(tmp_path,monkeypatch)
    job=RenderJob(str(movie),'',str(tmp_path/'output.mp4'),RenderSettings(fps=FPS),video_graph=graph,
                  duration_seconds=4/FPS)
    with prepared_effect_job(studio_ffmpeg_path(),job, cancelled=None,progress=None,ranged=graph) as prepared:
        info=prepared.export_context['effect_stream']
        for _ in range(2):              # retrying the same output does not double the warning
            out=BytesIO()
            _STREAMS[info['token']](out)
            assert len(out.getvalue())==info['width']*info['height']*4*4
            assert job.completion_metadata['picture_fallback_frames']==4

def test_actual_mp4_publication_keeps_warning_on_job(tmp_path,monkeypatch):
    from twobyteasr.exports.studio_render import RenderJob,RenderSettings,run_render_job
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    import av
    movie,graph = sample(tmp_path,monkeypatch)
    output = tmp_path/'published.mp4'
    job = RenderJob(str(movie),'',str(output),RenderSettings(fps=FPS,encoder='libx264',audio_codec='none'),
                    duration_seconds=4/FPS,video_graph=graph)
    run_render_job(studio_ffmpeg_path(),job)
    with av.open(str(output)) as film:
        assert sum(1 for _ in film.decode(video=0))==4
    assert job.completion_metadata['picture_fallback_frames']==4

def test_parallel_parts_count_only_their_own_output_pictures(tmp_path,monkeypatch):
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    from twobyteasr.playback import content_layer
    import av
    movie,graph = sample(tmp_path,monkeypatch)
    # Unsupported content leaves its base picture: a real per-frame fallback on a sliceable 2D route.
    for track in graph['video_tracks']:
        for item in track['clips']:
            item['effects'] = {content_layer.KEY: {'kind':'unknown'}}
    job = RenderJob(str(movie),'',str(tmp_path/'split.mp4'),
                    RenderSettings(fps=FPS,encoder='libx264',audio_codec='none'),
                    duration_seconds=4/FPS,video_graph=graph,export_context={'parallel_segments':2})
    run_render_job(studio_ffmpeg_path(),job)
    assert job.completion_metadata['parallel_segments']==2
    assert job.completion_metadata['picture_fallback_frames']==4
    with av.open(job.output_path) as film:
        assert sum(1 for _ in film.decode(video=0))==4
