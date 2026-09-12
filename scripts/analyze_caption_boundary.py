"""Stream screen recording; retain 13 boundary thumbnails, never decoded-frame folders."""
import argparse, collections, json
from fractions import Fraction
from pathlib import Path
import av
import numpy as np
from PIL import Image,ImageDraw


def analyze(out):
    result=json.loads((out/'result.json').read_text('utf8'))
    config=json.loads((out/'matrix.json').read_text('utf8'))
    fps=Fraction(config['fps']);reports=[]
    for case in result['cases']:
        rows=[];references={};thumbnails={};playing=False;seen_b=False;previous_number=None;stable_frames=0
        container=av.open(str(out/(case['id']+'-screen.mp4')))
        stream=container.streams.video[0]
        sx=sy=case['dpr']
        x,y,w,h=case['viewport'];x,y,w,h=map(round,(x*sx,y*sy,w*sx,h*sy))
        # GfxCapture includes the visible client, as does QWidget width/height.
        for frame in container.decode(stream):
            pixels=frame.to_ndarray(format='rgb24')
            video=pixels[y:y+h,x:x+w]
            if video.shape[:2]!=(h,w):raise ValueError('capture viewport mismatch')
            bits=[]
            for i in range(16):
                px=round((64+64*i)/1280*w);py=round(70/720*h)
                bits.append(int(video[py-2:py+3,px-2:px+3].mean()>155))
            number=sum(b<<i for i,b in enumerate(bits[:12])) if bits[12:]==[0,1,0,1] else None
            caption=video[round(h*.52):round(h*.98)]
            mask=caption.min(axis=2)>190
            count=int(mask.sum())
            stable_frames=stable_frames+1 if number==previous_number else 1
            previous_number=number
            if number is not None:
                if number>=round(float(fps)*1.4):seen_b=True
                if seen_b and number<round(float(fps)*.3):playing=True
                if stable_frames>=20 and count>100:
                    if number==round(float(fps)*.5) and not seen_b and 'A' not in references:references['A']=mask.copy()
                    if number==round(float(fps)*1.5) and not playing and 'B' not in references:references['B']=mask.copy()
            distances={key:float(np.logical_xor(mask,ref).sum()/max(1,np.logical_or(mask,ref).sum())) for key,ref in references.items()}
            identity='None' if count<100 else min(distances,key=distances.get) if distances else 'Unknown'
            if identity not in ('None','Unknown') and distances[identity]>.4:identity='Unknown'
            pts=Fraction(number,1)/fps*1000 if number is not None else None
            expected='A' if pts is not None and 0<=pts<1000 else 'B' if pts is not None and 1000+config['gap']<=pts<2000 else 'None'
            row=dict(capture_pts=float(frame.pts*frame.time_base),media_frame=number,media_pts_ms=float(pts) if pts is not None else None,
                media_pts_rational=str(pts) if pts is not None else None,published_pixels_identity=identity,
                white_glyph_pixels=count,expected_cue=expected,distances=distances,playback=playing)
            rows.append(row)
            boundary=round(float(fps))
            if playing and number is not None and boundary-6<=number<=boundary+6 and number not in thumbnails:
                im=Image.fromarray(video);im.thumbnail((420,236));thumbnails[number]=im.copy()
        container.close()
        playback=[row for row in rows if row['playback'] and row['media_frame'] is not None]
        # The exact seek follows the monotone playback. Stop before its backwards jump.
        end=next((i for i in range(1,len(playback)) if playback[i]['media_frame']+2<playback[i-1]['media_frame']),len(playback))
        playback=playback[:end]
        boundary_rows=[row for row in playback if 900<=row['media_pts_ms']<=1100]
        report=dict(route=case['id'],fps=str(fps),viewport=[x,y,w,h],frames=len(rows),
            barcode_valid_fraction=sum(row['media_frame'] is not None for row in rows)/max(1,len(rows)),
            references={k:int(v.sum()) for k,v in references.items()},boundary_rows=boundary_rows,
            failures=[row for row in boundary_rows if row['published_pixels_identity']!=row['expected_cue']],
            content_identity='White glyph masks matched against actual paused A/B WGC reference pixels; threshold IoU distance <=0.4',
            pts_source='Embedded media frame barcode; exact rational PTS from fixture FPS, independent of Clock')
        report['valid']=bool(references.keys()=={'A','B'} and len(boundary_rows)>=12)
        report['passed']=report['valid'] and not report['failures']
        sheet=Image.new('RGB',(420*4,260*4),'#101018');draw=ImageDraw.Draw(sheet)
        for i,(number,im) in enumerate(sorted(thumbnails.items())):
            xx=i%4*420;yy=i//4*260;sheet.paste(im,(xx,yy+23))
            row=next((r for r in boundary_rows if r['media_frame']==number),None)
            draw.text((xx+5,yy+5),f"frame {number}  {float(Fraction(number)/fps):.6f}s  {row['published_pixels_identity'] if row else '?'}",fill='white')
        sheet.save(out/(case['id']+'-boundary-contact.jpg'),quality=93)
        (out/(case['id']+'-frames.json')).write_text(json.dumps(rows,separators=(',',':')),'utf8')
        reports.append(report)
    (out/'boundary-pixels.json').write_text(json.dumps(reports,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps([{k:v for k,v in r.items() if k not in ('boundary_rows','failures')}|{'failures':len(r['failures']),
        'boundary':[(row['media_frame'],row['published_pixels_identity']) for row in r['boundary_rows']]} for r in reports],ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('folder',type=Path);analyze(parser.parse_args().folder)
