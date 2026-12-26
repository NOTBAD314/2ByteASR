"""把 AI 剪辑稿编到工程的时间轴上，再从时间轴读回（2026-12-13）。

格式见 ``cut_sheet``。编译分两步，在工作台里合成一步撤销：

1. 配音：``narration.drop`` 要删的段，用工作台原生的波纹删除（``ripple_ranges_command``）删掉，
   字幕和其他轨道跟着前移。旁白是工程的主素材，在 V1。
2. 画面：上一次编出来的片段先拿掉，再按 ``cut_sheet.layout`` 放到「画面」「图片」「字卡」三条视频轨
   和「音效」「配乐」音频轨上（``media_graph_command``，一步）。PV 原声是画面片段自带的声音，
   ``duck`` 压低 16 dB。字卡、方框、占位卡是工作台自己的文字图层和形状图层，人可以直接改字改样式；
   占位卡在素材池里叫「待替换：…」，换成真素材就行。

剪辑稿存在工程旁边的 ``<工程名>.aicut.json``。程序在里面写 ``compiled``：哪个片段是哪一镜的什么。
``read_back`` 照它把时间轴读回成剪辑稿：人挪过、剪过、换过、删过、新加的片段都会反映进去。
``timeline_table`` 把时间轴写成一张文字表给 AI 看，比整份工程 JSON 小得多。
"""
from __future__ import annotations

import copy
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..projects.studio_project import SubtitleProject, VideoTrack, sync_linked_av_contract
from . import cut_sheet as cs

SIDECAR_SUFFIX = '.aicut.json'
VIDEO_TRACKS = {'picture': '画面', 'image': '图片', 'title': '字卡'}
AUDIO_TRACKS = {'sound': '音效', 'music': '配乐'}
NARRATION_NAME = '旁白'
STILL_MS = 3000                 # a still picture's nominal length in the pool, as the media pool gives it
_STEM = re.compile(r'[^A-Za-z0-9_\-]+')


def sidecar_path(project_path) -> Path:
    path = Path(project_path)
    return path.with_name(path.stem + SIDECAR_SUFFIX)


# ---------------------------------------------------------------- media

def probe(path):
    """The media service's probe of a file as a mapping, None when the file is missing or unreadable."""
    from ..media.media_service import GLOBAL_MEDIA_SERVICE
    if not Path(path).is_file():
        return None
    try:
        return GLOBAL_MEDIA_SERVICE.metadata(path).to_dict()
    except Exception:                       # an unreadable file is reported as missing, not raised
        return None


def is_still(path) -> bool:
    from ..media.animated_gif import is_frame_image
    return is_frame_image(path) and Path(path).suffix.lower() not in {'.gif', '.webp'}


def probe_media(sheet) -> dict:
    """``{key: identity or None}`` for every media key of a checked sheet."""
    return {key: probe(entry['path']) for key, entry in sheet['media'].items()}


def durations_of(sheet, identities) -> dict:
    """Length in ms of each usable media key (0 for a still picture, which lasts as long as asked)."""
    result = {}
    for key, entry in sheet['media'].items():
        identity = identities.get(key)
        if identity is None:
            continue
        result[key] = 0 if is_still(entry['path']) else int(identity.get('duration_ms') or 0)
    return result


def _metadata(path, identity):
    video = dict(width=identity.get('width', 0), height=identity.get('height', 0), fps=identity.get('fps', 0),
                 has_video=bool(identity.get('has_video')))
    audio = dict(has_audio=bool(identity.get('has_audio')), streams=list(identity.get('audio_streams', [])),
                 sample_rate=identity.get('sample_rate', 0), channels=identity.get('channels', 0), stream_index=0,
                 source_start_ms=identity.get('source_start_ms', 0),
                 sample_timeline_origin_ms=identity.get('sample_timeline_origin_ms', 0))
    duration = int(identity.get('duration_ms') or 0)
    if is_still(path):
        duration = duration or STILL_MS
        video['has_video'], audio['has_audio'] = True, False
    return duration, video, audio


# ---------------------------------------------------------------- narration

def narration_asset(project: SubtitleProject):
    """The narration: the project's own media (what was recognised), in the pool."""
    from ..projects.studio_project import _primary_media_asset
    return _primary_media_asset(project)


def narration_spans(project):
    """``[(source_in, source_out, timeline_in, rate)]`` of the narration's pieces on the timeline, in order."""
    asset = narration_asset(project)
    if asset is None:
        return []
    pieces = [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.playback_rate or 1.)
              for track in project.video_tracks for c in track.clips if c.asset_id == asset.asset_id]
    if not pieces:
        pieces = [(c.source_in_ms, c.source_out_ms, c.timeline_in_ms, c.playback_rate or 1.)
                  for track in project.audio_tracks for c in track.clips if c.asset_id == asset.asset_id]
    return sorted(pieces, key=lambda piece: piece[2])


def _to_source(spans, timeline_ms):
    for source_in, source_out, timeline_in, rate in spans:
        length = (source_out - source_in) / rate
        if timeline_in <= timeline_ms <= timeline_in + length:
            return source_in + (timeline_ms - timeline_in) * rate
    return None


def narration_end(project) -> int:
    spans = narration_spans(project)
    return max((t + round((b - a) / r) for a, b, t, r in spans), default=0)


