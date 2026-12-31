"""Read-only project shelf and explicit, undoable references in the current Studio."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path
import tempfile
import uuid

from ..media.reference_identity import KEY, local_path, origin, require_current, stamp
from ..projects.studio_project import MediaAsset, PROJECT_SUFFIX
from ..timeline import nested_sequences as nests


@dataclass(frozen=True)
class Shelf:
    path: str
    revision: list
    project_id: str
    assets: dict
    sequences: dict
    captions: int
    sound: int


@dataclass(frozen=True)
class Choice:
    shelf: Shelf
    kind: str
    key: str
    media: dict
    sequences: dict
    parents: tuple
    notes: tuple
    destination: str = ''


def _require_same(path, expected):
    if stamp(path) != expected:
        raise ValueError('预览后文件已变化，请重新预览')


def read_shelf(path, cancel=lambda: False):
    """No load_project: opening a user's original may finalise a backup or restore evidence."""
    from ..projects.project_read_cache import read_payload
    from .document_client import DocumentClient, native_file
    from .media_dependencies import _digest
    path = local_path(path)
    if path.suffix.lower() != PROJECT_SUFFIX:
        raise ValueError('请选择已保存的兔白工程')
    revision = stamp(path, cancel)
    # Never give the writer the original path, even for legacy conversion.
    with tempfile.TemporaryDirectory(prefix='readonly-project-') as name:
        staged = Path(name) / ('source' + PROJECT_SUFFIX)
        with path.open('rb') as source, staged.open('xb') as out:
            _digest(source, cancel, out)
        _require_same(path, revision)
        if native_file(staged):
            target = staged.with_name('view' + PROJECT_SUFFIX)
            with DocumentClient(staged) as document:
                info = document.request('legacy', path=target)
            if not target.is_file() or target.stat().st_size != info['bytes']:
                raise ValueError('工程快照不完整，未读取')
            staged = target
        data = read_payload(staged, defer_journal=True, cancel_check=cancel)
    if data.get('autosave') or data.get('_render_snapshot_only') or not data.get('project_id'):
        raise ValueError('请先在来源工作台正常另存，不能引用恢复点或渲染快照')
    if 'portable_archive_v1' in (data.get('studio_state') or {}):
        from ..projects.portable_project import bind_paths
        # Resolve against the donor, never the isolated metadata staging file.
        bind_paths(data, path, cancel)
        _require_same(path, revision)
    assets = {}
    for row in data.get('media_pool', ()):
        item = MediaAsset(**{k: row[k] for k in MediaAsset.__dataclass_fields__ if k in row})
        item.validate()
        if item.asset_id in assets:
            raise ValueError('来源工程的素材 ID 重复，不能确定引用')
        assets[item.asset_id] = item
    state = data.get('studio_state') or {}
    tracks = data.get('video_tracks') or []
    sequences = dict(state.get(nests.KEY) or {})
    if '' in sequences:
        raise ValueError('来源序列缺少 ID')
    if any(t.get('clips') for t in tracks):
        duration = max(c['timeline_out_ms'] for t in tracks for c in t.get('clips', ()))
        sequences[''] = dict(name=path.stem + ' · 主序列', version=nests.VERSION, duration_ms=duration,
                             video_tracks=tracks, clip_transitions=[t for t in state.get(nests.TRANSITIONS, ())
                                                                  if t.get('media') == 'video'])
    if not assets and not sequences:
        raise ValueError('来源工程没有可引用的素材')
    return Shelf(str(path), revision, str(data['project_id']), assets, sequences, len(data.get('cues') or ()),
                 sum(len(t.get('clips', ())) for t in data.get('audio_tracks', ())))


def _receipt(shelf, kind, key, **more):
    return dict(kind=kind, project=shelf.path, project_id=shelf.project_id, source_id=key,
                revision=shelf.revision, **more)


def _id(prefix):
    return prefix + '-' + uuid.uuid4().hex[:16]


