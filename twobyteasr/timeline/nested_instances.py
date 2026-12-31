"""Operations on a single v1 host. Each produces an existing Studio undo command."""
from __future__ import annotations

import copy
import uuid

from . import nested_graph, nested_sequences as nests
from .studio_media_commands import media_graph_command
from .studio_media_pool import (asset_by_id, create_video_track, linked_sound_locked, primary_video_track_id,
                                prune_emptied_tracks, track_by_id)


def _new(prefix):
    return prefix + '-' + uuid.uuid4().hex[:12]


def host(project, track_id, clip_id):
    lane = track_by_id(project, track_id)
    clip = next((c for c in lane.clips if c.id == clip_id), None)
    sid = nests.host_id(project, clip)
    if not sid or not nests.record_of(project, sid):
        raise ValueError('所选嵌套已经不在这个位置')
    if asset_by_id(project, clip.asset_id).video_metadata.get(nests.CLIP_KEY) != sid:
        raise ValueError('嵌套素材和片段不一致，请恢复工程后再试')
    return lane, clip, sid


def _editable(project, lane, clip):
    if lane.locked or linked_sound_locked(project, lane.id, clip.id):
        raise ValueError('轨道已锁定，请先解锁')
    if not project.studio_state.get('nestedEditor') and lane.id == primary_video_track_id(project):
        raise ValueError('主录像轨决定字幕时间，不能在该轨替换嵌套')


def impact(project, sid, changed=()):
    affected = {sid, *changed}
    ids = affected | nested_graph.parents(project, affected)
    pictures = nests.picture_ids(project)
    hosts = [(t, c) for t in project.video_tracks for c in t.clips if nests.host_id(project, c, pictures) in ids]
    return hosts, ids - affected


def reuse(project, sid, at):
    """An additional view, at full length. The source monitor can place a shorter range."""
    from .source_selection import SourceInsertCommand, SourceSelection, resolve_insert_targets
    asset = next((a for a in project.media_pool if a.video_metadata.get(nests.CLIP_KEY) == sid), None)
    if not asset:
        raise ValueError('嵌套素材已移除')
    selection = SourceSelection(asset.asset_id, 0, asset.duration_ms, 'video')
    step = SourceInsertCommand(project, selection, at, *resolve_insert_targets(project, selection, at))
    step.setText('在播放头复用嵌套')
    tid = step.placement['video_track_id']
    lane = next(t for t in step.after[0] if t.id == tid)
    clip = next(c for c in lane.clips if c.timeline_in_ms == step.placement['start_ms'] and c.asset_id == asset.asset_id)
    return step, (tid, clip.id)


def unique(project, track_id, clip_id):
    """Clone sequence definitions recursively, keeping only the footage and cached pictures shared."""
    def mutate(working):
        lane, clip, sid = host(working, track_id, clip_id)
        _editable(working, lane, clip)
        nested_graph.check(working, sid)
        copies = {}

        def clone(key):
            if key in copies:
                return copies[key]
            source = nests.record_of(working, key)
            if source is None:
                raise ValueError('子序列不存在，未建立副本')
            record = copy.deepcopy(source)
            record.update(id=_new('nest'), name=str(source['name'])[:52] + ' · 独立')
            for row in record['video_tracks']:
                for child in row['clips']:
                    asset = asset_by_id(working, child['asset_id'])
                    inner = asset.video_metadata.get(nests.CLIP_KEY)
                    if inner:
                        new_id, child['asset_id'] = clone(inner)
                        child.setdefault('effects', {})[nests.CLIP_KEY] = {'id': new_id}
            new = nests._asset(record)
            working.media_pool.append(new)
            working.studio_state[nests.KEY][record['id']] = record
            copies[key] = (record['id'], new.asset_id)
            return copies[key]

        new_id, clip.asset_id = clone(sid)
        clip.effects[nests.CLIP_KEY] = {'id': new_id}
    return media_graph_command(project, '仅此实例独立', mutate), (track_id, clip_id)


def caption_lock_reason(project, clip_ids, cue_ids=(), *, page=None):
    """Removing a parent detaches its captions, including ones outside the selection."""
    from .caption_locks import _locks, locked_ids
    if not any(_locks(project, page)):
        return ''
    from ..caption_style.caption_parents import _receipts
    from . import parenting
    affected = {str(k).removesuffix('#tr') for k in cue_ids}
    receipts = _receipts(project)
    may_have = getattr(receipts, 'may_have_parents', None)
    if clip_ids and (may_have is None or may_have()):
        for key, row in receipts.items():
            ref = parenting.ref_of((row or {}).get(parenting.KEY))
            if ref and ref['clip_id'] in clip_ids:
                affected.add(str(key).removesuffix('#tr'))
    if affected and locked_ids(project, page, ids=affected):
        return '字幕已锁定，请先解锁对应字幕再调整父级'
    return ''


