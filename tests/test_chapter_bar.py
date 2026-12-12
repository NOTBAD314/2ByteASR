"""章节进度条: the setting, the shared painter, the preview, the export routes and the card."""
import time
from types import SimpleNamespace

import numpy as np
from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import chapter_progress_bar as bar

app = QApplication.instance() or QApplication([])
CHAPTERS = [dict(id='a', start_ms=0, end_ms=2000, title='开场'), dict(id='b', start_ms=2000, end_ms=4000, title='中段'),
            dict(id='c', start_ms=4000, end_ms=6000, title='结尾')]


def setting(**changes):
    return bar.normalized(dict(dict(enabled=True, chapters=CHAPTERS, plate='none', shadow=False, playhead='none',
                                    title_mode='none', played='#ff0000', track='#0000ff', track_opacity=100,
                                    current='#00ff00', height=40, gap=0, radius=0, margin=0, edge=100), **changes))


def frame(width=320, height=180, colour='#000000'):
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor(colour))
    return image


def array(image):
    image = image.convertToFormat(QImage.Format.Format_RGB888)
    return np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width() * 3] \
        .reshape(image.height(), image.width(), 3).astype(int)


def test_an_old_project_and_anything_odd_mean_no_bar():
    assert not bar.shows(bar.of_project(SimpleNamespace(studio_state={})))
    assert not bar.shows(bar.normalized({'enabled': True}))                         # no chapters, nothing to draw
    odd = bar.normalized({'enabled': 'yes', 'height': 'tall', 'position': 'left', 'played': 'not a colour',
                          'chapters': [{'start_ms': 5000, 'end_ms': 3000}, 'x', {'start_ms': 'a'},
                                       {'start_ms': 1000, 'end_ms': 3000, 'title': 'B', 'color': '#123456'},
                                       {'start_ms': 0, 'end_ms': 2000, 'title': 'A', 'color': 'nope'}]})
    assert odd['height'] == bar.DEFAULT['height'] and odd['position'] == 'bottom' and odd['played'] == bar.DEFAULT['played']
    # Sorted; the overlap is cut off the later chapter; a bad colour is dropped, a good one kept.
    assert [(c['title'], c['start_ms'], c['end_ms']) for c in odd['chapters']] == [('A', 0, 2000), ('B', 2000, 3000)]
    assert 'color' not in odd['chapters'][0] and odd['chapters'][1]['color'] == '#123456'
    assert bar.normalized(odd) == odd                                                # stable once cleaned


def test_chapters_come_from_markers_or_from_the_main_track_cuts():
    markers = [SimpleNamespace(time_ms=3000, label='第二段'), SimpleNamespace(time_ms=1000, label='标记'),
               SimpleNamespace(time_ms=9000, label='太晚')]
    rows = bar.from_markers(markers, 6000)
    assert [(r['start_ms'], r['end_ms'], r['title']) for r in rows] == [
        (0, 1000, '开场'), (1000, 3000, '第 2 章'), (3000, 6000, '第二段')]
    assert bar.from_markers([], 6000) == []
    rows = bar.from_cuts([0, 1500, 1500, 4200, 6000], 6000)
    assert [(r['start_ms'], r['end_ms']) for r in rows] == [(0, 1500), (1500, 4200), (4200, 6000)]
    clip = lambda a, b, on=True: SimpleNamespace(enabled=on, timeline_in_ms=a, timeline_out_ms=b)
    project = SimpleNamespace(video_tracks=[
        SimpleNamespace(id='v2', enabled=True, z_index=1, clips=[clip(500, 900)]),
        SimpleNamespace(id='v1', enabled=True, z_index=0, clips=[clip(0, 2000), clip(2000, 5000), clip(5000, 5500, False)])])
    assert bar.main_track_cuts(project) == [0, 2000, 5000]


def test_the_bar_fills_up_to_the_playhead_and_highlights_the_chapter_playing():
    picture = frame()
    bar.paint_on(picture, setting(), 3000)                   # halfway through the film, in the middle chapter
    pixels = array(picture)
    row = 180 - round(100 / 6) - 2                          # 100 px from the bottom edge at 1080 lines, 40 px tall
    assert tuple(pixels[row, 40]) == (255, 0, 0)             # first chapter: all played
    assert tuple(pixels[row, 140]) == (255, 0, 0)            # the middle chapter up to the playhead
    assert tuple(pixels[row, 200]) == (0, 255, 0)            # the rest of the chapter playing: highlighted
    assert tuple(pixels[row, 300]) == (0, 0, 255)            # the last chapter: not played yet
    assert tuple(pixels[20, 160]) == (0, 0, 0)               # nothing elsewhere
    later = frame()
    bar.paint_on(later, setting(), 5000)
    assert tuple(array(later)[row, 200]) == (255, 0, 0) and tuple(array(later)[row, 300]) == (0, 255, 0)
    again = frame()
    bar.paint_on(again, setting(), 3000)
    assert np.array_equal(array(again), pixels)              # the same time is the same picture


