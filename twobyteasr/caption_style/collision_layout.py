"""Read-only instance layouts in video play-resolution units.

Snapshots contain authored baselines. A Layout contains only temporary vertical
offsets; neither solving nor rendering modifies a cue, recipe or undo stack.
"""
from __future__ import annotations

from twobyteasr.projects.document_read import read_cues

from collections import OrderedDict
from dataclasses import dataclass, replace
from time import monotonic
from threading import RLock

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QTransform


@dataclass(frozen=True)
class CollisionLayout:
    offsets: dict[str, float]
    warnings: tuple[str, ...] = ()
    ready: bool = True


_bounds_cache = OrderedDict()
_bounds_lock = RLock()


def visual_bounds(snapshot):
    """Unclipped visual envelope, measured once per content/style/transform.

    Uses the renderer's glyph path, not a selected frame or control handles.
    Blur masks reserve visible ink, excluding transparent allocation padding.
    """
    key = (snapshot.pixel_hash(resolution=(snapshot.playres_x, snapshot.playres_y)),
           snapshot.motion_hash(), snapshot.end_ms-snapshot.start_ms)
    with _bounds_lock:
        if key in _bounds_cache:
            _bounds_cache.move_to_end(key)
            return QRectF(_bounds_cache[key])
    from ..rendering.advanced_live_renderer import _expanded_bounds
    from .resolved_caption_style import visible_glyph_size
    # Canonical face ink is identical in the GUI, ASS worker and export.
    # Qt font fallback/raster hinting must not select a different slot plan.
    style = snapshot.resolved_caption.style
    w, h = visible_glyph_size(snapshot.text, style.font_family, style.bold,
        style.font_size, style.spacing, style.font_weight, style.font_style_name,
        style.font_file, style.font_face_index,
        float((snapshot.style_recipe.get('layout') or {}).get('lineHeightPx') or 0))
    ink = QRectF(-w*snapshot.anchor_x, -h*snapshot.anchor_y, w, h)
    stroke = 0.
    for layer in snapshot.strokes:
        width = float(layer.get('width', 0) or 0)
        alignment = layer.get('alignment', 'OUTSIDE')
        if alignment == 'CENTER':
            width *= .5
        elif alignment == 'INSIDE':
            width = 0.
        stroke = max(stroke, width)
    rect = ink.adjusted(-stroke, -stroke, stroke, stroke)
    shadow = snapshot.shadow
    if shadow.get('enabled'):
        spread = max(0., float(shadow.get('spread', 0) or 0))
        radius = max(0., float(shadow.get('blur_radius', shadow.get('blur', 0)) or 0))
        from statistics import NormalDist
        opacity = float(shadow.get('opacity', min(.78, float(shadow.get('strength', 1))* .24)))
        color = QColor(shadow.get('color') or '#FF000000')
        opacity *= color.alphaF() if color.isValid() else 1.
        # Gaussian edge at 8/255 alpha. The 3*sigma raster allocation is
        # transparent storage, not the shadow's visible collision boundary.
        fraction = min(.49, 8 / max(8.01, 255 * opacity))
        pad = spread + radius * max(0., NormalDist().inv_cdf(1-fraction))
        if opacity >= 8/255:
            rect = rect.united(ink.adjusted(-pad, -pad, pad, pad).translated(
                float(shadow.get('offset_x', shadow.get('offsetX', 0)) or 0),
                float(shadow.get('offset_y', shadow.get('offsetY', 0)) or 0)))
    glow = snapshot.glow
    if glow.get('enabled') and float(glow.get('opacity', .45)) > 0:
        pad = max(0., float(glow.get('spread', 0) or 0)) + max(
            .6, float(glow.get('radius', glow.get('blur', 4)) or 0)*2.2)
        rect = rect.united(ink.adjusted(-pad, -pad, pad, pad))
    recipe = snapshot.style_recipe
    background = recipe.get('background') or {}
    if background.get('enabled') and float(background.get('opacity', 1)) > 0:
        from .style_recipe import background_padding
        top, right, bottom, left = background_padding(background)
        rect = rect.united(ink.adjusted(-left, -top, right, bottom))
    graph = recipe.get('visualGraph') or {}
    # Panels and cue-space decorations use the same bounded expansion contract
    # as LIVE; ambient/video-canvas layers do not occupy a subtitle row.
    for layer in [graph.get('panelLayer') or {}, *(graph.get('decorationLayers') or [])]:
        if layer.get('primitive', 'NONE') == 'NONE' or layer.get('coordinateSpace') == 'video_canvas':
            continue
        params = layer.get('params') or {}
        expanded = _expanded_bounds(ink, params, 1.)
        pad = float(params.get('outlineWidth', params.get('borderWidth', 2)) or 0)
        rect = rect.united(expanded.adjusted(-pad, -pad, pad, pad))
    transform = QTransform()
    transform.translate(snapshot.position_x, snapshot.position_y)
    transform.rotate(snapshot.rotation)
    transform.scale(snapshot.scale_x, snapshot.scale_y)
    rect = transform.mapRect(rect)
    # Keep a stable envelope through entry/exit motion. Sampling keyframes is
    # geometry only, and is cached along with the static visual bounds.
    from ..rendering.studio_live_canvas import compiled_scene_for_snapshot
    scene = compiled_scene_for_snapshot(snapshot)
    if scene and scene.tracks:
        times = {0, snapshot.end_ms-snapshot.start_ms}
        for _, _, keyframes, _ in scene.tracks:
            times.update(k.time_ms for k in keyframes)
        original = QRectF(rect)
        for at in times:
            values = scene.sample(at).values
            group = values.get('group', {})
            for layer in [group, *[v for k, v in values.items() if k != 'group']]:
                sx = float(layer.get('scale_x', layer.get('scale', 1)) or 1)
                sy = float(layer.get('scale_y', layer.get('scale', 1)) or 1)
                if layer is not group:
                    sx *= float(group.get('scale_x', group.get('scale', 1)) or 1)
                    sy *= float(group.get('scale_y', group.get('scale', 1)) or 1)
                motion = QTransform()
                motion.translate(snapshot.position_x+float(layer.get('x', 0) or 0)+(float(group.get('x', 0) or 0) if layer is not group else 0),
                                 snapshot.position_y+float(layer.get('y', 0) or 0)+(float(group.get('y', 0) or 0) if layer is not group else 0))
                motion.rotate(float(layer.get('rotation', 0) or 0)+(float(group.get('rotation', 0) or 0) if layer is not group else 0))
                motion.scale(sx, sy)
                motion.translate(-snapshot.position_x, -snapshot.position_y)
                rect = rect.united(motion.mapRect(original))
    # One logical pixel for antialiasing and fractional raster rounding.
    rect.adjust(-1, -1, 1, 1)
    with _bounds_lock:
        _bounds_cache[key] = QRectF(rect)
        while len(_bounds_cache) > 4096:
            _bounds_cache.popitem(last=False)
    return rect