def _plain(project, lane, clip):
    from ..projects.studio_project import VideoTransform, normalize_clip_effects
    _editable(project, lane, clip)
    if clip.playback_rate != 1 or clip.timeline_out_ms - clip.timeline_in_ms != clip.source_out_ms - clip.source_in_ms:
        raise ValueError('外层已变速，无法无损展开。请先恢复外层为 1 倍速。')
    fx = {k: v for k, v in (clip.effects or {}).items() if k != nests.CLIP_KEY}
    if clip.transform != VideoTransform() or normalize_clip_effects(fx) != normalize_clip_effects({}):
        raise ValueError('外层有变换、特效或父级，不能无损展开')
    if any(nests._touches(t, {clip.id}) for t in project.studio_state.get(nests.TRANSITIONS, ())):
        raise ValueError('外层有转场，请先处理转场再展开')
    if not clip.enabled or not lane.enabled or lane.soloed:
        raise ValueError('请先启用画面并退出独显，再展开')
    from .parenting import KEY, ref_of
    if any((ref_of((c.effects or {}).get(KEY)) or {}).get('clip_id') == clip.id for t in project.video_tracks for c in t.clips):
        raise ValueError('有画面跟随这个嵌套，请先解除父级再展开')


def expand(project, track_id, clip_id):
    """Replace this instance by its visible layers. Leave the parent's existing sound in place."""
    from . import clip_matte, parenting, studio_transitions
    from .studio_clip_edit import _trim
    reason = caption_lock_reason(project, {clip_id})
    if reason:
        raise ValueError(reason)
    selected = []

    def mutate(working):
        lane, clip, sid = host(working, track_id, clip_id)
        _plain(working, lane, clip)
        nested_graph.check(working, sid)
        record = nests.record_of(working, sid)
        start, end = clip.source_in_ms, clip.source_out_ms
        if not 0 <= start < end <= record['duration_ms']:
            raise ValueError('父片超出子序列范围，不能展开')
        offset = clip.timeline_in_ms - start
        cropped = start != 0 or end != record['duration_ms']
        transitions = record.get(nests.TRANSITIONS) or []
        if cropped and transitions:
            raise ValueError('裁剪实例含子转场，无法完整展开。请恢复完整入出点。')
        inner = nests.tracks_from(copy.deepcopy(record['video_tracks']))
        index = working.video_tracks.index(lane)
        lane.clips.remove(clip)
        renamed, tracks, clones = {}, {}, []
        for child in inner:
            if child.locked or child.soloed:
                raise ValueError('子轨道已锁定或独显，未展开')
            placed = []
            for source in child.clips:
                a, b = max(start, source.timeline_in_ms), min(end, source.timeline_out_ms)
                if b <= a:
                    continue
                asset = asset_by_id(working, source.asset_id)
                if asset.offline:
                    raise ValueError('嵌套内有脱机素材，未展开')
                if source.effects.get('fxLayer') or source.effects.get('blendMode', 'normal') != 'normal':
                    raise ValueError('内部调节层或混合模式依赖合成范围，无法无损展开')
                if cropped and (clip_matte.any_in(source.effects) or source.effects.get(parenting.KEY)):
                    raise ValueError('带父级或遮罩的裁剪实例无法无损展开')
                if (a, b) != (source.timeline_in_ms, source.timeline_out_ms):
                    _trim(source, a, b, asset)
                source.timeline_in_ms += offset
                source.timeline_out_ms += offset
                source.audio_enabled = False
                renamed[source.id] = _new('clip')
                source.id = renamed[source.id]
                placed.append(source)
                clones.append(source)
            if not placed:
                continue
            new = create_video_track(working, child.name, enabled=child.enabled, muted=child.muted, synchronize=False)
            new.clips = placed
            index += 1
            working.video_tracks.insert(index, working.video_tracks.pop())
            tracks[child.id] = new.id
            selected.extend((new.id, c.id) for c in placed)
        if not selected:
            raise ValueError('当前裁剪范围内没有可展开的画面')
        for child in clones:
            if child.effects.get(parenting.KEY):
                mapping = parenting.remap({parenting.KEY: child.effects[parenting.KEY]}, renamed)
                if not mapping:
                    raise ValueError('内部父级缺失，无法展开')
                child.effects.update(mapping)
        clip_matte.after_copy(clones)
        for turn in transitions:
            if turn.get('media') != 'video':
                raise ValueError('画面嵌套不能展开声音转场')
            left = renamed[turn['left_clip_id']] if turn.get('left_clip_id') else ''
            right = renamed[turn['right_clip_id']] if turn.get('right_clip_id') else ''
            new = studio_transitions.set_transition(working, 'video', tracks[turn['track_id']], left, right,
                                                    turn['edge'], turn['duration_ms'], turn.get('look'))
            if new['duration_ms'] != turn['duration_ms']:
                raise ValueError('转场长度会改变，未展开')
        prune_emptied_tracks(working, {track_id})

    return media_graph_command(project, '展开此嵌套实例', mutate), selected


