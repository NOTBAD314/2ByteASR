"""Read-only region statistics on decoded S6 delivery files, no encoding."""
from argparse import ArgumentParser
from pathlib import Path
import json
import math
import numpy as np
from PIL import Image
import av


def frames(path,indices):
    with av.open(str(path)) as reader:
        video=reader.streams.video[0]
        video.thread_count=2
        assert video.frames==65644 and video.average_rate==60 and video.width==1920 and video.height==1080
        previous=-1000
        for i in indices:
            if i-previous>30:
                reader.seek(int(i/60/video.time_base),stream=video)
                decoder=reader.decode(video)
            frame=next(frame for frame in decoder if round(frame.pts*video.time_base*60)>=i)
            assert round(frame.pts*video.time_base*60)==i
            previous=i
            raw=frame.to_ndarray(format='yuv420p')
            yield raw[:1080].astype(np.int16),raw[1080:].reshape(2,540,960).astype(np.int16)


def overlay(directory):
    result=[]
    position=0
    for line in (directory/'captions.ffconcat').read_text(encoding='utf8').splitlines():
        if line.startswith("file '"):
            path=directory/Path(line.split("'")[1]).name
        elif line.startswith('duration '):
            end=position+round(float(line.split()[1])*60)
            result.append((position,end,path))
            position=end
    assert position==65644
    return result


def metrics(diff):
    d=np.abs(diff)
    if not d.size:return None
    mse=float(np.mean(np.square(d,dtype=np.float64)))
    return dict(n=int(d.size),mae=float(d.mean()),p99=int(np.percentile(d,99)),peak=int(d.max()),
                bias=float(diff.mean()),psnr_db=10*math.log10(255*255/mse) if mse else None)


def inspect(a,b,uv1,uv2,image):
    delta=b-a
    # S6 reference scene canvas, top-left in the 1920x1080 output.
    assert image.shape==(157,1512,4)
    alpha=image[:,:,3]
    mask=alpha>=240
    # Dark semitransparent edges include both shadow and antialiasing.
    shade=(alpha>0)&(alpha<240)&(image[:,:,:3].max(axis=2)<135)
    area=np.s_[5:162,215:1727]
    diff=delta[area]
    features=dict(glyph=metrics(diff[mask]),shadow_edges=metrics(diff[shade]),
                  game=metrics(delta[200:]),cb=metrics(uv2[0,100:]-uv1[0,100:]),
                  cr=metrics(uv2[1,100:]-uv1[1,100:]))
    if mask.sum()>100 and shade.sum()>100:
        features['luma_contrast']=[float(abs(v[area][mask].mean()-v[area][shade].mean())) for v in (a,b)]
    tiles=np.abs(delta).reshape(27,40,48,40).mean(axis=(1,3))
    y,x=np.unravel_index(tiles.argmax(),tiles.shape)
    features.update(worst_tile=[int(x)*40,int(y)*40,40,40],tile_mae=float(tiles.max()))
    return features


def main(base,movie,reference,summary,output):
    import orjson
    cuts=orjson.loads((reference/'base.2byteproj').read_bytes())['video_tracks'][0]['clips']
    seams=[round(c['timeline_in_ms']*.06) for c in cuts[1:]]
    assert len(seams)==148
    scenes=overlay(reference.parent.parent/'rust9/overlay')
    groups={'effect_edges':sorted(t+off for t in (8004,9400) for off in (-2,-1,0,1,2)),
            'zoom':[8170,8600,9000,9310],'tail':[65640,65641,65642,65643],
            'seams':[seams[i]+j for i in (0,28,72,118,147) for j in (-1,0,1)],
            'game':[1200,17301,35666,49040,62820],
            'captions':[math.floor(p['time']*60) for p in json.loads((reference.parent.parent.parent/'artifacts/rust-studio-next/movie/master.json').read_bytes())['pixels']],
            'worst':[i for _,i in json.loads(summary.read_bytes())['all']['top_ten']]}
    targets=sorted(set(sum(groups.values(),[])))
    rows=[]
    for i,(a,u),(b,v) in zip(targets,frames(base,targets),frames(movie,targets),strict=True):
        path=next(p for s,t,p in scenes if s<=i<t)
        with Image.open(path) as f:
            info=inspect(a,b,u,v,np.array(f.convert('RGBA')))
        rows.append(dict(frame=i,categories=[k for k,r in groups.items() if i in r],**info))
    totals={}
    for label in [*groups,'all']:
        subset=[r for r in rows if label in r['categories'] or label=='all']
        record=totals[label]=dict(n=len(subset),max_tile_mae=max(r['tile_mae'] for r in subset))
        for field in ['game','glyph','shadow_edges','cb','cr']:
            parts=[r[field] for r in subset if r[field]]
            if parts:
                n=sum(p['n'] for p in parts)
                record[field]=dict(pixels=n,weighted_mae=sum(p['mae']*p['n'] for p in parts)/n,
                    bias=sum(p['bias']*p['n'] for p in parts)/n,max_frame_mae=max(p['mae'] for p in parts))
        contrasts=[abs(r['luma_contrast'][1]-r['luma_contrast'][0]) for r in subset if 'luma_contrast' in r]
        if contrasts:record['max_contrast_change']=max(contrasts)
    output.write_text(json.dumps(dict(totals=totals,rows=rows),indent=2),encoding='utf8')
    print(totals['all'])


if __name__=='__main__':
    cli=ArgumentParser()
    for name in ('base','movie','reference','summary','output'):cli.add_argument(name,type=Path)
    main(**vars(cli.parse_args()))
