"""Exact editable clocks. Project and source positions are milliseconds, never frame counts."""
from dataclasses import dataclass
from fractions import Fraction

REMAINDERS = 'speed_clock_remainders'
ORIGINS = 'clip_time_origins_v1'


@dataclass(frozen=True)
class ClipClock:
    """Source offset relative to the committed source-in at a local project offset.

    A cut commits an integer media edge. Keep its phase so existing measured
    words can still be inverted through the parent clock after moving a child.
    """
    rate: Fraction
    phase: Fraction = Fraction()

    def source(self, local):
        return self.phase + local * self.rate

    def project(self, offset):
        return (offset - self.phase) / self.rate

    def child(self, local, committed):
        return ClipClock(self.rate, self.source(local) - committed)

    @classmethod
    def read(cls, project, clip):
        row = project.studio_state.get(ORIGINS, {}).get(clip.id)
        guard = [clip.asset_id, clip.source_in_ms, clip.source_out_ms,
                 clip.timeline_out_ms - clip.timeline_in_ms, clip.playback_rate]
        if isinstance(row, list) and len(row) == 9 and row[:5] == guard:
            n, d, a, b = row[5:]
            if all(type(x) is int for x in (n, d, a, b)) and d > 0 and b > 0 and n > 0:
                rate = Fraction(n, d)
                if Fraction(1, 100) <= rate <= 8 and abs(a) <= 2*b:
                    return cls(rate, Fraction(a, b))
            raise ValueError('片段的精确时间收据无效')
        # Legacy receipts used the two committed edges as the affine map.
        return cls(Fraction(clip.source_out_ms - clip.source_in_ms,
                            clip.timeline_out_ms - clip.timeline_in_ms))

    def store(self, project, clip):
        if (not self.phase and self.rate * (clip.timeline_out_ms - clip.timeline_in_ms)
                == clip.source_out_ms - clip.source_in_ms):
            project.studio_state.get(ORIGINS, {}).pop(clip.id, None)
            return
        project.studio_state.setdefault(ORIGINS, {})[clip.id] = [
            clip.asset_id, clip.source_in_ms, clip.source_out_ms,
            clip.timeline_out_ms - clip.timeline_in_ms, clip.playback_rate,
            self.rate.numerator, self.rate.denominator,
            self.phase.numerator, self.phase.denominator]


def locate_source(project, clips, asset_id, ms, clip_id=None):
    """Map a retained source point, never the exclusive end or an arbitrary occurrence."""
    matches = [clip for clip in clips if clip.asset_id == asset_id
               and (clip_id is None or clip.id == clip_id)
               and clip.source_in_ms <= ms < clip.source_out_ms]
    if len(matches) != 1:
        raise ValueError('来源时间已删除或有多个片段，请明确指定保留的片段')
    clip, = matches
    if ms == clip.source_in_ms:
        return Fraction(clip.timeline_in_ms)
    return clip.timeline_in_ms + ClipClock.read(project, clip).project(ms - clip.source_in_ms)


def word_owner(owner, word):
    return [*owner, word.get('text'), word.get('char_start'), word.get('char_end'), word.get('evidence_ref')]


def stored_tick(receipt, key, ms, owner):
    """Return a matching observation, including one with zero remainder."""
    bank = receipt.get(REMAINDERS)
    entry = bank.get(key) if isinstance(bank, dict) else None
    # BatchTiming and native rigid moves carry the offset separately, until
    # the next _remember materializes the base words and resets the offset.
    # A spelling correction never changes the interval of the cue itself.
    # Words still require their own text, span and evidence identity.
    prior = entry[3] if isinstance(entry, list) and len(entry) == 4 else None
    if (isinstance(prior, list) and len(prior) == len(owner)
            and prior[0] == owner[0] and prior[2:] == owner[2:]
            and entry[0] == ms - receipt.get('word_clock_offset_ms', 0)):
        n, d = entry[1:3]
        if type(n) is int and type(d) is int and d > 0 and abs(n) <= 2*d:
            return ms + Fraction(n, d)
    return None


def exact(receipt, key, ms, owner):
    tick = stored_tick(receipt, key, ms, owner)
    return Fraction(ms) if tick is None else tick


def record(bank, key, visible, tick, owner):
    remainder = tick - visible
    if remainder:
        bank[key] = [visible, remainder.numerator, remainder.denominator, owner]


def translate(receipt, delta, *, copy_ids=None):
    """Only on a private, materialized receipt. Never turn a stale guard into a current one."""
    bank = receipt.get(REMAINDERS)
    if not isinstance(bank, dict):
        return
    for entry in bank.values():
        if isinstance(entry, list) and len(entry) == 4 and type(entry[0]) is int:
            entry[0] += delta
            owner = entry[3]
            if copy_ids and isinstance(owner, list) and owner and owner[0] == copy_ids[0]:
                owner[0] = copy_ids[1]
                if len(owner) == 6 and owner[-1] == 'term:' + copy_ids[0]:
                    owner[-1] = 'term:' + copy_ids[1]


def surviving_ticks(receipt, cue, words, start, end):
    """Whole word membership before quantization, indexed by position, never text."""
    owner = [cue.id, cue.text]
    spans = [(exact(receipt, f'word.{i}.start', w['start_ms'], word_owner(owner, w)),
              exact(receipt, f'word.{i}.end', w['end_ms'], word_owner(owner, w)))
             for i, w in enumerate(words)]
    return spans, [i for i, (_, b) in enumerate(spans) if b <= start], [
        i for i, (a, _) in enumerate(spans) if a >= end]


def fragment(receipt, item, adjusted, ticks, offset, begin, finish):
    """The first child may reuse the parent's ID. Both children use the frozen parent ticks."""
    bank = {}
    owner = [item.id, item.text]
    for i, (word, (a, b)) in enumerate(zip(adjusted, ticks)):
        who = word_owner(owner, word)
        record(bank, f'word.{i}.start', word['start_ms'], a + offset, who)
        record(bank, f'word.{i}.end', word['end_ms'], b + offset, who)
    record(bank, 'start', item.start_ms, begin + offset, owner)
    record(bank, 'end', item.end_ms, finish + offset, owner)
    if bank:
        receipt[REMAINDERS] = bank
    else:
        receipt.pop(REMAINDERS, None)