def _probe(asset, shelf, path, cancel):
    from .asset_vault_ui import vault_metadata
    from ..media.media_service import GLOBAL_MEDIA_SERVICE
    if asset.video_metadata.get('generator') or asset.video_metadata.get(nests.CLIP_KEY):
        raise ValueError('生成器或嵌套画面不能作为原片引用，请选择序列')
    path = local_path(path)
    before = stamp(path, cancel)
    # A same-name replacement can have the old timestamps. Invalidate the cached probe.
    identity = GLOBAL_MEDIA_SERVICE.metadata(path, refresh=True, cancelled=cancel).to_dict()
    duration, video, audio = vault_metadata(path, identity)
    if duration <= 0 or not (video.get('has_video') or audio.get('has_audio')):
        raise ValueError('没有可用的画面或声音')
    _require_same(path, before)
    video[KEY] = _receipt(shelf, 'asset', asset.asset_id, stamp=before)
    fresh = MediaAsset(_id('reference'), str(path), path.name, str(identity.get('fingerprint') or ''),
                       duration, video, audio)
    fresh.validate()
    return fresh


def preview(shelf, kind, key, *, replacement='', destination='', cancel=lambda: False):
    """Probe only the item chosen by the editor or its transitive video dependencies."""
    if kind not in ('asset', 'copy', 'sequence'):
        raise ValueError('未知引用类型')
    _require_same(shelf.path, shelf.revision)
    files, sequences, visiting, parents = {}, {}, set(), set()
    notes = []
    # A referenced child can be picked directly, without an enclosing clip in the donor.
    # Resolve its own ancestry as well as the paths of nested children.
    ancestry = {}
    if kind == 'sequence':
        for entry in shelf.assets.values():
            inner = entry.video_metadata.get(nests.CLIP_KEY)
            ref = origin(entry)
            if inner and ref.get('kind') == 'sequence':
                ancestry.setdefault(inner, set()).update([ref['project'], *ref.get('parents', ())])

    def collect(uid, path=''):
        if uid in files:
            return
        asset = shelf.assets.get(uid)
        if not asset:
            raise ValueError('来源素材缺失，无法引用')
        if cancel():
            raise InterruptedError('已取消')
        new = _probe(asset, shelf, path or asset.canonical_source, cancel)
        if asset.fingerprint and asset.fingerprint != new.fingerprint:
            notes.append(f'{asset.display_name} · 位置或版本与来源工程记录不同')
        if origin(asset) and origin(asset).get('stamp') != origin(new)['stamp']:
            notes.append(f'{asset.display_name} · 与上次引用版本不同')
        files[uid] = new

    def visit(sid):
        if sid in visiting:
            raise ValueError('来源工程包含循环引用')
        if sid in sequences:
            return
        if len(visiting) >= 32:
            raise ValueError('嵌套过深，请先在来源工程展开')
        raw = shelf.sequences.get(sid)
        if not raw or raw.get('version') != nests.VERSION or int(raw.get('duration_ms') or 0) <= 0:
            raise ValueError('序列缺失、时长无效或版本不支持')
        visiting.add(sid)
        parents.update(ancestry.get(sid, ()))
        tracks = raw.get('video_tracks') or []
        if not any(t.get('clips') for t in tracks):
            raise ValueError('空序列不能引用')
        seen = set()
        for track in tracks:
            for clip in track.get('clips', ()):
                if not clip.get('id') or clip['id'] in seen:
                    raise ValueError('序列中有重复或缺失的片段 ID')
                seen.add(clip['id'])
                asset = shelf.assets.get(clip.get('asset_id'))
                if asset is None:
                    raise ValueError('序列依赖缺失')
                effects = clip.get('effects') or {}
                child = nests.nest_id(effects) or asset.video_metadata.get(nests.CLIP_KEY)
                if child:
                    if child != asset.video_metadata.get(nests.CLIP_KEY):
                        raise ValueError('序列和画面标记不一致')
                    visit(child)
                    duration = shelf.sequences[child]['duration_ms']
                else:
                    if set(effects) - {'blendMode', 'chromaKey', 'parentRef'}:
                        raise ValueError('含特效或外部旁档的序列无法保证画面一致，请先在来源工程输出')
                    collect(asset.asset_id)
                    duration = files[asset.asset_id].duration_ms
                if not 0 <= clip['source_in_ms'] < clip['source_out_ms'] <= duration:
                    raise ValueError('素材短于序列使用范围，未截断')
        visiting.remove(sid)
        sequences[sid] = raw

    if kind == 'sequence':
        visit(key)
        notes.append(f'只引用画面，按本工程画布生成嵌套。来源的声音与字幕不带入（工程共 {shelf.sound} 个音频片段、{shelf.captions} 条字幕）。')
        notes.append('固定在此版本，后续需手动预览更新。原工程不会被修改。')
    else:
        collect(key, replacement)
        if kind == 'copy':
            target = local_path(destination, new=True)
            if target.exists() or not target.parent.is_dir():
                raise ValueError('副本需要全新的文件名，不会覆盖现有文件')
            if target.suffix.lower() != Path(files[key].canonical_source).suffix.lower():
                raise ValueError('副本不能更改文件类型')
            notes.append('仅复制这一份文件并校验。撤销会移出媒体池，磁盘副本保留。')
        else:
            notes.append('引用原文件，不复制媒体。移动或改版后需要确认更新。')
    _require_same(shelf.path, shelf.revision)
    return Choice(shelf, kind, key, files, sequences, tuple(sorted(parents)), tuple(notes), str(destination))


