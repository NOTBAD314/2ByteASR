"""Judge an export against a plan: which picture, which sound and which caption came out when."""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

import numpy as np

from . import identity, probe, sound, subtitles
from .engines import clip_sound
from .findings import Report
from .identity import NONE
from .timeline import GAP, RULES, SNAP, START, Plan

BLACK = (0, 0)
UNREADABLE = (NONE, NONE)
SILENT = 10 ** (-60 / 20)


@dataclass(frozen=True)
class Tolerance:
    """What is accepted without a remark. Measured values are always reported."""
    sound_ms: float = 1.0                # position of sound inside a clip
    stretched_ms: float = 45.0           # the same where the speed is changed (length of one stretch window)
    seam_ms: float = 1.0                 # where one clip's sound ends and the next begins
    lossy_seam_ms: float = 3.0           # the same after AAC, Opus or MP3
    gap_ms: float = 2.0                  # shortest hole that counts
    tail_ms: float = 25.0                # codec padding that may follow the programme, if silent
    drift_ms: float = 2.0                # change of the offset from start to end


def analyse(plan: Plan, sources, export, *, rule: str = SNAP, rect=None, tolerance=Tolerance(),
            subtitle_files=(), captions: bool | None = None, media=None) -> Report:
    report = Report(plan.name, str(export), rule)
    media = media or probe.read(export, rect=rect)
    report.notes += media.notes
    zero = media.origin
    if media.pictures is not None and len(media.pictures):
        zero = min(media.pictures.pts) * media.pictures.time_base
        _pictures(report, plan, sources, media, rule)
        if plan.cues and (captions or (captions is None and media.pictures.text.any())):
            _captions(report, plan, media, rule)
        elif plan.cues and captions is None and not subtitle_files:
            report.notes.append('畫面上沒有偵測到燒錄字幕，未檢查字幕時間')
            report.inconclusive = True
    elif plan.clips:
        report.notes.append('匯出檔沒有影片')
    if media.stream('audio') and any(sources[c.source].audio for c in plan.sound_clips):
        _sound(report, plan, sources, media, zero, tolerance)
    elif any(sources[c.source].audio for c in plan.sound_clips):
        report.notes.append('匯出檔沒有音軌，未檢查聲音')
    for path in subtitle_files:
        _subtitle_file(report, plan, path)
    report.findings.sort(key=lambda f: (f.at, f.symptom))
    return report


# ---------------------------------------------------------------- pictures

def _tokens(plan, sources, rule):
    return [BLACK if frame == GAP else (sources[plan.clips[owner].source].key, frame)
            for owner, frame in plan.pictures(sources, rule)]


def _observed(pictures) -> list:
    out = []
    for key, frame, luma in zip(pictures.keys, pictures.frames, pictures.luma):
        out.append((int(key), int(frame)) if key != NONE else BLACK if luma < 24 else UNREADABLE)
    return out


def align(expected, actual, band: int = 40):
    """Cheapest edit script: ``[(op, expected index, actual index)]``, op in = r(eplace) d(rop) i(nsert)."""
    low = 0
    while low < min(len(expected), len(actual)) and expected[low] == actual[low]:
        low += 1
    tail = 0
    while tail < min(len(expected), len(actual)) - low and expected[-1 - tail] == actual[-1 - tail]:
        tail += 1
    left, right = expected[low:len(expected) - tail], actual[low:len(actual) - tail]
    script = [('=', i, i) for i in range(low)]
    middle = _edit(left, right, band + abs(len(left) - len(right)))
    script += [(op, i + low, j + low) for op, i, j in middle]
    script += [('=', len(expected) - tail + i, len(actual) - tail + i) for i in range(tail)]
    return script


