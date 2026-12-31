"""Two aligned, short renders. The existing stem player owns the clock and device."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from ..playback.stem_audition import StemAudition
from .mix_quality_plan import with_curves
from .mix_quality_scan import RATE, render


@dataclass
class Pair:
    folder: TemporaryDirectory
    files: dict[str, Path]
    start: int
    end: int

    def close(self):
        self.folder.cleanup()


def comparison(snapshot, proposal, at, root, control):
    """Prepare both sides at the same project time. Nothing is added to the media pool."""
    start = max(0, min(int(at)-700, snapshot.duration-3000))
    end = min(snapshot.duration, start+8000)
    if end <= start:
        raise ValueError('这里没有可以试听的声音')
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    folder = TemporaryDirectory(prefix='listen-', dir=root)
    try:
        files = {}
        for i, (key, layers) in enumerate((('A', snapshot.layers), ('B', with_curves(snapshot, proposal)))):
            control.progress(i * 50, '准备原声' if not i else '准备处理后的声音')
            rows = [row for row in layers if row['timeline_in_ms'] < end and row['timeline_out_ms'] > start]
            files[key] = render(rows, start, end, Path(folder.name), control, key, audition=True)
        control.check()
        return Pair(folder, files, start, end)
    except BaseException:
        folder.cleanup()
        raise


class ComparisonPlayer(StemAudition):
    """An 8 ms gain crossfade when changing sides mid-listen, without a seek."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.side = 'A'
        self.weight = 0.
        self.mono = False
        self.fold = 0.
        self.pair = None

    def take(self, pair):
        self.release()
        self.pair = pair
        try:
            self.load(pair.files)
        except BaseException:
            self.release()
            raise

    def release(self):
        self.unload()
        if self.pair is not None:
            self.pair.close()
            self.pair = None

    def choose(self, side):
        if not self.pair or side not in self.stems:
            raise ValueError('请先准备试听')
        self.side = side
        self.hear((side,))
        if not self.playing:
            self.weight = float(side == 'B')
            self.fold = float(self.mono)
            self.seek(0)
            self.play()

    @staticmethod
    def _ramp(value, target, count):
        step = (1. if target else -1.) / (RATE * .008)
        blend = np.clip(value + step*np.arange(1, count+1), 0., 1.)
        return blend[:, None].astype(np.float32)

    def mix(self, frame, count):
        target = float(self.side == 'B')
        if not count or self.weight == target:
            pcm = super().mix(frame, count)
        else:
            b = self._ramp(self.weight, target, count)
            self.weight = float(b[-1, 0])
            pcm = (1.-b)*self.stems['A'].read(frame, count) + b*self.stems['B'].read(frame, count)
        if not count or not self.mono and not self.fold:
            return pcm
        mono = pcm.mean(axis=1, keepdims=True)
        if self.fold == float(self.mono):
            return np.repeat(mono, 2, axis=1)
        amount = self._ramp(self.fold, self.mono, count)
        self.fold = float(amount[-1, 0])
        return pcm*(1.-amount) + mono*amount
