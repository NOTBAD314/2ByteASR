"""Deterministic ASS and plain-text compiler for Subtitle Studio projects."""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

from ..projects.studio_project import SubtitleProject, SubtitleStyle, StudioCue
from ..projects.studio_revisions import thaw_json
from ..caption_style.effect_dsl import (
    compile_effect_override,
    compile_effect_text,
    compile_position_motion_segments,
    validate_effect,
)


ASS_FORMAT_VERSION = "v4.00+"
VIDEO_COLOURS = "YCbCr Matrix: TV.709"
_ASS_COLOR = re.compile(r"^&H([0-9A-Fa-f]{8})&?$")
_HEX_COLOR = re.compile(r"^#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")


def _ass_number(value: float) -> str:
    number = float(value)
    return str(int(number)) if number.is_integer() else f"{number:.2f}".rstrip("0").rstrip(".")


def _ass_color(value: str, default: str) -> str:
    text = str(value or default).strip()
    match = _ASS_COLOR.fullmatch(text)
    if match:
        return f"&H{match.group(1).upper()}"
    match = _HEX_COLOR.fullmatch(text)
    if not match:
        match = _HEX_COLOR.fullmatch(default)
    digits = match.group(1).upper()
    if len(digits) == 6:
        alpha, red, green, blue = "00", digits[0:2], digits[2:4], digits[4:6]
    else:
        # Qt emits extended colors as #AARRGGBB (alpha first), while ASS
        # stores transparency as inverse alpha: 00 opaque, FF invisible.
        qt_alpha, red, green, blue = (
            int(digits[0:2], 16), digits[2:4], digits[4:6], digits[6:8]
        )
        alpha = f"{255 - qt_alpha:02X}"
    return f"&H{alpha}{blue}{green}{red}"


def _ass_time(milliseconds: int) -> str:
    centiseconds = max(0, int(milliseconds)) // 10
    hours, remainder = divmod(centiseconds, 360_000)
    minutes, remainder = divmod(remainder, 6_000)
    seconds, fraction = divmod(remainder, 100)
    return f"{hours}:{minutes:02d}:{seconds:02d}.{fraction:02d}"


def _ass_name(value: str, fallback: str) -> str:
    cleaned = str(value or fallback).replace(",", " ").replace("\r", " ").replace("\n", " ").strip()
    return cleaned or fallback


def _ass_style_name(style_id: str) -> str:
    """Map the internal default id to libass's canonical built-in name.

    A lowercase ``default`` style is parsed but libass can still resolve
    events to its built-in ``Default`` style, silently discarding FontSize.
    """
    name = _ass_name(style_id, "Default")
    return "Default" if name.casefold() == "default" else name


KARAOKE_SUNG_COLOR = "#FFD166"


def escape_ass_text(value: str) -> str:
    """Keep cue text out of ASS override-tag syntax."""
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    # libass does not consume a doubled backslash as a single literal.
    # A zero-width word joiner keeps it separate from N/n/h and the next tag.
    text = text.replace("\\", "\\\u2060")
    text = text.replace("{", "｛").replace("}", "｝")
    # libass trims ordinary spaces at line edges. They belong to the shared
    # measured line advance, so encode just those edges as hard spaces.
    lines = [re.sub(r'(^ +| +$)', lambda match: r'\h'*len(match.group()), line)
             for line in text.split('\n')]
    return r'\N'.join(lines)


def _style_line(style: SubtitleStyle) -> str:
    # ASS carries a single Outline per Style. With two stroke layers the wider
    # one is the closest single-layer approximation; the full stack renders in
    # the Qt/Remotion previews and the advanced renderer.
    outline_color = style.outline_color
    outline_width = style.outline_width
    if style.outline2_width > style.outline_width:
        outline_color = style.outline2_color or outline_color
        outline_width = style.outline2_width
    values = (
        _ass_style_name(style.id),
        _ass_name(style.font_family, "Microsoft YaHei UI"),
        _ass_number(style.font_size),
        _ass_color(style.primary_color, "#FFFFFF"),
        _ass_color(style.primary_color, "#FFFFFF"),
        _ass_color(outline_color, "#000000"),
        _ass_color(style.back_color, "#000000"),
        str(style.font_weight) if style.font_weight else ("-1" if style.bold else "0"),
        "-1" if style.italic else "0",
        "-1" if style.underline else "0",
        "0",
        _ass_number(style.scale_x),
        _ass_number(style.scale_y),
        _ass_number(style.spacing),
        "0",
        str(style.border_style),
        _ass_number(outline_width),
        _ass_number(style.shadow),
        str(style.alignment),
        str(style.margin_l),
        str(style.margin_r),
        str(style.margin_v),
        "1",
    )
    return "Style: " + ",".join(values)


