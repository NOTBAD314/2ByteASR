"""Typed picture proposals and one atomic adoption through Studio's normal commands."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import floor

from ..caption_style.caption_layer_transform import GeometryBatch, layer_values
from ..caption_style.scoped_transform import position_only_plan
from ..glossary.terminology import GlossarySnapshot
from ..i18n import tr
from ..projects.document_read import read_cues, read_fields
from ..recognition.nextgen_delivery import enabled
from ..subtitle_rules.machine_text_policy import machine_text_allowed
from ..timeline.studio_caption_timeline import independent_captions, locked_caption_speakers
from ..timeline.studio_commands import (BatchReplaceTextCommand, EditCueIntervalsCommand,
                                        MutationOrigin, SetCuesPresentationCommand)
from ..timeline.studio_edit_sequence import (map_timing_to_source, projected_cues, source_cue_id_of,
                                             timeline_duration_ms)
from ..timeline.timeline_cue_gesture import CueInterval
from .director_guard import editor_idle
from .director_scan import project_key
from .rehearsal import one_step
from .studio_batch_timing import protected_cue_ids
from .studio_cue_table import _cue_explicitly_confirmed
from .studio_reasr import protected_reasr_ids


@dataclass(frozen=True)
class Choice:
    kind: str
    cue_id: str
    owner_id: str
    at_ms: int
    end_ms: int
    before: str | int | tuple[int, int]
    after: str | int | tuple[int, int]
    text: str
    terms: tuple[str, ...]


class OverlapError(ValueError):
    pass


def _eligible(page, projected, wanted):
    """Reject ambiguous projections and both the live and persisted forms of a lock."""
    project = page.project
    sources = {c.id: c for c in read_cues(project)}
    owner = str if independent_captions(project) else source_cue_id_of
    repeats = Counter(owner(c.id) for c in projected)
    locks = locked_caption_speakers(project, page) | set(project.hidden_speaker_ids())
    all_rows = [*sources.values(), *projected]
    held = protected_reasr_ids(project, all_rows, locks) | protected_cue_ids(project, all_rows, locks)
    meta = read_fields(project, "generation_metadata")
    # An intentionally blank translation is still user-owned.
    held.update(meta.get("translations") or {})
    held.update((meta.get("translation_records") or {}).get("records") or {})
    targets = {}
    for cue in projected:
        if cue.id not in wanted:
            continue
        key = owner(cue.id)
        src = sources.get(key)
        if (not src or repeats[key] != 1 or key in held or cue.id in held
                or src.text != cue.text or src.original_text and src.original_text != src.text
                or _cue_explicitly_confirmed(project, cue) or _cue_explicitly_confirmed(project, src)):
            continue
        if cue.id != key and map_timing_to_source(project, src, cue.start_ms, cue.end_ms) != (
                src.start_ms, src.end_ms):
            continue
        targets[cue.id] = cue, src
    return targets


def _lift(geometry, cue, height, ratio):
    # Manual positioning or motion takes priority over a static bottom band.
    if (not 0 < ratio < 1 or cue.raw_ass_override or cue.transform.get("caption_keys")
            or cue.transform.get("language_motion") or "position_y" in cue.transform
            or any(key in layer_values(cue, "original") for key in ("position_y", "keyframes"))):
        return None
    values = geometry.values(cue, "original")
    if not values or values["rotation"]:
        return None
    below = (1-values["anchor_y"]) * values["font_size"] * values["scale_y"] / 100
    target = floor(height*(1-ratio) - below*(1+cue.text.count("\n")))
    before = round(values["position_y"])
    if 0 < target < before:
        return before, target
    return None


def choices(page, scan, *, selected=None):
    if not enabled() or page.project is None or scan is None or project_key(page.project) != scan.revision:
        raise ValueError("stale picture analysis")
    project = page.project
    projected = projected_cues(project)
    wanted = {row.cue_id for row in scan.picture} if selected is None else selected
    targets = _eligible(page, projected, wanted)
    geometry = GeometryBatch(project)
    height = int(project.render_settings.get("play_res_y", 1080))
    cuts = set(scan.context.cuts_ms)
    duration = timeline_duration_ms(project)
    rows = []
    for rec in scan.picture:
        if rec.cue_id not in targets:
            continue
        cue, src = targets[rec.cue_id]

        def add(kind, before, after):
            rows.append(Choice(kind, cue.id, src.id, cue.start_ms, cue.end_ms, before, after, cue.text, rec.terms))

        old, new = (cue.start_ms, cue.end_ms), (rec.start_ms, rec.end_ms)
        if (new != old and 0 <= new[0] < new[1] <= duration
                and all(a == b or b in cuts and abs(a-b) <= 250 for a, b in zip(old, new))
                and map_timing_to_source(project, src, *new) is not None):
            add("timing", old, new)
        lift = _lift(geometry, src, height, rec.bottom_ratio)
        if lift:
            add("position", *lift)
        if (rec.terms and rec.spelling and rec.spelling != cue.text
                and machine_text_allowed(cue.text, rec.spelling)):
            add("text", cue.text, rec.spelling)
    return rows


def _check_intervals(projected, timing):
    """Moving only one side of a shared boundary can create an overlap."""
    lanes = defaultdict(list)
    for cue in projected:
        lanes[cue.speaker_id].append(cue)
    for lane in lanes.values():
        last_end = changed_end = 0
        for cue in sorted(lane, key=lambda c: c.start_ms):
            start, end = timing.get(cue.id, (cue.start_ms, cue.end_ms))
            if cue.id in timing:
                if start < last_end:
                    raise OverlapError
                changed_end = end
            elif start < changed_end:
                raise OverlapError
            last_end = max(last_end, end)


def _verified_texts(project, scan, selected, projected):
    snapshot = GlossarySnapshot.from_dict(read_fields(project, "generation_metadata").get("terminology_snapshot") or {})
    script = (read_fields(project, "generation_metadata").get("language") or {}).get("script") or "zh-Hans"
    values = {}
    for item in selected:
        if item.kind != "text":
            continue
        cue = projected[item.cue_id]
        result = scan.glossary.for_caption(cue.start_ms, cue.end_ms, cue.text, snapshot=snapshot, script=script)
        if (result.resolution.text != item.after or not result.resolution.hits
                or any(hit.reason != "visual_suggestion" for hit in result.resolution.hits)):
            raise ValueError("spelling evidence no longer matches")
        values[item.owner_id] = item.after
    return values


def apply_choices(page, scan, selected):
    if not editor_idle(page):
        raise ValueError("unfinished edit")
    selected = tuple(selected)
    ready = choices(page, scan, selected={row.cue_id for row in selected})
    if not selected or len(set(selected)) != len(selected) or not set(selected).issubset(ready):
        raise ValueError("protected or stale selection")
    project = page.project
    projected = {cue.id: cue for cue in projected_cues(project)}
    timing = {row.cue_id: row.after for row in selected if row.kind == "timing"}
    positions = {row.owner_id: row.after for row in selected if row.kind == "position"}
    texts = _verified_texts(project, scan, selected, projected)
    if timing:
        _check_intervals(projected.values(), timing)
    label = tr("采纳画面建议")
    stack = page.undo_stack
    before_index = stack.index()
    front = stack.command(0) if stack.undoLimit() and stack.count() == stack.undoLimit() else None
    with one_step(stack, project, label) as step:
        draft = step.project
        if timing:
            values = {key: CueInterval(a, b, projected[key].speaker_id) for key, (a, b) in timing.items()}
            step.push(EditCueIntervalsCommand(draft, values, page._changed))
        if positions:
            targets = [cue for cue in read_cues(draft) if cue.id in positions]
            transforms = {}
            for cue in targets:
                transforms.update(position_only_plan(draft, [cue], "original", {"position_y": positions[cue.id]}))
            step.push(SetCuesPresentationCommand(
                draft, positions, style_id="", effect_id="", text=label, changed=page._changed,
                style_ids={c.id: c.style_id for c in targets}, effect_ids={c.id: c.effect_id for c in targets},
                transform_overrides=transforms, merge_enabled=False, restore_generation=True))
        if texts:
            command = BatchReplaceTextCommand(draft, texts, changed=page._changed, origin=MutationOrigin.MODEL_ADOPTION)
            command.setText(label)
            step.push(command)
        # Reproject the actual draft: clipped or retimed captions must not be
        # reported as accepted when the source-domain operation was refused.
        after = {c.id: c for c in projected_cues(draft)}
        geometry = GeometryBatch(draft)
        for row in selected:
            cue = after[row.cue_id]
            if row.kind == "position":
                value = round(geometry.values(cue, "original")["position_y"])
            else:
                value = cue.text if row.kind == "text" else (cue.start_ms, cue.end_ms)
            if value != row.after:
                raise ValueError("picture edit was not reflected on the timeline")
    # A full Qt history drops its oldest entry and retains the same index.
    advanced = stack.index() > before_index or (front is not None and stack.count() and stack.command(0) is not front)
    if step.refused or not advanced:
        raise ValueError("the edit writer rejected the step")
    return len(selected)
