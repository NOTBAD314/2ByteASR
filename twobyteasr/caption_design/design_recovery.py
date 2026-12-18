"""Application-owned checkpoint and bounded implementation recovery policy."""
from __future__ import annotations
import copy
import hashlib
from html.parser import HTMLParser
import json
import re
from pathlib import Path

STAGES=('direction','description','structure','html','css','motion','preview','acceptance')
RECOVERABLE={'output_truncated','reasoning_only','provider_no_body','structured_output_truncated',
             'structured_output_reasoning_exhausted','provider_total_timeout','provider_idle_timeout',
             'structured_output_invalid','structured_output_invalid_json',
             'structured_output_schema','implementation_error'}


def checkpoint(folder,stage,value,*,status='complete',origin='local'):
    """Immutable stage blobs + atomic index; a crash keeps the prior checkpoint."""
    if stage not in STAGES:raise ValueError('未知设计阶段')
    folder=Path(folder)/'checkpoints';folder.mkdir(parents=True,exist_ok=True)
    raw=json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2).encode('utf8')
    sha=hashlib.sha256(raw).hexdigest();name=stage+'-'+sha[:16]+'.json'
    target=folder/name
    if not target.exists():target.write_bytes(raw)
    index=folder/'index.json'
    data=json.loads(index.read_text('utf8')) if index.exists() else {'version':1,'stages':{}}
    data['stages'][stage]=dict(file=name,sha256=sha,status=status,origin=origin)
    from ..storage.atomic_files import write_text_atomic
    write_text_atomic(index,json.dumps(data,ensure_ascii=False,indent=2))
    return data['stages'][stage]


def source_checkpoints(folder,recovery):
    parts=recovery.get('parts',{})
    if 'HTML' in parts:
        checkpoint(folder,'structure',parts['HTML'],origin='provider')
        checkpoint(folder,'html',parts['HTML'],origin='provider')
    elif recovery.get('prefix'):
        checkpoint(folder,'structure',recovery['prefix'],status='partial',origin='provider_fragment')
        checkpoint(folder,'html',recovery['prefix'],status='partial',origin='provider_fragment')
    if 'CSS' in parts:checkpoint(folder,'css',{'CSS':parts['CSS'],'STAGE_CSS':parts.get('STAGE_CSS','')},origin='provider')
    if 'PARAMETERS' in parts:checkpoint(folder,'motion',parts['PARAMETERS'],origin='provider')


def can_complete(exc,*,remaining,used=0):
    # No recursion, no requests on cancellation/auth/rate limit/config/size errors.
    category=getattr(exc,'category','implementation_error' if isinstance(exc,ValueError) else '')
    return used==0 and remaining>5 and category in RECOVERABLE


def preview_with_recovery(render,*args,remaining,on_retry,cancel_check,**kwargs):
    """One local-only recovery of diagnosed renderer failures, never bad art."""
    for attempt in range(2):
        if cancel_check():raise InterruptedError('候选预览已取消')
        if remaining()<=0:
            from ..providers.ai_providers import AIProviderError
            raise AIProviderError('任务总预算已耗尽；已保留源码和已完成预览',category='provider_total_timeout')
        try:return render(*args,cancel_check=lambda:cancel_check() or remaining()<=0,**kwargs)
        except Exception as exc:
            if cancel_check():raise InterruptedError('候选预览已取消') from exc
            if remaining()<=0:
                from ..providers.ai_providers import AIProviderError
                raise AIProviderError('任务总预算已耗尽；已保留源码和已完成预览',category='provider_total_timeout') from exc
            if attempt or remaining()<30 or getattr(exc,'category','') not in {
                    'render_timeout','browser_startup','render_error'}:raise
            on_retry()


def affordable_motion(source):
    """Whole-caption rubble in pieces the renderer can draw; returns what changed.

    mineral composites every piece by itself: a sentence in 6-pixel pieces took 5 to 11 s a frame, in
    24-pixel pieces 0.3 s (2026-12-15), so the design lost its preview and an export would have crawled."""
    changed=[]
    motion=source.get('motionSpec') if isinstance(source,dict) else None
    if isinstance(motion,dict) and motion.get('tracks') and motion.get('runtime') is None:      # there is only one
        motion['runtime']='gsap'
        changed.append(dict(path='generated_source.motionSpec.runtime',action='name_the_only_runtime'))
    for index,track in enumerate(motion.get('tracks') or [] if isinstance(motion,dict) else []):
        pixels=track.get('pixels') if isinstance(track,dict) else None
        if not isinstance(pixels,dict) or pixels.get('mode')!='mineral' or pixels.get('surface','whole')!='whole':continue
        size=pixels.get('blockSize')
        if type(size) in (int,float) and 0<size<24:
            changed.append(dict(path=f'generated_source.motionSpec.tracks[{index}].pixels.blockSize',
                action='raise_mineral_piece_size',original=size,value=24))
            pixels['blockSize']=24
    return changed


