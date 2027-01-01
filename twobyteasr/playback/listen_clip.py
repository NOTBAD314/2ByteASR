"""The recognised sound of one listen-check item, played from the original file.

智能听校 asks "was this word said?". The answer is in the file the recognizer
heard, not in the edited mix: a cut, a speed change, added music or a muted
track must not change what is played. So a clip here is one layer, on the
clock of the recognised file, built from the item's ``source_range`` with
padding (word times are not measured ends, so the window never trusts them).

Nothing is guessed. When the recognised file is gone, was replaced, or the
range cannot be placed in one stretch of one recognised file, the clip is
refused with one plain sentence (:class:`ClipUnavailable`) and no other sound
is offered. Separated vocals are looked up only; nothing here starts a model.

Sound output is :class:`~.cue_player.CuePlayer` (one sink, one decoder, a
24 MiB PCM cache). :class:`ListenPlayer` adds what a listening queue needs:
loop with a pause, rate, replay, a position on the source clock and a bounded
decode of the next item.
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
import weakref
from collections import OrderedDict
from dataclasses import dataclass

from PySide6.QtCore import QObject, QTimer, Qt, Signal

from .cue_audio_preview import CuePreviewPlan, file_stamp

SCOPES = ('suspect', 'line', 'neighbours')
RATES = (1.0, 0.75, 0.5)
DEFAULT_BEFORE = 0.8
DEFAULT_AFTER = 0.6
LINE_MARGIN = 0.25          # a line's own times are not measured ends either
MAX_CLIP_S = 60.0
MAX_PADDING_S = 5.0
SMALL_HASH_BYTES = 32 * 1024 * 1024   # a file this small is compared at once; a larger one in the background
_FALLBACK = {'neighbours': 'line', 'line': 'suspect'}

_MESSAGES = {
    'no_range': '这一条没有记下声音的位置，不能试听。',
    'missing': '找不到识别时用的素材「{name}」，这一条不能试听。',
    'replaced': '素材「{name}」已经不是识别时的那个文件，这一条不提供试听。',
    'unconfirmed': '素材「{name}」在识别之后有改动，还没确认是不是同一个文件，这一条先不提供试听。',
    'unmapped': '这一处对不上识别时的原始素材（跨过了剪辑点，或这一段已被删掉），这一条不提供试听。',
    'other_track': '这句是从另一条音轨的文件识别出来的，现在说不准它在那个文件的哪一秒，这一条不提供试听。',
    'too_long': '这一段超过 60 秒，请缩小范围后再听。',
}
# Sound that is offered while the decision does not count as a sample (see ListenPlayer.content_state).
CONTENT_NOTES = {
    'waiting': '正在核对这个素材是不是识别时的那个文件：可以先听，核对完之前的决定会保存，但不学习。',
    'unproved': '没法核对这个素材是不是识别时的那个文件：可以听，决定也会保存，但不学习。',
}


@dataclass(frozen=True)
class Refusal:
    """One case in which the listen check offers no sound (or sound that does not count).

    The table in docs/architecture/listen-check.md is written from these rows by
    :func:`refusal_table`; tests/test_listen_clip.py fails when a code has no row."""
    case: str          # what the user meets, in their words
    reason: str        # the exact condition in the code
    says: str          # the sentence shown
    needs: str         # what would have to be there to play it
    plays: bool = False


REFUSALS = {
    'no_range': Refusal('这一处没有记下声音的时间', '条目没有 `source_range`，或时间是负数、倒着的',
                        _MESSAGES['no_range'], '识别结果里要有这个字的时间；清单自己列出来的条目都有，只有坏掉的数据会走到这里'),
    'missing': Refusal('素材搬走、改名、删掉了，或硬盘没接上', '识别时的路径上没有文件，工程里现在的素材也没有一个大小和 SHA-256 都相同',
                       _MESSAGES['missing'], '把素材放回原处，或在素材库里重新链接到同一份内容（内容相同就能播放）'),
    'replaced': Refusal('同一个位置换成了别的文件，或素材重新导出、重新编码过', '大小和识别时不一样，或整份内容的 SHA-256 不一样',
                        _MESSAGES['replaced'], '找回识别时的那一份；换了内容就只能重新识别'),
    'unconfirmed': Refusal('素材改过时间、挪过地方，文件又很大', '大小一样、修改时间或位置变了，超过 32 MB，还没读完整份内容；没有记下 SHA-256 的旧工程永远停在这里',
                           _MESSAGES['unconfirmed'], '按一次播放，后台读完整份内容，相同就自动开始放；旧工程没有 SHA-256 的要重新识别'),
    'unmapped': Refusal('这一处跨过了真正的剪辑点，时间线上这一段已经剪掉，或那条音轨在这里本来就没有声音', '条目用的是时间线时间，而时间线上没有识别过的片段完整盖住它（只切了一刀、没有剪掉也没有挪开的不算）；或跨过识别时那条时间线上两段不相连的素材',
                        _MESSAGES['unmapped'], '剪掉的一段按 Ctrl+Z 放回来就能听；跨剪辑点的要把两段声音接起来放，现在不做'),
    'other_track': Refusal('字幕来自另一条音轨上的另一个文件，而那次识别留下的分轨结果已经不在，或工程是旧版识别的', '不知道识别时那条音轨怎么摆，现在的位置又证明不了这一处是那个文件的哪一秒',
                           _MESSAGES['other_track'], '把工程旁边的 recognition-results 文件夹放回原处，或重新识别那条音轨'),
    'too_long': Refusal('疑点本身超过 60 秒', '条目的时间范围长于 60 秒（只会是很长的一段没字幕）',
                        _MESSAGES['too_long'], '在时间线上自己播放那一段'),
    'unreadable': Refusal('文件在，但打不开', '打开文件失败（被别的程序独占、没有权限、网络盘断开）',
                          '找不到或无法读取素材文件：（路径）', '关掉占用它的程序或恢复连接，再按播放'),
    'clock_failed': Refusal('断过流的录播，时间对不回来', '读不出音轨的时间戳；FLV 的时间戳有倒退，或连续时间轴的副本做不出来（空间不够）',
                            '这一句的音频无法读取：（原因）', '空间不够时腾出空间再按播放；时间戳倒退的文件这个程序识别时也会拒绝'),
    'no_audio': Refusal('素材里没有声音', '识别用的那条音轨在文件里不存在',
                        '这一句的音频无法读取：这段素材没有可用的音轨', '换回带那条音轨的文件'),
    'decode_failed': Refusal('声音解不出来', 'FFmpeg 报错、没有返回声音，或 60 秒没有解完',
                             '这一句的音频无法读取：（原因）', '文件坏了要换一份好的；很慢的网络盘先拷到本机'),
    'no_device': Refusal('电脑没有声音输出设备', '系统没有默认输出设备', '没有可用的音频输出设备，请检查耳机或扬声器连接', '接上耳机或音箱'),
    'device_format': Refusal('声音设备不支持', '设备不接受 48 kHz 双声道', '当前音频设备不支持 48kHz 双声道试听，请选择其他输出设备', '换一个输出设备'),
    'output_failed': Refusal('声音设备中途出错', '输出设备报错或打不开', '音频输出失败（原因），请检查默认输出设备', '检查设备后再按播放'),
    'output_silent': Refusal('声音设备打开了却没有动', '打开 3 秒后一个样本也没有送出去', '音频设备已打开但没有开始输出，请检查系统输出设备后重试', '检查设备后再按播放'),
    # Heard, but a decision on it is not learned.
    'waiting': Refusal('刚打开很大的录播，还在核对', '大小和时间都没变，但还没和识别时的 SHA-256 比过整份内容',
                       CONTENT_NOTES['waiting'], '等核对完；这台电脑识别过、之后没动过的文件不用重读，一眨眼就好', plays=True),
    'unproved': Refusal('旧工程，识别时没有记下文件内容', '工程里没有这个文件的 SHA-256，或整份内容读不完',
                        CONTENT_NOTES['unproved'], '重新识别一次', plays=True),
    'vocals': Refusal('开了「有分离好的人声就听人声」', '放的是分离出来的人声，没有核对过它是不是这个文件分出来的',
                      '（不另外提示；决定以后写「没核对原声，未学习」）', '关掉这个选项再听一遍原声', plays=True),
}


def refusal_table():
    """The two tables of docs/architecture/listen-check.md (「听不到原声的情况」)."""
    def rows(plays):
        return [f'| `{code}` | {row.case} | {row.reason} | {row.says} | {row.needs} |'
                for code, row in REFUSALS.items() if row.plays is plays]
    head = ['| 代码 | 用户遇到的情况 | 确切原因 | 屏幕上的话 | 要怎样才能播放 |', '| --- | --- | --- | --- | --- |']
    return '\n'.join([*head, *rows(False), '', '能听，但决定不学习：', '', *head[:1], *head[1:], *rows(True)])


class ClipUnavailable(RuntimeError):
    """The original sound of this item cannot be offered. ``code`` says why; ``str()`` is for the user."""

    def __init__(self, code, message=None, **values):
        self.code = str(code)
        super().__init__(message or _MESSAGES[self.code].format(**{'name': '', **values}))


@dataclass
class _Place:
    """A range inside one file, in that file's own milliseconds."""
    path: str
    start_ms: int
    end_ms: int
    stream: int | None = None        # audio stream ordinal (0:a:N) when the edit names one
    stream_start_ms: float = 0.0
    layer: dict | None = None        # the timeline layer it was mapped through, if any
    captured: bool = False           # mapped through the timeline the recognizer was given
    low_ms: int | None = None        # the stretch of this file recognition was given, when that is known
    high_ms: int | None = None
    heard: dict | None = None        # the times are a count of the samples recognition was given (listen_clock)