def test_every_look_and_playhead_draws_and_stays_inside_its_bounds():
    looks = [dict(plate=plate, shadow=True, position=position, title_mode=mode, playhead=head, played_end=end)
             for plate, position, mode, head, end in (
                 ('tint', 'bottom', 'above', 'dot', ''), ('glass', 'top', 'current', 'line', '#7ef9ff'),
                 ('none', 'custom', 'inside', 'capsule', ''), ('tint', 'bottom', 'none', 'triangle', '#ffd166'))]
    for look in looks:
        current = setting(**look)
        picture = frame(1920, 1080, '#336699')
        bar.paint_on(picture, current, 2500)
        changed = np.any(array(picture) != array(frame(1920, 1080, '#336699')), axis=2)
        ys, xs = np.nonzero(changed)
        assert len(xs), look
        box = bar.Layout(current, 1920, 1080).bounds()
        assert box.left() - 1 <= xs.min() and xs.max() <= box.right() + 1, look
        assert box.top() - 1 <= ys.min() and ys.max() <= box.bottom() + 1, look


def test_an_animated_playhead_picture_follows_project_time(tmp_path):
    from PIL import Image
    path = tmp_path / 'head.gif'
    first, second = Image.new('RGB', (20, 20), (255, 0, 0)), Image.new('RGB', (20, 20), (0, 0, 255))
    first.save(path, save_all=True, append_images=[second], duration=[100, 300], loop=0)
    frames, loop = bar.playhead_frames(path)
    assert [start for start, _ in frames] == [0, 100] and loop == 400
    colour = lambda ms: bar.playhead_picture(path, ms).pixelColor(10, 10).name()
    assert [colour(ms) for ms in (0, 99, 100, 399, 400, 450)] == ['#ff0000', '#ff0000', '#0000ff', '#0000ff',
                                                                   '#ff0000', '#ff0000']
    current = setting(playhead='image', playhead_image=str(path), playhead_size=60)
    at = lambda ms: (bar.paint_on(picture := frame(320, 180, '#000000'), current, ms), picture)[1]
    x, y = round(bar.Layout(current, 320, 180).x_at(1050)), round(bar.Layout(current, 320, 180).middle)
    assert at(1050).pixelColor(x, y).name() == '#0000ff'             # 1050 % 400 = 250: the second frame
    x = round(bar.Layout(current, 320, 180).x_at(1210))
    assert at(1210).pixelColor(x, y).name() == '#ff0000'             # 1210 % 400 = 10: the first frame
    assert bar.playhead_frames(tmp_path / 'missing.png') == ([], 0)


def test_export_routes_paint_it_and_only_leave_the_fast_routes_when_it_shows():
    from twobyteasr.exports.effect_stream import _with_chapter_bar
    from twobyteasr.exports.export_filtergraph import direct_video_layout
    from twobyteasr.exports.export_media import identity_video_graph
    from twobyteasr.exports.video_export import _chapter_bar
    plain = dict(audio_mix=[], clip_transitions=[], media_pool=[], video_tracks=[])
    assert _chapter_bar(SimpleNamespace(studio_state={})) == {}
    assert _chapter_bar(SimpleNamespace(studio_state={'chapter_bar': {'enabled': False, 'chapters': CHAPTERS}})) == {}
    entry = _chapter_bar(SimpleNamespace(studio_state={'chapter_bar': {'enabled': True, 'chapters': CHAPTERS}}))
    graph = dict(plain, **entry)
    assert direct_video_layout(plain) is not None and direct_video_layout(graph) is None
    assert bar.for_graph(graph)['chapters'] == bar.clean_chapters(CHAPTERS) and bar.for_graph(plain) is None
    assert not identity_video_graph(graph, 'source.mp4')
    seen = []
    clean, spans, shield = _with_chapter_bar(graph, 90, lambda bare: seen.append(bare) or (dict(bare), [(10, 20)], False))
    assert 'chapter_bar' not in seen[0] and spans == [(0, 90)] and clean['video_tracks'] == []
    assert _with_chapter_bar(plain, 90, lambda bare: (bare, [(10, 20)], False))[1] == [(10, 20)]


