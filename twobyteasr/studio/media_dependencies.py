"""Project-scoped inventory. Never follow a remote reference during inspection."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sqlite3

from ..media.media_availability import probe_sources, recheck_selection
from ..media.relocation_identity import verified_relocation
from ..storage.storage_media_assets import _identity
from ..storage.storage_media_preservation import canonical_media_path
from ..storage.storage_service import StorageService, safe_path


def location(path):
    value = str(path)
    if value.startswith(('\\\\', '//')) or '://' in value:
        return '网络/NAS'
    if os.name == 'nt' and Path(path).drive:
        import ctypes
        kind = ctypes.windll.kernel32.GetDriveTypeW(Path(path).anchor)
        return {2: '移动盘', 4: '网络/NAS', 1: '未挂载盘'}.get(kind, Path(path).drive)
    return '本地'


def local(path):
    return bool(path and Path(path).is_absolute() and location(path) not in ('网络/NAS', '未挂载盘'))


def available(path):
    if not local(path):
        return False
    p = Path(path)
    return safe_path(p, (p.parent,)) and p.is_file()


def key(path, project_path=None):
    return canonical_media_path(path, project_path)


@dataclass(frozen=True)
class Dependency:
    kind: str
    path: str
    status: str
    detail: str = ''
    asset_id: str = ''


def extras(payload):
    """Only declared document fields. Never interpret captions/history as paths."""
    names = {'mask_path': '蒙版', 'font_path': '字体文件', 'cache_path': '缓存',
             'proxy_path': '代理', 'bgm_path': 'BGM', 'font_family': '字体',
             'latin_font_family': '字体', 'object_masks': '内嵌蒙版', 'trackMatte': '内嵌蒙版'}
    def walk(obj):
        if isinstance(obj, list):
            for item in obj:
                yield from walk(item)
        elif isinstance(obj, dict):
            for field, value in obj.items():
                if field in names and value and (isinstance(value, str) or names[field] == '内嵌蒙版'):
                    yield obj, field, names[field]
                elif field not in ('edit_journal', 'editor_branch_journal_v1', 'history', 'undo', 'redo'):
                    yield from walk(value)
    for field in ('media_pool', 'video_tracks', 'audio_tracks', 'styles', 'effects',
                  'render_settings', 'studio_state', 'speakers'):
        yield from walk(payload.get(field))


def inventory(payload, project_path, records, families, service=None, *, extra_fields=True):
    service = service or StorageService()
    notes = []
    try:
        entries, leased = service._registered(read_only=True)
    except (OSError, sqlite3.Error) as exc:
        entries, leased = {}, {}
        notes.append(Dependency('缓存', '', '索引不可用', str(exc)))
    sources = {key(a['canonical_source'], project_path) for a in payload['media_pool'] if a['canonical_source']}
    shared = defaultdict(set)
    for record in records:
        if record.get('path') and key(record['path']) != key(project_path) and record.get('source_media'):
            shared[key(record['source_media'], record['path'])].add(Path(record['path']).stem)
    proxies = set()
    for path, (_, producer, source, *_) in entries.items():
        if not source or key(source) not in sources or not local(path):
            continue
        filename = Path(path).name
        indexed = producer == 'indexed_media' and filename in ('optimized.mp4', 'optimized.mkv', 'continuous.mkv')
        proxy = indexed or (producer == 'media_proxy' and filename == 'proxy.mp4')
        ok = available(path)
        if proxy and ok:
            receipt = ('origin.json' if filename == 'continuous.mkv' else 'ready.json') if indexed else 'manifest.json'
            manifest = Path(path).with_name(receipt)
            try:
                if not available(manifest) or manifest.stat().st_size > 65536:
                    raise ValueError
                data = json.loads(manifest.read_bytes())
                if indexed:
                    if not Path(path).stat().st_size or key(data['source']) != key(source):
                        raise ValueError
                    if filename == 'continuous.mkv':
                        if data.get('producer') != producer or not available(manifest.with_name('continuous.json')):
                            raise ValueError
                    elif data.get('container') != Path(path).suffix[1:]:
                        raise ValueError
                elif (data['state'] != 'READY' or key(data['proxy_path']) != key(path)
                        or key(data['source']['path']) != key(source)
                        or data['identity_key'] != manifest.parent.name or not Path(path).stat().st_size):
                    raise ValueError
                proxies.add(key(source))
            except (OSError, KeyError, ValueError, TypeError):
                ok = False
        notes.append(Dependency('代理' if proxy else '缓存', path, '可用' if ok else '缺失或待重建',
                                ('占用中 · ' if path in leased else '') + Path(source).name))
    groups = [payload, *((payload.get('studio_state') or {}).get('nestedSequences') or {}).values()]
    video, audio = (Counter(c['asset_id'] for group in groups for t in group.get(field, ()) for c in t['clips'])
                    for field in ('video_tracks', 'audio_tracks'))
    rows = []
    for asset in payload['media_pool']:
        path, uid = asset['canonical_source'], asset['asset_id']
        if not path:
            continue
        name = key(path, project_path)
        count = video[uid] + audio[uid]
        music = not video[uid] and (audio[uid] or Path(path).suffix.lower() in {'.wav', '.mp3', '.flac', '.m4a', '.ogg'})
        state = '在线' if available(name) else '离线'
        if state == '离线':
            if name in proxies:
                state += ' · 可用代理'
            if count or name == key(payload['media']['path'], project_path):
                state += ' · 导出受阻'
        detail = f'{location(path)} · {count} 个片段'
        if path in leased:
            detail += ' · 占用中'
        if shared[name]:
            detail += ' · 共用：' + '、'.join(sorted(shared[name]))
        if count > 1:
            detail += ' · 多处引用'
        rows.append(Dependency('BGM / 音频' if music else '原片', path, state, detail, uid))
        if asset.get('proxy_identity') and name not in proxies:
            notes.append(Dependency('代理', asset['proxy_identity'], '待核实', Path(path).name))
    for obj, field, kind in extras(payload) if extra_fields else ():
        value = obj[field]
        if kind == '字体':
            row = Dependency(kind, value, '已安装' if value.casefold() in families else '缺少 · 可能替换')
        elif kind == '内嵌蒙版':
            row = Dependency(kind, '工程内', '随工程保存', field)
        else:
            ok = available(key(value, project_path))
            row = Dependency(kind, value, '在线' if ok else
                             ('可重建' if kind in ('缓存', '代理') else '离线 · 导出受阻'))
        notes.append(row)
    return rows + list(dict.fromkeys(notes))


@dataclass(frozen=True)
class Candidate:
    path: str
    identity: tuple
    result: dict
    verified: bool


@dataclass(frozen=True)
class Mapping:
    asset: object
    candidates: tuple
    rejected: tuple


def preview(assets, folder, cancel, probe=probe_sources):
    root = Path(folder)
    if not local(root) or not safe_path(root, (root.parent,)) or not root.is_dir():
        raise ValueError('请选择本地真实目录')
    names = {Path(a.canonical_source).name.casefold() for a in assets}
    found = defaultdict(list)
    visited = 0

    def fail(exc):
        raise exc
    for base, dirs, files in os.walk(root, onerror=fail):
        if cancel():
            raise InterruptedError
        visited += len(dirs) + len(files)
        if visited > 50000:
            raise ValueError('超过 5 万项，请缩小目录范围')
        dirs[:] = [d for d in dirs if safe_path(Path(base)/d, (root,))]
        for name in files:
            if name.casefold() in names and available(Path(base)/name):
                found[name.casefold()].append(str(Path(base)/name))
    if sum(map(len, found.values())) > 300:
        raise ValueError('候选超过 300 项，请缩小目录范围')
    rows, cache = [], {}
    for asset in assets:
        matches, rejected = [], []
        for path in sorted(found[Path(asset.canonical_source).name.casefold()]):
            if cancel():
                raise InterruptedError
            if path not in cache:
                stamp = _identity(Path(path))
                result = probe([path], decode=True, timeout=6, cancel_check=cancel)[path]
                if result.get('path', path) != path or stamp != _identity(Path(path)):
                    raise ValueError('候选在检查时已被替换，请重新预览')
                cache[path] = stamp, result
            stamp, result = cache[path]
            info = result.get('identity') or {}
            duration = int(info.get('duration_ms') or 0)
            if result.get('status') != 'available':
                reason = '无法解码'
            elif asset.duration_ms and duration != asset.duration_ms:
                reason = f'时长不符 {duration} / {asset.duration_ms} ms'
            elif asset.video_metadata.get('width') and not info.get('has_video', info.get('width')):
                reason = '缺少视频流'
            elif asset.audio_metadata.get('has_audio') and not info.get('has_audio'):
                reason = '缺少音轨'
            elif asset.fingerprint and not verified_relocation(asset, result):
                reason = '指纹不符'
            else:
                matches.append(Candidate(path, stamp, result, bool(asset.fingerprint and asset.duration_ms and duration)))
                continue
            rejected.append(f'{reason} · {path}')
        rows.append(Mapping(asset, tuple(matches), tuple(rejected)))
    return rows


def check_selections(selections, cancel):
    """Recheck the preview after confirmation. Never access a live project here."""
    checked = []
    for mapping, choice in selections:
        if cancel():
            raise InterruptedError
        if (choice not in mapping.candidates or choice.result.get('status') != 'available'
                or choice.result.get('path', choice.path) != choice.path):
            raise ValueError('候选已变化，请重新预览')
        path = Path(choice.path)
        if not available(path) or _identity(path) != choice.identity:
            raise ValueError('候选文件已变化，请重新预览')
        with path.open('rb') as stream:
            if not stream.read(1):
                raise ValueError('无法读取候选文件，请重新预览')
        if _identity(path) != choice.identity:
            raise ValueError('候选文件已变化，请重新预览')
        checked.append((mapping, choice))
    # A worker receipt also carries stream metadata and, when supplied,
    # the source revision. Recheck those after the user's decision.
    receipts = [item.result for _, item in checked if 'signature' in item.result]
    if receipts:
        recheck_selection(receipts, cancel, probe_sources)
    return tuple(checked)


def command(project, selections):
    """Synchronous entry for callers already outside the UI."""
    return checked_command(project, check_selections(selections, lambda: False))


def checked_command(project, selections):
    """Compare with the current edit and build one undo step, without disk I/O."""
    from ..timeline.studio_media_commands import media_graph_command
    from ..timeline.studio_media_pool import relink_media_asset
    from .nested_sequence_ui import invalidate_relinked_pictures
    current = {a.asset_id: a for a in project.media_pool}
    changes = {}
    for mapping, choice in selections:
        asset = mapping.asset
        live = current.get(asset.asset_id)
        if (choice not in mapping.candidates or live is None or
                (live.canonical_source, live.fingerprint, live.duration_ms) !=
                (asset.canonical_source, asset.fingerprint, asset.duration_ms)):
            raise ValueError('工程或候选已变化，请重新预览')
        if any(clip.asset_id == asset.asset_id and clip.source_out_ms > choice.result['identity']['duration_ms']
               for track in (*project.video_tracks, *project.audio_tracks) for clip in track.clips):
            from ..media.animated_gif import is_frame_image
            if not is_frame_image(choice.path):
                raise ValueError('候选短于剪辑使用范围，不能批量重连')
        changes[asset.asset_id] = choice
    if not changes:
        raise ValueError('请先选择候选')
    def mutate(working):
        for uid, item in changes.items():
            identity = item.result['identity']
            relink_media_asset(working, uid, item.path, fingerprint=identity.get('fingerprint', ''), identity=identity)
        invalidate_relinked_pictures(working, set(changes))
    return media_graph_command(project, '批量重新链接', mutate)


def _digest(reader, cancel, writer=None):
    """Streaming copy adapter retained for the cross-project reference picker."""
    digest = hashlib.sha256()
    while True:
        if cancel():
            raise InterruptedError('已中断，保留不完整副本')
        chunk = reader.read(1024*1024)
        if not chunk:
            return digest.hexdigest()
        if writer is not None:
            writer.write(chunk)
        digest.update(chunk)


def deliver(payload, original, folder, cancel, service=None, *, mode='full', resume=False,
            progress=None, fonts=(), families=None, refused=()):
    """An ordinary copy always requires an empty folder. Only explicit resume may reuse one."""
    from .portable_delivery import deliver as collect
    return collect(payload, original, folder, cancel, service, mode=mode, resume=resume,
                   progress=progress, fonts=fonts, families=families, refused=refused)