def drop_records(project, sheet) -> list:
    """``[(timeline start, timeline end, why)]`` the sheet's ``narration.drop`` still wants removed."""
    spans = narration_spans(project)
    cues = {str(cue.id): cue for cue in project.cues}
    wanted = []
    for drop in sheet['narration']['drop']:
        if 'cues' in drop:
            first, last = (cues.get(cue_id) for cue_id in drop['cues'])
            if first is None or last is None:
                continue                    # already gone with an earlier cut
            wanted.append((min(first.start_ms, last.start_ms), max(first.end_ms, last.end_ms), drop['why']))
            continue
        for source_in, source_out, timeline_in, rate in spans:
            start, end = max(source_in, drop['vo_from']), min(source_out, drop['vo_to'])
            if end > start:
                wanted.append((timeline_in + round((start - source_in) / rate),
                               timeline_in + round((end - source_in) / rate), drop['why']))
    return sorted(wanted)


def drop_ranges(project, sheet) -> list:
    """Timeline ranges the sheet's ``narration.drop`` still wants removed, merged and in order."""
    wanted = [(start, end) for start, end, _why in drop_records(project, sheet)]
    merged = []
    for start, end in sorted(wanted):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        elif end > start:
            merged.append((start, end))
    return merged


def narration_command(project, sheet):
    """``(ripple delete or None, [[vo_from, vo_to, why]])`` for the sheet's narration cuts.

    The second part says, in recording time, what is being cut and why, so that reading back can
    give a cut its reason again after the captions that named it are gone."""
    spans = narration_spans(project)
    records = []
    for start, end, why in drop_records(project, sheet):
        source = (_to_source(spans, start), _to_source(spans, end))
        if None not in source:
            records.append([round(source[0]), round(source[1]), why])
    ranges = drop_ranges(project, sheet)
    if not ranges:
        return None, records
    from .studio_clip_edit import ripple_ranges_command
    return ripple_ranges_command(project, ranges, label='AI 剪辑：删掉配音里不要的段'), records


# ---------------------------------------------------------------- placing

@dataclass
class Report:
    shots: int = 0
    clips: int = 0
    dropped_ms: int = 0
    end_ms: int = 0
    warnings: list = field(default_factory=list)
    missing: list = field(default_factory=list)
    compiled: dict = field(default_factory=dict)

    def summary(self) -> str:
        lines = [f'{self.shots} 镜、{self.clips} 个片段，片长 {cs.format_time(self.end_ms)}']
        if self.dropped_ms:
            lines.append(f'配音删掉 {self.dropped_ms / 1000:.1f} 秒')
        if self.missing:
            names = sorted({what for _shot, what in self.missing})
            lines.append(f'待替换素材 {len(names)} 项：' + '、'.join(names[:12]) + ('…' if len(names) > 12 else ''))
        lines.extend(self.warnings[:20])
        return '\n'.join(lines)


def _track(working, role, name):
    for track in working.video_tracks:
        if track.name == name:
            return track
    from .studio_media_pool import create_video_track
    return create_video_track(working, name, synchronize=False)


def _overlay_track(working, base_name, start, end, used):
    """The first track called ``base_name`` (then ``base_name 2``, …) free from start to end."""
    number = 1
    while True:
        name = base_name if number == 1 else f'{base_name} {number}'
        track = _track(working, 'layer', name)
        if track.id not in used:            # what is already on it (clips a person put there) counts too
            used[track.id] = [(c.timeline_in_ms, c.timeline_out_ms) for c in track.clips]
        busy = used[track.id]
        if not any(a < end and start < b for a, b in busy):
            busy.append((start, end))
            return track
        number += 1


def _audio_track(working, name, start, end):
    from .studio_media_pool import audio_lane_is_free, create_audio_track
    number = 1
    while True:
        wanted = name if number == 1 else f'{name} {number}'
        track = next((t for t in working.audio_tracks if t.name == wanted), None)
        if track is None:
            track = create_audio_track(working)
            track.name = wanted
        if audio_lane_is_free(working, track.id, start, end):
            return track
        number += 1


def _generator(working, kind, size, length, name, directory, shape=''):
    from .media_generators import GeneratorSpec
    spec = GeneratorSpec(kind, width=size[0], height=size[1], duration_ms=max(1000, length), shape=shape)
    asset = spec.asset(directory)
    asset.display_name = name[:120]
    working.media_pool.append(asset)
    return asset


def _text_layer(size, text, *, font_px, color, stroke=True, plate=None, pos=(.5, .5)):
    from .content_text import clean, new_layer
    layer = new_layer(*size, text)
    doc = layer['doc']
    doc['style']['size'] = float(font_px)
    doc['frame'].update(x=size[0] * pos[0], y=size[1] * pos[1])
    doc['paint']['fill'].update(on=True, color=color)
    if stroke:
        doc['paint']['strokes'] = [dict(on=True, color='#000000', opacity=1., gradient=None, width=max(4., font_px / 12),
                                        join='round')]
    else:
        doc['paint']['strokes'] = []
    if plate:
        doc['paint']['plate'].update(on=True, **plate)
    return clean(layer)


def _title_preset(layer, item, length):
    """A title's ``style`` (a one-click look of the text card) and ``anim`` (a one-click entrance), as the
    text card makes them, so they stay editable there; ``color`` still wins over the look's fill."""
    from . import text_presets as tp
    look, anim = cs.title_look(item.get('style')), cs.title_anim(item.get('anim'))
    if look:
        layer = tp.apply_look(layer, look)
        if item.get('color'):
            layer['doc']['paint']['fill'].update(color=item['color'], gradient=None)
    if anim:
        start, end = tp.default_span(layer, anim, 0, 0, length)
        layer = tp.apply_anim(layer, anim, start, end)
    return layer