def make_copy(choice, cancel=lambda: False):
    """Only after the confirmation click. A failed or cancelled file is never adopted."""
    from .media_dependencies import _digest
    if choice.kind != 'copy':
        raise ValueError('未选择独立副本')
    old = choice.media[choice.key]
    require_current(old)
    target = local_path(choice.destination, new=True)
    _require_same(choice.shelf.path, choice.shelf.revision)
    with Path(old.canonical_source).open('rb') as f, target.open('xb') as out:
        expected = _digest(f, cancel, out)
    with target.open('rb') as f:
        if _digest(f, cancel) != expected:
            raise ValueError('副本校验失败，文件保留，未加入媒体池')
    require_current(old)
    return _probe(old, choice.shelf, target, cancel)


def affected(project, asset_id):
    """All direct uses and enclosing nests, including repeated parent placements."""
    used = {asset_id}
    records = nests.records(project)
    names = set()
    while True:
        found = {sid for sid, record in records.items()
                 if isinstance(record, dict) and any(c.get('asset_id') in used for t in record.get('video_tracks', ())
                                                   for c in t.get('clips', ()))}
        new = found - names
        if not new:
            break
        names.update(new)
        used.update(a.asset_id for a in project.media_pool if a.video_metadata.get(nests.CLIP_KEY) in new)
    placements = [(t, c) for t in (*project.video_tracks, *project.audio_tracks) for c in t.clips if c.asset_id in used]
    return placements, names


def impact(project, target):
    if not target:
        return ()
    old = next((asset for asset in project.media_pool if asset.asset_id == target), None)
    if not old or not origin(old):
        raise ValueError('引用已移除，请重新选择')
    placements, containers = affected(project, target)
    uses = tuple((t.id, c.id, c.timeline_in_ms, c.timeline_out_ms, c.source_in_ms, c.source_out_ms, t.locked)
                 for t, c in placements)
    nested = tuple((sid, row['id'], c['id'], c['source_in_ms'], c['source_out_ms'], row.get('locked', False))
                   for sid in sorted(containers) for row in nests.records(project)[sid]['video_tracks']
                   for c in row['clips'])
    return old.canonical_source, old.fingerprint, old.duration_ms, copy.deepcopy(origin(old)), uses, nested


def current_impact(project, target, snapshot=None):
    """The local placement list stays available when even the donor cannot be opened."""
    path, _, duration, provenance, uses, containers = snapshot or impact(project, target)
    tracks = {t.id: t.name for t in (*project.video_tracks, *project.audio_tracks)}
    records = nests.records(project)
    inner = sorted({row[0] for row in containers})
    lines = [f'原工程：{provenance["project"]} · {provenance["project_id"]}',
             f'原位置：{path} · {duration} ms',
             f'影响本工程 {len(uses)} 个时间线片段，涉及 {len(inner)} 个嵌套。保留已有剪点。']
    for tid, _, start, end, _, _, locked in uses:
        name = tracks.get(tid) or tid
        label = f'{name} · {tid}' if name != tid else tid
        lines.append(f'{label} · {start}–{end} ms' + (' · 已锁定' if locked else ''))
    lines.extend(f'嵌套：{records[sid].get("name") or sid} · {sid}' for sid in inner)
    return '\n'.join(lines)


