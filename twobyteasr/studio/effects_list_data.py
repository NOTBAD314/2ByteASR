"""What the 动效 page's text view lists: its rows, the places beside them, what a search finds, a row's values.

2026-12-16 (the user's pick, draft 3 「分类栏＋一句说明」). The names, aliases and pinyin are 万能秒搜's
(``palette_effects.hits``), the sentences are the cards' own, and every edit goes through ``palette_effects`` or
``effects_library_ui``: this module only says what is shown.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..caption_style.motion_catalog import CATEGORIES, STRENGTH_LIMITS, spec, strength_factor
from ..caption_style.motion_inspector_ui import CATEGORY, HINTS, STAGE_TITLES
from ..i18n import tr
from ..playback.video_effects_catalog import CATALOG, sample_parameters
from . import palette_effects
from .palette_match import fold, near, score

MOTION, EFFECT, TRANSITION = FAMILIES = ('motion', 'effect', 'transition')      # the page's three halves, in order
TITLES = dict(zip(FAMILIES, palette_effects.KINDS))
STAGES = ('entry', 'loop', 'exit', 'words')             # in the order they are heard and seen
FAVOURITE, RECENT, ALL = 'favourite', 'recent', 'all'
SEAM_LIMITS = (100, 3000)                               # a transition's length, ms


@dataclass(frozen=True)
class Row:
    ident: str                   # 'motion:entry:char_pop', 'effect:vhs', 'transition:whip_pan'
    name: str                    # as shown: the user's own name for it first
    hint: str
    place: str                   # 'entry/char' or a category
    card: str                    # its key in ``motion_card_prefs``
    hit: object = field(compare=False, repr=False)

    @property
    def family(self):
        return self.ident.partition(':')[0]

    @property
    def stage(self):
        return self.ident.split(':')[1] if self.family == MOTION else ''

    @property
    def key(self):
        return self.ident.rpartition(':')[2]


@dataclass(frozen=True)
class Place:
    key: str
    title: str
    count: int
    level: int = 0               # 1: inside the place above it
    strong: bool = False


@dataclass
class Value:
    """One value of the open row; ``kind``: 'percent', 'seconds' (ms inside), 'number', 'integer', 'text' or 'color'."""
    key: str
    label: str
    value: object
    low: float = 0.
    high: float = 1.
    kind: str = 'percent'
    main: bool = True            # shown at once; the others are under 「更多参数」

    def shown(self, value=None):
        value = self.value if value is None else value
        if self.kind == 'percent':
            return f'{round(float(value) * 100)}%'
        if self.kind == 'seconds':
            return f'{float(value) / 1000:.2f}s'
        return str(int(value)) if self.kind == 'integer' else f'{float(value):.2f}'


class Rows:
    """Every caption motion, picture effect and transition of this build, under the names the user gave them."""

    def __init__(self, page):
        from ..caption_style.motion_card_prefs import card_key, prefs
        from ..design.card_grid import split_title
        from ..playback.video_effects_hints import hint
        self.prefs, self.all = prefs(), []
        for hit in palette_effects.hits(page):
            family, _, key = hit.ident.partition(':')
            if family == MOTION:
                stage, _, name = key.partition(':')
                card, title = card_key('caption', stage, name), hit.title
                place, says = f'{stage}/{CATEGORY.get((stage, name))}', HINTS.get((stage, name), '')
            else:
                card, title = card_key(family, key), str(tr(split_title(CATALOG[key].title)[0]))
                place, says = CATALOG[key].category, hint(key)
            self.all.append(Row(hit.ident, self.prefs.shown_name(card, title), str(tr(says)) if says else '', place, card, hit))
        self.by_ident = {row.ident: row for row in self.all}

    def of(self, family, key=ALL):
        """The rows of one place, in the order they are listed."""
        if key == FAVOURITE:
            return [row for row in self.all if row.family == family and self.prefs.is_favourite(row.card)]
        if key == RECENT:
            return [self.by_ident[ident] for ident in palette_effects.recent()
                    if ident in self.by_ident and self.by_ident[ident].family == family]
        return [row for row in self.all if row.family == family
                and (key == ALL or row.place == key or row.place.startswith(key + '/'))]

    def _groups(self, family):
        """[(key, title)] that split ``family``: stages with their kinds, or the catalog's categories."""
        if family == MOTION:
            return [(f'{stage}/{key}', title) for stage in STAGES for key, title in CATEGORIES[stage]]
        return [(category, category) for category in dict.fromkeys(row.place for row in self.of(family))]

    def first_place(self, family):
        return STAGES[0] if family == MOTION else ALL

    def places(self, family, chosen):
        """The column on the left; only the chosen stage shows what is inside it."""
        found = [Place(FAVOURITE, str(tr('收藏')), len(self.of(family, FAVOURITE))),
                 Place(RECENT, str(tr('最近')), len(self.of(family, RECENT)))]
        if family != MOTION:
            found.append(Place(ALL, str(tr('全部')), len(self.of(family)), strong=True))
            return found + [Place(key, str(tr(title)), len(self.of(family, key))) for key, title in self._groups(family)]
        for stage in STAGES:
            found.append(Place(stage, str(tr(STAGE_TITLES[stage])), len(self.of(family, stage)), strong=True))
            if chosen.partition('/')[0] == stage:
                found += [Place(key, str(tr(title)), len(self.of(family, key)), 1) for key, title in self._groups(family)
                          if key.startswith(stage + '/')]
        return found

    def sections(self, family, chosen):
        """[(heading, rows)] of one place: a stage or 全部 is split into its kinds."""
        if chosen == ALL or chosen in STAGES:
            parts = [(title, self.of(family, key)) for key, title in self._groups(family)
                     if chosen == ALL or key.startswith(chosen + '/')]
        elif chosen in (FAVOURITE, RECENT):
            parts = [('收藏' if chosen == FAVOURITE else '最近', self.of(family, chosen))]
        else:
            parts = [(dict(self._groups(family)).get(chosen, chosen), self.of(family, chosen))]
        return [(str(tr(title)), rows) for title, rows in parts if rows]

    def search(self, text, first=MOTION):
        """(sections, places, {family: how many}) for what was typed, the half in front (``first``) on top.

        Names, aliases and pinyin count more than a word in the sentence; with nothing found, near misses are told.
        """
        query = fold(text)
        ranked = []
        for order, row in enumerate(self.all):
            value = score(query, row.hit) or (60 if query in fold(row.name) else 30 if query in fold(row.hint) else 0)
            if value:
                ranked.append((-value, order, row))
        rows = [row for _value, _order, row in sorted(ranked, key=lambda item: item[:2])]
        counts = {family: sum(row.family == family for row in rows) for family in FAMILIES}
        if not rows:
            close = [self.by_ident[hit.ident] for _value, hit in near(query, [row.hit for row in self.all], limit=8)]
            return ([(str(tr('名字相近的')), close)] if close else []), [], counts
        sections, places = [], []
        for family in sorted(FAMILIES, key=lambda family: family != first):
            own = [row for row in rows if row.family == family]
            if not own:
                continue
            places.append(Place(family, str(tr(TITLES[family])), len(own), strong=True))
            if family != MOTION:
                sections.append((str(tr(TITLES[family])), own))
                continue
            for stage in STAGES:
                if part := [row for row in own if row.stage == stage]:
                    title = str(tr(STAGE_TITLES[stage]))
                    sections.append((title, part))
                    places.append(Place(f'{MOTION}:{stage}', title, len(part), 1))
        return sections, places, counts