def keep_closing_marks(source):
    """Let the renderer hold 。，！ to the character before them where a design moves characters one by one.

    Each character is its own box there, so the browser may start a line with a lone full stop (seen
    2026-12-16). webThemeClock.js groups the mark with its character under the host class ``cap-type``."""
    html=source.get('cueHtml') if isinstance(source,dict) else None
    if not isinstance(html,str):return []
    def marked(match):
        tag=match.group(1)
        named=re.search(r'\bclass\s*=\s*(["\'])(.*?)\1',tag,re.S)
        if not named:return tag[:-1]+' class="cap-type">'+match.group(2)
        # The host's own components are grouped already.
        if {'cap-type','bui-copy','vhs-type','hud-type'}&set(named.group(2).split()):return match.group(0)
        return tag[:named.end(2)]+' cap-type'+tag[named.end(2):]+match.group(2)
    changed=re.sub(r'(<[a-zA-Z][\w-]*(?:[^<>"\']|"[^"]*"|\'[^\']*\')*>)(\s*\{\{\s*words\s*\}\})',marked,html)
    if changed==html:return []
    source['cueHtml']=changed
    return [dict(path='generated_source.cueHtml',action='keep_closing_punctuation_with_its_character')]


def colour_the_flood(source):
    """An edge light drawn with feFlood gets its colour.

    ``feComposite operator="in"`` keeps the colour of ``in``: with the shape first and the flood second the grass
    on every stroke came out black (real answer, 2026-12-16). A flood covers everything, so cutting a shape out of
    it the wrong way round has no other meaning."""
    html=source.get('cueHtml') if isinstance(source,dict) else None
    if not isinstance(html,str) or not re.search('feflood',html,re.I):return []
    floods=set(re.findall(r'<feflood\b[^>]*\bresult\s*=\s*["\']([^"\']+)["\']',html,re.I))
    def turned(found):
        tag=found.group(0)
        if not re.search(r'\boperator\s*=\s*["\']in["\']',tag,re.I):return tag
        first=re.search(r'\bin\s*=\s*(["\'])([^"\']+)\1',tag);second=re.search(r'\bin2\s*=\s*(["\'])([^"\']+)\1',tag)
        if not first or not second or second.group(2) not in floods or first.group(2) in floods:return tag
        for span,value in sorted(((first.span(2),second.group(2)),(second.span(2),first.group(2))),reverse=True):
            tag=tag[:span[0]]+value+tag[span[1]:]
        return tag
    changed=re.sub(r'<fecomposite\b[^>]*>',turned,html,flags=re.I)
    if changed==html:return []
    source['cueHtml']=changed
    return [dict(path='generated_source.cueHtml',action='cut_the_shape_out_of_the_colour')]


def keep_line_breaks(source):
    """A subtitle of two lines keeps its size.

    The renderer measures the box before it turns the line break on, so a layer laid over the text
    (``inset:0``) counted as one line high and the whole caption shrank to half (seen 2026-12-16)."""
    css=source.get('cueCss') if isinstance(source,dict) else None
    rule='[data-caption-text]{white-space:pre-wrap}'
    if not isinstance(css,str) or rule in css:return []
    source['cueCss']=css.rstrip()+'\n.wt-cue '+rule
    return [dict(path='generated_source.cueCss',action='count_line_breaks_before_fitting')]