def _box_layer(size, rect, color, width):
    from .content_shapes import clean, new_item
    w, h = size
    x, y, bw, bh = rect
    item = new_item(dict(type='rect', cx=(x + bw / 2) * w, cy=(y + bh / 2) * h, w=bw * w, h=bh * h, r=8.), name='方框')
    item['fill']['on'] = False
    item['stroke'].update(on=True, color=color, width=float(width))
    return clean(dict(kind='shape', doc=dict(version=1, size=[float(w), float(h)], items=[item])))


def _place_clip(working, track, asset, start, end, source_in, source_out, *, audio=False, speed=1.):
    from ..projects.studio_project import VideoClip
    import uuid
    clip = VideoClip('clip-' + uuid.uuid4().hex[:12], asset.asset_id, int(source_in), int(source_out),
                     int(start), int(end), playback_rate=float(speed), audio_enabled=bool(audio))
    clip.validate()
    track.clips.append(clip)
    track.clips.sort(key=lambda item: (item.timeline_in_ms, item.id))
    return clip


def remove_compiled(working, compiled_ids) -> int:
    """Take the clips an earlier compile made off the timeline (and the audio linked to them)."""
    ids = set(compiled_ids)
    removed = 0
    for track in working.video_tracks:
        before = len(track.clips)
        track.clips = [c for c in track.clips if c.id not in ids]
        removed += before - len(track.clips)
    for track in working.audio_tracks:
        before = len(track.clips)
        track.clips = [c for c in track.clips if c.id not in ids and c.linked_video_clip_id not in ids]
        removed += before - len(track.clips)
    names = set(VIDEO_TRACKS.values()) | set(AUDIO_TRACKS.values())
    working.video_tracks = [t for t in working.video_tracks
                            if t.clips or not any(t.name == n or t.name.startswith(n + ' ') for n in names)]
    working.audio_tracks = [t for t in working.audio_tracks
                            if t.clips or t.linked_video_track_id
                            or not any(t.name == n or t.name.startswith(n + ' ') for n in names)]
    return removed


def place(working, sheet, lay, identities, *, generated_dir=None, previous_ids=()) -> dict:
    """Put a layout on ``working`` (a copy of the media graph); ``{clip id: record}`` of what was made."""
    from .studio_media_pool import MediaAssetLookup, add_media_asset
    remove_compiled(working, previous_ids)
    size = sheet['size']
    lookup = MediaAssetLookup(working.media_pool)
    assets = {}

    def asset_of(key):
        if key not in assets:
            path = sheet['media'][key]['path']
            identity = identities[key]
            duration, video, audio = _metadata(path, identity)
            assets[key] = add_media_asset(working, path, fingerprint=str(identity.get('fingerprint') or ''),
                                          duration_ms=duration, video_metadata=video, audio_metadata=audio,
                                          materialize_audio=False, lookup=lookup)
        return assets[key]

    narration = narration_asset(working)
    for track in working.video_tracks:
        if narration and track.clips and all(c.asset_id == narration.asset_id for c in track.clips):
            if track.name == track.id:
                track.name = NARRATION_NAME
    made = {t.id for t in working.video_tracks}
    picture = _track(working, 'picture', VIDEO_TRACKS['picture'])
    for role in ('image', 'title'):         # made now so that they stack picture < images < titles
        _track(working, role, VIDEO_TRACKS[role])
    made = {t.id for t in working.video_tracks} - made
    used, compiled, gains = {}, {}, {}
    for spot in lay.placements:
        record = {'shot': spot.shot, 'role': spot.role, 'index': spot.index, 'start': spot.start_ms, 'end': spot.end_ms}
        length = spot.end_ms - spot.start_ms
        item = spot.item
        if spot.role == 'picture':
            if 'placeholder' in item:
                asset = _generator(working, 'text', size, length, item['placeholder'], generated_dir)
                clip = _place_clip(working, picture, asset, spot.start_ms, spot.end_ms, 0, length)
                clip.effects['contentLayer'] = _text_layer(size, item['placeholder'], font_px=72, color='#ffd60a',
                                                           stroke=False, plate=dict(color='#1c1c1e', opacity=.9,
                                                                                    pad_x=48., pad_y=28., r=16.))
                record['kind'] = 'placeholder'
            else:
                asset = asset_of(spot.media)
                audio = item.get('audio', 'off') != 'off' and bool(asset.audio_metadata.get('has_audio'))
                clip = _place_clip(working, picture, asset, spot.start_ms, spot.end_ms, spot.source_in_ms,
                                   spot.source_out_ms, audio=audio, speed=spot.speed)
                clip.transform.fit_mode = item.get('fit') or 'cover'
                clip.transform.opacity = item.get('opacity', 1.)
                if audio:
                    gain = item.get('gain')
                    gains[clip.id] = gain if gain is not None else (cs.DUCK_DB if item['audio'] == 'duck' else 0.)
                record.update(media=spot.media, source_in=spot.source_in_ms, source_out=spot.source_out_ms)
        elif spot.role == 'layer':
            kind = item['kind']
            if kind == 'image':
                track = _overlay_track(working, VIDEO_TRACKS['image'], spot.start_ms, spot.end_ms, used)
                asset = asset_of(spot.media)
                clip = _place_clip(working, track, asset, spot.start_ms, spot.end_ms, spot.source_in_ms,
                                   spot.source_in_ms + length)
                clip.transform.position_x, clip.transform.position_y = item['pos']
                clip.transform.scale_x = clip.transform.scale_y = item['scale']
                clip.transform.opacity = item['opacity']
                record['media'] = spot.media
            elif kind in ('title', 'placeholder'):
                base = VIDEO_TRACKS['image'] if kind == 'placeholder' else VIDEO_TRACKS['title']
                track = _overlay_track(working, base, spot.start_ms, spot.end_ms, used)
                label = item['text'] if kind == 'placeholder' else f'字卡：{item["text"]}'
                asset = _generator(working, 'text', size, length, label, generated_dir)
                clip = _place_clip(working, track, asset, spot.start_ms, spot.end_ms, 0, length)
                if kind == 'placeholder':
                    font = (item.get('size') or 44) * item['scale']
                    layer = _text_layer(size, item['text'], font_px=font, color='#ffd60a', stroke=False, pos=item['pos'],
                                        plate=dict(color='#1c1c1e', opacity=.88, pad_x=30., pad_y=18., r=14.))
                else:
                    font = (item.get('size') or 96) * item['scale']
                    layer = _title_preset(_text_layer(size, item['text'], font_px=font,
                                                      color=item.get('color') or '#ffffff', pos=item['pos']),
                                          item, length)
                clip.effects['contentLayer'] = layer
                clip.transform.opacity = item['opacity']
            else:
                track = _overlay_track(working, VIDEO_TRACKS['title'], spot.start_ms, spot.end_ms, used)
                asset = _generator(working, 'shape', size, length, '方框', generated_dir, shape='rect')
                clip = _place_clip(working, track, asset, spot.start_ms, spot.end_ms, 0, length)
                clip.effects['contentLayer'] = _box_layer(size, item['rect'], item['color'], item['width'])
            record['kind'] = kind
        else:
            asset = asset_of(spot.media)
            name = AUDIO_TRACKS['music' if spot.role == 'music' else 'sound']
            track = _audio_track(working, name, spot.start_ms, spot.end_ms)
            from .studio_media_pool import add_audio_clip
            clip = add_audio_clip(working, track.id, asset.asset_id, timeline_in_ms=spot.start_ms,
                                  source_in_ms=spot.source_in_ms, source_out_ms=spot.source_out_ms)
            clip.gain_db = float(item.get('gain') or 0.)
            record['media'] = spot.media
        compiled[clip.id] = record
    working.video_tracks = [t for t in working.video_tracks if t.clips or t.id not in made]
    sync_linked_av_contract(working)
    for track in working.audio_tracks:
        for clip in track.clips:
            if clip.linked_video_clip_id in gains:
                clip.gain_db = float(gains[clip.linked_video_clip_id])
    from .studio_media_pool import validate_media_graph
    validate_media_graph(working)
    return compiled