# ---------------------------------------------------------------- project reads

def _norm(path):
    return os.path.normcase(os.path.abspath(str(path))) if path else ''


def _name(path):
    return os.path.basename(str(path)) or str(path)


def _meta(project, key):
    try:
        from ..projects.document_read import read_value
        value = read_value(project, 'generation_metadata', key, None)
    except Exception:
        value = (getattr(project, 'generation_metadata', None) or {}).get(key)
    return value or {}


def _state(project):
    return getattr(project, 'studio_state', None) or {}


def _cue(project, cue_id):
    if not cue_id:
        return None
    runtime = vars(project).get('_studio_state_runtime')
    found = getattr(runtime, 'cue_by_id', {}).get(str(cue_id)) if runtime is not None else None
    if found is not None:
        return found
    return next((cue for cue in project.cues if cue.id == str(cue_id)), None)


def _recorded(project, path):
    """What recognition wrote down about this file: {path, size, mtime_ns, sha256, selection} or {}."""
    wanted = _norm(path)
    primary = _meta(project, 'media_identity')
    if primary and _norm(primary.get('path')) == wanted:
        return dict(primary)
    for source, identity in (_meta(project, 'input_source_identities') or {}).items():
        if _norm(source) == wanted and isinstance(identity, dict):
            return dict(identity, path=identity.get('path') or source)
    return {}


def _recognised_paths(project):
    paths = {_norm(source) for source in (_meta(project, 'input_source_identities') or {})}
    primary = _meta(project, 'media_identity')
    if primary.get('path'):
        paths.add(_norm(primary['path']))
    paths.discard('')
    return paths


def _captured_sequence(project):
    """The timeline the recognizer was given, when it did not hear the file itself."""
    info = _meta(project, 'timeline_recognition')
    sequence = info.get('sequence') if isinstance(info, dict) else None
    if not isinstance(sequence, dict) or not sequence.get('segments'):
        return None
    from ..timeline.studio_edit_sequence import EditSequence
    return EditSequence.from_dict(sequence)


def _lane_source(project, item):
    """The saved audio-track source of this item ({} when the recording had one track)."""
    sources = _state(project).get('speaker_audio_sources') or {}
    if not isinstance(sources, dict):
        return {}
    lane = str((item.get('media') or {}).get('lane') or '')
    if lane:
        return next((dict(row) for row in sources.values()
                     if isinstance(row, dict) and str(row.get('lane_id') or '') == lane), {})
    cue = _cue(project, item.get('cue_id'))
    row = sources.get(str(getattr(cue, 'speaker_id', ''))) if cue is not None else None
    return dict(row) if isinstance(row, dict) else {}


def _asset_for(project, path):
    wanted = _norm(path)
    return next((asset for asset in getattr(project, 'media_pool', ())
                 if _norm(getattr(asset, 'canonical_source', '')) == wanted), None)


def _duration_ms(project, path):
    asset = _asset_for(project, path)
    if asset is not None and int(getattr(asset, 'duration_ms', 0) or 0) > 0:
        return int(asset.duration_ms)
    media = getattr(project, 'media', None)
    if media is not None and _norm(getattr(media, 'path', '')) == _norm(path):
        return int(getattr(media, 'duration_ms', 0) or 0)
    return 0


# ---------------------------------------------------------------- time mapping

def _timeline_layers(project):
    """Every sound layer of the edit, before mute / solo / master choices: evidence is not the mix."""
    from .audio_graph import capture_audio_graph
    return capture_audio_graph(project)['inputs']


