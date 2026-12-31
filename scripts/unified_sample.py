"""Private 8-second edit of the two media sources explicitly selected for S6."""
from pathlib import Path
import os
import subprocess


def make(folder, *, listening=False):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.timeline.studio_media_pool import (add_audio_clip, add_media_asset, create_audio_track,
                                                      set_audio_master_mode)
    from twobyteasr.timeline.studio_transitions import set_transition
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    root=Path(os.environ["TWOBYTE_UNIFIED_HOME"]).resolve()
    assert folder.resolve().is_relative_to(root)
    folder.mkdir(parents=True,exist_ok=False)
    voice=folder/'voice.mp4'
    bg=folder/'bg.wav'
    source=Path(os.environ['TWOBYTE_SAMPLE_VIDEO'])       # a recording and a song of the person who runs the check
    music=Path(os.environ['TWOBYTE_SAMPLE_MUSIC'])
    for filename,dest,opts in [(source,voice,['-map','0:v:0','-map','0:a:0','-vf','scale=640:360,fps=25','-c:v','libx264','-preset','veryfast','-g','25','-c:a','aac']),
                               (music,bg,['-vn','-c:a','pcm_s16le'])]:
        subprocess.run(['ffmpeg','-nostdin','-loglevel','error','-n','-ss','510' if dest==voice else '30','-i',str(filename),
                        '-t','8',*opts,'-ar','48000','-ac','2',str(dest)],timeout=40,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    p=SubtitleProject(StudioMedia(str(voice),duration_ms=8000,width=640,height=360),
        cues=[StudioCue('first',300,2800,'兔白字幕'),StudioCue('last',4500,7300,'畫面與聲音')])
    p.validate()
    if listening:
        # Inject one synthetic review flag. It is never a learning example.
        from tests.test_listen_commands import entry, evidence_row
        p.cues[0].text='保密协议，我。'
        p.cues[0].evidence_refs=['segment:1']
        p.asr_evidence={'segment:1':evidence_row(.3,p.cues[0].text)}
        p.generation_metadata=dict(language={'code':'zh'},
            speech_coverage={'final_words':[entry(1.25,'我',p.cues[0].text)]})
    p.video_tracks[0].locked=sequence_of(p).video_track_locked=False
    p.audio_tracks[0].locked=False
    p.media_pool[0].video_metadata.update(width=640,height=360,fps=25,has_video=True,vfr=False)
    p.media_pool[0].audio_metadata.update(has_audio=True,sample_rate=48000,channels=2)
    asset=add_media_asset(p,bg,duration_ms=8000,materialize_audio=False,
                          audio_metadata={'has_audio':True,'sample_rate':48000,'channels':2})
    lane=create_audio_track(p)
    clip=add_audio_clip(p,lane.id,asset.asset_id,timeline_in_ms=0,source_in_ms=0,source_out_ms=8000)
    clip.gain_db=-12.0
    set_audio_master_mode(p,'mix_all')
    set_transition(p,'audio',lane.id,right_clip_id=clip.id,edge='in',duration_ms=300)
    set_transition(p,'audio',lane.id,left_clip_id=clip.id,edge='out',duration_ms=300)
    for a in p.media_pool:a.offline=False
    assert len(p.audio_tracks)==2 and sum(len(t.clips) for t in p.audio_tracks)==2
    return save_project(p,folder/'trial.2byteproj')
