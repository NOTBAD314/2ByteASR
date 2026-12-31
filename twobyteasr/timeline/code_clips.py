"""Clips drawn from a page of code: what the project remembers about them (2026-12-23).

``studio_state['codeClips'][asset_id]`` says which page and which values a media file was drawn from::

    {"version": 1, "name": "36 抽一个", "source": "<sha256 of the page>", "params": {"each": 36},
     "fields": [{"key": "each", "label": "平均几抽", "type": "number", "min": 1, "max": 999}],
     "width": 1920, "height": 1080, "fps": "60", "duration_ms": 5000,
     "render": {"digest": "...", "browser": "149.0.7790.0", "scaled": false}}

A record is never changed. Another word is another film, so another asset and another record, and the clip moves to it:
copies, halves and nests follow by themselves, and the list of edits and Ctrl+Z see it like any other change.
A clip on the timeline carries no mark of its own, so preview and export know nothing about code.

``source: ""`` is a clip that was made an ordinary video (``flatten``): its film still travels with the project.
"""
from __future__ import annotations

import copy
import re
import uuid
from collections.abc import Mapping
from fractions import Fraction
from pathlib import Path, PureWindowsPath

from ..i18n import tr

KEY = 'codeClips'
VERSION = 1
TRACK = '代码片段'
MAX_FIELDS = 12
MAX_TEXT = 200
COLOUR = re.compile(r'#[0-9a-fA-F]{6}')
_SHA = re.compile(r'[0-9a-f]{64}')
TYPES = ('text', 'number', 'colour', 'choice')


def records(project) -> dict:
    held = (project.studio_state or {}).get(KEY)
    return dict(held) if isinstance(held, Mapping) else {}


def _asset(project, asset_id):
    return next((asset for asset in project.media_pool if asset.asset_id == asset_id), None)


def shows(asset, digest) -> bool:
    """The file is the film of this name. A project from Windows says so with backslashes, on a Mac too."""
    return PureWindowsPath(asset.canonical_source).stem == digest


def record_of(project, asset_id) -> dict | None:
    """The record of a clip's media, or None: not from code, from a newer version, not whole (a project can come from
    anywhere), or the file was replaced by the person."""
    record, asset = records(project).get(asset_id), _asset(project, asset_id)
    if asset is None or not isinstance(record, Mapping) or record.get('version') != VERSION:
        return None
    render = record.get('render')
    digest = render.get('digest') if isinstance(render, Mapping) else None
    if not isinstance(digest, str) or not _SHA.fullmatch(digest) or not shows(asset, digest):
        return None
    source = record.get('source')
    if not isinstance(source, str) or not _SHA.fullmatch(source) or not isinstance(record.get('params'), Mapping):
        return None
    try:
        fields = check_fields(record.get('fields'), record['params'])
        Fraction(record['fps'])
        whole = isinstance(record['name'], str) and all(type(record[key]) is int and record[key] > 0 for key in ('width', 'height', 'duration_ms'))
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return None
    return dict(record, fields=fields) if whole else None


# ---------------------------------------------------------------- values
def check_fields(fields, params) -> list[dict]:
    """The fields as they are kept. ValueError says which one is wrong."""
    if not isinstance(fields, (list, tuple)) or len(fields) > MAX_FIELDS:
        raise ValueError(f'fields 要是最多 {MAX_FIELDS} 格的列表')
    kept = []
    for number, field in enumerate(fields, 1):
        field = dict(field) if isinstance(field, Mapping) else {}
        key, kind = field.get('key'), field.get('type')
        if not isinstance(key, str) or key not in params or any(key == other['key'] for other in kept):
            raise ValueError(f'fields 第 {number} 格的 key 要是 params 里的一个名字，每个只用一次')
        if kind not in TYPES:
            raise ValueError(f'「{key}」的 type 只能是 {" / ".join(TYPES)}')
        row = dict(key=key, label=str(field.get('label') or key).strip()[:20], type=kind)
        if kind == 'choice':
            choices = field.get('choices')
            if not isinstance(choices, (list, tuple)) or not 2 <= len(choices) <= 12 or not all(isinstance(item, str) and item for item in choices):
                raise ValueError(f'「{key}」要给 choices：2 到 12 个字符串')
            row['choices'] = [item[:MAX_TEXT] for item in choices]
        for side in ('min', 'max') if kind in ('text', 'number') else ():
            value = field.get(side)
            if value is not None:
                if isinstance(value, bool) or not isinstance(value, (int, float)) or abs(value) > 1e9:
                    raise ValueError(f'「{key}」的 {side} 要是数字')
                row[side] = value
        kept.append(row)
    check_params(kept, params)
    return kept