# ---------------------------------------------------------------- whole compile

def prepare(project, raw_sheet, *, base_dir=None, previous=None):
    """Check the sheet against the project as it stands (narration already cut); ``(sheet, layout, identities)``."""
    sheet = cs.clean(raw_sheet, base_dir=base_dir)
    identities = probe_media(sheet)
    lay = cs.layout(sheet, project.cues, durations=durations_of(sheet, identities),
                    narration_end_ms=narration_end(project))
    return sheet, lay, identities


def media_command(project, raw_sheet, *, base_dir=None, generated_dir=None, previous=None):
    """The undoable picture step (narration must already be cut): ``(command, report)``."""
    from .studio_media_commands import media_graph_command
    sheet, lay, identities = prepare(project, raw_sheet, base_dir=base_dir)
    previous_ids = list(((previous or {}).get('compiled') or {}).get('clips', {}))
    holder = {}

    def mutate(working):
        holder['compiled'] = place(working, sheet, lay, identities, generated_dir=generated_dir,
                                   previous_ids=previous_ids)

    command = media_graph_command(project, 'AI 剪辑：按剪辑稿放画面', mutate)
    report = Report(shots=len(lay.shots), clips=len(holder['compiled']), end_ms=lay.end_ms,
                    warnings=list(lay.warnings), missing=list(lay.missing),
                    compiled={'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'fps': sheet['fps'],
                              'shots': {shot_id: [start, end] for shot_id, start, end in lay.shots},
                              'clips': holder['compiled']})
    return command, report


def compile_with(project, raw_sheet, push, *, base_dir=None, generated_dir=None, previous=None) -> Report:
    """Cut the narration, then place the picture. ``push(command)`` runs each step: ``QUndoStack.push``
    inside a macro in the Studio (one Ctrl+Z), ``command.redo()`` on the command line. The picture step
    is built after the narration step has run, because the shots follow the captions."""
    before = narration_end(project)
    command, records = narration_command(project, cs.clean(raw_sheet, base_dir=base_dir))
    if command is not None:
        push(command)
    dropped = before - narration_end(project)
    media, report = media_command(project, raw_sheet, base_dir=base_dir, generated_dir=generated_dir,
                                  previous=previous)
    push(media)
    report.dropped_ms = dropped
    report.compiled['drops'] = merged_drops(previous, records)
    return report


