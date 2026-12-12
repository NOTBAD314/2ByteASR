"""The kinds of content layer ``playback/content_layer`` can draw, one small object each (2026-12-11, M2).

A clip's ``effects['contentLayer']['kind']`` picks the object. It reads the clip's document, says what a
picture of it depends on and whether it moves, and turns one moment into the JSON text the Rust kernel
draws; ``content_layer`` does the rest the same way for every kind (caches, failures, the four picture
outputs). A kind offers::

    name            the document's ``kind``
    title           what messages call the layer, e.g. 形状图层
    engine          which renderer format draws it, part of every cache key and nest digest
    call, version   the kernel's function ``f(json, width, height, layout)`` and its version constant
    layer_of(effects) -> layer | None       the checked document, None when it does not check out
    digest(layer) -> str                    changes when the picture can (fonts and stroke files included)
    is_animated(layer) -> bool
    moment(layer, source_ms) -> float       optional: one time for all that show the same picture (held drawings)
    describe(layer, source_ms) -> str       one moment as JSON. Called on any thread; may first hand the
                                            kernel what the JSON names (fonts, strokes)
    stood_in() -> bool                      optional: what this thread described last is not final (a frame is
                                            still being read), so the picture must not be kept
    exact() -> context manager              optional: inside it ``describe`` waits or raises instead
"""
from __future__ import annotations


class ShapeKind:
    name = 'shape'
    title = '形状图层'
    call, version = 'render_shapes', 'SHAPES_VERSION'

    @property
    def engine(self):
        from ..timeline.content_shapes import ENGINE
        return ENGINE

    def layer_of(self, effects):
        from ..timeline import content_shapes
        return content_shapes.layer_of(effects)

    def digest(self, layer):
        from ..timeline import content_shapes
        return content_shapes.digest(layer)

    def is_animated(self, layer):
        from ..timeline import content_shapes
        return content_shapes.is_animated(layer)

    def describe(self, layer, source_ms):
        from ..timeline import content_shapes
        return content_shapes.frame_json(layer, source_ms)


class TextKind:
    """Text layers (``timeline/content_text``); the fonts go to the kernel through ``text_fonts``."""
    name = 'text'
    title = '文字图层'
    call, version = 'render_text', 'TEXT_VERSION'

    @property
    def engine(self):
        from ..timeline.content_text import ENGINE
        return ENGINE

    def layer_of(self, effects):
        from ..timeline import content_text
        return content_text.layer_of(effects)

    def digest(self, layer):
        from ..timeline import content_text
        from . import text_fonts
        text_fonts.require(layer)
        return content_text.digest(layer, text_fonts.face_key, text_fonts.fallback_keys(layer))

    def is_animated(self, layer):
        from ..timeline import content_text
        return content_text.is_animated(layer)

    def describe(self, layer, source_ms):
        from ..timeline import content_text
        from . import text_fonts
        text_fonts.require(layer)
        return content_text.frame_json(layer, source_ms, text_fonts.registered_key, text_fonts.registered_fallback(layer))


class PaintKind:
    """Paint layers (``timeline/content_paint``); the strokes go to the kernel through ``paint_store``."""
    name = 'paint'
    title = '画笔图层'
    call, version = 'render_paint', 'PAINT_VERSION'

    @property
    def engine(self):
        from ..timeline.content_paint import ENGINE
        return ENGINE

    def layer_of(self, effects):
        from ..timeline import content_paint
        return content_paint.layer_of(effects)

    def digest(self, layer):
        from ..timeline import content_paint
        return content_paint.digest(layer)

    def is_animated(self, layer):
        from ..timeline import content_paint
        return content_paint.is_animated(layer)

    def moment(self, layer, source_ms):
        from ..timeline import content_paint
        return content_paint.moment(layer, source_ms)

    def describe(self, layer, source_ms):
        from . import paint_store
        return paint_store.describe(layer, source_ms)

    def stood_in(self):
        from . import paint_sources
        return paint_sources.stood_in()

    def exact(self):
        from . import paint_sources
        return paint_sources.exact()


KINDS = {kind.name: kind for kind in (ShapeKind(), TextKind(), PaintKind())}


def kind_of(value):
    """The kind object for a ``contentLayer`` value, or None for one this version does not know."""
    return KINDS.get(value.get('kind')) if hasattr(value, 'get') else None