def boundary_reason(project, found):
    """Keep transitions that can be moved intact. Never silently cut off one endpoint or a soundtrack."""
    from .studio_media_pool import linked_audio_clip
    chosen = {clip.id for _, _, clip in found}
    reason = caption_lock_reason(project, chosen)
    if reason:
        return reason
    sounds = set()
    for _, lane, clip in found:
        linked = linked_audio_clip(project, lane.id, clip.id)
        if linked:
            sounds.add(linked.id)
    for item in project.studio_state.get(nests.TRANSITIONS) or ():
        if not isinstance(item, dict):
            continue
        ends = {item.get('left_clip_id'), item.get('right_clip_id')} - {None, ''}
        if ends & chosen and not ends <= chosen:
            return '转场跨过所选范围，请一起选择两端或先移除转场'
        if ends & sounds and item.get('media') != 'audio':
            return '关联声音带有未知转场，请先在父序列处理音频转场' 
    return ''


def validate_write(project, working, edited, updated, inside):
    sid = updated['id']
    editor = edited.studio_state.get('nestedEditor') or {}
    opened = editor.get('opened') or {}
    lengths = {key: rec['duration_ms'] for key, rec in inside.items()}
    lengths[sid] = updated['duration_ms']
    keys = set(lengths)
    for key in keys:
        if key in opened and opened[key] != nests._digest_of(nests.record_of(project, key)):
            raise ValueError('打开后原序列已变化，请保留副本并重新打开')
    if edited.cues or any(lane.clips for lane in edited.audio_tracks):
        raise ValueError('嵌套只保存画面。请将字幕和音频放在父序列，未丢弃子窗口修改。')
    if any(t.get('media') != 'video' for t in updated[nests.TRANSITIONS]):
        raise ValueError('嵌套只保存视频转场，声音转场请留在父序列')
    nested_graph.check(working, sid, overrides={sid: updated}, forbidden=editor.get('ancestors', ()))
    parents = nested_graph.parents(project, keys)
    for key in keys | parents:
        for lane, clip in nests.host_clips(project, key):
            _editable(project, lane, clip)
            if key not in lengths or clip.source_out_ms <= lengths[key]:
                continue
            if clip.source_in_ms >= lengths[key]:
                raise ValueError('缩短后会越过已有实例的入点，请先调整父片裁剪范围')
            if any(nests._touches(t, {clip.id}) for t in project.studio_state.get(nests.TRANSITIONS, ())):
                raise ValueError('缩短会改动父序列转场，请先处理转场')
            if round((lengths[key] - clip.source_in_ms) / clip.playback_rate) < 1:
                raise ValueError('缩短后父片的变速范围不足一毫秒')
    # The surrounding window that opened this editor will write its own live
    # tracks back. Other saved parents must still have valid source windows.
    active = (project.studio_state.get('nestedEditor') or {}).get('sequence_id')
    pictures = nests.picture_ids(working)
    for parent in parents - {active}:
        record = nests.record_of(project, parent)
        for row in record['video_tracks']:
            for clip in row.get('clips', ()):
                child = nests.nest_id(clip.get('effects')) or pictures.get(clip.get('asset_id'))
                if child in (keys | parents) and row.get('locked'):
                    raise ValueError('另一个父序列的轨道已锁定')
                if child in lengths and clip['source_out_ms'] > lengths[child]:
                    raise ValueError('另一个父序列引用了将被删掉的范围，请先独立此实例')
    pool = {a.asset_id: a for a in working.media_pool}
    edited_sources = {a.asset_id: a.canonical_source for a in edited.media_pool}
    for row in updated['video_tracks']:
        for clip in row['clips']:
            asset = pool.get(clip['asset_id'])
            if asset is None:
                raise ValueError('子序列依赖已移除')
            ref = asset.video_metadata.get(nests.CLIP_KEY)
            if not ref and asset.canonical_source != edited_sources.get(asset.asset_id):
                raise ValueError('子窗口与父序列的来源不一致，请先在父序列重新链接')
            if (marked := nests.nest_id(clip.get('effects'))) and marked != ref:
                raise ValueError('子序列片段缺少正确的序列标记')
    return parents - {active}, lengths


def refresh_parents(working, parents):
    """Invalidate only saved ancestors. The existing missing-picture queue redraws them inside-out."""
    if not parents:
        return
    from ..exports import nested_render
    pending = set(parents)
    graph = nested_graph.edges(working)
    while pending:
        ready = {sid for sid in pending if not (graph[sid] & pending)}
        if not ready:
            raise ValueError('父序列存在循环引用')
        for sid in ready:
            record = nests.record_of(working, sid)
            render = nested_render.nest_graph(working, record)
            path = nested_render.picture_path(render)
            record['render'] = dict(path=str(path), digest=path.stem, width=render['width'],
                                    height=render['height'], fps=float(render['fps']))
            for asset in working.media_pool:
                if asset.video_metadata.get(nests.CLIP_KEY) == sid:
                    asset.canonical_source, asset.fingerprint = str(path), path.stem
                    asset.offline, asset.relink_state = True, 'offline'
        pending.difference_update(ready)