def compile_now(project, raw_sheet, *, base_dir=None, generated_dir=None, previous=None) -> Report:
    """Cut the narration and place the picture straight away (command line; no undo stack)."""
    return compile_with(project, raw_sheet, lambda command: command.redo(), base_dir=base_dir,
                        generated_dir=generated_dir, previous=previous)


def apply_on_stack(project, raw_sheet, project_path, stack, label='AI 剪辑') -> Report:
    """Compile onto an open project as one undo macro on ``stack`` (a ``QUndoStack``) and save the sheet
    next to the project. On failure the half-made macro is undone and dropped, and nothing is saved."""
    import json
    sidecar = sidecar_path(project_path)
    try:
        before = sidecar.read_bytes() if sidecar.is_file() else None
        previous = json.loads(before.decode('utf-8')) if before else None
    except (OSError, ValueError):
        before = previous = None
    stack.beginMacro(label)
    try:
        report = compile_with(project, raw_sheet, stack.push, base_dir=sidecar.parent,
                              generated_dir=Path(project_path).parent / 'generated-media', previous=previous)
        write_sidecar(sidecar, raw_sheet, report)
        stack.push(_sidecar_command(sidecar, before, sidecar.read_bytes()))
    except BaseException:
        stack.endMacro()
        # Undo first: QUndoStack skips the undo of a command already marked obsolete and only drops it.
        stack.undo()
        command = stack.command(stack.index())
        if command is not None:
            command.setObsolete(True)
            stack.redo()                # an obsolete command is dropped instead of redone
        if before is None:
            sidecar.unlink(missing_ok=True)
        elif sidecar.is_file() and sidecar.read_bytes() != before:
            sidecar.write_bytes(before)
        raise
    stack.endMacro()
    return report


def _sidecar_command(path, before, after):
    """The sheet file as part of the apply's undo step: Ctrl+Z puts the sheet that matched the old timeline
    back (or removes it), so reading the timeline back afterwards does not take the undone clips for clips a
    person deleted. The file is already written when this is pushed; its first redo does nothing."""
    from PySide6.QtGui import QUndoCommand

    class SheetFile(QUndoCommand):
        def __init__(self):
            super().__init__('剪辑稿')
            self.pushed = False

        def redo(self):
            if not self.pushed:
                self.pushed = True
                return
            path.write_bytes(after)

        def undo(self):
            if before is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(before)

    return SheetFile()


@dataclass
class Preview:
    report: Report
    shots: list                 # [(shot id, start, end, reason, quote, picture text)]
    placements: list = field(default_factory=list)      # cs.Placement: what each shot puts on the timeline
    sheet: dict = field(default_factory=dict)           # the sheet after cs.clean

    def table(self) -> str:
        lines = [self.report.summary(), '']
        for shot_id, start, end, reason, quote, picture in self.shots:
            lines.append(f'{shot_id}  {cs.format_time(start)}–{cs.format_time(end)}  {reason}')
            if quote:
                lines.append(f'      「{quote}」')
            if picture:
                lines.append(f'      {picture}')
        return '\n'.join(lines)


def preview(project, raw_sheet, *, base_dir=None) -> Preview:
    """What compiling ``raw_sheet`` would make, worked out without changing the project.

    The narration cuts are applied to the caption times by arithmetic (a caption inside a cut goes,
    later ones move up by what was cut before them); the layout then runs on those times. Raises
    ``CutSheetError`` with every problem of the sheet."""
    sheet = cs.clean(raw_sheet, base_dir=base_dir)
    ranges = drop_ranges(project, sheet)

    def moved(ms):
        return ms - sum(min(b, ms) - a for a, b in ranges if ms > a)

    from types import SimpleNamespace
    cues = [SimpleNamespace(id=cue.id, start_ms=moved(cue.start_ms), end_ms=moved(cue.end_ms), text=cue.text)
            for cue in project.cues
            if not any(a <= cue.start_ms and cue.end_ms <= b for a, b in ranges)]
    cues = [cue for cue in cues if cue.end_ms > cue.start_ms]
    identities = probe_media(sheet)
    lay = cs.layout(sheet, cues, durations=durations_of(sheet, identities),
                    narration_end_ms=moved(narration_end(project)))
    report = Report(shots=len(lay.shots), clips=len(lay.placements), end_ms=lay.end_ms,
                    dropped_ms=sum(b - a for a, b in ranges), warnings=list(lay.warnings), missing=list(lay.missing))
    by_id = {shot['id']: shot for shot in sheet['shots']}
    pictures = {}
    for placement in lay.placements:
        if placement.role != 'picture':
            continue
        name = Path(str(sheet['media'].get(placement.media, {}).get('path', ''))).name if placement.media else ''
        label = (f'{name} {cs.format_time(placement.source_in_ms)}' if name
                 else '待替换：' + str(placement.item.get('placeholder') or ''))
        pictures.setdefault(placement.shot, []).append(label)
    rows = [(shot_id, start, end, by_id[shot_id].get('reason', ''), by_id[shot_id].get('quote', ''),
             ' / '.join(pictures.get(shot_id, []))) for shot_id, start, end in lay.shots]
    return Preview(report, rows, list(lay.placements), sheet)


def merged_drops(previous, records) -> list:
    """The narration cuts made so far (recording time, with reasons): earlier compiles' and this one's."""
    rows = [list(row) for row in ((previous or {}).get('compiled') or {}).get('drops', [])]
    for row in records:
        if row not in rows:
            rows.append(list(row))
    return sorted(rows)


