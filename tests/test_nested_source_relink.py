from pathlib import Path
from types import SimpleNamespace as NS

from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox

from twobyteasr.projects.studio_project import MediaAsset, StudioMedia, SubtitleProject, VideoClip, VideoTrack
from twobyteasr.studio.studio_media_availability import StudioMediaAvailability
from twobyteasr.timeline import nested_sequences as nests


def test_relink_invalidates_existing_inner_and_outer_pictures_in_same_undo_step(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    old = tmp_path/'old.png'
    new = tmp_path/'new.png'
    from PySide6.QtGui import QColor, QImage
    for path, color in [(old,'red'),(new,'blue')]:
        img = QImage(64,64,QImage.Format.Format_RGB32)
        img.fill(QColor(color))
        assert img.save(str(path))
    a = MediaAsset('a',str(old),'picture','first',1000,{'has_video':True},{'has_audio':False})
    p = SubtitleProject(StudioMedia('base.mp4',duration_ms=1000,width=64,height=64),media_pool=[a],
        video_tracks=[VideoTrack('V1','V1',[],z_index=0),
            VideoTrack('V2','V2',[VideoClip('c','a',0,1000,0,1000,audio_enabled=False)],z_index=1)])
    def already_drawn(_project,record):
        path=tmp_path/(record['id']+'.mkv')
        path.write_bytes(b'previous picture')
        return dict(path=str(path),digest='first-'+record['id'],width=64,height=64,fps=25.)
    cmd,inner=nests.nest_command(p,['c'],render=already_drawn)
    cmd.redo()
    cmd,outer=nests.nest_command(p,[inner['clip_id']],render=already_drawn)
    cmd.redo()
    ids=[inner['sequence_id'],outer['sequence_id']]
    pictures=lambda:[nests.record_of(p,sid)['render']['path'] for sid in ids]
    before=pictures()
    assert all(Path(s).exists() for s in before)
    stack=QUndoStack()
    page=NS(project=p,undo_stack=stack,save_state=QLabel(),relink_button=QLabel(),media_pool_panel=NS(refresh=lambda:None))
    flow=NS(page=page,relink_generation=1,cancel_relink=lambda:None,refresh=lambda:None)
    monkeypatch.setattr(QMessageBox,'question',lambda *a:QMessageBox.Yes)
    result=dict(path=str(new),status='available',identity=dict(fingerprint='second',duration_ms=1000,has_video=True,has_audio=False))
    StudioMediaAvailability.apply_relink(flow,p,'a',str(old),1,result)
    updated=pictures()
    assert all(x!=y for x,y in zip(before,updated))
    assert len(set(updated))==2
    assert all(a.offline for a in p.media_pool if a.video_metadata.get(nests.CLIP_KEY) in ids)
    stack.undo()
    assert pictures()==before and p.media_pool[0].canonical_source==str(old)
    stack.redo()
    assert pictures()==updated and stack.count()==1
    # Exercise the queue with real decoded image data. The outer sequence waits
    # for its child's image, then renders the relinked blue source.
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio.nested_sequence_ui import nested_pictures
    from time import monotonic, sleep
    from twobyteasr.system.platform_media import ffmpeg_tool
    import subprocess
    host = QWidget()
    host.project, host.save_state, host.working_copy = p, QLabel(), True
    manager = nested_pictures(host)
    def available(project, paths, receipts):
        for asset in project.media_pool:
            if asset.canonical_source in paths:
                asset.offline = receipts[asset.canonical_source]['status'] != 'available'
        manager.notice()
    host.media_availability = NS(apply=available, refresh=lambda **kwargs:manager.notice())
    manager.notice()
    deadline = monotonic()+15
    while any(a.offline for a in p.media_pool) and not manager.failed and monotonic()<deadline:
        app.processEvents()
        sleep(.005)
    assert not manager.failed and not any(a.offline for a in p.media_pool), manager.failed
    rgb = subprocess.check_output([str(ffmpeg_tool()), '-loglevel','error','-i',pictures()[1],'-frames:v','1',
                                   '-vf','scale=1:1','-pix_fmt','rgb24','-f','rawvideo','-'], timeout=5)
    assert rgb[2] > 190 and rgb[0] < 60, tuple(rgb)
