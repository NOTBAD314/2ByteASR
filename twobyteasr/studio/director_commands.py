"""Apply only the checked Studio suggestions. Validate every target before opening history."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from uuid import uuid4

from ..i18n import tr
from ..recognition.nextgen_delivery import enabled
from ..recognition.visual_context import picture_spans, region
from ..timeline.clip_effect_command import property_command
from ..timeline.studio_clip_edit import video_track_locked
from ..timeline.studio_edit_commands import EditSequenceCommand
from ..timeline.studio_edit_sequence import HighlightCandidate, TimelineMarker, sequence_of
from ..timeline.studio_track_gain import audio_track_locked
from ..timeline.video_keyframes import MOTION
from .director_agent import DirectorPlan, _parse_item
from .director_scan import project_key
from .rehearsal import one_step


class Refused(ValueError):
    pass


@dataclass(frozen=True)
class Applied:
    count: int
    candidates: int
    markers: int
    motion_clips: int
    index: int


def _motion(item, part, clip, curves):
    """Use source-time keys so speed changes and source trims retain the intended pose."""
    if (clip.effects.get("pip_keyframes") or clip.effects.get("camera3d") or clip.effects.get("layer3d")
            or clip.effects.get("variable_speed") or clip.effects.get("speed_curve")):
        raise Refused(tr("这个片段已有运镜或变速曲线，请先检查片段"))
    lo, hi = max(part.start, item.start_ms), min(part.end, item.end_ms)
    # A gentle push around the emphasis. Hold the pose, not the audio.
    if hi - lo < 300:
        raise Refused(tr("这个镜头太短，无法平稳缩放"))
    hold = min(item.hold_ms, (hi - lo) // 2)
    ease = min(480, (hi - lo - hold - 2) // 2)
    focus = max(lo + ease, min(hi - hold - ease - 1, item.focus_ms))
    times = [part.source_time(t) for t in (focus - ease, focus, focus + hold, focus + hold + ease)]
    if not clip.source_in_ms <= times[0] < times[1] <= times[2] < times[3] <= clip.source_out_ms:
        raise Refused(tr("无法把这个镜头映射回原片"))
    existing = clip.effects.get(MOTION) or {}
    for axis in ("scale_x", "scale_y"):
        if existing.get(axis):
            raise Refused(tr("片段已有缩放关键帧，已保留原设置"))
        base = getattr(clip.transform, axis)
        if not .01 <= base <= base * item.zoom <= 20:
            raise Refused(tr("缩放超出允许范围"))
        points = curves.setdefault(axis, [])
        if points and points[-1][0] >= times[0]:
            raise Refused(tr("两组运镜在原片上重叠，请分开选择"))
        for at, value in zip(times, (base, base * item.zoom, base * item.zoom, base)):
            if not points or points[-1][0] != at:
                points.append([at, value, "ease-in-out"])


def _candidate(item, scene, part, origin):
    entry = HighlightCandidate(
        id="director-" + uuid4().hex, title=item.title, score=item.score / 100.,
        reason=item.reason, clip_reason=item.reason, source_path=part.path,
        source_in_ms=part.source_in, source_out_ms=part.source_out, origin=origin,
        subtitle_context=[scene.dialogue], subtitle_evidence=[scene.dialogue],
        key_moment_ms=part.source_time(item.focus_ms) if part.start <= item.focus_ms < part.end else None)
    entry.validate()
    if entry.clip_range is None:
        raise Refused(tr("镜头切分过短，请检查时间线"))
    return entry


def _validate_plan(plan, selected_ids):
    lookup = {item.id: item for item in plan.items}
    scenes = {scene.id: scene for scene in plan.dossier.scenes}
    selected = tuple(selected_ids)
    if (not selected or len(lookup) != len(plan.items) or len(selected) != len(set(selected))
            or any(k not in lookup for k in selected) or plan.origin not in ("local", "ai")):
        raise Refused(tr("请勾选当前方案中的建议"))
    checked = []
    for key in selected:
        item = lookup[key]
        safe = _parse_item(dict(kind=item.kind, scene=item.scene_id, title=item.title,
                                reason=item.reason, score=item.score, zoom=item.zoom,
                                hold_ms=item.hold_ms, frame_ms=item.focus_ms if item.kind == "cover" else 0,
                                mood=item.mood), scenes)
        if safe != item:
            raise Refused(tr("建议与预览不一致，请重新分析"))
        checked.append(item)
    return sorted(checked, key=lambda item: item.start_ms), scenes


def apply_selected(project, stack, plan: DirectorPlan, selected_ids, *, changed=None):
    """All-or-none across the ordinary undo stack and the Studio rehearsal/writer stack."""
    if not enabled():
        raise PermissionError("director disabled")
    if project.project_id != plan.dossier.project_id or project_key(project) != plan.dossier.revision:
        raise Refused(tr("工程、锁定状态或素材已变化，请重新分析"))
    checked, scenes = _validate_plan(plan, selected_ids)
    spans = picture_spans(project)
    clips = {f"{track.id}/{clip.id}": (track, clip) for track in project.video_tracks for clip in track.clips}
    seq = deepcopy(sequence_of(project))
    markers, highlights, motion = [], [], {}

    for item in checked:
        start, end = item.start_ms, item.end_ms
        if not 0 <= start <= item.focus_ms < end <= plan.dossier.duration_ms:
            raise Refused(tr("建议超出当前工程范围"))
        scene = scenes[item.scene_id]
        if item.kind in ("music", "clip"):
            for lane in project.audio_tracks:
                if (audio_track_locked(project, lane.id) and
                        any(c.timeline_in_ms < end and start < c.timeline_out_ms for c in lane.clips)):
                    raise Refused(tr("建议涉及锁定的音轨，已保留整个方案"))
        if item.kind == "music":
            for at in item.beats_ms:
                markers.append(TimelineMarker("director-" + uuid4().hex, at,
                                              tr("配乐重拍 · {mood}").format(mood=item.mood), "#b389ed"))
            continue
        visible = region(spans, start, end)
        target = next((s for s in visible if s.start <= item.focus_ms < s.end), None)
        if not target or target.clip_id not in clips:
            raise Refused(tr("建议所在位置没有可用画面"))
        for part in visible if item.kind == "clip" else (target,):
            track, clip = clips[part.clip_id]
            if video_track_locked(project, track) or seq.video_track_locked and track is project.video_tracks[0]:
                raise Refused(tr("建议涉及锁定的视频轨，已保留整个方案"))
        if item.kind == "clip":
            if sum(p.end - p.start for p in visible) != end - start:
                raise Refused(tr("片段跨越空白或转场，请先检查画面"))
            # A source candidate cannot encode a jump between assets. Retain
            # one entry per source part, with the full exchange as context.
            for part in visible:
                highlights.append(_candidate(item, scene, part, plan.origin))
        elif item.kind == "camera":
            track, clip = clips[target.clip_id]
            curves = motion.setdefault((track.id, clip.id), deepcopy(clip.effects.get(MOTION) or {}))
            _motion(item, target, clip, curves)
        elif item.kind == "cover":
            markers.append(TimelineMarker("director-" + uuid4().hex, item.focus_ms,
                                          tr("封面 · {title}").format(title=item.title), "#efb750"))
    seq.clip_candidates.extend(highlights)
    seq.markers.extend(markers)
    seq.markers.sort(key=lambda m: (m.time_ms, m.id))
    label = tr("应用导演方案")
    before = stack.index()
    front = stack.command(0) if stack.undoLimit() and stack.count() == stack.undoLimit() else None
    with one_step(stack, project, label) as step:
        if markers or highlights:
            step.push(EditSequenceCommand(step.project, seq, None, label, changed))
        for (track, clip), curves in motion.items():
            step.push(property_command(step.project, track, clip, MOTION, None, curves, label))
    rolled = front is not None and stack.count() > 0 and stack.command(0) is not front
    if step.refused or (stack.index() <= before and not rolled):
        raise Refused(tr("工作台未接受本次修改"))
    return Applied(len(checked), len(highlights), len(markers), len(motion), stack.index())
