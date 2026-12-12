import time
from types import SimpleNamespace as S

from .test_player_recovery_gui import canvas, until
from twobyteasr.playback.studio_mpv import MpvController

AV = -1073741819


def test_all_graphics_routes_crash_leaves_editable_project(canvas, monkeypatch):
    video, first = canvas
    first._process = S(poll=lambda: AV)
    video._media_path = 'film.mp4'
    started = []
    def start(player, *args, **kwargs):
        started.append(getattr(player, 'graphics_level', 0))
        player._process = S(poll=lambda: AV)
    monkeypatch.setattr(MpvController, 'start', start)
    monkeypatch.setattr(MpvController, 'close', lambda self: setattr(self, '_process', None))
    monkeypatch.setattr(video, 'load', lambda *args, **kwargs: None)
    for _ in range(5):
        if not video._request_player_recovery('mpv_process_exited'):
            break
        until(lambda: video._recovery_request is None)
    assert started == [1, 2, 3]
    assert video._preview_edit_only and video._playback_source_dead
    assert not video._graphics_failure_label.isHidden()

def test_second_route_persisted_only_after_new_picture_and_driver_change_invalidates(canvas,tmp_path,monkeypatch):
    from twobyteasr.playback import mpv_graphics as gfx
    video,first=canvas
    card=('AMD','1.0')
    monkeypatch.setattr(gfx,'route_path',lambda ident: tmp_path/('-'.join(ident)+'.level'))
    first._process=S(poll=lambda:AV)
    first.graphics_level=0
    first.graphics_adapter=card
    # One previous incident on the same adapter/mode; the canvas observes the second.
    assert not gfx.record_crash(card,0)
    video._media_path='film.mp4'
    started=[]
    def start(player,*args,**kwargs):
        started.append(player.graphics_level)
        player.graphics_adapter=card
        player._process=S(poll=lambda:None)
    monkeypatch.setattr(MpvController,'start',start)
    monkeypatch.setattr(MpvController,'close',lambda self:setattr(self,'_process',None))
    monkeypatch.setattr(video,'load',lambda *a,**k:None)
    assert video._request_player_recovery('mpv_process_exited')
    until(lambda:video._recovery_request is None)
    assert started==[1] and gfx.remembered(card)==0
    video._graphics_picture_ready()
    until(lambda:gfx.remembered(card)==1)
    assert gfx.remembered(('AMD','2.0'))==0
    assert video._recovery_attempts==1
    for expected in (2,3):
        video.controller._process=S(poll=lambda:AV)
        assert video._request_player_recovery('mpv_process_exited')
        until(lambda:video._recovery_request is None)
        video._graphics_picture_ready()
        assert started[-1]==expected
    video.controller._process=S(poll=lambda:AV)
    assert not video._request_player_recovery('mpv_process_exited')
    assert video._preview_edit_only


def test_startup_arguments_follow_route():
    from twobyteasr.playback.studio_mpv import mpv_startup_arguments
    for rung,mode in enumerate(('auto-safe','d3d11va-copy','no','no')):
        args=mpv_startup_arguments('mpv',1,'pipe',graphics=('test-adapter',rung))
        assert [opt for opt in args if opt.startswith('--hwdec=')]==['--hwdec='+mode]
        assert ('--d3d11-adapter=test-adapter' in args) == (rung!=3)
        assert ('--d3d11-warp=yes' in args) == (rung==3)

def test_editor_opens_and_undoes_text_after_every_decoder_exits(tmp_path,monkeypatch):
    import subprocess
    from twobyteasr.playback.audio_engine import studio_ffmpeg_path
    from twobyteasr.projects.studio_project import SubtitleProject, StudioMedia, StudioCue, save_project
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from twobyteasr.studio.studio_readiness import StudioReadiness
    from PySide6.QtWidgets import QApplication
    movie=tmp_path/'silent.mp4'
    subprocess.run([str(studio_ffmpeg_path()),'-v','error','-f','lavfi','-i','color=red:size=64x64:duration=1',
                    '-an','-c:v','libx264',str(movie)],timeout=10,check=True)
    project=SubtitleProject(media=StudioMedia(str(movie),movie.name,1000,width=64,height=64),
                            cues=[StudioCue("cue",0,900,"before")])
    project.validate();project.media_pool[0].audio_metadata['has_audio']=False
    path=save_project(project,tmp_path/'degraded.2byteproj')
    starts=[]
    def start(player,*args,**kwargs):
        player.graphics_level=player.graphics_level or 0
        starts.append(player.graphics_level)
        player._process=S(poll=lambda:AV, pid=0)
    monkeypatch.setattr(MpvController,'start',start)
    monkeypatch.setattr(MpvController,'close',lambda self:setattr(self,'_process',None))
    monkeypatch.setattr(MpvController,'recovery_diagnostics',lambda self:{})
    page=SubtitleStudioPage()
    try:
        page.resize(1100,760); page.show()
        gate=page._readiness=StudioReadiness(page)
        ready=[]
        gate.on_ready=lambda:ready.append(True)
        gate.begin(path)
        from .test_w2e_object_mask_and_tracking import await_gui
        await_gui(lambda:ready,lambda:(starts,gate.completed,gate.profile.get("error"),page.video._last_load_error,
                                       page.video._media_path, page.video._startup_state),seconds=16)
        assert starts==[0,1,2,3]
        assert gate.profile['video_unavailable'] and page.video._preview_edit_only
        label = page.video._graphics_failure_label
        assert label.isVisible() and '继续编辑字幕' in label.text()
        if QApplication.platformName() == 'windows':
            assert label.grab().save(str(tmp_path/'degraded-preview.png'))
        assert page.cue_controller.set_text('cue','after')
        assert page.project.cues[0].text=='after'
        page.undo_stack.undo()
        assert page.project.cues[0].text=='before'
    finally:
        page.close_page();page.close();page.deleteLater();QApplication.processEvents()

def test_controller_start_selects_verified_adapter_and_cached_mode(tmp_path,monkeypatch):
    from twobyteasr.playback import studio_mpv,mpv_graphics
    calls=[]
    exe=tmp_path/'mpv.exe'
    exe.write_bytes(b'fixture')
    monkeypatch.setattr(mpv_graphics, 'adapter', lambda: ('Test GPU','1.7'))
    monkeypatch.setattr(mpv_graphics, 'remembered', lambda identity: 1)
    monkeypatch.setattr(studio_mpv, 'popen_hidden_subprocess', lambda cmd,**kwargs: calls.append(cmd) or S(poll=lambda:None))
    monkeypatch.setattr(studio_mpv, '_MpvCommandActor', lambda player: None)
    player=MpvController(exe)
    player.start(1)
    assert '--d3d11-adapter=Test GPU' in calls[0] and '--hwdec=d3d11va-copy' in calls[0]
