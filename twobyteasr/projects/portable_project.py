"""Project-relative references for self-contained Studio deliveries only.

Do not change how a normal, unmarked project interprets a path. Only known path
fields can be rebound. Dialogue, titles and other user text are never rewritten.
"""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import shutil

from ..storage.portable_transfer import checksum, file_stamp, local_path
from ..storage.project_folder import project_folder_for

KEY = 'portable_archive_v1'
PROJECT = '交付.2byteproj'
LIST = '交付清单.json'
MISSING = '缺失报告.txt'
OUTPUTS = '.outputs.json'
VIDEO = set('.mp4 .mov .mkv .webm .avi .wmv .flv .m4v .ts .m2ts .mts .mpg .mpeg .vob .mxf .ogv .3gp .f4v .asf .rmvb'.split())
AUDIO = set('.wav .mp3 .ogg .opus .m4a .alac .flac .aiff .aif .wma .weba .aac .ac3 .dts .ape .mka .mp2 .amr .caf'.split())
IMAGE = set('.png .bmp .jpg .jpeg .webp .gif .apng .tiff .tif .avif .heic .exr .tga .ico .jxl'.split())
SUBS = set('.srt .ass .ssa .vtt .lrc .ttml .sbv .bcc .smi'.split())
FONT = {'.otf', '.ttf', '.ttc', '.otc', '.woff', '.woff2'}
MEDIA = VIDEO | AUDIO | IMAGE
EXTRA = {
    'bgm_path': 'BGM', 'music_path': 'BGM', 'audio_path': '音频', 'voice_path': '音频',
    'sfx_path': '音效', 'sound_path': '音效', 'sound_effect_path': '音效',
    'video_path': '视频', 'image_path': '图片', 'texture_path': '图片', 'sticker_path': '图片',
    'playhead_image': '图片', 'track_image': '图片', 'played_image': '图片', 'plate_image': '图片',
    'mask_path': '蒙版', 'matte_path': '蒙版', 'mask_file': '蒙版', 'maskPath': '蒙版',
    'tracking_path': '跟踪轨迹', 'trajectory_path': '跟踪轨迹', 'tracking_file': '跟踪轨迹',
    'subtitle_path': '字幕', 'subtitle_file': '字幕', 'caption_path': '字幕', 'srt_path': '字幕',
    'danmaku_path': '弹幕', 'lut_path': '调色 LUT', 'font_path': '字体文件',
    'font_file': '字体文件', 'fontFile': '字体文件', 'fontPath': '字体文件',
    'cache_path': '缓存', 'proxy_path': '代理', 'waveform_path': '缓存',
    'sidecar_path': '旁档', 'attachment_path': '旁档', 'sidecar_file': '旁档',
    'bgmPath': 'BGM', 'audioPath': '音频', 'videoPath': '视频', 'imagePath': '图片',
    'subtitlePath': '字幕', 'trackingPath': '跟踪轨迹', 'sfxPath': '音效', 'cachePath': '缓存',
}
FONT_FAMILIES = {'font_family', 'latin_font_family', 'fontFamily', 'latinFontFamily', 'title_font'}
PATH_KINDS = {
    '图片': IMAGE, 'BGM': AUDIO | VIDEO, '音效': AUDIO | VIDEO, '音频': AUDIO | VIDEO,
    '视频': MEDIA, '素材': MEDIA, '画笔取样': MEDIA,
    '导入字幕': SUBS | {'.json'}, '字幕': SUBS | {'.txt'}, '弹幕': {'.xml', '.json', '.ass', '.txt'},
    '嵌套画面': VIDEO, '代码画面': {'.mkv'}, '字体文件': FONT,
    '旁档': SUBS | IMAGE | {'.xml', '.track', '.mask', '.cube', '.json'},
    '调色 LUT': {'.cube', '.3dl'}, '蒙版': IMAGE | VIDEO | {'.mask', '.bin', '.json', '.npy', '.npz'},
    '跟踪轨迹': {'.track', '.json', '.bin', '.npz', '.npy', '.csv'},
    '缓存': MEDIA | {'.dat', '.wave', '.bin'}, '代理': MEDIA,
}
ALLOWED = set().union(*PATH_KINDS.values())
NAME = re.compile(r'tb-([a-f0-9]{64})(\.[a-z0-9]+)')
PENDING = re.compile(r'rebuild-[a-f0-9]{64}\.mkv')
SIDE = re.compile(r'(?:subtitles/[a-f0-9]{64}\.(?:srt|ass|ssa|lrc|json|vtt|bcc|smi|sbv|ttml)(?:\.2byte\.json)?|'
                  r'puppets/[a-f0-9]{64}\.2bpuppet\.json|puppets/textures/[a-f0-9]{64}\.png|'
                  r'licenses/[a-f0-9]{64}-OFL[.]txt|paints/[a-f0-9]{64}\.(?:2bpaint|myb|png)|codeclips/[a-f0-9]{64}\.(?:html|mkv))')


