"""Premiere preset object references and frame-exact, cuts-only NLE interchange."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
import math
from pathlib import Path
import re
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree as ET

from ..playback.color_grading_engine import BASIC, grade_spec

TICKS = 254016000000
MAX_BYTES = 16*1024*1024
FIELDS = {'temperature':'temperature','tint':'tint','exposure':'exposure','contrast':'contrast','highlights':'highlights','shadows':'shadows','whites':'whites','blacks':'blacks','vibrance':'vibrance','saturation':'saturation'}


def _xml(data):
    if len(data)>MAX_BYTES:
        raise ValueError('XML 超出大小限制')
    if isinstance(data,bytes):
        data=data.decode('utf-16' if data[:2] in {b'\xff\xfe',b'\xfe\xff'} else 'utf-8-sig')
    data=re.sub(r'<!DOCTYPE\s+(fcpxml|xmeml)\s*>','',data,flags=re.I)
    if '\0' in data or re.search(r'<!\s*(?:DOCTYPE|ENTITY)',data,re.I):
        raise ValueError('不支持外部实体或 DTD')
    try:
        return ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError(f'无效的 XML: {exc}') from exc


@dataclass(frozen=True)
class Preset:
    name: str
    grade: dict
    mapped: tuple
    unsupported: tuple


def premiere_presets(data):
    """Read the Adobe PremiereData reference graph. Unknown effects stay explicit, never approximate silently."""
    root=_xml(data)
    if root.tag!='PremiereData':
        raise ValueError('不是 PremiereData 效果预设')
    objects={node.get('ObjectID'):node for node in root if node.get('ObjectID')}
    def ref(node,path):
        link=node.find(path); return objects.get(link.get('ObjectRef')) if link is not None else None
    groups=[]
    for tree in root.findall('TreeItem'):
        item=ref(tree,'TreeItemBase/Data')
        if item is not None and item.tag=='FilterPresetItem':
            links=item.findall('FilterPresets/FilterPreset'); groups.append((tree.findtext('TreeItemBase/Name') or 'Premiere', [objects.get(link.get('ObjectRef')) for link in links]))
    if not groups:
        groups=[(p.findtext('FilterMatchName') or 'Premiere',[p]) for p in root.findall('FilterPreset') if p.get('ObjectID')]
    result=[]
    for label,filters in groups:
        spec,mapped,losses={},{},[]
        for preset in filters:
            if preset is None:
                losses.append('缺失的效果引用');continue
            effect=preset.findtext('FilterMatchName',''); component=ref(preset,'Component')
            if effect.lower().strip() not in {'ae.adbe lumetri','adbe lumetri','lumetri color','ae.adbe lumetri color'} or component is None:
                losses.append(effect or '未知效果');continue
            if component.findtext('Component/Bypass','false').lower()=='true':
                losses.append(effect+': bypass');continue
            for slot in component.findall('Component/Params/Param'):
                param=objects.get(slot.get('ObjectRef'))
                if param is None:
                    losses.append('缺失的参数引用');continue
                name=param.findtext('Name',''); key=FIELDS.get(name.strip().lower())
                if not key or key in mapped:
                    losses.append(name or '(unnamed)');continue
                def convert(text):
                    value=float(text)
                    if key!='exposure':value=(value-(100 if key=='saturation' else 0))/100
                    if not math.isfinite(value) or not BASIC[key][0]<=value<=BASIC[key][1]:
                        raise ValueError('值超出范围')
                    return value
                try:
                    static=convert(param.findtext('CurrentValue'))
                    animation=param.findtext('Keyframes','').strip(); keys=[]
                    if animation or param.findtext('IsTimeVarying','false').lower()=='true':
                        if not animation:raise ValueError('无可读关键帧')
                        anchor=int(preset.findtext('AnchorInPoint','0'))
                        records=[record for record in re.split(r'[;\r\n]+',animation) if record.strip()]
                        initial=param.findtext('StartKeyframe','')
                        if initial and int(initial.split(',')[0])>=anchor and int(initial.split(',')[0])<int(records[0].split(',')[0]):records.insert(0,initial)
                        for record in records:
                            parts=record.strip().split(','); ticks=int(parts[0]); value=convert(parts[1]); when=1000*(ticks-anchor)/TICKS
                            if len(parts)>2 and parts[2].strip() not in {'','0'}:raise ValueError('非线性插值')
                            keys.append([when,value])
                        grade_spec({'keyframes':{key:keys}})
                    spec[key]=static; mapped[key]=name
                    if keys:spec.setdefault('keyframes',{})[key]=keys
                except (TypeError,ValueError,IndexError) as exc:
                    losses.append(f'{name}: {exc}')
        result.append(Preset(label,grade_spec(spec),tuple(mapped),tuple(losses)))
    if not result:raise ValueError('找不到效果预设')
    return tuple(result)


@dataclass(frozen=True)
class Cut:
    name: str
    source: str
    start: int
    source_in: int
    duration: int
    track: int = 1


@dataclass(frozen=True)
class Sequence:
    name: str
    fps: Fraction
    cuts: tuple

    def __post_init__(self):
        rate=Fraction(self.fps)
        if not 1<=rate<=240 or len(self.cuts)>100000:raise ValueError('帧率或片段数量无效')
        ends={}
        for cut in sorted(self.cuts,key=lambda cut:(cut.track,cut.start)):
            if any(type(value) is not int for value in (cut.track,cut.start,cut.source_in,cut.duration)) or not 1<=cut.track<=128 or cut.source_in<0 or cut.start<ends.get(cut.track,0) or cut.duration<=0 or not cut.source:
                raise ValueError('仅支持有源、无同轨重叠的正常速度视频切点')
            ends[cut.track]=cut.start+cut.duration


def _uri(source):
    if '://' in source:return source
    normalized=source.replace('\\','/')
    if normalized.startswith('//'):return 'file:'+quote(normalized,safe='/:')
    if re.match(r'^[A-Za-z]:/',normalized):return 'file:///'+quote(normalized,safe='/:')
    return 'file://'+quote(normalized,safe='/') if normalized.startswith('/') else quote(normalized,safe='/')


def source_path(uri):
    parts=urlsplit(uri)
    if parts.scheme=='file':
        name=unquote(parts.path)
        if re.match(r'^/[A-Za-z]:/',name):name=name[1:]
        return ('//'+parts.netloc if parts.netloc and parts.netloc!='localhost' else '')+name
    return unquote(uri) if not parts.scheme else uri


def _sub(parent,tag,text=None,**attrs):
    item=ET.SubElement(parent,tag,{key:str(val) for key,val in attrs.items()})
    if text is not None:item.text=str(text)
    return item


def _rate(parent,fps):
    base=round(fps); fractional=fps==Fraction(base*1000,1001)
    if fps!=base and not fractional:raise ValueError('xmeml/EDL 需要整数或标准 NTSC 帧率')
    rate=_sub(parent,'rate');_sub(rate,'timebase',base);_sub(rate,'ntsc',str(fractional).upper())


def to_xmeml(seq):
    root=ET.Element('xmeml',version='5'); node=_sub(root,'sequence',id='sequence-1')
    _sub(node,'name',seq.name);_sub(node,'duration',max((c.start+c.duration for c in seq.cuts),default=0));_rate(node,seq.fps)
    video=_sub(_sub(node,'media'),'video');sources={}
    for index in range(1,max((c.track for c in seq.cuts),default=1)+1):
        track=_sub(video,'track')
        for ordinal,cut in enumerate(sorted((c for c in seq.cuts if c.track==index),key=lambda c:c.start)):
            item=_sub(track,'clipitem',id=f'c{index}-{ordinal}');_sub(item,'name',cut.name);_rate(item,seq.fps)
            for key,value in [('start',cut.start),('end',cut.start+cut.duration),('in',cut.source_in),('out',cut.source_in+cut.duration)]:_sub(item,key,value)
            first=cut.source not in sources;file=_sub(item,'file',id=sources.setdefault(cut.source,'f'+str(len(sources)+1)))
            if first:_sub(file,'name',Path(cut.source).name);_sub(file,'pathurl',_uri(cut.source));_rate(file,seq.fps)
            source=_sub(item,'sourcetrack');_sub(source,'mediatype','video');_sub(source,'trackindex',1)
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)


def from_xmeml(data):
    root=_xml(data);node=root.find('sequence')
    if root.tag!='xmeml' or node is None:raise ValueError('缺少 xmeml 序列')
    def rate(at):
        value=int(at.findtext('rate/timebase','0'));return Fraction(value*1000,1001) if at.findtext('rate/ntsc','FALSE').upper()=='TRUE' else Fraction(value)
    fps=rate(node);cuts=[];files={file.get('id'):file.findtext('pathurl') for file in root.iter('file') if file.findtext('pathurl')}
    if node.find('.//transitionitem') is not None:raise ValueError('不支持转场，请先拆成普通切点')
    for track,layer in enumerate(node.findall('media/video/track'),1):
        for clip in layer.findall('clipitem'):
            file=clip.find('file');uri=clip.findtext('file/pathurl') or (files.get(file.get('id')) if file is not None else None)
            if not uri or clip.find('filter') is not None or (clip.find('rate') is not None and rate(clip)!=fps):raise ValueError('不支持嵌套、效果或混合帧率片段')
            start,end,src,out=[int(clip.findtext(key,'-1')) for key in ('start','end','in','out')]
            if end-start!=out-src:raise ValueError('不支持变速片段')
            cuts.append(Cut(clip.findtext('name',''),source_path(uri),start,src,end-start,track))
    return Sequence(node.findtext('name','Timeline'),fps,tuple(cuts))


def _sec(frames,fps):
    return str(Fraction(frames)/fps)+'s'


def _frames(value,fps):
    if not value.endswith('s'):raise ValueError('无效的 FCPXML 时间')
    frames=Fraction(value[:-1])*fps
    if frames.denominator!=1:raise ValueError('不支持非整帧切点')
    return int(frames)


def to_fcpxml(seq):
    root=ET.Element('fcpxml',version='1.10');resources=_sub(root,'resources');_sub(resources,'format',id='fmt',frameDuration=_sec(1,seq.fps),width=1920,height=1080)
    sources={}; lengths={}
    for cut in seq.cuts:lengths[cut.source]=max(lengths.get(cut.source,0),cut.source_in+cut.duration)
    for index,(source,length) in enumerate(lengths.items(),1):
        ident=f'r{index}';sources[source]=ident;asset=_sub(resources,'asset',id=ident,name=Path(source).name,start='0s',duration=_sec(length,seq.fps),hasVideo='1',format='fmt');_sub(asset,'media-rep',kind='original-media',src=_uri(source))
    project=_sub(_sub(_sub(root,'library'),'event',name='2ByteASR'),'project',name=seq.name)
    duration=max((c.start+c.duration for c in seq.cuts),default=0);timeline=_sub(project,'sequence',format='fmt',duration=_sec(duration,seq.fps),tcStart='0s',tcFormat='NDF');spine=_sub(timeline,'spine')
    primary=[];pos=0
    def gap(end):
        nonlocal pos
        if end>pos:primary.append((pos,end,0,_sub(spine,'gap',name='Gap',offset=_sec(pos,seq.fps),start='0s',duration=_sec(end-pos,seq.fps))));pos=end
    def asset(parent,cut,offset,**extra):
        return _sub(parent,'asset-clip',name=cut.name,ref=sources[cut.source],offset=_sec(offset,seq.fps),start=_sec(cut.source_in,seq.fps),duration=_sec(cut.duration,seq.fps),**extra)
    for cut in sorted((c for c in seq.cuts if c.track==1),key=lambda c:c.start):
        gap(cut.start);pos=cut.start+cut.duration;primary.append((cut.start,pos,cut.source_in,asset(spine,cut,cut.start)))
    gap(duration)
    for cut in sorted((c for c in seq.cuts if c.track>1),key=lambda c:(c.start,c.track)):
        start,_,src,parent=next(item for item in primary if item[0]<=cut.start<item[1]);asset(parent,cut,cut.start-start+src,lane=cut.track-1)
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)


def from_fcpxml(data):
    root=_xml(data);proj=root.find('.//project');seq=None if proj is None else proj.find('sequence')
    if root.tag!='fcpxml' or seq is None:raise ValueError('缺少 FCPXML 项目序列')
    resources={node.get('id'):node for node in root.findall('resources/*')};fmt=resources[seq.get('format')];fps=1/Fraction(fmt.attrib['frameDuration'].removesuffix('s'));cuts=[]
    def read(container,origin,src_origin,parent_lane):
        cursor=src_origin
        for item in container:
            if item.tag in {'timeMap','transition','ref-clip','sync-clip','mc-clip','video','audio','clip','title','filter-video','adjust-transform'}:raise ValueError(f'不支持此时间线元素：{item.tag}')
            if item.tag not in {'gap','asset-clip'}:continue
            offset=_frames(item.get('offset',_sec(cursor,fps)),fps);start=_frames(item.get('start','0s'),fps);duration=_frames(item.attrib['duration'],fps);lane=parent_lane+int(item.get('lane',0));record=origin+offset-src_origin
            if item.tag=='asset-clip':
                asset=resources[item.attrib['ref']];media=asset.find("media-rep[@kind='original-media']");uri=asset.get('src') or (media.get('src') if media is not None else '')
                if lane<1 or not uri:raise ValueError('仅支持有原始素材路径的视频轨')
                cuts.append(Cut(item.get('name',asset.get('name','')),source_path(uri),record,start-_frames(asset.get('start','0s'),fps),duration,lane))
            read(item,record,start,lane);cursor=offset+duration
    spine=seq.find('spine');read(spine,0,0,1)
    return Sequence(proj.get('name','Timeline'),fps,tuple(sorted(cuts,key=lambda c:(c.track,c.start))))


def _timecode(value,fps,decode=False,drop=False):
    base=round(fps); skip=round(base*.0666667) if drop else 0
    if drop and fps not in {Fraction(30000,1001),Fraction(60000,1001)}:raise ValueError('无效的丢帧帧率')
    if decode:
        hours,minutes,seconds,frame=map(int,re.split('[:;]',value));minutes+=hours*60
        if seconds>=60 or frame>=base or (drop and minutes%10 and seconds==0 and frame<skip):raise ValueError('无效的时码')
        return ((minutes*60+seconds)*base+frame)-skip*(minutes-minutes//10)
    hours,remain=divmod(value,base*3600);minutes,remain=divmod(remain,base*60);seconds,frame=divmod(remain,base)
    if hours>=24:raise ValueError('CMX 3600 时码不支持超过 24 小时')
    return f'{hours:02d}:{minutes:02d}:{seconds:02d}:{frame:02d}'


def to_edl(seq):
    if any(c.track!=1 for c in seq.cuts) or len(seq.cuts)>999:raise ValueError('CMX 3600 只支持单视频轨、最多 999 个切点')
    if any('\n' in value or '\r' in value for value in [seq.name,*[value for c in seq.cuts for value in (c.name,c.source)]]):raise ValueError('EDL 名称不能含换行')
    _rate(ET.Element('check'),seq.fps)
    lines=['TITLE: '+seq.name,'FCM: NON-DROP FRAME','* FRAME RATE: '+str(seq.fps),'']
    for index,cut in enumerate(sorted(seq.cuts,key=lambda c:c.start),1):
        stamps=' '.join(_timecode(k,seq.fps) for k in (cut.source_in,cut.source_in+cut.duration,cut.start,cut.start+cut.duration))
        lines.extend([f'{index:03d}  AX       V     C        '+stamps,'* FROM CLIP NAME: '+cut.name,'* SOURCE FILE: '+cut.source,''])
    return '\n'.join(lines).encode('utf8')


def from_edl(data,fps=None):
    if len(data)>MAX_BYTES:raise ValueError('EDL 过大')
    text=data.decode('utf-8-sig') if isinstance(data,bytes) else data
    declared=re.search(r'^\* FRAME RATE:\s*(\S+)',text,re.M);rate=Fraction(fps) if fps else Fraction(declared[1]) if declared else None
    if not rate:raise ValueError('外部 EDL 未声明帧率，请指定原始帧率')
    title=re.search(r'^TITLE:\s*([^\r\n]+)',text,re.M);drop=bool(re.search(r'^FCM:\s*DROP FRAME',text,re.M));cuts=[]
    for line in text.splitlines():
        fields=line.split()
        if fields and fields[0].isdigit():
            if len(fields)!=8 or fields[2:4]!=['V','C']:raise ValueError('仅支持 CMX 视频直切事件')
            src,out,start,end=[_timecode(stamp,rate,True,drop) for stamp in fields[4:]]
            if end-start!=out-src:raise ValueError('不支持变速 EDL')
            cuts.append(dict(name=fields[1],source=fields[1],start=start,source_in=src,duration=end-start))
        elif cuts and line.startswith('* FROM CLIP NAME:'):
            cuts[-1]['name']=line.partition(':')[2].strip()
        elif cuts and line.startswith('* SOURCE FILE:'):
            cuts[-1]['source']=line.partition(':')[2].strip()
        elif line.startswith('M2 '):raise ValueError('不支持变速 EDL')
    if not cuts:raise ValueError('没有视频切点')
    return Sequence(title[1].strip() if title else 'Timeline',rate,tuple(Cut(**cut) for cut in cuts))
