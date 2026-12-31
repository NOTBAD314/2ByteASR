from pathlib import Path
import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QImage
from twobyteasr.exports.frame_export import save_project_frame,safe_frame_name
from twobyteasr.projects.studio_project import SubtitleProject,StudioMedia,StudioCue
from twobyteasr.exports.video_export import capture_video_graph
from twobyteasr.exports.export_timeline import export_project_snapshot
from twobyteasr.system.processes import run_hidden_subprocess

FFMPEG=Path(__file__).resolve().parents[1]/'tools/ffmpeg/bin/ffmpeg.exe'


def test_exact_frame_unique_outputs_and_caption_option(tmp_path):
    app=QApplication.instance() or QApplication([])
    media=tmp_path/'frames.mkv'
    run_hidden_subprocess([str(FFMPEG),'-v','error','-f','lavfi','-i','testsrc2=s=640x360:r=25:d=2',
        '-c:v','ffv1',str(media)],check=True,timeout=20,purpose='frame export integration fixture')
    p=SubtitleProject(media=StudioMedia(str(media),duration_ms=2000,width=640,height=360),
        cues=[StudioCue('a',400,950,'保存指定帧')]);p.validate()
    frozen=export_project_snapshot(p);graph=capture_video_graph(p)
    a=save_project_frame(frozen,graph,777,tmp_path,'CON',subtitles=False,ffmpeg=FFMPEG)
    b=save_project_frame(frozen,graph,777,tmp_path,'CON',subtitles=True,ffmpeg=FFMPEG)
    assert a['decode'][0]['frame_seconds']<=.777<a['decode'][0]['next_seconds']
    assert a['path']!=b['path'] and (a['width'],a['height'])==(640,360)
    assert QImage(a['path'])!=QImage(b['path'])
    assert QImage(a['path']).width()==640
    with pytest.raises(ValueError):save_project_frame(frozen,graph,2000,tmp_path,'end',ffmpeg=FFMPEG)
    with pytest.raises(OSError):save_project_frame(frozen,graph,100,tmp_path/'missing','bad',ffmpeg=FFMPEG)
    assert safe_frame_name('a:b?',777).startswith('a_b_')


def test_frame_composes_layers_visibility_and_trim_rate(tmp_path):
    from twobyteasr.projects.studio_project import VideoTransform
    from twobyteasr.timeline.studio_media_pool import add_media_asset,create_video_track,add_video_clip
    app=QApplication.instance() or QApplication([])
    paths=[]
    for color in ('red','blue','lime'):
        path=tmp_path/(color+'.mkv')
        run_hidden_subprocess([str(FFMPEG),'-v','error','-f','lavfi','-i',
            f'color={color}:s=320x180:r=25:d=2','-c:v','ffv1',str(path)],check=True,timeout=20,purpose='frame layer fixture')
        paths.append(path)
    p=SubtitleProject(media=StudioMedia(str(paths[0]),duration_ms=2000,width=320,height=180));p.validate()
    for i,path in enumerate(paths[1:]):
        asset=add_media_asset(p,path,duration_ms=2000,video_metadata={'has_video':True,'width':320,'height':180})
        track=create_video_track(p,f'V{i+2}')
        clip=add_video_clip(p,track.id,asset.asset_id,source_in_ms=200,source_out_ms=1800,timeline_in_ms=400)
        clip.playback_rate=2.;clip.timeline_out_ms=1200
        clip.transform=VideoTransform(scale_x=.5,scale_y=.5,position_x=.25 if i==0 else .75)
        track.enabled=i==0
    result=save_project_frame(export_project_snapshot(p),capture_video_graph(p),500,tmp_path,'layers',subtitles=False,extension='jpg',ffmpeg=FFMPEG)
    image=QImage(result['path'])
    assert result['path'].endswith('.jpg') and len(result['decode'])==2
    assert abs(result['decode'][1]['source_seconds']-.4)<1e-9
    assert image.pixelColor(80,90).blue()>230
    assert image.pixelColor(240,90).red()>230


