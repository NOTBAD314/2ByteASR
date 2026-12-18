"""Bounded scene materials chosen from the brief, independent of the title text."""
import hashlib
import re


def environment(context, rows, style, obj, count):
    subject=context.get('subject','')
    evidence=re.sub(r'(不要|禁止|拒绝|排除|没有|without |no )[^，。；、\n]+','',subject,flags=re.I)
    # A model may choose a material for any language. Concrete anchors take
    # priority over a generic decorative suggestion.
    mode=obj.get('atmosphere')
    if not isinstance(mode,str) or mode not in ('dust','snow','signal','embers','off'):
        mode='dust'
    if re.search(r'无粒子|不要粒子|关闭粒子|no particles',subject,re.I):
        mode='off'
    elif any(r['kind'] in ('visor','matrix','chronograph') for r in rows):
        mode='signal'
    elif re.search(r'雪|霜|寒|冰|\b(ice|winter|frost|snow)\b',evidence,re.I):
        mode='snow'
    if re.search(r'不要雪|禁用冰|无雪|no snow|without snow',subject,re.I) and mode=='snow':
        mode='dust'
    if count not in (0,48,96,156):
        count=96
    if not count:
        mode='off'
    wind=obj.get('wind',.42)
    if type(wind) not in (int,float) or not -1<=wind<=1:
        wind=.42
    seed=int(hashlib.sha256(subject.encode()).hexdigest()[:7],16)
    return dict(mode=mode, count=0 if mode=='off' else count, seed=seed, wind=wind,
                color=style['light'] if mode=='snow' else style['energy'], accent=style['accent'])
