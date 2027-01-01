"""Saved clip transitions, sampled in project time without shifting the edit."""
from __future__ import annotations
import copy
import math
import random
import uuid
import zlib
from dataclasses import asdict, is_dataclass
from types import SimpleNamespace

KEY = 'clip_transitions'
DEFAULT_LOOK_KEY = 'default_video_transition_look'
# Video seam looks (2026-10-17): generic editing techniques implemented here.
# ``cross_dissolve`` is the original look and is saved as *no* ``look`` field,
# so older projects and older builds stay byte-for-byte compatible. A record
# keeps ``type: cross_dissolve``; older builds render any look as a dissolve
# and keep the unknown ``look`` field when they re-align the edit.
VIDEO_LOOKS = ('cross_dissolve', 'push', 'whip', 'zoom_blur', 'flash', 'glitch', 'stretch')
LOOK_DIRECTIONS = {'push': ('left', 'right', 'up', 'down'), 'whip': ('left', 'right', 'up', 'down'),
                   'flash': ('white', 'black'), 'stretch': ('horizontal', 'vertical')}
_KEEP = object()


def normalize_look(value):
    """Canonical ``{id, direction?, intensity}``, or None for the plain dissolve.

    Unknown ids (a newer build's look) also read as None: they are played as
    a dissolve but never rewritten unless the user picks another look.
    """
    if isinstance(value, str):
        value = dict(id=value)
    if not isinstance(value, dict):
        return None
    look_id = str(value.get('id') or '')
    if look_id not in VIDEO_LOOKS or look_id == 'cross_dissolve':
        return None
    try:
        intensity = float(value.get('intensity', 1.))
    except (TypeError, ValueError):
        intensity = 1.
    if not math.isfinite(intensity):
        intensity = 1.
    result = dict(id=look_id, intensity=round(max(.5, min(1.5, intensity)), 3))
    choices = LOOK_DIRECTIONS.get(look_id, ())
    if choices:
        direction = str(value.get('direction') or '')
        result['direction'] = direction if direction in choices else choices[0]
    return result


def default_look(project):
    state = project.get('studio_state', {}) if isinstance(project, dict) else project.studio_state
    return normalize_look((state or {}).get(DEFAULT_LOOK_KEY))


def _data(value):
    return asdict(value) if is_dataclass(value) else dict(value)


_NAMES = ('left_clip_id', 'right_clip_id', 'left_linked_video_clip_id', 'right_linked_video_clip_id')


def _graph(project, also=(), lineage=None):
    """What the transitions are worked out from. Of a project only the clips they name, or that ``also`` does, and with
    a ``lineage`` those cut from one of these: writing all 5,000 clips out took longer than the edit it was for."""
    if isinstance(project, dict):
        return project
    named = {item.get(name) for item in transition_records(project) for name in _NAMES} | set(also)
    def lane(track):
        clips = track['clips'] if isinstance(track, dict) else track.clips
        kept = []
        for clip in clips:
            key, owner = ((clip.get('id'), clip.get('linked_video_clip_id')) if isinstance(clip, dict)
                          else (clip.id, getattr(clip, 'linked_video_clip_id', '')))
            if key in named or lineage and not named.isdisjoint(lineage.get(owner or key, ())):
                kept.append(_data(clip))
        fields = track if isinstance(track, dict) else vars(track)
        return dict(fields, clips=kept)
    return dict(video_tracks=[lane(t) for t in project.video_tracks],
                audio_tracks=[lane(t) for t in project.audio_tracks],
                media_pool=[_data(a) for a in project.media_pool],
                clip_transitions=copy.deepcopy(project.studio_state.get(KEY, [])))


def transition_records(project, media=None):
    records = (project.get(KEY,project.get('transitions',[])) if isinstance(project,dict)
               else project.studio_state.get(KEY,[]))
    return [dict(t) for t in records if isinstance(t, dict) and (media is None or t.get('media') == media)]