def describe(project, choice, target=''):
    def candidate(uid, item):
        return f'候选：{item.canonical_source} · {item.duration_ms} ms · {uid}'

    lines = [] if target else [choice.shelf.path, *choice.notes]
    if target:
        snapshot = impact(project, target)
        provenance = snapshot[3]
        if choice.kind == 'asset':
            lines.append(candidate(choice.key, choice.media[choice.key]))
        if choice.shelf.path != provenance.get('project'):
            lines.append('候选工程：' + choice.shelf.path)
        lines.append(current_impact(project, target, snapshot))
        if choice.shelf.revision != provenance.get('revision'):
            lines.append('来源工程的版本或位置已变化。')
        if choice.kind == 'asset' and origin(choice.media[choice.key])['stamp'] != provenance.get('stamp'):
            lines.append('原文件的位置或内容已变化。')
        lines.extend(choice.notes)
    if choice.kind == 'sequence':
        seq = choice.sequences[choice.key]
        lines.append(f'序列：{seq["name"]} · {seq["duration_ms"]} ms · {len(seq["video_tracks"])} 轨')
    for uid, item in choice.media.items():
        if not target or choice.kind != 'asset':
            lines.append(candidate(uid, item))
        if any(a.asset_id == uid or a.display_name == item.display_name for a in project.media_pool):
            lines.append('有同名或同 ID 素材。按完整来源和版本识别，不覆盖其他条目。')
    if choice.destination:
        lines.append('新副本：' + choice.destination)
    return '\n'.join(lines)


def _check_uses(project, old, duration, media=None):
    from ..timeline.studio_clip_edit import video_track_locked
    rows, parents = affected(project, old.asset_id)
    for lane, _ in rows:
        if lane.locked or lane in project.video_tracks and video_track_locked(project, lane):
            raise ValueError('引用涉及已锁定轨道，未更新')
    if any(t.get('locked') for sid in parents for t in nests.records(project)[sid]['video_tracks']):
        raise ValueError('引用涉及已锁定的子轨道，未更新')
    if old.canonical_source == project.media.path:
        raise ValueError('主录像需先在工作台单独处理，未更新')
    ends = [c.source_out_ms for _, c in rows if c.asset_id == old.asset_id]
    ends += [c['source_out_ms'] for sid in parents for t in nests.records(project)[sid]['video_tracks']
             for c in t['clips'] if c['asset_id'] == old.asset_id]
    marks = (project.studio_state.get('source_monitor') or {}).get(old.asset_id) or {}
    if max([0, *ends, int(marks.get('out_ms') or 0), int(marks.get('in_ms') or -1) + 1]) > duration:
        raise ValueError('新文件短于已用范围或入出点，未截断。请先调整剪点。')
    if media is not None:
        if old.video_metadata.get('has_video') and not media.video_metadata.get('has_video'):
            raise ValueError('候选缺少原画面，未更新')
        if old.audio_metadata.get('has_audio') and not media.audio_metadata.get('has_audio'):
            raise ValueError('候选缺少原声，未更新')
        if len(old.audio_metadata.get('streams', ())) > len(media.audio_metadata.get('streams', ())):
            raise ValueError('候选音轨不完整，未更新')


def _material(working, item, previous=None):
    from ..timeline.studio_media_pool import relink_media_asset
    same = next((a for a in working.media_pool if a is not previous and
                 Path(a.canonical_source) == Path(item.canonical_source)), None)
    if same:
        if not previous and origin(same) and origin(item):
            fields = ('kind', 'project', 'project_id', 'source_id', 'stamp')
            if all(origin(same).get(k) == origin(item).get(k) for k in fields):
                require_current(same)
                return same
        raise ValueError('该位置已有其他素材，请使用独立副本或先更新对应引用')
    new = copy.deepcopy(item)
    if previous:
        # Keep edit ranges. This specific update has its own no-truncate policy.
        new.asset_id = previous.asset_id
        previous.video_metadata.pop(KEY, None)
        relink_media_asset(working, new.asset_id, new.canonical_source, fingerprint=new.fingerprint)
        new.relink_state = 'relinked'
        working.media_pool[working.media_pool.index(previous)] = new
    else:
        working.media_pool.append(new)
    return new


