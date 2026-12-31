"""The Looks studio: a draft beside the project, the tools drawer, the film strip, its own window frame; one undo step on 确定."""
import copy
import sys
import threading

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from twobyteasr.playback import color_grading_engine as color, looks_catalog, looks_engine as looks
from twobyteasr.playback import looks_variations as variations
from twobyteasr.studio import looks_studio_dialog
from twobyteasr.studio.looks_drawer import ToolList
from twobyteasr.studio.looks_tools_ui import QUICK, LookDraft, ToolFields, TrackSlider
from twobyteasr.studio.looks_widgets import ORIGINAL

from .studio_layers import planted, add_adjustment, select, studio
from .test_looks_panel import click, effects_of
from .test_looks_render import mask
from .test_w2e_object_mask_and_tracking import await_gui


# ---- the draft

@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def test_the_draft_adds_a_tool_when_one_of_its_values_is_moved(app):
    draft, seen = LookDraft(None), []
    draft.changed.connect(lambda: seen.append(1))
    assert draft.state('grain') == '' and draft.stored() is None
    draft.set_value('grain', 'amount', .6)
    assert draft.state('grain') == 'on' and draft.spec['tools'] == {'grain': {'amount': .6}} and seen == [1]
    draft.set_on('grain', False)
    assert draft.state('grain') == 'off' and draft.value('grain', 'amount') == .6
    draft.set_value('grain', 'size', 2.)
    assert draft.state('grain') == 'on', 'moving a value of a tool that is off shows what it does'
    draft.reset('grain')
    assert draft.spec['tools'] == {'grain': {}}
    draft.remove('grain')
    assert draft.state('grain') == '' and draft.stored() is None


def test_the_draft_keeps_the_presets_name_and_never_the_projects_own_dict(app):
    stored = looks_catalog.spec_of('desert')
    draft = LookDraft(stored)
    draft.set_value('grain', 'amount', .9)
    assert draft.spec['preset'] == 'desert' and stored == looks_catalog.spec_of('desert')
    assert draft.stored()['tools']['grain']['amount'] == .9


def test_each_stage_is_a_card_of_its_own_and_an_empty_stage_is_one_line(app):
    draft = LookDraft(dict(tools=dict(diffusion={}, anamorphic={}, grade={}, halation={}, grain={})))
    tools = ToolList(draft)
    tools.resize(340, 900)
    tools.show()
    QApplication.processEvents()
    assert list(tools.cards) == [stage for stage, _name in looks.STAGES], 'top to bottom in the order of the chain'
    assert tools.shown() == ['diffusion', 'anamorphic', 'grade', 'halation', 'grain']
    for tool, row in tools.rows.items():
        assert row.parent() is tools.cards[looks.TOOLS[tool].stage].body, f'{tool} sits in its own stage card'
    for stage in ('subject', 'matte'):
        card = tools.cards[stage]
        assert card.body.isHidden() and card.height() == card.HEAD and card.count.text() == '未添加', stage
    assert [tools.cards[stage].count.text() for stage in ('lens', 'camera', 'post')] == ['2 个', '1 个', '2 个']
    cards = list(tools.cards.values())
    assert all(below.y()-above.geometry().bottom() >= 6 for above, below in zip(cards, cards[1:])), 'gaps between the cards'
    assert tools.count.text().startswith('5 个') and not hasattr(tools, 'path'), 'the row of stage circles is gone'
    draft.load(None)
    assert tools.shown() == ['grade'] and tools.cards['camera'].count.text() == '未添加'
    assert not tools.cards['camera'].body.isHidden(), 'the colour row stays offered'
    assert tools.rows['grade'].strength.isHidden() and not tools.rows['grade'].missing.isHidden()
    tools.close()


def test_the_list_keeps_the_order_of_the_chain_inside_a_card(app):
    draft = LookDraft(looks_catalog.spec_of('desert'))
    tools = ToolList(draft)
    assert set(tools.shown()) == set(draft.spec['tools']) | {'grade'}
    assert tools.shown() == [tool for tool in looks.TOOLS if tool in tools.shown()], 'in the order of the chain'
    draft.set_values('aberration', {})          # added later, still first among the lens tools
    lens = tools.cards['lens'].rows
    shown = [lens.itemAt(index).widget().tool for index in range(lens.count()) if not lens.itemAt(index).widget().isHidden()]
    assert shown == [tool for tool in looks.TOOLS if looks.TOOLS[tool].stage == 'lens' and tool in draft.spec['tools']]
    tools.close()


