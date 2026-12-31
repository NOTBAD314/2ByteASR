"""The canvas captions are designed on has the shape of the picture they sit on.

2026-12-18 (a user, 丝绒绒): on a portrait film the workbench drew captions small and the export
drew them large, so their real size showed only on the export page. Every project designed its
captions on 1920 × 1080 (``render_settings`` PlayRes, never set from the film). On a standing
picture the workbench scaled type by the picture's width, the export kept the design height and
narrowed the width (``exports/export_timeline.output_canvas``): about three times larger.

Opening a project whose picture has another shape now gives it, once, the canvas the export
would derive. The workbench, its handles and collision layout and the export then work on the
same canvas, and the export of an unchanged project stays as it was.
"""
from __future__ import annotations


def picture_size(project):
    """(width, height) the project's picture is seen in, or None while nothing says.

    A phone stores its film lying down with a turn written beside it; the player shows it standing.
    """
    if project is None:
        return None
    setting = getattr(project,'studio_state',{}).get('portrait_canvas')
    if isinstance(setting,dict):
        from ..caption_style.portrait_layout import SIZES
        if setting.get('ratio') in SIZES:
            return SIZES[setting['ratio']]
    from .studio_project import canvas_asset
    width, height = int(project.media.width or 0), int(project.media.height or 0)
    if min(width, height) <= 0:
        return None
    asset = canvas_asset(project)
    turned = int(((asset.video_metadata or {}) if asset is not None else {}).get('rotation') or 0) % 180 == 90
    return (height, width) if turned else (width, height)


def fit_design_canvas(project) -> bool:
    """Give the design canvas the picture's shape (design height kept). True when it changed."""
    size = picture_size(project)
    if size is None or '_output_canvas' in vars(project):
        return False
    from ..exports.export_timeline import design_width, reflow_design_width
    width = design_width(project, *size)
    if width == max(1, int(project.render_settings.get('play_res_x', 1920))):
        return False
    reflow_design_width(project, width)
    return True

def configure_canvas(project, ratio, mode, *, host=None):
    """Apply only to a detached draft. Keep source metadata and authored text untouched."""
    from ..caption_style.canvas_flow import compose, KEY
    from ..caption_style.portrait_layout import SIZES
    from ..caption_style.collision_layout import canvas_layout
    from ..exports.export_timeline import design_width, reflow_design_width
    if mode not in ('fit','follow','split','dual') or ratio not in SIZES:
        raise ValueError('未知画布设置')
    size = SIZES[ratio]
    project.media.width,project.media.height = size
    reflow_design_width(project,design_width(project,*size))
    generated = compose(project,mode,host=host)
    pins = project.studio_state.get(KEY,{}).get('pins',{})
    project.studio_state[KEY] = dict(ratio=ratio,mode=mode,generated=generated,pins=pins)
    layout = canvas_layout(project)
    if layout.warnings:
        raise ValueError('；'.join(layout.warnings[:3]))
    return layout
