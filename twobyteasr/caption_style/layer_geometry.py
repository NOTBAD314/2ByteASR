"""Keep each caption layer's resolved geometry between edits, so a move or a scale is arithmetic.

Where a layer sits is measured from its text (``GeometryBatch``). That answer
changes only with the caption's text, style or transform, so the editor keeps
it per caption (``LayerGeometry``, one per Studio page). Values a layer states
itself are read straight from the layer and need no stored answer at all:
after its first move a layer's position is such a value.

``plan`` gives exactly what ``scoped_transform.transform_plan`` gives, or
``MISS`` when a value it needs has to be measured first. Nothing here shows a
window or starts a thread.
"""
from __future__ import annotations

import math

from .caption_layer_transform import GEOMETRY, LAYER_KEY, target_ids
from ..projects.document_read import read_fields, read_selected

MISS = object()
LAYERS = ('original', 'translation')
POSITION = frozenset({'position_x', 'position_y'})
SCALE = frozenset({'scale_x', 'scale_y'})
# A change to one of these moves the automatic (not stated) position of both layers.
SIZE = frozenset({'scale_x', 'scale_y', 'font_size', 'rotation'})
# What a layer states for these is its resolved value (GeometryBatch's own rule).
OWN = GEOMETRY - {'font_size'}
LINKED_NEEDS = frozenset({'position_x', 'position_y', 'scale_x', 'scale_y', 'rotation'})
_STORED = GEOMETRY | {'scale_link'}


def stated(layer):
    """The resolved values a layer states itself (``layer`` is its saved mapping)."""
    values = {'scale_link': bool(layer.get('scale_link', True))}
    for key, value in layer.items():
        # A style clamps a scale below 1 %; that one is resolved, not read.
        if (key in OWN and isinstance(value, (int, float)) and value is not True and value is not False
                and math.isfinite(value) and (value >= 1 or key not in SCALE)):
            values[key] = float(value)
    return values


def _layers_of(transform):
    layers = (transform or {}).get(LAYER_KEY)
    return layers if isinstance(layers, dict) else {}


def _layer(transform, name):
    value = _layers_of(transform).get(name)
    return value if isinstance(value, dict) else {}


def _automatic(transform):
    """bilingual_layout.automatic_group_layout for a bare transform."""
    transform = transform or {}
    return not (POSITION & transform.keys() or any(
        isinstance(fields, dict) and POSITION & fields.keys() for fields in _layers_of(transform).values()))


def carried(known, before, after):
    """What is still known about a caption's layers once ``before`` became ``after``.

    ``known`` maps a layer to its resolved values (or None when it has no
    text). A stated value replaces the stored one. An automatic position is
    dropped when the pair's size or its automatic layout changed: only a new
    measurement can tell where it went.
    """
    if not known:
        return {}
    resized = any(_layer(before, name).get(key) != _layer(after, name).get(key) for name in LAYERS for key in SIZE)
    moved = resized or _automatic(before) != _automatic(after)
    result = {}
    for name, values in known.items():
        if values is None:
            result[name] = None
            continue
        old, new = _layer(before, name), _layer(after, name)
        values = dict(values)
        own = stated(new)
        for key in _STORED:
            if key in own:
                values[key] = own[key]
            elif old.get(key) != new.get(key) or (moved and key in POSITION):
                values.pop(key, None)
        result[name] = values
    return result


class _World:
    """What every caption of one plan shares."""

    def __init__(self, project):
        from .bilingual_layout import settings_from_state, translations_of
        self.settings = settings_from_state(read_fields(project, 'studio_state'))
        self.translations = translations_of(read_fields(project, 'generation_metadata'))
        self.recipes = project.style_recipes
        # A shared group transform stores layer values in another space.
        self.direct = not self.settings.group_transform
        self._themed = {}

    def translated(self, cue):
        translations = self.translations
        if not translations:
            return False
        if cue.id in translations:
            return bool(translations[cue.id])
        from .bilingual_layout import translation_for_cue
        return bool(translation_for_cue(translations, cue.id))

    def plain(self, cue):
        """Whether a stated layer value is the resolved one for this caption.

        True for a single line and for the measured two-line layout
        (``bilingual_geometry.geometry_pair``); authored themes, text marks and
        the older layouts place their lines by other rules and are measured.
        """
        key = cue.style_id
        if key not in self._themed:
            from .bilingual_layout import theme_owns_translation
            self._themed[key] = bool(theme_owns_translation(self.recipes, cue))
        if self._themed[key]:
            return False
        if not self.translated(cue):
            return True
        marks = cue.appearance_override
        translation = marks.get('translation')
        return not (self.settings.legacy or self.settings.layout != 'ink_v1' or marks.get('translation_group')
                    or marks.get('text_marks') or (isinstance(translation, dict) and translation.get('text_marks')))