@pytest.mark.parametrize('look,milliseconds,check',[
    (None,1500,'dissolve'),(None,1250,'quarter'),
    (dict(id='push',direction='left'),1500,'split'),(dict(id='flash'),1500,'white'),
])
def test_frame_inside_a_seam_draws_the_transition(tmp_path,look,milliseconds,check):
    # Same edit as the export check: red 0–1.5 s cut to blue, 1 s seam
    # 1.0–2.0 s. Without the transition only one clip covers each instant.
    from twobyteasr.projects.studio_project import VideoClip
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.studio_media_pool import sync_linked_av_contract
    from twobyteasr.timeline.studio_transitions import set_transition
    app=QApplication.instance() or QApplication([])
    source=tmp_path/'red then blue.mkv'
    run_hidden_subprocess([str(FFMPEG),'-v','error','-y','-f','lavfi','-i','color=red:s=160x90:r=10:d=2',
        '-f','lavfi','-i','color=blue:s=160x90:r=10:d=2','-filter_complex','[0][1]concat=n=2:v=1',
        '-c:v','ffv1',str(source)],check=True,timeout=20,purpose='frame transition fixture')
    p=SubtitleProject(media=StudioMedia(str(source),duration_ms=4000,width=160,height=90));p.validate()
    asset=p.media_pool[0];asset.offline=False
    asset.video_metadata=dict(asset.video_metadata or {},width=160,height=90,has_video=True,fps=10)
    p.video_tracks[0].clips=[VideoClip('red',asset.asset_id,0,1500,0,1500),
                             VideoClip('blue',asset.asset_id,2500,4000,1500,3000)]
    p.video_tracks[0].locked=False;sequence_of(p).video_track_locked=False
    sync_linked_av_contract(p)
    set_transition(p,'video',p.video_tracks[0].id,'red','blue',duration_ms=1000,look=look)
    result=save_project_frame(export_project_snapshot(p),capture_video_graph(p),milliseconds,tmp_path,'seam',
                              subtitles=False,ffmpeg=FFMPEG)
    assert sorted(r['clip_id'] for r in result['decode'])==['blue','red']
    image=QImage(result['path'])
    left,middle,right=image.pixelColor(20,45),image.pixelColor(80,45),image.pixelColor(140,45)
    if check=='dissolve':
        assert abs(middle.red()-128)<=6 and abs(middle.blue()-128)<=6
    elif check=='quarter':
        # Before the cut: the incoming clip is already a quarter in.
        assert abs(middle.red()-191)<=6 and abs(middle.blue()-64)<=6
    elif check=='split':
        assert left.red()>200 and left.blue()<40 and right.blue()>200 and right.red()<40
    else:
        assert min(middle.red(),middle.green(),middle.blue())>240


def _photo(path):
    """A picture with the noise of a real photo: FFmpeg opens such a JPG with a reader that cannot seek."""
    import numpy as np
    from PIL import Image
    Image.fromarray(np.random.default_rng(7).integers(0, 255, (300, 400, 3), np.uint8)).save(path, quality=92)
    return path


def _film_and_photo(tmp_path, name, effects):
    from twobyteasr.timeline.studio_media_pool import add_media_asset, add_video_clip, create_video_track
    QApplication.instance() or QApplication([])
    film = tmp_path/'film.mkv'
    run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-f', 'lavfi', '-i', 'color=red:s=320x180:r=25:d=2',
        '-c:v', 'ffv1', str(film)], check=True, timeout=20, purpose='frame photo fixture')
    project = SubtitleProject(media=StudioMedia(str(film), duration_ms=2000, width=320, height=180))
    project.validate()
    asset = add_media_asset(project, _photo(tmp_path/name), duration_ms=5000,
                            video_metadata={'has_video': True, 'width': 400, 'height': 300})
    track = create_video_track(project, 'V2')
    clip = add_video_clip(project, track.id, asset.asset_id, source_in_ms=0, source_out_ms=1500, timeline_in_ms=0)
    clip.effects = effects
    return project


@pytest.mark.parametrize('name', ['photo.jpg', 'photo.png', 'photo.webp', 'photo.bmp'])
@pytest.mark.parametrize('milliseconds', [0, 777])
def test_a_photo_with_an_effect_is_in_the_saved_frame(tmp_path, name, milliseconds):
    project = _film_and_photo(tmp_path, name, {'crop': {'left': 10., 'top': 10., 'right': 10., 'bottom': 10.}})
    saved = save_project_frame(export_project_snapshot(project), capture_video_graph(project), milliseconds, tmp_path,
                               'photo', subtitles=False, ffmpeg=FFMPEG)
    middle = QImage(saved['path']).copy(140, 70, 40, 40)
    red = [middle.pixelColor(x, y).red() - middle.pixelColor(x, y).green() for x in range(40) for y in range(40)]
    assert abs(sum(red)/len(red)) < 40          # the noise of the photo, not the film's red under it


