"""Finite source-pixel effects; presentation only, driven by MotionSpec time."""
import math

PIXEL_SCHEMA={'type':'object','additionalProperties':False,
    'required':['mode','seed','blockSize','intensity'],
    'properties':{'mode':{'enum':['alchemy','mineral','sigil']},
        'seed':{'type':'integer','minimum':0,'maximum':2147483647},
        'blockSize':{'type':'number','minimum':6,'maximum':64},
        'intensity':{'type':'number','minimum':0,'maximum':2},
        'direction':{'enum':[-1,1]},
        'clipToBounds':{'type':'boolean'},
        'quality':{'enum':['draft','standard','full']}}}


def validate_pixels(value):
    import jsonschema
    jsonschema.validate(value,PIXEL_SCHEMA)
    for key in ('blockSize','intensity'):
        if isinstance(value[key],bool) or not math.isfinite(value[key]):raise ValueError('pixels需要有限数值')
    return dict(value)


def noita_motion(value):
    """v9 inherits *exactly* the approved v8 markup, CSS and appearance."""
    from .caption_noita import compose
    options=dict(value)
    entry=options.pop('entryEffect','alchemy');exit=options.pop('exitEffect',entry)
    strength=options.pop('intensity',1);seed=options.pop('seed',731)
    block=options.pop('blockSize',16);quality=options.pop('quality','full')
    options['version']=8
    options.setdefault('resolveMs',300)
    theme=compose(options)
    tracks=theme['motionSpec']['tracks']
    theme['motionSpec']['tracks']=[t for t in tracks if not (
        t['selector'] in {'.nt-read','.nt-copy'} and t['phase'] in {'build','resolve'})]
    for phase,mode in [('build',entry),('resolve',exit)]:
        pixels=validate_pixels(dict(mode=mode,seed=seed,blockSize=block,intensity=strength,quality=quality,direction=1,clipToBounds=True))
        theme['motionSpec']['tracks'].append(dict(selector='.nt-read',phase=phase,start=0,end=.9 if phase=='build' else .52,
            ease='none',**{'from':{'--pixel-progress':0},'to':{'--pixel-progress':1}},pixels=pixels))
    # Leave 45ms clear in the shared clock's 100ms short-cue resolve window.
    # The last encoded 24fps frame precedes the cue end by 41.67ms; checking
    # only the 30fps proxy (33.33ms) would miss residual source/seal pixels.
    # The existing seal triggers/reclaims the surface and goes out last.
    for t in theme['motionSpec']['tracks']:
        if t['phase']=='resolve':
            t['end']=min(t['end'],.55)
            if t['selector']=='.nt-seal':t.update(start=.52,end=.55)
    return theme


def capability_text():
    return ('像素源图能力：MotionSpec2 build/resolve轨可用pixels:{mode:alchemy|mineral|sigil,seed:0..2147483647整数,'
        'blockSize:6..64设计像素,intensity:0..2,direction:1|-1,quality:draft|standard|full,clipToBounds:可选布尔}；'
        '该轨from:{"--pixel-progress":0},to:{"--pixel-progress":1},ease:none，不混用其他属性/重复/wiggle/stagger。'
        'selector定位有实际宽高的内部字框容器（不能宿主、不能SVG目标），按源图alpha切块，不复制正文。'
        'alchemy分簇成形/暖色余烬上浮，mineral格块短移归位/分批重力下坠，sigil多邻域召唤/向左右锚点回收。'
        '稳定阅读恢复原像素，短cue用阅读态。Noita组件version:9继承v8全部静态美术，新增entryEffect/exitEffect独立三选，'
        'intensity默认1、seed默认731、blockSize默认16、quality默认full；例如'
        '{"version":9,"direction":"reaction","entryEffect":"alchemy","exitEffect":"sigil","intensity":1}。')