def _edit(left, right, band):
    if not left:
        return [('i', 0, j) for j in range(len(right))]
    if not right:
        return [('d', i, 0) for i in range(len(left))]
    far, rows, back = 10 ** 9, len(left) + 1, []
    previous = {j: j * 10 for j in range(min(band, len(right)) + 1)}
    back.append({j: 'i' for j in previous})
    for i in range(1, rows):
        current, moves = {}, {}
        for j in range(max(0, i - band), min(len(right), i + band) + 1):
            best, move = previous.get(j, far) + 10, 'd'
            if j:
                a, b = left[i - 1], right[j - 1]
                # A neighbour of the wanted picture is a likelier replacement than a stranger.
                change = 0 if a == b else 9 if a[0] == b[0] and abs(a[1] - b[1]) <= 2 else 12
                cost = previous.get(j - 1, far) + change
                if cost <= best:
                    best, move = cost, '=' if not change else 'r'
                cost = current.get(j - 1, far) + 10
                if cost < best:
                    best, move = cost, 'i'
            current[j], moves[j] = best, move
        previous = current
        back.append(moves)
    i, j, out = len(left), len(right), []
    while i or j:
        move = back[i].get(j, 'd') if i else 'i'
        if move == 'i':
            j -= 1
        elif move == 'd':
            i -= 1
        else:
            i, j = i - 1, j - 1
        out.append((move, i, j))
    return out[::-1]


def _kept_ranges(plan, sources):
    """``{source key: [(first frame, last frame)]}`` a viewer is meant to see, for any rule.

    A frame of which no more than one storage step was kept counts as deleted: rounding alone
    can leave that much of it behind.
    """
    out = {}
    for clip in plan.clips:
        track = sources[clip.source].video
        if track:
            out.setdefault(sources[clip.source].key, []).append(plan.kept(clip, track, plan.quantum))
    return out


def _pictures(report, plan, sources, media, rule):
    pictures = media.pictures
    expected, actual = _tokens(plan, sources, rule), _observed(pictures)
    others = {name: _tokens(plan, sources, name) for name in RULES if name != rule}
    kept, period = _kept_ranges(plan, sources), 1 / plan.fps
    script = align(expected, actual)
    wrong = [step for step in script if step[0] != '=']
    # A sequence that another rule predicts from end to end is that rule, not a set of mistakes.
    whole = next((name for name, tokens in others.items() if wrong and tokens == actual), None)
    known = {name: {(op, i, j) for op, i, j in align(expected, tokens) if op != '='} if wrong else set()
             for name, tokens in others.items()}
    coded = media.packets.get(media.stream('video')['index'], [])
    lost_in_decoder = len(coded) - len(pictures) if coded else 0
    report.stats |= {'影格數': f'{len(actual)}（應為 {len(expected)}）', '影格差異': len(wrong),
                     '最弱辨識餘裕': round(float(pictures.margin[pictures.keys != NONE].min()), 2)
                     if (pictures.keys != NONE).any() else 0}
    if whole:
        report.stats['相符的規則'] = whole
    last_real = max((j for j, token in enumerate(actual) if token != BLACK), default=-1)
    shift, shifts = 0, []
    for op, i, j in script:
        if op in 'id':
            shift += 1 if op == 'i' else -1
            shifts.append((j, shift))
        if op == '=':
            continue
        cause = 'timing'
        for name in RULES:
            if name in known and (whole == name or (op, i, j) in known[name] and
                                  (op == 'd' or others[name][min(j, len(others[name]) - 1)] == actual[j])):
                cause = 'quantization' if {name, rule} == {START, SNAP} else 'rule'
                break
        at = float(j * period)
        if op == 'd':
            symptom, detail = 'FRAME_MISSING', f'應有 {_name(expected[i])}'
            if lost_in_decoder > 0 and cause == 'timing':
                cause, detail = 'decoder', detail + f'；檔案有 {len(coded)} 個影像封包，解碼只輸出 {len(actual)} 格'
            report.add(symptom, cause, at, j, amount='少 1 格', detail=detail)
            continue
        got, before = actual[j], actual[j - 1] if j else None
        want = expected[i] if op == 'r' else None
        detail = f'看到 {_name(got)}' + (f'，應為 {_name(want)}' if want is not None else '')
        amount = '多 1 格' if op == 'i' else '1 格'
        if got == BLACK:
            symptom = 'TAIL_BLACK' if j > last_real else 'BLACK_FRAME'
        elif got == UNREADABLE:
            symptom, extra = _unreadable(media, plan, sources, j, want or before)
            cause = 'lossy' if symptom == 'FRAME_UNREADABLE' and extra.startswith('壓縮') else cause
            detail += '；' + extra
        elif not any(low <= got[1] <= high for low, high in kept.get(got[0], ())):
            symptom = 'SEAM_DELETED_PICTURE'
        elif got == before:
            symptom = 'FRAME_REPEATED' if op == 'r' else 'FRAME_EXTRA'
        else:
            symptom = 'FRAME_EXTRA' if op == 'i' else 'FRAME_WRONG'
        report.add(symptom, cause, at, j, amount=amount, detail=detail)
    _merge(report)
    if shifts:
        steps = [b - a for (_, a), (_, b) in zip([(0, 0)] + shifts, shifts)]
        same_way = abs(shifts[-1][1]) >= 2 and abs(sum(steps)) >= .8 * len(steps)
        if same_way and shifts[-1][0] - shifts[0][0] > len(actual) / 3:
            report.add('DRIFT', 'timing', float(shifts[-1][0] * period), shifts[-1][0], len(steps),
                       f'{shifts[-1][1]:+d} 格', '同方向的增減格分布在全片，畫面越後面差越多')
        report.stats['片尾畫面位移'] = f'{shifts[-1][1]:+d} 格'
    _clock(report, plan, media)