def test_the_paused_preview_and_the_playing_worker_paint_the_same_bar():
    from twobyteasr.playback.video_composition_worker import VideoCompositionWorker
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    current = setting()
    expected = frame(160, 90, '#ffffff')
    bar.paint_on(expected, current, 3000)
    scene = VideoCompositionScene()
    scene.resize(160, 90)
    full = dict(clip_id='a', track_id='v1', source_w=160, source_h=90, source_ms=3000, transform={}, effects={})
    scene.set_chapter_bar({'enabled': True, 'chapters': []})
    assert scene._chapter_bar is None                                    # nothing to draw keeps the fast paths
    scene.set_chapter_bar(current)
    assert scene._raster_plan([full], full)[0]                           # the base joins the raster
    scene._layers = [full]
    scene._players = {'a': SimpleNamespace(image=frame(160, 90, '#ffffff'), pts_ms=3000, generation=0, frame_age_ms=0.,
                                           frame_end_ms=3040, _image_generation=0)}
    scene._composes_base, scene._paused, scene._project_ms = True, True, 3000
    scene._render_composition()
    paused = scene._native_frames[0]
    assert np.abs(array(paused) - array(expected)).max() <= 2
    scene._players.clear()
    scene.deleteLater()

    published = []
    worker = VideoCompositionWorker(lambda image, rect, context: published.append(image.copy()))
    try:
        layer = dict(full, path='clip.mp4', generation=1, decode_epoch=None)
        worker.configure(dict(size=(160, 90), base=True, project_ms=3000, publication_epoch=1, display_rect=(0, 0, 160, 90),
                              background=None, chapter_bar=current, layers=[layer]))
        pixels = frame(160, 90, '#ffffff').convertToFormat(QImage.Format.Format_ARGB32)
        worker.receive('a', SimpleNamespace(
            generation=1, path='clip.mp4', epoch=0, pts_ms=3000, requested_ms=3000, width=160, height=90,
            pixels=bytes(pixels.constBits()), codec_decoded_at=0., decoded_at=0., received_at=0., published_at=0.,
            write_started_at=0., costs=None))
        deadline = time.monotonic() + 5
        while not published and time.monotonic() < deadline:
            time.sleep(.01)
        assert published, 'the worker published nothing'
        assert np.abs(array(published[-1]) - array(expected)).max() <= 2
    finally:
        worker.close()


def test_the_card_and_window_save_each_change_as_one_undo_step():
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    from twobyteasr.studio.chapter_bar_ui import build_chapter_bar_card, format_ms, parse_ms
    from twobyteasr.studio.chapter_wizard_place import ChapterRows

    assert [parse_ms(text) for text in ('1:05', '1:05.25', '0:01:05', '65.5', '1：05', 'abc', '')] == [
        65000, 65250, 65000, 65500, 65000, None, None]
    assert [format_ms(ms) for ms in (0, 65250, 3_725_000)] == ['0:00', '1:05.25', '1:02:05']
    page = QWidget()
    page.project = SubtitleProject(media=StudioMedia(path='', duration_ms=6000, width=1920, height=1080),
                                   styles=[SubtitleStyle('default', 'Default')], cues=[StudioCue('c0', 0, 1000, '字幕')])
    page.undo_stack = QUndoStack(page)
    page.timeline = SimpleNamespace(playhead_ms=2500)
    synced = []
    page._sync_video_compositor = synced.append
    layout = QVBoxLayout(page)
    build_chapter_bar_card(page, layout)
    page.show()
    control = page.chapter_bar
    control.duration_ms = lambda: 6000
    assert 'chapter_bar' not in page.project.studio_state and not page.chapter_bar_switch.isChecked()

    page.chapter_bar_switch.click()                     # on: one chapter over the whole film to start with
    state = page.project.studio_state['chapter_bar']
    assert state['enabled'] and [(c['start_ms'], c['end_ms']) for c in state['chapters']] == [(0, 6000)]
    assert page.undo_stack.count() == 1 and synced

    panel = ChapterRows(page, control)                  # the 章节向导's step ③ 「逐章看一遍」
    rows = [dict(id='a', start_ms=0, end_ms=2500, title=''), dict(id='b', start_ms=2500, end_ms=6000, title='')]
    control.set_chapters(rows, '分章')                   # (the 章节向导's step ① splits the film)
    panel.refresh()
    assert len(panel.rows) == 2 and panel.start(1).text() == '0:02.5'

    rows = [dict(row, end_ms=3000) if row['id'] == 'a' else dict(row, start_ms=3000) for row in rows]
    control.preview(dict(control.current(), chapters=rows))    # something dragged: the preview follows first
    assert control.current()['chapters'][0]['end_ms'] == 3000
    assert page.project.studio_state['chapter_bar']['chapters'][0]['end_ms'] == 2500
    control.set_chapters(rows, '拖动章节边界')
    assert page.project.studio_state['chapter_bar']['chapters'][0]['end_ms'] == 3000 and page.undo_stack.count() == 3

    panel.refresh()
    for field, text in ((panel.title(0), '第一章'), (panel.start(1), '0:04')):   # titles and times are typed in the rows
        field.setText(text)
        field.editingFinished.emit()
    chapters = page.project.studio_state['chapter_bar']['chapters']
    assert chapters[0]['title'] == '第一章' and chapters[0]['end_ms'] == chapters[1]['start_ms'] == 4000
    panel.refresh()
    assert panel.end(0).text() == '0:04'

    control.update('播放头', playhead='capsule')
    assert page.project.studio_state['chapter_bar']['playhead'] == 'capsule'
    count = page.undo_stack.count()
    page.undo_stack.undo()
    assert page.project.studio_state['chapter_bar']['playhead'] == 'dot'
    while page.undo_stack.canUndo():
        page.undo_stack.undo()
    assert 'chapter_bar' not in page.project.studio_state and not page.chapter_bar_switch.isChecked()
    page.undo_stack.redo()
    assert page.chapter_bar_switch.isChecked() and count >= 6
    panel.deleteLater()
    page.deleteLater()