def check_params(fields, params) -> dict:
    """``params`` with the values of the fields checked. ValueError names the field in the person's words."""
    params = dict(params)
    for field in fields:
        value, label = params.get(field['key']), field['label']
        if field['type'] == 'number':
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
                raise ValueError(tr('「{label}」要是数字', label=label))
            low, high = field.get('min', -1e9), field.get('max', 1e9)
            if not low <= value <= high:
                raise ValueError(tr('「{label}」要在 {low} 到 {high} 之间', label=label, low=f'{low:g}', high=f'{high:g}'))
        elif not isinstance(value, str):
            raise ValueError(tr('「{label}」要是文字', label=label))
        elif field['type'] == 'text' and len(value) > min(MAX_TEXT, int(field.get('max', MAX_TEXT))):
            raise ValueError(tr('「{label}」最多 {most} 个字', label=label, most=min(MAX_TEXT, int(field.get('max', MAX_TEXT)))))
        elif field['type'] == 'colour' and not COLOUR.fullmatch(value):
            raise ValueError(tr('「{label}」要是 #rrggbb 这样的颜色', label=label))
        elif field['type'] == 'choice' and value not in field['choices']:
            raise ValueError(tr('「{label}」只能是 {choices}', label=label, choices='、'.join(field['choices'])))
    return params


def carried(was, params, now) -> dict:
    """The values of a page that was rewritten: what its writer changed there, else what the clip has. ``was`` and
    ``now`` are the values inside the old and the new page."""
    return {key: value if key not in was or value != was[key] else params.get(key, value) for key, value in now.items()}


def record_for(name, source_sha, params, fields, made) -> dict:
    """``made``: what ``exports.code_render.render`` answered."""
    return dict(version=VERSION, name=str(name or '').strip()[:60] or TRACK, source=source_sha, params=dict(params),
                fields=[dict(field) for field in fields], width=made['width'], height=made['height'], fps=made['fps'],
                duration_ms=made['duration_ms'],
                render=dict(digest=made['digest'], browser=made['browser'], scaled=bool(made.get('scaled'))))


# ---------------------------------------------------------------- on the timeline
# These change ``working``, the copy ``media_graph_command`` hands out; the caller makes one undo step of it.
def _own_asset(working, record, path):
    """The film in the pool, with its record."""
    from ..projects.studio_project import MediaAsset
    digest = record['render']['digest']
    asset_id = f'code-{digest[:16]}'
    asset = _asset(working, asset_id)
    if asset is None or not shows(asset, digest):                             # the person gave the old one another file
        asset = MediaAsset(asset_id if asset is None else f'code-{uuid.uuid4().hex[:16]}', str(path), record['name'], digest, record['duration_ms'],
                           dict(has_video=True, width=record['width'], height=record['height'], fps=float(Fraction(record['fps']))),
                           dict(has_audio=False))
        asset.validate()
        working.media_pool.append(asset)
    elif not Path(asset.canonical_source).is_file():
        asset.canonical_source, asset.offline = str(path), False                 # it was cleaned up, or drawn on another computer
    working.studio_state[KEY] = {**records(working), asset.asset_id: copy.deepcopy(record)}
    return asset


def _clip(working, clip_id):
    found = next(((track, clip) for track in working.video_tracks for clip in track.clips if clip.id == clip_id), None)
    if found is None:
        raise KeyError(clip_id)
    return found


