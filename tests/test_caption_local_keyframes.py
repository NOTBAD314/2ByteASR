import pytest
from twobyteasr.caption_style.caption_keyframes import layer, sampled


def test_caption_canvas_keys_follow_time_and_undo(tmp_path):
    from tests.test_motion_workflow_ui import make_page,close
    from twobyteasr.rendering.ass_compiler import compile_ass
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    app,page = make_page(tmp_path)
    try:
        page.style_scope.setCurrentIndex(page.style_scope.findData('current'))
        panel = page.caption_transform_panel
        page.select_cue('a')
        page.timeline.set_playhead(0)
        panel.refresh()
        for key in ('position_x','scale_x'):
            panel.key_buttons[key].toggle()
        page.timeline.set_playhead(1000)
        before = page.undo_stack.index()
        page._position_overlay_interaction_started()
        page._position_overlay_moved(390,510)
        page._finish_position_overlay_interaction()
        assert page.undo_stack.index() == before+1
        cue = page.project.cues[0]
        def curves(): return layer(cue,'original')['keyframes']
        assert curves()['position_x'][1] == [1000,390,'linear']
        page.undo_stack.undo()
        assert len(curves()['position_x']) == 1
        page.undo_stack.redo()
        panel.controls['scale_x'].setValue(74)
        assert curves()['scale_y'][-1][1] == pytest.approx(74)
        editor = panel.key_editor
        editor.selection = {('position_x',1000),('position_y',1000)}
        editor.change('copy')
        editor.change('move',-100)
        assert curves()['position_x'][-1][0] == 900
        editor.change('paste')
        assert curves()['position_x'][-1][0] == 1000
        editor.change('delete')
        assert curves()['position_x'][-1][0] == 900
        assert layer(cue,'translation') == {}
        first = curves()['position_x'][0][1]
        cue.start_ms += 120
        cue.end_ms += 120
        from twobyteasr.caption_style.caption_keyframes import shown
        assert shown(cue,'original',{},570)['position_x'] == pytest.approx((first+390)/2)
        snapshot = build_visual_cue_snapshot(page.project,cue.id)
        assert snapshot.caption_keys['position_x'][-1][0] == 900
        ass = compile_ass(page.project,frame_rate=60)
        assert ass.count('Dialogue:') >= 50
    finally:
        close(page)

@pytest.mark.parametrize('ease,quarter',[('linear',.25),('ease-in',.0625),('ease-out',.4375),
                                        ('ease-in-out',.125),('hold',0.),('bezier:0,0,1,1',.25)])
def test_caption_easing_and_independent_language_roundtrip(tmp_path,ease,quarter):
    from twobyteasr.projects.studio_project import StudioCue,StudioMedia,SubtitleProject,load_project,save_project
    from twobyteasr.caption_style.caption_layer_transform import materialize_layer
    keys = {'opacity':[[0,0.,ease],[1000,1.,'linear']]}
    cue = StudioCue('c',700,1700,'原文',transform={'position_x':44,'language_layers':{
        'original':{'position_x':111},'translation':{'keyframes':keys}}})
    project=SubtitleProject(media=StudioMedia('video.mp4', duration_ms=2000),cues=[cue])
    restored=load_project(save_project(project,tmp_path/'keyed.2byteproj')).cues[0]
    assert restored.transform == cue.transform
    assert materialize_layer(restored,'original').transform['position_x'] == 111
    tr=materialize_layer(restored,'translation').transform
    assert sampled({},tr['caption_keys'],250)['opacity'] == pytest.approx(quarter)
    assert 'caption_keys' not in materialize_layer(restored,'original').transform


def test_native_transform_keeps_existing_fade_and_timed_clip_clock():
    from twobyteasr.rendering.ass_caption_keys import _shift_event_clock
    content = r'{\fad(200,100)\t(0,400,1.5,\clip(0,0,100,150))\t(\frz20)}text'
    assert _shift_event_clock(content,100,1000) == (
        r'{\fade(255,0,255,-100,100,800,900)\t(-100,300,1.5,\clip(0,0,100,150))\t(-100,900,\frz20)}text')
