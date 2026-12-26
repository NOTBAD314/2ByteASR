"""Deliberate mistakes with a known answer, to prove that the analyser sees each of them.

Every fault edits the reference picture list, sample array or timestamps before encoding, so the
file is wrong in exactly one way. ``expect`` lists the symptoms that must be reported; anything
serious outside ``expect`` and ``also`` counts as a false alarm.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Callable

import numpy as np

from .engines import Output, caption_list, clip_sound, render_lists, write_lists
from .timeline import SNAP


@dataclass
class Draft:
    plan: object
    sources: dict
    pictures: list
    audio: np.ndarray
    captions: list
    times: list

    def seam(self) -> int:
        """First output frame of the second clip."""
        return self.plan.clip_frames(self.plan.clips[1], SNAP)[0]

    def fresh(self) -> int:
        """An output frame in the first clip whose predecessor shows another picture."""
        at = self.seam() // 2
        while self.pictures[at] == self.pictures[at - 1]:
            at += 1
        return at

    def kept(self, number: int):
        """Source key, first and last source frame of a clip."""
        clip = self.plan.clips[number]
        return (self.sources[clip.source].key, *self.plan.kept(clip, self.sources[clip.source].video))

    def seam_sample(self) -> int:
        return self.plan.sound_segments()[1][0]

    def drop(self, index, count=1):
        del self.pictures[index:index + count]
        del self.captions[index:index + count]
        self.times = [Fraction(i) / self.plan.fps for i in range(len(self.pictures))]

    def insert(self, index, picture):
        self.pictures.insert(index, picture)
        self.captions.insert(index, self.captions[min(index, len(self.captions) - 1)])
        self.times = [Fraction(i) / self.plan.fps for i in range(len(self.pictures))]


@dataclass(frozen=True)
class Fault:
    name: str
    title: str
    apply: Callable
    expect: frozenset
    also: frozenset = frozenset()
    cause: str = 'timing'


FAULTS = []


def fault(title, *expect, also=(), cause='timing'):
    def register(function):
        FAULTS.append(Fault(function.__name__, title, function, frozenset(expect), frozenset(also), cause))
        return function
    return register


@fault('中段少一格', 'FRAME_MISSING', also=('CUE_EARLY', 'CUE_END_EARLY'))
def missing_frame(d):
    d.drop(d.seam() // 2)


@fault('中段多一格（重複前一格）', 'FRAME_EXTRA', also=('CUE_LATE', 'CUE_END_LATE'))
def extra_frame(d):
    d.insert(d.seam() // 2, d.pictures[d.seam() // 2 - 1])


@fault('一格被前一格取代', 'FRAME_REPEATED')
def repeated_frame(d):
    d.pictures[d.fresh()] = d.pictures[d.fresh() - 1]


@fault('一格顯示後面第 4 格', 'FRAME_WRONG')
def wrong_frame(d):
    at = d.seam() // 2
    d.pictures[at] = (d.pictures[at][0], d.pictures[at][1] + 4)


@fault('一格顯示另一個來源', 'SEAM_DELETED_PICTURE')
def wrong_source(d):
    other = next(s.key for s in d.sources.values() if s.key != d.pictures[5][0])
    d.pictures[5] = (other, 3)


@fault('接縫後第一格還是已刪除的畫面', 'SEAM_DELETED_PICTURE')
def deleted_after_out(d):
    key, _, last = d.kept(0)
    d.pictures[d.seam()] = (key, last + 1)


@fault('接縫前一格提早出現下一段已刪除的畫面', 'SEAM_DELETED_PICTURE')
def deleted_before_in(d):
    key, first, _ = d.kept(1)
    d.pictures[d.seam() - 1] = (key, first - 1)


@fault('中段一格黑畫面', 'BLACK_FRAME')
def black_frame(d):
    d.pictures[d.seam() + 3] = None


@fault('片尾三格黑幀', 'TAIL_BLACK')
def black_tail(d):
    d.pictures[-3:] = [None] * 3


@fault('最後少一格', 'FRAME_MISSING', also=('CUE_END_EARLY',))
def missing_last(d):
    d.drop(len(d.pictures) - 1)


@fault('最後多一格已刪除的畫面', 'SEAM_DELETED_PICTURE', also=('CUE_END_LATE',))
def extra_last(d):
    key, _, last = d.kept(-1)
    d.insert(len(d.pictures), (key, last + 1))


@fault('一格時間晚了 3 ms', 'FRAME_TIME')
def late_stamp(d):
    d.times[d.seam() // 2] += Fraction(3, 1000)


@fault('畫面每 12 格多一格（累積漂移）', 'DRIFT', also=('FRAME_EXTRA', 'CUE_LATE', 'CUE_END_LATE'))
def picture_drift(d):
    for at in range(12, len(d.pictures) + len(d.pictures) // 12, 13):
        d.insert(at, d.pictures[at - 1])


def _continue(d, side, milliseconds):
    """Keep playing one side of the second seam past the cut."""
    segments, rate = d.plan.sound_segments(), d.plan.sample_rate
    low, _, clip, begin = segments[side]
    count, seam = rate * milliseconds // 1000, segments[1][0]
    start = seam if side == 0 else seam - count
    item = d.sources[clip.source]
    d.audio[start:start + count] = clip_sound(item, 0, item.audio[0], begin + Fraction(start - low, rate), count, rate)


@fault('接縫後殘留 12 ms 已刪除的聲音', 'AUDIO_RESIDUE')
def residue_after(d):
    _continue(d, 0, 12)


@fault('接縫前 8 ms 提早出現下一段的聲音', 'AUDIO_RESIDUE')
def residue_before(d):
    _continue(d, 1, 8)


@fault('接縫後殘留 60 ms 已刪除的聲音', 'AUDIO_RESIDUE')
def residue_long(d):
    _continue(d, 0, 60)


@fault('聲音中間斷 8 ms', 'AUDIO_GAP')
def sound_gap(d):
    at = d.seam_sample() // 2
    d.audio[at:at + d.plan.sample_rate * 8 // 1000] = 0


@fault('接縫處斷 21 ms', 'AUDIO_GAP')
def seam_gap(d):
    at = d.seam_sample()
    d.audio[at:at + 1024] = 0


@fault('靜音 250 ms', 'AUDIO_SILENCE')
def silence(d):
    at = d.seam_sample() + d.plan.sample_rate // 20
    d.audio[at:at + d.plan.sample_rate // 4] = 0


@fault('整條聲音晚 40 ms', 'AUDIO_OFFSET', also=('AUDIO_LENGTH',))
def sound_late(d):
    move = d.plan.sample_rate // 25
    d.audio = np.concatenate([np.zeros(move), d.audio[:-move]])


@fault('編碼延遲沒有標示（1024 個取樣）', 'AUDIO_OFFSET', also=('AUDIO_LENGTH',), cause='container')
def hidden_priming(d):
    d.audio = np.concatenate([np.zeros(1024), d.audio[:-1024]])


@fault('只有第二段聲音晚 5 ms', 'AUDIO_OFFSET', also=('AUDIO_GAP', 'AUDIO_RESIDUE', 'AUDIO_WRONG'))
def one_clip_late(d):
    low, high, _, _ = d.plan.sound_segments()[1]
    move = d.plan.sample_rate // 200
    d.audio[low + move:high] = d.audio[low:high - move].copy()


@fault('聲音時鐘慢 0.4%（累積漂移）', 'DRIFT', also=('AUDIO_RESIDUE', 'AUDIO_WRONG', 'AUDIO_GAP', 'AUDIO_LENGTH', 'AUDIO_OFFSET'))
def sound_drift(d):
    x = np.arange(len(d.audio))
    d.audio = np.interp(x / 1.004, x, d.audio)


@fault('聲音提早 80 ms 結束', 'AUDIO_LENGTH')
def sound_short(d):
    d.audio = d.audio[:-d.plan.sample_rate * 8 // 100]


@fault('片尾還有 50 ms 已刪除的聲音', 'AUDIO_RESIDUE')
def sound_long(d):
    low, high, clip, begin = d.plan.sound_segments()[-1]
    item, rate = d.sources[clip.source], d.plan.sample_rate
    more = clip_sound(item, 0, item.audio[0], begin + Fraction(high - low, rate), rate // 20, rate)
    d.audio = np.concatenate([d.audio, more])


def _move_cue(d, early):
    low, _ = d.plan.cue_frames(d.plan.cues[1])
    if early:
        d.captions[low - 1] = d.captions[low]
    else:
        d.captions[low:low + 2] = [None] * 2


@fault('字幕提前一格出現', 'CUE_EARLY')
def cue_early(d):
    _move_cue(d, True)


@fault('字幕晚兩格出現', 'CUE_LATE')
def cue_late(d):
    _move_cue(d, False)


@fault('字幕晚一格消失', 'CUE_END_LATE')
def cue_lingers(d):
    _, high = d.plan.cue_frames(d.plan.cues[0])
    d.captions[high] = d.captions[high - 1]


@fault('一句字幕沒有出現', 'CUE_MISSING')
def cue_missing(d):
    low, high = d.plan.cue_frames(d.plan.cues[1])
    d.captions[low:high] = [None] * (high - low)


def build(fault_, plan, sources, path, output: Output = Output()):
    """Encode the plan with one fault (``None`` = none)."""
    pictures, audio = render_lists(plan, sources)
    draft = Draft(plan, sources, pictures, audio, caption_list(plan),
                  [Fraction(i) / plan.fps for i in range(len(pictures))])
    if fault_:
        fault_.apply(draft)
    return write_lists(path, plan, draft.pictures, draft.audio, output, captions=draft.captions, times=draft.times)
