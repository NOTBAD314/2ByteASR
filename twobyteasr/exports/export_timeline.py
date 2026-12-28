"""Freeze the editor's timeline subtitle view at the export boundary."""
from copy import deepcopy
from pathlib import Path


def output_canvas(snapshot, width=None, height=None):
    """Adapt a worker-owned project to the requested output aspect ratio.

    Equal ratios retain the authored design canvas exactly. A new ratio keeps
    its design height/font sizes and changes the available width; explicit
    horizontal anchors retain their fraction of the canvas. Source/video
    transforms are normalized and keep their existing contain/cover/stretch
    policy. This never changes the canonical editor project.
    """
    old_width = max(1, int(snapshot.render_settings.get('play_res_x', 1920)))
    old_height = max(1, int(snapshot.render_settings.get('play_res_y', 1080)))
    width = max(1, int(width or snapshot.media.width or old_width))
    height = max(1, int(height or snapshot.media.height or old_height))
    new_width = design_width(snapshot, width, height)
    same_ratio = new_width == old_width
    if not same_ratio:
        reflow_design_width(snapshot, new_width)
    snapshot.__dict__['_output_canvas'] = dict(
        authored=[old_width, old_height], design=[new_width, old_height], output=[width, height],
        relayout=not same_ratio, rule='preserve-design-height', video_fit='per-clip')
    return snapshot


def design_width(project, width, height):
    """The design canvas width for a ``width`` × ``height`` picture: the design height stays.

    The current width when the shapes already agree (within a pixel of the larger side)."""
    old_width = max(1, int(project.render_settings.get('play_res_x', 1920)))
    old_height = max(1, int(project.render_settings.get('play_res_y', 1080)))
    width, height = max(1, int(width)), max(1, int(height))
    if abs(width*old_height-height*old_width) <= max(width, height):
        return old_width
    return max(1, round(old_height*width/height))


def reflow_design_width(project, new_width):
    """Give the design canvas (PlayRes) ``new_width`` at the same height, in place.

    Font sizes and vertical positions stay. Horizontal anchors keep their fraction of the
    width: styles, cue and language-layer positions and their position keyframes, recipe
    layouts and the caption group's offset. The export uses it for an output of another
    shape; opening a project uses it so the design canvas has the picture's shape
    (projects/caption_canvas.py).
    """
    old_width = max(1, int(project.render_settings.get('play_res_x', 1920)))
    old_height = max(1, int(project.render_settings.get('play_res_y', 1080)))
    ratio = new_width/old_width
    for style in project.styles:
        if style.position_x is not None:
            style.position_x *= ratio
    def transform(value):
        if not isinstance(value, dict):
            return
        for key in ('position_x', '_name_layout_width'):
            if isinstance(value.get(key), (int, float)):
                value[key] *= ratio
        # 2026-12-18: language-layer keys are project pixels too; they stayed put and moved off
        # their caption on a canvas of another width.
        curves = value.get('keyframes')
        if isinstance(curves, dict) and isinstance(curves.get('position_x'), list):
            for point in curves['position_x']:
                if isinstance(point, list) and len(point) > 1 and isinstance(point[1], (int, float)):
                    point[1] *= ratio
        for key in ('language_layers', '_geometry_base', 'initial_layout'):
            nested = value.get(key)
            if key == 'language_layers' and isinstance(nested, dict):
                for layer in nested.values():
                    transform(layer)
            else:
                transform(nested)
    for cue in project.cues:
        transform(cue.transform)
    for recipe in project.style_recipes.values():
        layout = recipe.get('layout', {}) if isinstance(recipe, dict) else {}
        if isinstance(layout.get('positionX'), (int, float)):
            layout['positionX'] *= ratio
    for cue in project.cues:
        for key in ('_recipe_base', '_recipe_patch'):
            recipe = cue.appearance_override.get(key)
            layout = recipe.get('layout', {}) if isinstance(recipe, dict) else {}
            if isinstance(layout.get('positionX'), (int, float)):
                layout['positionX'] *= ratio
    group = project.studio_state.get('caption_group_transform')
    if isinstance(group, dict) and isinstance(group.get('dx'), (int, float)):
        group['dx'] *= ratio
    project.render_settings.update(play_res_x=new_width, play_res_y=old_height)


def export_project_snapshot(project, *, start_ms=None, end_ms=None, width=None, height=None, check_integrity=True,
                            punctuation_mode=None):
    from ..timeline.studio_edit_sequence import projected_cues
    from ..storage.half_characters import make_whole
    from ..projects.project_snapshot import document_snapshot
    runtime = getattr(project, '_studio_state_runtime', None)
    if runtime is not None and runtime._active is not None:
        raise RuntimeError('不能在编辑事务提交前创建导出快照')
    from ..caption_style.collision_layout import visible_subtitle_cues
    visible = [c for c in visible_subtitle_cues(project, projected_cues(project, domain="timeline"))
                             if (start_ms is None or c.end_ms > start_ms)
                             and (end_ms is None or c.start_ms < end_ms)]
    from .caption_integrity import require_confirmed_empty_sources
    if check_integrity:
        require_confirmed_empty_sources(project,visible)
    snapshot = document_snapshot(project, cues=visible)
    # Half an emoji cannot be drawn or written: the film leaves it out, the edited project keeps it.
    make_whole(snapshot, keep=('path', 'canonical_source'))
    # Burn-in (libass, still frames, web renderer) shows the punctuation choice.
    from ..subtitle_rules.punctuation_style import STATE_KEY, mark_cues_styled, state_value, style_cues
    if punctuation_mode is not None:
        snapshot.studio_state[STATE_KEY] = state_value(punctuation_mode)
    snapshot.cues = style_cues(snapshot, snapshot.cues)
    mark_cues_styled(snapshot)  # compile_ass(snapshot) must not style them again (math formulas, ADR 0124)
    snapshot.render_settings['_cue_domain'] = 'timeline'
    # A live runtime has source cue lookups. It must never override the frozen
    # projected cues when building a visual snapshot in the export worker.
    snapshot.__dict__.pop('_studio_state_runtime', None)
    return output_canvas(snapshot, width, height) if width is not None or height is not None else snapshot


def write_export_ass(project, path, *, fps=None, skip_empty=False, start_ms=None, end_ms=None,
                     width=None, height=None, require_layout_fit=False, punctuation_mode=None):
    snapshot = export_project_snapshot(project, start_ms=start_ms, end_ms=end_ms, width=width, height=height,
                                       punctuation_mode=punctuation_mode)
    if require_layout_fit:
        from .output_caption_layout import require_layout_fit as validate_layout
        validate_layout(snapshot)
    if snapshot.cues or not skip_empty:
        from ..rendering.ass_compiler import compile_ass
        Path(path).write_text(compile_ass(snapshot, frame_rate=fps), encoding="utf-8-sig")
    return snapshot