def _constraint(graph, item, *, bounds=None):
    media = item['media']
    tracks = graph.get(media + '_tracks', [])
    track = next((t for t in tracks if t['id'] == item['track_id']), None)
    if track is None:
        raise ValueError('转场关联片段已不存在')
    clips = {c['id']: c for c in track['clips']}
    left = clips.get(item.get('left_clip_id', ''))
    right = clips.get(item.get('right_clip_id', ''))
    edge = item.get('edge', 'seam')
    requested = max(1, int(item.get('duration_ms', 500)))
    if edge == 'seam':
        if left is None or right is None or left['timeline_out_ms'] != right['timeline_in_ms']:
            raise ValueError('请选择同轨相邻片段的接缝')
        assets = {a['asset_id']: a for a in graph['media_pool']}
        from .studio_clip_edit import media_edit_limit
        source = assets[left['asset_id']]
        # What is left of the outgoing source after the cut, as far as its edge could be dragged out: a
        # picture is held (a GIF repeats) for as long as its clip is.
        limit = media_edit_limit(SimpleNamespace(canonical_source=source.get('canonical_source') or '', duration_ms=source['duration_ms']))
        lrate = (left['source_out_ms']-left['source_in_ms']) / max(1, left['timeline_out_ms']-left['timeline_in_ms'])
        rrate = (right['source_out_ms']-right['source_in_ms']) / max(1, right['timeline_out_ms']-right['timeline_in_ms'])
        lhandle = max(0, limit-left['source_out_ms']) / max(.01, lrate)
        rhandle = right['source_in_ms'] / max(.01, rrate)
        duration = min(requested, left['timeline_out_ms']-left['timeline_in_ms'],
                       right['timeline_out_ms']-right['timeline_in_ms'])
        if duration < 2:
            raise ValueError('接缝两边的片段至少需要 2 毫秒')
        # Preserve the original clamp where there are usable handles. Without
        # handles keep the edit intact and derive padding at render time only.
        available = min(int(lhandle) * 2, int(rhandle) * 2)
        if available >= 2:
            duration = min(duration, available)
        elif bounds is not None:
            bounds['limit'] = limit
        seam = left['timeline_out_ms']
        start = seam-duration//2
        end = start+duration
    else:
        clip = right if edge == 'in' else left
        if clip is None or edge not in ('in', 'out'):
            raise ValueError('请选择片段首端或尾端')
        duration = min(requested, clip['timeline_out_ms']-clip['timeline_in_ms'])
        if duration <= 0:
            raise ValueError('片段时长为空')
        start = clip['timeline_in_ms'] if edge == 'in' else clip['timeline_out_ms']-duration
        end = start+duration
        item = dict(item, source_ms=[clip['source_in_ms'], clip['source_out_ms']])      # for _faded
    linkage={}
    if media=='audio':
        linkage=dict(left_linked_video_clip_id=(left or {}).get('linked_video_clip_id',''),
                     right_linked_video_clip_id=(right or {}).get('linked_video_clip_id',''))
    return dict(item, **linkage, duration_ms=duration, start_ms=start, end_ms=end,
                type='cross_dissolve' if media == 'video' else 'equal_power')


def _faded(item, clips, key):
    """The clip whose end a fade is on after an edit, None when it is gone. ``clips``: the one it names and all that was
    ever razored off it. Only what shows part of what the clip showed before this edit was cut from it now; a piece
    from an earlier razor has ends of its own. Older builds saved no ``source_ms``: there the clip keeps the fade while
    its end is where it was."""
    last, named = item['edge'] == 'out', item.get(key, '')
    if shown := item.get('source_ms'):
        clips = [c for c in clips if c['id'] == named or shown[0] <= c['source_in_ms'] and c['source_out_ms'] <= shown[1]]
        end = 'source_out_ms' if last else 'source_in_ms'
    else:
        end = 'timeline_out_ms' if last else 'timeline_in_ms'
        clips = [c for c in clips if c['id'] == named and c[end] == item.get('end_ms' if last else 'start_ms')] or clips
    return max(clips, key=lambda c: (c[end] if last else -c[end], c['id'] == named, c['id']), default=None)