def _sequence(working, choice, previous, render):
    """Children first. Keep clip and track IDs scoped to their record, remap media and sequence IDs."""
    assets = {uid: _material(working, item) for uid, item in choice.media.items()}
    made = {}
    for key, raw in choice.sequences.items():
        replace = previous if key == choice.key else None
        sid = replace.video_metadata[nests.CLIP_KEY] if replace else _id('nest')
        tracks = copy.deepcopy(raw['video_tracks'])
        for lane in tracks:
            for clip in lane['clips']:
                original = choice.shelf.assets[clip['asset_id']]
                child = original.video_metadata.get(nests.CLIP_KEY)
                if child:
                    clip['asset_id'] = made[child].asset_id
                    clip.setdefault('effects', {})[nests.CLIP_KEY] = {'id': made[child].video_metadata[nests.CLIP_KEY]}
                else:
                    clip['asset_id'] = assets[original.asset_id].asset_id
                clip['audio_enabled'] = False
        record = dict(version=nests.VERSION, id=sid, name=str(raw['name'])[:60], duration_ms=int(raw['duration_ms']),
                      video_tracks=tracks, clip_transitions=copy.deepcopy(raw.get(nests.TRANSITIONS) or []))
        record['render'] = render(working, record)
        host = nests._asset(record)
        host.video_metadata[KEY] = _receipt(choice.shelf, 'sequence', key, parents=list(choice.parents),
                                             imported=record['render']['digest'])
        if replace:
            host.asset_id = replace.asset_id
            working.media_pool[working.media_pool.index(replace)] = host
        else:
            working.media_pool.append(host)
        working.studio_state.setdefault(nests.KEY, {})[sid] = record
        made[key] = host
    return made[choice.key]


def command(project, choice, *, current_path=None, target='', expected=(), copied=None, render=None):
    """Create a normal media command. Never write the donor or implicitly replace by name/ID."""
    from ..timeline.studio_media_commands import media_graph_command, media_pool_import_command
    from .nested_sequence_ui import invalidate_relinked_pictures
    from ..timeline.studio_media_pool import asset_by_id
    if project.studio_state.get('nestedEditor'):
        raise ValueError('请在主序列引用其他工程，避免把外部修改写入子序列')
    if current_path and (Path(current_path) in {Path(choice.shelf.path), *(Path(n) for n in choice.parents)}
                         or Path(current_path).is_file() and Path(current_path).samefile(choice.shelf.path)):
        raise ValueError('不能引用自身或造成工程循环引用')
    if target and impact(project, target) != expected:
        raise ValueError('引用范围已变化，请重新预览')
    if target:
        old = asset_by_id(project, target)
        ref = origin(old)
        if (ref.get('project_id'), ref.get('source_id'), ref.get('kind')) != (
                choice.shelf.project_id, choice.key, choice.kind):
            raise ValueError('该工程或素材并非原引用，请作为新素材加入')
        if choice.kind == 'sequence':
            if ref.get('imported') != old.fingerprint:
                raise ValueError('本工程已编辑此序列，请保留本地修改并另加新引用')
            _check_uses(project, old, choice.sequences[choice.key]['duration_ms'])
        else:
            new = choice.media[choice.key]
            _check_uses(project, old, new.duration_ms, new)
    if choice.kind == 'copy' and (not copied or Path(copied.canonical_source) != Path(choice.destination)):
        raise ValueError('请先确认并校验独立副本')
    def validate():
        _require_same(choice.shelf.path, choice.shelf.revision)
        for asset in choice.media.values():
            require_current(asset)
        if copied:
            require_current(copied)
    validate()
    if not target and choice.kind == 'sequence':
        for existing in project.media_pool:
            ref = origin(existing)
            if (ref.get('kind'), ref.get('project'), ref.get('source_id')) != (
                    'sequence', choice.shelf.path, choice.key):
                continue
            if ref.get('revision') == choice.shelf.revision and ref.get('imported') == existing.fingerprint:
                return None, existing.asset_id
            raise ValueError('媒体池已有此序列的其他版本，请在原条目上预览更新或先独立本地实例')
    adopted = []

    def mutate(working):
        previous = asset_by_id(working, target) if target else None
        if choice.kind == 'sequence':
            item = _sequence(working, choice, previous, render or nests._default_render)
        else:
            fresh = copy.deepcopy(copied if choice.kind == 'copy' else choice.media[choice.key])
            if choice.kind == 'copy':
                fresh.video_metadata.pop(KEY, None)
            item = _material(working, fresh, previous)
        adopted.append(item.asset_id)
        if previous:
            invalidate_relinked_pictures(working, {target})
    if not target and choice.kind != 'sequence':
        step = media_pool_import_command(project, mutate)
    else:
        step = media_graph_command(project, '更新跨工程引用' if target else '引用其他工程序列', mutate)
    validate()
    return step, adopted[0]