def write_sidecar(path, raw_sheet, report) -> None:
    payload = {key: value for key, value in raw_sheet.items() if key != 'compiled'}
    payload['compiled'] = report.compiled
    cs.dump(payload, path)


# ---------------------------------------------------------------- reading back

def same_file(path) -> str:
    """One key for one file, whichever drive letter or network path names it: the media pool keeps
    the network form of a mapped drive (``\\\\server\\share\\...``), a sheet usually the drive letter."""
    import os
    try:
        return os.path.normcase(str(Path(path).resolve()))
    except OSError:
        return os.path.normcase(str(Path(path)))


def _key_for(path, media):
    wanted = same_file(path)
    for key, entry in media.items():
        value = entry if isinstance(entry, str) else entry.get('path', '')
        if value and same_file(value) == wanted:
            return key
    stem = _STEM.sub('_', Path(path).stem).strip('_')[:30] or 'media'
    key, number = stem, 2
    while key in media:
        key, number = f'{stem}_{number}', number + 1
    media[key] = str(path)
    return key


def _seconds(ms):
    return round(ms / 1000, 3)


def _clip_rows(project):
    rows = []
    for track in project.video_tracks:
        for clip in track.clips:
            rows.append(('video', track, clip))
    for track in project.audio_tracks:
        for clip in track.clips:
            if not clip.linked_video_clip_id:
                rows.append(('audio', track, clip))
    return rows


def _title_read(content, layer):
    """The look and entrance a title has now on the text card (``{}`` when they are what the sheet says)."""
    from . import text_presets as tp
    said = {}
    try:
        look = tp.look_of(content)
        entrances = [item['preset']['kind'] for item in content['doc'].get('animators') or ()
                     if item.get('preset') and not item['preset'].get('out')]
    except (KeyError, TypeError, ValueError):
        return said
    if look and look != cs.title_look(layer.get('style')):
        said['style'] = look
    if entrances and entrances[-1] != cs.title_anim(layer.get('anim')):
        said['anim'] = entrances[-1]
    return said


