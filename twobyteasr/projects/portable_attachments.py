"""Expand only named, validated edit documents. Never enumerate the user's library."""
from __future__ import annotations

import json
from pathlib import Path
import re

from .portable_project import OUTPUTS, SIDE
from ..storage.portable_transfer import file_stamp, local_path
from ..storage.project_folder import project_folder_for


def _file(folder, name, alt):
    if not SIDE.fullmatch(name):
        raise ValueError('工程附件标识无效')
    path = local_path(folder/name)
    if not path.exists() and alt is not None:
        path = local_path(alt)
    file_stamp(path)
    return path


def _paint(data, folder, add, verify):
    from ..playback import paint_store as paint

    pending = list(sorted(paint.referenced(data)))
    done = set()
    while pending:
        sha = pending.pop()
        if sha in done:
            continue
        done.add(sha)
        name = sha+paint.SUFFIX
        rel = 'paints/'+name
        path = _file(folder, rel, paint.library_root()/name)
        if path.stat().st_size > paint.MAX_FILE:
            raise ValueError('画笔文件过大')
        decoded = json.loads(paint._unpacked(name, path.read_bytes()))
        if not isinstance(decoded, dict) or decoded.get('format') != '2bpaint' or decoded.get('version') != 1:
            raise ValueError('无法识别笔画文档')
        verify(decoded)
        add(path, rel, '画笔文档')
        for block in decoded['blocks']:
            if not re.fullmatch('[a-f0-9]{64}', block) or block == sha:
                raise ValueError('笔画分块无效')
            pending.append(block)
        for key, suffix in (('presets', paint.PRESET_SUFFIX), ('stills', paint.STILL_SUFFIX)):
            for value in decoded.get(key, ()):
                leaf = value+suffix
                part = _file(folder, 'paints/'+leaf, paint.library_root()/leaf)
                if part.stat().st_size > (paint.MAX_STILL if key == 'stills' else paint.MAX_PRESET):
                    raise ValueError('画笔附件过大')
                paint._unpacked(leaf, part.read_bytes())
                add(part, 'paints/'+leaf, '画笔取样' if key == 'stills' else '笔刷')


def _puppets(data, folder, add, verify):
    from ..puppet import store
    from ..puppet.clip_binding import referenced_docs

    for sha in sorted(referenced_docs(data)):
        name = sha+store.DOC_SUFFIX
        rel = 'puppets/'+name
        path = _file(folder, rel, store.library_root()/name)
        doc = store._load(path, sha)
        if not doc:
            raise ValueError('木偶文档不可读取')
        verify(doc)
        add(path, rel, '木偶文档')
        for texture in doc['textures']:
            value = texture['sha256']
            name = 'textures/'+value+'.png'
            path = _file(folder, 'puppets/'+name, store.library_root()/name)
            if not store._texture_intact(path, value):
                raise ValueError('木偶贴图校验失败')
            add(path, 'puppets/'+name, '木偶贴图')


def clip_documents(data, project_path, add, issue, verify, inline):
    from .studio_project import _named_documents
    from ..playback import code_store

    folder = project_folder_for(project_path)
    kinds = _named_documents(data)
    for kind, label, collect in (('puppet', '木偶旁档', _puppets), ('paint', '画笔旁档', _paint)):
        if kind in kinds:
            try:
                collect(data, folder, add, verify)
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as e:
                issue(label, Path(e.filename).name if getattr(e, 'filename', None) else label)
    code = {}
    assets = {a['asset_id']: a for a in data.get('media_pool', ())}
    for uid, record in (data['studio_state'].get('codeClips') or {}).items():
        try:
            sha = record['source']
            name = sha+'.html'
            rel = 'codeclips/'+name
            path = _file(folder, rel, code_store.library()/name)
            raw = code_store._page(path, sha)
            if not raw or re.search(rb'(?i)(?:authorization\s*[:=]|(?:api[_-]?key|access_token|password|secret)'
                                    rb'["\x27]?\s*[:=]\s*["\x27][^"\x27]+|file://|(?<![a-z0-9])[A-Z]:[\\/])', raw):
                raise ValueError('代码片段含本机引用或受保护内容')
            for face in sorted(set(re.findall(rb'https://tubai\.invalid/([\w.-]+)', raw))):
                inline('代码字体', face.decode('ascii')+' · 随应用提供，未复制字库')
            add(path, rel, '代码页面')
            render = record['render']['digest']
            name = render + '.mkv'
            rel = 'codeclips/'+name
            if not SIDE.fullmatch(rel) or uid not in assets:
                raise ValueError('代码画面标识不完整')
            source = assets[uid].get('canonical_source') or ''
            if Path(source).stem == render:
                # A rendered code clip has no guaranteed offline renderer on the recipient.
                film = local_path(source, base=folder)
                if not film.is_file():
                    film = _file(folder, rel, code_store.film(render))
                add(film, rel, '代码画面')
                code[uid] = (film, rel)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            issue('代码旁档', str(uid))
    return code


