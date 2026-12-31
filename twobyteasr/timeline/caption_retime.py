"""A whole caption track on another clock, as one undo step.

A shift moves the word times with their caption already. A change of speed (another frame rate, two reference points)
makes each caption longer or shorter, and the ordinary rule for that is "its edges were trimmed, the words stay where they
are heard". Here the clock itself changed: every word goes through the same map as its caption.
"""
from __future__ import annotations

import copy

from .studio_caption_timeline import CLOCK, KEY, independent_captions
from .studio_commands import ReplaceCuesCommand

OVERRIDES = 'term_word_overrides'


def _mapped(words, mapping):
    rows = copy.deepcopy(list(words))
    for row in rows:
        row['start_ms'], row['end_ms'] = max(0, mapping(row['start_ms'])), max(0, mapping(row['end_ms']))
    return rows


class RetimeCuesCommand(ReplaceCuesCommand):
    def __init__(self, project, cues, mapping, text, changed=None):
        super().__init__(project, cues, text, changed)
        self._words = {}
        old = {cue.id: cue for cue in project.cues}
        if not independent_captions(project) or abs(mapping.scale - 1) < 1e-9:
            return
        state = project.studio_state
        receipts, overrides = (state.get(KEY) or {}).get('instances') or {}, state.get(OVERRIDES) or {}
        before, after = {}, {}
        for cue in cues:
            was = old.get(cue.id)
            if was is None or cue.end_ms - cue.start_ms == was.end_ms - was.start_ms:
                continue                            # it moved as a whole: its words follow by themselves
            receipt = receipts.get(cue.id)
            if receipt:
                words = _mapped(receipt.get('words') or (), mapping)
                before[cue.id] = copy.deepcopy(receipt)
                after[cue.id] = dict(copy.deepcopy(receipt), words=words, word_base_words=copy.deepcopy(words),
                                     word_base_interval=[cue.start_ms, cue.end_ms], word_clock_offset_ms=0)
                after[cue.id].pop(CLOCK, None)      # the recorded sound and the captions no longer run at one speed
            if (overrides.get(cue.id) or {}).get('words'):
                row = overrides[cue.id]
                self._words[cue.id] = copy.deepcopy(row), dict(copy.deepcopy(row), words=_mapped(row['words'], mapping))
        if after:
            self._merge_caption_states = before, after

    def _mutate(self, cues):
        super()._mutate(cues)
        rows = self.project.studio_state.get(OVERRIDES)
        if self._words and rows is not None:
            for cue_id, pair in self._words.items():
                rows[cue_id] = copy.deepcopy(pair[cues is self.after])