def path_fields(data):
    """Yield mutable field references, including nested tracks and clone-stamp sources."""
    media = data.get('media') or {}
    if media.get('path'):
        yield media, 'path', '素材'
    for asset in data.get('media_pool', ()):
        if asset.get('canonical_source'):
            yield asset, 'canonical_source', '素材'
    for key in ('video_tracks', 'audio_tracks'):
        for track in data.get(key, ()):
            for clip in track.get('clips', ()):
                for name in ('path', 'canonical_source', 'source_path'):
                    if clip.get(name):
                        yield clip, name, '素材'
    imports = (data.get('generation_metadata') or {}).get('subtitle_imports') or {}
    for entry in (imports.get('instances') or {}).values():
        if isinstance(entry, dict) and entry.get('path'):
            yield entry, 'path', '导入字幕'
    seq = data.get('edit_sequence') or {}
    for item in [seq, *seq.get('segments', ())]:
        if item.get('source_path'):
            yield item, 'source_path', '素材'
    state = data.get('studio_state') or {}
    # A word-alignment receipt can point back to a live picture. Rebind
    # these aliases without treating retired imports as new sources.
    media_paths = {asset.get('canonical_source') for asset in data.get('media_pool', ())}
    media_paths.add(media.get('path'))
    for row in ((state.get('caption_timeline') or {}).get('instances') or {}).values():
        if isinstance(row, dict) and row.get('source_path') and row['source_path'] in media_paths:
            yield row, 'source_path', '素材'
    for nest in (state.get('nestedSequences') or {}).values():
        render = nest.get('render') or {}
        if render.get('path'):
            yield render, 'path', '嵌套画面'
    for location, obj in records(data):
        for key, value in obj.items():
            if not value or not isinstance(value, str) or value == 'builtin:bunny':
                continue
            if key in EXTRA:
                yield obj, key, EXTRA[key]
            elif key == 'image' and location[-1:] == ('canvas_background',):
                yield obj, key, '图片'
            elif key == 'path':
                if location[-1:] == ('lut',):
                    yield obj, key, '调色 LUT'
                elif len(location) > 2 and location[-3:-1] == ('doc', 'media'):
                    yield obj, key, '画笔取样'
                elif location[-1:] in (('attachments',), ('sidecars',), ('external_files',)):
                    yield obj, key, '旁档'
                elif location[-1:] in (('subtitle',), ('subtitles',), ('external_subtitles',)):
                    yield obj, key, '字幕'
                elif location[-1:] in (('object_masks',), ('mask',), ('matte',)):
                    yield obj, key, '蒙版'
                elif location[-1:] in (('tracking',), ('trajectory',)):
                    yield obj, key, '跟踪轨迹'
                elif location[-1:] in (('bgm',), ('soundtrack',)):
                    yield obj, key, 'BGM'


