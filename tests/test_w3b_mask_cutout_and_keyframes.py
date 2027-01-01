from dataclasses import replace

import numpy as np
import pytest

from twobyteasr.media.smart_object_mask import clean_alpha
from twobyteasr.timeline.object_masks import ObjectMask, Shape
from .test_w2e_object_mask_and_tracking import movie, studio_masks, drag, await_gui


def test_single_and_multi_prompt_silhouettes_ignore_speckles():
    plane = np.zeros((80, 140), np.uint8)
    plane[20:60, 15:55] = plane[15:45, 79:109] = 255
    plane[35, 35] = 0
    plane[::8, ::9] = 255
    single = clean_alpha(plane, [(29, 30, True)])
    multi = clean_alpha(plane, [(29, 30, True), (91, 30, True)])
    assert single[35, 35] == 255 and single[29, 90] == 0 and multi[29, 90] == 255
    assert not multi[:8].any() and not multi[:, 117:].any()
    assert np.any((multi > 0) & (multi < 255))


def test_inclusive_in_exclusive_out_also_for_inverted_and_feathered():
    mask = replace(ObjectMask.new(200, Shape.box('rect', (.2, .2, .8, .8)), 300), invert=True, feather=2)
    assert not mask.alpha(199, (80, 40)).any() and not mask.alpha(300, (80, 40)).any()
    assert mask.alpha(200, (80, 40))[0, 0] == mask.alpha(299, (80, 40))[0, 0] == 255


@pytest.mark.parametrize('duration', [100, 3000])
def test_extract_click_owns_alpha_range_identity_and_one_undo(studio_masks, duration, tmp_path, monkeypatch):
    import json
    from twobyteasr.projects import studio_project
    from twobyteasr.timeline.still_length import default_still_ms
    settings = tmp_path / 'still-settings.json'
    if duration == 100:
        settings.write_text(json.dumps({'studio_preferences': {'still_duration_seconds': 0.1}}), 'utf8')
    monkeypatch.setattr(studio_project, 'studio_settings_path', lambda: settings)
    assert default_still_ms() == duration
    from PySide6.QtGui import QColor, QImage
    from twobyteasr.studio.object_mask_ui import _picture
    from twobyteasr.timeline.object_masks import EFFECT_KEY
    page, control = studio_masks
    source = control.target[1]
    start = page.undo_stack.index()
    assert not control.current() and not control.panel.controls['forward'].isEnabled()
    control.set_tool('rect')                    # the default tool is AI 框选 since 2026-12-04
    drag(control,(22,22),(56,48))
    matte = control.current()
    assert control.panel.controls['forward'].isEnabled() and (matte.start_ms,matte.end_ms)==(0,100)
    control.panel.controls['end_ms'].setValue(500)
    original = control.current()
    assert original.range_locked
    control.panel.controls['extract'].click()
    await_gui(lambda: len(page.project.video_tracks) == 2, lambda: control.panel.status.text())
    track = page.project.video_tracks[1]
    clip = track.clips[0]
    cutout = ObjectMask.from_dict(clip.effects[EFFECT_KEY][0])
    assert cutout.id == original.id and cutout.keys == original.keys
    assert clip.id != source.id and clip.transform is not source.transform and not clip.audio_enabled
    assert track.z_index > page.project.video_tracks[0].z_index and not source.effects.get(EFFECT_KEY)
    image = QImage(144,88,QImage.Format_RGBA8888); image.fill(QColor(200,50,40,210))
    result = _picture(image, [cutout], 499)
    assert result.pixelColor(35,35).alpha()==210 and result.pixelColor(2,2).alpha()==0
    assert _picture(image, [cutout],500).pixelColor(35,35).alpha()==210
    assert (clip.timeline_in_ms, clip.timeline_out_ms) == (0, duration)
    assert (clip.source_in_ms, clip.source_out_ms) == (0, duration)
    assert clip.asset_id != source.asset_id
    assert page.undo_stack.index() == start+3
    page.undo_stack.undo()
    assert len(page.project.video_tracks)==1 and ObjectMask.from_dict(source.effects[EFFECT_KEY][0]) == original
    page.undo_stack.redo()
    assert page.project.video_tracks[1].id == track.id


