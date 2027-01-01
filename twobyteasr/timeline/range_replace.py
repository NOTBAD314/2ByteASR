"""Undoable replacement of one recognized range (2026-10-25, 只重新识别这一段).

``recognition.range_recognition.splice_range`` says what changes; this
command applies it as one undo step: the caption list, the new captions'
evidence rows, caption receipts and archive rows, and the translations shown
for the replaced captions (cleared: they belong to the old text). Undo puts
every one of them back exactly.
"""

from __future__ import annotations

import copy

from ..projects.project_snapshot import copy_json_value
from .studio_commands import MutationOrigin, ReplaceCuesCommand


class ReplaceRangeCuesCommand(ReplaceCuesCommand):
    def __init__(self, project, plan, entry=None, changed=None, text="只重新识别这一段字幕") -> None:
        if not plan.inserted_ids:
            raise ValueError('这一段没有有效新字幕，保留原字幕')
        from ..projects.range_speakers import capture_roster
        from ..projects.studio_runtime_state import DirtyDomain
        self.additional_dirty = DirtyDomain.PROJECT_METADATA
        self._roster_before = capture_roster(project)
        self._roster_after = None
        self.outcome = {"applied": False, "error": "", "ui_error": ""}
        selection = plan.inserted_ids[0]
        super().__init__(project, plan.cues, text, changed, MutationOrigin.ASR, selection_after=selection)
        removed_ids = set(plan.removed_ids)
        removed = [cue for cue in self.before if cue.id in removed_ids]
        # A re-recognized line gets no estimated piece of the old translation.
        from .caption_translation_splice import TranslationSplice
        self._translations = TranslationSplice(project, removed, [])
        for cue in removed:
            self._translations.after[cue.id] = None
        for cue_id, record in plan.translation_records.items():
            self._translations.ids.add(cue_id)
            self._translations.before[cue_id] = None
            self._translations.before_view[cue_id] = None
            self._translations.after[cue_id] = copy.deepcopy(record)
            self._translations.after_view[cue_id] = record['text']
        self._translations.active = self._translations.active or bool(plan.translation_records)
        self._acceptance_before = copy.deepcopy(project.generation_metadata.get('transcript_acceptance'))
        self._coverage_before = copy_json_value(project.generation_metadata.get('speech_coverage'))
        self._coverage_after = None
        self._speaker_names_before = copy.deepcopy(project.generation_metadata.get('speaker_names'))
        self._recovery_metadata_before = {key:copy.deepcopy(project.generation_metadata.get(key))
            for key in ('speaker_recovery','asr_cue_states','superseded_asr_evidence','language')}
        self._evidence = ({key: copy.deepcopy(project.asr_evidence.get(key)) for key in plan.evidence},
                          copy_json_value(plan.evidence))
        from .studio_caption_timeline import KEY, independent_captions
        self._caption_key = KEY
        self._caption_state_present = KEY in project.studio_state
        self._archive_rows = copy.deepcopy(plan.archive)
        self._archive_ids = {str(row.get("id")) for row in plan.archive}
        self._archive_present = "source_archive" in (project.studio_state.get(KEY) or {})
        from ..recognition.range_recognition import initializes_timeline
        self._initialize_clock = initializes_timeline(project)
        self._clock_present = '_cue_domain' in project.render_settings
        self._old_clock = project.render_settings.get('_cue_domain')
        if independent_captions(project) or self._initialize_clock:
            state = project.studio_state.get(KEY) or {}
            instances = state.get("instances") or {}
            keys = [*plan.removed_ids, *plan.inserted_ids]
            before = {key: copy.deepcopy(instances.get(key)) for key in keys}
            after = {key: None for key in plan.removed_ids}
            after.update({key: copy.deepcopy(plan.receipts.get(key)) for key in plan.inserted_ids})
            self._merge_caption_states = (before, after)
        self._entry = copy.deepcopy(entry) if entry is not None else None
        self.plan = plan

    def _apply(self, cues, selection_override=None):
        from ..projects.range_speakers import capture_roster, restore_roster
        from ..projects.studio_runtime_state import state_for
        revision = state_for(self.project).revision
        roster = capture_roster(self.project)
        evidence = {key: copy.deepcopy(self.project.asr_evidence.get(key)) for key in self.plan.evidence}
        try:
            super()._apply(cues, selection_override)
            self.outcome.update(applied=True, error="", ui_error="")
        except Exception as exc:
            if state_for(self.project).revision != revision:
                self.outcome.update(applied=True, ui_error=str(exc))
                return
            if self._initialize_clock:
                self._set_clock(cues is self.before)
            restore_roster(self.project, roster)
            for key, value in evidence.items():
                if value is None:
                    self.project.asr_evidence.pop(key, None)
                else:
                    self.project.asr_evidence[key] = value
            self.outcome.update(applied=False, error=str(exc))
            self.setObsolete(True)

    def _set_clock(self, forward):
        if forward:
            self.project.render_settings['_cue_domain'] = 'timeline'
        elif self._clock_present:
            self.project.render_settings['_cue_domain'] = self._old_clock
        else:
            self.project.render_settings.pop('_cue_domain', None)

    def _mutate(self, cues) -> None:
        if getattr(self, "_merge_caption_states", None) is not None:
            self.project.studio_state.setdefault(self._caption_key, {"version": 1, "instances": {}})
        super()._mutate(cues)
        forward = cues is self.after
        if self._initialize_clock:
            self._set_clock(forward)
        if forward:
            if self._coverage_after is None:
                from ..recognition.speech_recovery_project import merge_project_range
                if self._coverage_before is None and getattr(self.plan, 'coverage', None):
                    self.project.generation_metadata['speech_coverage'] = copy_json_value(self.plan.coverage)
                else:
                    merge_project_range(self.project, self.plan)
                self._coverage_after = copy_json_value(self.project.generation_metadata.get('speech_coverage'))
            elif self._coverage_after:
                self.project.generation_metadata['speech_coverage'] = copy_json_value(self._coverage_after)
        elif self._coverage_before is None:
            self.project.generation_metadata.pop('speech_coverage', None)
        else:
            self.project.generation_metadata['speech_coverage'] = copy_json_value(self._coverage_before)
        from ..projects.range_speakers import (capture_roster, restore_roster,
                                               register_range_speakers, clean_range_speakers)
        if forward:
            if self._roster_after is None:
                known = {speaker.id for speaker in self.project.speakers}
                extras = [speaker for speaker in self.plan.extra_speakers if speaker.id not in known]
                # A new list: the current one may be held by the previous command.
                self.project.speakers = [*self.project.speakers, *copy.deepcopy(extras)]
                register_range_speakers(self.project, extras)
                clean_range_speakers(self.project)
                self._roster_after = capture_roster(self.project)
            else:
                restore_roster(self.project, self._roster_after)
        else:
            restore_roster(self.project, self._roster_before)
        if forward and self.plan.acceptance:
            from ..recognition.language_recovery_project import merge_acceptance
            merge_acceptance(self.project, self.plan)
        elif not forward:
            if self._acceptance_before is None:
                self.project.generation_metadata.pop('transcript_acceptance', None)
            else:
                self.project.generation_metadata['transcript_acceptance'] = copy.deepcopy(self._acceptance_before)
                from ..recognition.language_recovery_project import persist_selection_state
                persist_selection_state(self.project.generation_metadata['transcript_acceptance'])
            for key,value in self._recovery_metadata_before.items():
                if value is None:self.project.generation_metadata.pop(key,None)
                else:self.project.generation_metadata[key]=copy.deepcopy(value)
        for key, value in self._evidence[1 if forward else 0].items():
            if value is None:
                self.project.asr_evidence.pop(key, None)
            else:
                self.project.asr_evidence[key] = copy_json_value(value)
        if self._archive_rows:
            state = self.project.studio_state.setdefault(self._caption_key, {"version": 1, "instances": {}})
            archive = [row for row in state.get("source_archive") or []
                       if not (isinstance(row, dict) and str(row.get("id")) in self._archive_ids)]
            if forward:
                archive.extend(copy.deepcopy(self._archive_rows))
            if archive or forward or self._archive_present:
                state["source_archive"] = archive
            else:
                state.pop("source_archive", None)
        if self._entry is not None:
            from ..recognition.range_recognition import HISTORY_KEY
            history = [row for row in self.project.generation_metadata.get(HISTORY_KEY) or []
                       if row != self._entry]
            if forward:
                history.append(copy.deepcopy(self._entry))
            if history:
                self.project.generation_metadata[HISTORY_KEY] = history
            else:
                self.project.generation_metadata.pop(HISTORY_KEY, None)
        if not forward and not self._caption_state_present:
            state = self.project.studio_state.get(self._caption_key) or {}
            if not state.get('instances') and not state.get('source_archive'):
                self.project.studio_state.pop(self._caption_key, None)
