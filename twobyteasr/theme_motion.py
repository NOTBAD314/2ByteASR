"""Safe declarative motion, compiled by the shared paused GSAP runtime."""
import math
import re

NUMERIC={'opacity':(0,1),'x':(-1920,1920),'y':(-1080,1080),'xPercent':(-100,100),
         'yPercent':(-100,100),'rotation':(-180,180),'scaleX':(0,3),'scaleY':(0,3),
         'rotationX':(-80,80),'rotationY':(-80,80),
         'backgroundPositionX':(-1920,1920),'backgroundPositionY':(-1080,1080),
         'strokeDashoffset':(-10000,10000)}
EASES={'none','power1.in','power1.out','power1.inOut','power2.in','power2.out','power2.inOut',
       'power3.in','power3.out','power3.inOut','sine.in','sine.out','sine.inOut','expo.out','expo.in'}
SELECTOR=re.compile(r'^\.[A-Za-z][\w-]*(?:(?:\s+|\s*>\s*)\.[A-Za-z][\w-]*)*(?::(?:first-child|last-child|nth-child\([1-9]\d?\)|nth-last-child\([1-9]\d?\)))?$')


def validate_motion_spec(value):
    if not isinstance(value,dict) or value.get('version')!=1 or value.get('runtime')!='gsap':
        raise ValueError('motionSpec 必须为 version=1、runtime=gsap 的对象')
    def number(v,low,high,path='motionSpec'):
        if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or not low<=v<=high:
            raise ValueError(f'{path}: MotionSpec 数值必须介于 {low} 与 {high}；请只修正该字段后重试。')
        return float(v)
    result=dict(version=1,runtime='gsap',buildMs=number(value.get('buildMs',320),0,800),resolveMs=number(value.get('resolveMs',180),0,500),tracks=[])
    tracks=value.get('tracks')
    if not isinstance(tracks,list) or not 1<=len(tracks)<=32:raise ValueError('MotionSpec 需要1–32条有限动作')
    ownership={};breathe=0
    for track_index,row in enumerate(tracks):
        if not isinstance(row,dict):raise ValueError('MotionSpec track必须是对象')
        selector=str(row.get('selector',''))
        if not SELECTOR.fullmatch(selector) or any(s in selector for s in ('.wt-cue','.wt-stage','.wt-scope','.subtitle-placement','.theme-motion')):
            raise ValueError('MotionSpec selector必须限定在主题内容class内，不能动画宿主placement')
        phase=row.get('phase')
        if phase not in ('build','breathe','resolve'):raise ValueError('MotionSpec phase无效')
        if phase=='breathe':breathe+=1
        start=number(row.get('start',0),0,1);end=number(row.get('end',1),0,1)
        if end<=start:raise ValueError('MotionSpec动作必须有正的有限时长')
        ease=row.get('ease','power2.out')
        if ease not in EASES and not re.fullmatch(r'steps\((?:[2-9]|[12]\d|3[0-2])\)',ease):raise ValueError('MotionSpec easing不在有限白名单内')
        repeat=row.get('repeat',0)
        if isinstance(repeat,bool) or not isinstance(repeat,int) or not 0<=repeat<=24:
            raise ValueError('MotionSpec repeat 必须为0–24的有限整数')
        yoyo=row.get('yoyo',False)
        if not isinstance(yoyo,bool):raise ValueError('MotionSpec yoyo 必须为布尔值')
        if repeat and phase!='breathe':raise ValueError('重复材质动作只允许在阅读阶段')
        before=row.get('from');after=row.get('to')
        if not isinstance(before,dict) or not before or not isinstance(after,dict) or before.keys()!=after.keys():
            raise ValueError('MotionSpec from/to必须显式指定同一组属性')
        clean=[]
        for state_name,state in (('from',before),('to',after)):
            item={}
            for prop,v in state.items():
                if prop in NUMERIC:item[prop]=number(v,*NUMERIC[prop],path=f'motionSpec.tracks[{track_index}].{state_name}.{prop}')
                elif prop=='clipPath' and isinstance(v,str) and len(v)<=180 and re.fullmatch(r'(?:inset|polygon)\([\d.%,\s-]+\)',v):item[prop]=v
                elif prop=='transformOrigin' and isinstance(v,str) and re.fullmatch(r'[\d.]+% [\d.]+%',v):item[prop]=v
                else:raise ValueError(f'MotionSpec不支持属性/值：{prop}')
            clean.append(item)
        for prop in before:
            intervals=ownership.setdefault((selector,phase,prop),[])
            if any(start<last and end>first for first,last in intervals):raise ValueError('MotionSpec同一属性存在重叠动画')
            intervals.append((start,end))
        item=dict(selector=selector,phase=phase,start=start,end=end,ease=ease,**{'from':clean[0],'to':clean[1]})
        if 'repeat' in row:item['repeat']=repeat
        if 'yoyo' in row:item['yoyo']=yoyo
        result['tracks'].append(item)
    if breathe>8:raise ValueError('阅读阶段最多八个有界动作；各属性仍需独立且有限')
    return result