# ------------------------------------------------------------------ what the selection carries

def applied(page, cut=None):
    """{ident: instance id} of what the selected caption, clip and cut point already have."""
    from .effects_library_ui import entries
    if page.project is None:
        return {}
    found = {}
    if page.session._cue_lookup.get(page.selected_cue_id) is not None:
        inspector = page.motion_inspector
        found.update({f'{MOTION}:{stage}:{inspector.selected(stage)}': stage for stage in STAGES if inspector.summary(stage)[1]})
    for family, target in ((EFFECT, palette_effects.chosen_clips(page)[1]), (TRANSITION, cut)):
        found.update({f'{family}:{entry["id"]}': entry['instance'] for entry in entries(page.project, target)
                      if entry.get('id') in CATALOG and entry.get('instance')})
    return found


def _main_first(preset):
    """The preset's parameters, its main one (强度 where it has one) first."""
    numeric = [item for item in preset.parameters if item.control in ('slider', 'integer')]
    main = next((item for item in numeric if item.key == 'amount'), numeric[0] if numeric else None)
    return main, [item for item in preset.parameters if item is not main]


def values(page, row, instance=None, cut=None):
    """The open row's values: what it is set to when the selection has it (``instance``), else what it would start with."""
    if row.family == MOTION:
        return _motion_values(page, row, instance is not None)
    from .effects_library_ui import entries, seam_record
    preset = CATALOG[row.key]
    target = cut if row.family == TRANSITION else palette_effects.chosen_clips(page)[1]
    entry = next((entry for entry in entries(page.project, target) if entry.get('instance') == instance), None) if instance else None
    now = {item.key: item.default for item in preset.parameters}
    if entry is not None:
        try:
            now.update(sample_parameters(preset, entry['params'], entry.get('keyframes') or {}, _phase(page, target)))
        except (ValueError, KeyError, StopIteration):
            now.update(entry.get('params') or {})
    main, rest = _main_first(preset)

    def told(item, first):
        kind = (item.control if item.control in ('text', 'color', 'integer') else
                'percent' if (item.minimum, item.maximum) == (0., 1.) else 'number')
        return Value(item.key, item.label, now[item.key], item.minimum, item.maximum, kind, first)
    found = [told(main, True)] if main else []
    if row.family == TRANSITION:
        record = seam_record(page.project, cut) if cut and page.project else None
        usual = page.project.studio_state.get('default_video_transition_ms', 500) if page.project else 500
        found.append(Value('duration', '时长', int((record or {}).get('duration_ms', usual)), *SEAM_LIMITS, 'seconds'))
    return found + [told(item, False) for item in rest]