def _uncut(rows, start_ms, end_ms):
    """The clip that holds this range: one row, or neighbours that a blade cut apart and nobody moved -
    the sound runs on from one to the next in the same file, so together they are one clip."""
    held = next((row for row in rows if row['timeline_in_ms'] <= start_ms and end_ms <= row['timeline_out_ms']), None)
    if held is not None:
        return held
    rate = lambda row: (row['source_out_ms'] - row['source_in_ms']) / max(1, row['timeline_out_ms'] - row['timeline_in_ms'])
    joined = next((dict(row) for row in rows if row['timeline_in_ms'] <= start_ms < row['timeline_out_ms']), None)
    while joined is not None and joined['timeline_out_ms'] < end_ms:
        following = next((row for row in rows if row['timeline_in_ms'] == joined['timeline_out_ms']
                          and row['source_in_ms'] == joined['source_out_ms']
                          and _norm(row['source_path']) == _norm(joined['source_path'])
                          and row.get('track_id') == joined.get('track_id')
                          and row.get('stream_index', 0) == joined.get('stream_index', 0)
                          and abs(rate(row) - rate(joined)) < 1e-3), None)
        if following is None:
            return None
        joined.update(timeline_out_ms=following['timeline_out_ms'], source_out_ms=following['source_out_ms'])
    return joined


def _from_timeline(project, start_ms, end_ms, *, lane='', stream=None):
    """A range of the edited timeline -> the recognised file under it, speed-aware.

    The range must lie inside one clip of a file the recognizer heard. Added
    music, separated stems and other files are never candidates."""
    from ..timeline.clip_time_mapper import clip_timing_from, project_to_source
    recognised = _recognised_paths(project) or {_norm(getattr(project.media, 'path', ''))}
    layers = _timeline_layers(project)
    rows = [layer for layer in layers if _norm(layer['source_path']) in recognised]
    on_lane = lambda layer: lane in (layer['track_id'], layer.get('audio_track_id'))
    if lane and any(on_lane(layer) for layer in layers):
        rows = [layer for layer in rows if on_lane(layer)]     # the track it was heard on, never another one
    elif stream is not None:
        rows = [layer for layer in rows if int(layer.get('stream_index', 0)) == int(stream)]
    rows.sort(key=lambda layer: (not layer.get('primary_media'), int(layer.get('stream_index', 0))))
    layer = _uncut(rows, start_ms, end_ms)
    if layer is None:
        raise ClipUnavailable('unmapped')
    timing = clip_timing_from(layer)
    begin = project_to_source(timing, start_ms)
    if begin is None:
        raise ClipUnavailable('unmapped')
    return _Place(str(layer['source_path']), int(begin), int(begin + round((end_ms - start_ms) * timing.rate)),
                  stream=int(layer.get('stream_index', 0)), stream_start_ms=float(layer.get('stream_start_ms') or 0.),
                  layer=layer, low_ms=int(layer['source_in_ms']), high_ms=int(layer['source_out_ms']))


def _from_captured(sequence, start_ms, end_ms):
    """A range on the timeline the recognizer was given -> the file and time it came from."""
    keys = ('timeline_in_ms', 'timeline_out_ms', 'source_in_ms', 'source_out_ms', 'source_path')
    clip = _uncut([{key: getattr(row, key) for key in keys} for row in sequence.segments], start_ms, end_ms)
    if clip is None:
        raise ClipUnavailable('unmapped')
    return _given(clip, start_ms, end_ms)


def _given(clip, start_ms, end_ms):
    """A range of a clip as it lay on the timeline the recognizer was given -> its file."""
    scale = (clip['source_out_ms'] - clip['source_in_ms']) / max(1, clip['timeline_out_ms'] - clip['timeline_in_ms'])
    begin = round(clip['source_in_ms'] + (start_ms - clip['timeline_in_ms']) * scale)
    return _Place(str(clip['source_path']), begin, begin + round((end_ms - start_ms) * scale), captured=True,
                  heard=dict(origin_ms=int(clip['source_in_ms'])), low_ms=int(clip['source_in_ms']),
                  high_ms=int(clip['source_out_ms']))


_LANES: OrderedDict = OrderedDict()    # (project file of one recognised track, *file_stamp, track) -> its clips then


def _captured_lane(project, lane_id, lane):
    """The clips of this audio track as they lay when it was recognised, or None when that is not known.

    Every recognised track keeps its own result file beside the combined one, with the tracks as the
    recogniser was given them. The open project only knows where the track lies now."""
    rows = (_meta(project, 'audio_stream_recognition') or {}).get('lanes') or ()
    path = next((str(row.get('lane_project') or '') for row in rows if isinstance(row, dict)
                 and str(row.get('lane_id') or '') == lane_id and row.get('source_key') == lane.get('source_key')), '')
    if not path or _captured_sequence(project) is None:
        return None
    try:
        key = (_norm(path), *file_stamp(path), lane_id)
        if key not in _LANES:
            with open(path, encoding='utf-8') as handle:
                data = json.load(handle)
            files = {row['asset_id']: str(row.get('canonical_source') or '') for row in data['media_pool']}
            track = next(row for row in data['audio_tracks'] if str(row.get('id')) == lane_id)
            _LANES[key] = [dict(clip, source_path=files.get(clip['asset_id'], '')) for clip in track['clips'] if clip.get('enabled', True)]
            while len(_LANES) > 16:
                _LANES.popitem(last=False)
        return _LANES[key]
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return None


def _lane_place(project, lane_id, lane, start_ms, end_ms):
    """A caption heard on an audio track that is another file than the main one.

    Its evidence times are the timeline that recognition was given, so the place in the file follows
    from where the track's clips lay then. When that is not known any more, the times are taken as the
    file's own only where file time and timeline time are the same on that track; anywhere else the
    place cannot be proved and nothing is played. Never the main file."""
    clips = _captured_lane(project, lane_id, lane)
    if clips is not None:
        clip = _uncut([row for row in clips if _norm(row['source_path']) == _norm(lane.get('source_path'))], start_ms, end_ms)
        if clip is None:
            raise ClipUnavailable('unmapped')
        return _given(clip, start_ms, end_ms)
    try:
        found = _from_timeline(project, start_ms, end_ms, lane=lane_id, stream=lane.get('ordinal'))
    except ClipUnavailable:
        raise ClipUnavailable('other_track') from None
    if (_norm(found.path) != _norm(lane.get('source_path')) or abs(found.start_ms - start_ms) > 1
            or abs(found.end_ms - end_ms) > 1):
        raise ClipUnavailable('other_track')
    return found