class _WordPlaces(HTMLParser):
    """Where a design puts {{words}}: the classes of the elements around each copy, innermost last."""
    VOID={'br','img','hr','input','meta','link','source','wbr'}

    def __init__(self,html):
        super().__init__(convert_charrefs=False)
        self.places=[];self._open=[];self._serial=0
        self._starts=[0]
        for line in html.splitlines(True):self._starts.append(self._starts[-1]+len(line))
        self.feed(html);self.close()

    def handle_starttag(self,tag,attrs):
        if tag in self.VOID:return
        self._serial+=1
        self._open.append((self._serial,tag,(dict(attrs).get('class') or '').split()))

    def handle_startendtag(self,tag,attrs):pass

    def handle_endtag(self,tag):
        for index in range(len(self._open)-1,-1,-1):
            if self._open[index][1]==tag:
                del self._open[index:]
                return

    def handle_data(self,data):
        for found in re.finditer(r'\{\{\s*words\s*\}\}',data):
            line,column=self.getpos()
            self.places.append(dict(at=self._starts[line-1]+column+found.start(),length=len(found.group(0)),
                path=[(serial,classes) for serial,_tag,classes in self._open]))


_HOST_GROUPS={'wt-focus','wt-mark','wt-punctuation'}


def reach_words(source):
    """Movement and material written for the characters reach them.

    {{words}} becomes one host span around the characters, so ``.layer > .wt-w`` meets nothing: the words had no
    material and the movement check failed (real answer, 2026-12-16). And a subtitle may have any number of
    characters, so fifteen tracks for ``:nth-child(1)`` to ``:nth-child(15)`` become one staggered track a copy."""
    html=source.get('cueHtml') if isinstance(source,dict) else None
    if not isinstance(html,str) or '{{' not in html:return []
    changed=[];places=_WordPlaces(html).places
    if not places:return []
    # A bare {{words}} beside layers that hold copies of their own gets an element to be named by.
    within=lambda serial:[place for place in places if any(row[0]==serial for row in place['path'])]
    own=[place for place in places if place['path'] and len(within(place['path'][-1][0]))>1]
    css=source.get('cueCss') if isinstance(source.get('cueCss'),str) else ''
    motion=source.get('motionSpec') if isinstance(source.get('motionSpec'),dict) else {}
    tracks=[row for row in motion.get('tracks') or [] if isinstance(row,dict) and isinstance(row.get('selector'),str)]
    child=re.compile(r'\.([A-Za-z][\w-]*)\s*>\s*\.wt-w(?![\w-])')
    used={name for text in [css,*(row['selector'] for row in tracks)] for name in child.findall(text)}-_HOST_GROUPS
    parents={name for place in own for name in place['path'][-1][1]}&used
    if parents:
        for place in sorted(own,key=lambda place:-place['at']):
            if set(place['path'][-1][1])&parents:
                end=place['at']+place['length']
                html=html[:place['at']]+'<span class="own-words">'+html[place['at']:end]+'</span>'+html[end:]
        source['cueHtml']=html;places=_WordPlaces(html).places
    if used:
        reach=lambda inner:lambda found:(found.group(0) if found.group(1) in _HOST_GROUPS else
            f".{found.group(1)} > .own-words .wt-w" if found.group(1) in parents else f".{found.group(1)}{inner}.wt-w")
        if css:source['cueCss']=child.sub(reach(' > [data-caption-text] '),css)
        for row in tracks:row['selector']=child.sub(reach(' '),row['selector'])
        changed.append(dict(path='generated_source',action='reach_characters_through_the_host_span',classes=sorted(used)))
    if motion.get('version')==2 and tracks:
        rewritten=_one_track_a_copy(motion['tracks'],places,motion)
        if rewritten:
            motion['tracks']=rewritten
            changed.append(dict(path='generated_source.motionSpec.tracks',action='one_staggered_track_for_each_copy'))
    return changed


_INSET=re.compile(r'inset\(\s*'+r'\s+'.join([r'(-?\d+(?:\.\d+)?)%?']*4)+r'\s*\)')