def _name(token) -> str:
    return '黑畫面' if token == BLACK else '無法辨識的畫面' if token == UNREADABLE else f'來源 {token[0]} 第 {token[1]} 格'


def _merge(report):
    """Neighbouring findings of one kind become one with a count."""
    out = []
    for item in report.findings:
        last = out[-1] if out else None
        if (last and last.symptom == item.symptom and last.cause == item.cause and item.frame is not None
                and last.frame is not None and item.frame in (last.frame + last.count, last.frame + last.count - 1)
                and item.symptom != 'DRIFT'):
            last.count += 1
        else:
            out.append(item)
    report.findings[:] = out


def _unreadable(media, plan, sources, index, near):
    """Tell a badly compressed picture from two pictures mixed together, by fitting both."""
    pixel = _one_picture(media.path, index)
    if pixel is None or near in (None, BLACK, UNREADABLE):
        return 'FRAME_UNREADABLE', '沒有可比對的鄰近畫面'
    key, frame = near
    area = slice(identity.COPIES[0], identity.COPIES[1] + identity.ROWS * identity.CELL_H)
    candidates = [k for k in range(max(0, frame - 3), frame + 4)]
    basis = np.stack([np.frombuffer(identity.picture(key, k), np.uint8)[:identity.WIDTH * identity.HEIGHT]
                      .reshape(identity.HEIGHT, identity.WIDTH)[area].ravel() for k in candidates]).astype(float)
    target = pixel[area].ravel().astype(float)
    weights = np.linalg.lstsq(np.vstack([basis, np.ones(basis.shape[1])]).T, target, rcond=None)[0][:-1]
    strong = [(candidates[i], w) for i, w in enumerate(weights) if w > .12]
    if len(strong) >= 2:
        return 'FRAME_BLENDED', '混合了 ' + '、'.join(f'第 {k} 格 {w:.0%}' for k, w in strong)
    if len(strong) == 1:
        return 'FRAME_UNREADABLE', f'壓縮太重，但內容接近第 {strong[0][0]} 格（{strong[0][1]:.0%}）'
    return 'FRAME_UNREADABLE', '與鄰近畫面都不相似'


def _one_picture(path, index):
    from .ff import ffmpeg
    data = ffmpeg('-i', path, '-map', '0:v:0', '-vf',
                  f'select=eq(n\\,{index}),scale={identity.WIDTH}:{identity.HEIGHT}:flags=area,format=gray',
                  '-fps_mode', 'passthrough', '-frames:v', '1', '-f', 'rawvideo', 'pipe:1')
    size = identity.WIDTH * identity.HEIGHT
    return np.frombuffer(data[:size], np.uint8).reshape(identity.HEIGHT, identity.WIDTH) if len(data) >= size else None


