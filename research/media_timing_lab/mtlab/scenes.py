"""The standard scenes: which sources, which cuts, and the question each one asks.

A scene holds no answers. ``answers`` computes them from the plan and the sources' clocks, and
the dataset keeps them on file so that a later change of the model cannot pass unnoticed.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
import random

from .synth import Picture, Recipe, Sound
from .timebase import MS, RATES, as_fraction, floor
from .timeline import GAP, SNAP, Clip, Cue, Plan, ripple_delete, sequence, split, stored


@dataclass(frozen=True)
class Scene:
    id: str
    title: str
    question: str
    recipes: dict
    plan: Plan
    group: str = ''
    heavy: bool = False                 # skipped by quick runs


def source(name, key, fps='30', seconds='4', *, codec='libx264', box='mp4', gop=250, b=3, start='0', vfr='', seed=1,
           audio='aac', rate=48000, audio_start='0', audio_seconds=None, tracks=1) -> Recipe:
    sound = tuple(Sound(audio, rate, str(audio_seconds or seconds), audio_start, 1 + i) for i in range(tracks)) if audio else ()
    return Recipe(name, key, box, Picture(str(fps), vfr, seed, str(seconds), start, codec, gop, b if codec != 'prores_ks' else 0,
                                          b > 2, False), sound)


def plain(rate: str) -> Recipe:
    """The ordinary source of one frame rate, shared by every scene that needs nothing special."""
    fps = RATES[rate]
    return source(f'src-{_clean(rate)}', 30 + list(RATES).index(rate), fps, _seconds(rate))


def _seconds(rate: str) -> int:
    return 4 if RATES[rate] < 100 else 3


def _clean(text) -> str:
    return str(text).replace('.', '_').replace('/', '_')


def _plan(pieces, fps, name, **kwargs) -> Plan:
    return stored(sequence(pieces, fps, name=name, **kwargs))


def offsets(name: str) -> Scene:
    """In and out points a few milliseconds before, on and after a picture edge."""
    fps = RATES[name]
    count, pieces, shifts = floor(_seconds(name) * fps), [], [-5, -4, -3, -2, -1, 0, 1, 2, 3, 4, 5]
    length = 5 if fps < 50 else 9
    at = 3
    for i, shift in enumerate(shifts + shifts):
        other = shifts[(i * 4 + 3) % len(shifts)]
        if at + length + 4 > count:
            at = 5
        pieces.append(('A', at / fps + shift * MS, (at + length) / fps + other * MS))
        at += length + 3
    plan = _plan(pieces, fps, f'offsets-{_clean(name)}')
    return Scene(plan.name, f'{name} fps：切點在影格邊緣前後 0～5 ms', '第一個與最後一個可見影格是哪一格？',
                 {'A': plain(name)}, plan, 'boundary')


def aligned(name: str) -> Scene:
    """Cuts exactly on picture edges, kept by the project in whole milliseconds."""
    fps = RATES[name]
    count, pieces, rng = floor(_seconds(name) * fps), [], random.Random(3)
    for _ in range(24):
        length = rng.randint(2, 7)
        at = rng.randint(1, count - length - 2)
        pieces.append(('A', at / fps, (at + length) / fps))
    plan = _plan(pieces, fps, f'aligned-{_clean(name)}')
    return Scene(plan.name, f'{name} fps：切點正好在影格邊緣，專案以毫秒儲存', '毫秒取整後，會不會露出已刪除的一格？',
                 {'A': plain(name)}, plan, 'boundary')


def conversion(into: str, out_of: str) -> Scene:
    fps, native = RATES[into], RATES[out_of]
    rng, pieces, count = random.Random(5), [], floor(_seconds(out_of) * native)
    for _ in range(12):
        length = rng.randint(3, 12)
        at = rng.randint(1, count - length - 2)
        pieces.append(('A', at / native, (at + length) / native))
    plan = _plan(pieces, fps, f'convert-{_clean(out_of)}-to-{_clean(into)}')
    return Scene(plan.name, f'{out_of} fps 來源放進 {into} fps 專案', '不同幀率時每個輸出格該顯示哪一個來源格？',
                 {'A': plain(out_of)}, plan, 'conversion')


def speeds() -> list:
    out = []
    for rate in ('0.5', '0.75', '1.1', '1.25', '1.5', '2', '2.5', '3'):
        speed, pieces, rng = as_fraction(rate), [], random.Random(9)
        for _ in range(6):
            at = rng.randint(1, 60)
            length = max(6, floor(18 * speed))
            pieces.append(('A', at / as_fraction(30), (at + length) / as_fraction(30), speed))
        plan = _plan(pieces, 30, f'speed-{_clean(rate)}')
        out.append(Scene(plan.name, f'{rate} 倍速', '變速後每格對應的來源影格，接縫是否露出範圍外的畫面？',
                         {'A': plain('30')}, plan, 'speed'))
    return out


FAMILY = {  # sources as unlike one another as the software encoders allow
    'A': source('mix-a', 70, 30, 4),
    'B': source('mix-b', 71, '30000/1001', 4, rate=44100, box='mov', audio='pcm_s16le', gop=12, b=2),
    'C': source('mix-c', 72, 60, 3, codec='libx265', gop=48, rate=48000),
    'D': source('mix-d', 73, 25, 4, codec='prores_ks', box='mov', audio='pcm_s16le', rate=96000),
    'E': source('mix-e', 74, 30, 4, vfr='jitter', box='matroska', audio='pcm_s16le'),
    'F': source('mix-f', 75, '24000/1001', 4, box='mpegts', start='1.4', audio_start='1.4', rate=44100),
}


def _mixed(count, seed, low, high, fps, name) -> Plan:
    rng, pieces = random.Random(seed), []
    for _ in range(count):
        who = rng.choice(list(FAMILY))
        length = Fraction(rng.randint(low, high), 1000)
        begin = Fraction(rng.randint(100, 2600 - floor(length * 1000)), 1000)
        pieces.append((who, begin, begin + length))
    return _plan(pieces, fps, name)


def shorts() -> list:
    out = []
    a30, a60 = plain('30'), plain('60')
    rng = random.Random(21)
    pieces = [('A', at := Fraction(rng.randint(5, 200), 60), at + Fraction(rng.randint(1, 3), 60)) for _ in range(60)]
    out.append(Scene('short-1-3-frames', '連續 60 段、每段 1～3 格', '連續極短片段有沒有少格或多格？', {'A': a60},
                     _plan(pieces, 60, 'short-1-3-frames'), 'short'))
    pieces = [('A', at := Fraction(rng.randint(100, 3500), 1000), at + Fraction(rng.randint(4, 40), 1000)) for _ in range(60)]
    out.append(Scene('short-under-a-frame', '連續 60 段、每段 4～40 ms（多數短於一格）', '短於一格的片段該不該出現？佔幾格？',
                     {'A': a30}, _plan(pieces, 30, 'short-under-a-frame'), 'short'))
    pieces = [('A', '1', '1.5'), ('A', '1', '1.5'), ('A', '1.5', '2'), ('A', '0.5', '1.5'), ('A', '2', '2.2'), ('A', '1.98', '2.4')]
    out.append(Scene('same-source', '同一來源重複、重疊與倒序使用', '同一來源反覆使用時各段互不影響嗎？', {'A': a30},
                     _plan(pieces * 2, 60, 'same-source'), 'reuse'))
    pieces = [('A', '0.5', '1'), ('A', '1', '1.5'), ('A', '1.5', '1.733'), ('A', '1.733', '2.4')]
    out.append(Scene('razor-only', '只切不刪：四段首尾相連', '接縫前後應完全連續，不重複也不漏格',
                     {'A': plain('29.97')}, _plan(pieces, '30000/1001', 'razor-only'), 'reuse'))
    out.append(Scene('six-sources', '六種來源交錯（幀率、VFR、編碼、容器、取樣率都不同）', '不同來源的時間零點與取樣率是否各自正確？',
                     FAMILY, _mixed(40, 4, 60, 400, 60, 'six-sources'), 'sources'))
    return out


def edits() -> list:
    """Plans that came out of editing operations, not written down directly."""
    a = {'A': plain('59.94'), 'B': plain('23.976')}
    rng = random.Random(31)
    plan = stored(sequence([('A', 0, '3.5'), ('B', 0, '3.5')], '30000/1001', name='ripple'))
    for _ in range(24):
        low = Fraction(rng.randint(0, floor(plan.duration * 1000) - 140), 1000)
        plan = stored(ripple_delete(plan, low, low + Fraction(rng.randint(15, 130), 1000)))
    ripple = Scene('ripple', '連續 24 次漣漪刪除，每次都重新映射並存回毫秒', '刪除的畫面與聲音完全不應再出現', a, plan, 'edits')
    plan = stored(sequence([('A', 0, '3.5')], '60000/1001', name='razor-60'))
    for _ in range(60):
        plan = stored(split(plan, Fraction(rng.randint(5, 3490), 1000)))
    razor = Scene('razor-60', '同一段連切 60 刀、不刪除', '切而不刪，畫面與聲音應與未切時相同', {'A': a['A']}, plan, 'edits')
    plan = stored(sequence([('A', '0.2', '3.2', '1.5'), ('B', '0.3', '2.9', '0.75')], 30, name='speed-edits'))
    for _ in range(12):
        low = Fraction(rng.randint(0, floor(plan.duration * 1000) - 140), 1000)
        plan = stored(ripple_delete(plan, low, low + Fraction(rng.randint(15, 130), 1000)))
    speed = Scene('speed-edits', '變速片段再做 12 次漣漪刪除', '變速後再剪，來源位置有沒有跑掉？', a, plan, 'edits')
    return [ripple, razor, speed]


def tails() -> list:
    a30 = plain('30')
    long_sound = source('tail-long', 80, 30, 3, audio_seconds='3.5')
    short_sound = source('tail-short', 81, 30, 3, audio_seconds='2.6')
    sliver = source('tail-sliver', 82, 30, 3, audio_seconds='3.004')
    out = [
        Scene('tail-off-frame', '結尾不在整格上（+1、+3 ms）', '結尾多出的 1～3 ms 該不該多一格？', {'A': a30},
              _plan([('A', '0.5', '1.1'), ('A', '2', '2.504')], 30, 'tail-off-frame'), 'tail'),
        Scene('tail-source-end', '剪到來源最後一格', '最後一格有沒有出現？有沒有黑格？', {'A': a30},
              _plan([('A', '0.5', '1.1'), ('A', '3', '4')], 30, 'tail-source-end'), 'tail'),
        Scene('tail-audio-long', '來源音訊比影片長 0.5 秒', '片尾只應到片段結束，不應帶出多餘聲音', {'A': long_sound},
              _plan([('A', '0.5', '1.1'), ('A', '2.5', '3')], 30, 'tail-audio-long'), 'tail'),
        Scene('tail-audio-short', '來源音訊比影片短 0.4 秒', '沒有來源聲音的區間應安靜，不算錯誤', {'A': short_sound},
              _plan([('A', '0.5', '1.1'), ('A', '2.3', '3')], 30, 'tail-audio-short'), 'tail'),
        Scene('tail-few-ms', '片尾只有 4 ms 音訊', '4 ms 的聲音不應造成多一格黑畫面', {'A': sliver},
              _plan([('A', '0.5', '1.1'), ('A', '2.5', '3.004')], 30, 'tail-few-ms'), 'tail'),
    ]
    return out


def starts() -> list:
    rows = [
        ('start-1_4s', '影片與音訊都從 1.4 秒開始（MPEG-TS）', source('start-ts', 90, 25, 3, box='mpegts', start='1.4', audio_start='1.4')),
        ('start-audio-late', '音訊晚 107 ms 開始', source('start-late', 91, 30, 3, audio_start='0.107')),
        ('start-audio-early', '音訊早 49 ms 開始', source('start-early', 92, '30000/1001', 3, start='0.049')),
        ('start-opus-mkv', 'MKV 內的 Opus（預跳樣本使容器時間從 −7 ms 起算）', source('start-opus', 93, 30, 3, box='matroska', audio='opus')),
        ('start-no-audio', '沒有音軌', source('start-mute', 94, 24, 3, audio=None)),
        ('start-two-tracks', '兩條音軌，使用第二條', source('start-two', 95, 30, 3, tracks=2)),
    ]
    out = []
    for name, title, item in rows:
        plan = _plan([('A', '0', '0.5'), ('A', '1.001', '1.502'), ('A', '0.733', '1.2')], 30, name)
        if name == 'start-two-tracks':
            plan = replace(plan, clips=tuple(replace(c, stream=1) for c in plan.clips))
        out.append(Scene(name, title, '來源時間零點是否以容器起點計算，音畫是否同步？', {'A': item}, plan, 'start'))
    return out


def captions() -> list:
    out = []
    for name in ('23.976', '30', '59.94'):
        fps = RATES[name]
        plan = sequence([('A', '0.3', '1.8'), ('A', '2', '3.8')], fps, name=f'captions-{_clean(name)}')
        edges = [6, 14, 14, 23, 26, 27, 30, 41]
        cues = [Cue(edges[i] / fps, edges[i + 1] / fps, i // 2) for i in range(0, 8, 2)]
        cues += [Cue('1.9', '2.105', 4), Cue('2.106', '2.6', 5), Cue('2.6', '3.3', 6)]
        plan = stored(replace(plan, cues=tuple(replace(c, index=c.index % 4) for c in cues)))
        out.append(Scene(plan.name, f'{name} fps 字幕起訖：對齊影格、背對背、只有一格、跨接縫、結尾', '字幕第一格與最後一格是哪一格？',
                         {'A': plain(name)}, plan, 'captions'))
    return out


def layers() -> list:
    a, b = plain('30'), plain('60')
    base = stored(sequence([('A', '0.2', '1.2'), ('A', '2', '3')], 60, name='layers'))
    over = Clip('B', '0.717', '1.283', '1.001', layer=1)
    gap = stored(sequence([('A', '0.2', '0.7'), ('A', '2', '2.5')], 30, name='gap', gap=Fraction(3, 10)))
    return [Scene('layers', '上層影片覆蓋接縫', '上層開始與結束的那一格是否正確？', {'A': a, 'B': b},
                  replace(base, clips=base.clips + (over,)), 'layers'),
            Scene('gap', '時間軸上有 300 ms 空白', '空白應為黑畫面與安靜，且長度正確', {'A': a}, gap, 'layers')]


def thousand(count=1200) -> Scene:
    rng, pieces, fps = random.Random(77), [], as_fraction(60)
    for _ in range(count):
        who, native = rng.choice([('A', as_fraction(60)), ('B', as_fraction(60)), ('C', as_fraction(30))])
        length = rng.choice([2, 2, 3, 4]) if native == 60 else rng.choice([1, 1, 2])
        at = rng.randint(2, 150 if native == 60 else 80)
        pieces.append((who, at / native, (at + length) / native))
    return Scene('thousand-cuts', f'{count} 刀，每段約 2～4 格', '一千刀後有沒有累積誤差、漏格或殘音？',
                 {'A': source('cut-a', 100, 60, 3), 'B': source('cut-b', 101, 60, 3, codec='libx265', b=2, gop=60),
                  'C': source('cut-c', 102, 30, 3)}, _plan(pieces, fps, 'thousand-cuts'), 'long', heavy=True)


def all_scenes() -> list:
    out = [aligned(n) for n in RATES] + [offsets(n) for n in RATES]
    out += [conversion(a, b) for a, b in (('60', '24'), ('24', '60'), ('30', '120'), ('59.94', '25'), ('25', '59.94'),
                                          ('30', '23.976'), ('29.97', '30'), ('120', '30'))]
    out += speeds() + shorts() + edits() + tails() + starts() + captions() + layers() + [thousand()]
    assert len({s.id for s in out}) == len(out)
    return out


# ---------------------------------------------------------------- the correct answers

def answers(plan: Plan, sources, rule: str = SNAP) -> dict:
    """Everything an export of this plan must contain, in frames and samples."""
    pictures = plan.pictures(sources, rule)
    clips = []
    for number, clip in enumerate(plan.clips):
        at = [i for i, (owner, _) in enumerate(pictures) if owner == number]
        row = dict(clip=number, source=clip.source, project_ms=[_ms(clip.tl_in), _ms(clip.tl_out)],
                   source_ms=[_ms(clip.src_in), _ms(clip.src_out)], rate=str(clip.rate))
        if at:
            row |= dict(output_frames=[at[0], at[-1]], first_visible=pictures[at[0]][1], last_visible=pictures[at[-1]][1],
                        source_frames=_runs([pictures[i][1] for i in at]))
        else:
            row |= dict(output_frames=None)
        clips.append(row)
    sound = []
    for low, high, clip, begin in plan.sound_segments():
        item = sources[clip.source]
        if clip.stream < len(item.audio):
            track = item.audio[clip.stream]
            first = (begin - track.start) * track.rate
            sound.append(dict(output_samples=[low, high], source=clip.source, stream=clip.stream, sample_rate=track.rate,
                              first_source_sample=str(first), last_source_sample=str(first + Fraction(high - low) * clip.rate * track.rate / plan.sample_rate)))
    return dict(rule=rule, total_frames=len(pictures), black_frames=_runs([i for i, (_, f) in enumerate(pictures) if f == GAP]),
                total_samples=plan.sample_count(), sample_rate=plan.sample_rate, clips=clips, sound=sound,
                audio_seams=plan.seams(),
                captions=[dict(cue=n, project_ms=[_ms(c.begin), _ms(c.end)], frames=(lambda r: [r[0], r[1] - 1] if r[1] > r[0] else None)(plan.cue_frames(c, rule)))
                          for n, c in enumerate(plan.cues)])


def _ms(value: Fraction):
    value *= 1000
    return int(value) if value.denominator == 1 else str(value)


def _runs(values) -> str:
    """``3 4 5 5 6 9`` as ``3-5,5-6,9``: every run rises by one."""
    out = []
    for value in values:
        if out and value == out[-1][1] + 1:
            out[-1][1] = value
        else:
            out.append([value, value])
    return ','.join(str(a) if a == b else f'{a}-{b}' for a, b in out)


def unrun(text: str) -> list:
    out = []
    for part in filter(None, text.split(',')):
        low, _, high = part.partition('-')
        out += range(int(low), int(high or low) + 1)
    return out
