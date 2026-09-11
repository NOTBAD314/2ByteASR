"""Validate staged production bytes before publishing an output filename."""
import json
import os
import subprocess
import time
from pathlib import Path
from .processes import popen_hidden_subprocess, run_hidden_subprocess


def validate_output(ffmpeg, path, *, duration=None, fps=None, cancelled=None, preview_path=''):
    ffmpeg=Path(ffmpeg);path=Path(path)
    result=run_hidden_subprocess([str(ffmpeg.with_name('ffprobe.exe' if os.name=='nt' else 'ffprobe')),
        '-v','error','-show_format','-show_streams','-of','json',str(path)],
        purpose='validate staged export metadata',capture_output=True,check=True,timeout=15)
    data=json.loads(result.stdout);video=next(s for s in data['streams'] if s['codec_type']=='video')
    if duration and abs(float(video.get('duration',data['format']['duration']))-duration)>max(.05,2/(fps or 30)):
        raise RuntimeError('导出验证失败：视频时长与工程范围不一致')
    if duration and fps and video.get('nb_frames') not in (None, 'N/A'):
        expected = round(duration * fps)
        if abs(int(video['nb_frames']) - expected) > 1:
            raise RuntimeError(f'导出验证失败：帧数 {video["nb_frames"]} 与范围 {expected} 不一致')
    log=path.with_suffix(path.suffix+'.validation.log')
    try:
        with log.open('wb') as stderr:
            command=[str(ffmpeg),'-v','error','-xerror','-y','-i',str(path),
                '-map','0:v:0','-map','0:a?','-f','null','-']
            if preview_path:
                from fractions import Fraction
                try:rate=float(Fraction(video.get('avg_frame_rate') or '30'))
                except (ValueError,ZeroDivisionError):rate=float(fps or 30)
                if rate<=0:rate=float(fps or 30)
                try:total_frames=int(video.get('nb_frames'))
                except (TypeError,ValueError):total_frames=round(float(duration or data['format'].get('duration') or 1)*rate)
                frame=max(0,min(round(rate),total_frames-1))
                command += ['-map','0:v:0','-vf',f'select=eq(n\\,{frame}),scale=640:-2',
                    '-frames:v','1','-c:v','mjpeg','-q:v','3','-update','1',str(preview_path)]
            child=popen_hidden_subprocess(command,purpose='complete staged export decode',
                stdout=subprocess.DEVNULL,stderr=stderr)
            try:
                deadline=time.monotonic()+max(30,float(duration or 0)*2)
                while child.poll() is None:
                    if cancelled and cancelled():raise InterruptedError('render cancelled')
                    if time.monotonic()>deadline:raise RuntimeError('导出完整解码验证超时')
                    time.sleep(.05)
                if child.returncode:raise RuntimeError('导出完整解码验证失败：'+log.read_text(encoding='utf-8',errors='replace')[-1500:])
            finally:
                if child.poll() is None:child.kill();child.wait()
        return data
    finally:
        log.unlink(missing_ok=True)
