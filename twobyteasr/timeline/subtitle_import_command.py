"""A whole import is one additive, reversible Studio transaction."""
from __future__ import annotations

import copy
from types import SimpleNamespace
from PySide6.QtGui import QUndoCommand

from ..projects.speaker_names import ensure_speaker_names
from ..projects.subtitle_import import IMPORT_KEY
from .studio_caption_timeline import CLOCK, KEY, independent_captions, ensure_independent_captions
from ..projects.studio_runtime_state import DirtyDomain as D, state_for, notify_legacy_if_unbound


class ImportSubtitlesCommand(QUndoCommand):
    def __init__(self, project, plan, changed=None, tracks_changed=None):
        super().__init__("替换指定字幕轨道" if plan.replace_track_id else "导入字幕（新增轨道）")
        if not plan.cues:
            raise ValueError("没有可导入的字幕")
        self.project, self.plan, self.changed = project, copy.deepcopy(plan), changed
        from ..studio.subtitle_import_ass import bind_ass_placement
        bind_ass_placement(project, self.plan)
        self.tracks_changed = tracks_changed
        # Studio normally freezes the legacy projection when mounting the
        # timeline. An early drop or agent import can precede that step.
        # Never let source-time edits run on incoming project-time cues.
        self.legacy = None
        visible = project.cues
        if not independent_captions(project):
            staged = copy.copy(project)
            staged.render_settings = dict(project.render_settings)
            staged.studio_state = dict(project.studio_state)
            ensure_independent_captions(staged)
            visible = staged.cues
            self.legacy = (project.cues, project.render_settings.get('_cue_domain'),
                           project.studio_state.get(KEY), visible, staged.studio_state[KEY])
        existing_ids = {cue.id for cue in visible}
        new_ids = {cue.id for cue in plan.cues}
        if len(new_ids) != len(plan.cues) or new_ids & existing_ids:
            raise ValueError("导入字幕内部 ID 冲突")
        self.ids = new_ids
        self.track_ids = {speaker.id for speaker in plan.speakers}
        if self.track_ids & {s.id for s in project.speakers}:
            raise ValueError("导入轨道内部 ID 冲突")
        self.removed = [(i, copy.deepcopy(cue)) for i, cue in enumerate(visible)
                        if plan.replace_track_id and cue.speaker_id == plan.replace_track_id]
        self.before_imports = copy.deepcopy(project.generation_metadata.get(IMPORT_KEY))
        self.named_tracks = self.track_ids | ({plan.replace_track_id} if plan.replace_track_id else set())
        names = project.generation_metadata.get("speaker_names", {})
        self.had_names = "speaker_names" in project.generation_metadata
        self.had_entries = "entries" in names
        entries = names.get("entries", {})
        self.before_names = {k: copy.deepcopy(entries[k]) for k in self.named_tracks if k in entries}
        self.before_order = copy.deepcopy(project.studio_state.get("speaker_track_order"))
        self.before_name = next((s.name for s in project.speakers if s.id == plan.replace_track_id), "")
        self.selection = state_for(project).selected_cue_id
        self.expected_revision=state_for(project).revision

    def caption_writes(self):
        from .caption_locks import CaptionWrites
        return CaptionWrites(original=tuple(c.id for _,c in self.removed),
                             destinations=tuple(c.speaker_id for c in self.plan.cues))

    def _restore_clock(self, forward):
        if self.legacy is None:
            return
        original, domain, receipt, visible, projected = self.legacy
        project = self.project
        project.cues = copy.deepcopy(visible) if forward else original
        for mapping, key, value in (
            (project.render_settings, '_cue_domain', 'timeline' if forward else domain),
            (project.studio_state, KEY, copy.deepcopy(projected) if forward else receipt),
        ):
            if value is None:
                mapping.pop(key, None)
            else:
                mapping[key] = value

    def _count_moves(self, forward):
        """Give captions that come with measured words (aligned lyrics) a receipt: every later move, cut
        and copy counts there how far they went. A project without receipts gets none here, because
        with the first one all its other captions would be read from receipts they do not have."""
        project = self.project
        receipts = project.studio_state.get(KEY)
        if not independent_captions(project) or not isinstance(receipts, dict):
            return
        for cue in self.plan.cues:
            if not (self.plan.cue_sources.get(cue.id) or {}).get("words"):
                continue
            if not forward:
                receipts.get("instances", {}).pop(cue.id, None)
                continue
            reason = "independent_caption_requires_acoustic_alignment"
            receipts.setdefault("instances", {})[cue.id] = {
                "text": cue.text, "words": [], "word_alignment": reason, "word_base_interval": [cue.start_ms, cue.end_ms],
                "word_base_words": [], "word_base_alignment": reason, "word_clock_offset_ms": 0, CLOCK: 0}

    def _apply(self, forward):
        project, plan = self.project, self.plan
        # Only owned deltas are undone; all unrelated cue objects stay intact.
        cue_backup, speaker_backup = project.cues, project.speakers
        dirty = (D.PROJECT_METADATA | D.CUE_MODEL | D.CUE_CONTENT | D.CUE_TIMING | D.TIMELINE_INDEX
                 | D.TIMELINE_PIXELS | D.NATIVE_SUBTITLE | D.ADVANCED_PREVIEW | D.QC | D.AUTOSAVE)
        affected = self.ids | {cue.id for _, cue in self.removed}
        if self.legacy is not None:
            affected.update(c.id for idx in (0, 3) for c in self.legacy[idx])
        try:
            with state_for(project).transaction(project, action_id=self.text(), dirty=dirty,
                    affected_cue_ids=affected, selection_after=plan.cues[0].id if forward else self.selection):
                if forward:
                    self._restore_clock(True)
                    self._count_moves(True)
                    project.cues = [cue for cue in project.cues if not (
                        plan.replace_track_id and cue.speaker_id == plan.replace_track_id)] + copy.deepcopy(plan.cues)
                    project.speakers = project.speakers + copy.deepcopy(plan.speakers)
                    if plan.replace_track_id:
                        project.speakers = [copy.deepcopy(s) if s.id == plan.replace_track_id else s for s in project.speakers]
                        next(s for s in project.speakers if s.id == plan.replace_track_id).name = plan.replacement_name
                    # History replay validates the project and registers speaker names.
                    # Include that same change in this edge, limited to imported tracks.
                    ensure_speaker_names(SimpleNamespace(
                        project_id=project.project_id, generation_metadata=project.generation_metadata,
                        cues=plan.cues, speakers=[s for s in project.speakers if s.id in self.named_tracks]))
                    metadata = project.generation_metadata.setdefault(IMPORT_KEY, {"version": 1})
                    for key, values in (("tracks", plan.tracks), ("instances", plan.instances), ("cues", plan.cue_sources)):
                        metadata.setdefault(key, {}).update(copy.deepcopy(values))
                    order = list(project.studio_state.get("speaker_track_order", []))
                    order.extend(s.id for s in project.speakers if s.id not in order)
                    project.studio_state["speaker_track_order"] = order
                else:
                    project.cues = [cue for cue in project.cues if cue.id not in self.ids]
                    for index, cue in self.removed:
                        project.cues.insert(min(index, len(project.cues)), copy.deepcopy(cue))
                    self._count_moves(False)
                    self._restore_clock(False)
                    project.speakers = [s for s in project.speakers if s.id not in self.track_ids]
                    if plan.replace_track_id:
                        project.speakers = [copy.deepcopy(s) if s.id == plan.replace_track_id else s for s in project.speakers]
                        next(s for s in project.speakers if s.id == plan.replace_track_id).name = self.before_name
                    if self.before_imports is None:
                        project.generation_metadata.pop(IMPORT_KEY, None)
                    else:
                        project.generation_metadata[IMPORT_KEY] = copy.deepcopy(self.before_imports)
                    names = project.generation_metadata["speaker_names"]
                    entries = names["entries"]
                    for key in self.named_tracks:
                        entries.pop(key, None)
                    entries.update(copy.deepcopy(self.before_names))
                    if not entries and not self.had_entries:
                        names.pop("entries")
                    if not self.had_names and names == {"version": 1}:
                        project.generation_metadata.pop("speaker_names")
                    if self.before_order is None:
                        project.studio_state.pop("speaker_track_order", None)
                    else:
                        project.studio_state["speaker_track_order"] = copy.deepcopy(self.before_order)
        except Exception:
            self._restore_clock(not forward)
            project.cues, project.speakers = cue_backup, speaker_backup
            raise
        notify_legacy_if_unbound(project, self.changed)
        if self.tracks_changed:
            self.tracks_changed()

    def redo(self):
        self._apply(True)

    def undo(self):
        self._apply(False)
