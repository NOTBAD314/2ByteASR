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


def _render_document(project, cues):
    """Select before detaching so a lazy history field is never opened."""
    from dataclasses import fields
    from ..projects.document_read import EDIT_JOURNAL_KEY, read_fields, published_root
    from ..projects.recognition_evidence_store import FIELDS
    from ..projects.studio_project import SubtitleProject
    from .render_snapshot import render_snapshot
    from ..projects.save_ownership import access
    from ..timeline.studio_edit_sequence import sequence_of
    if published_root(project) is None:
        return render_snapshot(project, cues=cues, video_only=True)
    with access(project):
        state = read_fields(project, 'studio_state')
        draft = object.__new__(SubtitleProject)
        omitted = {EDIT_JOURNAL_KEY, 'caption_timeline', 'term_word_overrides', 'cue_statuses',
                   'review_risks', 'segmentation_review_records', 'glossary_proofread_review'}
        active = {k: state[k] for k in state if k not in omitted}
        from ..timeline.studio_edit_sequence import source_cue_id_of
        ids = {k for c in cues for k in (c.id, source_cue_id_of(c.id))}
        def subset(bank):
            return {key: v for key in ids if (v := bank.get(key)) is not None}
        if 'caption_timeline' in state:
            root = published_root(project)
            if root is not None:
                rows = {k: root.row_state(k) for k in ids}
                active['caption_timeline'] = dict(version=1, instances={k:r for k,(r,_) in rows.items() if r})
                active['term_word_overrides'] = {k:r for k,(_,r) in rows.items() if r}
            else:
                timeline = state['caption_timeline']
                active['caption_timeline'] = {k:v for k,v in timeline.items() if k not in ('instances','source_archive')}
                active['caption_timeline']['instances'] = subset(timeline.get('instances', {}))
        if 'term_word_overrides' not in active:
            active['term_word_overrides'] = subset(state.get('term_word_overrides', {}))
        metadata = read_fields(project, 'generation_metadata')
        meta = {k: metadata[k] for k in metadata
                if k not in FIELDS and k not in ('translations', 'translation_records', 'range_recognitions')}
        if 'translations' in metadata:
            meta['translations'] = subset(metadata['translations'])
        if 'translation_records' in metadata:
            tr = metadata['translation_records']
            meta['translation_records'] = dict(tr, records=subset(tr.get('records', {})))
        from .render_snapshot import _uses_evidence
        selected = dict(studio_state=active, generation_metadata=meta,
                        asr_evidence=project.asr_evidence if _uses_evidence(project, cues) else {},
                        edit_history=[], cues=cues, edit_sequence=sequence_of(project).to_dict())
        for item in fields(project):
            if item.name not in selected:
                selected[item.name] = getattr(project, item.name)
        vars(draft).update(selected)
        return render_snapshot(draft, cues=cues, video_only=True)


def export_project_snapshot(project, *, start_ms=None, end_ms=None, width=None, height=None, check_integrity=True,
                            punctuation_mode=None, render_only=False, burn=True):
    from ..projects.unified_document import verify_export
    verify_export(project)
    from ..timeline.studio_edit_sequence import projected_cues
    from .render_snapshot import render_snapshot
    from ..storage.half_characters import make_whole
    runtime = getattr(project, '_studio_state_runtime', None)
    if runtime is not None and runtime._active is not None:
        raise RuntimeError('不能在编辑事务提交前创建导出快照')
    from ..caption_style.collision_layout import visible_subtitle_cues
    visible = [] if not burn else [c for c in visible_subtitle_cues(project, projected_cues(project, domain="timeline"))
                             if (start_ms is None or c.end_ms > start_ms)
                             and (end_ms is None or c.start_ms < end_ms)]
    from .caption_integrity import require_confirmed_empty_sources
    if check_integrity:
        require_confirmed_empty_sources(project,visible)
    snapshot = _render_document(project, visible) if render_only else render_snapshot(project, cues=visible)
    # Half an emoji cannot be drawn or written: the film leaves it out, the edited project keeps it.
    make_whole(snapshot, keep=('path', 'canonical_source'))
    # Burn-in (libass, still frames, web renderer) shows the punctuation choice.
    from ..subtitle_rules.punctuation_style import mark_cues_styled, style_cues, use_mode
    if punctuation_mode is not None:
        use_mode(snapshot, punctuation_mode, source=project)
    snapshot.cues = style_cues(snapshot, snapshot.cues)
    mark_cues_styled(snapshot)  # compile_ass(snapshot) must not style them again (math formulas, ADR 0124)
    snapshot.render_settings['_cue_domain'] = 'timeline'
    # A live runtime has source cue lookups. It must never override the frozen
    # projected cues when building a visual snapshot in the export worker.
    snapshot.__dict__.pop('_studio_state_runtime', None)
    return output_canvas(snapshot, width, height) if width is not None or height is not None else snapshot


