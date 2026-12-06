"""2026-12-05 (user, after the 视频 page drafts): Premiere-style keyframe keys, a lighter
transform box on the main canvas that scales proportionally, one list for the transform values
and their keyframes, colour edits that apply at once, and features moved to the page they belong to."""
import pytest

from twobyteasr.studio import shortcut_registry as reg
from .test_w2e_object_mask_and_tracking import movie, studio_masks, await_gui, drag  # noqa: F401  (fixtures)


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ------------------------------------------------------------ shortcuts


def test_shift_arrows_step_five_frames_and_the_second_jump_moves_to_ctrl(qapp):
    defaults = reg.platform_defaults('win32')
    assert (defaults['frame_left_5'], defaults['frame_right_5']) == ('Shift+Left', 'Shift+Right')
    assert (defaults['seek_back'], defaults['seek_forward']) == ('Ctrl+Left', 'Ctrl+Right')
    assert (defaults['key_toggle'], defaults['key_all']) == ('Alt+K', 'Ctrl+Alt+K')
    assert (defaults['key_previous'], defaults['key_next']) == ('[', ']')
    assert not reg.blocking_conflicts(defaults)
    assert {'frame_left_5', 'frame_right_5'} <= reg.REPEATABLE_COMMANDS


def test_stored_old_second_jump_follows_once_and_chosen_keys_stay(qapp, tmp_path, monkeypatch):
    # A settings file written before holds every id with its default at the time.
    old = dict(reg.platform_defaults('win32'), seek_back='Shift+Left', seek_forward='Shift+Right')
    for new in ('frame_left_5', 'frame_right_5', 'key_toggle', 'key_all', 'key_previous', 'key_next'):
        old.pop(new)
    values, unbound = reg.load_values(old, 'win32')
    assert (values['seek_back'], values['frame_left_5'], values['frame_right_5']) == ('Ctrl+Left', 'Shift+Left', 'Shift+Right')
    assert not unbound
    values, _ = reg.load_values({'seek_back': 'Alt+B'}, 'win32')
    assert values['seek_back'] == 'Alt+B'
    path = tmp_path / 'settings.json'
    monkeypatch.setattr(reg, 'settings_path', lambda: path)
    reg.save_values(dict(reg.platform_defaults('win32'), seek_back='Shift+Left', frame_left_5=''))
    stored = reg.read_stored()
    assert stored[reg.FIVE_FRAME_MIGRATION] == '1'
    values, _ = reg.load_values(stored, 'win32')
    assert values['seek_back'] == 'Shift+Left' and values['frame_left_5'] == ''


