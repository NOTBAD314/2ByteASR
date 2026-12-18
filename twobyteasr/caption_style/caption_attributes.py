"""粘贴属性 for captions (2026-12-16): the chosen parts of one caption's look given to others.

Both sides are read as they are drawn (``resolve_cue_visual``), so a font or colour that was changed on the line
itself is copied too. Text, times, speaker and translation are never touched.
"""
from __future__ import annotations

import copy
from dataclasses import asdict, dataclass
import hashlib
import json

from .style_resolution import resolve_cue_visual

FONT = ('font_family', 'font_size', 'font_weight', 'font_style_name', 'font_file', 'font_face_index', 'bold', 'italic',
        'underline', 'spacing')
LOOK = ('primary_color', 'outline_color', 'outline_width', 'outline2_color', 'outline2_width', 'shadow', 'back_color', 'border_style')
PLACE = ('position_x', 'position_y', 'alignment', 'margin_l', 'margin_r', 'margin_v', 'scale_x', 'scale_y')
LOOK_SECTIONS = ('engine', 'colors', 'outline', 'background', 'effects', 'ass', 'visualGraph', 'webTheme')
GROUPS = (('font', '字体、字号和字距'), ('look', '颜色、描边、阴影和底框'), ('motion', '出入场和逐字动效'), ('place', '位置、对齐和缩放'))
WORDS = dict(GROUPS)


@dataclass
class CopiedCaption:
    name: str
    style: object
    recipe: dict
    effect_id: str
    effect: object
    transform: dict
    base_preset_id: str = ''
    groups: tuple = tuple(key for key, _ in GROUPS)


def _recipe(project, cue, style):
    from .scoped_style import effective_layer_recipe
    return effective_layer_recipe(project, cue, style=style).to_dict()


def capture_caption(project, cue_id):
    cue = next((cue for cue in project.cues if cue.id == cue_id), None)
    if cue is None:
        return None
    style = resolve_cue_visual(project, cue).style
    return CopiedCaption(str(cue.text or ''), copy.deepcopy(style), _recipe(project, cue, style), str(cue.effect_id or 'none'),
                         copy.deepcopy(project.effects.get(cue.effect_id)), copy.deepcopy(dict(cue.transform or {})),
                         str(cue.base_preset_id or ''))


def _pasted(project, copied, groups, cue):
    """(style, recipe, appearance, transform) of one line with the chosen parts taken over."""
    style = resolve_cue_visual(project, cue).style
    recipe = _recipe(project, cue, style)
    appearance, transform = copy.deepcopy(dict(cue.appearance_override or {})), copy.deepcopy(dict(cue.transform or {}))
    appearance.pop('_recipe_patch', None)                # already in ``recipe``
    appearance.pop('_recipe_base', None)
    if 'font' in groups:
        recipe['typography'] = copy.deepcopy(copied.recipe.get('typography') or {})
        appearance.pop('original', None)                 # the font size of the original line in a bilingual pair
        transform.pop('font_size', None)
        for layer in (transform.get('language_layers') or {}).values():
            if isinstance(layer, dict):
                layer.pop('font_size', None)
    if 'look' in groups:
        for name in LOOK_SECTIONS:
            if name in copied.recipe:
                recipe[name] = copy.deepcopy(copied.recipe[name])
            else:
                recipe.pop(name, None)
        placed = (copied.recipe.get('layout') or {}).get('webPlacement')
        if placed and 'webPlacement' not in (recipe.get('layout') or {}):
            recipe.setdefault('layout', {})['webPlacement'] = copy.deepcopy(placed)
    if 'motion' in groups:
        for name in ('motion', 'wordHighlight'):
            if name in copied.recipe:
                recipe[name] = copy.deepcopy(copied.recipe[name])
            else:
                recipe.pop(name, None)
    if 'place' in groups:
        recipe['layout'] = copy.deepcopy(copied.recipe.get('layout') or {})
        for name in (*PLACE, 'rotation', 'initial_layout', '_canvas_transform'):
            if name in copied.transform:
                transform[name] = copy.deepcopy(copied.transform[name])
            else:
                transform.pop(name, None)
    for group, names in (('font', FONT), ('look', LOOK), ('place', PLACE)):
        if group in groups:
            for name in names:
                setattr(style, name, copy.deepcopy(getattr(copied.style, name)))
    style.validate()
    return style, recipe, appearance, transform


def _over_base(base, style, recipe, appearance):
    """The line keeps naming its preset; what differs from that preset is written on the line."""
    from .style_recipe import normalize_shadow_contract
    for name in (*FONT, *LOOK):
        value = getattr(style, name)
        rich = name == 'shadow' and (recipe.get('outline') or {}).get('shadow') != normalize_shadow_contract(value)
        if value == getattr(base, name) or rich:           # a shadow with its own angle and blur lives in the recipe
            appearance.pop(name, None)
        else:
            appearance[name] = copy.deepcopy(value)


def paste_caption_command(project, copied, groups, cue_ids, *, changed=None):
    """One undo step; ValueError says why nothing can be pasted."""
    from ..timeline.studio_commands import SetCuesPresentationCommand
    wanted, groups = set(cue_ids), set(groups)
    cues = [cue for cue in project.cues if cue.id in wanted]
    if not cues:
        raise ValueError('先选中要贴上属性的字幕')
    if not groups:
        raise ValueError('至少选一项属性')
    styles, recipes, effects = {style.id: style for style in project.styles}, dict(project.style_recipes), dict(project.effects)
    style_ids, bases, appearances, transforms, effect_ids = {}, {}, {}, {}, {}
    for cue in cues:
        style, recipe, appearances[cue.id], transforms[cue.id] = _pasted(project, copied, groups, cue)
        base = copied.base_preset_id if {'font', 'look'} <= groups and copied.base_preset_id in styles else cue.base_preset_id
        if base not in styles:
            base = cue.style_id if cue.style_id in styles else 'default'
        _over_base(styles[base], style, recipe, appearances[cue.id])
        signature = {name: value for name, value in asdict(style).items() if name != 'id'}
        digest = hashlib.sha1(json.dumps([signature, recipe], sort_keys=True, ensure_ascii=False).encode('utf8')).hexdigest()[:12]
        style.id = f"{base.split('-scope-')[0]}-scope-{digest}"
        styles[style.id], recipes[style.id] = style, recipe
        style_ids[cue.id], bases[cue.id] = style.id, base
        effect_ids[cue.id] = copied.effect_id if 'motion' in groups else cue.effect_id
    if 'motion' in groups and copied.effect is not None:
        effects[copied.effect_id] = copy.deepcopy(copied.effect)
    return SetCuesPresentationCommand(
        project, list(style_ids), style_id=cues[0].style_id, effect_id=cues[0].effect_id, style_ids=style_ids, base_preset_ids=bases,
        effect_ids=effect_ids, appearance_overrides=appearances, transform_overrides=transforms, styles=list(styles.values()),
        effects=effects, style_recipes=recipes, text='粘贴属性', changed=changed, merge_enabled=False)