def test_a_frame_with_an_effect_is_saved_in_a_project_with_a_transition(tmp_path):
    from twobyteasr.timeline.studio_media_pool import add_video_clip
    from twobyteasr.timeline.studio_transitions import set_transition
    project = _film_and_photo(tmp_path, 'photo.png', {'crop': {'left': 10., 'top': 0., 'right': 0., 'bottom': 0.}})
    track = project.video_tracks[-1]
    first = track.clips[0]
    first.source_out_ms = first.timeline_out_ms = 700
    second = add_video_clip(project, track.id, first.asset_id, source_in_ms=700, source_out_ms=1500, timeline_in_ms=700)
    set_transition(project, 'video', track.id, first.id, second.id, duration_ms=200)
    saved = save_project_frame(export_project_snapshot(project), capture_video_graph(project), 300, tmp_path,
                               'seam', subtitles=False, ffmpeg=FFMPEG)
    assert QImage(saved['path']).width() == 320


def _photo_alone(tmp_path, name, out_ms):
    """A two second film with a photo above it that ends at ``out_ms``; no effect anywhere."""
    project = _film_and_photo(tmp_path, name, {})
    clip = project.video_tracks[-1].clips[0]
    clip.source_out_ms = clip.timeline_out_ms = out_ms
    return project


def test_a_photo_is_in_the_saved_frame_late_in_its_clip(tmp_path):
    """2026-12-12: from ten seconds on the film reader seeks, and FFmpeg cannot seek in most JPG files."""
    project = _photo_alone(tmp_path, 'photo.jpg', 20000)
    for milliseconds in (500, 11000):
        saved = save_project_frame(export_project_snapshot(project), capture_video_graph(project), milliseconds, tmp_path,
                                   'late', subtitles=False, ffmpeg=FFMPEG)
        middle = QImage(saved['path']).copy(140, 70, 40, 40)
        red = [middle.pixelColor(x, y).red() - middle.pixelColor(x, y).green() for x in range(40) for y in range(40)]
        assert abs(sum(red)/len(red)) < 40


@pytest.mark.parametrize('name', ['photo.jpg', 'photo.png'])
def test_a_film_whose_photo_outlasts_the_video_can_be_exported(tmp_path, name):
    """2026-12-12: with a picture as the lowest layer the export ended with KeyError 'source_opaque'."""
    from twobyteasr.exports.studio_render import RenderJob, RenderSettings, run_render_job
    from twobyteasr.rendering.ass_compiler import compile_ass
    project = _photo_alone(tmp_path, name, 3000)
    ass = tmp_path/'empty.ass'
    ass.write_text(compile_ass(project), encoding='utf-8-sig')
    made = run_render_job(FFMPEG, RenderJob(str(project.media.path), str(ass), str(tmp_path/'made.mkv'),
        RenderSettings(container='mkv', encoder='libx264', preset='ultrafast', audio_codec='none', fps=10, quality=0,
                       pixel_format='yuv444p'), start_seconds=1.5, duration_seconds=1., video_graph=capture_video_graph(project)))
    last = tmp_path/'last.png'
    run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-y', '-ss', '0.8', '-i', str(made), '-frames:v', '1', str(last)],
                          check=True, timeout=20, purpose='photo film pixels')
    middle = QImage(str(last)).copy(140, 70, 40, 40)
    seen = [middle.pixelColor(x, y).lightness() for x in range(40) for y in range(40)]
    assert max(seen)-min(seen) > 60                 # the photo's noise, not black


def test_a_white_caption_is_white_in_the_saved_frame(tmp_path):
    """The ASS of a film names the TV matrix; on this RGB picture that made white 235, so a saved frame had grey captions."""
    import numpy as np
    QApplication.instance() or QApplication([])
    media = tmp_path/'black.mkv'
    run_hidden_subprocess([str(FFMPEG), '-v', 'error', '-f', 'lavfi', '-i', 'color=black:s=640x360:r=25:d=2', '-c:v', 'ffv1', str(media)],
                          check=True, timeout=20, purpose='frame caption colour fixture')
    project = SubtitleProject(media=StudioMedia(str(media), duration_ms=2000, width=640, height=360), cues=[StudioCue('a', 400, 950, '白字')])
    project.validate()
    saved = save_project_frame(export_project_snapshot(project), capture_video_graph(project), 777, tmp_path, 'white', ffmpeg=FFMPEG)
    image = QImage(saved['path']).convertToFormat(QImage.Format.Format_RGB888)
    rows = np.frombuffer(image.constBits(), np.uint8).reshape(image.height(), image.bytesPerLine())[:, :image.width()*3]
    assert rows.reshape(image.height(), image.width(), 3).min(axis=2).max() >= 250