def _decoded_whole(project, path):
    """How recognition reads a file it is given itself: the stream decoded from its first sample on. A
    word's time is a count of those samples, not a timestamp of the file (see listen_clock)."""
    coverage = _meta(project, 'speech_coverage')
    seconds = coverage.get('duration') if isinstance(coverage, dict) and not coverage.get('input_offset_ms') else None
    chosen = 'audio_stream' in ((_recorded(project, path) or _meta(project, 'media_identity')).get('selection') or {})
    return dict(origin_ms=None, chosen=chosen, seconds=float(seconds) if seconds else None)


def _suspect_place(project, item):
    values = item.get('source_range')
    try:
        start_s, end_s = float(values[0]), float(values[1])
    except (TypeError, ValueError, IndexError):
        raise ClipUnavailable('no_range') from None
    if not (start_s >= 0 and end_s >= start_s):
        raise ClipUnavailable('no_range')
    if end_s - start_s > MAX_CLIP_S:
        raise ClipUnavailable('too_long')
    start_ms, end_ms = round(start_s * 1000), round(end_s * 1000)
    lane = _lane_source(project, item)
    lane_id = str((item.get('media') or {}).get('lane') or lane.get('lane_id') or '')
    if str(item.get('clock') or 'source') == 'timeline':
        place = _from_timeline(project, start_ms, max(end_ms, start_ms + 1), lane=lane_id,
                               stream=lane.get('ordinal'))
        if not item.get('cue_id') and _captured_sequence(project) is None and not (
                _meta(project, 'speech_coverage') or {}).get('input_offset_ms'):
            # A stretch without a caption is put on the timeline by the number of the recogniser's own
            # time. When recognition was given the file itself, that number counts its samples.
            place.heard = _decoded_whole(project, place.path)
        return place
    sequence = _captured_sequence(project)
    identity = (item.get('media') or {}).get('identity') or {}
    path = (identity.get('path') or lane.get('source_path') or _meta(project, 'media_identity').get('path')
            or getattr(project.media, 'path', ''))
    main = ({_norm(row.source_path) for row in sequence.segments} if sequence is not None else {_norm(path)})
    if lane.get('source_path') and _norm(lane['source_path']) not in main:
        place = _lane_place(project, lane_id, lane, start_ms, max(end_ms, start_ms + 1))
    elif sequence is not None:
        place = _from_captured(sequence, start_ms, max(end_ms, start_ms + 1))
    else:
        if not path:
            raise ClipUnavailable('missing', name='')
        place = _Place(str(path), start_ms, end_ms, heard=_decoded_whole(project, path))
    if lane.get('ordinal') is not None and (not lane.get('source_path')
                                            or _norm(lane['source_path']) == _norm(place.path)):
        place.stream = int(lane['ordinal'])
    else:
        recorded = _recorded(project, place.path) or _meta(project, 'media_identity')
        place.stream = int((recorded.get('selection') or {}).get('audio_stream', 0) or 0)
    asset = _asset_for(project, place.path)
    if asset is not None and place.stream:
        from .audio_graph import _stream_start_ms
        place.stream_start_ms = float(_stream_start_ms(asset, place.stream) or 0.)
    return place


def _cue_range(project, cue_id, place, sequence, timeline=False):
    """(start_ms, end_ms) of a caption in the suspect's file, or None when it is not there."""
    cue = _cue(project, cue_id)
    if cue is None or cue.end_ms <= cue.start_ms:
        return None
    try:
        if timeline:
            # The suspect was found through the edit as it is now: so is its line.
            found = _from_timeline(project, int(cue.start_ms), int(cue.end_ms))
        elif (getattr(project, 'render_settings', None) or {}).get('_cue_domain') != 'timeline':
            # Legacy captions carry the source time of the primary media.
            found = _Place(str(project.media.path), int(cue.start_ms), int(cue.end_ms))
        else:
            from ..timeline.studio_caption_timeline import CLOCK, KEY
            receipt = ((_state(project).get(KEY) or {}).get('instances') or {}).get(str(cue.id)) or {}
            if CLOCK in receipt:
                heard = (int(cue.start_ms) - int(receipt[CLOCK]), int(cue.end_ms) - int(receipt[CLOCK]))
            elif int(receipt.get('source_end_ms') or 0) > int(receipt.get('source_start_ms') or 0):
                heard = (int(receipt['source_start_ms']), int(receipt['source_end_ms']))
            else:
                heard = None
            if heard is None:
                found = _from_timeline(project, int(cue.start_ms), int(cue.end_ms))
            elif sequence is not None:
                found = _from_captured(sequence, *heard)
            else:
                found = _Place(str(receipt.get('source_path') or project.media.path), *heard)
    except ClipUnavailable:
        return None
    if _norm(found.path) != _norm(place.path) or found.end_ms <= found.start_ms:
        return None
    # A receipt that no longer sits beside the suspect is stale; the suspect's own range wins.
    if found.start_ms - place.end_ms > MAX_CLIP_S * 1000 or place.start_ms - found.end_ms > MAX_CLIP_S * 1000:
        return None
    return max(0, found.start_ms), found.end_ms


def _vocal_place(project, place, start_ms, end_ms):
    """An already separated vocal track lying over this very stretch, else None. Lookup only."""
    stems = {asset.asset_id: str(asset.canonical_source) for asset in getattr(project, 'media_pool', ())
             if (getattr(asset, 'audio_metadata', None) or {}).get('stem_role') == 'vocal'}
    if not stems:
        return None
    if place.heard is not None:
        # The stem lies on the timeline by the file's time.
        from . import listen_clock
        clock = listen_clock.known(place.path, place.stream or 0)
        if clock is None:
            return None                                    # not measured yet: the original, never a guess
        moved = clock.to_file(listen_clock.heard_to_content(clock, place.heard, start_ms)) - start_ms
        start_ms, end_ms = round(start_ms + moved), round(end_ms + moved)
    layer = place.layer
    if layer is None:
        wanted = _norm(place.path)
        layer = next((row for row in _timeline_layers(project)
                      if _norm(row['source_path']) == wanted and abs(float(row.get('playback_rate') or 1.) - 1.) < 1e-6
                      and row['source_in_ms'] <= start_ms and end_ms <= row['source_out_ms']
                      and (place.stream is None or int(row.get('stream_index', 0)) == int(place.stream))), None)
    if layer is None or abs(float(layer.get('playback_rate') or 1.) - 1.) > 1e-6:
        return None
    at = layer['timeline_in_ms'] + (start_ms - layer['source_in_ms'])
    until = at + (end_ms - start_ms)
    for track in project.audio_tracks:
        for clip in track.clips:
            path = stems.get(clip.asset_id)
            if (path and clip.enabled and abs(float(clip.playback_rate) - 1.) < 1e-6
                    and clip.timeline_in_ms <= at and until <= clip.timeline_out_ms and os.path.isfile(path)):
                begin = clip.source_in_ms + (at - clip.timeline_in_ms)
                return _Place(path, int(begin), int(begin + (end_ms - start_ms)), stream=0)
    return None