def test_the_eye_bypasses_a_tool_the_pin_is_kept_and_each_tool_has_a_strength(app):
    draft = LookDraft(looks_catalog.spec_of('desert'))
    tools = ToolList(draft)
    tools.show()
    row = tools.rows['vignette']
    assert row.eye.isChecked() and not row.chip.faded
    QTest.mouseClick(row.eye, Qt.LeftButton)
    assert draft.state('vignette') == 'off' and row.chip.faded and row.name.property('faded') is True
    QTest.mouseClick(row.pin, Qt.LeftButton)
    assert tools.pinned == {'vignette'}
    row.strength.setValue(40)
    assert draft.value('vignette', 'strength') == .4 and draft.state('vignette') == 'on', 'moving it shows what it does'
    assert row.value.text() == '40'
    QTest.mouseClick(row.name, Qt.LeftButton)
    assert row.fields.isVisible() and row.head.property('open') is True and row.fields.parent().parent() is row
    QApplication.processEvents()                # the fields just made are laid out
    QTest.mouseClick(row.fields.reset_button, Qt.LeftButton)
    assert draft.spec['tools']['vignette'] == {} and row.value.text() == '100'
    draft.remove('vignette')
    assert tools.pinned == set() and row.isHidden()
    tools.close()


def test_moving_a_colour_slider_adds_the_colour_tool(app):
    draft = LookDraft(None)
    tools = ToolList(draft)
    tools.open('grade')
    editor = tools.rows['grade'].fields.fields['grade']
    editor.basic['temperature'].setValue(30)
    assert draft.state('grade') == 'on' and draft.value('grade', 'grade') == {'temperature': .3}
    assert not tools.rows['grade'].strength.isHidden()
    tools.close()


@pytest.mark.parametrize('tool', looks.TOOLS)
def test_every_parameter_of_every_tool_can_be_set(app, tool, tmp_path):
    draft = LookDraft(None)
    fields = ToolFields(draft, tool, [mask()])
    for param in looks.TOOLS[tool].params:
        if isinstance(param, looks.Param):
            spin = fields.fields[param.key]
            target = param.low if param.default != param.low else param.high
            spin.setValue(target*(100 if param.unit == '%' else 1))
            assert draft.value(tool, param.key) == pytest.approx(target, abs=.006)
        elif isinstance(param, looks.Choice):
            field = fields.fields[param.key]
            for index, (key, _name) in enumerate(param.options):
                field.setCurrentIndex(index)
                field.activated.emit(index)
                assert draft.value(tool, param.key) == key
        elif isinstance(param, looks.Switch):
            fields.fields[param.key].click()
            assert draft.value(tool, param.key) is (not param.default)
        elif isinstance(param, looks.Grade):
            fields.fields['grade'].basic['exposure'].setValue(.5)
            assert draft.value(tool, 'grade')['exposure'] == .5
    if tool == 'lut':
        path = tmp_path/'a.cube'
        path.write_text('LUT_3D_SIZE 2\n'+'\n'.join(f'{b} {g} {r}' for b in (0, 1) for g in (0, 1) for r in (0, 1)))
        fields.load_cube(str(path))
        assert draft.value('lut', 'path').endswith('a.cube') and len(draft.value('lut', 'sha256')) == 64
    assert draft.stored() is not None and draft.state(tool) == 'on'
    fields.close()


def test_the_fields_follow_when_another_look_is_loaded(app):
    draft = LookDraft(looks_catalog.spec_of('desert'))
    fields = ToolFields(draft, 'vignette')
    assert fields.fields['amount'].value() == 30 and fields.remove_button.isEnabled()
    draft.load(looks_catalog.spec_of('thriller'))
    assert fields.fields['amount'].value() == 55
    draft.load(None)
    assert not fields.remove_button.isEnabled() and draft.stored() is None, 'showing values never writes them'


def test_colour_shows_temperature_and_vibrance_and_opens_the_rest_on_request(app):
    draft = LookDraft(None)
    fields = ToolFields(draft, 'grade')
    fields.resize(320, 900)
    fields.show()
    editor = fields.fields['grade']
    assert [key for key, row in editor._rows.items() if row.isVisible()] == list(QUICK)
    for key in ('temperature', 'tint', 'vibrance', 'saturation', 'exposure'):
        assert editor._rows[key].slider.track, f'{key}: the track shows its colours'
    assert all(not section.isVisible() for section in editor.sections.values()) and len(editor.wheels) == 4
    QTest.mouseClick(editor.toggles['tones'], Qt.LeftButton)
    assert editor.sections['tones'].isVisible() and editor._rows['shadows'].isVisible()
    editor.basic['vibrance'].setValue(40)
    assert draft.value('grade', 'grade') == {'vibrance': .4}
    fields.close()


