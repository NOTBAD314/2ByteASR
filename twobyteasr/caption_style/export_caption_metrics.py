"""Text measurements for a single, detached subtitle export.

The shape of a plain line affects its wrap, ink anchor and ASS style hash
(line count), but never the authored recipe. Compile the recipe once per
style variant and keep the measured text separate from the template.
"""
from dataclasses import dataclass
import marshal

from .resolved_caption_style import (
    _caption_ink_bounds, _font_ascent, layout_caption, resolve_caption_style,
)
from .font_metadata import resolve_local_face
from .text_marks import layer_marks


@dataclass(slots=True)
class _Line:
    text: str
    measured_width: float
    widths: tuple
    line_height: float
    face: object
    style: object
    recipe_json: str
    style_hash: str

    @property
    def line_count(self):
        return len(self.widths)

    @property
    def layout(self):
        style = self.style
        ascent = _font_ascent(self.face.file, self.face.index, style.font_size)
        box = _caption_ink_bounds(self.text, self.face.file, self.face.index, style.font_size,
                                  style.spacing, self.line_height, ascent, self.widths,
                                  ((style.alignment - 1) % 3) / 2)
        return dict(inkBoundsPx=box, lineBoxWidthPx=max(self.widths, default=0.),
                    lineBoxHeightPx=self.line_height * self.line_count)


class ExportCaptionMetrics:
    """Owned by one export with fixed styles, speakers, recipes and canvas."""

    def __init__(self):
        self.templates = {}
        self.lines = {}
        self.ass_events = {}
        self.ass_styles = {}
        self.worker_template_count = self.worker_count = 0

    def resolve(self, styles, speakers, cue, recipes, x, y):
        # Marked spans may change width, ascent or wrapping within a line.
        if layer_marks(cue):
            return resolve_caption_style(styles, speakers, cue, recipes, x, y)
        key = (cue.base_preset_id, cue.style_id, cue.speaker_id,
               marshal.dumps((cue.appearance_override, cue.transform), 2), x, y)
        variant = self.templates.get(key)
        if variant is None:
            first = resolve_caption_style(styles, speakers, cue, recipes, x, y)
            from .style_resolution import resolve_cue_visual_from_records
            authored = resolve_cue_visual_from_records(styles, speakers, cue).style
            font_args = (authored.font_family, authored.bold, authored.font_size, authored.spacing,
                         first.max_width, authored.scale_x / 100, authored.font_weight,
                         authored.font_style_name, authored.font_file, authored.font_face_index)
            face, _ = resolve_local_face(authored.font_family, authored.font_weight,
                                         authored.font_style_name, authored.bold, authored.font_file,
                                         authored.font_face_index)
            variant = font_args, face, {first.line_count: (first.style, first.recipe_json, first.style_hash)}
            self.templates[key] = variant
        text_key = key, cue.text
        hit = self.lines.get(text_key)
        if hit is not None:
            return hit
        args, face, templates = variant
        _, _, layout, line_height = layout_caption(cue.text, *args)
        count = len(layout.lines)
        if count not in templates:
            first = resolve_caption_style(styles, speakers, cue, recipes, x, y)
            templates[count] = first.style, first.recipe_json, first.style_hash
        style, recipe_json, style_hash = templates[count]
        widths = tuple(v / max(.01, style.scale_x / 100) for v in layout.widths)
        line = _Line(layout.text, round(max(layout.widths, default=0), 3), widths, line_height,
                     face, style, recipe_json, style_hash)
        self.lines[text_key] = line
        return line