def reconcile_transitions(project):
    if project.studio_state.get(KEY, []) == []:
        return []
    from .studio_edit_sequence import sequence_of
    lineage = sequence_of(project).segment_lineage
    records = reconciled(_graph(project, lineage=lineage), lineage)
    if records or KEY in project.studio_state:
        project.studio_state[KEY] = records
    return records


def reconciled(graph, lineage):
    """The transitions of ``graph`` where its clips are now. Clips that none of them names, nor descends from one it
    names, change nothing here and may be left out."""
    records = []
    seen = set()
    for original in transition_records(graph):
        item=dict(original)
        # A razor preserves the parent ID on one child and records the other
        # child's ancestry. Keep terminal fades on the correct surviving end
        # and seam references on the adjacent descendants. Cross-track moves
        # similarly relocate the transition when both endpoint IDs move.
        tracks=graph.get(item.get('media','')+'_tracks',[])
        matches=[]
        for track in tracks:
            clips=track['clips']
            def descendants(key):
                identity=item.get(key,'')
                ancestor=item.get(key.replace('_clip_id','_linked_video_clip_id')) or identity     # '' for a sound on its own
                return [c for c in clips if c['id']==identity or ancestor in lineage.get(c.get('linked_video_clip_id') or c['id'],[])]
            left=descendants('left_clip_id');right=descendants('right_clip_id')
            if item.get('edge')=='seam':
                matches.extend(dict(item,track_id=track['id'],left_clip_id=l['id'],right_clip_id=r['id'])
                    for l in left for r in right if l['timeline_out_ms']==r['timeline_in_ms'] and l['id']!=r['id'])
            elif item.get('edge') in ('in','out'):
                end='left_clip_id' if item['edge']=='out' else 'right_clip_id'
                if clip:=_faded(item,left if item['edge']=='out' else right,end):
                    matches.append({**item,'track_id':track['id'],end:clip['id']})
        # Do not choose an unrelated remote seam when descendants are ambiguous.
        matches.sort(key=lambda t:(t['track_id']!=item.get('track_id'),t.get('left_clip_id')!=item.get('left_clip_id'),t.get('right_clip_id')!=item.get('right_clip_id')))
        if not matches:continue
        try:
            result = _constraint(graph, matches[0])
        except (ValueError, KeyError, TypeError):
            continue
        key = (result['media'], result['track_id'], result.get('left_clip_id'), result.get('right_clip_id'), result['edge'])
        if key not in seen:
            records.append(result)
            seen.add(key)
    return records


def rename_sound(project, old_id, new_id):
    """A sound that got a new ID and no longer belongs to a picture (分离音频) keeps its fades and crossings."""
    records = project.studio_state.get(KEY)
    if not isinstance(records, list):
        return
    changed = []
    for item in records:
        if isinstance(item, dict) and item.get('media') == 'audio':
            for side in ('left', 'right'):
                if item.get(side+'_clip_id') == old_id:
                    item = {**item, side+'_clip_id': new_id, side+'_linked_video_clip_id': ''}
        changed.append(item)
    project.studio_state[KEY] = changed


