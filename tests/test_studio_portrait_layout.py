import pytest
from PySide6.QtWidgets import QApplication
from twobyteasr.projects.studio_project import StudioMedia, SubtitleProject, StudioCue, SubtitleStyle
from twobyteasr.studio import project_canvas


@pytest.fixture(scope='module',autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def project(path='fixture.png'):
    p = SubtitleProject(media=StudioMedia(str(path),width=1920,height=1080,duration_ms=3000),
        styles=[SubtitleStyle('default','Base',font_family='Microsoft YaHei',font_size=44,shadow=0)],
        cues=[StudioCue('a',0,1800,'這一行必須按照真實中文字形自動換行，並且保留原有文字與時間。')],
        render_settings={'_cue_domain':'timeline'})
    p.validate()
    return p


def test_entry():
    assert callable(project_canvas.install_layout)

def page_for(p):
    from types import SimpleNamespace
    from PySide6.QtGui import QUndoStack
    return SimpleNamespace(project=p,undo_stack=QUndoStack(),_changed=lambda:None)


@pytest.mark.parametrize('ratio,size',[('9:16',(1080,1920)),('16:9',(1920,1080)),('1:1',(1080,1080)),('4:5',(1080,1350))])
def test_roundtrip(tmp_path,ratio,size):
    from twobyteasr.projects.studio_project import save_project,load_project
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    from twobyteasr.caption_style.collision_layout import ProjectCollisionLayout,project_layout_schedule
    from twobyteasr.exports.export_timeline import export_project_snapshot
    p = project()
    page = page_for(p)
    original = p.cues[0].text
    before = project_canvas._layout_state(p)
    project_canvas.apply_layout(page,ratio)
    assert project_canvas.canvas_size(p) == size
    assert page.undo_stack.count()==1
    snap = build_visual_cue_snapshot(p,'a')
    assert snap.font_size == 44
    if ratio == '9:16':
        assert '\n' in snap.text
    assert snap.text.replace('\n','') == original
    saved = tmp_path/'saved.2byteproj'
    save_project(p,saved)
    reopened = load_project(saved)
    assert project_canvas.canvas_size(reopened) == size
    assert (reopened.media.width,reopened.media.height) == size
    assert reopened.media_pool[0].video_metadata['width']==1920
    expected=ProjectCollisionLayout().for_cues(p,p.cues,object()).offsets
    out=export_project_snapshot(reopened,width=size[0],height=size[1])
    assert project_layout_schedule(out)['a'][0][2] == pytest.approx(expected['a'])
    page.undo_stack.undo()
    assert project_canvas._layout_state(p)==before
    page.undo_stack.redo()
    assert project_canvas.canvas_size(p)==size


def test_crowded_and_locked():
    p=project()
    page=page_for(p)
    p.cues[0].transform.update(position_locked=True,position_y=1)
    before=project_canvas._layout_state(p)
    with pytest.raises(ValueError,match='锁定'):
        project_canvas.apply_layout(page,'9:16')
    assert page.undo_stack.count()==0 and project_canvas._layout_state(p)==before
    p.cues[0].transform.clear()
    p.cues[0].text='超长内容不可硬缩'*100
    with pytest.raises(ValueError,match='拆句'):
        project_canvas.apply_layout(page,'9:16')
    assert not page.undo_stack.count()


def test_mask_cut():
    from twobyteasr.timeline.object_masks import ObjectMask,Shape,Key
    from twobyteasr.caption_style.canvas_flow import protected_boxes
    from twobyteasr.caption_style.collision_layout import canvas_layout,visual_bounds,shifted_snapshot
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    from dataclasses import replace
    p=project()
    p.cues[0].text='主角'
    track=p.video_tracks[0]
    clip=track.clips[0]
    clip.timeline_out_ms=clip.source_out_ms=1800
    track.clips.append(replace(clip,id='cut',source_in_ms=1800,source_out_ms=3000,
        timeline_in_ms=1800,timeline_out_ms=3000,effects={}))
    mask=ObjectMask('speaker',tuple(Key(t,Shape.box('ellipse',(x,.70,x+.14,.98)),t==0)
         for t,x in ((0,.32),(500,.36),(900,.4),(1300,.44),(1799,.48))),end_ms=1800)
    clip.effects['object_masks']=[mask.to_dict()]
    page=page_for(p)
    project_canvas.apply_layout(page,'9:16','follow')
    assert clip.effects['video_keyframes']['position_x'][0][1]!=clip.effects['video_keyframes']['position_x'][-1][1]
    assert not list(protected_boxes(p,1800,3000,608,1080))
    layout=canvas_layout(p)
    s=build_visual_cue_snapshot(p,'a')
    box=visual_bounds(shifted_snapshot(s,layout.offsets['a']))
    assert layout.offsets['a']>100
    assert all(not box.intersects(r) for r in protected_boxes(p,0,1800,s.playres_x,s.playres_y))
    page.undo_stack.undo()
    assert 'video_keyframes' not in clip.effects

def test_bilingual_owners():
    from twobyteasr.caption_style.collision_layout import canvas_layout,visual_bounds,shifted_snapshot
    from twobyteasr.caption_style.bilingual_layout import project_display_cues
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    p=project()
    p.cues.append(StudioCue('b',700,1900,'第二位說話人也必須完整顯示'))
    p.studio_state['bilingual_mode']=True
    p.generation_metadata['translations']={'a':'The first traveler has a long sentence to read.',
                                           'b':'A second voice answers.'}
    p.validate()
    project_canvas.apply_layout(page_for(p),'9:16')
    layout=canvas_layout(p)
    boxes=[]
    for row in project_display_cues(p):
        s=build_visual_cue_snapshot(p,row.id,resolved_cue=row)
        rect=visual_bounds(shifted_snapshot(s,layout.offsets[row.id]))
        assert all(not r.intersects(rect) for r in boxes)
        boxes.append(rect)
    assert len(boxes)==4
    for key in ('a','b'):
        assert layout.offsets[key]==layout.offsets[key+'#tr']


def test_fault_no_partial_mutation(monkeypatch):
    from twobyteasr.caption_style import collision_layout
    p=project()
    page=page_for(p)
    before=project_canvas._layout_state(p)
    def broken(*args):
        raise RuntimeError('measurement failed')
    monkeypatch.setattr(collision_layout,'visual_bounds',broken)
    with pytest.raises(RuntimeError,match='measurement failed'):
        project_canvas.apply_layout(page,'9:16')
    assert before==project_canvas._layout_state(p) and not page.undo_stack.count()


def scene(path):
    from PIL import Image,ImageDraw
    im=Image.new('RGB',(1920,1080))
    draw=ImageDraw.Draw(im)
    for y in range(1080):
        draw.line((0,y,1920,y),(22+y//14,47+y//12,95+y//14))
    draw.ellipse((1030,95,1200,265),fill='#fee3a6')
    for x in range(0,1920,155):
        h=320+(x*77)%360
        draw.polygon([(x-260,900),(x,h),(x+280,900)],fill='#28455a')
        draw.polygon([(x-45,h+95),(x,h),(x+50,h+95),(x+10,h+60)],fill='#abe6e8')
    draw.rectangle((0,849,1920,1080),fill='#142333')
    for x in range(0,1920,80):
        draw.polygon([(x,850),(x+40,849),(x+120,1080),(x+35,1080)],fill='#37505b')
    draw.ellipse((770,390,1150,1010),fill='#b94542')
    draw.ellipse((803,203,1117,555),fill='#3f2939')
    draw.ellipse((827,265,1093,535),fill='#ffbd87')
    draw.pieslice((808,210,1102,390),180,356,fill='#38233d')
    for x in (891,1029):
        draw.ellipse((x-15,365,x+15,407),fill='#131d38')
        draw.ellipse((x-7,368,x+3,381),fill='white')
    draw.arc((906,404,1014,489),0,180,fill='#6b3143',width=8)
    for n in range(3):
        x=745+n*54
        draw.polygon([(x,107),(x-19,83),(x-10,70),(x,77),(x+10,70),(x+19,83)],fill='#ff786e')
    im.save(path)


def test_studio_entry(tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.projects.studio_project import save_project,load_project
    from twobyteasr.timeline.object_masks import ObjectMask,Shape,Key
    from twobyteasr.exports.frame_export import save_project_frame
    from twobyteasr.exports.export_timeline import export_project_snapshot
    from twobyteasr.exports.video_export import capture_video_graph
    from pathlib import Path
    import os,json
    folder=Path(os.getenv('LAYOUT_EVIDENCE',tmp_path))
    image=tmp_path/'scene.png'
    scene(image)
    from twobyteasr.system.processes import run_hidden_subprocess
    ffmpeg=Path(__file__).parents[1]/'tools/ffmpeg/bin/ffmpeg.exe'
    movie=folder/'mountain.mp4'
    run_hidden_subprocess([str(ffmpeg),'-loglevel','error','-loop','1','-i',str(image),'-t','3',
        '-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-an',str(movie)],
        check=True,timeout=25,purpose='isolated canvas synthetic fixture')
    p=project(movie)
    p.media_pool[0].video_metadata.update(has_video=True,has_audio=False)
    p.video_tracks[0].clips[0].audio_enabled=False
    p.cues[0].text='山頂的月亮，照亮回家的路。'
    mask=ObjectMask('person',(Key(0,Shape.box('ellipse',(.416,.18,.584,.515))),),end_ms=3000)
    p.video_tracks[0].clips[0].effects['object_masks']=[mask.to_dict()]
    saved=tmp_path/'landscape.2byteproj'
    save_project(p,saved)
    page=SubtitleStudioPage()
    try:
        page.resize(1680,990)
        page.show()
        page.open_project(saved)
        from time import monotonic
        deadline=monotonic()+50
        button=page.canvas_layout_button
        while monotonic()<deadline and not (page.project and page.project.cues and button.isVisible()
                and not page.canvas_guides._held_back()):
            QTest.qWait(100)
        print('ready',button.isVisible(),page.isVisible(),page.preview_foot_bar.isVisible(),
              page.project is not None, page.canvas_guides._held_back(),flush=True)
        page.grab().save(str(folder/'loaded.png'))
        assert button.isVisible()
        assert page.project and page.project.cues
        page.grab().save(str(folder/'before.png'))
        QTest.mouseClick(button,Qt.LeftButton)
        QTest.qWait(650)
        assert project_canvas.canvas_size(page.project)==(1080,1920),button.accessibleDescription()
        assert page.canvas_guides.safe_canvas
        page.grab().save(str(folder/'after.png'))
        if QApplication.platformName()=='windows':
            from twobyteasr.acceptance.blank_project_audit import _capture
            QTest.qWait(1200)
            assert page.isVisible() and page.windowHandle().isExposed()
            _capture(page,folder/'window.png')
            _capture(page.canvas_guides,folder/'guide-window.png')
            assert page.video.controller is not None
            page.video.controller.screenshot_to_file(str(folder/'preview.png'),mode='window')
            for i in range(50):
                QTest.qWait(100)
                if (folder/'preview.png').exists():break
            assert (folder/'preview.png').is_file()
            print('native geometry',page.video.size(),page.canvas_guides.safe_rect(),flush=True)
        page.canvas_guides.grab().save(str(folder/'guides.png'))
        portrait=folder/'portrait.2byteproj'
        # Ask Studio to save a new copy. Only the file chooser is simulated.
        from unittest.mock import patch
        from PySide6.QtWidgets import QFileDialog
        original = saved.read_bytes()
        completed = []
        page.session.project_path = None
        with patch.object(QFileDialog, 'getSaveFileName', return_value=(str(portrait), '')) as choose:
            page.save(on_finished=lambda path, error: completed.append((path, error)))
        choose.assert_called_once()
        deadline = monotonic() + 30
        while not completed and monotonic() < deadline:
            QTest.qWait(20)
        assert len(completed) == 1, page.save_state.text()
        path, error = completed[0]
        assert error is None, error
        assert Path(path) == page.project_path == portrait and portrait.is_file()
        assert saved.read_bytes() == original
        reopened=load_project(portrait)
        assert project_canvas.canvas_size(reopened)==(1080,1920)
        graph=capture_video_graph(reopened)
        assert (graph['width'],graph['height'])==(1080,1920)
        output=save_project_frame(export_project_snapshot(reopened),graph,600,folder,'portrait',
            ffmpeg=Path(__file__).parents[1]/'tools/ffmpeg/bin/ffmpeg.exe',require_video_frame=True)
        assert output['width']==1080 and output['height']==1920
        from PIL import Image
        import numpy as np
        def marks(path):
            pix=np.array(Image.open(path).convert('RGB'),dtype=float)
            h,w,_=pix.shape
            face=(pix[:,:,0]>210)&(pix[:,:,1]>144)&(pix[:,:,1]<214)&(pix[:,:,2]<170)
            ys,xs=np.where(face)
            assert len(ys)>h*w*.01
            ys2,xs2=np.where((pix.min(axis=2)>180)&(np.arange(h)[:,None]>h*.75))
            assert len(xs2)>10
            return [xs.mean()/w,ys.mean()/h,xs2.min()/w,xs2.max()/w,ys2.min()/h,ys2.max()/h]
        results={'output':marks(output['path'])}
        print(results,flush=True)
        if (folder/'preview.png').is_file():
            results['preview']=marks(folder/'preview.png')
            print(results,flush=True)
            assert max(abs(a-b) for a,b in zip(results['preview'],results['output']))<.025
        (folder/'pixels.json').write_text(json.dumps(results))
        page.undo_stack.undo()
        assert project_canvas.canvas_size(page.project)==(1920,1080)
        assert not page.canvas_guides.safe_canvas
        page.undo_stack.redo()
        assert project_canvas.canvas_size(page.project)==(1080,1920)
        page.selected_cue_id='a'
        button.menu().actions()[-2].trigger()
        assert 'a' in page.project.studio_state['portrait_canvas']['pins']
        button.menu().actions()[-1].trigger()
        assert 'a' not in page.project.studio_state['portrait_canvas']['pins']
        page.undo_stack.undo()
        assert 'a' in page.project.studio_state['portrait_canvas']['pins']
        page.undo_stack.redo()
        if QApplication.platformName()=='windows':
            from twobyteasr.caption_style.portrait_layout import SIZES
            for menu in button.menu().actions()[:4]:
                key=menu.text()
                if key=='9:16':
                    continue
                menu.menu().actions()[0].trigger()
                QTest.qWait(1400)
                assert project_canvas.canvas_size(page.project)==SIZES[key],button.accessibleDescription()
                stem=key.replace(':','x')
                preview=folder/(stem+'-preview.png')
                page.video.controller.screenshot_to_file(str(preview),mode='window')
                for i in range(50):
                    QTest.qWait(100)
                    if preview.is_file():break
                assert preview.is_file()
                assert page.canvas_guides.isVisible()
                page.canvas_guides.grab().save(str(folder/(stem+'-guides.png')))
                still=save_project_frame(export_project_snapshot(page.project),
                    capture_video_graph(page.project),600,folder,stem,ffmpeg=ffmpeg,require_video_frame=True)
                assert (still['width'],still['height'])==SIZES[key]
                results[key]=[marks(preview),marks(still['path'])]
                print(key,results[key],flush=True)
                assert max(abs(a-b) for a,b in zip(*results[key]))<.025
            (folder/'pixels.json').write_text(json.dumps(results))
        (folder/'receipt.json').write_text(json.dumps(dict(platform=QApplication.platformName(),
            visible=button.isVisible(),button=button.text(),output=str(output['path']),
            undo=True,redo=True,reopened=True),ensure_ascii=False),encoding='utf8')
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        QApplication.processEvents()
