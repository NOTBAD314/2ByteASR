"""MotionSpec v4. Shared clocks for a rigid landing and a diagonal print reveal."""
from dataclasses import dataclass


def guidance():
    from ..runtime_paths import detect_install_root
    from .design_guidance import _document
    path=detect_install_root()/'assets/design-skills/motion-choreography/SKILL.md'
    stat=path.stat()
    return _document(str(path),stat.st_mtime_ns,stat.st_size).decode('utf8').split('---',2)[-1].strip()


@dataclass(frozen=True)
class Beats:
    ready: float
    lag: float
    contact: float
    hit: float

    @classmethod
    def for_score(cls, score):
        span=score['build']
        cue=round(min(170,max(105,span*.125)))
        return cls(cue/span,58/span,.49+(score['ignition']-.40)*.42,.4)


def sequence(add, row, score):
    beat=Beats.for_score(score)
    a,lag,c,h=beat.ready,beat.lag,beat.contact,beat.hit

    def enter(part,start,end,src,dst,ease='power3.out',**opts):
        add(part,'build',start,end,src,dst,ease,**opts)

    def leave(part,start,end,src,dst,ease='power3.in'):
        add(part,'resolve',start,end,src,dst,ease)

    if row['medium']=='voxel':
        # The contact surface draws first. The tool and letters share the same drop.
        enter('ax-wing',0,a+.14,dict(opacity=0,scaleX=.03),dict(opacity=1,scaleX=1))
        for part,delay,height in [('ax-actor',0,192),('mg-title',lag,165),('ax-companion',lag*1.2,175)]:
            start=a+delay
            touch=c+delay*.65
            enter(part,start,start+.195,dict(opacity=0),dict(opacity=1),'sine.inOut')
            enter(part,start,touch,dict(y=-height),dict(y=0),'power1.in')
            enter(part,touch,touch+.085,dict(y=0),dict(y=-13),'power2.out')
            enter(part,touch+.085,touch+.21,dict(y=-13),dict(y=0),'power1.in')
        enter('mg-main .wt-w',a+lag,c+lag,dict(y=-22),dict(y=0),'power1.in',
              stagger=dict(amountMs=54,order='forward'))
        origin='15% 85%'
        def swing(start,end,angle,target,ease):
            leave('ax-companion',start,end,dict(rotation=angle,transformOrigin=origin),
                  dict(rotation=target,transformOrigin=origin),ease)
        swing(0,.19,0,-24,'power2.out')
        swing(.19,h,-24,49,'power3.in')
        swing(h,.66,49,17,'power3.out')
        leave('ax-companion',.19,h,dict(x=0),dict(x=92),'power2.in')
        leave('ax-companion',h,.82,dict(x=92),dict(x=-44),'power2.out')
        for part,x,y in [('ax-accent',-85,34),('ax-detail',63,-99)]:
            leave(part,h,.77,dict(x=0,y=0,opacity=1),dict(x=x,y=y,opacity=0),'power1.in')
        # The rasterizer uses this exact start time to launch glyph fragments.
        leave('mg-main .wt-w',h,.95,dict(y=0),dict(y=112))
        leave('mg-title',.74,.98,dict(opacity=1),dict(opacity=0))
        leave('ax-actor',h,h+.08,dict(y=0),dict(y=-18),'power2.out')
        leave('ax-actor',h+.08,.94,dict(y=-18,scaleX=1,scaleY=1,opacity=1),
              dict(y=158,scaleX=.18,scaleY=.18,opacity=0),'power1.in')
        leave('ax-companion',.57,.95,dict(opacity=1,y=0),dict(opacity=0,y=142))
        leave('ax-wing',h+.075,.92,dict(opacity=1,scaleX=1),dict(opacity=0,scaleX=.015))
        for i in range(4):
            part=f'ax-chip{i}'
            for phase,t in [('build',c+i*lag*.31),('resolve',h+i*.009)]:
                drift=(-1 if i%2==0 else 1)*(37+i*14)
                peak=dict(x=drift,y=-49-i*5,opacity=1)
                add(part,phase,t,t+.105,dict(x=0,y=0,opacity=0),peak,'power2.out')
                add(part,phase,t+.105,t+.32,peak,dict(x=drift*2,y=22,opacity=0),'power2.in')
    else:
        enter('ax-bloom',0,a,dict(opacity=0),dict(opacity=0))
        # Use the printed strips as the opening cue, not a separate overlay.
        enter('ax-tape',0,a+.16,dict(opacity=0,scaleX=.015),dict(opacity=1,scaleX=1),'power4.out')
        for part,offset,distance in [('ax-main',0,408),('mg-type',lag,356),
                                     ('ax-wing',lag*1.7,318),('ax-detail',lag*2,280)]:
            start=a+offset
            touch=c+offset*.42
            enter(part,start,start+.16,dict(opacity=0),dict(opacity=1),'sine.inOut')
            enter(part,start,touch,dict(x=-distance,y=round(distance*.155)),
                  dict(x=11,y=-2),'power4.out')
            enter(part,touch,touch+.19,dict(x=11,y=-2),dict(x=0,y=0),'power2.out')
            leave(part,.16+offset*.5,.80+offset*.6,dict(x=0,y=0,opacity=1),
                  dict(x=distance,y=-round(distance*.155),opacity=0))
        enter('ax-glow',a,a+.22,dict(opacity=0),dict(opacity=1))
        enter('mg-sub',c,.84,dict(opacity=0),dict(opacity=1))
        enter('ax-echo',a+lag,c-.09,dict(x=-97,opacity=0),dict(x=29,opacity=.85))
        enter('ax-echo',c-.09,c+.13,dict(x=29,opacity=.85),dict(x=0,opacity=0))
        leave('ax-echo',0,.22,dict(x=0,opacity=0),dict(x=-32,opacity=.9),'power2.out')
        leave('ax-echo',.22,.58,dict(x=-32,opacity=.9),dict(x=126,opacity=0))
        leave('ax-glow',.04,.62,dict(opacity=1),dict(opacity=0))
        leave('mg-sub',.1,.51,dict(opacity=1),dict(opacity=0))
        leave('ax-tape',.44,.98,dict(x=0,scaleX=1,opacity=1),dict(x=370,scaleX=.02,opacity=0))
        add('ax-sheen','breathe',0,1,{'--caption-sheen':0},{'--caption-sheen':100},
            'sine.inOut',durationMs=score['pulseMs'],sustain=True,yoyo=False)
        add('ax-raster','breathe',0,1,dict(y=-50),dict(y=49),'steps(20)',durationMs=920,sustain=True,yoyo=True)
        from .graphic_finish import motion
        def hold(*_):raise ValueError('Unexpected free-running body motion')
        motion(row,add,hold)


def audit(tracks, medium, span):
    """Reject missing lead, unsynchronised starts or rigid stepped travel."""
    def first(selector):
        return min(t['start'] for t in tracks if t['phase']=='build' and t['selector']=='.'+selector)*span
    pixel=medium=='voxel'
    lead,body,follow=('ax-wing','ax-actor','mg-title') if pixel else ('ax-tape','ax-main','mg-type')
    if first(lead)!=0 or not 80<=first(body)<=180 or not 40<=first(follow)-first(body)<=80:
        raise ValueError('需要预备拍和紧密错峰的主动作')
    for t in tracks:
        if t['phase']=='build' and t['start']==0 and t['from'].get('opacity')!=0:
            raise ValueError('首拍必须从透明开始')
        if t['phase']!='breathe' and {'x','y'}.intersection(t['to']) and t['ease'].startswith('steps'):
            raise ValueError('先缓动再吸附，禁止匀速跳格')