def _cue_style_id(project: SubtitleProject, cue: StudioCue, known_styles: set[str]) -> str:
    if cue.style_id in known_styles:
        return cue.style_id
    speaker_styles = {speaker.id: speaker.style_id for speaker in project.speakers}
    speaker_style = speaker_styles.get(cue.speaker_id, "default")
    return speaker_style if speaker_style in known_styles else "default"


def _style_position_override(style: SubtitleStyle, effect_override: str) -> str:
    if style.position_x is None or style.position_y is None:
        return ""
    if r"\pos" in effect_override or r"\move" in effect_override:
        return ""
    return rf"\pos({_ass_number(style.position_x)},{_ass_number(style.position_y)})"


def _cue_transform_override(cue: Any, effect_override: str, resolved_style=None) -> str:
    raw = getattr(cue, "transform", {})
    transform = thaw_json(raw)
    if not isinstance(transform, Mapping):
        return ""
    tags: list[str] = []
    x, y = transform.get("position_x"), transform.get("position_y")
    if x is not None and y is not None and r"\pos" not in effect_override and r"\move" not in effect_override:
        x, y = (resolved_style.position_x, resolved_style.position_y) if resolved_style else (x, y)
        tags.append(rf"\pos({_ass_number(x)},{_ass_number(y)})")
    if transform.get("scale_x") is not None and not transform.get('_canvas_transform'):
        tags.append(rf"\fscx{_ass_number(float(transform['scale_x']))}")
    if transform.get("scale_y") is not None and not transform.get('_canvas_transform'):
        tags.append(rf"\fscy{_ass_number(float(transform['scale_y']))}")
    if transform.get("rotation") is not None:
        sign = -1 if transform.get('_canvas_transform') else 1
        tags.append(rf"\frz{_ass_number(sign*float(transform['rotation']))}")
    if transform.get("font_size") is not None:
        size = resolved_style.font_size if resolved_style else float(transform['font_size'])
        tags.append(rf"\fs{_ass_number(size)}")
    return "".join(tags)


def _base_motion_tags(value, cue, style):
    """ASS motion uses relative 100% scales; compose with the authored base."""
    transform=thaw_json(cue.transform) or {}
    if not transform.get('_canvas_transform'):
        return value
    import re
    def compose(block):
        text=block.group(0)
        for axis,scale in (('x',style.scale_x),('y',style.scale_y)):
            text=re.sub(r'\\fsc'+axis+r'(-?\d+(?:\.\d+)?)',
                lambda m:r'\fsc'+axis+_ass_number(float(m[1])*scale/100),text)
        text=re.sub(r'\\frz(-?\d+(?:\.\d+)?)',
            lambda m:r'\frz'+_ass_number(float(m[1])-float(transform.get('rotation',0))),text)
        return text
    # Values passed here are either tag-only strings or ASS text with braces.
    return re.sub(r'\{[^}]*\}',compose,value) if '{' in value else compose(re.match(r'[\s\S]*',value))