@pytest.mark.parametrize('curve,quarter', [('linear',.25),('ease-in',.0625),('ease-out',.4375),('ease-in-out',.125)])
def test_independent_source_keys_exact_easing_and_transition_opacity(curve,quarter):
    from twobyteasr.studio.video_keyframe_editor import MOTION, sample, sample_layer
    points = [[200,0.,curve],[600,1.,'linear']]
    layer = dict(source_ms=300,effects={MOTION:{'position_x':points,'opacity':points}},
                 transform={'position_y':.8,'opacity':.4},transition_fx={'opacity':.4})
    sampled = sample_layer(layer)
    assert sampled['transform'] == {'position_x':quarter,'position_y':.8,'opacity':.4*quarter}
    assert layer['transform']=={'position_y':.8,'opacity':.4}
    assert [sample(points,ms,.5) for ms in (150,200,600,900)]==[0.,0.,1.,1.]
    assert sample([[0,'#ffaa00',curve],[100,'#000000','linear']],99,'',hold=True)=='#ffaa00'


def test_editor_gestures_change_preview_and_survive_project_reopen(studio_masks,tmp_path):
    import os
    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtTest import QTest
    from twobyteasr.projects.studio_project_controller import load_project, save_project
    from twobyteasr.studio.video_keyframe_editor import MOTION
    page, control = studio_masks
    track,clip = control.target[:2]
    page._video_clip_selected(track.id,clip.id)
    from twobyteasr.studio.tool_panel_pages import show_keyframe_section
    editor = show_keyframe_section(page)
    assert editor is page.video_keyframe_editor
    assert page.context_drawer.currentIndex() == page.video_transform_tab_index
    await_gui(lambda: editor.isVisible() and editor.ms==0, lambda: (editor.isVisible(),editor.ms))
    assert page.video_clip_controls.isAncestorOf(editor)  # 2026-12-04: a section of the 视频 page
    # 2026-12-04 (user): 位置 and 缩放 are one row each; X and Y are keyed together.
    assert [row.title for row in editor.rows[:4]]==['位置','缩放','旋转','不透明度']
    assert [row.partner.field.key for row in editor.rows[:2]]==['position_y','scale_y']
    editor.diamond.click(); editor.seek(600)
    wide,tall = editor.canvas_size(); want_x,want_y = round(.9*wide)/wide,round(.25*tall)/tall  # the boxes are whole pixels
    editor.value.setValue(want_x*wide); editor.value.editingFinished.emit()
    assert editor.times()==[0,600]
    assert [point[0] for point in clip.effects[MOTION]['position_y']]==[0,600]
    editor.value_y.setValue(want_y*tall); editor.value_y.editingFinished.emit()
    assert clip.effects[MOTION]['position_y'][1][1]==pytest.approx(want_y)
    assert clip.effects[MOTION]['position_x'][1][1]==pytest.approx(want_x)
    editor.prev.click(); assert page.timeline.playhead_ms==0
    editor.ease.setCurrentIndex(editor.ease.findData('ease-in')); editor.change_ease()
    assert page._multitrack_preview_layers(300)[0]['transform']['position_x']==pytest.approx(.5+(want_x-.5)*.25)
    editor.next.click(); assert page.timeline.playhead_ms==600
    # Transform keys are on their own visible position lane. The lower strip
    # is for effects and masks. Dragging a key there used to move the playhead
    # too, but the current transform tool keeps the preview clock in place.
    listing = page.video_motion_list
    listing.refresh(force=True)
    strip = listing.rows['position'].track
    assert editor.motion_hidden and strip.isVisible() and strip.times() == [0, 600]
    assert all(editor.rows[row[1]].group != 'motion' for row in editor.strip.entries if row[0] == 'lane')
    start = QPoint(round(strip.x_of(600)), round(strip.key_y(600)))
    end = QPoint(round(strip.x_of(400)), start.y())
    moved = strip.ms_at(strip.x_of(600) + end.x() - start.x())
    assert 0 < moved < 600
    index = page.undo_stack.index()
    QTest.mousePress(strip, Qt.LeftButton, pos=start)
    QTest.mouseMove(strip, end)
    QTest.mouseRelease(strip, Qt.LeftButton, pos=end)
    assert strip.times() == [0, moved] and page.timeline.playhead_ms == 600
    assert page.undo_stack.index() == index + 1
    assert all([point[0] for point in clip.effects[MOTION][axis]] == [0, moved]
               for axis in ('position_x', 'position_y'))
    page.undo_stack.undo()
    assert strip.times() == [0, 600]
    QTest.mouseClick(strip, Qt.LeftButton, pos=start)
    assert listing.gestures.selection == {('position', 600)} and page.timeline.playhead_ms == 600
    assert page.video_property_keys['position'].toggle()
    assert strip.times() == [0]
    page.undo_stack.undo()
    assert strip.times() == [0, 600]
    # The folded auxiliary strip refreshes when requested. The visible
    # transform lane and both saved axes must already reflect the undo.
    assert all([point[0] for point in clip.effects[MOTION][axis]] == [0, 600]
               for axis in ('position_x', 'position_y'))
    editor.refresh()
    assert editor.times() == [0, 600]
    editor.seek(300)
    if capture := os.getenv('W3B_EDITOR_CAPTURE'):
        await_gui(lambda: editor.strip.width()>150)
        page.repaint(); QTest.qWait(120)
        assert page.screen().grabWindow(int(page.winId())).save(capture)
    saved = load_project(save_project(page.project,tmp_path/'keyed.2byteproj'))
    assert saved.video_tracks[0].clips[0].effects[MOTION]==clip.effects[MOTION]


