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
    from twobyteasr.media.media_service import GLOBAL_MEDIA_SERVICE
    movie = write_movie(tmp_path/'film.mkv', picture=picture)
    # The film's own fingerprint: with the writer a project whose film is another one does not open.
    mark = GLOBAL_MEDIA_SERVICE.metadata(str(movie)).to_dict()['fingerprint']
    project = SubtitleProject(media=StudioMedia(str(movie), movie.name, 1000, mark, width=SIZE[0], height=SIZE[1]),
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
        still_the_writers(page)
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()


def still_the_writers(page):
    """After whatever a test did the window holds what the native writer holds. Content that was changed past the writer
    looks right until the next save, which is refused, and so is every one after it."""
    from twobyteasr.projects.unified_document import attached
    session = attached(page.project) if getattr(page, 'project', None) is not None else None
    if session is None or session.broken or getattr(page, 'planted', False) or page.undo_stack.recording or page.undo_stack.macro_depth:
        return
    from .writer_desk import Desk, same

    class Look(Desk):
        def __init__(self):
            self.page, self.session, self.rust = page, session, True
    look = Look()
    same(look.writer(), look.meaning(), 'the writer -> the window, at the end of the test')


def planted(page):
    """This test put something into the project itself, past the stack, and does not save it."""
    page.planted = True


def write(page, change):
    """``change(project)`` as if the project had come like that: through the undo stack, whose one step is then
    forgotten. Written past the stack, the native document knows nothing of it and refuses the next edit there.
    For clips, tracks, effects and settings; translations have their own way (``cue_controller.set_translation``)."""
    from twobyteasr.timeline.studio_media_commands import media_graph_command
    page.undo_stack.push(media_graph_command(page.project, '摆好', change))
    page.undo_stack.clear()


def clip_with(project, clip_id):
    return next(clip for track in project.video_tracks for clip in track.clips if clip.id == clip_id)


def save_page(page, target, seconds=30.):
    """Saves the page's project at ``target`` as 「保存」 does for a project without a file, and returns the path.
    With the native writer a page's project has no other way to a file: ``save_project`` refuses it."""
    import os
    from pathlib import Path
    from unittest import mock

    from twobyteasr.projects.studio_project import save_project
    if os.environ.get('TWOBYTE_UNIFIED_STUDIO') != '1':
        return save_project(page.project, target)
    from .test_w2e_object_mask_and_tracking import await_gui
    done = []
    page.project_controller.session.project_path = None
    with mock.patch('PySide6.QtWidgets.QFileDialog.getSaveFileName', lambda *_args: (str(target), '')):
        page.project_controller.save(on_finished=lambda path, error: done.append((path, error)))
    await_gui(lambda: done, lambda: page.save_state.text(), seconds=seconds)
    (path, error), = done
    if error:
        raise error
    return Path(path)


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