def _style_anchor_position(
    style: SubtitleStyle, play_res_x: int, play_res_y: int
) -> tuple[float, float]:
    horizontal = (style.margin_l, play_res_x // 2, play_res_x - style.margin_r)
    vertical = (play_res_y - style.margin_v, play_res_y // 2, style.margin_v)
    return (style.position_x if style.position_x is not None else horizontal[(style.alignment-1) % 3],
            style.position_y if style.position_y is not None else vertical[(style.alignment-1) // 3])


def _dialogue_line(
    *, start_ms: int, end_ms: int, style_id: str, speaker: str, text: str, frame_rate=None, layer: int = 0
) -> str:
    from ..timeline.caption_frame_time import ass_frame_ms
    display_start=ass_frame_ms(start_ms,frame_rate)
    display_end=ass_frame_ms(end_ms,frame_rate)
    if start_ms%10 or end_ms%10:
        # ASS event headers only carry centiseconds. Its fade envelope carries
        # milliseconds: keep the exact half-open interval inside a containing
        # event, including a real one-millisecond gap at a video frame.
        display_start=int(start_ms)//10*10
        display_end=(int(end_ms)+9)//10*10
        offset=int(start_ms)-display_start
        stop=int(end_ms)-display_start
        fades=re.findall(r'\\fad\((\d+),(\d+)\)',text)
        if not re.search(r'\\fade\(',text):
            fade_in,fade_out=map(int,fades[-1]) if fades else (0,0)
            text=re.sub(r'\\fad\(\d+,\d+\)','',text)
            text=('{'+rf'\fade(255,0,255,{offset},{min(stop,offset+fade_in)},'
                  +f'{max(offset,stop-fade_out)},{stop})'+'}'+text)
    return "Dialogue: {layer},{start},{end},{style},{speaker},0,0,0,,{text}".format(
        layer=int(layer),
        start=_ass_time(display_start),
        end=_ass_time(display_end),
        style=_ass_style_name(style_id),
        speaker=speaker,
        text=text,
    )


def onscreen_plate_text(cue, play_res_x: int, play_res_y: int) -> str:
    """The plate under an on-screen-text (花字) cue: a rectangle over the original words' box.

    Empty without a plate colour. An ASS drawing (``\\p1``) event; the cue's own events follow it
    and are drawn on top. Its place and size: ``caption_style.onscreen_plate``. A drawing takes the
    scale of its style, so the scale of the caption is reset.
    """
    from ..caption_style.onscreen_plate import plate_of
    plate = plate_of(cue, play_res_x, play_res_y)
    if plate is None:
        return ''
    left, top, width, height, colour = plate
    colour = _ass_color(colour, '#000000')[-6:]
    return (rf'{{\an7\pos({_ass_number(left)},{_ass_number(top)})\fscx100\fscy100\bord0\shad0\blur0.8\1c&H{colour}&\1a&H00&\p1}}'
            f'm 0 0 l {_ass_number(width)} 0 {_ass_number(width)} {_ass_number(height)} 0 {_ass_number(height)}{{\\p0}}')


def for_rgb_picture(ass: str) -> str:
    """Retain full-range RGB colors when using libass over still images."""
    return ass.replace(VIDEO_COLOURS, "YCbCr Matrix: None", 1)


def compile_ass(project: SubtitleProject, *, frame_rate=None, cues: Sequence[Any] | None = None, validated: bool = False,
                display_cues=None, stream=False, checked_layout=None):
    if not validated:
        project.validate()
    play_res_x = max(1, int(project.render_settings.get("play_res_x", 1920)))
    play_res_y = max(1, int(project.render_settings.get("play_res_y", 1080)))
    from ..caption_style.bilingual_layout import project_display_cues
    from ..timeline.caption_frame_time import project_frame_rate
    if frame_rate is None:frame_rate=project_frame_rate(project)
    from ..caption_style.word_animation import build_word_animation, needs_word_plan
    shown = display_cues if display_cues is not None else project_display_cues(project, cues if cues is not None else project.cues)
    word_plans = {c.id: build_word_animation(project, c) for c in shown
                  if needs_word_plan(project.effects.get(c.effect_id, {}))}
    word_plans.update(getattr(project, '_word_animation_plans', {}))
    from ..caption_style.collision_layout import project_layout_schedule, visible_subtitle_cues
    display = visible_subtitle_cues(project, shown)
    # 2026-12-09: K-axis captions as \k / \kf / \ko tags (subtitle export only).
    karaoke_tag = getattr(project, '_export_karaoke_tag', '') or ''
    # Use the entire displayed project as obstacles even for a native-only
    # subset in a mixed native/advanced export.
    schedule = getattr(project, '_subtitle_layout_schedule', None)
    if schedule is None:
        # A whole canonical input has exactly the same obstacles. A projected
        # subset must still use all original obstacles to preserve collisions.
        same_input = cues is None or (len(cues) == len(project.cues)
                                      and all(a is b for a, b in zip(cues, project.cues)))
        obstacles = shown if same_input else project_display_cues(project)
        schedule = project_layout_schedule(project, obstacles)
    from ..caption_style.caption_parents import Carriers
    return _compile_ass_records(stream=stream, caption_metrics=getattr(project, '_export_caption_metrics', None),
        checked_layout=checked_layout,
        carriers=Carriers(project).among(display),
        # Original / translation / bilingual: the same layout the live preview draws.
        cues=display,
        frame_rate=frame_rate,
        styles=project.styles,
        speakers=project.speakers,
        effects=project.effects,
        style_recipes=project.style_recipes,
        play_res_x=play_res_x,
        play_res_y=play_res_y,
        translations=None,
        stacking_enabled=project.studio_state.get('auto_subtitle_stacking',True),
        word_animations=word_plans,
        stack_offsets=schedule,
        karaoke_tag=karaoke_tag,
    )


def compile_ass_revision(revision: "SubtitleRenderRevision", *, preview_events=None) -> str:
    """Compile one immutable worker DTO without touching a live project."""

    from ..projects.studio_revisions import thaw_json

    if not revision.cues:
        if preview_events is not None:
            preview_events.clear()
        # Independent captions use the project-time overlay. There are no
        # source-clock events or collisions; the exact normal ASS header remains.
        return _compile_ass_records(cues=(),styles=revision.styles,speakers=revision.speakers,
            effects={},style_recipes={},play_res_x=revision.play_res_x,play_res_y=revision.play_res_y,
            translations=None,frame_rate=getattr(revision,'frame_rate',None))
    effects = thaw_json(revision.effects)
    recipes = thaw_json(revision.style_recipes)
    state = thaw_json(revision.studio_state) if getattr(revision, "studio_state", "") else {}
    metadata = thaw_json(revision.generation_metadata) if getattr(revision, "generation_metadata", "") else {}
    from ..caption_style.bilingual_layout import display_cues, settings_from_state, translations_of
    from ..subtitle_rules.punctuation_style import StyledTranslations, style_cues_for_state, styling_active, protected_terms_of
    settings = settings_from_state(state)
    from dataclasses import replace
    # Visibility reads the transform as a mapping. Keep the revision immutable.
    cues = [replace(cue, transform=thaw_json(cue.transform)) if not isinstance(cue.transform, Mapping)
            else cue for cue in revision.cues]
    if styling_active(state):
        # Same punctuation style and math formulas as export and burn-in (the manuscript is untouched).
        from ..subtitle_rules.language_rules import normalize_language
        language = metadata.get("language") if isinstance(metadata, Mapping) else ""
        language = normalize_language(language.get("code") if isinstance(language, Mapping) else language)
        cues = style_cues_for_state(state, cues, language=language or "", metadata=metadata)
    if getattr(revision, 'glossary_ids', ()):
        from types import SimpleNamespace
        from ..projects.studio_project import StudioCue
        from ..glossary.visual_emphasis import visual_cues, snapshot_active
        cues = [StudioCue(**cue.to_dict()) if hasattr(cue,'to_dict') else cue for cue in cues]
        cues = visual_cues(cues, snapshot_active(SimpleNamespace(glossary_ids=revision.glossary_ids, generation_metadata=metadata)))
    from ..caption_style.speaker_names import enabled
    if (settings.group_transform or (settings.mode != "original" and translations_of(metadata)) or enabled(state)
            or any((effects.get(c.effect_id) or {}).get('loop',{}).get('type')=='loop_breathe' for c in cues)
            or any('language_layers' in (thaw_json(c.transform) or {}) for c in cues)):
        from ..projects.studio_project import StudioCue
        from types import SimpleNamespace
        cues = display_cues([StudioCue(**cue.to_dict()) if hasattr(cue, "to_dict") else cue for cue in cues],
                            translations=StyledTranslations(state, translations_of(metadata), metadata=metadata,
                                protected_terms=protected_terms_of(SimpleNamespace(generation_metadata=metadata))),
                            settings=settings, styles=revision.styles, speakers=revision.speakers,
                            show_speaker_names=enabled(state),
                            style_recipes=recipes if isinstance(recipes, Mapping) else {},effects=effects,
                            play_res_x=revision.play_res_x, play_res_y=revision.play_res_y)
    from .caption_playback_cache import materialize_caption_project
    from ..caption_style.collision_layout import project_layout_schedule, visible_subtitle_cues
    visibility_project = materialize_caption_project(revision)
    schedule = project_layout_schedule(visibility_project)
    cues = visible_subtitle_cues(visibility_project, cues)
    return _compile_ass_records(
        preview_events=preview_events,
        cues=cues,
        frame_rate=getattr(revision,'frame_rate',None),
        styles=revision.styles,
        speakers=revision.speakers,
        effects=effects if isinstance(effects, Mapping) else {},
        style_recipes=recipes if isinstance(recipes, Mapping) else {},
        play_res_x=revision.play_res_x,
        play_res_y=revision.play_res_y,
        translations=None,
        stacking_enabled=state.get('auto_subtitle_stacking',True),
        word_animations=thaw_json(getattr(revision, 'word_animations', None)) or {},
        stack_offsets=schedule,
    )


def _compile_ass_records(*, stream=False, stack_offsets=None, preview_events=None, **options):
    from .ass_collision_layout import apply_layout_events
    lines = _ass_lines(**options) if preview_events is None else preview_events.lines(**options)
    carriers = options.get('carriers') or {}
    keyed = {cue.id: (cue, transform, carriers.get(cue.id)) for cue in options['cues']
             if (transform := thaw_json(cue.transform) or {}) and
             (transform.get('caption_keys') or transform.get('caption_opacity', 1.) != 1.) or cue.id in carriers}
    if keyed:
        from .ass_caption_keys import apply_caption_keys
        lines = apply_caption_keys(lines, keyed, options.get('frame_rate'))
    events = apply_layout_events(lines, stack_offsets or {},
                                 options["play_res_x"], options["play_res_y"])
    chunks = (line + "\n" for line in events)
    return chunks if stream else "".join(chunks)


def _ass_lines(
    *,
    cues: Sequence[Any],
    styles: Sequence[Any],
    speakers: Sequence[Any],
    effects: Mapping[str, Any],
    style_recipes: Mapping[str, Any],
    play_res_x: int,
    play_res_y: int,
    translations: Mapping[str, str] | None = None,
    frame_rate=None,
    stacking_enabled=True,
    word_animations=None,
    caption_metrics=None,
    checked_layout=None,
    carriers=None,
    karaoke_tag="",
):
    styles = sorted(styles, key=lambda item: (item.id != "default", item.id))
    # The resolver looks up presets, derived styles and speaker defaults by
    # ID. Sorting the ASS header cannot change a unique ID's resolution.
    if checked_layout and (caption_metrics or word_animations or len({s.id for s in styles}) != len(styles)):
        checked_layout = None
    from ..caption_style.caption_font_faces import effective_text_marks
    from .marked_glyphs import karaoke_looks, marked_ass_text
    from ..caption_style.word_animation import (build_word_animation, compile_word_ass, leaves_no_karaoke,
                                                needs_word_plan, word_part)
    from ..caption_style.glyph_sheet import caption_sheet
    from ..caption_style.bilingual_layout import is_companion
    from types import SimpleNamespace
    from ..caption_style.onscreen_plate import PLATE_ONLY, has_plate, under_original
    plated = {cue.id for cue in cues if has_plate(cue)}
    plan_effects = {key for key, effect in effects.items() if needs_word_plan(effect)}
    lines = [
        "[Script Info]",
        "; Generated by 2ByteASR Subtitle Studio",
        f"ScriptType: {ASS_FORMAT_VERSION}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        VIDEO_COLOURS,
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "",
        f"[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
    ]
    from ..caption_style.resolved_caption_style import resolve_caption_style
    event_header = ["", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]
    lines.extend(_style_line(style) for style in styles)
    ordered = sorted(cues, key=lambda c: (c.start_ms, c.end_ms, c.id))
    if caption_metrics and not word_animations and all(id(c) in caption_metrics.ass_events for c in cues):
        yield from lines
        chosen = {}
        for cue in cues:
            style = caption_metrics.ass_styles[id(cue)]
            if isinstance(style, tuple):
                chosen[style[0]] = style[1]
            else:
                chosen[style.id] = style
        yield from (style if isinstance(style, str) else _style_line(style) for style in chosen.values())
        yield from event_header
        for cue in ordered:
            yield from caption_metrics.ass_events[id(cue)][1]
        return
    resolved_captions = {}
    for cue in cues:
        if checked_layout and id(cue) in checked_layout:
            resolved_captions[cue.id] = checked_layout[id(cue)]
            continue
        resolve = caption_metrics.resolve if caption_metrics and not (word_animations or {}).get(cue.id) else resolve_caption_style
        resolved_captions[cue.id] = resolve(styles, speakers, cue, style_recipes, play_res_x, play_res_y)
    # Positions are persisted during generation or an explicit layout edit.
    # libass receives explicit per-event positions and performs no second
    # application-level overlap allocation.
    cue_styles = {}
    for cue in cues:
        caption = resolved_captions[cue.id]
        from .ass_font_units import ass_font_style
        authored_style = caption.style
        transform = thaw_json(cue.transform) or {}
        if transform.get('_canvas_transform') and ('anchor_x' in transform or 'anchor_y' in transform):
            from math import cos, sin, radians
            from copy import copy
            authored_style = copy(authored_style)
            from ..caption_style.visual_snapshot import _anchor
            x,y,ax,ay = _anchor(authored_style,play_res_x,play_res_y)
            ink = caption.layout['inkBoundsPx']
            width,height = ink[2]-ink[0],ink[3]-ink[1]
            dx=(ax-float(transform.get('anchor_x',ax)))*width*authored_style.scale_x/100
            dy=(ay-float(transform.get('anchor_y',ay)))*height*authored_style.scale_y/100
            angle=radians(float(transform.get('rotation',0)))
            authored_style.position_x=x+cos(angle)*dx-sin(angle)*dy
            authored_style.position_y=y+sin(angle)*dx+cos(angle)*dy
        rotation = float(transform.get('rotation', 0)) * (1 if transform.get('_canvas_transform') else -1)
        effective = ass_font_style(authored_style, play_res_x, play_res_y, layout=caption.layout, rotation=rotation)
        if 'imported_ass_placement' in transform:
            from ..studio.subtitle_import_ass import anchor_fields, unedited_ass_placement
            placement = unedited_ass_placement(transform, cue.effect_id)
            if placement is not None:
                anchor = anchor_fields(placement, play_res_x, play_res_y)
                effective.position_x, effective.position_y = anchor['position_x'], anchor['position_y']
        effective.id = f"resolved-{caption.style_hash[:20]}"
        cue_styles[cue.id] = effective
    lines.extend(_style_line(style) for style in {style.id:style for style in cue_styles.values()}.values())
    lines.extend(event_header)
    previous_cue = None
    for cue in ordered:
        if caption_metrics and previous_cue is not None:
            caption_metrics.ass_events[id(previous_cue)] = previous_cue, tuple(lines)
        previous_cue = cue
        if caption_metrics:
            caption_metrics.ass_styles[id(cue)] = cue_styles[cue.id]
        yield from lines
        lines = [f'; CollisionCue={cue.id}']
        # Each cue has its own resolved ASS style below.
        speaker = _ass_name(cue.speaker_id, "S00")
        caption = resolved_captions[cue.id]
        geometry = thaw_json(cue.transform) or {}
        if geometry.get('caption_keys') or geometry.get('caption_opacity', 1.) != 1. or cue.id in (carriers or ()):
            pivot = _style_anchor_position(caption.style, play_res_x, play_res_y)
            lines.append(f'; CaptionPivot={pivot[0]},{pivot[1]}')
        marks = effective_text_marks(cue, caption)
        effect = effects.get(cue.effect_id, effects.get("none", {}))
        karaoke_text = None
        if karaoke_tag and not leaves_no_karaoke(effects, cue):
            from ..subtitle_rules.karaoke_timing import karaoke_ass_text, status, timing_of
            if status(cue) == 'ok':
                name = getattr(cue, '_speaker_name_prefix', '')
                # Sung part: highlight colour; not yet sung: the caption's own colour, or the marked word's.
                karaoke_text = karaoke_ass_text(
                    timing_of(cue), karaoke_tag, caption.text, name,
                    opening=('{' + r'\1c' + _ass_color(KARAOKE_SUNG_COLOR, '#FFD166') + r'\2c'
                             + _ass_color(cue_styles[cue.id].primary_color, '#FFFFFF') + '}'),
                    looks=karaoke_looks(caption.text, marks, cue_styles[cue.id], len(name)) if marks else None)
        def escaped_text():
            if karaoke_text is not None:
                return karaoke_text
            return marked_ass_text(caption.text, marks, cue_styles[cue.id]) if marks else escape_ass_text(caption.text)
        text = escaped_text()
        style_id = cue_styles[cue.id].id
        cue_duration = cue.end_ms - cue.start_ms
        plan = (word_animations or {}).get(cue.id, {})
        if not plan and cue.effect_id in plan_effects and (is_companion(cue.id) or (thaw_json(cue.transform) or {}).get('_language_materialized')=='translation'):
            # Immutable revisions contain source acoustic plans. Rich whole-
            # line motion must also be expanded for each derived translation.
            plan=build_word_animation(SimpleNamespace(effects=effects),cue,effect=effect)
        if plan and getattr(cue, '_speaker_name_prefix', ''):
            from ..caption_style.word_animation import remap_word_animation
            plan = remap_word_animation(dict(plan, static_prefix=cue._speaker_name_prefix), caption.text)
        # First of the cue's rows, for every kind of motion: rows on one layer are
        # painted in file order, and the letter events below use layer 0 and up.
        plate = '' if under_original(cue.id, plated) else onscreen_plate_text(cue, play_res_x, play_res_y)
        if plate:
            if lines[-1].startswith('; CaptionPivot='):
                lines.append('; CaptionPlate')      # for apply_caption_keys, as the pivot is
            lines.append(_dialogue_line(start_ms=cue.start_ms, end_ms=cue.end_ms, style_id=style_id, speaker=speaker,
                                        text=plate, frame_rate=frame_rate))
        if cue.id in plated and cue.transform['onscreen_text'].get(PLATE_ONLY):
            continue        # another renderer draws the words
        if plan.get('units'):
            from .letter_motion_ass import compile_letter_events
            lines.extend(compile_letter_events(cue,caption,cue_styles[cue.id],plan,play_res_x,play_res_y,speaker,frame_rate,effect))
            continue
        def animated_text(offset=0):
            if word_part(effect):
                return compile_word_ass(plan, caption.text, cue_styles[cue.id].primary_color, offset_ms=offset, marks=marks, style=cue_styles[cue.id],
                                        sheet=caption_sheet(caption, marks) if plan else None)
            return _base_motion_tags(compile_effect_text(escaped_text(), effect, cue_duration_ms=cue_duration),cue,cue_styles[cue.id])
        text = animated_text()
        resolved_style = cue_styles[cue.id]
        lines.append(f"; CaptionStyle cue={cue.id} hash={caption.style_hash} lines={caption.line_count} width={caption.measured_width:g}")
        # Static appearance belongs to the resolved style; legacy recipe tags
        # may animate placement/opacity but cannot repaint fill/stroke/shadow.
        ass_override = rf"\q2\b{resolved_style.font_weight}\fs{_ass_number(resolved_style.font_size)}"
        target_position = _style_anchor_position(resolved_style, play_res_x, play_res_y)
        # Every event starts its karaoke tags again, so a line that has them moves in one event (below).
        motion_segments = compile_position_motion_segments(
            effect,
            cue_duration_ms=cue_duration,
            target_position=target_position,
        ) if karaoke_text is None else []
        # ASS's scalar Shadow field cannot express the authored color or
        # independent horizontal/vertical offsets. Event tags can.
        from ..caption_style.style_resolution import recipe_for_cue
        payload = recipe_for_cue(style_recipes, cue) or {}
        shadow = payload.get("outline", {}).get("shadow", payload.get("effects", {}).get("shadow"))
        if shadow is not None:
            from ..caption_style.style_recipe import normalize_shadow_contract
            shape = normalize_shadow_contract(shadow)
            if shape["enabled"] and not (shape["blur"] or shape["spread"]) and shape["opacity"] == 1:
                color = _ass_color(shape["color"], "#000000")[-6:]
                ass_override += rf"\xshad{_ass_number(shape['offset_x'])}\yshad{_ass_number(shape['offset_y'])}\4c&H{color}&\4a&H00&"
        if motion_segments:
            for relative_start, relative_end, segment_override in motion_segments:
                segment_override=_base_motion_tags(segment_override,cue,resolved_style)
                segment_override=_cue_transform_override(cue,segment_override,resolved_style)+segment_override
                segment_text = "{" + ass_override + segment_override + "}" + animated_text(relative_start)
                lines.append(
                    _dialogue_line(
                        start_ms=cue.start_ms + relative_start,
                        end_ms=cue.start_ms + relative_end,
                        style_id=style_id,
                        speaker=speaker,
                        text=segment_text,
                        frame_rate=frame_rate,
                    )
                )
            settled_at = motion_segments[-1][1]
            if settled_at < cue_duration:
                normalized = validate_effect(effect)
                settled_effect = {
                    "entry": {"type": "none"},
                    "exit": normalized["exit"],
                }
                if "word_highlight" in normalized:
                    settled_effect["word_highlight"] = normalized["word_highlight"]
                settled_override = compile_effect_override(
                    settled_effect,
                    cue_duration_ms=cue_duration - settled_at,
                    play_res_x=play_res_x,
                    play_res_y=play_res_y,
                    target_position=target_position,
                )
                settled_override = ass_override + _base_motion_tags(settled_override,cue,resolved_style)
                settled_override = _cue_transform_override(cue, settled_override, resolved_style) + settled_override
                settled_override = _style_position_override(resolved_style, settled_override) + settled_override
                settled_text = ("{" + settled_override + "}" + animated_text(settled_at)) if settled_override else animated_text(settled_at)
                lines.append(
                    _dialogue_line(
                        start_ms=cue.start_ms + settled_at,
                        end_ms=cue.end_ms,
                        style_id=style_id,
                        speaker=speaker,
                        text=settled_text,
                        frame_rate=frame_rate,
                    )
                )
            continue
        override = compile_effect_override(
            effect,
            cue_duration_ms=cue_duration,
            play_res_x=play_res_x,
            play_res_y=play_res_y,
            target_position=target_position,
        )
        override = ass_override + _base_motion_tags(override,cue,resolved_style)
        override = _cue_transform_override(cue, override, resolved_style) + override
        override = _style_position_override(resolved_style, override) + override
        if override:
            text = "{" + override + "}" + text
        lines.append(
            _dialogue_line(
                start_ms=cue.start_ms,
                end_ms=cue.end_ms,
                style_id=style_id,
                speaker=speaker,
                text=text,
                frame_rate=frame_rate,
            )
        )
        if translations:
            translation = str(translations.get(cue.id, "") or "").strip()
            if translation:
                # 双语第二行：主文本上方、约 0.66 缩放、轻微降透明度，
                # 与主行同起止时间（跟随 bilingual_mode 开关）。
                sub_size = max(8.0, float(resolved_style.font_size) * 0.66)
                offset = float(resolved_style.font_size) * 1.06
                pos_x, pos_y = target_position
                sub_override = (
                    f"\\fs{sub_size:g}"
                    f"\\pos({pos_x:g},{max(4.0, pos_y - offset):g})"
                    "\\alpha&H48&"
                )
                lines.append(
                    _dialogue_line(
                        start_ms=cue.start_ms,
                        end_ms=cue.end_ms,
                        style_id=style_id,
                        speaker=speaker,
                        text="{" + sub_override + "}" + escape_ass_text(translation),
                        frame_rate=frame_rate,
                    )
                )
    if caption_metrics and previous_cue is not None:
        caption_metrics.ass_events[id(previous_cue)] = previous_cue, tuple(lines)
    yield from lines


def txt_body(cue, *, labeled=False):
    # A visible caption may already carry a decorative on-screen name.
    text = getattr(cue, '_speaker_name_body', cue.text) if labeled else cue.text
    return text.replace("\r", " ").replace("\n", " ")


def compile_txt(project: SubtitleProject, *, cues=None, validated: bool = False,
                label_speakers: bool = False) -> str:
    if not validated:
        project.validate()
    ordered: Iterable[StudioCue] = sorted(
        cues if cues is not None else project.cues, key=lambda item: (item.start_ms, item.end_ms, item.id)
    )
    from ..projects.speaker_names import transcript_speaker_names
    labels = transcript_speaker_names(project) if label_speakers else {}
    return ''.join((labels[cue.speaker_id] + '：' if label_speakers else '') +
                   txt_body(cue, labeled=label_speakers) + '\n' for cue in ordered)