def solve_layout(snapshots, *, enabled=True, bounds_for=None, fixed_offsets=None):
    """Place newcomers around fixed live instances in video coordinates."""
    if not enabled:
        return CollisionLayout({})
    snapshots = tuple(snapshots)
    if not snapshots:
        return CollisionLayout({})
    if len(snapshots) == 1:
        key=snapshots[0].cue_id
        return CollisionLayout({key:(fixed_offsets or {}).get(key,0.)})
    gap = 8.*snapshots[0].playres_y/1080.
    # Translation companions move with their original, never against it.
    from .bilingual_layout import is_companion
    groups, warnings = {}, []
    for snapshot in snapshots:
        group = snapshot.cue_id[:-3] if is_companion(snapshot.cue_id) else snapshot.cue_id
        recipe = snapshot.style_recipe
        panel = (recipe.get('visualGraph') or {}).get('panelLayer') or {}
        if (not snapshot.text.strip() and not recipe.get('webTheme')
                and not (recipe.get('background') or {}).get('enabled')
                and panel.get('primitive', 'NONE') == 'NONE'):
            continue
        box = (bounds_for(snapshot) if bounds_for else None) or getattr(snapshot, 'collision_bounds', None)
        if box is None:
            if snapshot.style_recipe.get('webTheme'):
                warnings.append(f'{snapshot.cue_id}:HTML装饰尚未测量，暂按文字边界避让；请先测量主题边界')
            try:
                box = visual_bounds(snapshot)
            except Exception as exc:
                # A malformed sibling still follows the renderer's per-cue
                # fallback contract; it cannot abort the healthy scene.
                warnings.append(f'{snapshot.cue_id}:字幕边界度量失败({type(exc).__name__})，暂按保守文字框避让')
                width = min(snapshot.playres_x, max(1,len(snapshot.text))*snapshot.font_size)
                height = snapshot.font_size*max(1,len(snapshot.text.splitlines()))*1.5
                box = QRectF(snapshot.position_x-width*snapshot.anchor_x,
                    snapshot.position_y-height*snapshot.anchor_y,width,height)
        if not isinstance(box, QRectF):
            box = QRectF(*box)
        row = groups.setdefault(group, [snapshot, QRectF(box), []])
        row[1] = row[1].united(box)
        row[2].append(snapshot.cue_id)
    placed, offsets = [], {}
    fixed_offsets = fixed_offsets or {}
    for snapshot, original, ids in groups.values():
        if any(key in fixed_offsets for key in ids):
            offset = next(fixed_offsets[key] for key in ids if key in fixed_offsets)
            placed.append(original.translated(0, -offset))
            offsets.update((key, offset) for key in ids)
    for snapshot, original, ids in groups.values():
        if getattr(snapshot, 'position_locked', False) and not any(key in offsets for key in ids):
            if any(original.intersects(box) for box in placed):
                warnings.append(f'{snapshot.cue_id}:人工锁定位置与显示中的字幕相交，请手动调整')
            placed.append(original)
            offsets.update((key, 0.) for key in ids)
    for _, (snapshot, original, ids) in sorted(groups.items(),
            key=lambda pair: (pair[1][0].start_ms, pair[1][0].end_ms, pair[0])):
        if any(key in offsets for key in ids):
            continue
        obstacles = [r for r in placed if original.left() < r.right() and original.right() > r.left()]
        candidates = {0.}
        for rect in obstacles:
            candidates.add(original.bottom()-rect.top()+gap)
            candidates.add(original.top()-rect.bottom()-gap)
        box = None
        # The nearest legal edge is optimal in one vertical dimension.
        # Prefer upward movement on equal distances, and support top anchors.
        for offset in sorted(candidates, key=lambda value: (abs(value), value < 0)):
            candidate = original.translated(0, -offset)
            if (candidate.top() >= 0 and candidate.bottom() <= snapshot.playres_y
                    and not any(candidate.top() < rect.bottom()+gap
                                and candidate.bottom() > rect.top()-gap for rect in obstacles)):
                box = candidate
                break
        if box is None:
            warnings.append(f'{snapshot.cue_id}:画面高度不足，保留基准位置；请手动调整字幕布局')
            box = original
        offset = original.top()-box.top()
        offsets.update((key, offset) for key in ids)
        placed.append(box)
    return CollisionLayout(offsets, tuple(warnings))


