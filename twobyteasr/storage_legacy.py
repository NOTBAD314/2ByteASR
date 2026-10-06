"""Conservative, read-only recognition of documented producer contracts.

Recognition offers an explicit adoption step; it never authorizes deletion by
extension or a directory name alone. Legacy consumers lacking leases block adoption.
"""
import json
import os
from pathlib import Path
import re


def legacy_consumers():
    import psutil
    found=[]
    for process in psutil.process_iter(['pid','name','cmdline']):
        if process.pid==os.getpid():continue
        try:
            name=(process.info.get('name') or '').lower()
            command=' '.join(process.info.get('cmdline') or []).lower()
            if name in {'mpv.exe','2byteasr.exe'} or ('python' in name and ('quick_start.py' in command or '-m twobyteasr' in command)):
                found.append(process.pid)
        except psutil.Error:continue
    return found


def candidates(paths, files):
    from .storage_service import CacheItem, safe_path, _alive
    by_path={i.path:i for i in files};result={}
    studio=paths.user_data_root/'SubtitleStudioPreview'
    def load(path):
        if not safe_path(path,(paths.cache_root,studio,paths.log_root)):return {}
        try:
            if path.stat().st_size>1024*1024:return {}
            data=json.loads(path.read_text('utf8'))
            return data if isinstance(data,dict) else {}
        except (OSError,ValueError):return {}
    def add(path,category,producer,source='',protected=''):
        if str(path) not in by_path:return
        item=by_path[str(path)]
        if item.producer:return
        result[str(path)]=CacheItem(item.path,category,item.size,None,producer,source,
            protected or '已识别生成契约；请确认登记后纳入清理', 'local',item.identity)
    for item in files:
        path=Path(item.path)
        if item.producer:continue
        # The exact event producer contract, rather than a .jsonl extension.
        match=re.fullmatch(r'auto_asr_\d{8}_\d{6}_(\d+)_[0-9a-f]{6}\.jsonl',path.name)
        if path.parent==paths.log_root and match and safe_path(path,(paths.log_root,)):
            try:
                with path.open('r',encoding='utf8') as stream:first=stream.readline(8193)
                data=json.loads(first) if len(first)<=8192 else {}
                if (isinstance(data,dict) and data.get('event')=='run_started'
                        and data.get('pid')==int(match[1])
                        and all(isinstance(data.get(k),str) and bool(data[k]) for k in
                                ('time','pipeline_build','core_path','startup_self_test'))):
                    add(path,'log','cache_run_event_log_legacy')
            except (OSError,ValueError):pass
        # IndexedMediaCache v2's required source identity and codec/length receipt.
        if path.name in {'ready.json','origin.json'} and path.parent.parent.name=='v2' and path.parent.parent.parent==paths.cache_root/'media'/'seek':
            data=load(path);source=str(data.get('source') or '')
            if source and isinstance(data.get('size'),int) and isinstance(data.get('mtime_ns'),int):
                protected='' if Path(source).is_file() else '原素材不可访问；先保存为工程资产／重新定位'
                for leaf in ('optimized.mp4','optimized.mkv','continuous.mkv','ready.json','origin.json','sync-map.json'):
                    add(path.parent/leaf,'media','indexed_media_legacy',source,protected)
        # WaveformMetadata schema + enumerated float arrays, never arbitrary JSONs.
        if path.name=='metadata.json' and path.is_relative_to(studio/'waveform-cache'):
            data=load(path)
            if data.get('source_path') and isinstance(data.get('levels'),list) and data.get('schema_version') and not data.get('incomplete',False):
                levels=data['levels'];valid=all(isinstance(v,dict) and re.fullmatch(r'(lod\d+|outline)\.f32',str(v.get('file',''))) and isinstance(v.get('frames'),int) and v['frames']>=0 for v in levels)
                if valid:
                    add(path,'waveform','waveform_cache_legacy',str(data['source_path']))
                    for level in levels:
                        leaf=path.parent/level['file']
                        if str(leaf) in by_path and by_path[str(leaf)].size==level['frames']*8:
                            add(leaf,'waveform','waveform_cache_legacy',str(data['source_path']))
        # Filmstrip v3 sidecar contract is a seek/time/LOD receipt.
        if path.suffix=='.json' and path.parent==studio/'filmstrip-v3':
            data=load(path)
            if {'exact','requested_ms','lod_ms','pts_ms'}.issubset(data):
                add(path,'thumbnail','video_filmstrip_legacy');add(path.with_suffix('.jpg'),'thumbnail','video_filmstrip_legacy')
        # Old mpv publishers used known immutable slots in a UUID session.
        if path.suffix=='.rgba' and path.is_relative_to(studio/'mpv-overlays'):
            relative=path.relative_to(studio/'mpv-overlays')
            if len(relative.parts)<2 or not re.fullmatch(r'[0-9a-f]{32}',relative.parts[0]):continue
            session=studio/'mpv-overlays'/relative.parts[0];owner=load(session/'owner.json')
            known=bool(re.fullmatch(r'(?:web-)?overlay-\d+-(?:sync-)?\d+\.rgba',path.name)) or (path.parent.name in {'caption-prepared','caption-scenes'} and re.fullmatch(r'(?:native-)?[0-9a-f]+(?:-[01])?\.rgba',path.name))
            if owner.get('producer')=='mpv_overlay_session' and owner.get('schema')==1:
                if not isinstance(owner.get('pid'),int) or not isinstance(owner.get('create_time'),(float,int)) or owner['pid']<1 or owner['create_time']<=0:continue
                identity=f"{owner['pid']}:{owner['create_time']:.6f}"
                reason='活动覆盖层会话' if _alive(identity) else ''
                if known:add(path,'overlay','mpv_overlay_session_legacy',protected=reason)
            elif known:
                add(path,'overlay','mpv_overlay_slot_legacy')
    return result


def adopt(service,items):
    busy=legacy_consumers()
    if busy:return dict(registered=0,skipped=[dict(reason='旧版本播放器／应用进程仍活动，无法确认消费者已结束',pids=busy)])
    fresh=service.scan(include_models=False)
    recognized={i.path:i for i in fresh.items if i.producer.endswith('_legacy')};count=0;skipped=[]
    for item in items:
        current=recognized.get(item.path)
        if not current or current.identity!=item.identity or not current.reason.startswith('已识别'):
            skipped.append(dict(path=item.path,reason='来源、身份或占用状态变化'));continue
        if service.register(current.path,current.category,producer=current.producer,source=current.source):count+=1
    return dict(registered=count,skipped=skipped)