def test_five_frame_step_lands_on_frames_of_the_project_rate(qapp, monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.studio import studio_shortcut_actions as actions
    from twobyteasr.timeline import caption_frame_time
    monkeypatch.setattr(caption_frame_time, 'project_frame_rate', lambda project: 30)
    seeks = []
    page = SimpleNamespace(project=object(), timeline=SimpleNamespace(playhead_ms=1000), _seek=seeks.append)
    actions._step_frames(page, 5)
    actions._step_frames(page, -5)
    assert seeks == [pytest.approx(35 / 30, abs=.001), pytest.approx(25 / 30, abs=.001)]
    from .test_shortcut_page_redesign import _fake_page
    assert {'frame_left_5', 'frame_right_5', 'key_toggle', 'key_all', 'key_previous', 'key_next'} <= set(
        actions.extra_command_callbacks(_fake_page()))


def test_keyframe_keys_key_the_chosen_row_all_rows_and_jump(studio_masks):
    from twobyteasr.studio import video_property_keys as keys
    page, control = studio_masks
    track, clip = control.target[:2]
    page._video_clip_selected(track.id, clip.id)

    def stamps(field):
        clip_now = page._selected_video_clip()[1]
        return [point[0] for point in clip_now.effects.get('video_keyframes', {}).get(field, ())]

    page._seek(.2, cut_jump=True); page.timeline.set_playhead(200)
    assert page._dispatch_shortcut_sequence('Alt+K')  # nothing chosen yet: 位置
    assert stamps('position_x') == [200] and stamps('scale_x') == []
    page._active_key_group = 'rotation'
    page._seek(.5, cut_jump=True); page.timeline.set_playhead(500)
    assert keys.key_active(page) and stamps('rotation') == [500]
    # Ctrl+Alt+K fills in what is missing at this frame, then a second press removes all four.
    undo = page.undo_stack.index()
    assert page._dispatch_shortcut_sequence('Ctrl+Alt+K')
    assert page.undo_stack.index() == undo + 1
    assert [stamps(name) for name in ('position_x', 'scale_y', 'rotation', 'opacity')] == [[200, 500], [500], [500], [500]]
    assert keys.key_all(page)
    assert [stamps(name) for name in ('position_x', 'scale_y', 'rotation', 'opacity')] == [[200], [], [], []]
    # [ / ] walk every transform key.
    assert page._dispatch_shortcut_sequence('[') and page.timeline.playhead_ms == 200
    assert not keys.jump_to_key(page, keys.ALL_KEYS, -1)


# ------------------------------------------------------------ transform box on the main canvas


def _clip(values, canvas=(800, 450), source=(1600, 900)):
    from twobyteasr.playback.video_compositor import layer_geometry
    return layer_geometry(canvas[0], canvas[1], {'transform': values}, *source)


BASE = dict(position_x=.5, position_y=.5, scale_x=.5, scale_y=.5, rotation=0., anchor_x=.5, anchor_y=.5,
            opacity=1., fit_mode='contain')


def test_box_grabs_corners_edges_rotation_and_the_middle(qapp):
    from PySide6.QtCore import QPointF
    from twobyteasr.playback.transform_gizmo import hit_test
    local, matrix = _clip(BASE)          # 400×225 picture centred on 800×450
    at = lambda x, y: hit_test(local, matrix, QPointF(x, y))
    assert (at(200, 112.5).kind, at(200, 112.5).index) == ('corner', 0)
    assert (at(603, 340).kind, at(603, 340).index) == ('corner', 2)
    assert (at(400, 113).kind, at(400, 113).index) == ('edge', 0)
    assert (at(599, 225).kind, at(599, 225).index) == ('edge', 1)
    assert at(400, 225).kind == 'move'   # the middle moves; the anchor cross is only shown
    assert (at(188, 100).kind, at(188, 100).index) == ('rotate', 0)
    assert at(100, 40) is None


def test_corner_drag_is_proportional_shift_frees_it_and_the_link_swaps_them(qapp):
    from PySide6.QtCore import QPointF
    from twobyteasr.playback.transform_gizmo import Hit, drag
    local, matrix = _clip(BASE)
    corner = Hit('corner', 2)
    start, finish = QPointF(600, 337.5), QPointF(700, 350)       # mostly sideways
    run = lambda **kw: drag(BASE, local, matrix, corner, start, finish, (800, 450), **kw)
    even = run()
    assert even['scale_x'] == pytest.approx(even['scale_y']) and even['scale_x'] > .5
    # The opposite corner stays where it was.
    after, turned = _clip(even)
    assert turned.map(after.topLeft()).x() == pytest.approx(200, abs=.01)
    assert turned.map(after.topLeft()).y() == pytest.approx(112.5, abs=.01)
    free = run(shift=True)
    assert free['scale_x'] == pytest.approx(.5 * 500 / 400) and free['scale_y'] == pytest.approx(.5 * 237.5 / 225)
    assert run(linked=False) == free and run(linked=False, shift=True) == even
    # Alt scales about the middle: the centre stays.
    centred = run(alt=True)
    assert (centred['position_x'], centred['position_y']) == (pytest.approx(.5), pytest.approx(.5))
    assert centred['scale_x'] > even['scale_x']


def test_edges_stretch_one_way_and_rotation_snaps_with_shift(qapp):
    from PySide6.QtCore import QPointF
    from twobyteasr.playback.transform_gizmo import Hit, drag
    local, matrix = _clip(BASE)
    right = drag(BASE, local, matrix, Hit('edge', 1), QPointF(600, 225), QPointF(650, 260), (800, 450))
    assert right['scale_x'] == pytest.approx(.5 * 450 / 400) and right['scale_y'] == .5
    after, turned = _clip(right)
    assert turned.map(after.topLeft()).x() == pytest.approx(200, abs=.01)  # the left edge stays
    turn = drag(BASE, local, matrix, Hit('rotate', 2), QPointF(620, 225), QPointF(600, 425), (800, 450))
    assert turn['rotation'] == pytest.approx(45, abs=.6)
    snapped = drag(BASE, local, matrix, Hit('rotate', 2), QPointF(620, 225), QPointF(600, 410), (800, 450), shift=True)
    assert snapped['rotation'] == 45
    # A turned picture still scales about its own opposite corner.
    tilted = dict(BASE, rotation=30.)
    local, matrix = _clip(tilted)
    fixed = matrix.map(local.topLeft())
    grip = matrix.map(local.bottomRight())
    out = drag(tilted, local, matrix, Hit('corner', 2), grip, grip + QPointF(40, 25), (800, 450))
    after, turned = _clip(out)
    moved = turned.map(after.topLeft())
    assert (moved.x(), moved.y()) == (pytest.approx(fixed.x(), abs=.01), pytest.approx(fixed.y(), abs=.01))


def test_canvas_box_drags_proportionally_and_commits_once(qapp, tmp_path):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    from .test_round50_overlay_transform import _base_layer
    scene = VideoCompositionScene()
    scene.resize(800, 450)
    media = tmp_path / 'main.flv'
    media.write_bytes(b'x')
    layer = _base_layer(media)
    layer['transform'] = dict(BASE)
    scene.set_selected_clip('clip-v1')
    scene.set_composition([layer], paused=True, rate=1.0, audio_master_track_id='V1', base_track_id='V1',
                          volume=0.0, project_ms=1_000, mpv_path=str(media))
    scene.grab()
    local, matrix = scene._layer_frames['clip-v1']
    corner = matrix.map(local.bottomRight())
    committed = []
    scene.transform_committed.connect(lambda t, c, v: committed.append(dict(v)))

    def mouse(kind, point, buttons=Qt.MouseButton.LeftButton):
        return QMouseEvent(kind, QPointF(point), Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier)
    scene.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, corner))
    scene.mouseMoveEvent(mouse(QEvent.Type.MouseMove, corner + QPointF(80, 5)))
    scene.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, corner + QPointF(80, 5), Qt.MouseButton.NoButton))
    assert len(committed) == 1 and committed[0]['scale_x'] == pytest.approx(committed[0]['scale_y'])
    scene.scale_linked = lambda: False
    scene.grab()
    local, matrix = scene._layer_frames['clip-v1']
    corner = matrix.map(local.bottomRight())
    scene.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, corner))
    scene.mouseMoveEvent(mouse(QEvent.Type.MouseMove, corner + QPointF(60, 0)))
    scene.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, corner + QPointF(60, 0), Qt.MouseButton.NoButton))
    assert committed[-1]['scale_x'] > committed[-1]['scale_y']
    # A click that moves nothing records nothing.
    count = len(committed)
    middle = matrix.map(local.center())
    scene.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, middle))
    scene.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, middle, Qt.MouseButton.NoButton))
    assert len(committed) == count
    scene.close(); scene.deleteLater()


