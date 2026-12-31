"""The five fixed media of drafts saved before 2027: read, show and adjust them, never choose them.

New designs come from open_design, where the same techniques are ordinary drawing tools for any subject.
print_score and its helpers paint what ``drawing`` and ``timing`` return.
"""
from __future__ import annotations
import hashlib
import json
import math
import re

TOOLS = {
    'pixel': ('flask','wand','rune','ore','pick','cube','steps','spark'),
    'voxel': ('cube','pick','ore','rune','steps'),
    'ink': ('edge','swash','ensō'),
    'pop': ('tube','cassette','bolt'),
    'tide': ('chapeau','drop','shell'),
}
KEYS = ('light','metal','deep','energy','accent')


def scalar(value, default, low, high):
    if isinstance(value,str):
        value=re.sub(r'(?i)(ms|deg|px|°)$','',value.strip())
        if not re.fullmatch(r'[-+]?\d{1,7}(?:\.\d+)?',value):return default
        value=float(value)
    if type(value) not in (float,int) or (type(value) is float and not math.isfinite(value)):return default
    return max(low,min(high,value))


def drawing(raw,medium):
    if not isinstance(raw,dict) or medium not in TOOLS:raise ValueError('需要完整图形参数')
    kinds=TOOLS[medium]
    key=str(raw.get('kind','')).strip().lower()
    key={'enso':'ensō','hat':'chapeau','sword':'edge','bottle':'flask','tv':'tube','brush':'swash','block':'cube'}.get(key,key)
    if medium=='pop' and key=='tube':key='cassette'
    if key not in kinds:raise ValueError('主物件只可选择 '+','.join(kinds))
    second=str(raw.get('support','none')).lower()
    if medium=='pop' and second=='tube':second='bolt'
    seed=1+int(hashlib.sha256(json.dumps(raw,sort_keys=True).encode()).hexdigest()[:6],16)%998
    from .title_space import scheme
    return dict(composition=scheme(raw,medium),kind=key,id='L1',role='focus',medium=medium,
                arrangement='diagonal' if raw.get('arrangement')=='diagonal' else 'balanced',
                support=second if second!=key and second in kinds and medium!='ink' else 'none',
                side=-1 if raw.get('side') in ('left',-1) else 1,
                seed=round(scalar(raw.get('seed'),seed,1,999)),
                variant=round(scalar(raw.get('variant'),1,0,3)),
                density=round(scalar(raw.get('density'),3,1,4)),
                angle=0 if medium in ('voxel','pixel') else scalar(raw.get('angle',raw.get('tilt')),0,-18,18),
                width=scalar(raw.get('width'),1,.82,1.18),
                curve=scalar(raw.get('curve'),.45,-1,1),
                spread=scalar(raw.get('spread'),1,.8,1.25))


def timing(obj,row):
    # Accept flat scalars or director beat tables but never executable CSS.
    beats=obj.get('storyboard',obj.get('beats'))
    if isinstance(beats,dict):
        obj={**beats,**obj}
    elif isinstance(beats,list):
        for beat in beats[:8]:
            if isinstance(beat,dict):
                obj={**beat,**obj}
    for key in ('build','resolve','pulseMs'):
        if isinstance(obj.get(key),dict):
            obj[key]=obj[key].get('duration')
    return dict(build=round(scalar(obj.get('build'),1250,850,1480)),
                resolve=round(scalar(obj.get('resolve'),720,480,880)),
                ignition=scalar(obj.get('ignition'),.39,.32,.48),
                pulseMs=round(scalar(obj.get('pulseMs'),1560,940,2050)),
                direction=-1 if obj.get('direction') in (-1,'left') else 1,
                parts=[dict(i=0,action='trace')])