def output_settings(project_path, data):
    """Return validated detached film versions. Never acquire a write lock beside the source."""
    from .studio_project import SubtitleProject
    from ..exports.output_collection import Collection

    side = project_path.with_name(project_path.name+OUTPUTS)
    local_path(side)
    if not side.exists():
        return None, None
    original = file_stamp(side)
    if original[3] > 128 * 1024 * 1024:
        raise ValueError('多成片设置过大，无法完整核实')
    raw = side.read_bytes()
    if file_stamp(side) != original or len(raw) != original[3]:
        raise ValueError('多成片设置已变化')
    source = SubtitleProject.from_dict(data)
    book = Collection.readonly(source, raw)
    films = {}
    for key, row in book._data['films'].items():
        films[key] = dict(now=row['now'], past=row['past'], future=row['future'],
                          status='draft', attempts=0, issues=[], output='', target='', job_id='')
    return side, dict(schema=1, active=book.active, films=films)


def font_notice(source_hash):
    """Match bundled license notices by file contents, never by a font's family or filename."""
    from ..runtime_paths import detect_install_root
    from ..storage.portable_transfer import checksum

    base = detect_install_root()/'assets/fonts'
    for group in ('JetBrainsMono', 'MaokenAssortedSans', 'SourceHanSerifSC', 'TitleFonts'):
        index = base/(group+'-SOURCE.json')
        if not index.is_file():
            continue
        metadata = json.loads(local_path(index).read_bytes())
        rows = metadata.values() if group == 'TitleFonts' else (metadata,)
        for row in rows:
            if not isinstance(row, dict) or row.get('sha256') != source_hash:
                continue
            leaf = row.get('license_file', '')
            if not re.fullmatch(r'[a-zA-Z0-9_-]+-OFL[.]txt', leaf):
                raise ValueError('内置字体的授权说明不完整')
            path = local_path(base/leaf)
            if checksum(path) != row.get('license_sha256'):
                raise ValueError('字体授权说明校验失败')
            return path
    return None


def subtitle_companion(path, instance, verify):
    """Resolve only a sidecar corroborated by the import receipt, never adjacent exports."""
    from ..exports.srt_codec import SIDECAR_FORMAT, sidecar_path
    from ..storage.portable_transfer import digest

    token = instance.get('export_id')
    if not token or path.suffix.lower() in ('.json', '.lrc'):
        return None
    stem = 'subtitles/'+instance['sha256']
    legacy = re.fullmatch(r'legacy-json-([0-9a-f]{64})', str(token))
    if legacy:
        choices = [path.with_suffix('.json')]
        if '.' in path.stem:
            base = path.stem.rsplit('.', 1)[0].removesuffix('.translation')
            choices.append(path.with_name(base+'.json'))
    else:
        choices = [sidecar_path(path)]
    for candidate in dict.fromkeys(choices):
        side = local_path(candidate)
        if not side.is_file() or file_stamp(side)[3] > 64*1024*1024:
            continue
        raw = side.read_bytes()
        if legacy and digest(raw) != legacy[1]:
            continue
        body = json.loads(raw.decode('utf-8-sig'))
        if not isinstance(body, dict):
            continue
        if legacy:
            if body.get('kind') != '2byteasr-subtitle-export' or body.get('schema_version') != 1:
                continue
            name = stem+'.json'
        else:
            if (body.get('format') != SIDECAR_FORMAT or body.get('version') != 1
                    or body.get('export_id') != token or body.get('sha256') != instance['sha256']
                    or not isinstance(body.get('rows'), list)):
                continue
            name = stem+path.suffix.lower()+'.2byte.json'
        verify(body)
        return side, name, digest(raw)
    raise ValueError('导入字幕的配套元数据缺失或不符')
