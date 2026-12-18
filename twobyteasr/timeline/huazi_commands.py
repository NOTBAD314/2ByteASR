"""One Studio undo step per confirmed Bunny highlight plan."""
from ..caption_design import huazi_styles
from .agent_handoff import _theme_recipe, preflight_theme
from .studio_commands import SetCuesPresentationCommand


def _build(project, data, text, changed):
    ids = data['style_ids']
    return SetCuesPresentationCommand(project, ids, style_id='default', effect_id='none',
                                      base_preset_ids=ids, restore_generation=True,
                                      text=text, changed=changed, **data)


def command(project, plan, *, changed=None):
    data = huazi_styles.expand(project, plan, preflight_theme, _theme_recipe)
    return _build(project, data, '套用兔白花字', changed)


def remove_command(project, *, changed=None):
    data = huazi_styles.removal(project)
    result = _build(project, data, '移除兔白花字', changed)
    for presentation in result.after.values():
        if not presentation[3].get('text_marks'):
            presentation[3].pop('text_marks', None)
    return result
