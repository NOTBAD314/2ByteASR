"""把 AI 剪辑稿编到工程的时间轴上，再从时间轴读回（2026-12-13）。

格式见 ``cut_sheet``。编译分两步，在工作台里合成一步撤销：

1. 配音：``narration.drop`` 要删的段，用工作台原生的波纹删除（``ripple_ranges_command``）删掉，
   字幕和其他轨道跟着前移。旁白是工程的主素材，在 V1。
   删之前先看有没有切到人加的片段（``cut_ripple``），有就不删；独立的声音跟着前移。
2. 画面：按 ``cut_sheet.layout`` 排出每个条目的位置，和上一次的比，只改变了的那几个（``cut_update``），
   放在「画面」「图片」「字卡」三条视频轨和「音效」「配乐」音频轨上（``media_graph_command``，一步）。
   PV 原声是画面片段自带的声音，``duck`` 压低 16 dB。字卡、方框、占位卡是工作台自己的文字图层和形状图层，
   人可以直接改字改样式；占位卡在素材池里叫「待替换：…」，换成真素材就行。

哪个片段是 AI 放的、放的时候是什么值，记在工程里的总表（``edit_ledger``），剪辑稿也存一份在里面。
工程旁边的 ``<工程名>.aicut.json`` 是同一份剪辑稿，加上 ``compiled``：哪个片段是哪一镜的什么（给旧版本看）。
``read_back`` 把人在 AI 的片段上改过的地方读回剪辑稿；人自己加的片段不进剪辑稿，用 ``user_clips`` 单独列出来。
``timeline_table`` 把时间轴写成一张文字表给 AI 看，比整份工程 JSON 小得多。
"""
from __future__ import annotations

import json
import math
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

from ..projects.studio_project import SubtitleProject, VideoTrack
from . import ai_review, cut_sheet as cs, edit_ledger as el
from .studio_media_commands import detached

SIDECAR_SUFFIX = '.aicut.json'
VIDEO_TRACKS = {'picture': '画面', 'image': '图片', 'title': '字卡'}
AUDIO_TRACKS = {'sound': '音效', 'music': '配乐'}
NARRATION_NAME = '旁白'
STILL_MS = 3000                 # a still picture's nominal length in the pool, as the media pool gives it
CLEAR_MS = 20                   # less than this of the recording is an edge that was rounded, not a gap or a cut line
SLIP_MS = 100                   # how far apart an AI may write the same moment of the recording
MOST_NAMED = 6                  # captions of one cut, or cuts, that one line names
_STEM = re.compile(r'[^A-Za-z0-9_\-]+')


def sidecar_path(project_path) -> Path:
    path = Path(project_path)
    return path.with_name(path.stem + SIDECAR_SUFFIX)


