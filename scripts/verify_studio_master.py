"""Read-only checks on a finished isolated master. No media is re-encoded."""
from pathlib import Path
import sys, json, subprocess, math
import numpy as np
import av
from PIL import Image


def frame_at(container, seconds):
    stream=container.streams.video[0]
    offset=stream.start_time or 0
    scale=float(stream.time_base)
    target=offset+round(seconds/scale)
    container.seek(max(offset,target),stream=stream,backward=True)
    frame=None
    for picture in container.decode(stream):
        frame=picture
        if frame.pts >= target:
            break
    if frame is None or abs(float(frame.time)-seconds-offset*scale)>.10:
        raise ValueError('frame time mismatch')
    return frame.to_ndarray(format='rgb24')


def audio(path, start):
    cmd=['ffmpeg','-nostdin','-v','error','-ss',str(start),'-i',str(path),
         '-map','0:a:0','-t','3','-ac','2','-ar','48000','-f','f32le','pipe:1']
    return np.frombuffer(subprocess.check_output(cmd,timeout=15),np.float32)


def main(movie,refs,output):
    from scipy.signal import correlate, correlation_lags
    project=json.loads((refs/'base.2byteproj').read_bytes())
    with av.open(str(movie)) as c:
        v,a=c.streams.video[0],c.streams.audio[0]
        duration=float(v.duration*v.time_base)
        report={'duration':duration,'frames':v.frames,'width':v.width,'height':v.height,
                'fps':str(v.average_rate),'audio_seconds':float(a.duration*a.time_base),
                'sample_rate':a.rate,'codec':v.codec_context.name,'captions':len(project['cues']),
                'clips':len(project['video_tracks'][0]['clips']),'pixels':[],'audio':[]}
        assert abs(duration-1094.06)<.08 and abs(duration-report['audio_seconds'])<.1
        assert v.width==1920 and v.height==1080 and v.frames>65000
        elapsed=0
        sources={x['asset_id']:x['canonical_source'] for x in project['media_pool']}
        for line in (refs/'captions.ffconcat').read_text().splitlines():
            if line.startswith("file "):
                path=refs/Path(line.split("'")[1]).name
            if not line.startswith('duration '):continue
            dt=float(line.split()[1])
            at=elapsed+dt*.5
            elapsed+=dt
            if dt<.15 or not path.is_file() or at>duration:continue
            if len(report['pixels'])>=16:break
            overlay=np.array(Image.open(path).convert('RGBA'))
            opaque=overlay[:,:,3]>236
            if opaque.sum()<150:continue
            clip=next((x for x in project['video_tracks'][0]['clips'] if x['timeline_in_ms']<=at*1000<x['timeline_out_ms']),None)
            if not clip:continue
            estimate=(clip['source_in_ms']+(at*1000-clip['timeline_in_ms'])*clip.get('playback_rate',1))/1000
            image=frame_at(c,at)
            x,y=215,5
            roi=image[y:y+overlay.shape[0],x:x+overlay.shape[1]]
            difference=np.abs(roi[opaque].astype(float)-overlay[opaque,:3])
            with av.open(sources[clip['asset_id']]) as original:
                source=frame_at(original,estimate)
            match=float(np.mean(np.abs(image[220::8,::8].astype(float)-source[220::8,::8])))
            report['pixels'].append(dict(time=at,clip=clip['id'],source_ms=round(1000*estimate),
                    overlay=path.name,opaque=int(opaque.sum()),caption_mae=float(difference.mean()),source_mae=match))
    for t in (5,165,540,845,1085):
        mixed=audio(movie,t)
        expected=audio(refs/'audio.wav',t)
        n=min(mixed.size,expected.size)
        if n==0:raise ValueError('missing audio')
        x=mixed[:n].reshape(-1,2).mean(1)
        y=expected[:n].reshape(-1,2).mean(1)
        corr=correlate(x,y,method='fft')
        lag=int(correlation_lags(len(x),len(y))[np.argmax(corr)])
        report['audio'].append(dict(time=t,lag_samples=lag,correlation=float(np.corrcoef(x,y)[0,1])))
    report['ok']=bool(len(report['pixels'])>=3 and all(x['caption_mae']<35 and x['source_mae']<35 for x in report['pixels'])
                      and all(abs(x['lag_samples'])<480 and x['correlation']>.93 for x in report['audio']))
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('master',report['ok'],report['duration'],len(report['pixels']),report['audio'])


if __name__=='__main__':
    main(*map(Path,sys.argv[1:]))
