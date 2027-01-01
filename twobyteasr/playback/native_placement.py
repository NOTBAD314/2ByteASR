"""Compile static geometry and privacy regions with Studio's own placement math."""

from dataclasses import asdict, is_dataclass

from ..timeline.layer_placement import inverse, placement, then
from .layer_crop import of as crop_of


def _color(value):
    try:
        text = str(value).lstrip("#")
        if len(text) == 6:
            return [int(text[i : i + 2], 16) / 255.0 for i in (0, 2, 4)]
    except ValueError:
        pass
    return [0.0, 0.0, 0.0]


def _cover(box):
    keys = []
    for f in box["keyframes"]:
        x, y = f["x"], f["y"]
        keys.append([f["t"], [x, y, x + f["w"], y + f["h"]]])
    return {"start_ms": box["start_ms"], "end_ms": box["end_ms"], "color": _color(box["color"]), "keys": keys}


def _object_box(item):
    # For unimplemented contours never display the unmasked source by
    # accident. Only a rectangle whose bounds we can reproduce is accepted.
    if (
        item.get("invert")
        or item.get("expand")
        or item.get("feather")
        or item.get("use") not in ("cover", "blur", "mosaic", "replace")
    ):
        return None
    keys = []
    for row in item.get("keys", ()):
        shape = row.get("shape") or {}
        if shape.get("kind") != "rect" or row.get("ease", "linear") != "linear":
            return None
        coords = shape.get("coords") or ()
        if len(coords) != 4:
            return None
        keys.append([row["ms"], coords])
    if not keys:
        return None
    return {
        "start_ms": item.get("start_ms", 0),
        "end_ms": item.get("end_ms", 2**31 - 1),
        "color": _color(item.get("replacement_color")),
        "keys": keys,
    }


def paint(project, clip, meta, warnings):
    effects = getattr(clip, "effects", None) or {}
    t = getattr(clip, "transform", None)
    t = asdict(t) if is_dataclass(t) else dict(t or {})
    aspect = (getattr(project.media, "width", 0) or 1920) / (getattr(project.media, "height", 0) or 1080)
    width, height = meta.get("width"), meta.get("height")
    coords = placement(aspect, t, effects, width, height)
    to_source = then((aspect, 0.0, 0.0, 1.0, 0.0, 0.0), inverse(coords))
    style = {"inverse": to_source, "opacity": float(t.get("opacity", 1.0)), "covers": []}
    crop = crop_of(effects)
    if crop:
        if crop.shape != "rect" or crop.invert:
            style["protected"] = True
        else:
            style["crop"] = [crop.left, crop.top, crop.right, crop.bottom]
    if effects.get("redactions"):
        from ..media.redaction import active_redactions

        boxes = active_redactions(effects)
        style["covers"].extend(_cover(box) for box in boxes)
        if any(box["kind"] != "solid" for box in boxes):
            warnings.add("打码区域在原生预览中用实色遮盖。")
    for item in effects.get("object_masks", ()):
        if item.get("use") == "none":
            continue
        box = _object_box(item)
        if box is None:
            style["protected"] = True
        else:
            style["covers"].append(box)
            warnings.add("对象蒙版在原生预览中用实色遮盖。")
    if style.get("protected") or len(style["covers"]) > 16:
        warnings.add("原生预览不能完整绘制此蒙版，已隐藏相关画面。")
    if (
        effects.get("video_keyframes")
        or effects.get("blendMode", "normal") != "normal"
        or (effects.get("chromaKey") or {}).get("enabled")
    ):
        warnings.add("原生预览仅显示静态位置与普通混合。")
    return style