# ---------------------------------------------------------------- identity

_HASHES: OrderedDict = OrderedDict()   # (path, *file_stamp) -> sha256, a few entries
_HASH_LOCK = threading.Lock()


class _Cancel:
    """The cancellation token recognition's own reader asks."""

    def __init__(self, cancelled):
        self.cancelled = cancelled

    def raise_if_cancelled(self):
        if self.cancelled is not None and self.cancelled():
            raise InterruptedError('identity check cancelled')


def _sha256(path, cancel=None):
    """SHA-256 of the whole file, by recognition's own reader; None when it could not be settled.

    That reader keeps a receipt of a file it has read in full, bound to the file id, the change
    clock and the first and last 64 KB. A recording recognised on this computer and not touched
    since is therefore settled at once; anything else is read from end to end."""
    from types import SimpleNamespace
    from ..recognition.recognition_result import media_identity_for_task
    try:
        return media_identity_for_task(path, SimpleNamespace(cancellation_token=_Cancel(cancel)), selection={})['sha256']
    except Exception:
        return None                          # cancelled, unreadable, or it changed while being read: nothing was proved


def _known_hash(path, stamp, *, compute, cancel=None):
    key = (_norm(path), *stamp)
    with _HASH_LOCK:
        if key in _HASHES:
            return _HASHES[key]
    if not compute:
        return None
    value = _sha256(path, cancel)
    if value is None:
        return None
    try:
        if (_norm(path), *file_stamp(path)) != key:
            return None                      # it changed while being read: nothing was proved
    except OSError:
        return None
    with _HASH_LOCK:
        _HASHES[key] = value
        while len(_HASHES) > 64:
            _HASHES.popitem(last=False)
    return value


def _status(state, path, **extra):
    """``checked``: this file's content was compared with the SHA-256 written down at recognition.
    ``checkable``: it was not yet, and reading the whole file would settle it."""
    extra.setdefault('checked', False)
    extra.setdefault('checkable', False)
    name = _name(extra.get('recorded_path') or path)
    message = '' if state == 'same' else _MESSAGES[state].format(name=name)
    return {'state': state, 'path': str(path), 'message': message, **extra}


def _file_status(project, path, *, full=False, cancel=None):
    recorded = _recorded(project, path)
    size, digest = recorded.get('size'), str(recorded.get('sha256') or '')
    actual = str(path)
    if not os.path.isfile(actual):
        # A relinked copy counts only when its content is proved the same.
        candidates = [str(getattr(project.media, 'path', '') or '')] + [
            str(getattr(asset, 'canonical_source', '') or '') for asset in getattr(project, 'media_pool', ())]
        found = None
        if size is not None and digest:
            for candidate in dict.fromkeys(candidates):
                try:
                    if (candidate and _norm(candidate) != _norm(path) and os.path.isfile(candidate)
                            and os.stat(candidate).st_size == int(size)
                            and (found is None or _name(candidate) == _name(path))):
                        found = candidate
                except OSError:
                    continue
        if found is None:
            return _status('missing', path, recorded=bool(recorded))
        actual = found
    try:
        stamp = file_stamp(actual)
    except OSError:
        return _status('missing', path, recorded=bool(recorded))
    relinked = _norm(actual) != _norm(path)
    untouched = False
    if not relinked:
        if not recorded or size is None:
            # Nothing was written down at recognition: the project's own file is all there is to hear.
            return _status('same', actual, recorded=False)
        if stamp[0] != int(size):
            return _status('replaced', actual, recorded=True)
        untouched = recorded.get('mtime_ns') is not None and stamp[1] == int(recorded['mtime_ns'])
        if not digest:
            return (_status('same', actual, recorded=True) if untouched
                    else _status('unconfirmed', actual, recorded=True, confirmable=False))
    value = _known_hash(actual, stamp, compute=full or stamp[0] <= SMALL_HASH_BYTES, cancel=cancel)
    extra = dict(recorded=True, relinked=relinked, recorded_path=str(path)) if relinked else dict(recorded=True)
    if value is not None:
        return _status('same' if value == digest else 'replaced', actual, checked=True, **extra)
    if untouched:
        # Same place, size and time: it may be heard at once. That is not yet proof that it is the
        # recognised file, so nothing heard from it counts until its content was compared.
        return _status('same', actual, checkable=True, **extra)
    return _status('unconfirmed', actual, confirmable=True, checkable=True, **extra)


def _item_path(project, item):
    try:
        return _suspect_place(project, item).path
    except ClipUnavailable:
        return (((item.get('media') or {}).get('identity') or {}).get('path')
                or _meta(project, 'media_identity').get('path') or getattr(project.media, 'path', '') or '')


def identity_status(project, item):
    """Is the file on disk still the one the recognizer heard?

    ``{state, path, message}``: ``same`` (the same SHA-256, or the same path,
    size and modification time with the content not compared yet), ``missing``,
    ``replaced`` (another size or another SHA-256), ``unconfirmed`` (changed,
    and too large to hash on the spot; ``confirmable`` says a full hash can
    settle it, see :func:`confirm_identity`). Only ``same`` offers sound.
    ``checked`` is True once the content was compared (see :func:`_status`);
    ``recorded`` is False when recognition wrote no identity down."""
    path = _item_path(project, item)
    if not path:
        return _status('missing', '', recorded=False)
    return _file_status(project, path)


def sound_verified(project, item):
    """True when the file this item plays from is proved to be the one recognition heard: a SHA-256
    was written down at recognition and the content of the file on disk was compared with it. The
    same size and modification time alone prove nothing (another file can be given both)."""
    try:
        status = _file_status(project, _suspect_place(project, item).path)
    except Exception:
        return False                                       # no place to play from proves nothing
    return status.get('state') == 'same' and status.get('checked') is True


def confirm_identity(project, item, *, cancel=None):
    """Like :func:`identity_status`, but reads the whole file when needed. Call it off the GUI thread."""
    path = _item_path(project, item)
    if not path:
        return _status('missing', '', recorded=False)
    return _file_status(project, path, full=True, cancel=cancel)


# ---------------------------------------------------------------- windows and plans

def _padding(value, default):
    try:
        return max(0.0, min(MAX_PADDING_S, float(value)))
    except (TypeError, ValueError):
        return default