# ------------------------------------------------------------ 视频 page: one list


def test_video_page_is_one_list_with_keys_and_a_motion_style_ease_editor(studio_masks):
    from twobyteasr.studio import video_property_keys as keys
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    from twobyteasr.timeline import easing
    page, control = studio_masks
    track, clip = control.target[:2]
    page._video_clip_selected(track.id, clip.id)
    show_tool_panel(page, 'video')
    listing, ease = page.video_motion_list, page.video_ease_editor
    await_gui(lambda: listing.isVisible() and listing.rows['opacity'].track.width() > 40)
    # No preview picture, no 移动 / 框选放大, no 适配 buttons; the old opacity card is gone.
    assert getattr(page, 'video_transform_stage', None) is None and not hasattr(page, 'video_stage_tools')
    assert not page.video_fit_mode.isVisible() and not hasattr(page, 'video_blend_card')
    assert list(listing.rows) == ['position', 'scale', 'rotation', 'opacity']
    assert listing.rows['opacity'].isAncestorOf(page.video_blend_chip) and page.video_blend_chip.text() == '正常 ▾'
    assert listing.rows['scale'].isAncestorOf(page.video_scale_link)
    # The keyframe section keeps only 蒙版 / 效果 rows and no key buttons of its own.
    panel = page.keyframe_page
    assert panel.motion_hidden and not panel.diamond.isVisibleTo(panel) and not panel.curve.isVisibleTo(panel)
    assert all(panel.rows[entry[1]].group != 'motion' for entry in panel.strip.entries if entry[0] == 'lane')
    # Touching the 旋转 number picks that row; Alt+K keys it.
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    QTest.mouseClick(page.video_rotation.lineEdit(), Qt.MouseButton.LeftButton, pos=QPoint(4, 6))
    assert keys.active_group(page) == 'rotation'
    for at in (100, 700):
        page._seek(at / 1000, cut_jump=True); page.timeline.set_playhead(at)
        assert keys.key_active(page)
    listing.refresh(force=True)
    assert listing.rows['rotation'].track.times() == [100, 700] and listing.rows['position'].track.times() == []
    # 2026-12-06 (user): the curve is closed until a diamond is clicked; the anchor grid stays.
    assert not ease.curve.isVisibleTo(ease) and ease.anchor_grid.isVisibleTo(ease)
    track = listing.rows['rotation'].track
    QTest.mouseClick(track, Qt.MouseButton.LeftButton, pos=QPoint(int(track.x_of(100)), track.height() // 2))
    assert ease.curve.isVisibleTo(ease) and ease.presets_host.isVisibleTo(ease)
    # Between the two keys the ease editor works on that segment: presets, left-half drag, 定格.
    page._seek(.4, cut_jump=True); page.timeline.set_playhead(400)
    listing.refresh(force=True)
    assert ease.segment()[1] == 0 and ease.title.text() == '旋转 · 缓动'

    def curve():
        return page._selected_video_clip()[1].effects['video_keyframes']['rotation'][0][2]

    def checked_modes():
        return [name for name, button in ease.modes.items() if button.isChecked()]

    def checked_presets():
        return [button.text() for button in ease.presets if button.isChecked()]

    graph = ease.curve
    box = graph.box()
    assert curve() == 'linear' and (ease.influence('out'), ease.influence('in')) == (0, 0)
    assert graph.handle_points('linear') == {'out': box.bottomLeft(), 'in': box.topRight()}
    assert checked_modes() == ['linear'] and checked_presets() == ['线性']
    left_key = box.bottomLeft().toPoint()
    QTest.mouseMove(graph, left_key)
    assert graph.cursor().shape() == Qt.CursorShape.SizeHorCursor
    undo = page.undo_stack.index()
    QTest.mousePress(graph, Qt.MouseButton.LeftButton, pos=left_key)
    QTest.mouseMove(graph, left_key + QPoint(1, 0))
    assert 0 < ease.influence('out') < 1 and ease.influence('in') == 0
    for percent in (1, 5, 58):
        pos = left_key + QPoint(round(box.width() * percent / 100), 0)
        QTest.mouseMove(graph, pos)
        assert ease.influence('out') == pytest.approx(percent, abs=.25) and ease.influence('in') == 0
        assert graph.handle_points(ease.shown_curve())['in'] == box.topRight()
        assert not checked_modes() and not checked_presets()
        assert curve() == 'linear' and page.undo_stack.index() == undo
    QTest.mouseRelease(graph, Qt.MouseButton.LeftButton, pos=pos)
    assert easing.out_influence(curve()) == pytest.approx(58, abs=.25) and page.undo_stack.index() == undo + 1
    # The handle now sits in the opposite half. Its hit area still owns the drag.
    QTest.mousePress(graph, Qt.MouseButton.LeftButton, pos=pos + QPoint(0, 11))
    QTest.mouseMove(graph, left_key - QPoint(1, 0))
    assert ease.shown_curve() == 'linear' and checked_modes() == ['linear'] and checked_presets() == ['线性']
    QTest.mouseRelease(graph, Qt.MouseButton.LeftButton, pos=left_key - QPoint(1, 0))
    assert curve() == 'linear'
    # A drag can also start away from a circle. Double click the handle to reset.
    right = QPoint(round(box.left() + box.width() * .77), round(box.center().y()))
    into = right - QPoint(round(box.width() * .58), 0)
    QTest.mousePress(graph, Qt.MouseButton.LeftButton, pos=right)
    QTest.mouseMove(graph, into)
    QTest.mouseRelease(graph, Qt.MouseButton.LeftButton, pos=into)
    assert ease.influence('out') == 0 and ease.influence('in') == pytest.approx(58, abs=.25)
    QTest.mouseDClick(graph, Qt.MouseButton.LeftButton, pos=graph.handle_points(curve())['in'].toPoint())
    assert curve() == 'linear' and checked_modes() == ['linear'] and checked_presets() == ['线性']
    for button in ease.presets:
        button.click()
        assert (ease.influence('out'), ease.influence('in')) == (button.out, button.inn)
        assert checked_presets() == [button.text()]
        assert checked_modes() == (['linear'] if button.out == button.inn == 0 else [])
    ease.modes['smooth'].click()
    assert (ease.influence('out'), ease.influence('in')) == (33, 33)
    assert checked_modes() == ['smooth'] and not checked_presets()
    ease._write('bezier:0.5,0.2,0.5,1', '自订缓动')
    assert not checked_presets()  # Matching horizontal percentages alone do not make a 2D curve a preset.
    ease.presets[3].click()                                   # 缓入缓出
    assert (easing.out_influence(curve()), easing.in_influence(curve())) == (50, 50)
    box = ease.curve.box()
    left = QPoint(round(box.left() + box.width() * .2), round(box.center().y()))
    QTest.mousePress(ease.curve, Qt.MouseButton.LeftButton, pos=left)
    QTest.mouseMove(ease.curve, left + QPoint(round(box.width() * .2), 0))
    QTest.mouseRelease(ease.curve, Qt.MouseButton.LeftButton, pos=left + QPoint(round(box.width() * .2), 0))
    assert easing.out_influence(curve()) == pytest.approx(70, abs=1.5) and easing.in_influence(curve()) == 50
    undo = page.undo_stack.index()
    ease.modes['hold'].click()
    assert curve() == easing.HOLD and page.undo_stack.index() == undo + 1
    assert checked_modes() == ['hold'] and not checked_presets()
    assert ease.influence('out') is None and ease.influence('in') is None and not graph.handle_points(curve())
    page.undo_stack.undo()
    assert easing.out_influence(curve()) == pytest.approx(70, abs=1.5)
    import os
    if os.getenv('VIDEO_PANEL_SHOT'):   # visual check: the page as the drawer shows it
        page._seek(.4, cut_jump=True); page.timeline.set_playhead(400); listing.refresh(force=True)
        from PySide6.QtWidgets import QApplication
        QApplication.processEvents()
        area = page.context_drawer.currentWidget()
        inner = area.widget() if hasattr(area, 'widget') and area.widget() is not None else area
        inner.grab().save(os.environ['VIDEO_PANEL_SHOT'])


# ------------------------------------------------------------ 调色: live write, looks, curve levels


def test_looks_blend_over_the_grade_by_strength():
    from twobyteasr.playback import color_grading_engine as color
    from twobyteasr.playback import color_looks
    assert [name for _, name, _ in color_looks.LOOKS] == ['胶片暖调', '青橙电影', '褪色复古', '冷峻蓝调', '黑白高反', '日系清新', '赛博霓虹']
    base = {'exposure': .5, 'saturation': .2}
    mono = color_looks.BY_ID['mono-punch'][1]
    assert color_looks.blend(base, mono, 0.) == base
    half = color_looks.blend(base, mono, .5)
    assert half['exposure'] == .5 and half['saturation'] == pytest.approx(-.3) and half['contrast'] == pytest.approx(.2)
    assert color_looks.blend(base, mono, 1.)['saturation'] == pytest.approx(-.8)
    assert color_looks.blend({'saturation': -.5}, mono, 1.)['saturation'] == -1.  # clamped to the engine's range
    faded = color_looks.blend({}, color_looks.BY_ID['faded-vintage'][1], .5)
    assert faded['curves']['blue'] == [[0., .03], [1., .965]] and faded['lift'] == pytest.approx([.03, .025, .015])
    for _, _, spec in color_looks.LOOKS:  # every look is an ordinary grade the engine accepts
        assert len(color.grade_spec(color_looks.blend({}, spec, 1.))) > 1


def test_color_page_writes_on_release_with_one_undo_step_and_offers_looks(studio_masks):
    from PySide6.QtTest import QTest
    from twobyteasr.playback import color_grading_engine as color
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    page, control = studio_masks
    track, clip = control.target[:2]
    page._video_clip_selected(track.id, clip.id)
    show_tool_panel(page, 'color')
    panel = page._color_panel

    def current():
        return next(c for t in page.project.video_tracks for c in t.clips if c.id == clip.id)
    await_gui(lambda: panel.isVisible() and panel.identity)
    # 基础校正 first and open, 色轮 open, Looks next; no 应用到片段 button.
    assert list(panel.sections) == ['basic', 'wheels', 'looks', 'curves', 'hsl', 'lut']
    assert [s.is_expanded() for s in panel.sections.values()] == [True, True, True, False, False, False]
    assert not hasattr(panel, 'apply_button') and panel.reset_button.isVisible() and panel.adjust_button.isVisible()
    assert panel.undo_button.isVisible() and panel.redo_button.isVisible()
    # A change shows on the canvas at once, writes itself after release, as one undo step.
    steps = page.undo_stack.count()
    slider = panel.basic['exposure'][0]
    for value in (20, 40, 60):
        slider.setValue(value)
    assert page._video_effects_preview_overrides[clip.id][color.GRADE]['exposure'] == pytest.approx(.6)
    assert not clip.effects.get(color.GRADE)
    await_gui(lambda: page.undo_stack.count() == steps + 1)
    live = current()
    assert live.effects[color.GRADE]['exposure'] == pytest.approx(.6)
    assert color.GRADE not in page._video_effects_preview_overrides.get(clip.id, {})
    QTest.qWait(400); assert page.undo_stack.count() == steps + 1  # the draft is kept, no second write
    assert panel.basic['exposure'][1].value() == pytest.approx(.6)
    # Looks: a look lays over the grade; strength re-blends from the same base; a hand edit keeps the result.
    panel.look_buttons['mono-punch'].click()
    assert panel.look and panel.draft['saturation'] == -1. and panel.draft['exposure'] == pytest.approx(.6)
    panel.look_strength.setValue(50)
    assert panel.draft['saturation'] == pytest.approx(-.5) and panel.sections['looks'].summary_text() == '黑白高反 · 50%'
    await_gui(lambda: page.undo_stack.count() == steps + 2)
    assert panel.look and panel.look_buttons['mono-punch'].isChecked()  # its own write keeps the look adjustable
    panel.look_buttons['none'].click()
    assert panel.draft.get('saturation', 0.) == 0. and panel.draft['exposure'] == pytest.approx(.6)
    panel.look_buttons['cold-blue'].click(); panel.basic['contrast'][1].setValue(.05)
    assert panel.look is None and not panel.look_strength.isEnabled() and not panel.look_group.checkedButton()
    await_gui(lambda: not panel.commit_timer.isActive())
    # Scopes: look thumbnails from the clip's own frame and the channel's levels behind the curve.
    await_gui(lambda: panel.curve.histogram is not None and not panel.look_buttons['cyber-neon'].icon().isNull(), seconds=8)
    assert panel.curve.histogram.shape == (3, 256)
    # Undo goes back one write at a time (here to 黑白高反 at 50%) and the controls follow.
    panel.history(False)
    await_gui(lambda: panel.draft.get('saturation') == pytest.approx(-.5))
    assert panel.basic['saturation'][1].value() == pytest.approx(-.5)
    # 复位 clears the clip's grade in one step; 挂到调整图层 moves the grade onto a new layer.
    panel.reset_draft()
    assert not current().effects.get(color.GRADE)
    tracks = len(page.project.video_tracks)
    panel.basic['saturation'][1].setValue(-.4); panel.apply('adjustment')
    assert len(page.project.video_tracks) == tracks + 1, panel.status.text()
    assert page.project.video_tracks[-1].clips[0].effects[color.GRADE]['saturation'] == pytest.approx(-.4)
    assert not current().effects.get(color.GRADE)
    QTest.qWait(400)
    assert not current().effects.get(color.GRADE)
    shot = __import__('os').environ.get('COLOR_PANEL_SHOT')
    if shot:
        panel.history(False); await_gui(lambda: panel.draft.get('saturation') == pytest.approx(-.4))
        panel.look_buttons['film-warm'].click(); QTest.qWait(900)
        panel.grab().save(shot)
        panel.sections['curves'].set_expanded(True); QTest.qWait(300)
        panel.scroll.widget().grab().save(shot.replace('.png', '-content.png'))


# ------------------------------------------------------------ moves: fit menu, style sections


def test_right_click_on_the_selected_clip_offers_fit_and_elsewhere_does_nothing(qapp, tmp_path):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QContextMenuEvent
    from twobyteasr.playback.video_compositor import VideoCompositionScene
    from .test_round50_overlay_transform import _base_layer
    scene = VideoCompositionScene()
    scene.resize(800, 450)
    media = tmp_path / 'main.flv'
    media.write_bytes(b'x')
    layer = _base_layer(media)
    layer['transform'] = dict(BASE, scale_x=.5, scale_y=.5)
    scene.set_selected_clip('clip-v1')
    scene.set_composition([layer], paused=True, rate=1.0, audio_master_track_id='V1', base_track_id='V1',
                          volume=0.0, project_ms=1_000, mpv_path=str(media))
    scene.grab()
    local, matrix = scene._layer_frames['clip-v1']
    asked = []
    scene.context_menu_requested.connect(asked.append)
    inside = matrix.map(local.center()).toPoint()
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, inside, QPoint(900, 500))
    scene.contextMenuEvent(event)
    assert asked == [QPoint(900, 500)] and event.isAccepted()
    outside = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(4, 4), QPoint(4, 4))
    scene.contextMenuEvent(outside)
    assert len(asked) == 1 and not outside.isAccepted()
    scene.close(); scene.deleteLater()


