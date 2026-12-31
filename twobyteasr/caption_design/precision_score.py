"""Compile a director's score to reversible, independent GSAP tracks."""
from .precision_paint import impact_lettering, stage, stage_effects
from .precision_vector import number
from .web_theme import WebThemeDocument

ACTIONS=('scale','spin','draw','fall','lift','blade','pulse','trace','ignite','float')
ENTRY=('slice','surge','rise','focus')
EXIT=('collapse','cut','scatter','lift')


def compile_scene(idea, layers, style, score):
    if style.get('open'):
        from .open_scene import compile_open
        return compile_open(idea,layers,style,score)
    if style.get('medium'):
        from .print_score import compile_print
        return compile_print(idea,layers[0],style,score)
    from .precision_language import validate_layers
    validate_layers(layers)
    content,features=stage(layers,style)
    effects=stage_effects(style,layers)
    optional={'ray':'ray','aura':'aura','core':'core','sparks':'sparks','echo':'echo','trail':'echo','glint':'sheen'}
    craft=style.get('craft') is True
    focus=craft and style.get('focus') is True
    bridge=impact_lettering(style,layers)
    lit = focus and style.get('lighting') == 'pulse'
    sequence=lit and 'atmosphere' in style
    tracks=[]
    def cue(target,phase,a,b,start=0,end=1,ease='power2.out',**extra):
        if target in optional and optional[target] not in effects:
            return
        tracks.append(dict(selector='.mg-'+target,phase=phase,start=start,end=end,
                           ease=ease,**{'from':a,'to':b},**extra))

    if sequence:
        from .cinematic_sequence import choreography
        ignition=choreography(content,layers,style,score,cue)
    parts=score.get('parts')
    if not isinstance(parts,list) or not parts or len(parts)>len(layers):
        raise ValueError('需要按图层编号编排分镜')
    # Some responses supply a list of named actions without any layer number.
    # Only an unambiguous, fully ordered list can use its position as the index.
    # A complete inline score is authoritative over an unnumbered summary.
    if all(r.get('action') in ACTIONS for r in layers) and all(
            isinstance(p,dict) and not {'i','layer'}.intersection(p) for p in parts):
        keys=('action','at','span','turn','pulse')
        parts=[dict(i=i,**{k:r[k] for k in keys if k in r}) for i,r in enumerate(layers)]
    ordered=all(isinstance(p,dict) and 'i' not in p and 'layer' not in p
                and isinstance(p.get('kind'),str) and p['kind'].strip() for p in parts)
    if ordered:
        if len({p['kind'].strip() for p in parts})!=len(parts):
            raise ValueError('未编号的动作名称重复，无法按顺序绑定')
        parts=[dict(p,i=i) for i,p in enumerate(parts)]
    by_index={}
    for p in parts:
        if not isinstance(p,dict) or ('layer' in p and 'i' in p and p['layer']!=p['i']):
            raise ValueError('图层序号不明确')
        i=number(p,'i',p.get('layer',-1),0,len(layers)-1)
        if type(i)!=int or i in by_index or p.get('action') not in ACTIONS:
            raise ValueError('图层编号或入场动作无效')
        by_index[i]={**{k:layers[i][k] for k in ('turn','pulse') if k in layers[i]},**p}
    # Each assembly has one shell, fine interior, highlight and open trace.
    # Share the reveal tracks, while letting concentric parts move independently.
    engineered=craft and 'geo-trace' in content['cueHtml']
    if engineered:
        from .precision_geometry import component
        cue('hub .geo-trace','build',dict(strokeDashoffset=100),dict(strokeDashoffset=0),
            .06,.94,'power2.inOut',stagger=dict(amountMs=220,order='center'))
        cue('hub .geo-trace','resolve',dict(strokeDashoffset=0),dict(strokeDashoffset=-100),
            .02,.76,'power1.in',stagger=dict(amountMs=150,order='reverse'))
        cue('hub .geo-light','build',dict(opacity=0),dict(opacity=1),.34,.96,
            'power3.out',stagger=dict(amountMs=240,order='forward'))
        min_light=.76 if 'geo-inscription' in content['cueHtml'] else .49
        cue('hub .geo-light','breathe',dict(opacity=1),dict(opacity=min_light),
            ease='sine.inOut',sustain=True,durationMs=890,yoyo=True)
        cue('hub .geo-detail','build',dict(opacity=0,scaleX=.7,scaleY=.7,transformOrigin='50% 50%'),
            dict(opacity=1,scaleX=1,scaleY=1,transformOrigin='50% 50%'),.17,.9,'expo.out')
    for i,layer in enumerate(layers):
        p=by_index.get(i,dict(action='scale'))
        name=f'part{i}'
        t=number(p,'at',.04+.5*i/max(1,len(layers)-1),.0,.84)
        if sequence:
            t=.17+min(.35,t*.52)
        opacity=number(layer,'opacity',1,.06,1)
        action=p['action']
        turn=number(p,'turn',0,-3600,3600)
        origin={'transformOrigin':'50% 50%'}
        enter=dict(scale=dict(scaleX=.12,scaleY=.12),spin=dict(rotation=-135),
                   draw=dict(strokeDashoffset=100),fall=dict(y=-165),lift=dict(y=120),
                   trace=dict(strokeDashoffset=100),ignite=dict(scaleX=.87,scaleY=.87),
                   float=dict(y=32),blade=dict(scaleX=.035),pulse=dict(scaleX=1.65,scaleY=1.65))[action]
        assembly=component(layer) if engineered else None
        sector=focus and assembly=='chronograph'
        rotor=assembly in ('chronograph','crystal') and not sector
        focused_shape=focus and layer['kind'] in ('ray','prism','path')
        if sector:
            enter=dict(scaleX=.41,scaleY=.77,y=21)
        elif focused_shape:
            if layer['kind']=='path':
                # Reveal an open stroke and a filled silhouette together.
                # Do not dash unrelated subpaths or rotate the entire drawing.
                enter=dict(scaleX=.46,scaleY=1.26,y=-23,strokeDashoffset=100,
                           clipPath='inset(0% 48% 0% 48%)')
                content['cueCss']+=f'\n.mg-part{i}{{stroke-dasharray:100 100}}'
            elif layer['kind']=='ray':
                enter=dict(scaleX=.23,scaleY=.23,rotation=-23)
            else:
                enter=dict(scaleX=.03,y=-46)
        elif rotor:
            sign=-1 if (turn<0 or not turn and i%2) else 1
            enter=dict(rotation=-sign*108,scaleX=.48,scaleY=.48)
        elif assembly and action in ('draw','trace','spin'):
            # A scroll or visor has a reading direction. Unfold it from the
            # centre seam instead of spinning its face through the lettering.
            enter=dict(scaleX=.04,scaleY=.75)
        elif action in ('draw','trace'):
            # Normalized pathLength works for free paths and radial instances.
            if layer['kind'] in ('ticks','dial','matrix','compound'):
                enter=dict(scaleY=.16)
            else:
                content['cueCss']+=f'\n.mg-part{i}{{stroke-dasharray:100 100}}'
        pose={k:1 if k.startswith('scale') else 0 for k in enter}
        if 'clipPath' in enter:
            pose['clipPath']='inset(0% 0% 0% 0%)'
        cue(name,'build',dict(**origin,opacity=0,**enter),dict(**origin,opacity=opacity,**pose),
            t,min(1,t+number(p,'span',.43,.1,1)),ease='expo.out' if lit or action=='blade' else 'power2.out')
        if assembly=='crystal':
            # The bevel and silver edge follow the same cut. Only the star
            # inscribed inside it can rotate independently of the facets.
            rotation=turn or sign*42
            cue(name,'breathe',dict(**origin,rotation=0),dict(**origin,rotation=rotation),ease='none')
            cue(name+' .geo-trace','breathe',dict(**origin,rotation=0),
                dict(**origin,rotation=-rotation*1.8 if abs(rotation)<=2000 else -rotation),ease='none')
        elif sector:
            # An open dial has fixed endpoints. Move light along the scale,
            # never detach the graduations from their carrier.
            cue(name+' .geo-detail','breathe',{'--caption-sheen':0},{'--caption-sheen':100},
                durationMs=1640,sustain=True,ease='sine.inOut')
            cue(name+' .geo-trace','breathe',dict(strokeDashoffset=0),
                dict(strokeDashoffset=84),repeat=3,yoyo=True,ease='sine.inOut')
            cue(name+' .geo-light','breathe',dict(clipPath='inset(0% 0% 0% 0%)'),
                dict(clipPath='inset(0% 83% 0% 0%)'),durationMs=1130,sustain=True,yoyo=True,ease='sine.inOut')
        elif assembly=='chronograph':
            rotation=turn or sign*94
            cue(name+' .geo-detail','breathe',dict(**origin,rotation=0),
                dict(**origin,rotation=rotation),ease='none')
            cue(name+' .geo-light','breathe',dict(**origin,rotation=0),
                dict(**origin,rotation=-rotation*.64),ease='none')
        elif assembly=='visor':
            cue(name+' .geo-detail','breathe',{'--caption-sheen':0},{'--caption-sheen':100},
                durationMs=1940,sustain=True,ease='power1.inOut')
            if focus:
                # Move the actual hinges and needle, keeping the display fixed.
                if layer.get('brow'):
                    cue(name+' .geo-needle','breathe',dict(transformOrigin='50% 85%',rotation=0),
                        dict(transformOrigin='50% 85%',rotation=226),yoyo=True,ease='power1.inOut',
                        **({'repeat':3} if lit else {'durationMs':1390,'sustain':True}))
                if layer.get('antenna'):
                    home=dict(transformOrigin='50% 94%',scaleX=1,scaleY=1)
                    cue(name+' .geo-spine','build',dict(transformOrigin='50% 94%',scaleX=.44,scaleY=.16),
                        home,min(t+.1,.75),.98,'expo.out')
                    cue(name+' .geo-spine','breathe',home,dict(transformOrigin='50% 94%',scaleX=1.17,scaleY=.67),
                        durationMs=1270,sustain=True,yoyo=True,ease='sine.inOut')
                if layer.get('bits'):
                    cue(name+' .geo-inscription','breathe',{'--caption-sheen':0},{'--caption-sheen':100},
                        durationMs=1610,sustain=True,ease='none')
            else:
                cue(name+' .geo-shell','breathe',{'--caption-brightness':.81},{'--caption-brightness':1.18},
                    durationMs=1230,sustain=True,yoyo=True,ease='sine.inOut')
        elif focused_shape:
            if layer['kind']=='path':
                cue(name,'breathe',{'--caption-sheen':0},{'--caption-sheen':100},
                    durationMs=2010+i*83,sustain=True,ease='power1.inOut')
            elif layer['kind']=='ray':
                # A fan of rays may travel. A single needle keeps its bearing.
                travel=turn if turn else (33 if i%2 else -33)
                if layer.get('n',1)==1:
                    travel=max(-4,min(4,travel))
                cue(name,'breathe',dict(**origin,rotation=0,scaleY=1),
                    dict(**origin,rotation=travel,scaleY=.91),ease='sine.inOut',
                    durationMs=1440+i*69,sustain=True,yoyo=True)
            else:
                cue(name,'breathe',dict(y=0,scaleX=1),dict(y=-8,scaleX=.55),
                    ease='sine.inOut',durationMs=1030+i*96,sustain=True,yoyo=True)
        elif turn and not assembly:
            cue(name,'breathe',dict(**origin,rotation=0),dict(**origin,rotation=turn),ease='none')
        elif p.get('pulse') is True or action=='ignite':
            cue(name,'breathe',dict(opacity=opacity),dict(opacity=opacity*.62),ease='sine.inOut',repeat=3,yoyo=True)
        elif action=='float':
            cue(name,'breathe',dict(y=0),dict(y=-12),ease='sine.inOut',repeat=1,yoyo=True)
        if assembly:
            folded=dict(scaleX=.045,scaleY=.62)
            if sector:
                folded=dict(scaleX=.31,scaleY=.11)
            elif assembly=='chronograph':
                folded=dict(rotation=sign*78,scaleX=.12,scaleY=.12)
            elif assembly=='crystal':
                folded=dict(scaleX=.12,scaleY=.12)
            cue(name,'resolve',dict(**origin,opacity=opacity,
                **{k:1 if k.startswith('scale') else 0 for k in folded}),
                dict(**origin,opacity=0,**folded),.08+(1-t)*.34,.97,'power2.in')
        elif focused_shape and layer['kind']=='path':
            cue(name,'resolve',dict(strokeDashoffset=0,opacity=opacity,y=0,
                                    clipPath='inset(0% 0% 0% 0%)'),
                dict(strokeDashoffset=-100,opacity=0,y=-24,clipPath='inset(0% 48% 0% 48%)'),
                .06+t*.34,.92,'power1.in')
        elif focused_shape:
            cue(name,'resolve',dict(opacity=opacity),dict(opacity=0),.06+t*.25,.77,'power2.in')
        elif action=='trace' and 'strokeDashoffset' in enter:
            cue(name,'resolve',dict(strokeDashoffset=0,opacity=opacity),
                dict(strokeDashoffset=-100,opacity=0),.12+t*.46,.94,'power2.in')
        else:
            cue(name,'resolve',dict(**origin,scaleX=1,scaleY=1,opacity=opacity),
                dict(**origin,scaleX=.08,scaleY=.08,opacity=0),.18+t*.42,1,'power3.in')

    if score.get('entry') not in ENTRY or score.get('exit') not in EXIT:
        raise ValueError('需要明确入场与退场')
    a=number(score,'textAt',.31,.08,.56)
    if craft:
        a=min(a,.28)
    drift=number(score,'drift',42,-145,145)
    cue('aura','build',dict(opacity=0,scaleX=.06,scaleY=.08),dict(opacity=.85,scaleX=1,scaleY=1),0,.65)
    cue('aura','breathe',dict(opacity=.85),dict(opacity=.39),ease='sine.inOut',repeat=5,yoyo=True)
    cue('ray','build',dict(scaleX=0,opacity=0),dict(scaleX=1,opacity=1),a*.6,a+.22)
    cue('ray','breathe',dict(scaleX=1,opacity=1),dict(scaleX=.45,opacity=.22),ease='sine.inOut',repeat=7,yoyo=True)
    cue('sparks','build',dict(opacity=0,scaleX=.02,scaleY=.02),dict(opacity=.88,scaleX=1,scaleY=1),a,1)
    cue('sparks','breathe',dict(y=0,rotation=0),dict(y=-48,rotation=drift),ease='none')
    cue('sparks','resolve',dict(opacity=.88,scaleX=1,scaleY=1),dict(opacity=0,scaleX=1.63,scaleY=1.63),0,.9)
    for item in ('ray','aura'):
        cue(item,'resolve',dict(scaleY=1),dict(scaleY=0),.18,.88,'power3.in')
    initial={'slice':dict(x=-62,skewX=-34),'rise':dict(y=84,rotation=13),
             'surge':dict(scaleX=1.8,scaleY=1.8),'focus':dict(scaleX=.25,y=-24)}[score['entry']]
    stagger=dict(amountMs=223,order='center' if score['entry']=='focus' else 'forward')
    if focus:
        initial=dict(x=-94,skewX=-26,scaleX=1.25) if bridge else dict(x=-14,y=-42,skewX=-15)
        stagger=dict(amountMs=142,order='center',groupSize=3) if bridge else dict(amountMs=199,order='forward')
    if lit:
        from .precision_lighting import score_light, signal
        pulse=number(score,'pulseMs',1450,900,2350)
        a=ignition if sequence else max(.17,min(.235,a))
        score_light(cue,signal(layers),pulse,a,score['exit'])
        initial=(dict(x=-174,skewX=-34,scaleX=1.42) if bridge else
                 dict(x=-49,y=-98,skewX=-19,scaleY=1.46))
        if score['entry']=='rise':
            initial['y']=86
        elif score['entry']=='surge':
            initial['scaleX']=1.85
        for i,layer in enumerate(layers):
            if layer['kind']=='visor' and layer.get('brow'):
                cue(f'part{i} .geo-needle','resolve',dict(rotation=0),dict(rotation=540),0,.64,'power3.in')
        if bridge:
            for target,travel in [('echo',156),('trail',-127)]:
                cue(target,'resolve',dict(opacity=0,x=0),dict(opacity=.83,x=travel),.13,.53,'power2.in')
                cue(target,'resolve',dict(opacity=.83,x=travel),dict(opacity=0,x=travel*2),.53,.84)
    settled={k:1 if k.startswith('scale') else 0 for k in initial}
    cue('type','build',dict(opacity=0),dict(opacity=1),a,a+(.09 if lit else .17))
    for layer in ('main','outline'):
        cue(layer+' .wt-w','build',dict(opacity=0,**initial),dict(opacity=1,**settled),
            a,.97 if sequence else .75 if bridge or lit else .94,ease='expo.out' if bridge or lit else 'power2.out',stagger=stagger)
    cue('echo','build',dict(opacity=0,x=146,scaleX=1.35),dict(opacity=.9,x=34,scaleX=1.07),a,a+.17)
    cue('echo','build',dict(opacity=.9,x=34,scaleX=1.07),dict(opacity=0,x=0,scaleX=1),a+.17,.78 if lit else .99)
    if craft:
        if not focus:
            cue('outline','breathe',{'--caption-glow':0},{'--caption-glow':1},
                durationMs=1180,sustain=True,yoyo=True,ease='sine.inOut')
        cue('glint','breathe',{'--caption-sheen':0},{'--caption-sheen':100},
            durationMs=pulse if lit else 1670,sustain=True,ease='power1.inOut')
        cue('glint','resolve',dict(opacity=1),dict(opacity=0),0,.19)
        for layer in ('main','outline'):
            cue(layer+' .wt-w','resolve',dict(scaleY=1,y=0,opacity=1),
                dict(scaleY=.04,y=-9,opacity=0),.16,.86,'power2.in',
                stagger=dict(amountMs=235,order='reverse'))
    else:
        cue('glint','breathe',{'--caption-sheen':0},{'--caption-sheen':100},repeat=2,ease='sine.inOut')
    cue('core','build',dict(opacity=0,scaleX=.02,scaleY=.02),dict(opacity=1,scaleX=1,scaleY=1),a,a+.27)
    cue('core','breathe',dict(opacity=1,rotation=0),dict(opacity=.25,rotation=32),repeat=5,yoyo=True,ease='sine.inOut')
    cue('core','resolve',dict(opacity=1,scaleX=1),dict(opacity=0,scaleX=3),.15,.8)
    cue('trail','build',dict(opacity=0,x=-210,scaleY=1.55),dict(opacity=.65,x=-73,scaleY=1.14),a*.64,a+.13)
    cue('trail','build',dict(opacity=.65,x=-73,scaleY=1.14),dict(opacity=0,x=0,scaleY=1),a+.13,.9)
    if not bridge:
        cue('trail','resolve',dict(opacity=0,x=0),dict(opacity=.58,x=85),.15,.68)
    cue('sub','build',dict(opacity=0,y=25),dict(opacity=1,y=0),.65,1)
    cue('sub','resolve',dict(opacity=1,y=0),dict(opacity=0,y=14),0,.4)
    if not bridge:
        cue('echo','resolve',dict(opacity=0,x=0),dict(opacity=.87,x=-48),.04,.53)
    out={'cut':dict(scaleY=.02,skewX=-30),'lift':dict(y=-110),'collapse':dict(scaleX=.02),
         'scatter':dict(scaleX=1.6,scaleY=1.38)}[score['exit']]
    if bridge:
        # Offset the rigid cut until the letter groups have begun to close.
        # Letter contours stay single during release, with no reverse echo.
        cue('type','resolve',dict(opacity=1,x=0,skewX=0,scaleY=1),
            dict(opacity=0,x=134,skewX=-24,scaleY=.14),.3,.83,'power2.in')
    elif focus and not lit:
        out=dict(y=-28,scaleY=.35)
    if not bridge:
        cue('type','resolve',dict(opacity=1,**{k:1 if k.startswith('scale') else 0 for k in out}),
            dict(opacity=0,**out),.1,.91,'power2.in')
    if sequence:
        tracks[:]=[t for t in tracks if t['selector'] not in ('.mg-dust','.mg-splinters')
                   and not ('mg-runner' in content['cueHtml'] and t['selector']=='.mg-orbit' and t['phase']=='breathe')]
    if craft:
        # Reserve eight reading tracks for type, shared light and particles.
        # Dense drawings still assemble/disassemble every piece.
        reading=[t for t in tracks if t['phase']=='breathe' and t['selector'].startswith('.mg-part')]
        for track in reading[12 if lit else 16:]:
            tracks.remove(track)
    motion=dict(version=3,runtime='gsap',tracks=tracks,buildMs=number(score,'build',1250,600,1600),
                resolveMs=number(score,'resolve',700,360,1000))
    if 'atmosphere' in style:
        motion.update(version=4,atmosphere=style['atmosphere'])
    return WebThemeDocument.from_dict(dict(name=idea['name'],concept=idea['design'],
             notes=f'精绘分镜 · {len(layers)} 组几何 · {features} 处结构 · {len(tracks)} 轨'
                   +(' · 未编号动作按顺序绑定，其余层默认入场' if ordered else ''),
             motionSpec=motion,**content)).validate()