def test_the_colour_tool_has_wheels_curves_and_hues(app):
    draft = LookDraft(None)
    editor = ToolFields(draft, 'grade').fields['grade']
    assert not hasattr(editor, 'curve') and not hasattr(editor, 'hues'), 'built when first opened'
    editor.open_section('curves')
    editor.open_section('hsl')
    editor.wheels['gain'].set_values([1.2, 1., .9])
    editor.wheels['gain'].changed.emit([1.2, 1., .9])
    editor.curve.curves = {'red': [[0., 0.], [.5, .6], [1., 1.]]}
    editor.curve.changed.emit()
    editor.hues['blue'][1].setValue(.3)
    grade = draft.value('grade', 'grade')
    assert grade['gain'] == [1.2, 1., .9] and grade['curves']['red'][1] == [.5, .6] and grade['hsl']['blue'] == [0., .3, 0.]
    primary = ToolFields(draft, 'primary').fields['grade']
    assert not hasattr(primary, 'wheels') and set(primary._rows) == {*QUICK, 'highlights', 'shadows', 'whites', 'blacks'}, \
        'the correction before the look has the sliders only'


def test_a_track_slider_jumps_where_it_is_clicked(app):
    slider = TrackSlider(bipolar=True)
    slider.setRange(-100, 100)
    slider.resize(216, 22)
    slider.show()
    QTest.mouseClick(slider, Qt.LeftButton, pos=QPoint(158, 11))           # 8 px margin each side: 158 is three quarters along
    assert slider.value() == pytest.approx(50, abs=2)
    slider.close()


def test_without_an_object_the_tool_says_where_to_make_one(app):
    fields = ToolFields(LookDraft(None), 'object', [])
    assert '蒙版' in fields.notice.text() and not fields.notice.isHidden()
    fields = ToolFields(LookDraft(None), 'object', [mask(), mask()])
    assert fields.notice.isHidden() and fields.fields['mask_id'].count() == 3


# ---- the window

@pytest.fixture
def opened(tmp_path, monkeypatch):
    monkeypatch.setattr(looks_catalog, 'user_library_path', lambda: tmp_path/'custom_looks.json')
    with studio(tmp_path, monkeypatch) as page:
        track = page.project.video_tracks[0]
        select(page, track, track.clips[0])
        dialog = looks_studio_dialog.open_looks_studio(page)
        await_gui(lambda: dialog.picture is not None and dialog.canvas.after is not None, seconds=15)
        yield page, dialog
        if not dialog.finished_once:
            dialog.reject()


def colours(image):
    return color.rgba_array(image)[..., :3].astype(int)


def grey(image):
    return np.ptp(colours(image), axis=-1).mean() < 12


def test_choosing_looks_changes_the_picture_and_not_the_project(opened):
    page, dialog = opened
    original = colours(dialog.canvas.before)
    assert dialog.grid.ids()[0] == ORIGINAL and dialog.grid.current == ORIGINAL
    click(dialog.grid, 'noir')
    await_gui(lambda: grey(dialog.canvas.after) and not grey(dialog.canvas.before))
    assert np.array_equal(colours(dialog.canvas.before), original)
    assert page.undo_stack.count() == 0 and looks.KEY not in effects_of(page)
    assert dialog.title.text() == '黑色电影' and dialog.grid.current == 'noir'
    click(dialog.grid, ORIGINAL)
    assert dialog.draft.stored() is None and dialog.grid.current == ORIGINAL and dialog.title.text() == '原片'


def test_a_look_under_the_mouse_is_shown_before_it_is_chosen(opened):
    _page, dialog = opened
    grid = dialog.grid
    grid.scrollTo(grid.index_of('noir'))
    QApplication.processEvents()
    point = QPointF(grid.visualRect(grid.index_of('noir')).center())
    QApplication.sendEvent(grid.viewport(), QMouseEvent(QEvent.MouseMove, point, grid.viewport().mapToGlobal(point),
                                                        Qt.NoButton, Qt.NoButton, Qt.NoModifier))
    await_gui(lambda: dialog.canvas.tag == '预览：黑色电影', lambda: (dialog.canvas.tag, dialog._hovered, grid.under))
    await_gui(lambda: grey(dialog.canvas.after))
    assert dialog.draft.stored() is None, 'looking is not choosing'
    grid.hovered.emit('')               # the mouse leaves the strip
    await_gui(lambda: dialog.canvas.tag == '' and not grey(dialog.canvas.after))