def source_window(project, item, scope='suspect', *, before=DEFAULT_BEFORE, after=DEFAULT_AFTER, vocals=False):
    """Which file and which seconds to play for this item.

    ``{path, stream_index, start_s, end_s, suspect: (s, e), clock: 'source', vocals, scope, ...}``.
    ``stream_index`` is the audio stream ordinal (``0:a:N``). ``scope`` is the
    one really used: 'neighbours' and 'line' fall back to a shorter one when a
    neighbour is in another stretch or the window would pass 60 seconds.
    ``original_path`` / ``original_range`` always name the recognised file,
    also when separated vocals are played. Raises :class:`ClipUnavailable`."""
    if scope not in SCOPES:
        raise ValueError('unknown listen scope: ' + str(scope))
    place = _suspect_place(project, item)
    status = _file_status(project, place.path)
    if status['state'] != 'same':
        raise ClipUnavailable(status['state'], status['message'])
    original = place.path
    place.path = status['path']                       # a proved relinked copy
    before, after = _padding(before, DEFAULT_BEFORE), _padding(after, DEFAULT_AFTER)
    timeline = str(item.get('clock') or 'source') == 'timeline'
    sequence = None if timeline else _captured_sequence(project)
    probe = _Place(original, place.start_ms, place.end_ms)
    margin = round(LINE_MARGIN * 1000)
    used, low, high = scope, place.start_ms, place.end_ms
    while True:
        low, high = place.start_ms, place.end_ms
        if used == 'suspect':
            low, high = low - round(before * 1000), high + round(after * 1000)
            break
        line = _cue_range(project, item.get('cue_id'), probe, sequence, timeline)
        rows = [line] if line else []
        if used == 'neighbours' and line:
            rows += [found for key in ('prev_cue_id', 'next_cue_id')
                     if (found := _cue_range(project, item.get(key), probe, sequence, timeline))]
        if rows:
            low = min(low, *(row[0] for row in rows)) - margin
            high = max(high, *(row[1] for row in rows)) + margin
            if high - low <= MAX_CLIP_S * 1000 and (used == 'line' or len(rows) > 1):
                break
        used = _FALLBACK[used]
    low = max(0, low)
    total = _duration_ms(project, place.path)
    if total > place.end_ms:
        high = min(high, total)
    # Never sound that recognition was not given: the clip ends where the stretch it heard ends.
    if place.low_ms is not None:
        low = max(low, min(place.low_ms, place.start_ms))
    if place.high_ms is not None:
        high = min(high, max(place.high_ms, place.end_ms))
    if high - low > MAX_CLIP_S * 1000:
        raise ClipUnavailable('too_long')
    window = dict(path=place.path, stream_index=int(place.stream or 0), start_s=low / 1000, end_s=high / 1000,
                  suspect=(place.start_ms / 1000, place.end_ms / 1000), clock='source', vocals=False, scope=used,
                  stream_start_ms=place.stream_start_ms, heard_clock=place.heard, original_path=place.path,
                  original_range=(low / 1000, high / 1000), identity=status)
    if vocals:
        stem = _vocal_place(project, place, low, high)
        if stem is not None:
            shift = stem.start_ms - low
            window.update(path=stem.path, stream_index=0, stream_start_ms=0., heard_clock=None, vocals=True,
                          start_s=stem.start_ms / 1000, end_s=stem.end_ms / 1000,
                          suspect=((place.start_ms + shift) / 1000, (place.end_ms + shift) / 1000))
    return window


def _plan(project, item, window, rate):
    rate = max(0.25, min(2.0, float(rate or 1.0)))
    begin, end = round(window['start_s'] * 1000), round(window['end_s'] * 1000)
    length = max(1, round((end - begin) / rate))
    # One layer on the file's own clock. The mixer stretches time with atempo, which keeps the pitch.
    layer = dict(clip_id='', audio_clip_id='', asset_id='', track_id='listen-source', source_path=window['path'],
                 timeline_in_ms=begin, timeline_out_ms=begin + length, source_in_ms=begin, source_out_ms=end,
                 playback_rate=rate, gain_db=0.0, stream_index=int(window['stream_index']),
                 stream_start_ms=float(window.get('stream_start_ms') or 0.), audio_envelopes=[])
    if window.get('heard_clock') is not None:
        layer['heard_clock'] = dict(window['heard_clock'])
    suspect = tuple(round(value * 1000) for value in window['suspect'])
    identity = dict((window.get('identity') or {}))
    revision = hashlib.sha256(repr((window['path'], begin, end, rate, layer['stream_index'])).encode()).hexdigest()[:16]
    return CuePreviewPlan(uuid.uuid4().hex[:12], str(getattr(project, 'project_id', '')), revision,
                          str(item.get('id') or ''), str(item.get('text') or ''), 'source', suspect,
                          (begin, begin + length), [layer], clock='source',
                          recognition_identity={'state': identity.get('state'), 'vocals': bool(window['vocals'])})


def plan_clip(project, item, *, scope='suspect', before=DEFAULT_BEFORE, after=DEFAULT_AFTER, rate=1.0, vocals=False):
    """A source-clock plan with exactly one layer: the recognised file (or its separated vocals)."""
    return _plan(project, item, source_window(project, item, scope, before=before, after=after, vocals=vocals), rate)


# ---------------------------------------------------------------- waveform

