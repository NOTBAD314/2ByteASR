"""Which captions with karaoke times (K 轴) get their ASS tags in an export; the export windows show it."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class KaraokeLines:
    ready: int = 0              # written with their tags
    stale: int = 0              # text or length changed after timing
    animated: tuple = ()        # (number in the export, cue): the effect needs the line taken apart


def _draw_their_own_words(project, cues, layers):
    """The captions of ``cues`` whose original text is in a file; a translation has no karaoke times."""
    from ..caption_style.bilingual_layout import settings_from_state, translation_for_cue, translations_of
    from ..projects.document_read import read_fields
    if layers:
        return [cue for cue in cues if {"original", "bilingual"} & set(layers)]
    if settings_from_state(read_fields(project, "studio_state")).mode != "translation":
        return cues
    # Shown as translations, a caption without one appears as it was said.
    translations = translations_of(read_fields(project, "generation_metadata"))
    return [cue for cue in cues if not str(
        (cue.appearance_override.get("translation_group") or {}).get("text")
        or translation_for_cue(translations, cue.id) or "").strip()]


def karaoke_lines(project, layers=()) -> KaraokeLines:
    """``layers``: the language files chosen for this export; without them it follows the project's display."""
    from ..caption_style.word_animation import leaves_no_karaoke
    from ..subtitle_rules.display_continuity import visible_display_cues
    from ..subtitle_rules.karaoke_timing import status
    ready = stale = 0
    animated = []
    shown = sorted(visible_display_cues(project, mode="original"), key=lambda cue: (cue.start_ms, cue.end_ms, cue.id))
    numbers = {cue.id: number for number, cue in enumerate(shown, 1)}
    for cue in _draw_their_own_words(project, shown, layers):
        state = status(cue)
        if state in ("text_changed", "duration_changed"):
            stale += 1
        elif state == "ok" and leaves_no_karaoke(project.effects, cue):
            animated.append((numbers[cue.id], cue))
        elif state == "ok":
            ready += 1
    return KaraokeLines(ready, stale, tuple(animated))


__all__ = ["KaraokeLines", "karaoke_lines"]