def test_a_pinned_tool_stays_when_another_look_is_chosen(opened):
    _page, dialog = opened
    click(dialog.grid, 'desert')
    dialog.draft.set_value('grade', 'grade', {'temperature': .5})
    QTest.mouseClick(dialog.tools.rows['grade'].pin, Qt.LeftButton)
    assert dialog.pinned == {'grade'}
    click(dialog.grid, 'noir')
    assert dialog.draft.spec['preset'] == 'noir' and dialog.draft.value('grade', 'grade') == {'temperature': .5}
    assert set(dialog.draft.spec['tools']) == set(looks_catalog.spec_of('noir')['tools']) | {'grade'}
    click(dialog.grid, ORIGINAL)
    assert set(dialog.draft.spec['tools']) == {'grade'}, 'the original keeps what is pinned'


def test_ok_writes_one_step_and_cancel_none(opened):
    page, dialog = opened
    click(dialog.grid, 'desert')
    dialog.strength.setValue(70)
    assert dialog.stage.pill.value.text() == '70%'
    dialog.draft.set_value('grain', 'amount', .8)
    dialog.draft.set_on('vignette', False)
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert page.undo_stack.count() == 1
    written = effects_of(page)[looks.KEY]
    assert written['strength'] == .7 and written['tools']['grain']['amount'] == .8 and written['tools']['vignette']['on'] is False
    assert looks_catalog.Library().recent == ['desert']
    again = looks_studio_dialog.open_looks_studio(page)
    assert again.draft.stored() == written and again.strength.value() == 70 and again.title.text() == '荒漠公路（已改）'
    again.draft.remove('grain')
    again.reject()
    assert page.undo_stack.count() == 1 and effects_of(page)[looks.KEY] == written
    page.undo_stack.undo()
    assert looks.KEY not in effects_of(page)


def test_ok_without_a_change_leaves_the_undo_list_alone(opened):
    page, dialog = opened
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert dialog.finished_once and page.undo_stack.count() == 0


def test_ok_applies_and_closes_when_the_linked_sound_track_is_locked(opened):
    """2026-12-10 (user: 「Looks 工作檯我點確定後完全不會關閉窗口」): with the sound track linked to the video track
    locked, every change to the clip's picture was refused, so 确定 wrote nothing and the window stayed open."""
    page, dialog = opened
    sounds = [sound for sound in page.project.audio_tracks if any(clip.linked_video_clip_id for clip in sound.clips)]
    assert sounds, 'the film has a sound track linked to its video track'
    for sound in sounds:
        sound.locked = True
    click(dialog.grid, 'blockbuster')
    dialog.draft.set_value('grain', 'amount', .5)
    assert dialog.title.text() == '夏日大片（已改）'
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert dialog.finished_once and not dialog.isVisible(), dialog.status.text()
    written = effects_of(page)[looks.KEY]
    assert written['preset'] == 'blockbuster' and written['tools']['grain']['amount'] == .5 and page.undo_stack.count() == 1
    assert all(sound.locked for sound in sounds) and page.project.audio_tracks[0].clips[0].timeline_in_ms == 0
    page.undo_stack.undo()
    assert looks.KEY not in effects_of(page)
    planted(page)


def test_ok_that_cannot_write_keeps_the_window_and_shows_why(opened):
    page, dialog = opened
    click(dialog.grid, 'noir')
    page.project.video_tracks[0].locked = True          # locked while the studio was open
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert not dialog.finished_once and dialog.isVisible() and page.undo_stack.count() == 0
    assert dialog.status.text() == '视频轨道已锁定' and dialog.status.isVisible()
    assert dialog.status.property('tone') == 'error', 'shown as a warning, not as the muted line beside the title'
    page.project.video_tracks[0].locked = False
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert dialog.finished_once and effects_of(page)[looks.KEY]['preset'] == 'noir' and page.undo_stack.count() == 1