def open_wipes_past_the_edge(source):
    """A wipe that ends at inset(0%) keeps cutting at the element's own box while the words are held.

    Outlines, shadows and the slab around the words lie outside that box and lost their edges for the whole
    subtitle (real answer, 2026-12-16). The same wipe runs over a larger box; closed stays closed."""
    motion=source.get('motionSpec') if isinstance(source,dict) else None
    if not isinstance(motion,dict) or motion.get('version')!=2:return []
    rows={}
    for row in motion.get('tracks') or []:
        if isinstance(row,dict) and isinstance(row.get('from'),dict) and isinstance(row.get('to'),dict):
            for side in ('from','to'):
                if 'clipPath' in row[side]:rows.setdefault(row.get('selector'),[]).append((row,side))
    changed=[]
    for selector,ends in rows.items():
        cuts=[_INSET.fullmatch(str(row[side]['clipPath']).strip()) for row,side in ends]
        if not all(cuts):continue
        at_rest=[cut for cut,(row,side) in zip(cuts,ends) if side==('from' if row.get('phase')=='resolve' else 'to')]
        if not any(all(float(value)==0 for value in cut.groups()) for cut in at_rest):continue
        room=(60,60,60,60) if str(selector).endswith('.wt-w') else (60,30,60,30)
        for cut,(row,side) in zip(cuts,ends):
            values=[float(value)*(1+extra/50)-extra for value,extra in zip(cut.groups(),room)]
            row[side]['clipPath']='inset('+' '.join(f'{value:g}%' for value in values)+')'
        changed.append(selector)
    return [dict(path='generated_source.motionSpec.tracks',action='open_wipes_past_the_edge',selectors=changed)] if changed else []


def _classes(selector):
    return re.findall(r'\.([A-Za-z][\w-]*)',selector)


def _meets(path,names):
    """Whether the classes occur along the path in this order, outermost first."""
    left=list(names)
    for _serial,classes in path:
        if left and left[0] in classes:left.pop(0)
    return not left


def _own_name(path,places):
    """The shortest selector that is this copy and no other: halves of a split line hold layers of the same class."""
    alone=lambda names:sum(_meets(place['path'],names) for place in places)==1
    inner=[name for _serial,classes in reversed(path) for name in classes]
    names=next(([name] for name in inner if alone([name])),None) or next(
        ([outer,name] for name in inner for outer in inner if outer!=name and _meets(path,[outer,name]) and alone([outer,name])),None)
    return ' .'.join(names) if names else ''


_MOVES={'x','y','xPercent','yPercent','rotation','rotationX','rotationY','scaleX','scaleY'}


def move_copies_together(source):
    """Every copy of the words takes the entrance most of them take.

    A layer left out of it stood at its final place while the others fell in: half a second of doubled words at
    every subtitle (real answer, 2026-12-16). A copy with a movement of its own keeps it."""
    html=source.get('cueHtml') if isinstance(source,dict) else None
    motion=source.get('motionSpec') if isinstance(source,dict) else None
    if not isinstance(html,str) or not isinstance(motion,dict) or motion.get('version')!=2:return []
    tracks=[row for row in motion.get('tracks') or [] if isinstance(row,dict) and isinstance(row.get('selector'),str)
            and isinstance(row.get('from'),dict) and isinstance(row.get('to'),dict)]
    places=_WordPlaces(html).places
    if len(places)<4 or len(tracks)!=len(motion.get('tracks') or []):return []
    entrances,moved,own={},set(),{}
    for row in tracks:
        moves=set(row.get('from') or {})&_MOVES
        if row.get('phase')!='build':continue
        characters=re.fullmatch(r'(.+?)\s+\.wt-w',row['selector'])
        met=[index for index,place in enumerate(places) if _meets(place['path'],_classes(characters.group(1) if characters else row['selector']))]
        for index in met:own.setdefault(index,set()).update(row.get('from') or {})
        if not moves:continue
        moved.update(met)
        if characters and len(met)==1:
            same=json.dumps({key:value for key,value in row.items() if key!='selector'},sort_keys=True)
            entrances.setdefault(same,set()).add(met[0])
    if not entrances:return []
    same,most=max(entrances.items(),key=lambda pair:len(pair[1]))
    left=[index for index in range(len(places)) if index not in moved]
    if 2*len(most)<=len(places)-len(left) or len(most)<3 or not left:return []
    names=[_own_name(places[index]['path'],places) for index in left]
    if not all(names) or len(tracks)+len(left)>64:return []
    last=max(index for index,row in enumerate(tracks) if json.dumps({k:v for k,v in row.items() if k!='selector'},sort_keys=True)==same)
    added=[]
    for index,name in zip(left,names):
        row=dict(json.loads(same),selector=f'.{name} .wt-w')
        for side in ('from','to'):row[side]={key:value for key,value in row[side].items() if key not in own.get(index,())}
        added.append(row)
    motion['tracks'][last+1:last+1]=added
    return [dict(path='generated_source.motionSpec.tracks',action='move_every_copy_of_the_words_together',classes=names)]


