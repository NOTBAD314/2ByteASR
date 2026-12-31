"""A bounded crash journal. One fixed-size slot holds only integers."""
from pathlib import Path
import itertools
import mmap
import struct

# Stable numeric identifiers only. Do not persist dynamic module names.
FRAMES=('other','studio_ui','studio_timeline','studio_export_ui','studio_project','unified_background',
        'project_disk','native_intent','document_client','unified_document','unified_storage',
        'studio_project_controller','playback_gc_budget','persistence_queue','studio_save',
        'native_projection','studio_cue_controller','studio_playback_flow','timeline_paint','list_map',
        'app_events','studio_workspace','studio_mpv','export_setup_page','export_subtitle_page',
        'unified_preflight','history_drawer_ui','studio_hub','studio_readiness','studio_loading',
        'recorder','resources','document_receipts','verify_document_matched','reproduce')

# Append new codes only. Unknown stages never become user-controlled strings.
OPEN=('ipc','transaction','save','autosave','projection','ffmpeg','encode')
CODES=('begin','operation','dispatch','input','command','transaction','ipc','reply','worker','core',
       'lock','projection','refresh','layout','timeline','list','paint','seek','desktop','mpv_video',
       'switch','ffmpeg','background','cache','save','autosave','gc','stall','timer','queued','update',
       'readback','frame','encode','playback','stack','resource','stack_line')+tuple('open_'+s for s in OPEN)
CODE={name:i for i,name in enumerate(CODES)}
HEADER=struct.Struct('<8sII')
SLOT=struct.Struct('<QQQQQQQIIQ')
MAGIC=b'TBLAB002'


class Journal:
    """Map and prefault once, outside measurement. No per-event system call or flush."""
    def __init__(self,path,capacity=4096):
        if not 2<=capacity<=65536:
            raise ValueError('invalid ring size')
        self.capacity=capacity
        self.sequence=itertools.count(1)
        size=HEADER.size+capacity*SLOT.size
        with Path(path).open('x+b') as f:
            f.truncate(size)
            self.view=mmap.mmap(f.fileno(),size,access=mmap.ACCESS_WRITE)
        self.view[:]=bytes(size)
        HEADER.pack_into(self.view,0,MAGIC,capacity,SLOT.size)

    def append(self,stage,start,end,trace,revision,lane,ident,parent):
        code=CODE.get(stage)
        view=self.view
        if code is None or view is None:
            return
        seq=next(self.sequence)
        position=HEADER.size+((seq-1)%self.capacity)*SLOT.size
        # The two sequence words must agree, including after wrapping or a torn write.
        SLOT.pack_into(view,position,seq,start,end,trace,revision,ident,parent,lane,code,seq)

    def stack(self,event_id,stamp,frames):
        for name,line in frames[:16]:
            module=FRAMES.index(name) if name in FRAMES else 0
            if type(line) is int and 0<line<100000:
                self.append('stack_line',stamp,stamp,0,0,module,line,event_id)

    def close(self):
        view,self.view=self.view,None
        if view is not None:
            view.close()


def recover(path):
    with Path(path).open('rb') as f:
        head=f.read(HEADER.size)
        if len(head)!=HEADER.size:
            raise ValueError('missing flight header')
        magic,n,width=HEADER.unpack(head)
        if magic!=MAGIC or width!=SLOT.size or not 2<=n<=65536:
            raise ValueError('invalid flight header')
        events={}
        for i in range(n):
            slot=f.read(width)
            if len(slot)!=width:
                break
            seq,t,end,trace,rev,ident,parent,lane,code,copy=SLOT.unpack(slot)
            if (not seq or seq!=copy or (seq-1)%n!=i or code>=len(CODES) or end<t or
                    max(t,end,trace,rev,ident,parent)>=2**63):
                continue
            events[seq]=dict(stage=CODES[code],start=t,end=end,trace=trace,rev=rev,lane=lane,
                             id=ident,parent=parent)
    if not events:
        raise ValueError('no committed events')
    last=max(events)
    rows=[events[k] for k in sorted(events) if k>last-n]
    stacks={r['id']:r for r in rows if r['stage']=='stack'}
    for r in rows:
        if r['stage']=='stack_line' and r['parent'] in stacks and r['lane']<len(FRAMES):
            stacks[r['parent']].setdefault('frames',[]).append([FRAMES[r['lane']],r['id']])
    rows=[r for r in rows if r['stage']!='stack_line']
    if not rows:
        raise ValueError('no event headers')
    completed={r['id'] for r in rows if not r['stage'].startswith('open_') and r['stage']!='begin'}
    output=[]
    for r in rows:
        stage=r['stage']
        if stage=='begin' or stage.startswith('open_'):
            if r['id'] in completed:
                continue
            # Only the final observation is a lower bound. No invented end time.
            r.update(partial=1,stage='operation' if stage=='begin' else stage[5:])
        output.append(r)
    return output
