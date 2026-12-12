"""A Studio page on a short lossless film, for tests of layers, parents and looks."""
from contextlib import contextmanager

from PySide6.QtWidgets import QApplication

from .layer_parity import FPS, SIZE, pattern, write_movie


def letterboxed(index=0):
    """The test picture with black bars above and below (27 of 270 lines each)."""
    picture = pattern(index).copy()
    picture[:27] = picture[-27:] = 0
    return picture


@contextmanager
def studio(tmp_path, monkeypatch, *, picture=pattern, cues=(), seconds=8):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_project_controller import save_project
    QApplication.instance() or QApplication([])
    movie = write_movie(tmp_path/'film.mkv', picture=picture)
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 1000, 'layers', width=SIZE[0], height=SIZE[1]),
                              cues=list(cues) or [StudioCue('cue', 0, 900, '图层测试')])
    project.render_settings.update(play_res_x=SIZE[0]*4, play_res_y=SIZE[1]*4)
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=SIZE[0], height=SIZE[1], fps=FPS)
    path = save_project(project, tmp_path/'layers.2byteproj')
    with opened(path, monkeypatch, seconds=seconds) as page:
        yield page


@contextmanager
def opened(path, monkeypatch, *, seconds=8):
    """A Studio page on a saved project (as when the user opens it again)."""
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_video_canvas import MpvCanvas
    from .test_w2e_object_mask_and_tracking import await_gui
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(MpvCanvas, 'load', lambda *_args, **_kwargs: None)
    page = SubtitleStudioPage()
    monkeypatch.setattr(page, '_generate_waveform', lambda *_args, **_kwargs: None)
    try:
        page.resize(1520, 900)
        page.show()
        ready = []
        page.open_project(path, on_ready=lambda: ready.append(True))
        await_gui(lambda: ready and hasattr(page, 'layer_cards'), lambda: page._project_view_state, seconds=seconds)
        page.undo_stack.clear()
        yield page
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def select(page, track, clip):
    page._video_clip_selected(track.id, clip.id)
    QApplication.processEvents()


def add_adjustment(page, at=0):
    """An adjustment layer from the same command the menu uses, selected."""
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec
    before = {clip.id for track in page.project.video_tracks for clip in track.clips}
    page.undo_stack.push(CreateGeneratorCommand(page.project, GeneratorSpec('adjustment', width=SIZE[0], height=SIZE[1],
                                                                            duration_ms=1000), at, ''))
    track, clip = next((track, clip) for track in page.project.video_tracks for clip in track.clips
                       if clip.id not in before)
    select(page, track, clip)
    return track, clip
