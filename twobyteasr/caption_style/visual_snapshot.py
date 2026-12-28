"""Authoritative, read-only visual state for one Studio cue.

The project remains the persistence boundary.  This module only resolves the
effective cue/style/recipe once so Native preview proxies, Remotion previews,
and final export cannot independently reinterpret the same subtitle.
"""

from __future__ import annotations

from twobyteasr.projects.document_read import read_fields

from twobyteasr.projects.document_read import find_cue, read_cues, lookup_for_runtime

import copy
import hashlib
import json
from dataclasses import asdict, dataclass, fields, is_dataclass
from typing import Any, Mapping

from ..projects.studio_project import SubtitleProject, SubtitleStyle, StudioCue
from .style_resolution import resolve_cue_visual
from .style_recipe import (
    MOTION_MODE_NONE,
    FillSpec,
    MotionRecipe,
    StyleRecipe,
    motion_mode,
    normalize_glow_contract,
    normalize_motion_contract,
    normalize_shadow_contract,
    normalize_stroke_alignment,
    recipe_payload_for_style,
)


@dataclass(frozen=True)
class VisualCueSnapshot:
    cue_id: str
    text: str
    start_ms: int
    end_ms: int
    font_family: str
    font_size: float
    font_weight: int
    italic: bool
    letter_spacing: float
    fill: object
    strokes: tuple[dict[str, Any], ...]
    shadow: dict[str, Any]
    glow: dict[str, Any]
    playres_x: int
    playres_y: int
    position_x: float
    position_y: float
    alignment: int
    anchor_x: float
    anchor_y: float
    scale_x: float
    scale_y: float
    rotation: float
    style_recipe: dict[str, Any]
    motion_recipe: dict[str, Any]
    speaker: str
    resolution: tuple[int, int]
    fps: float
    appearance_generation: int
    project_id: str = ""
    translation: str = ""
    resolved_caption: object = None
    word_animation: object = None
    text_marks: object = None
    # The same marks for a cue drawn by an AI web theme, already resolved to the
    # classes its runtime groups (caption_design.web_theme_marks). Kept apart from
    # text_marks, which the ordinary glyph renderers read; absent from every hash
    # when empty, so an unmarked caption keeps the identity it had.
    theme_marks: object = None
    speaker_label: str = ""
    collision_bounds: tuple[float, float, float, float] | None = None
    position_locked: bool = False
    continuity_track: str = ""
    caption_role: str = "original"
    continuity_break: bool = False

    caption_keys: dict | None = None
    caption_opacity: float = 1.
    # The plate of an on-screen-text caption (onscreen_plate.plate_of). It is no part of the caption's own
    # raster: the scene painter lays it under that raster. Absent from the hash when there is none.
    onscreen_plate: tuple | None = None

    def to_dict(self) -> dict[str, Any]:
        # dataclasses.asdict already recursively copies every mutable field.
        return asdict(self)

    def stable_hash(self) -> str:
        # Hash reads without copying: serialization cannot mutate the snapshot.
        # Nested edits remain observable, unlike a cache keyed by object id.
        payload = {field.name: getattr(self, field.name) for field in fields(self)}
        # The generation is a commit-order token, not rendered content.  It is
        # compared independently by AdvancedPreviewIdentity so undo can return
        # to a byte-identical visual snapshot without accepting an older job.
        payload.pop("appearance_generation", None)
        if not self.caption_keys:
            payload.pop('caption_keys')
        if self.caption_opacity == 1.:
            payload.pop('caption_opacity')
        if not payload.get("theme_marks"):
            payload.pop("theme_marks", None)
        if not self.onscreen_plate:
            payload.pop('onscreen_plate')
        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"),
            default=lambda value: asdict(value) if is_dataclass(value) else str(value),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def glyph_hash(self) -> str:
        """Hash raster glyph inputs; transform, timing and motion stay separate."""
        effects = self.style_recipe.get("effects", {}) if isinstance(self.style_recipe, Mapping) else {}
        background = self.style_recipe.get("background", {}) if isinstance(self.style_recipe, Mapping) else {}
        payload = {
            "text": self.text,
            "caption_layout": getattr(self.resolved_caption, 'layout_json', '{}'),
            "text_marks": self.text_marks,
            "translation": getattr(self, "translation", ""),
            "font_family": self.font_family,
            "font_size": self.font_size,
            "font_weight": self.font_weight,
            "italic": self.italic,
            "letter_spacing": self.letter_spacing,
            "fill": self.fill,
            "strokes": self.strokes,
            "shadow": self.shadow,
            "glow": self.glow,
            "decorations": background.get("marks", []),
            "effects": effects,
            **({"theme_marks": self.theme_marks} if self.theme_marks else {}),
        }
        encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def pixel_hash(
        self,
        *,
        renderer_version: str = "visual-pixel-v1",
        resolution: tuple[int, int] | None = None,
        device_pixel_ratio: float = 1.0,
    ) -> str:
        """Hash every static input that can change the rendered pixels."""
        recipe = self.style_recipe if isinstance(self.style_recipe, Mapping) else {}
        colors = recipe.get("colors", {}) if isinstance(recipe.get("colors", {}), Mapping) else {}
        payload = {
            "renderer": str(renderer_version),
            "text": self.text,
            "caption_layout": getattr(self.resolved_caption, 'layout_json', '{}'),
            "text_marks": self.text_marks,
            **({"theme_marks": self.theme_marks} if self.theme_marks else {}),
            "font": {
                "family": self.font_family,
                "size": self.font_size,
                "weight": self.font_weight,
                "italic": self.italic,
                "letter_spacing": self.letter_spacing,
            },
            "fill": self.fill,
            "strokes": self.strokes,
            "shadow": self.shadow,
            "glow": self.glow,
            # These are the recipe sections the fidelity normalizer consumes
            # beyond the canonical fields above. Exclude names, ASS metadata,
            # and motion so unrelated state cannot invalidate a static frame.
            "recipe_pixels": {
                "background": recipe.get("background", {}),
                "effects": recipe.get("effects", {}),
                "background_color": colors.get("background"),
            },
            "layout": {
                "playres": (self.playres_x, self.playres_y),
                "position": (self.position_x, self.position_y),
                "alignment": self.alignment,
                "anchor": (self.anchor_x, self.anchor_y),
                "scale": (self.scale_x, self.scale_y),
                "rotation": self.rotation,
            },
            "resolution": tuple(resolution or self.resolution),
            "device_pixel_ratio": round(max(0.1, float(device_pixel_ratio)), 3),
        }
        encoded = json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def motion_hash(self) -> str:
        encoded = json.dumps(
            {"glyph": self.glyph_hash(), "motion": self.motion_recipe},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def geometry_signature(self) -> tuple[object, ...]:
        """Fields a fill-only edit is forbidden to mutate."""
        return (
            self.playres_x, self.playres_y, self.position_x, self.position_y,
            self.alignment, self.anchor_x, self.anchor_y, self.scale_x,
            self.scale_y, self.rotation, self.font_size,
        )


def _effective_style(project: SubtitleProject, cue: StudioCue) -> SubtitleStyle:
    return resolve_cue_visual(project, cue).style


def _materialize_recipe_appearance(
    recipe: StyleRecipe,
    style: SubtitleStyle,
    appearance_override: Mapping[str, Any],
) -> StyleRecipe:
    """Synchronize every renderer-facing appearance field from one resolve.

    Motion, panels, decorations and effects stay owned by the recipe. Glyph
    appearance is always rewritten from ``preset + explicit overrides`` so an
    old VisualGraph cannot restore a stale or empty stroke list.
    """

    recipe.typography.update({
        "fontFamily": style.font_family,
        "fontSize": style.font_size,
        "bold": style.bold,
        "fontWeight": style.font_weight, "fontStyleName": style.font_style_name,
        "latinFontFamily": style.latin_font_family,
        "italic": style.italic,
        "spacing": style.spacing,
        "scaleX": style.scale_x,
        "scaleY": style.scale_y,
    })
    recipe.layout.update({
        "alignment": style.alignment,
        "marginL": style.margin_l,
        "marginR": style.margin_r,
        "marginV": style.margin_v,
        "positionX": style.position_x,
        "positionY": style.position_y,
    })
    existing_fill = recipe.colors.get("fill")
    keep_gradient = (
        isinstance(existing_fill, Mapping)
        and str(existing_fill.get("type") or "solid").casefold() != "solid"
    )
    if not keep_gradient:
        recipe.colors["fill"] = style.primary_color
    recipe.colors["outline"] = style.outline_color
    recipe.colors["background"] = style.back_color

    strokes = copy.deepcopy(style.stroke_layers())
    recipe.outline["color"] = style.outline_color
    recipe.outline["width"] = style.outline_width
    recipe.outline["layers"] = strokes
    existing_shadow = recipe.outline.get("shadow")
    if "shadow" in appearance_override or not (
        isinstance(existing_shadow, Mapping) and existing_shadow
    ):
        canonical_shadow = normalize_shadow_contract(style.shadow)
    else:
        # Advanced recipes can express blur/spread/offset independently while
        # SubtitleStyle retains only its native scalar fallback. Preserve that
        # one rich recipe contract until the user explicitly edits Shadow.
        canonical_shadow = normalize_shadow_contract(existing_shadow)
    recipe.outline["shadow"] = canonical_shadow
    recipe.background.update({
        "enabled": style.border_style == 3,
        "color": style.back_color,
    })

    if isinstance(recipe.visual_graph, Mapping) and recipe.visual_graph:
        graph = copy.deepcopy(dict(recipe.visual_graph))
        text_layer = graph.get("textLayer")
        if isinstance(text_layer, dict):
            font = text_layer.setdefault("font", {})
            if isinstance(font, dict):
                font.update({
                    "family": style.font_family,
                    "size": style.font_size,
                    "weight": style.font_weight or (700 if style.bold else 400),
                    "italic": style.italic,
                })
            text_layer["strokes"] = copy.deepcopy(strokes)
            text_layer["shadow"] = copy.deepcopy(canonical_shadow)
            text_layer["letterSpacing"] = style.spacing
            text_layer["alignment"] = style.alignment
            graph_fill = text_layer.get("fill")
            graph_has_gradient = (
                isinstance(graph_fill, Mapping)
                and str(graph_fill.get("type") or "solid").casefold() != "solid"
            )
            if not graph_has_gradient:
                text_layer["fill"] = {
                    "type": "solid",
                    "color": style.primary_color,
                }
        if "border_style" in appearance_override or "back_color" in appearance_override:
            # The panel is drawn from the graph. A background the user set in
            # the Inspector wins over a panel saved before that edit.
            from ..caption_design.visual_design_graph import apply_background_to_graph

            graph = apply_background_to_graph(
                graph, enabled=style.border_style == 3, color=style.back_color,
            )
        recipe.visual_graph = graph
    from .effect_paints import apply_effect_paints
    return apply_effect_paints(recipe)


def _anchor(style: SubtitleStyle, playres_x: int, playres_y: int) -> tuple[float, float, float, float]:
    column = (int(style.alignment) - 1) % 3
    row = (int(style.alignment) - 1) // 3
    horizontal = (style.margin_l, playres_x / 2, playres_x - style.margin_r)
    vertical = (playres_y - style.margin_v, playres_y / 2, style.margin_v)
    x = float(style.position_x if style.position_x is not None else horizontal[column])
    y = float(style.position_y if style.position_y is not None else vertical[row])
    return x, y, (0.0, 0.5, 1.0)[column], (1.0, 0.5, 0.0)[row]


def _cue_translation(project: SubtitleProject, cue_id: str) -> str:
    """Second-language text for the cue (bilingual video layer)."""
    metadata = read_fields(project, 'generation_metadata')
    if not isinstance(metadata, Mapping):
        return ""
    translations = metadata.get("translations")
    if not isinstance(translations, Mapping):
        return ""
    from .bilingual_layout import is_companion, translation_for_cue
    if is_companion(cue_id):
        return ""
    return str(translation_for_cue(translations, cue_id) or "")


def _display_translation(project, cue):
    if '_theme_translation' in cue.appearance_override:
        return str(cue.appearance_override['_theme_translation'])
    from .bilingual_layout import settings_from_state
    if not cue.appearance_override.get('_translation_display') and settings_from_state(read_fields(project, 'studio_state')).mode == 'bilingual':
        return _cue_translation(project, cue.id)
    return ''


def _theme_marks(cue, caption):
    """The caption's own marks for an AI web theme, on the displayed text.

    Glossary auto-highlights stay out: an AI theme owns its visual rules, and
    those are a display setting of the term library, not something the user or
    AI 生动标记 put on this line.
    """
    from .text_marks import remap_caption_marks, layer_marks
    from ..caption_design.web_theme_marks import theme_marks
    own = [mark for mark in layer_marks(cue) or () if isinstance(mark, Mapping) and mark.get('source') != 'glossary']
    return theme_marks(caption.text, remap_caption_marks(cue.text, caption, own)) or None


def web_theme_text(snapshot) -> str:
    """What the theme runtime receives as the cue text: the text plus its marks."""
    from ..caption_design.web_theme_marks import marked_text
    return marked_text(snapshot.text, getattr(snapshot, 'theme_marks', None))


def build_visual_cue_snapshot(
    project: SubtitleProject,
    cue_id: str,
    *,
    width: int | None = None,
    height: int | None = None,
    fps: float = 30.0,
    resolved_cue: StudioCue | None = None,
) -> VisualCueSnapshot:
    runtime = getattr(project, '_studio_state_runtime', None)
    # Export/active-interval callers already own the exact projected row. Do
    # not scan the entire project again for each row in a frozen batch.
    if resolved_cue is not None and resolved_cue.id != cue_id:
        raise ValueError('Resolved cue identity does not match the snapshot request')
    cue = resolved_cue if resolved_cue is not None else (lookup_for_runtime(runtime).get(cue_id) if runtime is not None else None)
    if cue is None:
        # 2026-09-19 P0：剪辑视图的派生 id（"源id#段id"）解析回源 cue；
        # 视图重建间隙里已消失的陈旧 id 返回 None（预热器跳过即可）。
        from ..timeline.studio_edit_sequence import source_cue_id_of
        resolved_id = source_cue_id_of(str(cue_id))
        cue = find_cue(read_cues(project), cue_id)
        if cue is None:
            cue = find_cue(read_cues(project), resolved_id)
    if cue is None:
        return None
    if ((cue.transform.get('language_layers') and not cue.transform.get('_language_materialized'))
            or (read_fields(project, 'studio_state').get('caption_group_transform') and not cue.transform.get('_group_materialized'))):
        from .caption_layer_transform import displayed_layer
        cue = displayed_layer(project, cue, 'original') or cue
    from .bilingual_layout import motion_layout_cue
    cue=motion_layout_cue(cue,project.effects.get(cue.effect_id))
    # Web-theme previews and renders show the project's punctuation choice.
    from ..subtitle_rules.punctuation_style import style_cues
    cue = style_cues(project, [cue])[0]
    resolved = resolve_cue_visual(project, cue)
    style = resolved.style
    from .resolved_caption_style import resolve_caption_style
    caption = resolve_caption_style(project.styles, project.speakers, cue,
        project.style_recipes, int(project.render_settings.get("play_res_x", 1920)),
        int(project.render_settings.get("play_res_y", 1080)))
    style = caption.style
    style_ids = {item.id for item in project.styles}
    appearance_base_resolved = bool(
        str(cue.base_preset_id or "") in style_ids or str(cue.style_id or "") in style_ids
    )
    playres_x = max(1, int(project.render_settings.get("play_res_x", 1920)))
    playres_y = max(1, int(project.render_settings.get("play_res_y", 1080)))
    output_width = max(1, int(width or project.media.width or playres_x))
    output_height = max(1, int(height or project.media.height or playres_y))
    from .style_resolution import recipe_for_cue
    payload = recipe_for_cue(project.style_recipes, cue)
    if payload:
        recipe = StyleRecipe.from_dict(payload)
    else:
        recipe = StyleRecipe(
            name=style.name,
            typography={}, colors={"fill": style.primary_color},
            outline={"color": style.outline_color, "width": style.outline_width},
            motion={},
        )
    # Legacy AI projects may contain an explicit recipe/VisualGraph whose
    # historical style record was never persisted. Preserve that recipe as the
    # migration authority. Every current preset transaction persists its base
    # record and therefore takes the canonical synchronization path below.
    if appearance_base_resolved:
        recipe = _materialize_recipe_appearance(
            recipe,
            style,
            resolved.appearance_override,
        )
    recipe = caption.recipe
    raw_fill = FillSpec.from_value(
        recipe.colors.get("fill", style.primary_color)
    ).to_dict()
    layers = recipe.outline.get("layers")
    if isinstance(layers, list) and layers:
        strokes = tuple(
            {
                **copy.deepcopy(dict(item)),
                "alignment": normalize_stroke_alignment(
                    item.get("alignment", recipe.outline.get("alignment"))
                ),
            }
            for item in layers if isinstance(item, Mapping)
        )
    else:
        strokes = ({"color": recipe.outline.get("color", style.outline_color),
                    "width": recipe.outline.get("width", style.outline_width),
                    "alignment": normalize_stroke_alignment(
                        recipe.outline.get("alignment")
                    )},)
    effects = recipe.effects if isinstance(recipe.effects, Mapping) else {}
    recipe_shadow = recipe.outline.get("shadow", style.shadow)
    shadow = normalize_shadow_contract(recipe_shadow)
    glow = normalize_glow_contract(effects.get("glow", {}))
    from .style_recipe import MOTION_SOURCE_NONE, motion_source
    from .effect_dsl import validate_effect
    from .motion_application import native_motion_graph
    from .word_animation import WORD_MODES, build_word_animation, needs_word_plan
    from .glyph_sheet import caption_sheet
    from .caption_font_faces import effective_text_marks
    effect = validate_effect(project.effects.get(cue.effect_id, {}))
    text_marks = effective_text_marks(cue, caption) if not recipe.web_theme else []
    word_animation = build_word_animation(project, cue, caption.text, effect=effect,
        sheet=caption_sheet(caption, text_marks) if needs_word_plan(effect) else None)
    # Cue effects are the inspector's explicit motion choice. The raster
    # preview previously consumed only recipes, silently dropping this choice.
    override_motion = effect.get('motion_override') or (
        effect['entry']['type'] not in WORD_MODES | {'none', 'emphasis'}
        or effect['exit']['type'] != 'none' or effect.get('loop', {}).get('type', 'none') != 'none')
    if override_motion and not recipe.web_theme:
        from ..caption_design.visual_design_graph import graph_from_style_recipe
        graph = copy.deepcopy(recipe.visual_graph) if recipe.visual_graph else graph_from_style_recipe(recipe).to_dict()
        graph['motionGraph'] = native_motion_graph(effect, cue.end_ms-cue.start_ms)
        recipe.visual_graph = graph
        recipe.motion = {'mode': 'explicit' if graph['motionGraph']['tracks'] else 'none',
                         'origin': 'visual_graph' if graph['motionGraph']['tracks'] else 'none',
                         'graph': graph['motionGraph']}

    raw_motion = recipe.motion if isinstance(recipe.motion, Mapping) else {}
    motion = normalize_motion_contract(raw_motion)
    graph_payload = recipe.visual_graph if isinstance(recipe.visual_graph, Mapping) else {}
    source = motion_source(motion, visual_graph=graph_payload)
    graph_motion = (
        copy.deepcopy(motion.get("graph"))
        if isinstance(motion.get("graph"), Mapping)
        else copy.deepcopy(graph_payload.get("motionGraph"))
        if isinstance(graph_payload.get("motionGraph"), Mapping)
        else {}
    )
    if motion_mode(motion) == MOTION_MODE_NONE and source == MOTION_SOURCE_NONE:
        motion_recipe = {
            "mode": MOTION_MODE_NONE,
            "origin": MOTION_SOURCE_NONE,
            "entrance": {}, "hold": {}, "exit": {},
        }
    elif source == "visual_graph" or graph_motion:
        motion_recipe = {
            "mode": motion_mode(motion) if motion_mode(motion) != MOTION_MODE_NONE else "explicit",
            "origin": "visual_graph",
            "graph": graph_motion,
            "entrance": copy.deepcopy(motion.get("entrance", motion.get("entry", {})) or {}),
            "hold": copy.deepcopy(motion.get("hold", {}) or {}),
            "exit": copy.deepcopy(motion.get("exit", {}) or {}),
        }
    elif any(key in motion for key in ("entrance", "hold", "exit")):
        motion_recipe = MotionRecipe(
            entrance=copy.deepcopy(motion.get("entrance", {})),
            hold=copy.deepcopy(motion.get("hold", {})),
            exit=copy.deepcopy(motion.get("exit", {})),
        ).to_dict()
        motion_recipe["mode"] = motion_mode(motion)
        motion_recipe["origin"] = source
    else:
        motion_recipe = {
            "mode": motion_mode(motion),
            "origin": source,
            "entrance": copy.deepcopy(motion.get("entry", {})),
            "hold": copy.deepcopy(motion.get("hold", {})),
            "exit": copy.deepcopy(motion.get("exit", {})),
        }
    position_x, position_y, anchor_x, anchor_y = _anchor(style, playres_x, playres_y)
    anchor_x = float(cue.transform.get('anchor_x', anchor_x))
    anchor_y = float(cue.transform.get('anchor_y', anchor_y))
    recipe.layout['positionY'] = position_y
    if recipe.web_theme:
        from .web_placement import cue_placement
        recipe.layout['webPlacement'] = cue_placement(project, cue)
    typography = recipe.typography if isinstance(recipe.typography, Mapping) else {}
    from .speaker_labels import template_speaker
    from ..caption_design.theme_visual_bounds import measured_bounds
    from .onscreen_plate import plate_of
    theme_bounds = measured_bounds(project, cue, caption, playres_x, playres_y) if recipe.web_theme else None
    return VisualCueSnapshot(
        cue_id=cue.id, text=caption.text, start_ms=cue.start_ms, end_ms=cue.end_ms,
        font_family=style.font_family or str(typography.get("fontFamily") or "Microsoft YaHei UI"),
        font_size=float(style.font_size), font_weight=style.font_weight or (700 if style.bold else 400),
        italic=bool(style.italic), letter_spacing=float(style.spacing),
        fill=raw_fill, strokes=strokes,
        shadow=shadow,
        glow=glow,
        playres_x=playres_x, playres_y=playres_y,
        position_x=position_x, position_y=position_y, alignment=int(style.alignment),
        caption_keys=cue.transform.get('caption_keys'),
        caption_opacity=cue.transform.get('caption_opacity', 1.),
        onscreen_plate=plate_of(cue, playres_x, playres_y),
        anchor_x=anchor_x, anchor_y=anchor_y,
        scale_x=float(style.scale_x) / 100.0, scale_y=float(style.scale_y) / 100.0,
        rotation=float(cue.transform.get("rotation", recipe.layout.get("rotation", 0)) or 0),
        style_recipe=recipe.to_dict(), motion_recipe=motion_recipe,
        speaker_label=template_speaker(project, cue),
        speaker=cue.speaker_id, resolution=(output_width, output_height), fps=float(fps),
        appearance_generation=max(0, int(cue.appearance_generation)),
        project_id=str(project.project_id),
        translation=_display_translation(project, cue),
        resolved_caption=caption,
        word_animation=word_animation,
        text_marks=text_marks,
        theme_marks=_theme_marks(cue, caption) if recipe.web_theme else None,
        collision_bounds=tuple(theme_bounds) if theme_bounds is not None else None,
        position_locked=bool(cue.transform.get('position_locked', False)),
        continuity_track=str(cue.transform.get('track_id',cue.speaker_id)),
        caption_role=str(cue.transform.get('subtitle_role','original')),
        continuity_break=bool(getattr(cue,'continuity_break',False) or cue.transform.get('display_break') or cue.transform.get('protected_start')
            or cue.transform.get('protected_end') or read_fields(project, 'studio_state').get('caption_timeline',{}).get(
                'instances',{}).get(cue.id,{}).get('protected_end')),
    )