def records(data):
    def walk(value, keys):
        if isinstance(value, dict):
            yield keys, value
            for field, item in value.items():
                if isinstance(item, (dict, list)) and field not in (
                        KEY, 'edit_journal', 'editor_branch_journal_v1', 'undo', 'redo', 'history'):
                    yield from walk(item, (*keys, field))
        elif isinstance(value, list):
            for item in value:
                yield from walk(item, keys)
    for field in ('video_tracks', 'audio_tracks', 'media_pool', 'styles', 'style_recipes', 'effects',
                  'speakers', 'render_settings', 'studio_state', 'edit_sequence'):
        yield from walk(data.get(field), (field,))
    for cue in data.get('cues', ()):
        yield from walk(cue.get('appearance_override'), ('cues', 'appearance_override'))


def _shape(archive):
    if not isinstance(archive, dict) or archive.get('version') != 1 or not isinstance(archive.get('files'), dict):
        raise ValueError('不可识别的可携式工程清单')
    for name, row in archive['files'].items():
        match = NAME.fullmatch(name)
        if (not isinstance(row, dict) or not re.fullmatch('[a-f0-9]{64}', str(row.get('sha256', '')))
                or type(row.get('bytes')) is not int or row['bytes'] < 0
                or not (match and match[2] in ALLOWED and match[1] == row['sha256'] or SIDE.fullmatch(name))):
            raise ValueError('交付清单含非法的文件名或校验值')
    if (not isinstance(archive.get('location', ''), str)
            or not isinstance(archive.get('rebuild', []), list)):
        raise ValueError('非法的交付根目录')
    if not all(isinstance(n, str) and PENDING.fullmatch(n) for n in archive.get('rebuild', ())):
        raise ValueError('非法的嵌套重建位置')


def _relative(value, archive):
    # A normal edit may add a new file or relink one existing asset. Do not
    # silently steal that reference, even if it happens to have the same name.
    if not isinstance(value, str):
        return None
    name = value.replace('\\', '/')
    previous = archive.get('location')
    if previous:
        prefix = previous.replace('\\', '/').rstrip('/') + '/'
        if name[:len(prefix)].casefold() == prefix.casefold():
            name = name[len(prefix):]
    if name in archive['files'] or name in archive.get('rebuild', ()):
        return name
    return None


def _verify(folder, name, row, cancel=None):
    # _shape already checked the complete relative name. checksum performs
    # the physical containment walk and binds the read to the same open file.
    source = folder/name
    if not source.is_relative_to(folder):
        raise ValueError('交付文件越界')
    try:
        valid = checksum(source, cancel, size=row['bytes']) == row['sha256']
    except InterruptedError:
        raise
    except OSError as exc:
        raise ValueError(f'交付文件缺失或不可读，请检查是否已移动整个文件夹：{name}') from exc
    if not valid:
        raise ValueError(f'交付文件校验失败，内容已被替换：{name}')
    return source


def _rebuild_moved_previews(payload, marker):
    # A lean copy can have been opened and saved on a second machine. Its
    # current nest picture then belongs to that machine's disposable cache.
    # The original layers are in the document. Never probe the former cache.
    nests = payload['studio_state'].get('nestedSequences') or {}
    for asset in payload.get('media_pool', ()):
        sid = (asset.get('video_metadata') or {}).get('nestedSequence')
        if sid not in nests or _relative(asset.get('canonical_source'), marker):
            continue
        render = nests[sid].get('render') or {}
        if render.get('path') != asset.get('canonical_source'):
            raise ValueError('嵌套画面与素材绑定不一致')
        name = 'rebuild-'+hashlib.sha256(str(sid).encode('utf8')).hexdigest()+'.mkv'
        if name not in marker.setdefault('rebuild', []):
            marker['rebuild'].append(name)
        render['path'] = asset['canonical_source'] = name
        asset.update(offline=True, relink_state='offline')


