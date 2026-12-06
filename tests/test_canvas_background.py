"""2026-12-04 (user): a clip that does not fill the canvas showed black beside it.

The project carries one 「画布背景」 setting (black / blur / colours / image). These cover what an
old project means (black), the one painter the preview and the export share, that the export
keeps its fast routes only for black, and that a change is one undo step.
"""
import os
import time
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import canvas_background as background

app = QApplication.instance() or QApplication([])


def solid(width, height, colour, fmt=QImage.Format.Format_ARGB32):
    image = QImage(width, height, fmt)
    image.fill(QColor(colour))
    return image


def canvas(width=160, height=90):
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.black)
    return image


def small_layer(scale=.5):
    return dict(clip_id='a', track_id='v1', transform=dict(scale_x=scale, scale_y=scale), effects={})


def test_an_old_project_and_anything_odd_mean_the_plain_black_canvas():
    assert background.of_project(SimpleNamespace(studio_state={}))['mode'] == 'black'
    assert background.of_project(SimpleNamespace())['mode'] == 'black'
    for odd in (None, 'blur', 7, {'mode': 'rainbow'}, {'mode': None, 'blur': 'x', 'colors': ['nope', 3]}):
        setting = background.normalized(odd)
        assert setting['mode'] == 'black' and not background.shows(setting)
        assert setting['blur'] == 60 and setting['dim'] == 38 and len(setting['colors']) == 3
    kept = background.normalized({'mode': 'color', 'blur': 250, 'dim': -4, 'colors': ['#112233', 'bad', '#445566']})
    assert kept == dict(mode='color', blur=100, dim=0, colors=['#112233', '#445566'], image='')
    assert background.shows(kept)


def test_each_mode_fills_the_whole_canvas_with_what_it_says(tmp_path):
    def painted(setting, picture=None):
        target = canvas()
        with QPainter(target) as painter:
            background.paint(painter, 160, 90, setting, picture)
        return target

    black = painted({'mode': 'black'}, solid(64, 36, '#ff0000'))
    assert black.pixelColor(3, 3) == QColor('#000000') and black.pixelColor(80, 45) == QColor('#000000')

    colours = painted({'mode': 'color', 'colors': ['#ff0000', '#00ff00', '#0000ff']})
    first, last = colours.pixelColor(2, 2), colours.pixelColor(157, 87)
    assert first.red() > 200 and first.blue() < 40 and last.blue() > 200 and last.red() < 40

    blurred = painted({'mode': 'blur', 'blur': 60, 'dim': 0}, solid(64, 36, '#c02020'))
    dimmed = painted({'mode': 'blur', 'blur': 60, 'dim': 100}, solid(64, 36, '#c02020'))
    for x, y in ((0, 0), (159, 89), (80, 45)):                       # the picture's own colour, edge to edge
        assert abs(blurred.pixelColor(x, y).red() - 0xc0) <= 4 and blurred.pixelColor(x, y).green() < 0x30
        assert dimmed.pixelColor(x, y).red() < blurred.pixelColor(x, y).red() * .3
    assert painted({'mode': 'blur'}).pixelColor(80, 45) == QColor('#000000')      # no picture yet: black, not garbage

    file = tmp_path / 'wall.png'
    solid(40, 40, '#2040c0').save(str(file))
    image = painted({'mode': 'image', 'image': str(file), 'dim': 0})
    assert image.pixelColor(1, 1) == QColor('#2040c0') and image.pixelColor(158, 88) == QColor('#2040c0')
    assert painted({'mode': 'image', 'image': str(tmp_path / 'gone.png')}).pixelColor(5, 5) == QColor('#000000')


def test_the_colours_taken_from_a_picture_follow_it_top_to_bottom():
    picture = QImage(40, 30, QImage.Format.Format_RGB32)
    picture.fill(QColor('#2060ff'))
    with QPainter(picture) as painter:
        painter.fillRect(0, 20, 40, 10, QColor('#ff4020'))
    top, _, bottom = (QColor(value) for value in background.colors_from(picture))
    assert top.blue() > top.red() and bottom.red() > bottom.blue()
    assert background.colors_from(QImage()) == background.DEFAULT['colors']


def test_export_lays_it_once_under_the_lowest_layer_and_only_leaves_the_fast_routes_when_it_shows():
    from twobyteasr.exports.export_filtergraph import direct_video_layout
    from twobyteasr.exports.video_export import _canvas_background, paint_layer
    plain = dict(audio_mix=[], clip_transitions=[], media_pool=[], video_tracks=[])
    assert direct_video_layout(plain) is not None and background.for_graph(plain) is None
    assert _canvas_background(SimpleNamespace(studio_state={})) == {}                  # the graph is as before
    assert _canvas_background(SimpleNamespace(studio_state={'canvas_background': {'mode': 'black', 'blur': 9}})) == {}
    entry = _canvas_background(SimpleNamespace(studio_state={'canvas_background': {'mode': 'color', 'colors': ['#204080']}}))
    graph = dict(plain, **entry)
    assert entry['canvas_background']['mode'] == 'color' and direct_video_layout(graph) is None
    backdrop = background.for_graph(graph)
    target = canvas()
    under = backdrop.frame()
    with QPainter(target) as painter:
        paint_layer(painter, 160, 90, solid(160, 90, '#ff0000'), small_layer(), under=under)
        # An adjustment layer's 2 px stand-in or a second layer never repaints the background.
        paint_layer(painter, 160, 90, solid(160, 90, '#00ff00'), small_layer(.2), under=under)
    assert target.pixelColor(4, 4) == QColor('#204080')              # open canvas: the background
    assert target.pixelColor(50, 30) == QColor('#ff0000')            # the lower layer is still there
    assert target.pixelColor(80, 45) == QColor('#00ff00')
    stand_in = backdrop.frame()
    stand_in.lay(None, 160, 90, solid(2, 2, '#ffffff'))
    assert not stand_in.laid


