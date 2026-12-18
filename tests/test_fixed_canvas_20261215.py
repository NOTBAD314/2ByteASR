"""One canvas for the whole project (2026-12-15, user): hiding or deleting the main film used to turn the
monitor white behind a text layer, and to the shape of whichever clip then lay lowest."""
from types import SimpleNamespace

from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import project_canvas
from twobyteasr.timeline.studio_media_commands import media_graph_command
from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track, set_video_track_state

from .layer_parity import SIZE
from .studio_layers import studio


def hide(page, track_id='V1'):
    page.undo_stack.push(media_graph_command(
        page.project, 'hide', lambda working: set_video_track_state(working, track_id, enabled=False)))
    QApplication.processEvents()


def shape(page):
    overlay = page.position_overlay
    return overlay.video_width, overlay.video_height


def test_the_player_cannot_change_the_canvas(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        assert shape(page) == SIZE
        page.video.video_display_size_changed.emit(1080, 1920)      # a portrait green screen became the lowest clip
        assert shape(page) == SIZE
        assert abs(page.video_overlay_host._video_aspect - SIZE[0]/SIZE[1]) < 1e-6
        assert not project_canvas.player_fills(page)                # so captions are drawn on the canvas, not by the player
        page.video.video_display_size_changed.emit(0, 0)            # no film at all
        assert shape(page) == SIZE
        page.video.video_display_size_changed.emit(SIZE[0]*2, SIZE[1]*2)
        assert shape(page) == SIZE and project_canvas.player_fills(page)


def test_a_text_layer_under_a_hidden_film_is_drawn_and_the_player_holds_nothing(tmp_path, monkeypatch):
    from twobyteasr.studio.text_canvas_editor import new_text
    with studio(tmp_path, monkeypatch) as page:
        film = page.project.video_tracks[0].clips[0].id
        new_text(page)
        text = next(clip for track in page.project.video_tracks for clip in track.clips if clip.id != film)
        hide(page)
        at = int(text.timeline_in_ms) + 100
        target, _ = page._resolve_multitrack_preview(at)
        assert target['clip_id'] == text.id
        assert page.video._clock_only                               # nothing of its empty file reaches the player
        scene = page.video_compositor
        assert scene._base_layer is None
        assert [layer['clip_id'] for layer in scene._layers] == [text.id]
        assert shape(page) == SIZE


def test_the_player_lays_black_behind_transparent_files():
    from twobyteasr.playback.studio_mpv import mpv_startup_arguments
    assert '--background=color' in mpv_startup_arguments('mpv', 1, 'pipe')


def test_a_phone_film_stands_as_it_is_seen():
    project = SubtitleProject(media=StudioMedia('phone.mp4', duration_ms=1000, width=1920, height=1080))
    project.validate()
    assert project_canvas.canvas_size(project) == (1920, 1080)
    project.media_pool[0].video_metadata['rotation'] = -90
    assert project_canvas.canvas_size(project) == (1080, 1920)


def test_an_opening_still_gives_way_to_the_first_film(tmp_path):
    for name in ('photo.png', 'a.mp4', 'b.mp4'):
        (tmp_path / name).write_bytes(b'x')
    project = SubtitleProject(media=StudioMedia(str(tmp_path/'photo.png'), 'photo.png', 3000, 'p', width=300, height=400),
                              cues=[StudioCue('c', 0, 900, 'x')])
    project.validate()
    assert (project.media.width, project.media.height) == (300, 400)
    for name, size, at in (('a.mp4', (1280, 720), 3000), ('b.mp4', (1080, 1920), 0)):
        asset = add_media_asset(project, tmp_path/name, fingerprint=name, duration_ms=5000,
                                video_metadata=dict(has_video=True, width=size[0], height=size[1]))
        track = create_video_track(project)
        add_video_clip(project, track.id, asset.asset_id, timeline_in_ms=at)
        project.validate()
        assert (project.media.width, project.media.height) == (1280, 720)     # a second film does not change it again
    project.video_tracks = [track for track in project.video_tracks
                            if not any(next(a for a in project.media_pool if a.asset_id == clip.asset_id).display_name
                                       in ('a.mp4', 'b.mp4') for clip in track.clips)]
    project.validate()
    assert (project.media.width, project.media.height) == (300, 400)


def test_nothing_is_fixed_while_nothing_says():
    page = SimpleNamespace(project=SubtitleProject(media=StudioMedia('')))
    assert project_canvas.canvas_size(page.project) is None
    assert project_canvas.canvas_size(None) is None
    assert project_canvas.player_fills(page)


def test_a_text_layer_keeps_its_name_when_it_becomes_the_lowest(tmp_path, monkeypatch):
    """Its file is named after a hash; the main lane used to show that once the film was deleted."""
    from twobyteasr.studio import timeline_media_lanes
    from twobyteasr.studio.text_canvas_editor import new_text
    from twobyteasr.timeline.studio_track_delete import delete_clips
    seen = []
    painted = timeline_media_lanes.paint_video_track
    monkeypatch.setattr(timeline_media_lanes, 'paint_video_track', lambda *a, **k: (seen.append(k['names']), painted(*a, **k)))
    with studio(tmp_path, monkeypatch) as page:
        film = page.project.video_tracks[0].clips[0]
        new_text(page)
        text = next(clip for track in page.project.video_tracks for clip in track.clips if clip.id != film.id)
        asset = next(a for a in page.project.media_pool if a.asset_id == text.asset_id)
        delete_clips(page, 'V1', [film.id])
        page.timeline.update()
        page.timeline.grab()
        assert seen[-1] == {asset.canonical_source: asset.display_name} and asset.display_name not in asset.canonical_source
