"""One generation of pre-collision events owned by an ASS preview worker."""
from __future__ import annotations

from collections import deque
import marshal
import pickle
from types import SimpleNamespace

from ..projects.studio_project import StudioCue
from ..projects.studio_revisions import RenderCueDTO


def _row_key(cue):
    if type(cue) is StudioCue:
        return marshal.dumps((0, vars(cue)), 2)
    if type(cue) is RenderCueDTO:
        return marshal.dumps((1, cue.to_dict()), 2)
    raise TypeError("Unsupported preview row")


class PreviewEvents:
    """Reuse the compiler's existing precomputed-event path, never final ASS spans.

    Speaker labels, bilingual layout, text styling and visibility have already
    run. Compare the resulting display rows, including dynamic label fields.
    Keyframe sampling and collision offsets always run on the current sequence.
    """

    def __init__(self):
        self.clear()

    def clear(self):
        self._context = None
        self._rows = {}
        self.reused = 0

    def lines(self, *, cues, **options):
        from ..caption_style.resolved_caption_style import resolve_caption_style
        from ..caption_style.word_animation import needs_word_plan
        from .ass_compiler import _ass_lines

        # Some glyph effects expand to thousands of sampled events. Do not
        # retain these, or arbitrary extension objects, across worker calls.
        word_effects = {key for key, effect in options["effects"].items() if needs_word_plan(effect)}
        if (options.get("word_animations") or len(cues) > 16384
                or (word_effects and any(cue.effect_id in word_effects for cue in cues))):
            self.clear()
            yield from _ass_lines(cues=cues, **options)
            return

        try:
            # Python equality conflates 1, 1.0 and True. Their serialized
            # styles can have different hashes and thus different ASS names.
            context = pickle.dumps(options, protocol=5)
            keys = {cue.id: _row_key(cue) for cue in cues}
        except (TypeError, ValueError, OverflowError, pickle.PicklingError):
            context, keys = None, {}
        if (context is None or len(keys) != len(cues)
                or len(context) + sum(map(len, keys.values())) > 16 * 1024 * 1024):
            self.clear()
            yield from _ass_lines(cues=cues, **options)
            return

        # All non-row compiler inputs (including frame rate, speaker/style
        # tables, canvas, recipes and effects) must match or every row misses.
        prior = self._rows if context == self._context else {}
        metrics = SimpleNamespace(ass_events={}, ass_styles={}, resolve=resolve_caption_style)
        changed = []
        for cue in cues:
            hit = prior.get(cue.id)
            if hit is None or hit[0] != keys[cue.id]:
                changed.append(cue)
            else:
                metrics.ass_styles[id(cue)] = hit[1]
                metrics.ass_events[id(cue)] = cue, hit[2]

        if changed and len(changed) != len(cues):
            # The same compiler fills both tables. Keep full style resolution
            # on misses; no approximate export measurements in live preview.
            deque(_ass_lines(cues=changed, caption_metrics=metrics, **options), maxlen=0)

        # Cold builds populate the tables in one pass. Partial hits now have
        # every row, so only declaration order and event order are assembled.
        yield from _ass_lines(cues=cues, caption_metrics=metrics, **options)
        self.reused = len(cues) - len(changed)
        self._context = context
        self._rows = {cue.id: (keys[cue.id], metrics.ass_styles[id(cue)],
                               metrics.ass_events[id(cue)][1]) for cue in cues}