def test_ok_that_fails_unexpectedly_keeps_the_window_says_why_and_records_the_stack(opened, monkeypatch):
    """Anything but a refusal (here a TypeError inside the write) used to leave the window open without a word."""
    from twobyteasr.timeline import studio_clip_edit
    page, dialog = opened
    click(dialog.grid, 'noir')
    before = copy.deepcopy(effects_of(page))
    recorded = []
    monkeypatch.setattr(sys, 'excepthook', lambda kind, value, trace: recorded.append((kind, str(value), trace)))
    finalize = studio_clip_edit._finalize_edit

    def broken(*_args, **_kwargs):
        raise TypeError('坏掉的片段数据')
    monkeypatch.setattr(studio_clip_edit, '_finalize_edit', broken)
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert not dialog.finished_once and dialog.isVisible() and dialog.draft.spec.get('preset') == 'noir'
    assert dialog.status.isVisible() and dialog.status.property('tone') == 'error'
    assert dialog.status.text() == 'Looks 没有写入：TypeError: 坏掉的片段数据'
    assert effects_of(page) == before and page.undo_stack.count() == 0, 'the clip and the undo list are as they were'
    assert [(kind, text) for kind, text, _trace in recorded] == [(TypeError, '坏掉的片段数据')] and recorded[0][2], \
        'the whole stack goes where an unhandled exception goes (the diagnostics record), not swallowed'
    monkeypatch.setattr(studio_clip_edit, '_finalize_edit', finalize)
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert dialog.finished_once and effects_of(page)[looks.KEY]['preset'] == 'noir' and page.undo_stack.count() == 1


def test_a_refresh_that_fails_after_the_step_says_the_look_was_written(opened, monkeypatch):
    page, dialog = opened
    click(dialog.grid, 'noir')
    recorded = []
    monkeypatch.setattr(sys, 'excepthook', lambda kind, value, trace: recorded.append(kind))
    refresh = page._sync_multitrack_preview_at

    def broken(*_args, **_kwargs):
        raise RuntimeError('预览坏了')
    monkeypatch.setattr(page, '_sync_multitrack_preview_at', broken)
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert not dialog.finished_once and dialog.status.property('tone') == 'error' and recorded == [RuntimeError]
    assert dialog.status.text() == 'Looks 已写入（可撤销），但刷新画面时出错：RuntimeError: 预览坏了'
    assert page.undo_stack.count() == 1 and effects_of(page)[looks.KEY]['preset'] == 'noir'
    monkeypatch.setattr(page, '_sync_multitrack_preview_at', refresh)
    QTest.mouseClick(dialog.ok_button, Qt.LeftButton)
    assert dialog.finished_once and page.undo_stack.count() == 1, 'a second 确定 closes: the step is already there'


def test_a_locked_linked_sound_track_still_holds_back_a_move_of_the_clip(tmp_path, monkeypatch):
    from twobyteasr.studio.color_grading_ui import apply_effects
    from twobyteasr.studio.studio_transition_ui import _push
    with studio(tmp_path, monkeypatch) as page:
        track = page.project.video_tracks[0]
        clip = track.clips[0]
        select(page, track, clip)
        for sound in page.project.audio_tracks:
            sound.locked = True

        def move(project):
            moved = next(c for t in project.video_tracks for c in t.clips if c.id == clip.id)
            moved.timeline_in_ms += 200
            moved.timeline_out_ms += 200
        assert not _push(page, move, '移动') and '锁定' in page.save_state.text()
        assert page.undo_stack.count() == 0 and page.project.video_tracks[0].clips[0].timeline_in_ms == 0
        apply_effects(page, {color.GRADE: {'exposure': .5}}, label='调色')
        assert effects_of(page)[color.GRADE] == {'exposure': .5} and page.undo_stack.count() == 1, \
            'the picture of the clip changes, its sound stays where it is'
        planted(page)


def test_search_understands_chinese_english_and_pinyin_in_every_group(opened):
    _page, dialog = opened
    dialog.choose_group('mono')
    for words, wanted in (('荒漠', 'desert'), ('desert', 'desert'), ('huangmo', 'desert'), ('hmgl', 'desert')):
        dialog.search.setText(words)
        assert wanted in dialog.grid.ids() and ORIGINAL not in dialog.grid.ids(), words
    assert dialog.current_group() == ''
    dialog.search.setText('没有这种外观')
    assert dialog.grid.ids() == [] and dialog.nothing.isVisible()
    dialog.search.clear()
    assert len(dialog.grid.ids()) == len(looks_catalog.LOOKS)+1