def bind_paths(payload, project_path, cancel=None):
    """Called on the private decoded document, before media validation or probes."""
    marker = (payload.get('studio_state') or {}).get(KEY)
    if marker is None:
        return
    _shape(marker)
    root = local_path(project_folder_for(Path(project_path).absolute()))
    previous = marker.get('location')
    if previous and PureWindowsPath(previous) != PureWindowsPath(root):
        _rebuild_moved_previews(payload, marker)
    resolved = {}
    for obj, field, kind in list(path_fields(payload)):
        name = _relative(obj[field], marker)
        if name is None:
            if not marker.get('location'):
                raise ValueError(f'交付引用未经清单确认：{field}')
            continue
        if name not in resolved:
            row = marker['files'].get(name)
            if row is None:
                resolved[name] = str(local_path(root/name))
            else:
                resolved[name] = str(_verify(root, name, row, cancel))
        obj[field] = resolved[name]
    # The P11 binding is a stream metadata fingerprint, including the path.
    # It may be regenerated only after verifying the actual transferred bytes.
    from ..media.relocation_identity import fingerprint_at_source
    media = payload.get('media') or {}
    for name, path in resolved.items():
        row = marker['files'].get(name, {})
        if not row.get('stream'):
            continue
        s = Path(path).stat()
        value = fingerprint_at_source(dict(row['stream'], size=s.st_size, mtime_ns=s.st_mtime_ns), path)
        if not value:
            raise ValueError('交付工程缺少素材流信息')
        for asset in payload.get('media_pool', ()):
            if asset.get('canonical_source') == path:
                asset['fingerprint'] = value
        if media.get('path') == path:
            media['fingerprint'] = value
    for name, row in marker['files'].items():
        if SIDE.fullmatch(name) and name not in resolved:
            _verify(root, name, row, cancel)
    marker['location'] = str(root)


def import_files(payload, source, target):
    """An editable import gets its own bytes. Never follow absolute paths from the manifest."""
    marker = (payload.get('studio_state') or {}).get(KEY)
    if marker is None:
        return
    _shape(marker)
    root = local_path(project_folder_for(source))
    for name, row in marker['files'].items():
        src = _verify(root, name, row)
        goal = local_path(target.parent/name)
        if not goal.is_relative_to(target.parent):
            raise ValueError('交付文件越界')
        goal.parent.mkdir(parents=True, exist_ok=True)
        with src.open('rb') as reader, goal.open('xb') as writer:
            shutil.copyfileobj(reader, writer, 1024*1024)
        _verify(target.parent, name, row)
    side = source.with_name(source.name + OUTPUTS)
    if marker.get('outputs') or local_path(side).is_file():
        local_path(side)
        before = file_stamp(side)
        dest = target.with_name(target.name + OUTPUTS)
        with side.open('rb') as reader, dest.open('xb') as writer:
            shutil.copyfileobj(reader, writer)
        if checksum(side, expected=before) != checksum(dest):
            raise ValueError('多成片设置在导入时变化')


def collection_identity(project):
    """Match Collection's original source check, stable across moves of a verified bundle."""
    media = asdict(project.media)
    styles = [asdict(s) for s in project.styles]
    archive = project.studio_state.get(KEY)
    if archive:
        name = _relative(media['path'], archive)
        if name in archive['files']:
            media.update(path=name, fingerprint=archive['files'][name]['sha256'])
        for style in styles:
            if name := _relative(style.get('font_file'), archive):
                style['font_file'] = name
    value = [project.project_id, media, [asdict(c) for c in project.cues], styles]
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def summary_source(marker, value, project_path):
    """Library projection is metadata only. Never map arbitrary absolute paths by basename."""
    source = str(value or '').replace('\\', '/')
    old = marker.get('location')
    if isinstance(old, str) and old:
        base = old.replace('\\', '/').rstrip('/') + '/'
        if source[:len(base)].casefold() == base.casefold():
            source = source[len(base):]
    match = NAME.fullmatch(source)
    if match and match[2] in MEDIA:
        return str(project_folder_for(Path(project_path).absolute()) / source)
    return value or ''