def _load_sidecar(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8')) if Path(path).is_file() else None
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def last_sheet(project, table, sidecar, *, base_dir=None):
    """The sheet the timeline was last laid out from, None before the first one: the file beside the project, or the
    copy in the project's own ``table`` when the file is gone or speaks of clips that are not here (another save of the
    project). Clips a released version made are taken into ``table`` first."""
    if sidecar:
        from .cut_update import adopt
        adopt(project, table, sidecar, base_dir=base_dir)
        known = ai_clips(project, table).keys() | {item['id'] for item in table['objects'].values()}
        made = (sidecar.get('compiled') or {}).get('clips') or {}
        if table['sheet'] is None or made.keys() <= known:
            return sidecar
    return table['sheet']


def saved_sheet(project, project_path):
    """``last_sheet`` of a project at ``project_path``, for reading."""
    path = sidecar_path(project_path)
    return last_sheet(project, el.read(project), _load_sidecar(path), base_dir=path.parent)


# ---------------------------------------------------------------- whose a clip is

def timeline_clips(project) -> list:
    """``[('video' or 'audio', track, clip)]`` of everything on the timeline; a picture's own sound is part of it."""
    return [('video', track, clip) for track in project.video_tracks for clip in track.clips] + [
        ('audio', track, clip) for track in project.audio_tracks for clip in track.clips if not clip.linked_video_clip_id]


def ai_clips(project, table) -> dict:
    """``{clip id: its key in the table}`` of what the AI put on the timeline and what was razored from it."""
    from .studio_edit_sequence import sequence_of
    lineage = sequence_of(project).segment_lineage
    keys = {item['id']: key for key, item in table['objects'].items() if item['kind'] != 'transition'}
    found = {}
    for _kind, _track, clip in timeline_clips(project):
        key = next((keys[identity] for identity in (clip.id, *lineage.get(clip.id, ())) if identity in keys), None)
        if key is not None:
            found[clip.id] = key
    return found


def recording_pieces(project, table=None) -> list:
    """The rows of ``timeline_clips`` that are the recording itself: on the main picture track, and its own sound
    beside that. A replay of it that the AI or a person put elsewhere is not."""
    from .studio_media_pool import primary_video_track_id
    asset = narration_asset(project)
    if asset is None:
        return []
    ours = ai_clips(project, el.read(project) if table is None else table)
    same = [row for row in timeline_clips(project) if row[2].asset_id == asset.asset_id and row[2].id not in ours]
    main = primary_video_track_id(project)
    films = [row for row in same if row[0] == 'video']
    films = [row for row in films if row[1].id == main] or films
    sounds = [row for row in same if row[0] == 'audio']
    if films:
        spans = _spans(films)
        there = [el.to_source(spans, clip.timeline_in_ms) for _kind, _track, clip in sounds]
        sounds = [row for row, source in zip(sounds, there)
                  if source is not None and abs(source - row[2].source_in_ms) <= el.SLACK_MS]
    return films + sounds


def clip_name(clip, asset) -> str:
    """What a clip is called when it is mentioned: a title's first line, else its file."""
    text = (((getattr(clip, 'effects', None) or {}).get('contentLayer') or {}).get('doc') or {}).get('text')
    if text and str(text).strip():
        return str(text).strip().splitlines()[0][:40]
    return asset.display_name if asset is not None else clip.asset_id


def _shot_times(project, sheet, base_dir=None) -> dict:
    """``{shot id: where it begins}`` on the captions as they are; empty when the sheet no longer fits them."""
    if not sheet:
        return {}
    try:
        return cs.shot_starts(cs.clean(sheet, base_dir=base_dir), project.cues)
    except cs.CutSheetError:
        return {}


def _shot_at(starts, ms) -> str:
    return next((shot for start, shot in sorted(((start, shot) for shot, start in starts.items()), reverse=True)
                 if start <= ms), '')


EVERYWHERE = -math.inf, math.inf


def _within(stretch, start_ms, end_ms) -> bool:
    return start_ms < stretch[1] and end_ms > stretch[0]


def user_clips(project, ledger, stretch=EVERYWHERE) -> list:
    """What a person put on the timeline, for the AI to read and work around; it is never part of the sheet.
    ``stretch``: ``(from, to)`` in ms, to read a part of a long film."""
    ours = ai_clips(project, ledger)
    recording = {clip.id for _kind, _track, clip in recording_pieces(project, ledger)}
    assets, starts = {asset.asset_id: asset for asset in project.media_pool}, _shot_times(project, ledger['sheet'])
    found = []
    for kind, track, clip in timeline_clips(project):
        if clip.id in ours or clip.id in recording or not _within(stretch, clip.timeline_in_ms, clip.timeline_out_ms):
            continue
        asset = assets.get(clip.asset_id)
        made = _generator_of(asset).get('kind')
        sort = 'sound' if kind == 'audio' else made or ('image' if asset is not None and is_still(asset.canonical_source)
                                                        else 'video')
        found.append({'id': clip.id, 'track': track.name, 'kind': sort, 'start_s': _seconds(clip.timeline_in_ms),
                      'end_s': _seconds(clip.timeline_out_ms), 'name': clip_name(clip, asset),
                      'near': _shot_at(starts, clip.timeline_in_ms)})
    return sorted(found, key=lambda row: row['start_s'])


def hand_changes(project, ledger) -> dict:
    """``{item key: what a person did to it}`` for the sheet's items, told to the AI."""
    state = el.capture(project, ledger)
    found = {key: el.hand(state, item) for key, item in ledger['objects'].items() if cs.is_item_key(key)}
    return {key: el.told(names, who='用户') for key, names in found.items() if names}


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


def _spans(rows) -> list:
    return sorted(((clip.source_in_ms, clip.source_out_ms, clip.timeline_in_ms, clip.playback_rate or 1.)
                   for _kind, _track, clip in rows), key=lambda piece: piece[2])


def narration_spans(project, table=None):
    """``[(source_in, source_out, timeline_in, rate)]`` of the narration's pieces on the timeline, in order.
    ``table``: the AI's, when it is not the one in the project."""
    rows = recording_pieces(project, table)
    return _spans([row for row in rows if row[0] == 'video'] or rows)


def _to_source(spans, timeline_ms):
    for source_in, source_out, timeline_in, rate in spans:
        length = (source_out - source_in) / rate
        if timeline_in <= timeline_ms <= timeline_in + length:
            return source_in + (timeline_ms - timeline_in) * rate
    return None


def narration_end(project, table=None) -> int:
    spans = narration_spans(project, table)
    return max((t + round((b - a) / r) for a, b, t, r in spans), default=0)


def _in_recording(spans, start, end) -> tuple:
    """A stretch of the timeline in recording time. Where pieces meet, it starts with the later one."""
    return el.to_source(spans, start), _to_source(spans, end)


def _still_there(drop, cues, spans) -> list:
    """The parts of the timeline one ``narration.drop`` names; none when they are gone with an earlier cut."""
    if 'cues' in drop:
        first, last = (cues.get(cue_id) for cue_id in drop['cues'])
        if first is None or last is None:
            return []
        return [(min(first.start_ms, last.start_ms), max(first.end_ms, last.end_ms))]
    found = []
    for source_in, source_out, timeline_in, rate in spans:
        start, end = max(source_in, drop['vo_from']), min(source_out, drop['vo_to'])
        if end > start:
            found.append((timeline_in + round((start - source_in) / rate), timeline_in + round((end - source_in) / rate)))
    return found


def drop_records(project, sheet, table=None) -> list:
    """``[(timeline start, timeline end, why, first and last caption or None)]`` the sheet's ``narration.drop`` still
    wants removed."""
    spans, cues = narration_spans(project, table), {str(cue.id): cue for cue in project.cues}
    wanted = [(start, end, drop['why'], drop.get('cues')) for drop in sheet['narration']['drop']
              for start, end in _still_there(drop, cues, spans)]
    return sorted(wanted, key=lambda row: row[:3])


def _in_drop(drop, whole) -> bool:
    """Whether a ``narration.drop`` names the captions ``whole`` does, or times within its."""
    if 'vo_from' in drop and 'vo_from' in whole:
        return whole['vo_from'] - SLIP_MS <= drop['vo_from'] and drop['vo_to'] <= whole['vo_to'] + SLIP_MS
    return drop.get('cues') is not None and drop.get('cues') == whole.get('cues')


def _same_drop(first, second) -> bool:
    return _in_drop(first, second) and _in_drop(second, first)


def _outside(piece, others) -> list:
    """What is left of a stretch ``(start, end)`` outside ``others``."""
    left = [piece]
    for start, end in others:
        left = [part for a, b in left for part in ((a, min(b, start)), (max(a, end), b)) if part[1] > part[0]]
    return left


def _drop_warnings(project, sheet, table, last, who) -> list:
    """What cutting does not do: an entry of ``narration.drop`` that finds nothing, when it is not simply left from the
    ``last`` sheet, and a stretch cut before that is no longer listed, which no sheet brings back."""
    recording, spans, cues = narration_asset(project), narration_spans(project, table), {str(c.id): c for c in project.cues}
    if recording is None or not spans:
        return []
    drops, before = sheet['narration']['drop'], cs.drops_of(last or {})
    made = [{'vo_from': row[0], 'vo_to': row[1], 'why': row[2], 'cues': row[3] if len(row) > 3 else None}
            for row in ((last or {}).get('compiled') or {}).get('drops') or ()]
    known = [*before, *made, *({'vo_from': start, 'vo_to': end} for start, end in _gaps(spans, recording.duration_ms))]
    named = [drop['cues'] for drop in drops if 'cues' in drop]
    listed = [drop for drop in (*drops, *(cut for cut in made if cut['cues'] in named)) if 'vo_from' in drop]
    shortened = [old for old in (*before, *made) if not any(_same_drop(old, drop) for drop in (*drops, *listed))]
    say, lines = cs.short_time, []
    for number, drop in enumerate(drops, 1):
        if _still_there(drop, cues, spans) or any(_same_drop(drop, old) for old in known) or any(
                _in_drop(drop, old) for old in shortened):
            continue
        if 'cues' in drop:
            missing = [cue_id for cue_id in dict.fromkeys(drop['cues']) if cue_id not in cues]
            lines.append(f'narration.drop 第 {number} 条什么都没删：字幕里没有第 {"、".join(missing)} 句，可能以前已经删掉')
            continue
        start, end = drop['vo_from'], drop['vo_to']
        there = _in_recording(spans, start, end)
        lines.append(f'narration.drop 第 {number} 条什么都没删：录像里的 {say(start)}–{say(end)} 已经不在时间轴上。'
                     'vo_from、vo_to 是录像里的时间' + (
                         '' if None in there else
                         f'；如果你要删的是时间轴上的 {say(start)}–{say(end)}，那是录像里的 {say(there[0])}–{say(there[1])}'))
    unsure = any(drop['cues'] in named for drop in before if 'cues' in drop)        # an older file does not say whose it is
    known, lost = [(drop['vo_from'], drop['vo_to']) for drop in listed] + [(a, b) for a, b, _at, _rate in spans], []
    for cut in sorted([*made, *(drop for drop in before if 'vo_from' in drop)], key=lambda cut: cut['vo_from']):
        if 'cues' in cut and cut['cues'] is None and unsure:
            continue
        whole = cut['vo_from'], min(cut['vo_to'], recording.duration_ms or cut['vo_to'])
        for start, end in _outside(whole, known):
            if end - start > 2 * SLIP_MS:
                known.append((start, end))
                lost.append(f'{say(start)}–{say(end)}' + (f'（{cut["why"]}）' if cut['why'] else ''))
    if lost:
        lines.append(f'录像里的 {"、".join(lost[:MOST_NAMED])}{f" 等 {len(lost)} 段" if len(lost) > MOST_NAMED else ""} 以前已经删掉，'
                     '这份剪辑稿不再写它，但剪辑稿放不回来：只能按 Ctrl+Z 退回到删之前'
                     + ('。请告诉用户' if who == '用户' else ''))
    return lines


def _covers_itself(project, lay, spans) -> list:
    """A warning when the sheet lays the recording full-screen over the same part of itself: ``spans``, its pieces on
    the main track once the cuts are made. A replay of another moment is what a picture is for."""
    from .studio_media_pool import asset_has_video
    recording, over = narration_asset(project), []
    if recording is None or not asset_has_video(recording):
        return []
    files, film = {}, same_file(recording.canonical_source)
    for spot in lay.placements:
        if spot.role != 'picture' or not spot.media or spot.speed != 1 or spot.item.get('opacity', 1.) < 1:
            continue
        if files.setdefault(spot.media, same_file(lay.sheet['media'][spot.media]['path'])) != film:
            continue
        under = 0
        for source_in, source_out, timeline_in, rate in spans:
            start = source_in + max(0, spot.start_ms - timeline_in) * rate
            end = min(source_out, source_in + (spot.end_ms - timeline_in) * rate)
            under += max(0, min(end, spot.source_out_ms) - max(start, spot.source_in_ms))
        if under * 2 >= spot.source_out_ms - spot.source_in_ms:
            over.append(spot.shot)
    return [f'镜头 {"、".join(dict.fromkeys(over))} 的画面就是这部片自己的录像，满屏盖在主录像的同一段上：删掉的地方会重新看到，'
            '放在主录像上的运镜和效果看不到。主录像留在原位就行，去掉这个 picture；重放别的时刻才写'] if over else []


def drop_ranges(project, sheet, table=None) -> list:
    """Timeline ranges the sheet's ``narration.drop`` still wants removed, merged and in order."""
    merged = []
    for start, end, *_said in drop_records(project, sheet, table):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        elif end > start:
            merged.append((start, end))
    return merged


def cut_narration(project, sheet, ranges, writing) -> tuple:
    """Cut the narration as the sheet says, with its captions, what lies on it and the sounds after it:
    ``([[vo_from, vo_to, why, captions]], names of the AI's sounds that went with it)``.

    The first says, in recording time, what is being cut and why, so that reading back can give a cut its reason again
    after the captions that named it are gone; the captions are there when the sheet named it by them. Each cut is a row
    of its own in the table, taken back with Ctrl+Z only."""
    from .cut_ripple import after_cut, cut_out
    spans, drops, records = narration_spans(project, writing.table), drop_records(project, sheet, writing.table), []
    for start, end, why, captions in drops:
        source = _in_recording(spans, start, end)
        if None not in source:
            records.append([round(source[0]), round(source[1]), why, *([captions] if captions else [])])
    gone = cut_out(project, ranges, writing, label='AI 剪辑：删掉配音里不要的段', sounds_label='AI 剪辑：声音跟着删段前移')
    rows = []
    for start, end, why, _captions in drops:
        at = after_cut(start, ranges)
        rows.append(dict(what=f'删掉 {cs.short_time(start)}–{cs.short_time(end)}（{(end - start) / 1000:.1f} 秒）', why=why,
                         about='cut', span=(at, at), fixed=True))
    writing.note_each(rows)
    return records, gone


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
    kept: list = field(default_factory=list)        # not changed, because a person had
    removed: list = field(default_factory=list)     # taken off the timeline
    review: list = field(default_factory=list)      # changed, and worth a look
    sheet: dict = field(default_factory=dict)       # as applied: with the ids, without ``compiled``
    who: str = '你'                                 # the person, in what is said here: 用户 to the AI

    def summary(self) -> str:
        lines = [f'{self.shots} 镜、{self.clips} 个片段，片长 {cs.format_time(self.end_ms)}']
        if self.dropped_ms:
            lines.append(f'配音删掉 {self.dropped_ms / 1000:.1f} 秒')
        if self.missing:
            names = sorted({what for _shot, what in self.missing})
            lines.append(f'待替换素材 {len(names)} 项：' + '、'.join(names[:12]) + ('…' if len(names) > 12 else ''))
        for words, listed in ((f'{self.who}改过、没有动的', self.kept), ('拿掉的', self.removed),
                              ('要再看一眼的', self.review)):
            if listed:
                lines.append(f'{words} {len(listed)} 处：' + '；'.join(listed[:12]) + ('…' if len(listed) > 12 else ''))
        lines.extend(self.warnings[:20])
        return '\n'.join(lines)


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


# ---------------------------------------------------------------- whole compile

def laid_out(project, raw_sheet, table, *, base_dir=None, ranges=()):
    """A sheet on the captions as they are now, each place where a cut of ``ranges`` will move it; None when it no
    longer fits, because a caption it hangs on is gone."""
    from .cut_ripple import after_cut
    try:
        sheet = cs.clean(raw_sheet, base_dir=base_dir)
        lay = cs.layout(sheet, project.cues, durations=durations_of(sheet, probe_media(sheet)),
                        narration_end_ms=narration_end(project, table))
    except cs.CutSheetError:
        return None
    for spot in lay.placements:
        spot.start_ms, spot.end_ms = after_cut(spot.start_ms, ranges), after_cut(spot.end_ms, ranges)
    return lay


def _named(asked, raw, table) -> list:
    """The items and shots a person named, checked: a name that means nothing here is an error, not a silent no."""
    keys = list(dict.fromkeys([*cs.item_keys(raw), *(key for key in table['objects'] if cs.is_item_key(key))]))
    shots = list(dict.fromkeys(key.partition('/')[0] for key in keys))
    asked = [str(name) for name in asked or ()]
    unknown = [name for name in asked if name not in keys and name not in shots]
    if unknown:
        raise cs.CutSheetError([f'asked 里的「{"」「".join(unknown)}」不是这份剪辑稿的条目；能写镜头：{"、".join(shots)}；'
                                f'或条目：{"、".join(keys)}'])
    return asked


def _check_shots(raw, last) -> None:
    """A sheet without shots only cuts. Where there are shots already it was meant as an addition, and would take
    everything they put on the timeline away."""
    laid = [shot for shot in (last or {}).get('shots') or () if any(shot.get(name) for name in ('picture', 'layers', 'sounds'))]
    if laid and not raw['shots']:
        raise cs.CutSheetError([f'这份剪辑稿没有 shots，照它做会拿掉现在的 {len(laid)} 镜。每次都要交完整的一份：'
                                '在现在的剪辑稿（get_cut_context 的 sheet）上改，再整份交回来'])


def compile_with(project, raw_sheet, push, *, base_dir=None, generated_dir=None, previous=None, asked=(),
                 who='你') -> Report:
    """Cut the narration, then bring the picture up to the sheet. ``push(command)`` runs each step: ``QUndoStack.push``
    inside a macro in the Studio (one Ctrl+Z), ``command.redo()`` on the command line. The picture step is built after
    the narration step has run, because the shots follow the captions.

    ``previous``: the sheet's file beside the project. ``asked``: items (``s01/layer/l1``) and shots (``s01``) a person
    named, whose own changes may be overwritten. ``who``: what the report calls that person."""
    from .cut_update import timed_effects, update
    from .edit_ledger_commands import Writing
    from .studio_edit_sequence import timeline_duration_ms
    from .studio_media_commands import media_graph_command
    # What goes into the project is what the file beside it will say: words out of ``tr()`` in the conversation
    # are no plain text, and the step was refused for them.
    raw_sheet = json.loads(json.dumps(raw_sheet, ensure_ascii=False))
    writing = Writing(project, push, who)
    table = writing.table
    last = last_sheet(project, table, previous, base_dir=base_dir)
    writing.state = el.capture(project, table)          # clips taken over just now are the AI's
    used = [*table['objects'], *(key for row in table['unwanted'] for key in row.get('keys') or ())]
    raw, warnings = cs.with_ids({key: value for key, value in raw_sheet.items() if key != 'compiled'}, last, taken=used)
    sheet = cs.clean(raw, base_dir=base_dir)
    _check_shots(raw, last)
    asked = _named(asked, raw, table)
    warnings += cs.unknown_fields(raw) + _drop_warnings(project, sheet, table, last, who)
    ranges, records, gone, end = drop_ranges(project, sheet, table), [], [], narration_end(project, table)
    before = shown = None
    if last:
        before = laid_out(project, cs.with_ids(last, table['sheet'])[0], table, base_dir=base_dir, ranges=ranges)
        shown = laid_out(project, _read_back(project, last, table, base_dir), table, base_dir=base_dir, ranges=ranges)
    dressed = timed_effects(writing.state, table)
    if ranges:
        records, gone = cut_narration(project, sheet, ranges, writing)
    lost = [key for key in dressed if key not in table['objects']]
    dropped = end - narration_end(project, table)
    identities = probe_media(sheet)
    lay = cs.layout(sheet, project.cues, durations=durations_of(sheet, identities),
                    narration_end_ms=narration_end(project, table))
    warnings += _covers_itself(project, lay, narration_spans(project, table))
    holder = {}

    def mutate(working):
        holder['done'] = update(working, sheet, lay, before, identities, table, asked=asked, generated_dir=generated_dir,
                                shown=shown, loose=math.ceil(1000 / sheet['fps']) if ranges else 0, who=who)

    push(media_graph_command(project, 'AI 剪辑：按剪辑稿放画面', mutate))
    done = holder['done']
    writing.note_each(done.rows)
    writing.close(sheet=raw)
    return Report(shots=len(lay.shots), clips=len(done.clips), end_ms=timeline_duration_ms(project), dropped_ms=dropped, who=who,
                  warnings=[*lay.warnings, *warnings], missing=list(lay.missing), kept=done.kept,
                  removed=[f'{name}：跟着删段一起去掉了' for name in gone] + done.removed,
                  review=[f'{key}：原来的片段跟着删段没了，新放的一份没有以前加上的效果' for key in lost] + done.review,
                  sheet=raw,
                  compiled={'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'fps': sheet['fps'],
                            'shots': {shot_id: [start, stop] for shot_id, start, stop in lay.shots},
                            'clips': done.clips, 'drops': merged_drops(previous, records)})


def compile_now(project, raw_sheet, *, base_dir=None, generated_dir=None, previous=None, asked=()) -> Report:
    """Cut the narration and place the picture straight away (command line; no undo stack)."""
    return compile_with(project, raw_sheet, lambda command: command.redo(), base_dir=base_dir,
                        generated_dir=generated_dir, previous=previous, asked=asked)


def apply_on_stack(project, raw_sheet, project_path, stack, label='AI 剪辑', asked=(), who='你') -> Report:
    """Compile onto an open project as one undo macro on ``stack`` (a ``QUndoStack``) and save the sheet
    next to the project. On failure the half-made macro is undone and dropped, and nothing is saved."""
    from .cut_ripple import in_the_way
    from ..studio.rehearsal import one_step
    from .edit_ledger_commands import NEWER
    if el.newer(project):
        raise ValueError(NEWER)
    sidecar = sidecar_path(project_path)
    before, previous = sidecar.read_bytes() if sidecar.is_file() else None, _load_sidecar(sidecar)
    if stack.canRedo():             # the first push ends that, so what would be refused is refused before it
        found, table = preview(project, raw_sheet, base_dir=sidecar.parent, previous=previous, asked=asked, who=who), el.read(project)
        _named(asked, found.sheet, table)
        if found.locked:
            raise ai_review.Locked(found.locked)
        problems = in_the_way(project, drop_ranges(project, found.sheet, table), table)
        if problems:
            raise cs.CutSheetError(problems)
    try:
        with one_step(stack, project, label) as step:
            report = compile_with(step.project, raw_sheet, step.push, base_dir=sidecar.parent,
                                  generated_dir=Path(project_path).parent / 'generated-media',
                                  previous=previous, asked=asked, who=who)
            write_sidecar(sidecar, report.sheet, report)
            step.push(_sidecar_command(sidecar, before, sidecar.read_bytes()))
    except BaseException:
        if before is None:
            sidecar.unlink(missing_ok=True)
        elif sidecar.is_file() and sidecar.read_bytes() != before:
            sidecar.write_bytes(before)
        raise
    return report


def _sidecar_command(path, before, after):
    """The sheet file as part of the apply's undo step: Ctrl+Z puts the sheet that matched the old timeline
    back (or removes it), so reading the timeline back afterwards does not take the undone clips for clips a
    person deleted. The file is already written when this is pushed."""
    from PySide6.QtGui import QUndoCommand

    def show(undone):
        content = before if undone else after
        if content is None:
            path.unlink(missing_ok=True)
        elif not path.is_file() or path.read_bytes() != content:
            path.write_bytes(content)

    class SheetFile(QUndoCommand):
        def __init__(self):
            super().__init__('剪辑稿')

        def on_screen(self):
            return show

        def redo(self):
            if (write := self.on_screen()) is not None:
                write(False)

        def undo(self):
            show(True)

    return SheetFile()


@dataclass
class Preview:
    report: Report
    shots: list                 # [(shot id, start, end, reason, quote, picture text)]
    placements: list = field(default_factory=list)      # cs.Placement: what each shot puts on the timeline
    sheet: dict = field(default_factory=dict)           # the sheet after cs.clean
    cuts: list = field(default_factory=list)            # one line for each stretch still to be cut
    locked: str = ''                                    # why applying it is refused: a person locked what it would change

    def table(self) -> str:
        lines = [self.report.summary(), '']
        if self.cuts:
            lines += [f'要删 {len(self.cuts)} 段（现在时间轴上的时间；括号里是录像里的时间）：', *self.cuts, '']
        for shot_id, start, end, reason, quote, picture in self.shots:
            lines.append(f'{shot_id}  {cs.format_time(start)}–{cs.format_time(end)}  {reason}')
            if quote:
                lines.append(f'      「{quote}」')
            if picture:
                lines.append(f'      {picture}')
        return '\n'.join(lines)


def _cuts_said(project, sheet, table, ranges) -> list:
    """Each stretch still to be cut in both times, with the captions it removes or shortens."""
    spans, lines = narration_spans(project, table), []
    cues = sorted(project.cues, key=lambda cue: cue.start_ms)

    def named(found):
        return '、'.join(f'{cue.id}「{" ".join(str(cue.text).split())[:16]}」' for cue in found[:MOST_NAMED]) + (
            f' 等 {len(found)} 句' if len(found) > MOST_NAMED else '')
    for start, end, why, _captions in drop_records(project, sheet, table):
        hit = [cue for cue in cues if min(end, cue.end_ms) - max(start, cue.start_ms) > CLEAR_MS]
        whole = [cue for cue in hit if any(a <= cue.start_ms + CLEAR_MS and cue.end_ms - CLEAR_MS <= b for a, b in ranges)]
        short = [cue for cue in hit if cue not in whole]
        source = ['?' if ms is None else cs.short_time(ms) for ms in _in_recording(spans, start, end)]
        words = [f'删掉 {named(whole)}'] * bool(whole) + [f'切短 {named(short)}'] * bool(short)
        lines.append(f'  {cs.short_time(start)}–{cs.short_time(end)}（录像 {source[0]}–{source[1]}）{(end - start) / 1000:.1f} 秒：'
                     + ('；'.join(words) or '没有字幕') + (f'；{why}' if why else ''))
    return lines


def _after_cuts(spans, ranges) -> list:
    """The recording's pieces as they will be once ``ranges`` of the timeline are cut out."""
    from .cut_ripple import after_cut
    return [(source_in + (start - timeline_in) * rate, source_in + (end - timeline_in) * rate, after_cut(start, ranges), rate)
            for source_in, source_out, timeline_in, rate in spans
            for start, end in _outside((timeline_in, timeline_in + (source_out - source_in) / rate), ranges)]


def _locked_out(project, raw_sheet, *, base_dir, previous, asked, who) -> str:
    """Why what a person locked refuses this sheet, '' when it does not: tried on a copy, and only when something is locked."""
    if not ai_review.locked(project):
        return ''
    with TemporaryDirectory(prefix='2byte-cut-') as folder:
        try:
            compile_with(detached(project), raw_sheet, lambda command: command.redo(), base_dir=base_dir,
                         generated_dir=Path(folder), previous=previous, asked=asked, who=who)
        except ai_review.Locked as error:
            return str(error)
        except ValueError:                                  # refused for something else, which is said where it is found
            return ''
    return ''


def preview(project, raw_sheet, *, base_dir=None, previous=None, asked=(), who='你') -> Preview:
    """What compiling ``raw_sheet`` would make, worked out without changing the project.

    The narration cuts are applied to the caption times by arithmetic (a caption inside a cut goes,
    later ones move up by what was cut before them); the layout then runs on those times. Raises
    ``CutSheetError`` with every problem of the sheet. What applying would refuse is a warning here.
    ``previous``: the sheet's file beside the project, which also knows what earlier rounds cut. ``asked``, ``who``: as
    for ``compile_with``."""
    from types import SimpleNamespace
    from .cut_ripple import after_cut, in_the_way
    table = el.read(project)
    last = last_sheet(project, table, previous, base_dir=base_dir)
    raw, warnings = cs.with_ids(raw_sheet, last)
    sheet = cs.clean(raw, base_dir=base_dir)
    _check_shots(raw, last)
    ranges = drop_ranges(project, sheet, table)
    warnings += (cs.unknown_fields(raw) + _drop_warnings(project, sheet, table, last, who)
                 + in_the_way(project, ranges, table))

    def moved(ms):
        return after_cut(ms, ranges)
    cues = [SimpleNamespace(id=cue.id, start_ms=moved(cue.start_ms), end_ms=moved(cue.end_ms), text=cue.text)
            for cue in project.cues
            if not any(a <= cue.start_ms and cue.end_ms <= b for a, b in ranges)]
    cues = [cue for cue in cues if cue.end_ms > cue.start_ms]
    identities = probe_media(sheet)
    lay = cs.layout(sheet, cues, durations=durations_of(sheet, identities),
                    narration_end_ms=moved(narration_end(project, table)))
    warnings += _covers_itself(project, lay, _after_cuts(narration_spans(project, table), ranges))
    ours = ai_clips(project, table)
    ends = [moved(clip.timeline_out_ms) for _kind, _track, clip in timeline_clips(project)
            if not cs.is_item_key(ours.get(clip.id))] + [spot.end_ms for spot in lay.placements] + [cue.end_ms for cue in cues]
    locked = _locked_out(project, raw_sheet, base_dir=base_dir, previous=previous, asked=asked, who=who)
    report = Report(shots=len(lay.shots), clips=len(lay.placements), end_ms=max(ends, default=0), who=who,
                    dropped_ms=sum(b - a for a, b in ranges), missing=list(lay.missing),
                    warnings=[*[f'照这份套用会被拒绝：{locked}'] * bool(locked), *lay.warnings, *warnings])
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
    return Preview(report, rows, list(lay.placements), sheet, _cuts_said(project, sheet, table, ranges), locked)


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


def read_back(project, sidecar, *, base_dir=None) -> dict:
    """The sheet as the timeline now says it is: what a person moved, trimmed, retyped or deleted of the AI's things.
    Everything else stays as it was written, and what they added themselves is in ``user_clips``."""
    table = el.read(project)
    last_sheet(project, table, sidecar, base_dir=base_dir)          # takes over what a released version made
    return _read_back(project, sidecar, table, base_dir)


def _read_back(project, sidecar, table, base_dir) -> dict:
    written = {key: value for key, value in sidecar.items() if key != 'compiled'}
    sheet = cs.with_ids(written, table['sheet'])[0]
    media, assets = sheet.setdefault('media', {}), {asset.asset_id: asset for asset in project.media_pool}
    clips = {clip.id: clip for _kind, _track, clip in timeline_clips(project)}
    state, starts = el.capture(project, table), _shot_times(project, sheet, base_dir)
    refused = {key for row in table['unwanted'] for key in row.get('keys') or ()}

    def now(key, item, plain, read):
        """One item as it is now, None when a person deleted it; ``plain`` is how it was written."""
        known = table['objects'].get(key)
        if known is None:                               # no clip was ever made of it: a file that is still missing
            return None if key in refused else plain
        hand = el.hand(state, known)
        clip = clips.get(known['id'])
        if hand == {'gone'}:
            return None
        return item if not hand or clip is None or 'split' in hand else read(dict(item), hand, clip)

    def listed(owner, plain, name, role, shot_id, read):
        if not isinstance(owner.get(name), list):
            return
        rows = [now(f'{shot_id}/{role}/{item["id"]}', item, before, read) for item, before in zip(
            owner[name], [item for item in plain[name] if not cs.by_a_person(item)])]
        owner[name] = [row for row in rows if row is not None]

    for shot, plain in zip(sheet.get('shots') or [], written.get('shots') or []):
        start = starts.get(shot['id'], (((sidecar.get('compiled') or {}).get('shots') or {}).get(shot['id']) or [0])[0])
        sound = {'media': media, 'assets': assets, 'fps': sheet.get('fps', 30), 'start': start}
        listed(shot, plain, 'picture', 'picture', shot['id'],
               lambda item, hand, clip: _read_picture(item, hand, clip, state.rows['video', clip.id]['gain'], **sound))
        listed(shot, plain, 'layers', 'layer', shot['id'], lambda item, hand, clip: _read_layer(item, hand, clip, **sound))
        listed(shot, plain, 'sounds', 'sound', shot['id'], lambda item, hand, clip: _read_sound(item, hand, clip, start))
    listed(sheet, written, 'music', cs.MUSIC, cs.MUSIC, _read_music)
    _read_narration(project, sheet, sidecar, table)
    return sheet


def _generator_of(asset) -> dict:
    return ((asset.video_metadata if asset is not None else None) or {}).get('generator') or {}


def _read_picture(item, hand, clip, gain, *, media, assets, fps, start) -> dict:
    asset = assets.get(clip.asset_id)
    if 'placeholder' in item and _generator_of(asset):
        text = ((clip.effects.get('contentLayer') or {}).get('doc') or {}).get('text')
        if 'e.contentLayer' in hand and text:
            item['placeholder'] = text
        if hand & {'start', 'end'}:
            item['dur'] = _seconds(clip.timeline_out_ms - clip.timeline_in_ms)
        return item
    if 'asset' in hand and asset is not None:
        item.pop('placeholder', None)
        item['media'] = _key_for(asset.canonical_source, media)
    if hand & {'asset', 'in', 'out', 'end', 'rate'}:
        item.pop('dur', None)
        item.update({'in': cs.format_time(clip.source_in_ms), 'out': cs.format_time(clip.source_out_ms)})
    if 'rate' in hand:
        item['speed'] = clip.playback_rate
    if hand & {'asset', 'audio', 'gain'}:
        item['audio'] = 'off' if not clip.audio_enabled or gain is None else 'duck' if gain <= -6 else 'full'
        item.pop('gain', None)
        if item['audio'] != 'off' and gain not in (0., cs.DUCK_DB):
            item['gain'] = gain
    if 't.opacity' in hand:
        item['opacity'] = round(clip.transform.opacity, 3)
    return item


def _read_layer(item, hand, clip, *, media, assets, fps, start) -> dict:
    if hand & {'start', 'end'}:
        item['at'] = _seconds(clip.timeline_in_ms - start)
        item['dur'] = _seconds(clip.timeline_out_ms - clip.timeline_in_ms)
    content = clip.effects.get('contentLayer') or {}
    if 'e.contentLayer' in hand and content.get('doc') and item.get('kind') in ('title', 'placeholder'):
        item['text'] = content['doc'].get('text') or item.get('text')
        if item['kind'] == 'title':
            item.update(_title_read(content, item))
    if item.get('kind') == 'image':
        asset = assets.get(clip.asset_id)
        if 'asset' in hand and asset is not None:
            item['media'] = _key_for(asset.canonical_source, media)
        if hand & {'t.position_x', 't.position_y'}:
            item['pos'] = [round(clip.transform.position_x, 4), round(clip.transform.position_y, 4)]
        if hand & {'t.scale_x', 't.scale_y'}:
            item['scale'] = round(clip.transform.scale_x, 4)
        if 'in' in hand:
            item['in'] = cs.format_time(clip.source_in_ms)
    if 't.opacity' in hand:
        item['opacity'] = round(clip.transform.opacity, 3)
    return item


def _read_sound(item, hand, clip, start) -> dict:
    if 'start' in hand:
        item['at'] = _seconds(clip.timeline_in_ms - start)
    if 'end' in hand:
        item['dur'] = _seconds(clip.timeline_out_ms - clip.timeline_in_ms)
    if 'gain' in hand:
        item['gain'] = clip.gain_db
    return item


def _read_music(item, hand, clip) -> dict:
    if 'start' in hand:
        item['from'] = {'time': cs.format_time(clip.timeline_in_ms)}
    if 'end' in hand:
        item['to'] = {'time': cs.format_time(clip.timeline_out_ms)}
    if 'gain' in hand:
        item['gain'] = clip.gain_db
    return item


def _gaps(spans, length_ms) -> list:
    """What of a recording of this length its pieces on the timeline leave out."""
    gaps, cursor = [], 0
    for start, end in sorted((a, b) for a, b, _t, _r in spans):
        if start > cursor + CLEAR_MS:
            gaps.append((cursor, start))
        cursor = max(cursor, end)
    if length_ms and length_ms > cursor + CLEAR_MS:
        gaps.append((cursor, length_ms))
    return gaps


def _read_narration(project, sheet, sidecar, table) -> None:
    """What of the recording is no longer on the timeline, as the sheet's ``narration``."""
    narration, spans = narration_asset(project), narration_spans(project, table)
    if narration is None or not spans:
        return
    made = ((sidecar.get('compiled') or {}).get('drops') or [])

    def why(a, b):
        reasons = [row[2] for row in made if row[2] and min(b, row[1]) - max(a, row[0]) > 0]
        return '；'.join(dict.fromkeys(reasons))

    sheet['narration'] = {'drop': [{'vo_from': cs.format_time(a), 'vo_to': cs.format_time(b), 'why': why(a, b)}
                                   for a, b in _gaps(spans, narration.duration_ms)]}


def timeline_table(project, sidecar=None, stretch=EVERYWHERE) -> str:
    """The timeline as text for an AI to read: narration, then each shot with what is on it."""
    table = el.read(project)
    last_sheet(project, table, sidecar)
    ours = ai_clips(project, table)
    recording = {clip.id for _kind, _track, clip in recording_pieces(project, table)}
    media = (sidecar or {}).get('media') or {}
    names = {}
    for key, entry in media.items():
        names[same_file(entry if isinstance(entry, str) else entry.get('path', ''))] = key
    assets = {asset.asset_id: asset for asset in project.media_pool}
    narration = narration_asset(project)
    spans = narration_spans(project, table)
    end = max([narration_end(project, table)] + [c.timeline_out_ms for _k, _t, c in timeline_clips(project)])
    lines = [f'# 时间轴  片长 {cs.format_time(end)}  字幕 {len(project.cues)} 句']
    if narration is not None and spans:
        kept = sum(b - a for a, b, _t, _r in spans)
        lines.append(f'旁白：{narration.display_name}，用了 {kept / 1000:.1f} 秒 / 原长 {narration.duration_ms / 1000:.1f} 秒，'
                     f'{len(spans)} 段')
    starts = _shot_times(project, sidecar)              # where the captions are now, not where they were
    shots = {shot: [start, stop] for (shot, start), stop in zip(starts.items(), [*list(starts.values())[1:], end])}
    shots = shots or ((sidecar or {}).get('compiled') or {}).get('shots') or {}
    by_shot = {}
    for kind, track, clip in timeline_clips(project):
        if clip.id in recording or not _within(stretch, clip.timeline_in_ms, clip.timeline_out_ms):
            continue
        key = ours.get(clip.id)
        owner = key.partition('/')[0] if key and cs.is_item_key(key) else next(
            (s for s, (a, b) in sorted(shots.items(), key=lambda kv: kv[1][0]) if a <= clip.timeline_in_ms < b), '（未归镜）')
        by_shot.setdefault(owner, []).append((clip.timeline_in_ms, kind, track, clip, key))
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
        for _timeline_in, kind, track, clip, key_of in rows:
            asset = assets.get(clip.asset_id)
            label = asset.display_name if asset else clip.asset_id
            key = names.get(same_file(asset.canonical_source)) if asset else None
            span = f'{cs.format_time(clip.timeline_in_ms)}–{cs.format_time(clip.timeline_out_ms)}'
            text = ((getattr(clip, 'effects', {}) or {}).get('contentLayer') or {}).get('doc', {}).get('text')
            origin = '' if key_of else '  [人加的]'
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


def transcript_table(project, stretch=EVERYWHERE) -> str:
    """Captions with their timeline times and where they are in the recording, one per line."""
    spans = narration_spans(project)
    lines = ['# 字幕（编号  时间轴  配音文件里的时间  文字）']
    for cue in sorted((cue for cue in project.cues if _within(stretch, cue.start_ms, cue.end_ms)), key=lambda c: c.start_ms):
        source = _to_source(spans, cue.start_ms)
        where = cs.format_time(source) if source is not None else '—'
        lines.append(f'{cue.id}\t{cs.format_time(cue.start_ms)}–{cs.format_time(cue.end_ms)}\t{where}\t{cue.text}')
    return '\n'.join(lines) + '\n'


def track_named(project, name) -> VideoTrack | None:
    return next((t for t in project.video_tracks if t.name == name), None)
