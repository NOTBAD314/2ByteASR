import pytest
from PySide6.QtWidgets import QApplication
from .test_studio_portrait_layout import project,page_for,scene
from twobyteasr.studio import project_canvas
from twobyteasr.timeline.object_masks import ObjectMask


@pytest.fixture(scope='module',autouse=True)
def app():
    yield QApplication.instance() or QApplication([])


def test_one_track():
    page=page_for(project())
    p=page.project
    before=project_canvas._layout_state(p)
    project_canvas.apply_layout(page,'9:16','dual',host=(.75,.75,1,1))
    clip=p.video_tracks[0].clips[0]
    assert len(p.video_tracks)==len(p.video_tracks[0].clips)==1
    assert ObjectMask.from_dict(clip.effects['object_masks'][0]).id==clip.effects['dual_view']['mask']
    page.undo_stack.undo()
    assert project_canvas._layout_state(p)==before


@pytest.mark.parametrize('bad',[None,(0,0,0,0),(-.2,.1,.2,.4),(.2,.4,1,1.1)])
def test_invalid(bad):
    page=page_for(project())
    before=project_canvas._layout_state(page.project)
    with pytest.raises(ValueError):
        project_canvas.apply_layout(page,'9:16','dual',host=bad)
    assert project_canvas._layout_state(page.project)==before and not page.undo_stack.count()

def test_motion():
    import numpy as np
    from twobyteasr.caption_style.dual_view import motion_region
    a=np.zeros((180,320,3),np.uint8)
    b=a.copy()
    b[100:170,250:310]=220
    assert motion_region([a,b,a])[0]>.7
    assert motion_region([a,a+220]) is None
    assert motion_region([a,a]) is None


def test_bad_mask_and_edit():
    from twobyteasr.caption_style.dual_view import parameters
    page=page_for(project())
    project_canvas.apply_layout(page,'9:16','dual',host=(0,0,.3,.3))
    e=page.project.video_tracks[0].clips[0].effects
    e['object_masks'][0]['keys'][0]['shape']['coords']=[.7,.7,1,1]
    assert parameters(e,(1920,1080),0)['views'][1]['source'][0]==1344
    e['object_masks']=[]
    with pytest.raises(ValueError):
        parameters(e,(1920,1080),0)


def test_failure(monkeypatch):
    page=page_for(project())
    before=project_canvas._layout_state(page.project)
    def fault(*args):
        raise RuntimeError('injected')
    from twobyteasr.caption_style import dual_view
    monkeypatch.setattr(dual_view,'bind',fault)
    with pytest.raises(RuntimeError,match='injected'):
        project_canvas.apply_layout(page,'9:16','dual',host=(0,0,.2,.2))
    assert before==project_canvas._layout_state(page.project)

