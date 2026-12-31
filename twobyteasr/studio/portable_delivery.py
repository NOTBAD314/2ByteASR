"""Assemble a private copy and publish its project file last, after a real read-back."""
from __future__ import annotations

import json
from pathlib import Path
import re

from ..media.relocation_identity import FINGERPRINT_FIELDS, fingerprint_at_source
from ..projects.portable_inventory import Inventory, Item
from ..projects.portable_project import (KEY, LIST, MISSING, OUTPUTS, PENDING, PROJECT, collection_identity,
                                         path_fields)
from ..projects.studio_project import load_project, require_private_output, studio_data_root
from ..storage.portable_transfer import (CHANGED, Transfer, check_stop, checksum, digest, encode,
                                          file_stamp)
from ..storage.storage_media_preservation import strong_media_references
from ..storage.storage_service import StorageService


def _json(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf8')


def _edit_identity(data):
    """Ignore only read-back measurements which arrive after a Studio tab opens.

    The asset, file stamps, full-file SHA-256, per-clip stream choices, track
    ordinals, gain, masks and nested identities are still bound. In particular
    never drop the entire metadata objects: they also carry authored records.
    """
    from ..projects.project_fields import observed_media
    observed = observed_media()
    # These are exactly the keys StudioMediaPoolPanel._metadata_dicts
    # updates asynchronously. In particular a newly decoded nested source
    # may acquire its first has_audio/sample_rate/channel report.
    probes = {'video_metadata': {'width', 'height', 'fps', 'has_video'},
              'audio_metadata': {'has_audio', 'sample_rate', 'channels', 'stream_index', 'source_start_ms',
                                 'sample_timeline_origin_ms', 'streams'}}
    result = dict(data, media_pool=[])
    result.pop('updated_at', None)
    for asset in data['media_pool']:
        row = dict(asset)
        for key, fields in probes.items():
            if key in observed and isinstance(asset.get(key), dict):
                row[key] = {k: v for k, v in asset[key].items() if k not in fields}
        result['media_pool'].append(row)
    return result


def _binding(plan):
    # The on-disk owner, edit snapshot, selected mode and source file identities
    # must all agree. No absolute filename is written to the local receipt.
    project = plan.original
    version = file_stamp(project) if project.is_file() else None
    data = _edit_identity(plan.data)
    return digest(encode([str(project), version, plan.mode, data, sorted(map(str, plan.fonts)),
                          sorted((str(k), v) for k, v in plan.sources.items())]))


def _hash_sources(job, plan):
    sources = dict(plan.sources)
    if plan.original.is_file():
        sources[plan.original] = file_stamp(plan.original)
    hashes = {}
    job.total = sum(ver[3] for ver in sources.values())
    def tick(size):
        job.done += size
        job.notify('核对来源', name, force=False)
    for path, version in sources.items():
        name = path.name
        job.notify('核对来源', name)
        hashes[path] = checksum(path, job.cancel, expected=version, tick=tick)
        if path in plan.expected and plan.expected[path] != hashes[path]:
            raise ValueError(CHANGED)
    job.seal(sorted((str(path), sources[path], value) for path, value in hashes.items()))
    job.done = 0
    return sources, hashes


def _copies(plan, hashes):
    # Deduplication shares the bytes, never the asset IDs, track assignments or streams.
    names = {}
    blobs = {}
    for source in plan.sources:
        if source == plan.output_side:
            continue
        sha = hashes[source]
        forced = plan.forced.get(source)
        name = forced or names.setdefault(sha, 'tb-'+sha+source.suffix.lower())
        if name in blobs and hashes[blobs[name]] != sha:
            raise ValueError('有不同内容的同名旁档，未覆盖')
        blobs.setdefault(name, source)
    for row in plan.items:
        if row.selected and row.path and row.path != plan.output_side:
            row.sha256 = hashes[row.path]
            row.stored = plan.forced.get(row.path) or names[row.sha256]
            if row.slot:
                obj, field = row.slot
                obj[field] = row.stored
    for obj, field, row in plan.aliases:
        obj[field] = row.stored
    return blobs


def _streams(plan, files, root, cancel):
    from ..media.media_availability import probe_sources

    for row in plan.items:
        if not row.selected or not row.slot or row.slot[1] != 'canonical_source' or not row.path:
            continue
        asset = row.slot[0]
        expected = asset.get('fingerprint', '')
        if not re.fullmatch('[0-9a-f]{20}', str(expected)):
            continue
        check_stop(cancel)
        entry = files[row.stored]
        if 'stream' not in entry:
            target = str(root/row.stored)
            result = probe_sources([target], decode=True, timeout=8, cancel_check=cancel)[target]
            info = result.get('identity') or {}
            if result.get('status') != 'available' or not fingerprint_at_source(info, target):
                raise ValueError(f'副本无法确认音视频流：{asset["display_name"]}')
            entry['stream'] = {k: info[k] for k in FINGERPRINT_FIELDS if k not in ('size', 'mtime_ns')}
        version = plan.sources[row.path]
        meta = dict(entry['stream'], size=version[3], mtime_ns=version[4])
        if fingerprint_at_source(meta, str(row.path)) != expected:
            raise ValueError(f'来源与工程记录不符，请先重新链接：{asset["display_name"]}')


def _indexed_cache(plan, service):
    # Keep an inventory-only export useful even when none of the caches
    # are embedded in the document. The storage database itself never travels.
    from collections import Counter
    import sqlite3
    from ..storage.storage_media_preservation import canonical_media_path
    lookup = getattr(service, '_registered', None)
    if lookup is None:
        return
    try:
        entries, _ = lookup(read_only=True)
    except (OSError, sqlite3.Error):
        plan.items.append(Item('本机缓存', '存储索引', 'cache', 'manual', detail='无法读取索引'))
        return
    active = {canonical_media_path(a['canonical_source'], plan.original): a['asset_id']
              for a in plan.data['media_pool'] if a.get('canonical_source')}
    counts = Counter()
    for path, (_, producer, source, *_) in entries.items():
        if not source or Path(path) in plan.sources:
            continue
        uid = active.get(canonical_media_path(source))
        if uid:
            kind = '代理' if producer in ('media_proxy', 'indexed_media') else '缓存'
            counts[kind, uid] += 1
    for (kind, uid), count in sorted(counts.items()):
        plan.items.append(Item(kind, '本机索引', 'cache', 'indexed', owner=uid,
                               detail=f'已登记 {count} 项，可重新生成，未复制缓存库'))


def _report(job, plan, files, project_hash=''):
    report = dict(version=1, mode=plan.mode, files=files, entries=[row.public() for row in plan.items],
                  missing=plan.issues, unique_bytes=sum(row['bytes'] for row in files.values()))
    if project_hash:
        report.update(project=PROJECT, project_sha256=project_hash)
    missing = ['工程交接 · 缺失与需确认项目', '']
    for row in plan.items:
        if row.status in ('missing', 'license', 'manual') or row.kind == '字体':
            hint = row.detail or ('未使用' if row.category == 'unused' else '需要重新链接')
            missing.append(f'{row.kind} · {row.source} · {hint}')
    if len(missing) == 2:
        missing.append('没有发现缺失项目。')
    content = ('\n'.join(missing)+'\n').encode('utf8')
    job.put(MISSING, content, digest(content), track=False)
    raw = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2).encode('utf8')
    job.put(LIST if project_hash else job.staging, raw, digest(raw), track=False)


