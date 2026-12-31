"""The different looks among many captions, without asking every caption again after each edit.

An edit makes new leaves for the few captions it touched and keeps all others, so what a leaf of the caption tree
answered stays with the leaf."""
from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache

from ..projects.studio_revisions import FrozenMap, freeze_json, thaw_json
from ..timeline.caption_interval_tree import leaves_of
from .bilingual_layout import _SCRIPT_SAMPLES
from .style_resolution import APPEARANCE_FIELDS


@lru_cache(maxsize=16384)
def _scripts_of(text):
    """The default translation face can change with the script of the text."""
    return tuple(any(lo <= char <= hi for char in text) for lo, hi, _ in _SCRIPT_SAMPLES)


def _appearance_fields(value):
    if value is None:
        return {}
    if isinstance(value, FrozenMap):
        return dict(value.items)
    if isinstance(value, Mapping):
        return value
    return thaw_json(value) or {}


def _appearance_inputs(row, language, translation):
    """Inputs to the mixed appearance labels, in the document's frozen representation.

    A timing receipt, text selection or X/Y translation can be unique on every
    caption. None affects a mixed font, alignment, fill, shadow or glow.
    """
    # This loop runs once per caption after a structural edit. Compare
    # frozen appearance entries directly and leave word receipts packed.
    raw = row.appearance_override
    appearance = raw.items if isinstance(raw, FrozenMap) else _appearance_fields(raw).items()
    transform = _appearance_fields(row.transform)
    layers = transform.get('language_layers')
    layer = _appearance_fields(_appearance_fields(layers).get(language)) if layers else {}
    scripts = _scripts_of(translation) if language == 'translation' else ()
    return (row.style_id, row.base_preset_id, row.speaker_id, language, scripts,
            tuple((name, freeze_json(value) if isinstance(value, (dict, list)) else value)
                  for name, value in appearance
                  if name in APPEARANCE_FIELDS or name in (language, '_recipe_patch', '_recipe_base')),
            transform.get('font_size'), transform.get('alignment'), transform.get('_language_materialized'),
            layer.get('font_size'), layer.get('style_id'))


class ScopeFaces:
    """Remembers for the leaves of the last tree what the looks of their captions depend on."""
    def __init__(self):
        self.leaves = {}

    def each(self, tree, chosen, languages, translated):
        """``(row, language, face key)``: every face key among the captions ``chosen``, with a caption that has it.
        The row's times are those in its leaf, not in the film; no look depends on them."""
        # None is reserved for a complete original-layer selection.
        if chosen is None and languages != ('original',):
            raise ValueError('A translated selection requires explicit membership')
        kept, self.leaves = self.leaves, {}
        for entries in leaves_of(tree):
            # The entry holds the tuple, so no other one can get its address.
            leaf = self.leaves[id(entries)] = kept.get(id(entries)) or (entries, frozenset(row.id for _, row in entries), {})
            _, ids, known = leaf
            if chosen is not None and chosen.isdisjoint(ids):
                continue
            for language in languages:
                keys = known.get(language)
                if keys is None:
                    keys = known[language] = [_appearance_inputs(row, language, '') for _, row in entries]
                    known[language, 'different'] = list({key: row for (_, row), key in zip(entries, keys)}.items())
                if language == 'translation':
                    for (_, row), key in zip(entries, keys):
                        text = str(translated.get(row.id) or '') if row.id in chosen else ''
                        if text:
                            yield row, language, (key, _scripts_of(text))
                elif chosen is None or ids <= chosen:
                    for key, row in known[language, 'different']:
                        yield row, language, key
                else:
                    for (_, row), key in zip(entries, keys):
                        if row.id in chosen:
                            yield row, language, key