def test_categories_show_a_picture_of_one_of_their_looks(opened):
    _page, dialog = opened
    QTest.mouseClick(dialog.categories.buttons['mono'], Qt.LeftButton)
    assert dialog.current_group() == 'mono' and ORIGINAL not in dialog.grid.ids()
    assert {looks_catalog.Library().get(look_id).category for look_id in dialog.grid.ids()} == {'mono'}
    await_gui(lambda: len(dialog.grid.thumbs) >= len(looks_catalog.LOOKS), seconds=20)
    assert all(not dialog.categories.buttons[key].icon().isNull() for key, _name in looks_catalog.CATEGORIES)
    assert threading.current_thread() is threading.main_thread()


def test_a_tool_is_tuned_in_the_drawer_beside_the_picture(opened):
    _page, dialog = opened
    click(dialog.grid, 'desert')
    before = colours(dialog.canvas.after)
    QTest.mouseClick(dialog.tools.rows['vignette'].name, Qt.LeftButton)
    fields = dialog.tools.rows['vignette'].fields
    assert fields.isVisible()
    fields.fields['amount'].setValue(100)
    await_gui(lambda: colours(dialog.canvas.after)[:8, :8].mean() < before[:8, :8].mean()*.7)


def test_the_eye_of_the_pill_shows_the_original_while_it_is_held(opened):
    _page, dialog = opened
    click(dialog.grid, 'noir')
    eye = dialog.stage.pill.eye
    assert dialog.stage.pill.isVisible() and dialog.canvas.picture_rect().contains(dialog.stage.pill.geometry().center())
    QTest.mousePress(eye, Qt.LeftButton)
    assert dialog.canvas.original
    QTest.mouseRelease(eye, Qt.LeftButton)
    assert not dialog.canvas.original and dialog.draft.spec['preset'] == 'noir'


def enter(widget):
    inside = QPointF(widget.width()/2, widget.height()/2)
    QApplication.sendEvent(widget, QEnterEvent(inside, inside, widget.mapToGlobal(inside)))


def test_tools_are_added_from_rows_with_a_drawing_and_one_line(opened, monkeypatch):
    _page, dialog = opened
    started = []
    monkeypatch.setattr(dialog.thumbnails, 'start', lambda *args, **kwargs: started.append(args))
    QTest.mouseClick(dialog.tools.add_button, Qt.LeftButton)
    library = dialog.tool_library
    assert library.isVisible() and set(library.rows) == set(looks.TOOLS) and list(library.stages) == [s for s, _n in looks.STAGES]
    assert started == [] and not hasattr(dialog, 'tile_pictures') and not hasattr(variations, 'showcase'), \
        'opening the library draws nothing from the frame'
    assert all(row.line and row.parent() is library.stages[looks.TOOLS[tool].stage] for tool, row in library.rows.items())
    before = colours(dialog.canvas.after)
    enter(library.rows['vignette'])                 # the mouse rests on a row
    await_gui(lambda: dialog.canvas.tag == '预览：加上暗角')
    await_gui(lambda: np.abs(colours(dialog.canvas.after)-before).mean() > 1)
    assert dialog.draft.state('vignette') == ''
    QTest.mouseClick(library.rows['vignette'], Qt.LeftButton)
    assert dialog.draft.state('vignette') == 'on' and dialog.drawer.currentIndex() == 0 and dialog.canvas.tag == ''
    assert dialog.tools.rows['vignette'].isVisible() and 'vignette' in dialog.tools.open_tools()
    dialog.show_library()
    assert library.rows['vignette'].added and not library.rows['grain'].added, 'a tick on what the look has'
    QTest.mouseClick(library.rows['vignette'], Qt.LeftButton)
    assert list(dialog.draft.spec['tools']).count('vignette') == 1 and dialog.draft.state('vignette') == 'on'
    assert started == []


def test_the_plus_of_a_stage_opens_the_library_at_that_stage(opened):
    _page, dialog = opened
    QTest.mouseClick(dialog.tools.cards['post'].add_button, Qt.LeftButton)
    library = dialog.tool_library
    assert dialog.drawer.currentIndex() == 1
    viewport = library.scroll.viewport()

    def in_view(stage):
        card = library.stages[stage]
        top = card.mapTo(viewport, QPoint(0, 0)).y()
        return 0 <= top+card.HEAD <= viewport.height() and top <= 4
    await_gui(lambda: library.scroll.verticalScrollBar().value() > 0 and
              (in_view('post') or library.scroll.verticalScrollBar().value() == library.scroll.verticalScrollBar().maximum()))
    post = library.stages['post']
    assert post.mapTo(viewport, QPoint(0, 0)).y()+post.height() <= viewport.height()+1, 'the stage is in view'
    dialog.show_tools()
    QTest.mouseClick(dialog.tools.cards['subject'].add_button, Qt.LeftButton)
    await_gui(lambda: library.scroll.verticalScrollBar().value() == 0)
    QTest.mouseClick(library.back_button, Qt.LeftButton)
    assert dialog.drawer.currentIndex() == 0


