"""Finite full-frame motion evidence and an in-app movie; no design rewriting."""
from pathlib import Path
from io import BytesIO
import json

def render_motion_preview(service,html,folder,candidate_id,*,cancel_check=lambda:False,progress=lambda value:None):
    from PIL import Image
    folder=Path(folder);frames=folder/(candidate_id+'-frames');frames.mkdir(exist_ok=True)
    service.live_set(html,width=960,height=540)
    movie=[];samples=[];duration_ms=6000;fps=24;visible_frames=0
    for index in range(144):
        if cancel_check():raise InterruptedError('方向动画已取消')
        if index%12==0:progress(f'方向 {candidate_id} · 完整动画 {index}/144 帧')
        ms=index*1000/fps
        png=service.live_pause(cue_ms=ms,stage_ms=ms)
        im=Image.open(BytesIO(png)).convert('RGBA')
        if im.getchannel('A').getbbox():visible_frames+=1
        canvas=Image.new('RGBA',im.size,'#202723')
        Image.alpha_composite(canvas,im).convert('RGB').save(frames/f'{index:04}.png')
        if index%2==0:movie.append(Image.alpha_composite(canvas,im).convert('RGB'))
        samples.append(dict(frame=index,time_ms=ms))
    if visible_frames==0:
        raise ValueError('完整动画144帧均为空白；请检查主体尺寸、单位、位置和父层可见性')
    gif=folder/(candidate_id+'-motion.gif')
    # GIF stores centiseconds. Distribute its quantization across three frames
    # so the 12fps viewing loop still spans exactly six seconds.
    movie[0].save(gif,save_all=True,append_images=movie[1:],duration=[80,80,90]*24,loop=0,disposal=2)
    from .processes import run_hidden_subprocess
    from .audio_engine import studio_ffmpeg_path
    ffmpeg=studio_ffmpeg_path()
    video=folder/(candidate_id+'-motion.mp4')
    run_hidden_subprocess([str(ffmpeg),'-v','error','-y','-framerate',str(fps),'-i',str(frames/'%04d.png'),
        '-c:v','libx264','-crf','17','-pix_fmt','yuv420p',str(video)],check=True,capture_output=True,timeout=45,purpose='finite full-frame theme motion preview')
    data=dict(status='motion_ready',duration_ms=duration_ms,fps=fps,frame_count=len(samples),
        viewport=[960,540],full_frame=True,visible_frames=visible_frames,gif=str(gif),video=str(video),frames=str(frames),samples=samples)
    (folder/(candidate_id+'-motion.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    return data