def shifted_snapshot(snapshot, offset):
    """An export-local view; baseline snapshot and authored recipe stay intact."""
    if not offset:
        return snapshot
    import copy
    recipe = copy.deepcopy(snapshot.style_recipe)
    recipe.setdefault('layout', {})['positionY'] = snapshot.position_y-offset
    placement = recipe['layout'].get('webPlacement')
    if placement:
        placement['y'] = float(placement.get('y', .5))-offset/snapshot.playres_y
    return replace(snapshot, position_y=snapshot.position_y-offset, style_recipe=recipe)


def layout_schedule(snapshots, *, enabled=True, bounds_for=None):
    """Assign one position per instance using half-open start/end events.

    End events release slots. Only starting captions are placed, so a survivor
    never moves when a peer ends. Seeking and export replay the same plan.
    """
    snapshots = tuple(snapshots)
    layout = instance_layout(snapshots, enabled=enabled, bounds_for=bounds_for)
    return {s.cue_id: [(s.start_ms, s.end_ms, layout.offsets.get(s.cue_id, 0.))]
            for s in snapshots}


def instance_layout(snapshots, *, enabled=True, bounds_for=None):
    from .continuity_layout import ContinuityLayout
    from .bilingual_layout import is_companion
    snapshots=tuple(snapshots)
    groups={}
    for snapshot in snapshots:
        key=snapshot.cue_id[:-3] if is_companion(snapshot.cue_id) else snapshot.cue_id
        groups.setdefault(key,[]).append(snapshot)
    rows=[next((s for s in values if s.cue_id==key),values[0]) for key,values in groups.items()]
    planner=ContinuityLayout(rows,lambda row:groups[row.cue_id[:-3] if is_companion(row.cue_id) else row.cue_id],bounds_for=bounds_for,enabled=enabled)
    planner.advance(max((s.start_ms for s in snapshots),default=-1))
    return CollisionLayout(dict(planner.offsets),tuple(dict.fromkeys(planner.warnings)))


def component_index_key(project, revision):
    # Independent captions keep project time across a media-only edit.
    # Timing, content, styles and receipt changes all advance visual_revision.
    # Source-clock captions still depend on every new sequence mapping.
    mapping = None if getattr(project, 'render_settings', {}).get('_cue_domain') == 'timeline' else revision.mapping_revision
    return (project.project_id, mapping, revision.visual_revision,
            tuple(sorted(project.studio_state.get('subtitle_track_visibility', {}).items())),
            tuple(s.id for s in project.speakers if getattr(s, 'hidden', False)))