def test_effect_instance_keys_and_exclusive_interval(studio_masks):
    from twobyteasr.studio.video_keyframe_editor import edit_command, lanes_for, sampled_effects
    page,control = studio_masks
    track,clip = control.target[:2]
    first = dict(instance='first',id='mono',params={'mix':.8},keyframes={'mix':[[0,0],[1,1]]})
    sibling = dict(instance='second',id='mono',params={'mix':.4})
    clip.effects=dict(clip.effects,fxStack=[first,sibling]); rows=lanes_for(clip)
    lane=next(row for row in rows if row.identity=='first' and row.field and row.field.key=='mix')
    assert [point[0] for point in lane.points]==[0,899]
    page.undo_stack.push(edit_command(page.project,track,clip,lane,points=[(200,0.,'ease-out'),(600,1.,'linear')],label='keys'))
    span=next(row for row in rows if row.group=='range' and row.identity=='first')
    page.undo_stack.push(edit_command(page.project,track,clip,span,span=(200,600),label='span'))
    assert sampled_effects(clip.effects,300)['fxStack'][0]['params']['mix']==.4375
    assert sampled_effects(clip.effects,199)['fxStack']==sampled_effects(clip.effects,600)['fxStack']==[sibling]
    page.undo_stack.undo();page.undo_stack.undo();assert clip.effects['fxStack']==[first,sibling]


def test_range_handle_drag_and_real_toolbar_entry(studio_masks,monkeypatch):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from twobyteasr.exports import export_issues as issues
    from twobyteasr.timeline.object_masks import EFFECT_KEY
    page,control = studio_masks
    track,clip = control.target[:2]
    control.set_tool('rect')                    # the default tool is AI 框选 since 2026-12-04
    drag(control,(22,22),(56,48)); control.panel.controls['end_ms'].setValue(500)
    page._video_clip_selected(track.id,clip.id)
    from twobyteasr.studio.tool_panel_pages import show_keyframe_section
    editor = show_keyframe_section(page)
    await_gui(lambda: editor.isVisible() and any(row.mask for row in editor.rows))
    index = next(i for i,row in enumerate(editor.rows) if row.mask)
    strip = editor.strip; height = next(entry[2] for entry in strip.entries if entry[0]=='lane' and entry[1]==index)+20
    editor.scroll.ensureVisible(strip.label_width,height)
    def point(ms): return QPoint(round(strip.coordinate(ms)),height)
    before = ObjectMask.from_dict(clip.effects[EFFECT_KEY][0]); undo = page.undo_stack.index()
    moved = strip.stamp(point(700).x(),out=True)
    QTest.mousePress(strip,Qt.LeftButton,pos=point(500)); QTest.mouseMove(strip,point(700)); QTest.mouseRelease(strip,Qt.LeftButton,pos=point(700))
    after = ObjectMask.from_dict(clip.effects[EFFECT_KEY][0]); assert after.end_ms==moved and after.keys==before.keys
    assert page.undo_stack.index()==undo+1
    page.undo_stack.undo(); assert ObjectMask.from_dict(clip.effects[EFFECT_KEY][0])==before
    monkeypatch.setattr(issues,'export_issues',lambda *args,**kwargs: [])
    page.studio_render_button.click()
    assert page.export_workspace is not None and "_job" not in vars(page.export_workspace)
    page._close_export_workspace()


