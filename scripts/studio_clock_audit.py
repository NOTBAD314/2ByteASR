"""Read already recorded playback observations without polling the player."""
import csv
import json
from pathlib import Path
import re
import sys
from studio_continuous_summary import stats


def samples(source):
    """Only 'playing' compares the same projected clock domain.

    The raw mpv series can include source time versus project time and seeks.
    Retain it for triage only, never for the playback drift gate.
    """
    decoder=json.JSONDecoder()
    for line in source:
        if ' event=PLAYBACK_HEALTH ' in line and ' clock={' in line:
            clock,_=decoder.raw_decode(line.split(' clock=',1)[1])
            idle=clock.get('paused') or clock.get('seeking') or clock.get('exact_seek_pending')
            yield (line[1:13],'transition' if idle else 'playing',clock.get('source_generation'),
                   clock.get('presentation_media_ms'),clock.get('observed_media_ms'),clock.get('source'))
        elif ' event=MEDIA_CLOCK_POSITION owner=MPV ' in line:
            tags=dict(re.findall(r'([a-z_]+)=([^ ]+)',line))
            if tags.get('mpv_time_pos','None')!='None':
                yield (line[1:13],'mpv',None,float(tags['position_ms']),float(tags['mpv_time_pos'])*1000,
                       tags.get('source'))


def audit(source,folder):
    folder.mkdir(exist_ok=True,parents=True)
    with source.open(encoding='utf8',errors='replace') as f:
        points=[(*r,abs(r[3]-r[4])) for r in samples(f) if None not in r[3:5]]
    with (folder/'clock.csv').open('w',encoding='utf8',newline='') as f:
        writer=csv.writer(f)
        writer.writerow('time category generation presentation_ms observed_ms source absolute_ms'.split())
        writer.writerows(points)
    final={}
    for group in ('playing','transition','mpv'):
        subset=[r for r in points if r[1]==group]
        final[group]=dict(zip(('n','median','p95','p99','max'),stats([r[-1] for r in subset])))
        final[group]['above_1s']=sum(r[-1]>1000 for r in subset)
        final[group]['worst']=sorted(subset,key=lambda r:-r[-1])[:6]
        print(group,len(subset),final[group]['p95'],final[group]['max'],final[group]['above_1s'])
    (folder/'clock.json').write_text(json.dumps(final,indent=2),encoding='utf8')


if __name__=='__main__':
    audit(*map(Path,sys.argv[1:]))
