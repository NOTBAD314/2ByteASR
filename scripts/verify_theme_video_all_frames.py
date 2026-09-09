"""Compare every decoded frame of an existing actual MOV with deterministic LIVE."""
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    import numpy as np
    from PIL import Image
    from twobyteasr.renderer_service import RendererService
    from twobyteasr.processes import run_hidden_subprocess
    from twobyteasr.web_theme import theme_archive_html
    evidence=Path(sys.argv[1]).resolve();out=evidence/'all-frames'
    out.mkdir(exist_ok=False)
    theme=json.loads((evidence/'theme.json').read_text(encoding='utf8'))
    run_hidden_subprocess([str(ROOT/'tools/ffmpeg/bin/ffmpeg.exe'),'-v','error','-n','-i',
        str(evidence/'Death-Stranding-Original.mov'),'-pix_fmt','rgba',str(out/'decoded-%03d.png')],
        purpose='decode every actual MOV frame',timeout=60,check=True)
    service=RendererService();rows=[]
    try:
        service.live_set(theme_archive_html(theme,sample_text='我送的不是货，是整个人类的希望',
            speaker='企鹅带带北极熊',duration_seconds=3,auto_replay=False),width=1280,height=720)
        for frame in range(90):
            png=service.live_pause(cue_ms=frame/30*1000,stage_ms=frame/30*1000)
            live=out/f'live-{frame:03}.png';live.write_bytes(png)
            a=np.array(Image.open(live).convert('RGBA')).astype(float)
            b=np.array(Image.open(out/f'decoded-{frame+1:03}.png').convert('RGBA')).astype(float)
            a[:,:,:3]*=a[:,:,3:]/255;b[:,:,:3]*=b[:,:,3:]/255
            mask=np.maximum(a[:,:,3],b[:,:,3])>8
            rows.append(dict(frame=frame,mae_visible=float(np.abs(a-b)[mask].mean()) if mask.any() else 0))
    finally:
        service.shutdown()
        result=dict(frames=rows,passed=len(rows)==90 and max(r['mae_visible'] for r in rows)<1)
        (out/'comparison.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(dict(frames=len(rows),passed=result['passed'],max_mae=max(r['mae_visible'] for r in rows))))
    assert result['passed']


if __name__=='__main__':main()
