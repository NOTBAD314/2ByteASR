"""Resolve typed references in a detached project. An inventory never walks a media folder."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
import json
from pathlib import Path, PureWindowsPath
import re

from .portable_attachments import clip_documents, output_settings
from .portable_project import (AUDIO, FONT_FAMILIES, IMAGE, KEY, OUTPUTS, PATH_KINDS,
                               path_fields, records)
from ..storage.portable_transfer import check_stop, digest, encode, file_stamp, local_path

MODES = {'full': '完整收集工程', 'used': '仅收集使用中的素材', 'lean': '精简归档 · 不含缓存',
         'report': '仅导出清单和缺失报告'}
SENSITIVE = re.compile(r'(?i)api(?:key|secret|token|account|password|base|endpoint)|password|passwd|'
                       r'secret|credential|authorization|authentication|^auth$|cookie|bearer|privatekey|'
                       r'accesstoken|refreshtoken|sessiontoken|^token$|account|userprofile|privatesettings|'
                       r'usersettings|userpreferences|appsettings|modelsettings|providerconfig|'
                       r'auth(?:token)?$|apikey|serviceconfig|servicesettings|cloudsettings|accountsettings|licensekey|^headers$|^(?:openai|openrouter|deepseek|aws|mcp|proxy)key$')
PRIVATE = {'editor_branch_journal_v1', 'edit_journal', 'undo', 'redo', 'last_export_dir', 'last_folder',
           'recent_projects', 'recent_files', 'recent_paths', 'link_imports', 'projectReference',
           'diagnostics', 'device_id', 'session_id', 'machine_id', 'user_data_root', 'model_root',
           'model_path', 'local_settings', 'library_path', 'config_path', 'settings_path', 'ffmpeg_path',
           'font_directory', 'model_config', 'provider_settings', 'credentials_path', 'endpoint', 'api_url', 'download_url', 'request_headers', 'user_settings', 'proxy_settings'}
PERMITTED_TEXT = {'text', 'original_text', 'manual_text', 'translation', 'translated_text', 'previous_text',
                  'raw_ass_override', 'name', 'title', 'note', 'display_name', 'content', 'label', 'word', 'alpha', 'packed_data'}
NO_PATH = {'output', 'output_dir', 'output_path', 'export_path', 'export_dir', 'destination', 'target',
           'source_project_path', 'project_path', 'last_directory', 'directory', 'report_path',
           'original_path', 'model_dir', 'cache_dir', 'source_url', 'local_path', 'source_file'}
PRIVATE_FILE = re.compile(r'(?i)(?:^|[._ -])(?:credentials?|cookies?|passwords?|secrets?|api[_-]?key|'
                          r'settings|accounts?|auth|tokens?|private[_-]?key|login)(?:[._ -]|$)')
META_NAMES = {'asr_evidence', 'generation_metadata', 'original_outputs', 'edit_history'}


def _absolute(text):
    return (text.startswith(('/', '\\')) or bool(PureWindowsPath(text).drive)
            or re.match(r'(?i)^(?:file|ftp|https?|smb)://', text))


def _sensitive(key):
    return bool(SENSITIVE.search(re.sub('[^a-z0-9]', '', str(key).lower()))
                or any(s in str(key) for s in ('密钥', '密鑰', '凭证', '憑證', '口令', '密码', '密碼', '令牌')))


def _strip_private(value, *, in_meta=False, texts=False):
    # Filter before walking declared asset fields. Otherwise a removed
    # settings block could still enqueue a perfectly ordinary media file.
    if isinstance(value, dict):
        for key, item in list(value.items()):
            if texts:
                continue
            word = (key == 'token' and in_meta and any(k in value for k in ('start_ms', 'end_ms', 'word_id')))
            if key != 'projectReference' and (key in PRIVATE or _sensitive(key)) and not word:
                value.pop(key)
            elif isinstance(item, (dict, list)):
                _strip_private(item, in_meta=in_meta or key in META_NAMES,
                               texts=key in ('translations', 'manual_caption_text', 'corrections'))
    elif isinstance(value, list):
        for item in value:
            _strip_private(item, in_meta=in_meta, texts=texts)


def _clean(obj, keep, locations, *, in_meta=False, texts=False):
    """Strip local context, never interpret free text or ASR tokens as attachments."""
    if isinstance(obj, list):
        for i, value in enumerate(obj):
            if isinstance(value, str) and not texts and _absolute(value):
                obj[i] = ''
            else:
                _clean(value, keep, locations, in_meta=in_meta, texts=texts)
    elif isinstance(obj, dict):
        for key, value in list(obj.items()):
            if (id(obj), key) in keep:
                continue
            normalized = re.sub('[^a-z0-9]', '', str(key).lower())
            if not texts and (key in PRIVATE or _sensitive(key)):
                # ASR tokens are linguistic evidence, never an authentication object.
                if normalized == 'token' and in_meta and any(k in obj for k in ('start_ms', 'end_ms', 'word_id')):
                    continue
                obj.pop(key)
                continue
            if isinstance(value, str):
                if key in NO_PATH:
                    obj[key] = ''
                elif value and key not in PERMITTED_TEXT and not texts:
                    locator = str(key).lower().endswith(('_path', '_file', '_uri')) or str(key).endswith(('Path', 'File'))
                    if not in_meta and locator and key not in ('source_path', 'source_file') and value != 'builtin:bunny':
                        locations.append(str(key))
                    if _absolute(value):
                        obj[key] = ''
                    elif re.match(r'(?i)^(?:bearer\s+\S+|sk-[a-z0-9_-]{18,})', value):
                        obj.pop(key)
            elif isinstance(value, (dict, list)):
                _clean(value, keep, locations, in_meta=in_meta or key in META_NAMES,
                       texts=texts or key in {'translations', 'manual_caption_text', 'corrections'})


def check_external_record(value):
    """A content-addressed side document cannot be redacted in place."""
    if isinstance(value, list):
        for item in value:
            check_external_record(item)
    elif isinstance(value, dict):
        for k, item in value.items():
            if _sensitive(k) or k in PRIVATE:
                raise ValueError('旁档含私人信息')
            if k not in ('alpha', 'pixels', 'data', 'packed_data'):
                check_external_record(item)
    elif isinstance(value, str) and (_absolute(value) or re.match(r'(?i)^(?:bearer\s+\S+|sk-[a-z0-9_-]{18,})', value)):
        raise ValueError('旁档另有外部依赖或敏感资料')


def _candidate(path, kind, original):
    source = Path(path)
    suffix = source.suffix.lower()
    if (suffix not in PATH_KINDS[kind] or PRIVATE_FILE.search(source.name)
            or any(s.lower() in {'.ssh', '.aws', '.azure', '.gnupg', '.kube', '.git', 'credentials'}
                   for s in source.parts)):
        raise ValueError('不是允许收集的本地素材类型')
    source = local_path(path, base=original.parent)
    version = file_stamp(source)
    if version[3] == 0:
        raise ValueError('空文件')
    if suffix == '.json':
        if version[3] > 64 * 1024 * 1024:
            raise ValueError('无法验证大型旁档')
        body = json.loads(source.read_bytes())
        if kind == '旁档' and (not isinstance(body, dict) or not (
                {'mask', 'tracking', 'keyframes', 'cues', 'points', 'frames', 'strokes'} & body.keys())):
            raise ValueError('未知旁档结构')
        check_external_record(body)
    return source, version


def _walk_clips(container):
    for group in ('video_tracks', 'audio_tracks'):
        for track in container.get(group, ()):
            for clip in track.get('clips', ()):
                yield group, track, clip


def _paint_inputs(clip):
    layer = (clip.get('effects') or {}).get('contentLayer') or {}
    if layer.get('kind') == 'paint':
        doc = layer.get('doc') or {}
        used = {item for row in doc.get('drawings', ()) for item in row.get('media', ())}
        for name, value in (doc.get('media') or {}).items():
            if name in used:
                yield value


def _graph(data, issue):
    state = data['studio_state']
    nests = state.get('nestedSequences') or {}
    by_id = {a['asset_id']: a for a in data['media_pool']}
    used, reachable, stack = set(), set(), set()
    roles = defaultdict(set)
    def visit(record):
        for group, track, clip in _walk_clips(record):
            uid = clip.get('asset_id')
            if uid not in by_id:
                issue('未找到素材编号', str(uid))
                continue
            asset = by_id[uid]
            used.add(uid)
            if group == 'audio_tracks':
                label = ' '.join(str(v) for v in (track.get('kind', ''), track.get('name', ''),
                                  (asset.get('audio_metadata') or {}).get('role', ''),
                                  asset.get('display_name', ''))).lower()
                roles[uid].add('BGM' if any(t in label for t in ('bgm', 'music', '音乐', '配乐', '音樂', '配樂')) else
                               '音效' if any(t in label for t in ('sfx', 'sound effect', '音效')) else '音频')
            else:
                roles[uid].add('视频')
            for row in _paint_inputs(clip):
                if row.get('asset') in by_id:
                    used.add(row['asset'])
                    row['path'] = by_id[row['asset']]['canonical_source']
            item = (clip.get('effects') or {}).get('nestedSequence') or {}
            sid = (item.get('id') if isinstance(item, dict) else None) or _nest(asset)
            if not sid:
                continue
            if sid in stack or sid not in nests:
                issue('嵌套循环或缺失', str(sid))
            elif sid not in reachable:
                stack.add(sid)
                reachable.add(sid)
                visit(nests[sid])
                stack.remove(sid)
    visit(data)
    seq = data.get('edit_sequence') or {}
    paths = {(data.get('media') or {}).get('path'), seq.get('source_path')}
    paths.update(segment.get('source_path') for segment in seq.get('segments', ()))
    for uid, row in by_id.items():
        if row.get('canonical_source') and row['canonical_source'] in paths:
            used.add(uid)
    return used, reachable, roles


def _nest(asset):
    return (asset.get('video_metadata') or {}).get('nestedSequence')


def _leaf(value):
    if '://' in str(value) or str(value).startswith(('//', '\\\\')):
        return '网络位置（未访问）'
    return PureWindowsPath(str(value)).name[:256]


@dataclass
class Item:
    kind: str
    source: str
    category: str
    status: str
    selected: bool = False
    owner: str = ''
    detail: str = ''
    stored: str = ''
    sha256: str = ''
    size: int = 0
    path: Path | None = field(default=None, repr=False)
    slot: tuple | None = field(default=None, repr=False)

    def public(self):
        return {k: v for k, v in vars(self).items() if k not in ('path', 'slot')}


class Inventory:
    def __init__(self, payload, original, mode, *, fonts=(), families=None, cancel=None):
        if mode not in MODES:
            raise ValueError('未知的工程收集方式')
        self.mode = mode
        self.original = local_path(Path(original).absolute())
        self.cancel = cancel
        self.items = []
        self.sources = {}
        self.aliases = []
        self.forced = {}
        self.issues = []
        self.output_side = self.outputs = None
        self.fonts = {local_path(p) for p in fonts}
        self.approved = {local_path(p): sha for p, sha in fonts.items()} if isinstance(fonts, dict) else {}
        self.notices = {}
        self.expected = {}
        self.families = {s.casefold() for s in families} if families is not None else None
        # A fresh edit history prevents undo from reaching a private, absent source.
        raw = dict(payload, edit_history=[], report_path='', original_outputs={})
        raw['studio_state'] = {k: v for k, v in payload.get('studio_state', {}).items() if k not in PRIVATE}
        self.data = json.loads(json.dumps(raw, allow_nan=False))
        data = self.data
        _strip_private(data)
        state = data['studio_state']
        if data.get('recognition_evidence_files'):
            self.issue('识别证据未载入', '请从工程工作台收集')
        if data.get('cues'):
            self.inline('字幕', f"{len(data['cues'])} 条")
        if data.get('asr_evidence') or data.get('generation_metadata'):
            self.inline('识别与校对证据', '工程内')
        try:
            self.output_side, self.outputs = output_settings(self.original, data)
            if self.output_side:
                self.sources[self.output_side] = file_stamp(self.output_side)
                self.items.append(Item('多成片设置', self.output_side.name, 'required', 'ready', True,
                                       detail=f"{len(self.outputs['films'])} 支 · 保留设置及版本，清空任务状态",
                                       path=self.output_side, size=self.sources[self.output_side][3]))
                external = []
                _clean(self.outputs, set(), external)
                if external:
                    self.issue('多成片另有依赖', '、'.join(external))
            elif (state.get(KEY) or {}).get('outputs'):
                self.issue('多成片设置', self.original.name+OUTPUTS)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, AttributeError) as exc:
            self.issue('多成片旁档损坏或版本不符', self.original.name+OUTPUTS, type(exc).__name__)
        state.pop(KEY, None)
        used, reachable, roles = _graph(data, self.issue)
        assets = data['media_pool']
        for sid, nest in list((state.get('nestedSequences') or {}).items()):
            selected = sid in reachable or mode != 'used'
            self.items.append(Item('嵌套序列', str(nest.get('name') or sid),
                                   'required' if sid in reachable else 'unused', 'inline', selected, sid))
            if not selected:
                del state['nestedSequences'][sid]
        if mode == 'used':
            data['media_pool'] = [a for a in assets if a['asset_id'] in used]
            for name in ('codeClips', 'source_monitor'):
                if isinstance(state.get(name), dict):
                    state[name] = {k: v for k, v in state[name].items() if k in used}
        code = clip_documents(data, self.original, self.add_side, self.issue,
                              check_external_record, self.inline)
        generated = {}
        for asset in assets:
            uid = asset['asset_id']
            value = asset.get('canonical_source', '')
            category = 'required' if uid in used else 'unused'
            suffix = Path(value).suffix.lower()
            role = roles[uid]
            kind = ('图片' if suffix in IMAGE else 'BGM' if 'BGM' in role else '音效' if '音效' in role else
                    '音频' if suffix in AUDIO or role == {'音频'} else '视频')
            if mode == 'used' and uid not in used:
                self.add(asset, 'canonical_source', kind, category, uid, selected=False)
                continue
            if not value and not _nest(asset):
                self.inline('生成图层', uid)
                continue
            ref = (asset.get('video_metadata') or {}).get('projectReference')
            if ref:
                self.inline('跨工程引用', uid+' · 交付为独立素材')
                if ref.get('kind') == 'asset':
                    try:
                        from ..media.reference_identity import require_current
                        require_current(asset)
                    except (OSError, RuntimeError, ValueError):
                        self.issue('跨工程引用已变化', asset.get('display_name', uid))
            asset['proxy_identity'] = ''
            asset.update(offline=False, relink_state='linked')
            if uid in code:
                path, rel = code[uid]
                asset['canonical_source'] = rel
                continue
            sid = _nest(asset)
            if sid:
                nest = (state.get('nestedSequences') or {}).get(sid)
                if not nest or not nest.get('video_tracks'):
                    self.issue('嵌套序列内容缺失', sid)
                    continue
                render = nest.setdefault('render', {})
                row = self.add(asset, 'canonical_source', '嵌套画面', 'cache', uid, selected=mode != 'lean')
                if row.selected and row.path:
                    generated[id(render)] = row
                else:
                    render['path'] = asset['canonical_source'] = 'rebuild-'+digest(encode(sid))+'.mkv'
                    asset.update(offline=True, relink_state='offline')
                    generated[id(render)] = None
            else:
                self.add(asset, 'canonical_source', kind, category, uid, detail='、'.join(sorted(role)))
        imports = (data.get('generation_metadata') or {}).get('subtitle_imports') or {}
        cues = {c['id'] for c in data.get('cues', [])}
        links = imports.get('cues') or {}
        active = {record.get('instance_id') for uid,record in links.items()
                  if uid in cues and isinstance(record, dict)}
        subtitles = {id(item): (uid, not links or uid in active)
                     for uid, item in (imports.get('instances') or {}).items()}
        handled = {id(a) for a in assets}
        primary = {row.slot[0][row.slot[1]]: row for row in self.items
                   if row.slot and row.selected and row.slot[1] == 'canonical_source' and row.slot[0].get(row.slot[1])}
        for obj, key, kind in list(path_fields(data)):
            if id(obj) in handled and key == 'canonical_source':
                continue
            if kind == '素材' and obj[key] in primary:
                self.aliases.append((obj, key, primary[obj[key]]))
                continue
            if kind == '嵌套画面' and id(obj) in generated:
                row = generated[id(obj)]
                if row:
                    self.aliases.append((obj, key, row))
                continue
            if kind == '导入字幕':
                self.add_subtitle(obj, *subtitles[id(obj)])
            elif kind == '字体文件':
                self.add_font(obj, key)
            elif kind in ('缓存', '代理'):
                row = self.add(obj, key, kind, 'cache', selected=mode == 'full')
                if not row.selected or not row.path:
                    obj[key] = ''
            else:
                self.add(obj, key, kind, 'required')
        self.embedded()
        fields = {(id(obj), key) for obj, key, _ in path_fields(data)}
        unknown = []
        _clean(data, fields, unknown)
        for key in sorted(set(unknown)):
            self.issue('未识别外部依赖', key)

    def inline(self, kind, detail):
        self.items.append(Item(kind, '工程内', 'required', 'inline', True, detail=detail))

    def issue(self, kind, name, detail=''):
        self.items.append(Item(kind, _leaf(name), 'required', 'missing', True, detail=detail))
        self.issues.append(f'{kind} · {_leaf(name)}')

    def add_side(self, path, rel, kind):
        if rel in self.forced.values():
            return
        version = self.sources[path] = file_stamp(path)
        self.forced[path] = rel
        self.items.append(Item(kind, path.name, 'required', 'ready', True,
                               stored=rel, size=version[3], path=path))

    def add_subtitle(self, obj, uid, active):
        from .portable_attachments import subtitle_companion
        from ..storage.portable_transfer import checksum
        selected = active or self.mode != 'used'
        row = self.add(obj, 'path', '导入字幕', 'required' if active else 'unused', uid, selected)
        if not selected:
            obj['path'] = ''
            return
        if row.path is None:
            return
        sha = obj.get('sha256')
        if (not re.fullmatch('[0-9a-f]{64}', str(sha)) or
                checksum(row.path, self.cancel, expected=self.sources[row.path]) != sha):
            self.issue('导入字幕与原文件不符', row.source)
            return
        self.expected[row.path] = sha
        self.forced[row.path] = 'subtitles/'+sha+row.path.suffix.lower()
        try:
            other = subtitle_companion(row.path, obj, check_external_record)
            if other:
                path, name, proof = other
                if any(n == name and self.expected.get(p) != proof for p, n in self.forced.items()):
                    raise ValueError('相同字幕有不同的配套记录')
                self.expected[path] = proof
                self.add_side(path, name, '字幕旁档')
        except (OSError, TypeError, ValueError):
            self.issue('导入字幕旁档缺失、版本不符或含外部数据', row.source)

    def add_font(self, obj, key):
        value = obj[key]
        try:
            selected = local_path(value, base=self.original.parent) in self.fonts
        except (ValueError, OSError):
            selected = False
        if selected:
            from .portable_attachments import font_notice
            from ..storage.portable_transfer import checksum
            item = self.add(obj, key, '字体文件', 'required', detail='已逐档确认可再分发')
            if item.path and item.path not in self.notices:
                sha = checksum(item.path, self.cancel, expected=self.sources[item.path])
                if item.path in self.approved and self.approved[item.path] != sha:
                    self.issue('字体内容已变化，请重新核对授权', item.source)
                    return
                notice = font_notice(sha)
                self.notices[item.path] = self.expected[item.path] = sha
                if notice:
                    self.add_side(notice, 'licenses/'+sha+'-OFL.txt', '字体授权说明')
        else:
            self.items.append(Item('字体文件', _leaf(value), 'required', 'license',
                                   detail='未授权复制，请在接收电脑另行安装'))
            obj[key] = ''

    def add(self, obj, key, kind, category, owner='', selected=True, detail=''):
        if len(self.items) % 32 == 31:
            check_stop(self.cancel)
        value = obj.get(key) or ''
        row = Item(kind, _leaf(value), category, 'ready', selected, owner, detail, slot=(obj, key))
        try:
            path, version = _candidate(value, kind, self.original)
            row.path, row.size = path, version[3]
            if selected:
                if self.sources.setdefault(path, version) != version:
                    raise ValueError('同一来源在盘点时变化')
        except (ValueError, OSError):
            row.status = 'missing'
            if category == 'cache':
                row.selected = False
                row.detail = '可重建'
            elif selected:
                self.issues.append(f'{kind} · {row.source}')
        self.items.append(row)
        return row

    def embedded(self):
        seen = set()
        for location, obj in records(self.data):
            for k in sorted(FONT_FAMILIES):
                value = obj.get(k)
                if value and isinstance(value, str) and value not in seen:
                    seen.add(value)
                    status = ('manual' if self.families is None else
                              'installed' if value.casefold() in self.families else 'missing')
                    self.items.append(Item('字体', value, 'required', status, detail='接收方需核对安装'))
            for key in ('object_masks', 'trackMatte', 'matteSource', 'redactions'):
                if obj.get(key):
                    self.inline('蒙版', key)
            if (obj.get('keys') and 'object_masks' in location or
                    any(obj.get(k) for k in ('tracking', 'trackingData', 'trajectory', 'tracking_points'))):
                self.inline('跟踪轨迹', '关键帧随工程保存')