def read_back(project, sidecar) -> dict:
    """The sheet as the timeline now says it is: positions, trims, texts and new or removed clips."""
    sheet = copy.deepcopy({k: v for k, v in sidecar.items() if k != 'compiled'})
    compiled = (sidecar.get('compiled') or {}).get('clips') or {}
    fps = sheet.get('fps', 30)
    media = sheet.setdefault('media', {})
    assets = {asset.asset_id: asset for asset in project.media_pool}
    narration = narration_asset(project)
    linked_gain = {c.linked_video_clip_id: c.gain_db for t in project.audio_tracks for c in t.clips
                   if c.linked_video_clip_id}
    shots = {shot.get('id') or f's{n:02d}': shot for n, shot in enumerate(sheet.get('shots') or [], 1)}
    order = list(shots)
    starts = dict(((sidecar.get('compiled') or {}).get('shots') or {}))
    found = {shot_id: {'picture': [], 'layer': [], 'sound': []} for shot_id in order}
    manual = []
    for kind, track, clip in _clip_rows(project):
        record = compiled.get(clip.id)
        if record is None:
            if narration is not None and clip.asset_id == narration.asset_id:
                continue
            manual.append((kind, track, clip))
            continue
        if record['shot'] in found:
            found[record['shot']][{'picture': 'picture', 'layer': 'layer'}.get(record['role'], 'sound')].append(
                (record, track, clip))
    # where each shot starts now: its first picture clip, else where it was compiled
    now = {}
    for shot_id in order:
        pictures = sorted(found[shot_id]['picture'], key=lambda row: row[2].timeline_in_ms)
        was = starts.get(shot_id, [None, None])[0]
        now[shot_id] = pictures[0][2].timeline_in_ms if pictures else was
        shot = shots[shot_id]
        if pictures and was is not None and pictures[0][2].timeline_in_ms != was:
            delta = pictures[0][2].timeline_in_ms - was
            at = shot.get('at')
            if isinstance(at, str) and at.startswith(('cue:', 'quote:')):
                kind, _, value = at.partition(':')
                at = shot['at'] = {kind: value}
            if isinstance(at, dict):
                key = 'offset'
                at[key] = _seconds(cs.parse_time(at.get(key, 0), fps) + delta)
            else:
                shot['at'] = {'time': cs.format_time(pictures[0][2].timeline_in_ms)}
        if found[shot_id]['picture'] or any(r['role'] == 'picture' for r in compiled.values() if r['shot'] == shot_id):
            items = []
            written = shot.get('picture') or []
            for record, _track, clip in pictures:
                asset = assets.get(clip.asset_id)
                if record.get('kind') == 'placeholder' and asset is not None and asset.video_metadata.get('generator'):
                    layer = clip.effects.get('contentLayer') or {}
                    text = (layer.get('doc') or {}).get('text') or asset.display_name
                    length = clip.timeline_out_ms - clip.timeline_in_ms
                    asked = written[record['index']] if record['index'] < len(written) else {}
                    # A picture whose file is still missing stays as written, like an image layer below, unless a
                    # person gave the card another length or other words.
                    if asked.get('media') and text == cs.unopened_card(str(asked['media']).strip()):
                        item = dict(asked)
                        if length != record['end'] - record['start']:
                            item.pop('out', None)
                            item['dur'] = _seconds(length)
                        items.append(item)
                        continue
                    items.append({'placeholder': text, 'dur': _seconds(length)})
                    continue
                if asset is None:
                    continue
                gain = linked_gain.get(clip.id)
                audio = 'off' if not clip.audio_enabled or gain is None else 'duck' if gain <= -6 else 'full'
                item = {'media': _key_for(asset.canonical_source, media), 'in': cs.format_time(clip.source_in_ms),
                        'out': cs.format_time(clip.source_out_ms), 'audio': audio}
                if abs((clip.playback_rate or 1.) - 1.) > 1e-6:
                    item['speed'] = clip.playback_rate
                if clip.transform.opacity < .999:
                    item['opacity'] = round(clip.transform.opacity, 3)
                if clip.transform.fit_mode != 'cover':              # 'cover' is what a sheet without fit means
                    item['fit'] = clip.transform.fit_mode
                if audio != 'off' and gain is not None and gain not in (0., cs.DUCK_DB):
                    item['gain'] = gain
                items.append(item)
            shot['picture'] = items
    for shot_id in order:
        shot = shots[shot_id]
        start = now[shot_id] if now[shot_id] is not None else 0
        layers = list(shot.get('layers') or [])
        kept = []
        for record, _track, clip in sorted(found[shot_id]['layer'], key=lambda row: row[0]['index']):
            index = record['index']
            if index >= len(layers):
                continue
            layer = dict(layers[index])
            if clip.timeline_in_ms != record['start'] or clip.timeline_out_ms != record['end']:
                layer['at'] = _seconds(clip.timeline_in_ms - start)
                layer['dur'] = _seconds(clip.timeline_out_ms - clip.timeline_in_ms)
            content = clip.effects.get('contentLayer') or {}
            text = (content.get('doc') or {}).get('text')
            if layer.get('kind') in ('title', 'placeholder') and text:
                layer['text'] = text
            if layer.get('kind') == 'title' and content.get('doc'):
                layer.update(_title_read(content, layer))
            asset = assets.get(clip.asset_id)
            # An image whose file is still missing is on the timeline as a card: it stays as written, so that it is
            # still asked for and shows once the file is there. A card a person gave a file reads as that file.
            waiting = (record.get('kind') == 'placeholder' and asset is not None
                       and asset.video_metadata.get('generator'))
            if layer.get('kind') == 'image' and asset is not None and not waiting:
                layer['media'] = _key_for(asset.canonical_source, media)
                layer['pos'] = [round(clip.transform.position_x, 4), round(clip.transform.position_y, 4)]
                layer['scale'] = round(clip.transform.scale_x, 4)
                if clip.source_in_ms:
                    layer['in'] = cs.format_time(clip.source_in_ms)
            kept.append(layer)
        shot['layers'] = kept
        sounds = list(shot.get('sounds') or [])
        placed = {record['index']: clip for record, _track, clip in found[shot_id]['sound'] if record['role'] == 'sound'}
        # A sound with no file yet was never put on the timeline: it stays as written. One that was put there and is
        # gone now was removed by a person.
        ever = {r['index'] for r in compiled.values() if r['shot'] == shot_id and r['role'] == 'sound'}
        shot['sounds'] = [dict(item, at=_seconds(placed[index].timeline_in_ms - start), gain=placed[index].gain_db)
                          if index in placed else item
                          for index, item in enumerate(sounds) if index in placed or index not in ever]
    spans = sorted((now[s], s) for s in order if now[s] is not None)
    for kind, track, clip in manual:
        owner = next((s for start, s in reversed(spans) if start <= clip.timeline_in_ms), order[0] if order else None)
        if owner is None:
            continue
        shot, start = shots[owner], now[owner] or 0
        asset = assets.get(clip.asset_id)
        if asset is None:
            continue
        if kind == 'audio':
            shot.setdefault('sounds', []).append({'media': _key_for(asset.canonical_source, media),
                                                  'at': _seconds(clip.timeline_in_ms - start), 'gain': clip.gain_db,
                                                  'origin': 'manual'})
            continue
        generator = (asset.video_metadata or {}).get('generator') or {}
        layer = {'at': _seconds(clip.timeline_in_ms - start), 'dur': _seconds(clip.timeline_out_ms - clip.timeline_in_ms),
                 'origin': 'manual', 'track': track.name}
        if generator.get('kind') == 'text':
            content = clip.effects.get('contentLayer') or {}
            layer.update(kind='title', text=(content.get('doc') or {}).get('text') or '')
            if content.get('doc'):
                layer.update(_title_read(content, {}))
        elif generator.get('kind') == 'shape':
            layer.update(kind='box', rect=[.25, .25, .5, .5])
        elif generator:
            continue
        elif track.name == VIDEO_TRACKS['picture']:
            shot.setdefault('picture', []).append({'media': _key_for(asset.canonical_source, media),
                                                   'in': cs.format_time(clip.source_in_ms),
                                                   'out': cs.format_time(clip.source_out_ms), 'origin': 'manual'})
            continue
        else:
            layer.update(kind='image', media=_key_for(asset.canonical_source, media),
                         pos=[round(clip.transform.position_x, 4), round(clip.transform.position_y, 4)],
                         scale=round(clip.transform.scale_x, 4))
        shot.setdefault('layers', []).append(layer)
    # narration: what of the recording is no longer on the timeline
    spans_now = narration_spans(project)
    if narration is not None and spans_now:
        kept = sorted((a, b) for a, b, _t, _r in spans_now)
        gaps, cursor = [], 0
        for a, b in kept:
            if a > cursor + 20:
                gaps.append((cursor, a))
            cursor = max(cursor, b)
        if narration.duration_ms and narration.duration_ms > cursor + 20:
            gaps.append((cursor, narration.duration_ms))
        made = ((sidecar.get('compiled') or {}).get('drops') or [])

        def why(a, b):
            reasons = [row[2] for row in made if row[2] and min(b, row[1]) - max(a, row[0]) > 0]
            return '；'.join(dict.fromkeys(reasons))

        sheet['narration'] = {'drop': [{'vo_from': cs.format_time(a), 'vo_to': cs.format_time(b), 'why': why(a, b)}
                                       for a, b in gaps]}
    sheet['shots'] = [shots[s] for s in order]
    return sheet