def _verify_project(job, plan, raw, files):
    from ..exports.output_collection import Collection
    data = plan.data
    expected = set(strong_media_references(data, job.root/PROJECT))
    path = job.put(job.staging, raw, digest(raw), track=False)
    job.notify('重开工程', PROJECT)
    from ..system import studio_mode
    # Same ownership route as an imported working copy. Only this newly
    # created, byte-verified staging file is eligible, never the original.
    if studio_mode.daily():
        studio_mode.remember_import(path)
    project = load_project(path, apply_annotations=False, cancel_check=job.cancel, adopt_attachments=False)
    check = project.to_dict()
    actual = set(strong_media_references(check, job.root/PROJECT))
    if (actual != expected or any(not Path(p).is_relative_to(job.root) for p in actual)
            or project.project_id != job.uid
            or [(c.id, c.start_ms, c.end_ms, c.text) for c in project.cues] !=
               [(c['id'], c['start_ms'], c['end_ms'], c['text']) for c in data['cues']]
            or [a.asset_id for a in project.media_pool] != [a['asset_id'] for a in data['media_pool']]):
        raise ValueError('交付工程重开核对失败，未发布')
    for obj, field, _ in path_fields(check):
        value = obj[field]
        if not Path(value).is_relative_to(job.root):
            raise ValueError(f'交付引用仍指向外部位置：{field}')
    if plan.outputs is not None:
        book = dict(plan.outputs, source=collection_identity(project))
        encoded = _json(book)
        Collection.readonly(project, encoded)
        name = PROJECT+OUTPUTS
        job.put(name, encoded, digest(encoded), track=False)
        files[name] = dict(bytes=len(encoded), sha256=digest(encoded))
        for item in plan.items:
            if item.path == plan.output_side:
                item.stored, item.sha256, item.size = name, digest(encoded), len(encoded)
    _report(job, plan, files, digest(raw))