def peaks_of(pcm, bins=240):
    """Peak per bin (0..1) of s16le stereo PCM. A second of sound costs well under a millisecond."""
    import numpy as np
    samples = np.frombuffer(pcm, dtype=np.int16)
    if samples.size < 2:
        return []
    mono = np.abs(samples[:samples.size // 2 * 2].reshape(-1, 2).astype(np.int32)).max(axis=1)
    bins = max(1, min(int(bins), mono.size))
    edges = np.linspace(0, mono.size, bins + 1).astype(np.int64)
    return (np.maximum.reduceat(mono, edges[:-1]) / 32768.0).round(4).tolist()


def _wave(window, pcm, bins):
    start, end = window['start_s'], window['end_s']
    span = max(1e-6, end - start)
    low, high = window['suspect']
    return {'peaks': peaks_of(pcm, bins),
            'suspect': (round(max(0., (low - start) / span), 4), round(min(1., (high - start) / span), 4)),
            'start_s': start, 'end_s': end, 'vocals': bool(window['vocals'])}


def waveform(project, item, *, scope='suspect', before=DEFAULT_BEFORE, after=DEFAULT_AFTER, bins=240, ready=None,
             player=None, rate=None, vocals=None):
    """Peaks of the clip for a small strip, with the suspect range as a fraction pair, or None.

    No extra decode and no second waveform service: the peaks come from the
    PCM the player already holds for this clip. Pass the :class:`ListenPlayer`
    as ``player``. When the clip is not decoded yet the result is None;
    ``ready(item_id, data)`` is then called once, after that player has
    decoded it (it is asked to decode ahead). Without a player: None."""
    if player is None:
        return None
    try:
        window = source_window(project, item, scope, before=before, after=after,
                               vocals=player.vocals if vocals is None else vocals)
        plan = _plan(project, item, window, player.rate if rate is None else rate)
    except ClipUnavailable:
        return None
    pcm = player.player.cached(plan)
    if pcm is not None:
        return _wave(window, pcm, bins)
    if ready is not None:
        player._wave_waiting(plan, window, str(item.get('id') or ''), bins, ready)
    return None


# ---------------------------------------------------------------- player

class ListenPlayer(QObject):
    """Replay, loop, rate and position around one :class:`CuePlayer`.

    States: ``loading``, ``playing``, ``paused``, ``waiting`` (the pause
    between two repeats), ``failed`` and ``''`` (stopped or finished)."""
    state_changed = Signal(str, str)      # item id, state
    failed = Signal(str, str)             # item id, one sentence for the user
    position = Signal(str, float)         # item id, seconds on the clock of the file being played
    passed = Signal(str)                  # item id: the recognised file played past the end of the doubtful range
    identity_checked = Signal(str, object)  # item id, status dict of confirm_identity
    content_checked = Signal(object)      # status dict of a file that was played before its content was compared

    def __init__(self, parent=None, player=None):
        super().__init__(parent)
        if player is None:
            from .cue_player import CuePlayer
            player = CuePlayer(self)
        self.player = player
        self.loop = False
        self.repeat_pause_ms = 600
        self.rate = 1.0
        self.before = DEFAULT_BEFORE
        self.after = DEFAULT_AFTER
        self.scope = 'suspect'
        self.vocals = False
        self.last_request = None
        self.state = ''
        self.item_id = ''
        self._item = None
        self._project = None
        self._scope = None
        self._window = None
        self._busy = False          # our own stop/start is running inside the player
        self._waves = {}
        self._checks = {}
        self._reading = ''          # the file whose content is being compared now
        self._to_read = OrderedDict()   # files waiting for that: norm path -> (project ref, item)
        self._unread = {}           # files whose comparison could not be finished: norm path -> file_stamp
        self._closed = False
        self._repeat = QTimer(self)
        self._repeat.setSingleShot(True)
        self._repeat.setTimerType(Qt.TimerType.PreciseTimer)
        self._repeat.timeout.connect(self._play_again)
        self._ticker = QTimer(self)
        self._ticker.setInterval(33)
        self._ticker.timeout.connect(self._tick)
        player.state_changed.connect(self._player_state)
        player.failed.connect(self._player_failed)
        prefetched = getattr(player, 'prefetched', None)
        if prefetched is not None:
            prefetched.connect(self._prefetched)
        self._checked.connect(self._identity_done)
        self._read.connect(self._content_done)

    _checked = Signal(str, object)
    _read = Signal(str, object)

    # -- requests
    def _prepare(self, project, item, scope):
        window = source_window(project, item, scope or self.scope, before=self.before, after=self.after,
                               vocals=self.vocals)
        return window, _plan(project, item, window, self.rate)

    def _set(self, state):
        self.state = state
        self.state_changed.emit(self.item_id, state)

    def play(self, project, item, *, scope=None):
        """Play this item's original sound now. False (and ``failed``) when it cannot be offered."""
        requested = time.perf_counter()
        self._repeat.stop()
        item_id = str(item.get('id') or '')
        if self.item_id and self.item_id != item_id and self.state:
            self._halt()
            self._set('')
        self.item_id, self._item, self._scope = item_id, item, scope
        self._project = weakref.ref(project)
        try:
            window, plan = self._prepare(project, item, scope)
        except ClipUnavailable as exc:
            self._halt()
            self._window = None
            self.last_request = None
            self._set('failed')
            self.failed.emit(item_id, str(exc))
            return False
        self._window = window
        self._check_content(project, item, window)
        hit = self.player.cached(plan) is not None
        self.last_request = dict(item_id=item_id, path=window['path'], stream_index=window['stream_index'],
                                 source_range=[window['start_s'], window['end_s']], suspect=list(window['suspect']),
                                 scope=window['scope'], rate=float(self.rate), cache_hit=hit, requested_at=requested,
                                 vocals=bool(window['vocals']), original_path=window['original_path'],
                                 original_range=list(window['original_range']), plan_request=plan.request_id)
        self.state = 'loading'
        self._passed = False
        self._busy = True
        try:
            self.player.play_plan(plan, item_id)
        finally:
            self._busy = False
        if self.player.state == 'failed':
            return False
        self._ticker.start()
        return True

    def replay(self):
        project = self._project() if self._project is not None else None
        if project is None or self._item is None:
            return False
        return self.play(project, self._item, scope=self._scope)

    def _play_again(self):
        if self.state == 'waiting' and self.loop:
            self.replay()

    def toggle(self):
        """Space: pause what plays, continue what is paused, replay what has ended."""
        if self.state in ('loading', 'playing', 'waiting'):
            self.pause()
        elif self.state == 'paused':
            self.resume()
        else:
            self.replay()

    def pause(self):
        if self.state == 'waiting':
            self._repeat.stop()
            self._paused_wait = True
            self._set('paused')
        elif self.state in ('loading', 'playing'):
            self._paused_wait = False
            self.player.pause()

    def resume(self):
        if self.state != 'paused':
            return
        if getattr(self, '_paused_wait', False):
            self._paused_wait = False
            self.replay()
        else:
            self.player.resume()
            self._ticker.start()

    def _halt(self):
        self._repeat.stop()
        self._ticker.stop()
        self._busy = True
        try:
            self.player.stop()
        finally:
            self._busy = False

    def stop(self):
        """Silence, and no further repeat."""
        was = self.state
        self._halt()
        if was:
            self._set('')

    def shutdown(self):
        self._closed = True
        self.stop()
        self._waves.clear()
        self.player.shutdown()

    def prefetch(self, project, item):
        """Decode the next item ahead. One at a time, into the player's own bounded cache; a
        request that comes while one runs is dropped. Never touches what is playing."""
        try:
            window, plan = self._prepare(project, item, None)
        except ClipUnavailable:
            return False
        self._check_content(project, item, window)
        fetch = getattr(self.player, 'prefetch', None)
        return bool(fetch(plan)) if fetch is not None else False

    def sound_verified(self, project, item):
        return sound_verified(project, item)

    def confirm_identity(self, project, item):
        """Settle an 'unconfirmed' file by reading all of it on a worker thread; answers with ``identity_checked``."""
        item_id = str(item.get('id') or '')
        if item_id in self._checks or self._closed:
            return False
        self._checks[item_id] = True

        def work():
            try:
                status = confirm_identity(project, item, cancel=lambda: self._closed)
            except Exception as exc:                       # an unreadable file proves nothing
                status = _status('unconfirmed', _item_path(project, item), confirmable=False, error=str(exc)[:200])
            try:
                self._checked.emit(item_id, status)
            except RuntimeError:
                pass                                       # the player is already gone
        threading.Thread(target=work, name='listen-identity', daemon=True).start()
        return True

    def _identity_done(self, item_id, status):
        self._checks.pop(item_id, None)
        self.identity_checked.emit(item_id, status)

    # -- the content behind an unchanged size and time
    def _check_content(self, project, item, window):
        """Compare the whole file with the recognised one, once per file, on a worker thread. The
        sound does not wait for it; ``content_checked`` says how it went."""
        if self._closed or self.content_state(window) != 'waiting':
            return
        key = _norm(window['identity']['path'])
        if key != self._reading and key not in self._to_read:
            self._to_read[key] = (weakref.ref(project), item)
            self._read_next()

    def content_state(self, window):
        """What is known about the file of this window (from :func:`source_window`): ``checked`` (it is
        the recognised file), ``waiting`` (it is being compared, or will be when it is played) or
        ``unproved`` (nothing was written down to compare with, or the comparison could not be finished)."""
        identity = window.get('identity') or {}
        if identity.get('checked'):
            return 'checked'
        if not identity.get('checkable'):
            return 'unproved'
        failed = self._unread.get(_norm(identity.get('path')))
        if failed is not None:
            try:
                if failed == file_stamp(identity['path']):
                    return 'unproved'                      # reading all of it again would end the same way
            except OSError:
                return 'unproved'
        return 'waiting'

    def _read_next(self):
        if self._reading or self._closed or not self._to_read:
            return
        key, (project_ref, item) = self._to_read.popitem(last=False)
        project = project_ref()
        if project is None:
            self._read_next()
            return
        self._reading = key

        def work():
            try:
                status = confirm_identity(project, item, cancel=lambda: self._closed)
            except Exception as exc:                       # an unreadable file proves nothing
                status = _status('same', key, recorded=True, error=str(exc)[:200])
            try:
                self._read.emit(key, status)
            except RuntimeError:
                pass                                       # the player is already gone
        threading.Thread(target=work, name='listen-content', daemon=True).start()

    def _content_done(self, key, status):
        self._reading = ''
        if self._closed:
            return
        if not status.get('checked'):
            try:
                self._unread[key] = file_stamp(status.get('path') or key)
            except OSError:
                pass
        playing = self._window is not None and _norm(self._window.get('original_path')) == key
        if status.get('state') == 'replaced' and playing and self.state in ('loading', 'playing', 'paused', 'waiting'):
            self._halt()                                   # another file under the same name, size and time
            self._window = None
            self._set('failed')
            self.failed.emit(self.item_id, status['message'])
        self.content_checked.emit(status)
        self._read_next()

    # -- waveform
    def evidence_clip(self, project, item):
        """Up to three seconds around the heard word, from this playback only. No extra decode."""
        request, plan = self.last_request or {}, self.player.last_plan
        if (not self._passed or not request or request.get('vocals') or request['item_id'] != item.get('id')
                or plan is None or plan.request_id != request['plan_request']
                or self._project() is not project or not self.sound_verified(project, item)):
            return None
        pcm = self.player.cached(plan)
        if not pcm:
            return None
        from .cue_audio_preview import SAMPLE_RATE
        import numpy as np
        centre = (sum(request['suspect'])/2 - request['source_range'][0]) / request['rate']
        first = max(0, round((centre - 1.5)*SAMPLE_RATE))
        chunk = pcm[first*4:(first + SAMPLE_RATE*3)*4]   # 48 kHz stereo s16le
        if len(chunk) < 12:
            return None
        mono = np.frombuffer(chunk, dtype='<i2', count=len(chunk)//12*6).reshape(-1, 6).mean(axis=1)
        return mono.astype('<i2').tobytes(), len(mono)/16000.

    def waveform(self, bins=240):
        """Peaks of the clip that is loaded now, or None before its sound is decoded."""
        if self._window is None or self.player.last_plan is None:
            return None
        pcm = self.player.cached(self.player.last_plan)
        return _wave(self._window, pcm, bins) if pcm is not None else None

    def _wave_waiting(self, plan, window, item_id, bins, ready):
        from .cue_audio_preview import preview_cache_key
        try:
            key = preview_cache_key(plan)
        except Exception:
            return
        if len(self._waves) >= 8:
            self._waves.pop(next(iter(self._waves)))
        self._waves[key] = (plan, window, item_id, bins, ready)
        fetch = getattr(self.player, 'prefetch', None)
        if fetch is not None:
            fetch(plan)

    def _prefetched(self, key):
        waiting = self._waves.pop(key, None)
        if waiting is None:
            return
        plan, window, item_id, bins, ready = waiting
        pcm = self.player.cached(plan)
        if pcm is not None:
            ready(item_id, _wave(window, pcm, bins))

    def _flush_waves(self):
        for key, (plan, window, item_id, bins, ready) in list(self._waves.items()):
            pcm = self.player.cached(plan)
            if pcm is not None:
                del self._waves[key]
                ready(item_id, _wave(window, pcm, bins))

    # -- player events
    def _player_state(self, key, state):
        if self._busy and state == '':
            return                                         # our own stop before the next start
        if str(key) != self.item_id:
            return
        if state == 'playing':
            self._flush_waves()
        if state == '':
            self._ticker.stop()
            if self.state == 'playing':
                self._past_suspect()                       # the clip ran to its end
            if self.loop and self.state in ('loading', 'playing') and self._item is not None:
                self._set('waiting')
                self._repeat.start(max(0, int(self.repeat_pause_ms)))
                return
        if state == 'failed':
            return                                         # reported with its sentence by _player_failed
        self._set(state)

    def _player_failed(self, message):
        self._repeat.stop()
        self._ticker.stop()
        self._set('failed')
        self.failed.emit(self.item_id, str(message))

    def _tick(self):
        if self.state != 'playing' or self._window is None:
            if self.state != 'loading':
                self._ticker.stop()
            return
        played = self.player.position_ms()
        if played is None:
            return
        at = self._window['start_s'] + played / 1000 * float((self.last_request or {}).get('rate') or 1.0)
        if at >= float(self._window['suspect'][1]):
            self._past_suspect()
        self.position.emit(self.item_id, min(at, self._window['end_s']))

    def _past_suspect(self):
        """Once per play. Separated vocals are a help for the ear and prove nothing about the recognised
        file, so they never count."""
        request = self.last_request or {}
        if self._passed or not request or request.get('vocals') or request.get('item_id') != self.item_id:
            return
        self._passed = True
        self.passed.emit(self.item_id)