def test_fit_from_the_menu_resets_the_picture_in_one_step(studio_masks):
    from twobyteasr.studio import canvas_fit_menu
    page, control = studio_masks
    track, clip = control.target[:2]
    page._video_clip_selected(track.id, clip.id)
    menu = canvas_fit_menu.fit_menu(page)
    assert [action.text() for action in menu.actions()] == ['适应画布', '铺满画布']
    values = dict(vars(clip.transform), scale_x=.4, scale_y=.4, position_x=.2)
    page._video_transform_committed(track.id, clip.id, values)
    steps = page.undo_stack.count()
    assert canvas_fit_menu.apply_fit(page, 'cover')
    live = next(c for t in page.project.video_tracks for c in t.clips if c.id == clip.id).transform
    assert (live.fit_mode, live.scale_x, live.scale_y, live.position_x) == ('cover', 1., 1., .5)
    assert page.undo_stack.count() == steps + 1
    assert not page.video_fit_mode.isVisible()  # the old 适配 control stays off the page
    shots = __import__('os').environ.get('MOVED_SHOTS_DIR')
    if shots:  # visual check of the moved cards on their new pages
        from PySide6.QtTest import QTest
        from twobyteasr.studio.tool_panel_pages import show_tool_panel
        page.video_chroma_card.set_expanded(True)
        show_tool_panel(page, 'mask'); QTest.qWait(500)
        page.context_drawer.currentWidget().grab().save(f'{shots}/mask-page.png')
        show_tool_panel(page, 'motion'); page.motion_page.show_segment(2)
        page.default_transition_card.set_expanded(True); QTest.qWait(800)
        page.motion_page.grab().save(f'{shots}/motion-transition.png')
        page.canvas_background_button.click(); QTest.qWait(400)
        page._canvas_background_dialog.grab().save(f'{shots}/canvas-bg-dialog.png')
        page._canvas_background_dialog.close()


def test_style_page_drops_advanced_position_and_current_caption(qapp):
    from PySide6.QtWidgets import QToolButton
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    try:
        retired = page.style_retired_sections
        assert retired.isHidden()
        titles = [button.text() for button in retired.findChildren(QToolButton, 'styleSectionHeader')]
        assert any('高级位置与对齐' in text for text in titles) and any('当前字幕' in text for text in titles)
        for host in page.style_native_hosts:  # an AI caption toggling the hosts cannot bring them back
            host.setVisible(True)
        assert not page.cue_text.isVisibleTo(page) and not page.style_alignment.isVisibleTo(page)
    finally:
        page.close_page()
        page.deleteLater()