def test_native_export_moves_alpha_over_text_only_inside_range(studio_masks,tmp_path,monkeypatch):
    import av
    import shutil
    from pathlib import Path
    from PySide6.QtGui import QColor, QImage
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.exports.video_export import capture_video_graph
    from twobyteasr.studio.object_mask_ui import _picture
    from twobyteasr.studio.video_keyframe_editor import MOTION
    from twobyteasr.system.platform_media import ffmpeg_tool
    from twobyteasr.timeline.object_masks import EFFECT_KEY, extract_command
    from .test_w2e_object_mask_and_tracking import moving_scene
    ffmpeg = ffmpeg_tool() if ffmpeg_tool().is_file() else shutil.which('ffmpeg')
    probe = shutil.which('ffprobe')
    if not ffmpeg or not (ffmpeg_tool('ffprobe').is_file() or probe): pytest.skip('FFmpeg and FFprobe required for decoded export pixels')
    if not ffmpeg_tool('ffprobe').is_file():
        binary = ffmpeg_tool('ffprobe',root=tmp_path/'install'); binary.parent.mkdir(parents=True)
        try: binary.hardlink_to(probe)
        except OSError: shutil.copy2(probe,binary)
        monkeypatch.setenv('2BYTEASR_INSTALL_ROOT',str(tmp_path/'install'))
    page,control = studio_masks
    track,clip,asset = control.target
    mask = replace(ObjectMask.new(200,Shape.box('rect',(.17,.2,.52,.65)),500),use='replace',replacement_color='#da0895')
    image = QImage(144,88,QImage.Format_RGBA8888); image.fill(QColor('blue'))
    assert _picture(image,[mask],200).pixelColor(45,38).name()=='#da0895'
    assert _picture(image,[mask],500).pixelColor(45,38).name()=='#0000ff'
    clip.effects = {EFFECT_KEY:[mask.to_dict()]}
    command,_,_ = extract_command(page.project,track.id,clip.id,mask.id)
    page.undo_stack.push(command)
    cut = page.project.video_tracks[1].clips[0]
    # 2026-12-04: a cut-out layer starts under the captions; 「文字在前景后」 is what this test exports.
    assert cut.effects[EFFECT_KEY][0]['above_text'] is False
    cut.effects = dict(cut.effects,**{EFFECT_KEY:[dict(cut.effects[EFFECT_KEY][0],above_text=True)],
                                      MOTION:{'position_x':[[200,.5,'linear'],[400,.75,'linear']]}})
    ass = tmp_path/'overlay.ass'
    ass.write_text('[Script Info]\nScriptType: v4.00+\nPlayResX: 144\nPlayResY: 88\n'
        '[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n'
        'Style: Default,Arial,20,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1\n'
        '[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n'
        r'Dialogue: 0,0:00:00.00,0:00:00.90,Default,,0,0,0,,{\an7\pos(0,0)\bord0\shad0\p1}m 0 0 l 144 0 144 88 0 88{\p0}'+'\n',encoding='utf8')
    job = RenderJob(asset.canonical_source,str(ass),str(tmp_path/'final.mp4'),
        RenderSettings(encoder='libx264',preset='ultrafast',width=144,height=88,fps=10,audio_codec='none',quality=12),
        start_seconds=.1,duration_seconds=.5,video_graph=capture_video_graph(page.project))
    final = run_render_job(ffmpeg,job)
    for path,tolerance in [(final,25)]:
        with av.open(str(path)) as container:
            frames = [frame.to_ndarray(format='rgb24') for frame in container.decode(video=0)]
        assert len(frames)==5 and all(frame[6,6].min()>245 for frame in frames)
        assert frames[0][38,45].min()>245 and frames[4][42,90].min()>245
        for index,x,y,original_x in [(1,45,38,45),(2,69,40,51),(3,90,42,54)]:
            np.testing.assert_allclose(frames[index][y,x],moving_scene(index+1)[0][y,original_x],atol=tolerance)
        assert frames[3][42,36].min()>245