def _in_use(working) -> set:
    """Assets on the timeline, inside nests too."""
    from .nested_sequences import records as nests
    used = {clip.asset_id for tracks in (working.video_tracks, working.audio_tracks) for track in tracks for clip in track.clips}
    for nest in nests(working).values():
        for track in nest.get('video_tracks') or ():
            used.update(clip.get('asset_id') for clip in track.get('clips') or ())
    return used


def _let_go(working, asset_id) -> None:
    """A version no clip shows any more: Ctrl+Z brings it back, the pool does not fill up with tries."""
    if asset_id in records(working) and asset_id not in _in_use(working):
        working.media_pool[:] = [asset for asset in working.media_pool if asset.asset_id != asset_id]
        working.studio_state[KEY] = {key: value for key, value in records(working).items() if key != asset_id}


def place(working, record, path, *, start_ms, x=.5, y=.5, scale=1.):
    """A new clip on the first free track for code clips. ``x``, ``y``: its middle, as a part of the picture."""
    from ..projects.studio_project import VideoClip, sync_linked_av_contract
    from .agent_handoff import _free_track
    from .studio_media_pool import validate_media_graph
    asset, length = _own_asset(working, record, path), record['duration_ms']
    lane = _free_track(working, TRACK, start_ms, start_ms + length)
    clip = VideoClip('clip-' + uuid.uuid4().hex[:12], asset.asset_id, 0, length, start_ms, start_ms + length, audio_enabled=False)
    clip.transform.position_x, clip.transform.position_y = x, y
    clip.transform.scale_x = clip.transform.scale_y = scale
    clip.validate()
    lane.clips.append(clip)
    lane.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    sync_linked_av_contract(working)
    validate_media_graph(working)
    return clip


def replace(working, clip_id, record, path):
    """This clip shows another film: same place, same movement, same effects. Other copies keep theirs.

    A clip that showed its film to the end does so with the new length, as far as the next clip on its track lets it."""
    from .studio_media_pool import validate_media_graph
    track, clip = _clip(working, clip_id)
    old = _asset(working, clip.asset_id)
    whole = old is not None and clip.source_out_ms >= old.duration_ms
    asset, before = _own_asset(working, record, path), clip.asset_id
    length = record['duration_ms']
    if clip.source_in_ms >= length:
        raise ValueError(tr('新的画面只有 {length} 秒，这个片段是从 {start} 秒开始用的', length=f'{length / 1000:g}', start=f'{clip.source_in_ms / 1000:g}'))
    end = length if whole else min(clip.source_out_ms, length)
    if end != clip.source_out_ms:
        rate = (clip.timeline_out_ms - clip.timeline_in_ms) / max(1, clip.source_out_ms - clip.source_in_ms)
        room = min((other.timeline_in_ms for other in track.clips if other.id != clip.id and other.timeline_in_ms >= clip.timeline_out_ms),
                   default=None)
        out = clip.timeline_in_ms + max(1, round((end - clip.source_in_ms) * rate))
        if room is not None and out > room:
            out, end = room, min(length, clip.source_in_ms + max(1, round((room - clip.timeline_in_ms) / rate)))
        clip.source_out_ms, clip.timeline_out_ms = end, out
    clip.asset_id = asset.asset_id
    _let_go(working, before)
    validate_media_graph(working)
    return clip


def flatten(working, clip_id):
    """An ordinary video from now on: the same film without its page."""
    _track, clip = _clip(working, clip_id)
    record, old = record_of(working, clip.asset_id), _asset(working, clip.asset_id)
    if record is None:
        raise KeyError(clip_id)
    asset = copy.deepcopy(old)
    asset.asset_id = 'asset-' + uuid.uuid4().hex[:12]
    working.media_pool.append(asset)
    working.studio_state[KEY] = {**records(working), asset.asset_id: dict(record, source='', params={}, fields=[])}
    before, clip.asset_id = clip.asset_id, asset.asset_id
    _let_go(working, before)
    return clip