def timeline_table(project, sidecar=None) -> str:
    """The timeline as text for an AI to read: narration, then each shot with what is on it."""
    compiled = ((sidecar or {}).get('compiled') or {}).get('clips') or {}
    media = (sidecar or {}).get('media') or {}
    names = {}
    for key, entry in media.items():
        names[same_file(entry if isinstance(entry, str) else entry.get('path', ''))] = key
    assets = {asset.asset_id: asset for asset in project.media_pool}
    narration = narration_asset(project)
    spans = narration_spans(project)
    end = max([narration_end(project)] + [c.timeline_out_ms for _k, _t, c in _clip_rows(project)])
    lines = [f'# 时间轴  片长 {cs.format_time(end)}  字幕 {len(project.cues)} 句']
    if narration is not None and spans:
        kept = sum(b - a for a, b, _t, _r in spans)
        lines.append(f'旁白：{narration.display_name}，用了 {kept / 1000:.1f} 秒 / 原长 {narration.duration_ms / 1000:.1f} 秒，'
                     f'{len(spans)} 段')
    shots = ((sidecar or {}).get('compiled') or {}).get('shots') or {}
    by_shot = {}
    for kind, track, clip in _clip_rows(project):
        if narration is not None and clip.asset_id == narration.asset_id:
            continue
        record = compiled.get(clip.id)
        owner = record['shot'] if record else None
        if owner is None:
            owner = next((s for s, (a, b) in sorted(shots.items(), key=lambda kv: kv[1][0])
                          if a <= clip.timeline_in_ms < b), '（未归镜）')
        by_shot.setdefault(owner, []).append((clip.timeline_in_ms, kind, track, clip, record))
    order = sorted(by_shot, key=lambda s: shots.get(s, [10 ** 12])[0])
    linked_gain = {c.linked_video_clip_id: c.gain_db for t in project.audio_tracks for c in t.clips
                   if c.linked_video_clip_id}
    for shot_id in order:
        rows = sorted(by_shot[shot_id], key=lambda row: (row[0], row[2].name))
        start = shots.get(shot_id, [rows[0][0], rows[-1][3].timeline_out_ms])[0]
        stop = shots.get(shot_id, [None, max(r[3].timeline_out_ms for r in rows)])[1]
        # a caption whose start a frame-snapped shot boundary passes by a millisecond still belongs to that shot
        said = ''.join(c.text for c in sorted(project.cues, key=lambda c: c.start_ms)
                       if start <= c.start_ms + 20 < stop)
        lines.append(f'\n## {shot_id}  {cs.format_time(start)}–{cs.format_time(stop)}  「{said[:80]}{"…" if len(said) > 80 else ""}」')
        for timeline_in, kind, track, clip, record in rows:
            asset = assets.get(clip.asset_id)
            label = asset.display_name if asset else clip.asset_id
            key = names.get(same_file(asset.canonical_source)) if asset else None
            span = f'{cs.format_time(clip.timeline_in_ms)}–{cs.format_time(clip.timeline_out_ms)}'
            text = ((getattr(clip, 'effects', {}) or {}).get('contentLayer') or {}).get('doc', {}).get('text')
            origin = '' if record else '  [人加的]'
            if text:
                lines.append(f'  {track.name}  {span}  “{text[:60]}”{origin}')
            elif kind == 'audio':
                lines.append(f'  {track.name}  {span}  {key or label}  {clip.gain_db:+.0f} dB{origin}')
            else:
                gain = linked_gain.get(clip.id)
                sound = '原声关' if not clip.audio_enabled or gain is None else f'原声 {gain:+.0f} dB'
                lines.append(f'  {track.name}  {span}  {key or label} 源 {cs.format_time(clip.source_in_ms)}–'
                             f'{cs.format_time(clip.source_out_ms)}  {sound}{origin}')
    return '\n'.join(lines) + '\n'


def transcript_table(project) -> str:
    """Captions with their timeline times and where they are in the recording, one per line."""
    spans = narration_spans(project)
    lines = ['# 字幕（编号  时间轴  配音文件里的时间  文字）']
    for cue in sorted(project.cues, key=lambda c: c.start_ms):
        source = _to_source(spans, cue.start_ms)
        where = cs.format_time(source) if source is not None else '—'
        lines.append(f'{cue.id}\t{cs.format_time(cue.start_ms)}–{cs.format_time(cue.end_ms)}\t{where}\t{cue.text}')
    return '\n'.join(lines) + '\n'


def track_named(project, name) -> VideoTrack | None:
    return next((t for t in project.video_tracks if t.name == name), None)