def prepare_component_index(project, revision):
    """Pure document work: no fonts, QPixmap, QWidget or live planner."""
    from .continuity_layout import continuity_components
    from ..subtitle_rules.display_continuity import layout_cues
    from ..projects.studio_runtime_state import state_for
    rows = layout_cues(project, visible_subtitle_cues(project, state_for(project)._view_cues))
    components = {c.id: cluster for cluster in continuity_components(rows) for c in cluster}
    project._prepared_collision_components = (component_index_key(project, revision), components)
    return components


def _detached_component_index(revision):
    from .continuity_layout import continuity_components
    from ..projects.studio_project import StudioCue
    from ..rendering.caption_playback_cache import _caption_source_project
    from ..subtitle_rules.display_continuity import layout_cues

    project = _caption_source_project(revision)
    cues = revision.timeline_cues if revision.timeline_cues is not None else revision.cues
    project.cues = [StudioCue(**cue.to_dict()) for cue in cues]
    rows = layout_cues(project, visible_subtitle_cues(project))
    return {cue.id: cluster for cluster in continuity_components(rows) for cue in cluster}


class ProjectCollisionLayout:
    """Revision-indexed, lazy components shared with the export planner."""
    def __init__(self):
        self.key=None
        self.components={}
        self.layouts={}
        self.pending = None
        self._retry_index_after = None

    def for_cues(self,project,cues,revision,*,work_ms=None):
        from .continuity_layout import ContinuityLayout
        from .bilingual_layout import project_display_cues,companion_id
        from .visual_snapshot import build_visual_cue_snapshot
        from copy import copy
        from types import SimpleNamespace
        cues=tuple(cues)
        if cues and project.studio_state.get('portrait_canvas'):
            key = ('canvas',id(project),id(revision),getattr(revision,'visual_revision',None))
            if getattr(self,'_canvas_key',None) != key or self._canvas_revision is not revision:
                self._canvas_result = canvas_layout(project)
                self._canvas_key,self._canvas_revision = key,revision
            return self._canvas_result
        if not cues or not project.studio_state.get('auto_subtitle_stacking',True):
            return CollisionLayout({})
        tree=getattr(revision,'timeline_cues',None)
        if hasattr(tree,'query_range') and all(
                all(other.id==cue.id for other in tree.query_range(cue.start_ms,cue.end_ms)) for cue in cues):
            # A group born with no simultaneous owner has no obstacle or
            # inherited occupied slot. Its entire lifetime stays at baseline.
            return CollisionLayout({cue.id:0. for cue in cues})
        key=component_index_key(project, revision)
        if key!=self.key:
            prepared = getattr(project, '_prepared_collision_components', None)
            if prepared is not None and prepared[0] == key:
                components = prepared[1]
            elif work_ms is not None and len(read_cues(project)) > 128:
                try:
                    components = self._index_in_background(key, revision)
                except Exception as exc:
                    from ..diagnostics.event_log import emit

                    self.pending = None
                    self._retry_index_after = key, monotonic() + .25
                    emit("caption.collision_index", level="WARN", result="retry_pending",
                         error_type=type(exc).__name__)
                    components = None
                if components is None:
                    return CollisionLayout({}, (), False)
            else:
                components = prepare_component_index(project, revision)
            self.components = components
            self.layouts={}
            self.key=key
        def snapshots_for(cue):
            local=copy(project)
            local.cues=project_display_cues(project,[cue])
            local._studio_state_runtime=SimpleNamespace(cue_by_id={c.id:c for c in local.cues})
            return [build_visual_cue_snapshot(local,c.id) for c in local.cues]
        offsets,warnings={},[]
        progressed = set()
        ready = True
        target=max((c.start_ms for c in cues),default=-1)
        for cue in cues:
            cluster=self.components.get(cue.id)
            if cluster is None:
                offsets[cue.id]=0.
                continue
            if len(cluster)==1:
                offsets[cue.id]=0.
                continue
            component=cluster[0].id
            if component not in self.layouts:
                self.layouts[component]=ContinuityLayout(cluster,snapshots_for)
            planner=self.layouts[component]
            if component not in progressed:
                planner.advance(target, work_ms=work_ms if len(cluster) > 128 else None)
                progressed.add(component)
            if not planner.ready_through(target):
                ready = False
                continue
            for identity in (cue.id,companion_id(cue.id)):
                if identity in planner.offsets:
                    offsets[identity]=planner.offsets[identity]
            warnings.extend(planner.warnings)
        return CollisionLayout(offsets,tuple(dict.fromkeys(warnings)),ready)

    def _index_in_background(self, key, revision):
        from concurrent.futures import Future
        from threading import Thread

        if self._retry_index_after is not None:
            retry_key, retry_time = self._retry_index_after
            if retry_key == key and monotonic() < retry_time:
                return None
            self._retry_index_after = None
        if self.pending is not None:
            previous_key, result = self.pending
            if not result.done():
                return None
            self.pending = None
            if previous_key == key:
                return result.result()
        result = Future()
        self.pending = key, result

        def run():
            try:
                from ..system.resident_worker import shared_worker
                worker=shared_worker() if hasattr(getattr(revision,'timeline_cues',None),'query_range') else None
                data=worker.call('twobyteasr.caption_style.collision_layout:_detached_component_index',revision) if worker else None
                result.set_result(data if data is not None else _detached_component_index(revision))
            except Exception as error:
                result.set_exception(error)

        Thread(target=run, name="collision-component-index", daemon=True).start()
        return None