def _clock(report, plan, media):
    """Are the pictures shown on the output lattice, to within the container's own tick?"""
    pictures = media.pictures
    pts = np.array(pictures.pts, dtype=object)
    base, first, period = pictures.time_base, pts[0], 1 / plan.fps
    worst, at = Fraction(0), 0
    for i, tick in enumerate(pts):
        off = (tick - first) * base - i * period
        if abs(off) > abs(worst):
            worst, at = off, i
    slack = max(base, Fraction(1, 1_000_000)) / 2
    report.stats['影格時間最大偏差'] = f'{float(worst) * 1000:+.3f} ms（容器刻度 {float(base) * 1000:.3f} ms）'
    if abs(worst) > slack:
        cause = 'container' if abs(worst) <= base else 'timing'
        report.add('FRAME_TIME', cause, float(at * period), at, amount=f'{float(worst) * 1000:+.3f} ms',
                   detail=f'第 {at} 格的 PTS 不在輸出格線上；容器刻度 {base}')


# ---------------------------------------------------------------- sound

def _sound(report, plan, sources, media, zero, tolerance):
    item = media.stream('audio')
    rate, lossless = int(item['sample_rate']), item['codec_name'].startswith(('pcm', 'flac', 'alac'))
    data = probe.samples(media.path)
    track = probe.audio_track(media, item)
    lead = (track.start + media.origin - zero) * rate         # export time of the first decoded sample
    at_rate = Plan(plan.fps, plan.clips, plan.duration, plan.start, plan.sound, (), rate, plan.quantum, plan.name)
    segments = [s for s in at_rate.sound_segments() if sources[s[2].source].audio]
    total = at_rate.sample_count()
    offset = int(round(float(lead)))
    heard = np.zeros(max(total, len(data) + offset, 1))
    source_part = data[max(0, -offset):]
    heard[max(0, offset):max(0, offset) + len(source_part)] = source_part[:len(heard) - max(0, offset)]
    fraction = float(lead) - offset
    points, strangers = _follow(at_rate, sources, segments, heard, rate, tolerance)
    inside = [p for p in points if p[3] == 1]
    shift = float(np.median([p[1] for p in inside])) if inside else 0.
    report.stats |= {'音訊取樣數': f'{len(data)}（應為 {total}）', '音訊開頭時間': f'{float(lead) / rate * 1000:+.3f} ms',
                     '音訊位置偏移中位數': f'{(shift + fraction) / rate * 1000:+.4f} ms'}
    limit = tolerance.sound_ms * rate / 1000
    drift = _drift(inside, rate)
    aligned = 0
    if inside:
        worst = max(inside, key=lambda p: abs(p[1] - shift))
        report.stats['音訊位置最大離差'] = f'{(worst[1] - shift) / rate * 1000:+.4f} ms'
        clips = {}
        for point in inside:
            clips.setdefault(point[4], []).append(point)
        own = {i: float(np.median([p[1] for p in some])) for i, some in clips.items()}
        together = max(own.values()) - min(own.values()) <= limit
        if abs(drift[0]) > tolerance.drift_ms:
            report.add('DRIFT', 'timing', float(inside[-1][0]) / rate, None, 1, f'{drift[0]:+.2f} ms',
                       f'聲音相對畫面的位置隨時間改變，約 {drift[1]:+.0f} ppm')
        elif together:
            aligned = int(round(shift))
            if abs(shift + fraction) > limit:
                priming = _priming(shift + fraction, rate, item['codec_name'])
                report.add('AUDIO_OFFSET', 'container' if priming else 'timing', 0., None, 1,
                           f'{(shift + fraction) / rate * 1000:+.2f} ms', priming or '整條聲音平移')
        else:
            for i, error in own.items():
                if abs(error) > limit:
                    # Matroska, WebM and FLV keep whole milliseconds: a seek into them lands one off.
                    clock = sources[segments[i][2].source].audio[segments[i][2].stream].tick
                    coarse = clock >= Fraction(1, 2000) and abs(error) <= limit + float(clock) * rate
                    report.add('AUDIO_OFFSET', 'container' if coarse else 'timing', segments[i][0] / rate, None, 1,
                               f'{error / rate * 1000:+.2f} ms', f'只有第 {i} 段聲音平移'
                               + (f'；來源容器的時間刻度是 {float(clock) * 1000:g} ms' if coarse else ''))
        if abs(drift[0]) <= tolerance.drift_ms:
            for at, error, _, _, i in inside:
                if abs(error - own[i]) > limit:
                    report.add('AUDIO_WRONG', 'timing', at / rate, None, 1, f'{(error - own[i]) / rate * 1000:+.2f} ms',
                               '片段中間的聲音跳到另一個位置')
                    break
    stretched = [p for p in points if p[3] != 1]
    if stretched:
        worst = max(stretched, key=lambda p: abs(p[1]))
        report.stats['變速音訊位置最大偏差'] = f'{worst[1] / rate * 1000:+.2f} ms'
        if abs(worst[1]) > tolerance.stretched_ms * rate / 1000:
            report.add('AUDIO_WRONG', 'timing', worst[0] / rate, None, 1, f'{worst[1] / rate * 1000:+.2f} ms',
                       '變速片段的聲音位置超出拉伸視窗')
    holes = _holes(report, sources, segments, heard, aligned, rate, tolerance)
    late = _seams(report, at_rate, sources, segments, heard, aligned, rate,
                  tolerance.seam_ms if lossless else tolerance.lossy_seam_ms, holes)
    for at, end, *found in _joined(strangers, rate):
        if _belongs(sources, segments, at - aligned, *found, rate):
            continue                                         # right place once the shared offset is taken out
        before = [s for s in segments if abs(s[1] + aligned - at) < rate // 50]
        overrun = any(_belongs(sources, [(s[0], at + rate, *s[2:])], at - aligned, *found, rate) for s in before)
        if any(abs(at - seam - aligned) < rate // 20 for seam in late):
            continue                                         # the seam already says so, more exactly
        text, kept = _describe(plan, *found)
        kept = kept and not overrun
        report.add('AUDIO_WRONG' if kept else 'AUDIO_RESIDUE', 'timing', at / rate, None, 1,
                   f'約 {(end - at) / rate * 1000:.0f} ms', text)
    _tail(report, sources, heard, total + aligned, len(data) + offset, rate, tolerance)


def _follow(plan, sources, segments, heard, rate, tolerance):
    """Locate short windows of every clip: ``(output sample, error in output samples, score, speed)``."""
    size, reach = rate // 50, rate // 10
    room = sum(max(0, high - low - size) for low, high, _, _ in segments)
    step = max(size // 2, room // 3000)
    points, strangers = [], []
    for number, (low, high, clip, begin) in enumerate(segments):
        others = [s for s in segments if s[2] is not clip and s[0] < high and s[1] > low]
        width = min(size, max(rate // 200, (high - low) * 2 // 3))
        source = sources[clip.source]
        if clip.stream >= len(source.audio) or high - low < rate // 200:
            continue
        track = source.audio[clip.stream]
        for at in range(low, high - width + 1, step):
            piece = heard[at:at + width]
            middle = begin + Fraction(at - low, rate) * clip.rate
            if middle < track.start or middle + Fraction(width, rate) > track.stop:
                continue                                     # nothing to find outside the stream
            if np.sqrt(np.mean(piece ** 2)) < SILENT * 3:
                continue                                     # holes are looked for separately
            reference = clip_sound(source, clip.stream, track, middle - Fraction(reach, rate), width + 2 * reach, rate)
            place, score = sound.correlate(piece, reference)
            if score > .55:
                points.append((at + width / 2, (reach - place) / float(clip.rate), score, clip.rate, number))
            elif not others and clip.rate == 1 and len(strangers) < 40:
                found = _search(sources, piece, rate)
                if found:
                    strangers.append((at, at + width, *found))
    return points, strangers


def _joined(strangers, rate):
    """Windows that continue one another become one stretch of misplaced sound."""
    out = []
    for item in strangers:
        last = out[-1] if out else None
        if (last and item[2:4] == last[2:4] and item[0] <= last[1] + rate // 50
                and abs((item[4] - last[4]) - (item[0] - last[0]) / rate) < .002):
            out[-1] = (last[0], item[1], *last[2:])
        else:
            out.append(item)
    return out


def _belongs(sources, segments, at, name, stream, seconds, score, rate):
    """Does the plan itself put this sound here?"""
    return any(low - rate // 50 <= at < high and clip.source == name and clip.stream == stream
               and abs(float(begin) + (at - low) / rate * float(clip.rate) - seconds) < .002
               for low, high, clip, begin in segments)


def _search(sources, piece, rate):
    """Where in any source this sound is from: (source name, stream, seconds, score)."""
    best = None
    for name, source in sources.items():
        for i, track in enumerate(source.audio):
            reference = sound.programme(sound.stream_key(source.key, i), Fraction(track.samples, track.rate), rate)
            place, score = sound.correlate(piece, reference)
            if score > .6 and (best is None or score > best[3]):
                best = (name, i, float(track.start) + place / rate, score)
    return best


def _describe(plan, name, stream, seconds, score):
    kept = any(c.source == name and float(c.src_in) - .002 <= seconds < float(c.src_out) + .002 for c in plan.sound_clips)
    return (f'聽到來源 {name} 音軌 {stream} 從 {seconds:.4f} 秒起的聲音'
            + ('（在保留範圍內，但位置不對）' if kept else '（屬於已刪除的部分）') + f'，相關係數 {score:.2f}'), kept


def _drift(points, rate):
    """(offset change over the export in ms, slope in ppm) of a robust straight line."""
    if len(points) < 8:
        return 0., 0.
    x, y = np.array([p[0] for p in points]), np.array([p[1] for p in points])
    span = x[-1] - x[0]
    if span <= 0:
        return 0., 0.
    third = max(2, len(x) // 5)
    slope = (np.median(y[-third:]) - np.median(y[:third])) / max(1., np.median(x[-third:]) - np.median(x[:third]))
    line = y - slope * (x - x[0])
    if np.median(np.abs(line - np.median(line))) > rate / 200:       # not a line at all
        return 0., 0.
    return float(slope * span / rate * 1000), float(slope * 1e6)


def _priming(samples, rate, codec):
    known = {'aac': (1024, 2048, 2112, 1600), 'opus': (312,), 'mp3': (1105, 529)}.get(codec, ())
    for count in known:
        if abs(abs(samples) - count) <= 2:
            return f'等於 {codec} 的 {count} 個前置取樣：容器沒有標示編碼延遲'
    return ''


def _reference_window(sources, segment, start, count, rate):
    """What one clip would sound like from output sample ``start``, also outside its own range."""
    low, _, clip, begin = segment
    item = sources[clip.source]
    if clip.stream >= len(item.audio):
        return np.zeros(count)
    return clip.gain * clip_sound(item, clip.stream, item.audio[clip.stream],
                                  begin + Fraction(start - low, rate) * clip.rate, count, rate, clip.rate)


def _seams(report, plan, sources, segments, heard, shift, rate, limit_ms, holes=()):
    """Exactly where the sound of one clip gives way to the next (or to silence)."""
    reach, measured, wrong = rate // 10, [], []
    for seam in plan.seams():
        if any(a - rate // 200 <= seam + shift <= b + rate // 200 for a, b in holes):
            continue                                         # a hole at the seam is reported as a hole
        before = [s for s in segments if s[1] == seam]
        after = [s for s in segments if s[0] == seam]
        others = [s for s in segments if s[0] < seam < s[1]]
        if others or len(before) > 1 or len(after) > 1 or (not before and not after) or seam == 0:
            continue
        first, second = before[0] if before else None, after[0] if after else None
        if any(s and s[2].rate != 1 for s in (first, second)):
            continue                                         # a stretched waveform has no exact seam
        if first and second and first[2].source == second[2].source and first[2].stream == second[2].stream:
            jump = second[3] - (first[3] + Fraction(seam - first[0], rate))
            if abs(jump) * rate < 1:
                continue                                     # a razor cut nobody can hear
        room_left = min(reach, (seam - first[0]) if first else reach, seam)
        room_right = min(reach, (second[1] - seam) if second else reach)
        room_left = min(room_left, seam + shift)              # stay inside the file
        start, count = seam - room_left, min(room_left + room_right, len(heard) - seam - shift + room_left)
        if room_left <= 0 or count <= room_left:
            continue
        piece = heard[start + shift:start + shift + count]
        a = _reference_window(sources, first, start, count, rate) if first else np.zeros(count)
        b = _reference_window(sources, second, start, count, rate) if second else np.zeros(count)
        if min(np.abs(a - b).max(), count / rate * 1000) < .01:
            continue
        place = sound.change_point(piece, a, b) - room_left
        best = np.concatenate([a[:room_left + place], b[room_left + place:]])
        residual = np.mean((piece - best) ** 2) / max(np.mean(best ** 2), 1e-9)
        if residual > .5:
            continue                                         # neither side: reported by the windows
        if place and not _proves(piece, a, b, *sorted((room_left, room_left + place))):
            place = 0
        measured.append(place / rate * 1000)
        if abs(place) > limit_ms * rate / 1000:
            late = place > 0
            if (late and first) or (not late and second):
                wrong.append(seam)
                name = first[2].source if late else second[2].source
                detail = (f'來源 {name} 在剪輯點後還響了 {place / rate * 1000:.2f} ms' if late else
                          f'來源 {name} 比剪輯點早 {-place / rate * 1000:.2f} ms 出現')
                report.add('AUDIO_RESIDUE', 'quantization' if abs(place) <= rate * plan.quantum * 3 / 2 else 'timing',
                           seam / rate, None, 1, f'{place / rate * 1000:+.2f} ms', detail)
    if measured:
        report.stats['音訊接縫'] = f'{len(measured)} 處，最大偏差 {max(measured, key=abs):+.3f} ms'
    return wrong


def _proves(piece, a, b, low, high) -> bool:
    """Do these samples really tell the two sounds apart, or would silence do as well?

    Where a source ends exactly at the cut, both sides continue as silence and any position fits.
    """
    apart = np.sum((a[low:high] - b[low:high]) ** 2)
    level = np.mean(np.concatenate([a, b]) ** 2)
    gain = abs(np.sum((piece[low:high] - a[low:high]) ** 2 - (piece[low:high] - b[low:high]) ** 2))
    return apart > .01 * level * (high - low) and gain > .5 * apart


def _holes(report, sources, segments, heard, shift, rate, tolerance):
    """Silence where the plan has sound."""
    block = max(8, rate // 2000)
    limit = max(1, int(tolerance.gap_ms * rate / 1000 / block))
    level = np.sqrt(np.add.reduceat(heard ** 2, np.arange(0, len(heard), block)) / block)
    wanted = np.zeros(len(level), bool)
    for low, high, _, _ in segments:
        a, b = (low + shift) // block + 1, (high + shift) // block - 1
        wanted[max(0, a):max(0, b)] = True
    quiet = (level < SILENT * 2) & wanted
    found, last = [], min(max((high for _, high, _, _ in segments), default=0) + shift, len(heard))
    runs = np.flatnonzero(np.diff(np.concatenate([[0], quiet.astype(int), [0]])))
    for a, b in zip(runs[::2], runs[1::2]):
        if b - a < limit or not _has_sound(sources, segments, a * block - shift, b * block - shift, rate):
            continue
        ms, found = (b - a) * block / rate * 1000, found + [(a * block, b * block)]
        if b * block >= last - 2 * block:
            report.add('AUDIO_LENGTH', 'timing', a * block / rate, None, 1, f'{-ms:.1f} ms', '聲音提早結束')
            continue
        report.add('AUDIO_SILENCE' if ms >= 100 else 'AUDIO_GAP', 'timing', a * block / rate, None, 1, f'{ms:.1f} ms',
                   '應該有聲音的地方是靜音')
    return found


def _has_sound(sources, segments, low, high, rate):
    """The source itself may have ended or not begun; that silence belongs there."""
    middle = (low + high) // 2
    for first, last, clip, begin in segments:
        if first <= middle < last:
            source = begin + Fraction(middle - first, rate) * clip.rate
            track = sources[clip.source].audio[clip.stream]
            return track.start <= source < track.stop
    return False


def _tail(report, sources, heard, end, stop, rate, tolerance):
    extra = heard[end:stop]
    if end > 0 and stop < end - rate * tolerance.gap_ms / 1000 and 'AUDIO_LENGTH' not in report.symptoms():
        report.add('AUDIO_LENGTH', 'timing', stop / rate, None, 1, f'{(stop - end) / rate * 1000:+.1f} ms', '聲音提早結束')
        return
    if len(extra) < rate // 200:
        return
    loud = np.flatnonzero(np.abs(extra) > SILENT * 20)
    if len(loud) and loud[-1] > rate * tolerance.gap_ms * 2 / 1000:
        report.add('AUDIO_RESIDUE', 'timing', end / rate, None, 1, f'{loud[-1] / rate * 1000:+.1f} ms', '計畫結束後還有聲音')
    elif len(extra) > tolerance.tail_ms * rate / 1000:
        report.add('AUDIO_LENGTH', 'container', end / rate, None, 1, f'{len(extra) / rate * 1000:+.1f} ms',
                   '結尾多出靜音，超過一個編碼封包')


# ---------------------------------------------------------------- captions

def _captions(report, plan, media, rule):
    """First and last picture on which each burnt-in cue is visible, told apart by its width."""
    pictures, count = media.pictures, len(media.pictures)
    ranges = [plan.cue_frames(cue, rule) for cue in plan.cues]
    checked = 0
    for number, (cue, (low, high)) in enumerate(zip(plan.cues, ranges)):
        if high <= low:
            continue
        inner = range(min(count, low + (high - low) // 4), min(count, max(low + 1, high - (high - low) // 4)))
        widths = [pictures.text_width[i] for i in inner if pictures.text[i]]
        if not widths:
            report.add('CUE_MISSING', 'timing', float(low / plan.fps), low, detail=f'字幕 {cue.index} 沒有出現')
            continue
        own, checked = float(np.median(widths)), checked + 1
        here = lambda i: 0 <= i < count and pictures.text[i] and abs(pictures.text_width[i] - own) <= .03
        middle = inner[len(inner) // 2]
        first = last = middle
        while here(first - 1):
            first -= 1
        while here(last + 1):
            last += 1
        last += 1
        _edge(report, plan, cue, 'CUE_EARLY', 'CUE_LATE', first, low, cue.begin, rule)
        if last < count or high < count:
            _edge(report, plan, cue, 'CUE_END_EARLY', 'CUE_END_LATE', last, high, cue.end, rule)
    report.stats['燒錄字幕'] = f'檢查 {checked} 句'


def _edge(report, plan, cue, early, late, seen, want, time, rule):
    if seen == want:
        return
    cause = 'timing'
    if any(plan.first_frame(time, other) == seen for other in RULES if other != rule):
        cause = 'quantization'
    elif seen in {plan.first_frame(moment, r) for moment in subtitles.stored_as_ass(time) for r in RULES}:
        cause = 'quantization'
    report.add(early if seen < want else late, cause, float(seen / plan.fps), seen, amount=f'{seen - want:+d} 格',
               detail=f'字幕 {cue.index}：第 {seen} 格，應為第 {want} 格')


def _subtitle_file(report, plan, path):
    cues, quantum = subtitles.read(path)
    name = Path(path).name
    if len(cues) != len(plan.cues):
        report.notes.append(f'{name} 有 {len(cues)} 句，計畫有 {len(plan.cues)} 句')
    worst = Fraction(0)
    for number, cue in enumerate(plan.cues):
        if number >= len(cues):
            report.add('CUE_MISSING', 'timing', float(cue.begin - plan.start), detail=f'{name} 缺少字幕 {cue.index}')
            continue
        for want, got, early, late in ((cue.begin, cues[number].begin, 'CUE_EARLY', 'CUE_LATE'),
                                       (cue.end, cues[number].end, 'CUE_END_EARLY', 'CUE_END_LATE')):
            off = got - (want - plan.start)
            worst = max(worst, abs(off))
            if abs(off) > plan.quantum / 2:
                report.add(early if off < 0 else late, 'quantization' if abs(off) <= quantum else 'timing',
                           float(want - plan.start), amount=f'{float(off) * 1000:+.1f} ms',
                           detail=f'{name} 字幕 {cue.index}（格式刻度 {float(quantum) * 1000:g} ms）')
    report.stats[name] = f'{min(len(cues), len(plan.cues))} 句，最大偏差 {float(worst) * 1000:.1f} ms'