def deliver(payload, original, folder, cancel, service=None, *, mode='full', resume=False,
            progress=None, fonts=(), families=None, refused=()):
    plan = Inventory(payload, original, mode, fonts=fonts, families=families, cancel=cancel)
    for row in plan.items:
        if row.owner in refused and row.status == 'ready' and row.selected:
            row.status, row.detail = 'missing', '工作台判定离线或版本不符，请重新链接'
            plan.issues.append(row.kind+' · '+row.source)
    if mode != 'report' and plan.issues:
        raise ValueError('离线或无法安全读取，请先核对：'+'、'.join(plan.issues[:5]))
    dest = require_private_output(Path(folder).absolute())
    ledger = require_private_output(studio_data_root()/'portable-transfers')
    job = Transfer(dest, service or StorageService(), ledger, cancel, progress)
    binding = _binding(plan)
    with job.open(binding, resume=resume):
        if mode == 'report':
            _indexed_cache(plan, job.service)
            job.estimate({}, len(encode([row.public() for row in plan.items]))*3)
            _report(job, plan, {})
            return job.publish(LIST)
        sources, hashes = _hash_sources(job, plan)
        files = {}
        blobs = _copies(plan, hashes)
        data = plan.data
        data['project_id'] = job.uid
        deferred = sorted({obj[k] for obj, k, _ in path_fields(data) if PENDING.fullmatch(obj[k])})
        expected = {name: plan.sources[path][3] for name, path in blobs.items()}
        overhead = len(_json(data)) + len(_json(plan.outputs)) + len(plan.items)*2048
        job.estimate(expected, overhead)
        job.labels = {name: f'{i}/{len(blobs)} · {path.name}'
                      for i, (name, path) in enumerate(blobs.items(), 1)}
        job.labels[job.staging] = PROJECT
        for name, source in blobs.items():
            job.put(name, source, hashes[source])
            files[name] = dict(sha256=hashes[source], bytes=expected[name])
        _streams(plan, files, job.root, cancel)
        data['studio_state'][KEY] = dict(version=1, files=dict(files), rebuild=deferred,
                                         outputs=plan.outputs is not None)
        raw = job.staged_document()
        if raw is None:
            raw = _json(data)
        elif encode(_edit_identity(json.loads(raw))) != encode(_edit_identity(data)):
            raise ValueError(CHANGED)
        _verify_project(job, plan, raw, files)
        for path, version in sources.items():
            job.notify('复核来源', path.name)
            if checksum(path, cancel, expected=version) != hashes[path]:
                raise ValueError(CHANGED)
        result = job.publish(PROJECT)
        job.remaining = 0
        job.notify('交付完成', result.name)
        return result