def test_the_paused_preview_paints_the_same_background_and_only_when_the_canvas_is_left_open():
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    scene = VideoCompositionScene()
    scene.resize(160, 90)
    full = dict(clip_id='a', track_id='v1', source_w=1920, source_h=1080, transform={}, effects={})
    assert not scene._open_canvas(full)
    assert scene._open_canvas(dict(full, source_w=1080, source_h=1920))             # a vertical clip
    assert scene._open_canvas(dict(full, transform=dict(scale_x=.8, scale_y=.8)))
    assert scene._open_canvas(dict(full, transform=dict(rotation=10)))
    assert scene._open_canvas(dict(full, effects=dict(chromaKey=dict(enabled=True))))
    scene.set_canvas_background({'mode': 'black'})
    assert scene._canvas_background is None                                          # black keeps every fast path
    scene.set_canvas_background({'mode': 'color', 'colors': ['#204080']})
    layer = dict(full, transform=dict(scale_x=.5, scale_y=.5))
    scene._layers = [layer]
    scene._players = {'a': SimpleNamespace(image=solid(160, 90, '#ff0000'), pts_ms=0, generation=0, frame_age_ms=0.,
                                           frame_end_ms=40, _image_generation=0)}
    scene._composes_base, scene._backdrop, scene._paused = True, scene._canvas_background, True
    scene._render_composition()
    frame = scene._native_frames[0]
    assert frame.pixelColor(4, 4) == QColor('#204080') and frame.pixelColor(80, 45) == QColor('#ff0000')
    scene._players.clear()
    scene.deleteLater()


def test_the_playing_preview_worker_paints_it_too():
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    published = []
    worker = VideoCompositionWorker(lambda image, rect, context: published.append((image.copy(), rect)))
    try:
        layer = dict(clip_id='a', track_id='v1', path='clip.mp4', generation=1, decode_epoch=None, source_w=160,
                     source_h=90, transform=dict(scale_x=.5, scale_y=.5), effects={})
        worker.configure(dict(size=(160, 90), base=True, project_ms=0, publication_epoch=1, display_rect=(0, 0, 160, 90),
                              background=background.normalized({'mode': 'color', 'colors': ['#204080']}), layers=[layer]))
        pixels = solid(160, 90, '#ff0000')
        worker.receive('a', SimpleNamespace(
            generation=1, path='clip.mp4', epoch=0, pts_ms=0, requested_ms=0, width=160, height=90,
            pixels=bytes(pixels.constBits()), codec_decoded_at=0., decoded_at=0., received_at=0., published_at=0.,
            write_started_at=0., costs=None))
        deadline = time.monotonic() + 5
        while not published and time.monotonic() < deadline:
            time.sleep(.01)
        assert published, 'the worker published nothing'
        image, rect = published[-1]
        assert (image.width(), image.height()) == (160, 90)                          # the whole canvas, not just the clip
        assert image.pixelColor(4, 4) == QColor('#204080') and image.pixelColor(80, 45) == QColor('#ff0000')
    finally:
        worker.close()


def test_a_change_in_the_card_is_saved_in_the_project_and_is_one_undo_step():
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    from twobyteasr.design.soft_widgets import FoldCard, SegmentedControl
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    from twobyteasr.studio.canvas_background_ui import build_canvas_background_card
    from twobyteasr.studio.video_inspector_widgets import SliderValueRow

    def field_row(title, *widgets):
        from PySide6.QtWidgets import QHBoxLayout, QLabel
        row = QHBoxLayout()
        row.addWidget(QLabel(title))
        for widget, stretch in widgets:
            row.addWidget(widget, stretch)
        return row

    page = QWidget()
    page.project = SubtitleProject(media=StudioMedia(path='', duration_ms=10_000, width=1920, height=1080),
                                   styles=[SubtitleStyle('default', 'Default')],
                                   cues=[StudioCue('c0', 0, 1000, '字幕')])
    page.undo_stack = QUndoStack(page)
    layout = QVBoxLayout(page)
    build_canvas_background_card(page, layout, FoldCard, SegmentedControl, SliderValueRow, field_row)
    page.show()
    control = page.canvas_background
    assert control.current()['mode'] == 'black' and 'canvas_background' not in page.project.studio_state
    assert control.blur_row.isHidden() and control.color_row.isHidden() and control.image_row.isHidden()

    control.mode.setCurrentIndex(control.mode.findData('blur'))
    control.mode.activated.emit(control.mode.currentIndex())
    assert page.project.studio_state['canvas_background']['mode'] == 'blur'
    assert not control.blur_row.isHidden() and not control.dim_row.isHidden() and control.color_row.isHidden()

    control.blur.setValue(85)                       # dragging: the preview follows, the project does not yet
    assert control.current()['blur'] == 85 and page.project.studio_state['canvas_background']['blur'] == 60
    control.commit()
    assert page.project.studio_state['canvas_background']['blur'] == 85 and page.undo_stack.count() == 2
    control.commit()
    assert page.undo_stack.count() == 2             # nothing changed: no empty undo step

    page.undo_stack.undo()
    assert page.project.studio_state['canvas_background']['blur'] == 60 and control.blur.value() == 60
    page.undo_stack.undo()
    assert 'canvas_background' not in page.project.studio_state and control.mode.currentData() == 'black'
    page.undo_stack.redo()
    assert control.mode.currentData() == 'blur' and not control.blur_row.isHidden()
    page.deleteLater()