@pytest.mark.parametrize('corner',['br','tl','tr','bl'])
def test_studio_dual(tmp_path,corner):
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

    folder=folder/corner
    folder.mkdir()
    from PIL import Image,ImageDraw,ImageOps
    from twobyteasr.system.processes import run_hidden_subprocess
    from twobyteasr.caption_style.dual_view import parameters
    from twobyteasr.caption_style.collision_layout import project_layout_schedule
    from twobyteasr.caption_style.bilingual_layout import project_display_cues
    from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
    import numpy as np
    ffmpeg=Path(__file__).parents[1]/'tools/ffmpeg/bin/ffmpeg.exe'
    movie=folder/'corner.mp4'
    scene(tmp_path/'game.png')
    game=Image.open(tmp_path/'game.png')
    host=game.crop((680,120,1240,680)).resize((400,400))
    x,y=(1520 if corner[1]=='r' else 0),(680 if corner[0]=='b' else 0)
    for i in range(6):
        im=game.copy() if i<3 else ImageOps.invert(game)
        im.paste(host,(x,y))
        draw=ImageDraw.Draw(im)
        draw.rectangle((x,y,x+399,y+399),outline='#00ff80',width=10)
        draw.ellipse((x+100+i*24,y+300,x+220+i*24,y+365),fill='#1341ad')
        im.save(tmp_path/f'cut{i}.png')
    run_hidden_subprocess([str(ffmpeg),'-loglevel','error','-framerate','2','-i',str(tmp_path/'cut%d.png'),
        '-r','24','-c:v','libx264','-threads','2','-pix_fmt','yuv420p','-an',str(movie)],check=True,timeout=30,purpose='corner camera fixture')
    p=project(movie)
    p.media_pool[0].video_metadata.update(has_video=True,has_audio=False)
    p.video_tracks[0].clips[0].audio_enabled=False
    p.cues[0].text='這座山的另一邊，藏著我們要找的秘密。'
    p.studio_state['bilingual_mode']=True
    p.generation_metadata['translations']={'a':'Look beyond the ridge for a secret.'}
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

        from PySide6.QtCore import QPoint
        base=page.undo_stack.index()
        if corner=='tl':
            button.menu().actions()[1].menu().actions()[2].trigger()
        else:
            (page.host_auto_action if corner=='br' else page.host_select_action).trigger()
        QTest.qWait(150)
        picker=page.host_picker
        assert picker.isVisible()
        print('auto suggestion',picker.box,flush=True)
        if corner=='br':
            assert picker.box is not None and picker.box[0]>.7 and picker.box[1]>.6
        area=picker.area()
        def point(px,py):
            return QPoint(round(area.x()+px*area.width()/1920),round(area.y()+py*area.height()/1080))
        if corner=='br':
            assert abs(picker.box[1]-680/1080)<.04
        else:
            QTest.mousePress(picker,Qt.LeftButton,pos=point(x+2,y+2))
            QTest.mouseMove(picker,point(x+397,y+397))
            QTest.mouseRelease(picker,Qt.LeftButton,pos=point(x+397,y+397))
        picker.grab().save(str(folder/'selection.png'))
        print('selected',corner,picker.box,flush=True)
        print('revision',getattr(page.project._studio_state_runtime,'revision',None),flush=True)
        QTest.mouseClick(picker.confirm,Qt.LeftButton)
        print(page.save_state.text(),flush=True)
        QTest.qWait(1200)
        assert page.undo_stack.index()==base+1, page.canvas_layout_button.accessibleDescription()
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

        assert len(reopened.video_tracks)==len(reopened.video_tracks[0].clips)==1
        effects=reopened.video_tracks[0].clips[0].effects
        spec=parameters(effects,(1920,1080),600)
        (folder/'views.json').write_text(json.dumps(spec))
        rows=project_display_cues(reopened)
        assert len(rows)==2
        texts=[build_visual_cue_snapshot(reopened,c.id,resolved_cue=c).text for c in rows]
        assert any(chr(10) in t for t in texts)
        assert len(project_layout_schedule(reopened))==2
        later=save_project_frame(export_project_snapshot(reopened),graph,2200,folder,'cut',
            ffmpeg=ffmpeg,require_video_frame=True)
        def measure(path,caption=True):
            pic=np.asarray(Image.open(path).convert('RGB'),dtype=float)
            h,w=pic.shape[:2]
            yy=np.arange(h)[:,None]/h
            mask=(pic[:,:,0]>205)&(pic[:,:,1]>145)&(pic[:,:,1]<210)&(pic[:,:,2]<170)&(yy>.64)
            ys,xs=np.where(mask)
            assert len(xs)>h*w*.01
            values=[xs.mean()/w,ys.mean()/h]
            if caption:
                ys,xs=np.where((pic.min(axis=2)>175)&(yy>.36)&(yy<.64))
                assert len(xs)>10
                values+=[xs.min()/w,xs.max()/w,ys.min()/h,ys.max()/h]
            return values
        result={'output':measure(output['path']),'cut':measure(later['path'],False),'texts':texts}
        assert max(abs(a-b) for a,b in zip(result['output'],result['cut']))<.015
        if (folder/'preview.png').exists():
            result['preview']=measure(folder/'preview.png')
            result['max_error']=max(abs(a-b) for a,b in zip(result['preview'],result['output']))
        print(result,flush=True)
        (folder/'metrics.json').write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
        assert result.get('max_error',0)<.025
        if QApplication.platformName()=='windows':
            page._seek(2.2)
            QTest.qWait(1800)
            snap=folder/'cut-preview.png'
            page.video.controller.screenshot_to_file(str(snap),mode='window')
            for i in range(50):
                QTest.qWait(100)
                if snap.exists():break
            def game(path):
                pic=np.asarray(Image.open(path).convert('RGB'),dtype=float)
                h,w=pic.shape[:2]
                return float(pic[int(.09*h):int(.25*h),int(.34*w):int(.66*w)].mean())
            result['game']=[game(folder/'preview.png'),game(output['path']),game(snap),game(later['path'])]
            result['cut_preview']=measure(snap,False)
            (folder/'metrics.json').write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')
            a,b,c,d=result['game']
            assert abs(a-c)>30 and max(abs(a-b),abs(c-d))<12,(a,b,c,d)
            assert max(abs(a-b) for a,b in zip(result['cut_preview'],result['cut']))<.025
        page.undo_stack.undo()
        assert project_canvas.canvas_size(page.project)==(1920,1080)
        assert 'dual_view' not in page.project.video_tracks[0].clips[0].effects
        assert not page.project.video_tracks[0].clips[0].effects.get('object_masks')
        page.undo_stack.redo()
        assert page.project.video_tracks[0].clips[0].effects['dual_view']==effects['dual_view']
        (folder/'receipt.json').write_text(json.dumps(dict(platform=QApplication.platformName(),
            visible=button.isVisible(),button=button.text(),output=str(output['path']),
            undo=True,redo=True,reopened=True),ensure_ascii=False),encoding='utf8')
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        QApplication.processEvents()