def _phase(page, target):
    """Where the playhead stands in the clip or the transition, 0 to 1."""
    from .effects_library_ui import clip_for, seam_record
    if target.right:
        row = seam_record(page.project, target)
        start, end = row['start_ms'], row['end_ms']
    else:
        clip = clip_for(page.project, target)[1]
        start, end = clip.timeline_in_ms, clip.timeline_out_ms
    return round(min(1., max(0., (page.timeline.playhead_ms - start) / max(1, end - start))), 6)


def _motion_values(page, row, on):
    from ..caption_style.studio_style_controller import strength_data
    if row.stage == 'words':
        return []
    inspector, item = page.motion_inspector, spec(row.stage, row.key)
    # Choosing an entrance starts at its own strength; the exit and the loop keep the caption's.
    strength = strength_factor(strength_data(page)) if on or row.stage != 'entry' else 1.
    if on or (row.stage == 'exit' and (item is None or item.legacy)):
        length = inspector.duration_control(row.stage).value()
    elif item is not None and not item.legacy:
        length = item.duration
    else:
        length = (page._motion_source(row.key).get('entry') or {}).get('duration', 180)
    return [Value('strength', '强度', strength, *STRENGTH_LIMITS, 'percent'),
            Value('duration', '循环周期' if row.stage == 'loop' else '时长', int(length),
                  120 if row.stage == 'loop' else 50, 4000, 'seconds')]


def direction(page, row, on):
    """'left', 'right', 'up' or 'down' for a motion that has one, else ''."""
    if row.family != MOTION or row.stage not in ('entry', 'exit'):
        return ''
    item = spec(row.stage, row.key)
    own = item.directional if item is not None else None
    return (page.motion_inspector.direction(row.stage) if on else own) or ''


def word_colour(page, row, on):
    """The word colour a 逐词 motion has or would start with; '' for one without a colour of its own."""
    if row.stage != 'words' or row.key in ('word_reveal', 'word_pop'):
        return ''
    from ..caption_style.letter_motion import PRESETS
    if on:
        return str(page.motion_word_color.currentData() or '')
    return '#4D9FFF' if row.key == 'karaoke_wipe' else PRESETS[row.key][2] if row.key in PRESETS else \
        str(page.motion_word_color.currentData() or '#FFD166')


# ------------------------------------------------------------------ changing and removing it

def change(page, row, key, value, instance, cut=None):
    """One value of what the selection already has."""
    from .effects_library_ui import edit_entry, set_seam_duration
    if row.family == MOTION:
        palette_effects.change_motion(page, row.stage, key, value)
    elif row.family == TRANSITION and key == 'duration':
        set_seam_duration(page, cut, round(value))
    else:
        edit_entry(page, cut if row.family == TRANSITION else palette_effects.chosen_clips(page)[1], instance, key, value)


def remove(page, row, instance, cut=None):
    """Take it off the selection again, as one undo step; off every selected clip that has it."""
    from .effects_library_ui import edit_entry
    if row.family == MOTION:
        palette_effects.change_motion(page, row.stage, 'type', 'none')
        return
    if row.family == TRANSITION:
        edit_entry(page, cut, instance, remove=True)
        return
    clips, main = palette_effects.chosen_clips(page)
    if len(clips) == 1:
        edit_entry(page, main, instance, remove=True)
    else:
        palette_effects.remove_from_clips(page, row.key, clips)


__all__ = ['ALL', 'EFFECT', 'FAMILIES', 'FAVOURITE', 'MOTION', 'Place', 'RECENT', 'Row', 'Rows', 'TRANSITION', 'Value',
           'applied', 'change', 'direction', 'remove', 'values', 'word_colour']