def part_sounds(project, lane_id, new_lane_id, clip_ids):
    """These sounds moved from one lane to another without moving in time: their fades go along. A crossing with a
    sound that stayed cannot reach across lanes, so each side keeps its half of it as a fade."""
    records = project.studio_state.get(KEY)
    if not isinstance(records, list):
        return
    changed, graph = [], _graph(project)
    for item in records:
        sides = [side for side in ('left', 'right') if isinstance(item, dict) and item.get(side+'_clip_id')]
        moved = [side for side in sides if item[side+'_clip_id'] in clip_ids]
        if not moved or item.get('media') != 'audio' or item.get('track_id') != lane_id:
            changed.append(item)
        elif moved == sides:
            changed.append({**item, 'track_id': new_lane_id})
        else:
            for side, other, edge in (('left', 'right', 'out'), ('right', 'left', 'in')):
                changed.append(_constraint(graph, {**item, 'id': 'transition-'+uuid.uuid4().hex[:12], 'edge': edge,
                    'track_id': new_lane_id if side in moved else lane_id, other+'_clip_id': '',
                    'duration_ms': max(1, int(item.get('duration_ms', 500))//2)}))
    project.studio_state[KEY] = changed


def set_transition(project, media, track_id, left_clip_id='', right_clip_id='', edge='seam', duration_ms=500,
                   look=_KEEP, *, notices=None):
    """Create or update one transition. ``look`` applies to video transitions;
    omitted, an existing seam keeps its look (also an unknown newer one)."""
    if media not in ('video', 'audio'):
        raise ValueError('转场仅适用于视频或音频')
    graph = _graph(project, (left_clip_id, right_clip_id))
    track = next((t for t in graph[media+'_tracks'] if t['id'] == track_id), None)
    if track is None or track.get('locked'):
        raise ValueError('目标轨道已锁定或不存在')
    key = (media, track_id, left_clip_id, right_clip_id, edge)
    records = transition_records(graph)
    existing = next((t for t in records if (t['media'],t['track_id'],t.get('left_clip_id',''),t.get('right_clip_id',''),t['edge']) == key), None)
    item = dict(id=existing['id'] if existing else 'transition-'+uuid.uuid4().hex[:12], media=media,
                track_id=track_id, left_clip_id=left_clip_id, right_clip_id=right_clip_id,
                edge=edge, duration_ms=duration_ms)
    if media == 'video':
        chosen = (existing or {}).get('look') if look is _KEEP else normalize_look(look)
        if chosen is not None:
            item['look'] = copy.deepcopy(chosen)
    bounds = {}
    item = _constraint(graph, item, bounds=bounds)
    if notices is not None and bounds:
        notices.append('已应用转场，素材余量不足处保持首尾帧' if media == 'video'
                       else '已应用转场，音频余量不足，接缝两侧分别淡出、淡入')
    elif notices is not None and item['duration_ms'] < duration_ms:
        notices.append('已应用转场，时长已缩短至可用范围')
    records = [t for t in records if t.get('id') != item['id']]
    records.append(item)
    project.studio_state[KEY] = records
    return item


def longest(project, item):
    """The longest this transition can be where it is, ms: what its clips and their material allow."""
    return _constraint(_graph(project, map(item.get, _NAMES)), dict(item, duration_ms=10_000))['duration_ms']


def transition_windows(project, media):
    """Clip-ID windows and envelopes consumed by both preview and export."""
    if not transition_records(project,media):return {}
    graph = _graph(project)
    clips = {(t['id'],c['id']): c for t in graph.get(media+'_tracks',[]) for c in t['clips']}
    counts={}
    for tid,cid in clips:counts[cid]=counts.get(cid,0)+1
    result = {}
    for raw in transition_records(graph, media):
        try:
            bounds = {}
            item = _constraint(graph, raw, bounds=bounds)
        except (ValueError, KeyError, TypeError):
            continue
        for role, key in (('out','left_clip_id'), ('in','right_clip_id')):
            clip = clips.get((item['track_id'],item.get(key,'')))
            if clip is None:
                continue
            identity=(item['track_id'],clip['id'])
            window = result.setdefault(identity, dict(clip, track_id=item['track_id'], envelopes=[]))
            if counts[clip['id']]==1:result[clip['id']]=window
            if bounds and media == 'audio':
                # A silence crossing instead of reading beyond EOF or
                # repeating a block of speech. Both halves belong to one seam.
                window['envelopes'].append(dict(
                    start_ms=item['start_ms'] if role == 'out' else clip['timeline_in_ms'],
                    end_ms=item['end_ms'] if role == 'in' else clip['timeline_out_ms'],
                    role=role, curve='equal_power', transition_id=item['id']))
                continue
            if item['edge'] == 'seam':
                start = min(window['timeline_in_ms'], item['start_ms'])
                end = max(window['timeline_out_ms'], item['end_ms'])
                rate = (clip['source_out_ms']-clip['source_in_ms'])/max(1,clip['timeline_out_ms']-clip['timeline_in_ms'])
                if role == 'in':
                    # Keep the virtual origin so frame zero coincides with
                    # the cut. The mapper clamps only the actual samples.
                    window.update(timeline_in_ms=start,
                                  source_in_ms=clip['source_in_ms']+round((start-clip['timeline_in_ms'])*rate))
                else:
                    stop = clip['source_out_ms']+round((end-clip['timeline_out_ms'])*rate)
                    if bounds and stop > bounds['limit']:
                        stop = bounds['limit']
                        window['hold_tail'] = True
                    window.update(timeline_out_ms=end, source_out_ms=stop)
            look = normalize_look(item.get('look')) if media == 'video' else None
            if look:
                # Both sides move under a look; transition_effect samples them.
                window['envelopes'].append(dict(start_ms=item['start_ms'], end_ms=item['end_ms'], role=role,
                    curve='look', look=look, transition_id=item['id']))
                continue
            # SourceOver implements an opaque video dissolve by retaining the
            # outgoing frame and fading the incoming frame above it. Audio has
            # two complementary, equal-power sampling envelopes.
            curve = 'equal_power' if media == 'audio' else 'linear'
            window['envelopes'].append(dict(start_ms=item['start_ms'],end_ms=item['end_ms'],
                role='hold' if media=='video' and role=='out' and item['edge']=='seam' else role,
                curve=curve,transition_id=item['id']))
    return result


IDENTITY_FX = dict(opacity=1., dx=0., dy=0., sx=1., sy=1., blur_x=0., blur_y=0., zoom_blur=0.,
                   rgb_split=0., glitch=0., seed=0, tint='', tint_alpha=0.)
_DIRECTIONS = {'left': (-1., 0.), 'right': (1., 0.), 'up': (0., -1.), 'down': (0., 1.)}
_MIX = .06  # zoom/stretch: brief overlap around the cut hides the swap


def _clamp01(value):
    return max(0., min(1., value))


def _smoothstep(low, high, value):
    t = _clamp01((value-low)/(high-low))
    return t*t*(3-2*t)


def _ease_in_out(u, power):
    return 2**(power-1)*u**power if u < .5 else 1-(-2*u+2)**power/2


def _ease_speed(u, power):
    """Derivative of ``_ease_in_out``, normalised to 1 at the midpoint."""
    return (2*min(u, 1-u))**(power-1)


def _slide(look, role, u, power, smear):
    vx, vy = _DIRECTIONS.get(look.get('direction'), _DIRECTIONS['left'])
    progress = _ease_in_out(u, power)
    shift = progress if role == 'out' else progress-1.
    blur = smear*look['intensity']*_ease_speed(u, power)
    return dict(dx=vx*shift, dy=vy*shift, blur_x=abs(vx)*blur, blur_y=abs(vy)*blur)


def _grow(look, role, u):
    """Shared cut-point timing for zoom and stretch: the outgoing clip
    accelerates into the cut, the incoming clip decelerates out of it."""
    if role == 'out':
        t = _clamp01(u/.5)
        return t**3, t*t, (1. if u < .5+_MIX else 0.)
    t = _clamp01((u-.5)/.5)
    return (1-t)**3, (1-t)**2, _smoothstep(.5-_MIX, .5+_MIX, u)


def _look_sample(look, role, u, transition_id, timeline_ms):
    kind = look['id']
    k = look['intensity']
    if kind == 'push':
        return _slide(look, role, u, 3, .16)
    if kind == 'whip':
        return _slide(look, role, u, 5, .4)
    if kind == 'zoom_blur':
        amount, speed, opacity = _grow(look, role, u)
        scale = 1+.45*k*amount
        return dict(sx=scale, sy=scale, zoom_blur=.3*k*speed, opacity=opacity)
    if kind == 'stretch':
        amount, speed, opacity = _grow(look, role, u)
        along = 1+2.2*k*amount
        horizontal = look.get('direction') != 'vertical'
        return dict(sx=along if horizontal else 1., sy=1. if horizontal else along,
                    blur_x=.12*k*speed if horizontal else 0., blur_y=0. if horizontal else .12*k*speed,
                    opacity=opacity)
    shown = 1. if (u < .5) == (role == 'out') else 0.
    if kind == 'flash':
        t = _clamp01(u/.5) if role == 'out' else 1-_clamp01((u-.5)/.5)
        return dict(opacity=shown, tint='#000000' if look.get('direction') == 'black' else '#ffffff',
                    tint_alpha=min(1., t*t*(.75+.5*k)))
    if kind == 'glitch':
        strength = (1-abs(2*u-1))**.6
        # Seeded by project time, so preview and export draw the same slices.
        seed = zlib.crc32(f'{transition_id}:{int(float(timeline_ms)//40)}'.encode())
        jitter = (random.Random(seed).random()-.5)*.03*k*strength
        return dict(opacity=shown, dx=jitter, rgb_split=.018*k*strength, glitch=k*strength, seed=seed)
    return {}


def _compose(fx, part):
    fx['opacity'] *= part.get('opacity', 1.)
    for key in ('dx', 'dy', 'blur_x', 'blur_y'):
        fx[key] += part.get(key, 0.)
    for key in ('sx', 'sy'):
        fx[key] *= part.get(key, 1.)
    for key in ('zoom_blur', 'rgb_split', 'glitch'):
        fx[key] = max(fx[key], part.get(key, 0.))
    if part.get('glitch', 0.) > 0:
        fx['seed'] = part['seed']
    if part.get('tint_alpha', 0.) > fx['tint_alpha']:
        fx['tint'], fx['tint_alpha'] = part['tint'], part['tint_alpha']


def transition_effect(envelopes, timeline_ms):
    """Per-layer transition state at one project time: ``IDENTITY_FX`` keys.

    Positions are fractions of the output frame; scale is about the layer
    centre. Every look is the identity at its outgoing start and incoming end,
    so nothing changes outside the transition window.
    """
    fx = dict(IDENTITY_FX)
    for item in envelopes:
        if item['role'] == 'hold':
            continue
        u = max(0., min(1., (float(timeline_ms)-item['start_ms'])/max(1,item['end_ms']-item['start_ms'])))
        if item['curve'] == 'look':
            _compose(fx, _look_sample(item['look'], item['role'], u, item.get('transition_id', ''), timeline_ms))
            continue
        if item['curve'] == 'equal_power':
            value = math.sin(u*math.pi/2) if item['role']=='in' else math.cos(u*math.pi/2)
        else:
            value = u if item['role']=='in' else 1-u
        fx['opacity'] *= value
    return fx


def transition_fx_active(fx):
    """True when a layer needs more than its opacity to draw this frame."""
    return bool(fx) and any(fx[key] != IDENTITY_FX[key] for key in IDENTITY_FX if key not in ('opacity', 'seed', 'tint'))


def transition_gain(envelopes, timeline_ms):
    return transition_effect(envelopes, timeline_ms)['opacity']


def transition_volume_expression(envelopes, *, origin_ms=0):
    factors=[]
    for item in envelopes:
        if item['role']=='hold':
            continue
        start=(item['start_ms']-origin_ms)/1000
        duration=(item['end_ms']-item['start_ms'])/1000
        u=f"clip((t-({start:.9f}))/{duration:.9f},0,1)"
        factors.append((f"sin(PI/2*{u})" if item['role']=='in' else f"cos(PI/2*{u})")
                       if item['curve']=='equal_power' else (u if item['role']=='in' else f"(1-{u})"))
    return '*'.join(factors) or '1'