def write_export_ass(project, path, *, fps=None, skip_empty=False, start_ms=None, end_ms=None,
                     width=None, height=None, require_layout_fit=False, punctuation_mode=None,
                     render_only=False, burn=True):
    snapshot = export_project_snapshot(project, start_ms=start_ms, end_ms=end_ms, width=width, height=height,
                                       punctuation_mode=punctuation_mode, render_only=render_only, burn=burn)
    return write_snapshot_ass(snapshot, path, fps=fps, start_ms=start_ms, skip_empty=skip_empty,
                              require_layout_fit=require_layout_fit)


def ass_word_clock(project, cues, fps=None, *, exact_headers=False):
    """Translate discrete word edges into the clock of an ASS event.

    The editor changes state at t. A one-millisecond ASS transform reaches
    its new value at its *end*. The event header is on a centisecond grid,
    which can also differ from the cue origin. Adjust only export copies of
    these steps. K-axis data, cue timestamps and animated glyphs stay intact.
    """
    from copy import copy
    from ..caption_style.word_animation import build_word_animation, word_part
    from ..timeline.caption_frame_time import ass_frame_ms, project_frame_rate

    modes = {'word_reveal', 'word_current', 'karaoke_highlight'}
    effects = {key for key, value in project.effects.items() if word_part(value).get('type') in modes}
    if not effects:
        return project
    rate = fps or project_frame_rate(project)
    plans = dict(getattr(project, '_word_animation_plans', {}))
    changed = False
    for cue in cues:
        if cue.effect_id not in effects:
            continue
        plan = plans.get(cue.id) or build_word_animation(project, cue)
        if not plan.get('spans') or plan.get('units') or plan.get('mode') not in modes:
            continue
        # Same event origin as _dialogue_line: non-centisecond cues use a
        # containing event with an exact millisecond visibility envelope.
        start = cue.start_ms
        origin = start//10*10 if exact_headers or start % 10 or cue.end_ms % 10 else ass_frame_ms(start, rate)
        shift = start - origin - 1
        spans = [dict(row, start_ms=row['start_ms'] + shift, end_ms=row['end_ms'] + shift)
                 for row in plan['spans']]
        plans[cue.id] = dict(plan, spans=spans)
        changed = True
    if not changed:
        return project
    view = copy(project)
    view._word_animation_plans = plans
    return view


def _range_headers(lines, cues, rate):
    """A range's first picture need not be on the original zero-based grid.

    libass receives absolute project timestamps, so representable cue edges
    should retain their exact times. Match only entire generated events:
    leave split motion segments and millisecond fade envelopes alone.
    """
    from ..rendering.ass_compiler import _ass_time
    from ..timeline.caption_frame_time import ass_frame_ms

    exact = {c.id: c for c in cues if not c.start_ms % 10 and not c.end_ms % 10}
    cue = None
    for line in lines:
        if line.startswith('; CollisionCue='):
            cue = exact.get(line.partition('=')[2].strip())
        elif cue is not None and line.startswith('Dialogue:'):
            fields = line.split(',', 3)
            edges = (cue.start_ms, cue.end_ms)
            if fields[1:3] == [_ass_time(ass_frame_ms(t, rate)) for t in edges]:
                fields[1:3] = [_ass_time(t) for t in edges]
                line = ','.join(fields)
        yield line


def write_snapshot_ass(snapshot, path, *, fps=None, start_ms=None, skip_empty=False,
                       require_layout_fit=False, cancelled=None):
    """The subtitle file of a snapshot that is already on its output canvas. Any thread."""
    from .export_steps import enter_step
    prepared = {}
    if require_layout_fit:
        from .output_caption_layout import require_layout_fit as validate_layout
        enter_step('styles', done=0, total=len(snapshot.cues))
        if snapshot.cues:
            # Validation can normalize records. Freeze the display rows only afterwards,
            # so the fit check and the ASS writer use exactly the same style inputs.
            snapshot.validate()
            resolved = {}
            shown = validate_layout(snapshot, cancelled=cancelled, resolved=resolved)
            prepared = dict(validated=True, display_cues=shown, checked_layout=resolved)
        else:
            validate_layout(snapshot, cancelled=cancelled)
    if snapshot.cues or not skip_empty:
        from ..rendering.ass_compiler import compile_ass
        enter_step('ass', done=0, total=len(snapshot.cues))
        from fractions import Fraction
        from ..timeline.caption_frame_time import project_frame_rate
        rate = fps or project_frame_rate(snapshot)
        origin = Fraction(str(start_ms or 0)) / 1000
        grid = Fraction(str(rate)).limit_denominator(100100) if rate else None
        shifted = bool(origin and grid and (origin * grid).denominator != 1)
        cues = prepared.get('display_cues', snapshot.cues)
        view = ass_word_clock(snapshot, cues, rate, exact_headers=shifted)
        content = compile_ass(view, frame_rate=fps, stream=shifted, **prepared)
        if shifted:
            content = ''.join(_range_headers(content, cues, rate))
        Path(path).write_text(content, encoding='utf-8-sig')
    return snapshot