def project_layout_schedule(project, cues=None):
    """Export boundary only; preview already has indexed active prepared cues."""
    from .visual_snapshot import build_visual_cue_snapshot
    from types import SimpleNamespace
    from copy import copy
    local = copy(project)
    if cues is None:
        from .bilingual_layout import project_display_cues
        cues = project.cues if getattr(project, '_caption_display_materialized', False) else project_display_cues(project)
    from ..subtitle_rules.display_continuity import layout_cues
    visible = visible_subtitle_cues(project, cues)
    if project.studio_state.get('portrait_canvas'):
        layout = canvas_layout(project,visible)
        if layout.warnings:
            raise ValueError('；'.join(layout.warnings[:3]))
        return {c.id:[(c.start_ms,c.end_ms,layout.offsets.get(c.id,0.))] for c in visible}
    if getattr(project, '_subtitle_layout_schedule', None) is None:
        # Separated owner intervals always keep the baseline, regardless of
        # font, decorations or the two rows of one language pair.
        active_owner, stop = None, -1
        for cue in sorted(visible, key=lambda row: row.start_ms):
            owner = cue.id.removesuffix('#tr')
            if cue.start_ms < stop and owner != active_owner:
                break
            active_owner, stop = owner, max(stop, cue.end_ms)
        else:
            return {c.id: [(c.start_ms, c.end_ms, 0.)] for c in visible}
    local.cues = layout_cues(project, visible)
    inherited=getattr(project,'_subtitle_layout_schedule',None)
    if inherited is not None and all(c.id in inherited for c in local.cues):
        return {c.id:inherited[c.id] for c in local.cues}
    local._studio_state_runtime = SimpleNamespace(cue_by_id={c.id: c for c in local.cues})
    result = {c.id: [(c.start_ms, c.end_ms, 0.)] for c in local.cues}
    if not project.studio_state.get('auto_subtitle_stacking', True):
        return result
    from .continuity_layout import continuity_components
    for cluster in continuity_components(local.cues):
        from .bilingual_layout import is_companion
        owners = {c.id[:-3] if is_companion(c.id) else c.id for c in cluster}
        if len(owners) == 1:
            continue  # One bilingual group has no competing slot.
        snapshots = [build_visual_cue_snapshot(local, c.id) for c in cluster]
        result.update(layout_schedule(snapshots))
    return result


def visible_subtitle_cues(project, cues=None):
    """The subtitle eye is visibility; audio mute never hides caption ink."""
    from ..subtitle_rules.display_continuity import visible_display_cues
    return visible_display_cues(project,cues)

def canvas_layout(project, cues=None):
    """Resolve display-only rows through the same glyph and translation path as export."""
    from .bilingual_layout import project_display_cues
    from .visual_snapshot import build_visual_cue_snapshot
    from .continuity_layout import canvas_leases
    from ..subtitle_rules.display_continuity import layout_cues
    if cues is None:
        from ..timeline.studio_edit_sequence import projected_cues
        cues = (project.cues if getattr(project,'_caption_display_materialized',False)
                else project_display_cues(project,projected_cues(project,domain='timeline')))
    rows = layout_cues(project,visible_subtitle_cues(project,cues))
    snapshots = [build_visual_cue_snapshot(project,c.id,resolved_cue=c) for c in rows]
    return canvas_leases(project,snapshots)