def test_every_tool_has_a_drawing_that_paints_at_one_and_two_times(app):
    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtSvg import QSvgRenderer
    from twobyteasr.studio import looks_pictograms
    from twobyteasr.studio.looks_icons import STAGE_COLOURS
    assert set(looks_pictograms.TOOLS) == set(looks.TOOLS)
    warnings = []
    previous = qInstallMessageHandler(lambda _mode, _context, message: warnings.append(message))
    try:
        for tool in looks.TOOLS:
            svg = looks_pictograms.pictogram_svg(tool, STAGE_COLOURS[looks.TOOLS[tool].stage], '#161411')
            assert QSvgRenderer(svg.encode('utf-8')).isValid(), tool
            for ratio in (1., 2.):
                pixmap = looks_pictograms.pictogram(tool, STAGE_COLOURS[looks.TOOLS[tool].stage], '#161411', 56, 40, ratio)
                image = pixmap.toImage()
                assert (image.width(), image.height()) == (round(56*ratio), round(40*ratio)) and pixmap.devicePixelRatio() == ratio
                alpha = color.rgba_array(image)[..., 3]
                assert (alpha > 0).mean() > .04, (tool, ratio)
    finally:
        qInstallMessageHandler(previous)
    assert not [message for message in warnings if 'svg' in message.lower() or 'could not' in message.lower()], warnings


def test_the_radial_mask_is_dragged_on_the_picture(opened):
    _page, dialog = opened
    dialog.show_library()
    QTest.mouseClick(dialog.tool_library.rows['radial'], Qt.LeftButton)
    canvas, box = dialog.canvas, dialog.canvas.picture_rect()
    assert canvas.ring is not None
    start, end = (QPoint(round(box.left()+x*box.width()), round(box.top()+y*box.height())) for x, y in ((.5, .5), (.3, .4)))
    QTest.mousePress(canvas, Qt.LeftButton, pos=start)
    QTest.mouseMove(canvas, end)
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=end)
    assert dialog.draft.value('radial', 'x') == pytest.approx(.3, abs=.01)
    assert dialog.draft.value('radial', 'y') == pytest.approx(.4, abs=.01)
    assert dialog.tools.rows['radial'].fields.fields['x'].value() == pytest.approx(30, abs=1)
    QTest.mouseClick(dialog.tools.rows['radial'].name, Qt.LeftButton)
    assert canvas.ring is None