def _signature(cue):
    return cue.text, cue.style_id, cue.base_preset_id, cue.speaker_id


class LayerGeometry:
    """Resolved layer geometry of one page's project, valid until something else edits it."""

    def __init__(self):
        self.project = None
        self.entries = {}          # cue id -> (transform object, signature, {layer: values | None})
        self.serial = 0            # changes whenever the stored answers do
        self.last_inspection = None

    # --- keeping it true ---------------------------------------------------------------------
    def bind(self, project):
        if project is not self.project:
            self.project = project
            self.clear()
        return self

    def clear(self):
        self.last_inspection = None
        if self.entries:
            self.entries = {}
        self.serial += 1

    def note(self, delta):
        """A committed project change. Only this module's own publication keeps the answers."""
        from ..projects.studio_runtime_state import DirtyDomain
        if delta.action_id == 'bulk_caption_transform':
            return                 # BulkTransformCommand re-links its captions itself
        # Selecting a caption only asks views to repaint (TRANSFORM here is the
        # inspector card, TIMELINE_PIXELS the lanes); an edit of caption data
        # always carries a cue, style, metadata or renderer domain as well.
        harmless = (DirtyDomain.AUTOSAVE | DirtyDomain.CUE_SELECTION | DirtyDomain.TIMELINE_PIXELS
                    | DirtyDomain.TRANSFORM | DirtyDomain.QC | DirtyDomain.CLIP_STATUS | DirtyDomain.AUDIO_GAIN)
        if delta.action_id == 'history_head':
            harmless |= DirtyDomain.PROJECT_METADATA      # the undo journal's own bookkeeping
        if delta.dirty & ~harmless or delta.generation_metadata_fields:
            self.clear()

    def store(self, project, snapshot):
        """Measured answers for the project as it is now: ``{cue id: {layer: values | None}}``."""
        self.bind(project)
        for cue in read_selected(project, snapshot):
            if (layers := snapshot[cue.id]) is not None:
                self.entries[cue.id] = (cue.transform, _signature(cue), layers)
        self.last_inspection = None
        self.serial += 1

    def relink(self, project, transforms, known):
        """These captions are about to hold ``transforms``; ``known`` is what is known about them then."""
        from ..projects.document_read import read_selected
        self.bind(project)
        for cue in read_selected(project, transforms):
            layers = known.get(cue.id)
            if layers:
                self.entries[cue.id] = (transforms[cue.id], _signature(cue), layers)
            else:
                self.entries.pop(cue.id, None)
        self.last_inspection = None
        self.serial += 1

    def known(self, cue):
        """Stored layer answers that still describe ``cue`` (``{}`` when none do)."""
        entry = self.entries.get(cue.id)
        if entry is None or (entry[0] is not cue.transform and entry[0] != cue.transform) or entry[1] != _signature(cue):
            return {}
        return entry[2]

    # --- reading -----------------------------------------------------------------------------
    def values(self, cue, layer, needed, world):
        """Resolved ``needed`` values of a layer; None when it has no text; MISS when not known."""
        if layer == 'translation' and not world.translated(cue):
            return None
        own = stated(_layer(cue.transform, layer))
        if needed <= own.keys():
            return own
        stored = self.known(cue).get(layer, MISS)
        if stored is MISS:
            return MISS
        if stored is None:
            return None
        value = dict(stored)
        value.update(own)
        return value if needed <= value.keys() else MISS

    def everything(self, cue, layer, world):
        """All that is known of a layer (possibly partial); None when it has no text."""
        if layer == 'translation' and not world.translated(cue):
            return None
        stored = self.known(cue).get(layer, MISS)
        if stored is None:
            return None
        value = dict(stored) if stored is not MISS else {}
        value.update(stated(_layer(cue.transform, layer)))
        return value

    def usable(self, project):
        return _World(project).direct

    def missing(self, project, cue_ids, *, selected=None):
        """Whether a measurement would tell something new about these captions."""
        world = _World(project)
        if not world.direct:
            return False
        for cue in (read_selected(project, cue_ids) if selected is None else selected):
            if not world.plain(cue):
                continue
            for layer in LAYERS:
                value = self.everything(cue, layer, world)
                if value is not None and not OWN <= value.keys():
                    return True
        return False

    def summary(self, project, cue_ids, language, fallback=None, *, selected=None):
        """The inspector's (first values, mixed keys) of these captions, or MISS.

        A value that is not known yet is taken from ``fallback`` (the summary
        shown last for the same selection) so the fields do not blank while a
        measurement runs.
        """
        self.bind(project)
        world = _World(project)
        if not world.direct:
            return MISS
        layer = 'original' if language == 'linked' else language
        first, mixed, unknown = None, set(), set()
        for cue in (read_selected(project, cue_ids) if selected is None else selected):
            if not world.plain(cue):
                return MISS
            value = self.everything(cue, layer, world)
            if value is None:
                continue
            unknown.update(OWN - value.keys())
            if first is None:
                first = dict(value)
                continue
            for key in OWN - mixed:
                if key in value and key in first and abs(value[key] - first[key]) > .001:
                    mixed.add(key)
        if first is None:
            return None, set()
        if unknown:
            shown = fallback[0] if fallback else None
            if not shown or not unknown <= shown.keys():
                return MISS
            for key in unknown:
                first[key] = shown[key]
            mixed = (mixed - unknown) | (set(fallback[1]) & unknown)
        first.setdefault('font_size', 0.)
        return first, mixed

    # --- planning ----------------------------------------------------------------------------
    def plan(self, project, cue_ids, language, changes, *, mode='absolute', reference_id=None, reset=False):
        """``transform_plan`` from known geometry: ``{cue id: transform}``, None, or MISS."""
        from .scoped_transform import checked_request, edit_values, position_only_plan
        language = checked_request(language, changes, mode)
        self.bind(project)
        world = _World(project)
        if not world.direct:
            return MISS
        wanted = target_ids(project, cue_ids)
        targets = [cue for cue in project.cues if cue.id in wanted]
        if not targets:
            return None
        linked = language == 'linked'
        if linked and not reset and mode == 'absolute' and changes and set(changes) == {'position_x'}:
            # The shared horizontal shift has its own exact rule, without glyphs.
            quick = position_only_plan(project, targets, language, changes, mode=mode, reset=reset)
            if quick is not None:
                return quick
        if not all(world.plain(cue) for cue in targets):
            return MISS
        primary = 'original' if linked else language
        layers_edited = LAYERS if linked else (language,)
        if linked:
            needed = LINKED_NEEDS
        else:
            needed = set()
            if SCALE & changes.keys():
                needed |= SCALE
            if mode == 'delta':
                needed |= POSITION & changes.keys()
            needed = frozenset(needed)
        stored_keys = GEOMETRY | {'scale_link'}
        # Stated coordinates of one layer need no reference caption (position_only_plan's case).
        placed = not linked and not reset and mode == 'absolute' and bool(changes) and set(changes) <= POSITION
        reference = None
        if not placed:
            ref = next((cue for cue in targets if cue.id == reference_id), targets[0])
            reference = self.values(ref, primary, frozenset() if reset else needed, world)
            if reference is None:
                return None
            if reference is MISS:
                return MISS
        if not linked and not reset:
            return self._one_layer(targets, language, changes, mode, needed, reference, world, placed)
        transforms = {}
        for cue in targets:
            transform = dict(cue.transform or {})
            saved = transform.get(LAYER_KEY)
            layers = {name: dict(value) if isinstance(value, dict) else value
                      for name, value in saved.items()} if isinstance(saved, dict) else {}
            owner = None
            if linked and not reset:
                owner = self.values(cue, primary, needed, world)
                if owner is MISS:
                    return MISS
            for layer in layers_edited:
                if reset:
                    value = layers.get(layer, {})
                    for key in stored_keys:
                        value.pop(key, None)
                    if not value:
                        layers.pop(layer, None)
                    continue
                before = self.values(cue, layer, needed, world)
                if before is None:
                    continue
                if before is MISS:
                    return MISS
                after = edit_values(before, changes, reference=reference, owner=owner, mode=mode, linked=linked)
                delta = {key: value for key, value in after.items()
                         if key in stored_keys and (key in changes or value != before.get(key))}
                if delta:
                    layers.setdefault(layer, {}).update(delta)
            if layers:
                transform[LAYER_KEY] = layers
            else:
                transform.pop(LAYER_KEY, None)
            transforms[cue.id] = transform
        return transforms

    def _one_layer(self, targets, layer, changes, mode, needed, reference, world, placed):
        """``plan`` for one language layer: ``edit_values`` without the linked pair, written out.

        Only the keys an edit can touch are computed (the changed ones and the
        other scale axis of a locked ratio), so 250 captions take well under a
        millisecond. ``tests/test_layer_geometry_plan.py`` holds this to
        ``transform_plan`` on random edits.
        """
        stored_keys = _STORED
        moved = tuple(POSITION & changes.keys()) if mode == 'delta' else ()
        scaled = tuple(SCALE & changes.keys()) if mode == 'ratio' else ()
        kept = {key: value for key, value in changes.items() if key in stored_keys}
        fixed = kept if placed else None
        axes = SCALE & changes.keys()
        lone = next(iter(axes)) if len(axes) == 1 else None
        other = 'scale_y' if lone == 'scale_x' else 'scale_x'
        optional = layer == 'translation'
        need, entries, finite, nothing = tuple(needed), self.entries, math.isfinite, {}
        transforms = {}
        for cue in targets:
            source = cue.transform
            transform = dict(source) if source else {}
            saved = transform.get(LAYER_KEY)
            layers = {name: dict(value) if isinstance(value, dict) else value
                      for name, value in saved.items()} if isinstance(saved, dict) else {}
            if not optional or world.translated(cue):
                if placed:
                    delta = fixed
                else:
                    # ``values`` for just the keys this edit reads: stated by the layer, else remembered.
                    mine = layers.get(layer)
                    if not isinstance(mine, dict):
                        mine = nothing
                    before = {'scale_link': bool(mine.get('scale_link', True))}
                    stored = None
                    for key in need:
                        value = mine.get(key)
                        if (isinstance(value, (int, float)) and value is not True and value is not False
                                and finite(value) and (value >= 1 or key not in SCALE)):
                            before[key] = float(value)
                            continue
                        if stored is None:
                            entry = entries.get(cue.id)
                            if entry is None or entry[0] is not source or entry[1] != (
                                    cue.text, cue.style_id, cue.base_preset_id, cue.speaker_id):
                                return MISS
                            stored = entry[2].get(layer, MISS)
                            if stored is MISS:
                                return MISS
                            if stored is None:          # remembered as a layer without text
                                before = None
                                break
                        if key not in stored:
                            return MISS
                        before[key] = stored[key]
                    if before is None:
                        delta = None
                    else:
                        delta = dict(kept)
                        for key in moved:
                            delta[key] = before[key] + delta[key] - reference[key]
                        for key in scaled:
                            delta[key] = before[key] * delta[key] / reference[key]
                        if lone and before['scale_link']:      # a locked ratio takes the other axis along
                            value = before[other] * delta[lone] / before[lone]
                            if value != before[other]:
                                delta[other] = value
                if delta:
                    layers.setdefault(layer, {}).update(delta)
            if layers:
                transform[LAYER_KEY] = layers
            else:
                transform.pop(LAYER_KEY, None)
            transforms[cue.id] = transform
        return transforms


def geometry_of(page):
    """The page's remembered layer geometry, bound to its current project."""
    cache = getattr(page, '_caption_layer_geometry', None)
    if cache is None:
        cache = page._caption_layer_geometry = LayerGeometry()
    return cache.bind(page.project)


def measure(project, cues, batch=None):
    """Measured geometry of both layers of ``cues``: what ``LayerGeometry.store`` takes."""
    from .bilingual_layout import translation_for_cue
    from .caption_layer_transform import GeometryBatch
    batch = batch or GeometryBatch(project)
    snapshot = {}
    for cue in cues:
        layers = {'original': batch.values(cue, 'original')}
        layers['translation'] = (batch.values(cue, 'translation')
                                 if translation_for_cue(batch.translations, cue.id) else None)
        snapshot[cue.id] = layers
    return snapshot