def _exported_frame(tmp_path, effects):
    """The first frame (at 1.0 s) of a short export of a grey film with the bar on, and the bar setting."""
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject
    from twobyteasr.rendering.ass_compiler import compile_ass
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.system.processes import run_hidden_subprocess
    ffmpeg = ffmpeg_tool()
    source = tmp_path / 'grey.mkv'
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=0x808080:s=320x180:r=10:d=2',
                           '-c:v', 'ffv1', str(source)], purpose='chapter bar fixture', check=True, timeout=20)
    project = SubtitleProject(media=StudioMedia(path=str(source), duration_ms=2000, width=320, height=180))
    project.validate()
    if effects:
        project.video_tracks[0].clips[0].effects = dict(project.video_tracks[0].clips[0].effects, **effects)
    chapters = [dict(id='a', start_ms=0, end_ms=700, title='一'), dict(id='b', start_ms=700, end_ms=1400, title='二'),
                dict(id='c', start_ms=1400, end_ms=2000, title='三')]
    current = setting(chapters=chapters, title_mode='above', playhead='dot', plate='tint', shadow=True)
    project.studio_state['chapter_bar'] = current
    ass = tmp_path / 'empty.ass'
    ass.write_text(compile_ass(project), encoding='utf-8-sig')
    output = tmp_path / 'out.mkv'
    job = RenderJob(str(source), str(ass), str(output),
                    RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=10,
                                   quality=0, pixel_format='yuv444p'),
                    start_seconds=1.0, duration_seconds=.5, video_graph=capture_video_graph(project))
    assert job.video_graph.get('chapter_bar'), 'the bar must travel with the export graph'
    run_render_job(ffmpeg, job)
    png = tmp_path / 'first.png'
    run_hidden_subprocess([str(ffmpeg), '-v', 'error', '-y', '-i', str(output), '-frames:v', '1', str(png)],
                          purpose='chapter bar pixels', check=True, timeout=20)
    return QImage(str(png)), bar.normalized(current)


def test_the_exported_film_carries_the_same_bar_as_the_preview(tmp_path):
    exported, current = _exported_frame(tmp_path, {})
    expected = frame(320, 180, '#808080')
    bar.paint_on(expected, current, 1000)
    difference = np.abs(array(exported) - array(expected))
    assert np.percentile(difference, 99.9) <= 4 and difference.max() <= 16      # lossless YUV 4:4:4 rounding only


def test_an_effect_export_paints_the_bar_on_every_frame_too(tmp_path):
    exported, current = _exported_frame(tmp_path, {'fxStack': [dict(id='vignette', enabled=True, params={})]})
    layout = bar.Layout(current, 320, 180)
    row = round(layout.middle)
    pixels = array(exported)
    for ms, colour in ((500, (255, 0, 0)), (850, (255, 0, 0)), (1200, (0, 255, 0)), (1700, (0, 0, 255))):
        assert np.abs(pixels[row, round(layout.x_at(ms))] - colour).max() <= 6, ms


def test_a_card_built_before_the_project_opened_shows_the_project_bar():
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QVBoxLayout, QWidget
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, SubtitleStyle
    from twobyteasr.studio.chapter_bar_ui import build_chapter_bar_card
    page = QWidget()
    page.project = None
    page.undo_stack = QUndoStack(page)
    page.timeline = SimpleNamespace(playhead_ms=0)
    page._sync_video_compositor = lambda ms: None
    build_chapter_bar_card(page, QVBoxLayout(page))
    assert not page.chapter_bar_switch.isChecked()
    page.project = SubtitleProject(media=StudioMedia(path='', duration_ms=6000, width=1920, height=1080),
                                   styles=[SubtitleStyle('default', 'Default')], cues=[StudioCue('c0', 0, 1000, '字幕')])
    page.project.studio_state['chapter_bar'] = {'enabled': True, 'chapters': CHAPTERS}
    page.show()                                          # the 视频 page comes into view
    assert page.chapter_bar_switch.isChecked() and '3' in page.chapter_bar_card.summary.text()
    page.deleteLater()