def test_the_window_has_its_own_frame_with_the_top_bar_as_title_and_only_the_large_picture(opened):
    page, dialog = opened
    assert dialog.windowFlags() & Qt.FramelessWindowHint and dialog.testAttribute(Qt.WA_DeleteOnClose)
    assert dialog.chrome.title_areas == [dialog.top_bar] and dialog.top_bar.objectName() == 'looksTopBar'
    buttons = dialog.window_buttons
    assert buttons.parent() is dialog.top_bar and dialog.top_bar.layout().indexOf(buttons) == dialog.top_bar.layout().count()-1
    assert [button.toolTip() for button in (buttons.minimize_button, buttons.maximize_button, buttons.close_button)] == \
        ['最小化', '最大化', '关闭']
    assert not any(hasattr(dialog, name) for name in ('mode', 'mode_switch', 'wall', 'trail_bar', 'stages'))
    assert dialog.stage.isVisible() and dialog.stage.parent().objectName() == 'looksLeft'
    normal = dialog.geometry()
    QTest.mouseDClick(dialog.top_bar, Qt.LeftButton, pos=QPoint(dialog.top_bar.width()//2, 28))
    assert dialog.chrome.maximized and dialog.geometry() == dialog.screen().availableGeometry()
    assert buttons.maximize_button.toolTip() == '还原窗口' and dialog.chrome.margin() == 0
    QTest.mouseClick(buttons.maximize_button, Qt.LeftButton)
    assert not dialog.chrome.maximized and dialog.geometry() == normal
    click(dialog.grid, 'noir')
    QTest.mouseClick(buttons.close_button, Qt.LeftButton)
    assert dialog.finished_once and page.undo_stack.count() == 0 and looks.KEY not in effects_of(page), \
        'closing the window discards the draft, like 取消'


def test_the_heading_and_the_words_on_the_pill_follow_their_own_rules(opened):
    from PySide6.QtGui import QColor, QPalette
    from PySide6.QtWidgets import QLabel
    from twobyteasr.studio.looks_stage import PILL_INK
    _page, dialog = opened
    heading = dialog.top_bar.findChild(QLabel, 'looksHeading')
    assert heading.font().pixelSize() == 16 and heading.font().bold(), 'not the 13 px of every other label'
    words = [label for label in dialog.stage.pill.findChildren(QLabel) if label.objectName() == 'looksPillText']
    assert len(words) == 2 and all(label.palette().color(QPalette.WindowText) == QColor(PILL_INK) for label in words), \
        'light on the dark pill in every theme'


def test_the_look_is_saved_renamed_and_removed_from_the_library(opened, monkeypatch):
    _page, dialog = opened
    assert not dialog.save_button.isEnabled()
    click(dialog.grid, 'desert')
    dialog.draft.set_value('grain', 'amount', .9)
    dialog.save_look('我的公路')
    saved = dialog.library.looks('custom')
    assert [look.name for look in saved] == ['我的公路'] and dialog.current_group() == 'custom'
    assert dialog.grid.ids() == [saved[0].id] and dialog.draft.spec['preset'] == saved[0].id
    await_gui(lambda: saved[0].id in dialog.grid.thumbs, seconds=15)
    dialog.rename_look(saved[0].id, '夜路')
    assert dialog.grid.index_of(saved[0].id).data() == '夜路'
    dialog.delete_look(saved[0].id)
    assert dialog.grid.ids() == [] and dialog.draft.stored() is not None, 'the look in use stays'
    assert looks_catalog.Library().looks('custom') == []


def test_the_object_of_the_clip_is_used(tmp_path, monkeypatch):
    monkeypatch.setattr(looks_catalog, 'user_library_path', lambda: tmp_path/'custom_looks.json')
    with studio(tmp_path, monkeypatch) as page:
        track = page.project.video_tracks[0]
        track.clips[0].effects['object_masks'] = [mask()]
        select(page, track, track.clips[0])
        dialog = looks_studio_dialog.open_looks_studio(page)
        await_gui(lambda: dialog.picture is not None and dialog.canvas.after is not None, seconds=15)
        dialog.add_tool('object')
        assert dialog.tools.rows['object'].fields.notice.isHidden()
        dialog.draft.set_value('object', 'side', 'subject')
        dialog.draft.set_value('object', 'exposure', -3.)
        before = colours(dialog.canvas.before)
        height, width = before.shape[:2]

        def darker(x):
            return colours(dialog.canvas.after)[height//2, round(x*width)].mean() < before[height//2, round(x*width)].mean()*.5
        await_gui(lambda: darker(.2) and not darker(.9))
        dialog.reject()
        planted(page)


def test_without_a_selection_the_picture_at_the_playhead_is_graded(tmp_path, monkeypatch):
    """2026-12-15 (user): "点 Looks 工作室完全打不开": nothing was selected, and the click said nothing."""
    with studio(tmp_path, monkeypatch) as page:
        film = page.project.video_tracks[0].clips[0]
        _track, adjustment = add_adjustment(page)
        page.timeline.selected_video_clip_id = ''
        page.timeline.selected_segment_ids = set()
        dialog = looks_studio_dialog.open_looks_studio(page)
        assert dialog is not None and dialog.isVisible()
        assert dialog.identity[2] == film.id            # the film, not the adjustment layer over it
        dialog.reject()


def test_where_nothing_can_be_graded_the_window_stays_closed_and_says_why(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        said = []
        monkeypatch.setattr(looks_studio_dialog, '_say', lambda _page, text: said.append(text))
        page.timeline.selected_video_clip_id = ''
        page.timeline.selected_segment_ids = set()
        page.project.video_tracks[0].locked = True
        assert looks_studio_dialog.open_looks_studio(page) is None
        assert 'V1' in said[-1] or page.project.video_tracks[0].name in said[-1]
        page.project.video_tracks[0].locked = False
        page.timeline.playhead_ms = 5_000_000           # past the end
        assert looks_studio_dialog.open_looks_studio(page) is None
        assert '视频片段' in said[-1]