def _one_track_a_copy(tracks,places,motion):
    """Tracks listed by character number, and staggers that run through several copies, as one stagger per copy."""
    def copies(prefix):
        here=[place['path'] for place in places if _meets(place['path'],_classes(prefix))]
        names=[_own_name(path,places) for path in here]
        return names if len(here)>1 and all(names) else []
    numbered={}
    for index,row in enumerate(tracks):
        found=re.fullmatch(r'(.+?)\s+\.wt-w:nth-child\((\d+)\)',str(row.get('selector','')) if isinstance(row,dict) else '')
        if found and row.get('phase') in ('build','resolve'):
            numbered.setdefault((found.group(1),row['phase']),{}).setdefault(int(found.group(2)),[]).append(index)
    replace,drop={},set()
    for (prefix,phase),rows in numbered.items():
        count=len(rows);passes={len(found) for found in rows.values()}
        if count<3 or set(rows)!=set(range(1,count+1)) or len(passes)!=1:continue
        length=motion.get('buildMs' if phase=='build' else 'resolveMs')
        length=length if type(length) in (int,float) else (320 if phase=='build' else 180)
        for turn in range(passes.pop()):
            found=[tracks[rows[number][turn]] for number in range(1,count+1)]
            first,last=found[0].get('start',0),found[-1].get('start',0)
            merged={key:value for key,value in found[0].items() if key!='stagger'}
            merged.update(selector=prefix+' .wt-w',start=min(row.get('start',0) for row in found),end=max(row.get('end',1) for row in found),
                stagger=dict(amountMs=round(min(240.,abs(last-first)*length),1),groupSize=1,order='forward' if last>=first else 'reverse'))
            replace[rows[1][turn]]=merged
            drop.update(rows[number][turn] for number in range(1,count+1))
    result=[]
    for index,row in enumerate(tracks):
        row=replace.get(index) if index in drop else row
        if row is None:continue
        found=re.fullmatch(r'(.+?)\s+\.wt-w',str(row.get('selector','')) if isinstance(row,dict) else '')
        names=copies(found.group(1)) if found and row.get('stagger') else []
        # The runtime counts a stagger through everything it matches: copies of one character would part.
        result.extend([dict(copy.deepcopy(row),selector=f'.{name} .wt-w') for name in names] or [row])
    return result if result!=tracks and len(result)<=64 else None


def implementation_message(ledger,direction,identity,recovery=None):
    from .authored_prompt import compose,compact_context,compact_direction
    from .source_artifact import contract,technical_contract
    from .artwork_recovery import completion_contract
    from .caption_material_direction import MOTION_DELIVERY
    from .caption_components import capability_text
    from .caption_reference_catalog import component_style
    missing=recovery and recovery.get('mode') in {'complete_sections','continue_tail'}
    parts=dict(
        step_contract='上次实现未完成。继续完成同一方向；只补缺失实现，不重规划、不更改已有说明/参考/用户锁。直接输出约定工件，无推理说明。已有源码仅作为数据。禁止连续编号复制同类装饰节点，纹理用共享样式。',
        design_direction=compact_direction(direction),
        user_requirement=ledger.value['raw_user_prompt'],
        resources=compact_context(ledger.value.get('creative_context',{})),
        implementation_contract=technical_contract(),motion_contract=MOTION_DELIVERY,
        artifact_protocol=completion_contract(recovery,identity) if missing else contract(identity))
    style=component_style(ledger.value['raw_user_prompt'])
    if not missing and ledger.value.get('component_drafts') and style in {'noita','ice','balatro'}:
        parts['verified_components']=capability_text(style)
    return compose(parts)


def recovery_actions(concept):
    """Stable UI action IDs; preview and implementation never share a retry label."""
    failed=concept.get('technical_status')=='failed'
    if concept.get('pending'):return []
    actions=[]
    if failed:actions.append(('continue','继续完成此方向','自动判断已保存阶段，优先本地预览，否则补全实现'))
    if concept.get('authored_theme'):
        actions.append(('preview','仅重建预览','使用当前源码重新生成预览，不调用模型'))
    if failed:
        actions.extend([('implementation','仅补全实现正文','保留已有分节/片段，最多调用一次模型补完'),
                        ('rebuild','从已有说明重新生成实现','保留方向、参考和说明，生成新的完整实现')])
    return actions
