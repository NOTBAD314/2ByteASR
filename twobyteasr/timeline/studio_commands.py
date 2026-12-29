"""QUndoStack commands for all mutable Subtitle Studio project operations."""

from __future__ import annotations

import bisect
import copy
import marshal
import uuid
from enum import Enum
from typing import Callable, Iterable, Mapping

from PySide6.QtGui import QUndoCommand

from ..projects.studio_project import StudioCue, StudioSpeaker, SubtitleProject
from ..projects.studio_runtime_state import DirtyDomain, state_for


ChangedCallback = Callable[[], None]


def _field_domains(fields: Iterable[str]) -> DirtyDomain:
    names = {str(item) for item in fields}
    dirty = DirtyDomain.AUTOSAVE
    if names & {"start_ms", "end_ms", "speaker_id"}:
        dirty |= (
            DirtyDomain.CUE_TIMING
            | DirtyDomain.TIMELINE_INDEX
            | DirtyDomain.TIMELINE_PIXELS
            | DirtyDomain.NATIVE_SUBTITLE
            | DirtyDomain.QC
        )
    if names & {"text", "original_text", "raw_ass_override"}:
        dirty |= (
            DirtyDomain.CUE_CONTENT
            | DirtyDomain.TIMELINE_PIXELS
            | DirtyDomain.NATIVE_SUBTITLE
            | DirtyDomain.ADVANCED_PREVIEW
            | DirtyDomain.QC
        )
    if names & {
        "style_id", "base_preset_id", "effect_id", "appearance_override",
        "appearance_generation", "transform",
    }:
        dirty |= (
            DirtyDomain.CUE_STYLE
            | DirtyDomain.TIMELINE_PIXELS
            | DirtyDomain.NATIVE_SUBTITLE
            | DirtyDomain.ADVANCED_PREVIEW
            | DirtyDomain.TRANSFORM
        )
    return dirty


def _commit_mutation(
    project: SubtitleProject,
    *,
    action_id: str,
    dirty: DirtyDomain,
    cue_ids: Iterable[str],
    mutate: Callable[[], None] | None = None,
    changed: ChangedCallback | None,
    selection_after: str | None = None,
    snapshot_cues: bool = True,
    sync_caption_words: bool = True,
    studio_state_keys: Iterable[str] | None = None,
    generation_metadata_keys: Iterable[str] = (),
    replace_state_keys: Iterable[str] = (),
    prepared_geometry: dict | None = None,
    local_caption_state: bool = False,
    identified_splice: bool = False,
    entries_replaced: bool = False,
    moved_from: Mapping[str, tuple[int, int]] | None = None,
) -> None:
    """``moved_from``: the intervals this step takes its captions from, as the command itself set them.

    By now a caption may show less: it gave way to the next speaker when the last step
    was committed. A move measured from what is shown would pass for a trim, and the
    word times would stay behind."""
    if (mutate is None) == (prepared_geometry is None):
        raise ValueError("supply one mutation or one prepared geometry patch")
    if project.render_settings.get('_cue_domain') == 'timeline' and dirty & DirtyDomain.CUE_TIMING:
        dirty |= DirtyDomain.PROJECT_METADATA
    state = state_for(project)
    if getattr(project, '_caption_preview_active', False):
        dirty &= ~DirtyDomain.AUTOSAVE
        action_id = 'caption_editor_preview'
    from ..subtitle_rules.current_issues import legacy_review_inputs, LEGACY_INPUTS
    legacy_inputs=legacy_review_inputs(project)
    target_ids = tuple(str(item) for item in cue_ids if str(item))
    target_id_set = set(target_ids)
    # A command that names no caption (a display setting) leaves the caption list alone.
    capture_ranges = bool(target_ids) and (sync_caption_words or bool(dirty & (
        DirtyDomain.CUE_TIMING | DirtyDomain.CUE_MODEL | DirtyDomain.TIMELINE_INDEX)))
    before_ranges = {
        cue.id: (int(cue.start_ms), int(cue.end_ms))
        for cue in project.cues
        if cue.id in target_id_set
    } if capture_ranges else {}
    with state.transaction(
        project,
        action_id=action_id,
        dirty=dirty,
        affected_cue_ids=target_ids,
        selection_after=selection_after,
        snapshot_cues=snapshot_cues,
        studio_state_keys=(None if studio_state_keys is None else (*studio_state_keys,LEGACY_INPUTS)),
        generation_metadata_keys=generation_metadata_keys,
        replace_state_keys=(("caption_timeline","term_word_overrides","manual_caption_text")
                            if local_caption_state else replace_state_keys),
    ) as transaction:
        if identified_splice and getattr(transaction,"_parent",None) is None:
            transaction.identified_splice=True
        if local_caption_state and getattr(transaction,"_parent",None) is None:
            transaction.local_caption_state = True
        if local_caption_state and dirty & DirtyDomain.PROJECT_METADATA:
            # The rollback snapshot owns the previous top-level values. Only
            # touched word lists can be mutated in place by a timing edit.
            for key in ("caption_timeline","term_word_overrides","manual_caption_text"):
                if key not in (studio_state_keys or ()) or key not in project.studio_state: continue
                old = project.studio_state[key]
                if not isinstance(old,dict): continue
                copy_map = dict(old)
                if key=="caption_timeline":
                    if "instances" in old: copy_map["instances"] = dict(old["instances"])
                    entries = copy_map.get("instances",{})
                else: entries=copy_map
                # A splice exchanges whole entries and edits none in place: nothing to copy
                # (a deleted track copied the word evidence of every caption it removed).
                for cid in () if entries_replaced else target_id_set:
                    if cid in entries: entries[cid] = copy.deepcopy(entries[cid])
                project.studio_state[key] = copy_map
        if legacy_inputs and LEGACY_INPUTS not in project.studio_state:
            # Preserve what old confirmations actually reviewed, before any
            # edit updates the legacy manual-text map. History is not deleted.
            project.studio_state[LEGACY_INPUTS]={key:list(value) for key,value in legacy_inputs.items()}
        if prepared_geometry is not None:
            transaction.apply_prepared_geometry(prepared_geometry)
        elif mutate is not None:
            mutate()
        after_ranges = {
            cue.id: (int(cue.start_ms), int(cue.end_ms))
            for cue in project.cues
            if cue.id in target_id_set
        } if capture_ranges else {}
        from .studio_caption_timeline import independent_captions, sync_caption_interval_words
        if sync_caption_words and before_ranges and independent_captions(project):
            origins = {**before_ranges, **(moved_from or {})}
            for cue in project.cues:
                if cue.id in before_ranges and cue.id in after_ranges and origins[cue.id] != after_ranges[cue.id]:
                    sync_caption_interval_words(project, cue, origins[cue.id])
        transaction.mark_dirty(
            DirtyDomain.NONE,
            ranges=(*before_ranges.values(), *after_ranges.values()),
        )
    if changed is not None and not state.has_subscribers:
        changed()


class MutationOrigin(str, Enum):
    USER_EDIT = "user_edit"
    SEARCH_REPLACE = "search_replace"
    MODEL_ADOPTION = "model_adoption"
    SAFE_FIX = "safe_fix"
    ASR = "asr"
    LLM = "llm"
    IMPORT = "import"
    SYSTEM = "system"


# Only human text edits feed glossary learning; AI/SAFE_FIX/IMPORT/SYSTEM must
# never be recorded as manual corrections.
LEARNABLE_TEXT_ORIGINS = {MutationOrigin.USER_EDIT, MutationOrigin.SEARCH_REPLACE}

# (command, undone) -> None. Called after a learnable text mutation was really
# applied (redo) or reverted (undo), so learning evidence can follow undo/redo.
TextLearningObserver = Callable[[QUndoCommand, bool], None]


def cue_by_id(project: SubtitleProject, cue_id: str) -> StudioCue:
    """按 id 取 cue；剪辑模式下派生 id（"源id#段id"）解析回源 cue。

    命令因此始终作用于源数据（project.cues 全集），投影在事务重建时
    刷新——生成/返回剪辑不再触碰字幕，人工编辑天然跨视图保留。
    """
    from .studio_edit_sequence import source_cue_id_of

    if project.render_settings.get('_cue_domain') == 'timeline':
        for cue in project.cues:
            if cue.id == cue_id:
                return cue
    resolved = source_cue_id_of(str(cue_id))
    for cue in project.cues:
        if cue.id == resolved:
            return cue
    raise KeyError(f"cue not found: {cue_id}")


def seal_undo_merge(stack) -> None:
    """Keep the next pushed command its own undo step.

    ``SetCueFieldsCommand`` merges consecutive text edits of one caption into
    one step. The caption list editor (2026-12-09) seals that run when it
    commits a caption, so every caption it commits stays a separate step even
    when the same caption is edited again right after.
    """
    try:
        index = int(stack.index())
        command = stack.command(index - 1) if index > 0 else None
    except (AttributeError, RuntimeError, TypeError):
        return
    if command is not None:
        command._merge_sealed = True


_INTERVAL_FIELDS = frozenset(('start_ms', 'end_ms', 'speaker_id', 'id'))
_TIME_FIELDS = frozenset(('start_ms', 'end_ms'))


def _handoff_marks(cues: Iterable[StudioCue]) -> dict[str, dict]:
    """The notes of the captions that give way to the next speaker, before a timing edit.

    The note holds the full length. Committing the edit writes a new one from the
    edited interval, so undo has to put the first one back together with the interval."""
    return {cue.id: copy.deepcopy(mark) for cue in cues if (mark := cue.transform.get('display_handoff'))}


def _put_back_handoff(cue: StudioCue, marks: Mapping[str, dict]) -> None:
    mark = marks.get(cue.id)
    if cue.transform.get('display_handoff') == mark:
        return
    cue.transform = {key: value for key, value in cue.transform.items() if key != 'display_handoff'}
    if mark:
        cue.transform['display_handoff'] = copy.deepcopy(mark)


class SetCueFieldsCommand(QUndoCommand):
    def __init__(
        self,
        project: SubtitleProject,
        cue_id: str,
        changes: Mapping[str, object],
        text: str,
        changed: ChangedCallback | None = None,
        origin: MutationOrigin = MutationOrigin.USER_EDIT,
        learning_observer: TextLearningObserver | None = None,
        learning_meta: Mapping[str, object] | None = None,
        end_mark: bool | None = None,
    ) -> None:
        super().__init__(text)
        self.project = project
        self.cue_id = str(cue_id)
        from ..subtitle_rules.current_issues import legacy_review_inputs
        legacy_review_inputs(project)
        from .studio_edit_sequence import map_timing_to_source, source_cue_id_of
        self.source_cue_id = source_cue_id_of(self.cue_id)
        from .managed_caption_fields import managed_root
        if managed_root(project) is not None and not _INTERVAL_FIELDS & set(changes):
            from ..projects.document_read import read_cue_by_id
            cue = read_cue_by_id(project, self.cue_id)
        else:
            cue = cue_by_id(project, self.cue_id)
        if project.render_settings.get('_cue_domain') == 'timeline':
            self.source_cue_id = cue.id
        # 剪辑模式下 UI 提交的是序列域时间；映射回源域（裁边 cue 无法
        # 无损映射时忽略计时改动，其余字段照常）。identity 序列零变化。
        if {"start_ms", "end_ms"} & set(changes):
            start = int(changes.get("start_ms", cue.start_ms))
            end = int(changes.get("end_ms", cue.end_ms))
            mapped = map_timing_to_source(project, cue, start, end)
            if mapped is None:
                changes = {k: v for k, v in changes.items() if k not in {"start_ms", "end_ms"}}
            else:
                changes = dict(changes)
                if "start_ms" in changes:
                    changes["start_ms"] = mapped[0]
                if "end_ms" in changes:
                    changes["end_ms"] = mapped[1]
        if (MutationOrigin(origin) in {MutationOrigin.MODEL_ADOPTION, MutationOrigin.ASR, MutationOrigin.LLM, MutationOrigin.SAFE_FIX}
                and 'text' in changes):
            from ..subtitle_rules.machine_text_policy import machine_text_allowed
            if not machine_text_allowed(cue.text, changes['text']):
                from ..subtitle_rules.studio_qc import selectable_firered_readings
                if (origin != MutationOrigin.MODEL_ADOPTION or changes['text'] not in
                        {text for _, text in selectable_firered_readings(project, cue)}):
                    raise ValueError('机器建议不得删除原文代称与口语表达')
        self._coalesce_text = MutationOrigin(origin) != MutationOrigin.MODEL_ADOPTION and (
            set(changes) == {'text'} or ('text' in changes and text == '编辑字幕与局部格式'))
        self._alignment_marker_only = False
        authored = 'text' in changes and MutationOrigin(origin) in LEARNABLE_TEXT_ORIGINS
        if authored and str(changes['text']) == cue.text:
            from ..subtitle_rules.punctuation_style import punctuation_epoch
            if (cue.appearance_override or {}).get('manual_punctuation_epoch') != punctuation_epoch(project.studio_state):
                changes = dict(changes,appearance_override=dict(cue.appearance_override or {},
                                    manual_punctuation_epoch=punctuation_epoch(project.studio_state)))
        if 'text' in changes and str(changes['text']) != cue.text:
            from ..caption_style.text_marks import remapped_override
            plain_text = set(changes) == {'text'}
            changes = dict(changes)
            override = copy.deepcopy(changes['appearance_override']) if 'appearance_override' in changes else remapped_override(cue, str(changes['text']))
            if plain_text:
                self._alignment_marker_only = override == cue.appearance_override
            if MutationOrigin(origin) in LEARNABLE_TEXT_ORIGINS:
                from ..subtitle_rules.punctuation_style import punctuation_epoch
                override['manual_punctuation_epoch'] = punctuation_epoch(project.studio_state)
            override['text_alignment'] = {'text': str(changes['text']), 'status': 'needs_alignment'}
            changes['appearance_override'] = override
        from ..subtitle_rules.punctuation_style import NO_END_MARK_KEY, cue_end_mark
        if end_mark is not None and bool(end_mark) != cue_end_mark(cue):
            # 添加标点: the user deleted (or typed back) this caption's final mark.
            override = dict(changes['appearance_override'] if 'appearance_override' in changes
                            else copy.deepcopy(dict(cue.appearance_override or {})))
            if end_mark:
                override.pop(NO_END_MARK_KEY, None)
            else:
                override[NO_END_MARK_KEY] = True
            changes = dict(changes, appearance_override=override)
            self._alignment_marker_only = False
        self.before = {key: copy.deepcopy(getattr(cue, key)) for key in changes}
        self.after = {key: copy.deepcopy(value) for key, value in changes.items()}
        self._retimed = bool(_TIME_FIELDS & set(changes))
        self._handoffs = _handoff_marks((cue,)) if self._retimed else {}
        self._intervals = tuple((int(values.get('start_ms', cue.start_ms)), int(values.get('end_ms', cue.end_ms)))
                                for values in (self.before, self.after)) if self._retimed else ()
        self.changed = changed
        self.origin = MutationOrigin(origin)
        self.learning_observer = learning_observer
        self.learning_meta = dict(learning_meta) if learning_meta else None
        self._manual_before = project.studio_state.get('manual_caption_text', {}).get(self.source_cue_id)
        self._manual_container_present = 'manual_caption_text' in project.studio_state

    def _manual_texts(self, values):
        """``manual_caption_text`` after these values; None when the container goes away."""
        manual = dict(self.project.studio_state.get('manual_caption_text') or {})
        if self.origin in {MutationOrigin.USER_EDIT, MutationOrigin.MODEL_ADOPTION, MutationOrigin.SEARCH_REPLACE}:
            if values is not self.before:
                manual[self.source_cue_id] = str(values['text'])
            elif self._manual_before is None:
                manual.pop(self.source_cue_id, None)
            else:
                manual[self.source_cue_id] = self._manual_before
            if values is self.before and not manual and not self._manual_container_present:
                return None
        return manual

    def _apply_managed(self, values, dirty) -> bool:
        """The same edit as one replaced row; False when this project needs the ordinary transaction."""
        from .caption_revision import editable
        from .managed_caption_fields import commit_fields, managed_root, reviewed_inputs
        if _INTERVAL_FIELDS & values.keys() or values.keys() - StudioCue.__dataclass_fields__.keys():
            return False
        root = managed_root(self.project)
        row = root.tree.get_by_id(self.source_cue_id) if root is not None else None
        fields = self.project.studio_state if row is not None else {}
        if row is None or ('text' in values and self.origin in {MutationOrigin.ASR, MutationOrigin.LLM}
                           and self.source_cue_id in (fields.get('manual_caption_text') or {})):
            return False
        state = reviewed_inputs(self.project)
        if 'text' in values:
            state['manual_caption_text'] = self._manual_texts(values)
        cue = editable(row)
        for key, value in values.items():
            setattr(cue, key, copy.deepcopy(value))
        if values.keys() & {"style_id", "base_preset_id", "effect_id", "appearance_override"}:
            cue.appearance_generation = int(cue.appearance_generation) + 1
        runtime = commit_fields(self.project, root, cue, 'fields', action_id=self.text(), dirty=dirty, state=state)
        if self.changed is not None and not runtime.has_subscribers:
            self.changed()
        return True

    def _apply(self, values: Mapping[str, object]) -> None:
        text_applied = False

        def mutate() -> None:
            nonlocal text_applied
            cue = cue_by_id(self.project, self.cue_id)
            if 'text' in values:
                manual = self.project.studio_state.setdefault('manual_caption_text', {})
                if self.origin in {MutationOrigin.ASR, MutationOrigin.LLM} and self.source_cue_id in manual:
                    return
                if self.origin in {MutationOrigin.USER_EDIT, MutationOrigin.MODEL_ADOPTION, MutationOrigin.SEARCH_REPLACE}:
                    if values is self.before:
                        if self._manual_before is None: manual.pop(self.source_cue_id, None)
                        else: manual[self.source_cue_id] = self._manual_before
                        if not manual and not self._manual_container_present:
                            self.project.studio_state.pop('manual_caption_text', None)
                    else: manual[self.source_cue_id] = str(values['text'])
                text_applied = True
            appearance_changed = bool(
                set(values)
                & {"style_id", "base_preset_id", "effect_id", "appearance_override"}
            )
            for key, value in values.items():
                if key not in StudioCue.__dataclass_fields__:
                    raise AttributeError(key)
                setattr(cue, key, copy.deepcopy(value))
            if self._retimed and values is self.before:
                _put_back_handoff(cue, self._handoffs)
            if appearance_changed:
                cue.appearance_generation = int(cue.appearance_generation) + 1

        dirty = _field_domains(values)
        if self._alignment_marker_only:
            # The text still invalidates the render, timing evidence and QC.
            # Its alignment marker is independent of authored layer styling.
            dirty &= ~(DirtyDomain.CUE_STYLE | DirtyDomain.TRANSFORM)
        if self._apply_managed(values, dirty):
            text_applied = 'text' in values
        else:
            _commit_mutation(
                self.project,
                action_id=self.text(),
                dirty=dirty,
                cue_ids=(self.cue_id if self.project.render_settings.get('_cue_domain') == 'timeline' else self.source_cue_id,),
                mutate=mutate,
                changed=self.changed, local_caption_state=True, studio_state_keys=(("caption_timeline","manual_caption_text","term_word_overrides") if dirty & DirtyDomain.CUE_TIMING else ("manual_caption_text",)),
                moved_from=({self.source_cue_id: self._intervals[1 if values is self.before else 0]}
                            if self._retimed else None),
            )
        if (
            text_applied
            and 'text' in values
            and self.learning_observer is not None
            and self.origin in LEARNABLE_TEXT_ORIGINS
        ):
            try:
                self.learning_observer(self, values is self.before)
            except Exception:
                pass

    def redo(self) -> None:
        self._apply(self.after)

    def undo(self) -> None:
        self._apply(self.before)

    def mergeWith(self, other: QUndoCommand) -> bool:
        if not isinstance(other, SetCueFieldsCommand) or getattr(self, '_merge_sealed', False):
            return False
        if (
            self.cue_id != other.cue_id
            or set(self.after) != set(other.after)
            or self.origin != other.origin
        ):
            return False
        if not self._coalesce_text or not other._coalesce_text:
            return False
        self.after = copy.deepcopy(other.after)
        self._intervals = self._intervals[:1] + other._intervals[1:]
        self._alignment_marker_only = self._alignment_marker_only and other._alignment_marker_only
        return True

    def id(self) -> int:
        return 0x2B17 if self._coalesce_text else -1


class AdoptReviewCandidateCommand(SetCueFieldsCommand):
    """Adopt candidate text and resolve the review issue as one Undo step."""

    def __init__(
        self,
        project: SubtitleProject,
        cue_id: str,
        value: str,
        resolved_at: str,
        changed: ChangedCallback | None = None,
        *,
        command_text: str = "采用审核候选",
        origin: MutationOrigin = MutationOrigin.MODEL_ADOPTION,
        text_applied: Callable[[str], None] | None = None,
        resolve_review: bool = True,
    ) -> None:
        super().__init__(
            project,
            cue_id,
            {"text": str(value)},
            command_text,
            changed,
            origin,
        )
        self._resolved_at = str(resolved_at)
        self._text_applied = text_applied
        self._resolve_review = bool(resolve_review)
        statuses = project.studio_state.get("cue_statuses", {})
        confirmations = project.studio_state.get("review_confirmations", {})
        self._before_status = statuses.get(str(cue_id)) if isinstance(statuses, dict) else None
        self._had_status = isinstance(statuses, dict) and str(cue_id) in statuses
        self._before_confirmation = confirmations.get(str(cue_id)) if isinstance(confirmations, dict) else None
        self._had_confirmation = isinstance(confirmations, dict) and str(cue_id) in confirmations

    def _set_resolved(self) -> None:
        statuses = self.project.studio_state.setdefault("cue_statuses", {})
        confirmations = self.project.studio_state.setdefault("review_confirmations", {})
        if isinstance(statuses, dict) and isinstance(confirmations, dict):
            statuses[self.cue_id] = "done"
            confirmations[self.cue_id] = self._resolved_at

    def _restore_review_state(self) -> None:
        statuses = self.project.studio_state.setdefault("cue_statuses", {})
        confirmations = self.project.studio_state.setdefault("review_confirmations", {})
        if isinstance(statuses, dict):
            if self._had_status:
                statuses[self.cue_id] = self._before_status
            else:
                statuses.pop(self.cue_id, None)
        if isinstance(confirmations, dict):
            if self._had_confirmation:
                confirmations[self.cue_id] = self._before_confirmation
            else:
                confirmations.pop(self.cue_id, None)

    def redo(self) -> None:
        if self._resolve_review:
            self._set_resolved()
        super().redo()
        if self._text_applied is not None:
            self._text_applied(str(self.after["text"]))

    def undo(self) -> None:
        if self._resolve_review:
            self._restore_review_state()
        super().undo()
        if self._text_applied is not None:
            self._text_applied(str(self.before["text"]))

    def id(self) -> int:
        return -1


class SetCueTranslationCommand(QUndoCommand):
    """Edit optional bilingual text without changing the project schema."""

    def __init__(
        self,
        project: SubtitleProject,
        cue_id: str,
        value: str,
        changed: ChangedCallback | None = None,
    ) -> None:
        super().__init__("Edit translation")
        self.project = project
        self.cue_id = str(cue_id)
        translations = project.generation_metadata.get("translations", {})
        if not isinstance(translations, dict):
            translations = {}
        self.before = str(translations.get(self.cue_id, "") or "")
        self.after = str(value or "")
        self.changed = changed

    def _apply(self, value: str) -> None:
        def mutate() -> None:
            translations = self.project.generation_metadata.setdefault("translations", {})
            if not isinstance(translations, dict):
                translations = {}
                self.project.generation_metadata["translations"] = translations
            if value:
                translations[self.cue_id] = value
            else:
                translations.pop(self.cue_id, None)

        _commit_mutation(
            self.project,
            action_id=self.text(),
            dirty=(
                DirtyDomain.CUE_CONTENT
                | DirtyDomain.TIMELINE_PIXELS
                | DirtyDomain.NATIVE_SUBTITLE
                | DirtyDomain.QC
                | DirtyDomain.AUTOSAVE
                # The render snapshot reads translations again only for this domain.
                | DirtyDomain.PROJECT_METADATA
            ),
            cue_ids=(self.cue_id,),
            mutate=mutate,
            changed=self.changed,
            studio_state_keys=(),
            generation_metadata_keys=("translations",),
        )

    def redo(self) -> None:
        self._apply(self.after)

    def undo(self) -> None:
        self._apply(self.before)

    def mergeWith(self, other: QUndoCommand) -> bool:
        if (not isinstance(other, SetCueTranslationCommand) or self.cue_id != other.cue_id
                or getattr(self, '_merge_sealed', False)):
            return False
        self.after = other.after
        return True

    def id(self) -> int:
        return 0x2B18


class ReplaceCuesCommand(QUndoCommand):
    def __init__(
        self,
        project: SubtitleProject,
        replacement: Iterable[StudioCue],
        text: str,
        changed: ChangedCallback | None = None,
        origin: MutationOrigin = MutationOrigin.SYSTEM,
        selection_after: str | None = None,
    ) -> None:
        super().__init__(text)
        self.project = project
        # Delta undo (2026-12-06): ``before`` / ``after`` keep both orders but
        # own private copies of only the rows that differ. Every other entry
        # is the project's cue object, used as an id placeholder -- see
        # ``cue_delta``. Read their ids freely; read values only from rows the
        # command changed (``_delta.private_rows``).
        from .cue_delta import CueListDelta
        self._delta = CueListDelta(project.cues, replacement)
        self.before = self._delta.before
        self.after = self._delta.after
        from .caption_translation_splice import TranslationSplice
        changed_before = self._delta.private_rows(self.before)
        changed_after = self._delta.private_rows(self.after)
        before_by_id = {c.id:c for c in changed_before}
        from ..caption_style.text_marks import remapped_override
        for cue in changed_after:
            old=before_by_id.get(cue.id)
            if old is not None and old.text!=cue.text and old.appearance_override==cue.appearance_override:
                cue.appearance_override=remapped_override(old,cue.text)
        after_by_id = {c.id:c for c in changed_after}
        removed = [c for c in changed_before if c.id not in after_by_id or c.text != after_by_id[c.id].text]
        inserted = [c for c in changed_after if c.id not in before_by_id or c.text != before_by_id[c.id].text]
        self._translations = TranslationSplice(project, removed, inserted)
        self.changed = changed
        self.origin = MutationOrigin(origin)
        self._selection_before = state_for(project).selected_cue_id
        self._selection_after = selection_after

        self._translation_states = None
        self._hand_typed = None

    def _apply(self, cues: list[StudioCue], selection_override: str | None = None) -> None:
        delta = self._delta if self._delta.owns(cues) else None
        if delta is not None:
            affected = delta.affected(cues, self.project.cues)
            after = {cue.id for cue in cues}
        else:
            before = {cue.id: cue for cue in self.project.cues}
            after = {cue.id: cue for cue in cues}
            affected = {
                cue_id for cue_id in set(before) | set(after)
                if before.get(cue_id) != after.get(cue_id)
            }
        state = state_for(self.project)
        selection_after = state.selected_cue_id if selection_override is None else selection_override
        if selection_after and selection_after not in after:
            before_order = [cue.id for cue in self.project.cues]
            old_index = (
                before_order.index(selection_after)
                if selection_after in before_order
                else 0
            )
            replacement_order = [cue.id for cue in cues]
            selection_after = (
                replacement_order[min(old_index, len(replacement_order) - 1)]
                if replacement_order
                else ""
            )
        dirty = (
            DirtyDomain.CUE_MODEL
            | DirtyDomain.CUE_CONTENT
            | DirtyDomain.CUE_TIMING
            | DirtyDomain.TIMELINE_INDEX
            | DirtyDomain.TIMELINE_PIXELS
            | DirtyDomain.NATIVE_SUBTITLE
            | DirtyDomain.QC
            | DirtyDomain.AUTOSAVE
            | getattr(self, "additional_dirty", DirtyDomain.NONE)
        )
        if delta is None:
            _commit_mutation(
                self.project, action_id=self.text(), dirty=dirty, cue_ids=affected,
                mutate=lambda: self._mutate(cues), changed=self.changed,
                selection_after=selection_after,
            )
            return
        # The command builds a new list and leaves the previous one intact,
        # so it owns rollback: no full-list snapshot inside the transaction.
        from .cue_delta import owned_cue_rollback
        left = delta.private_rows(self.before if cues is self.after else self.after)
        with owned_cue_rollback(self.project, delta):
            _commit_mutation(
                self.project, action_id=self.text(), dirty=dirty, cue_ids=affected,
                mutate=lambda: self._mutate(cues), changed=self.changed,
                selection_after=selection_after, snapshot_cues=False,
                moved_from={cue.id: (cue.start_ms, cue.end_ms) for cue in left},
            )

    def _mutate(self, cues: list[StudioCue]) -> None:
        if self._delta.owns(cues):
            self.project.cues = self._delta.materialize(cues, self.project.cues)
        else:
            self.project.cues = copy.deepcopy(cues)
        states = getattr(self, '_translation_states', None)
        if states is not None:
            from ..subtitle_rules.subtitle_translation import restore_snapshot
            restore_snapshot(self.project, states[1 if cues is self.after else 0])
        else:
            self._translations.apply(self.project, cues is self.after)
        receipts = getattr(self, '_merge_caption_states', None)
        if receipts is not None and receipts[1 if cues is self.after else 0] is not None:
            from .studio_caption_timeline import KEY
            live = self.project.studio_state[KEY].setdefault('instances', {})
            for key, value in receipts[1 if cues is self.after else 0].items():
                if value is None: live.pop(key, None)
                else: live[key] = copy.deepcopy(value)
        if self._hand_typed is not None:
            self._hand_typed.apply(self.project, cues is self.after)

    def redo(self) -> None:
        self._apply(self.after, self._selection_after)

    def undo(self) -> None:
        self._apply(self.before, self._selection_before if self._selection_after is not None else None)


class CleanupCuesCommand(ReplaceCuesCommand):
    """One validated cleanup, one state revision and one undo/redo notification."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # QUndoStack owns/deletes the C++ command after push, including obsolete
        # failed commands. Callers retain this plain receipt, never a Qt handle.
        self.outcome = {"applied": False, "error": None}

    def _apply(self, cues, selection_override=None):
        state = state_for(self.project)
        from contextlib import nullcontext
        from .cue_delta import owned_cue_rollback
        owned = self._delta.owns(cues)
        # Handoff reconciliation and validation run when this outer
        # transaction commits, so the rollback/adoption scope lives here.
        guard = owned_cue_rollback(self.project, self._delta) if owned else nullcontext()
        with guard, state.transaction(
            self.project, action_id="caption_cleanup",
            dirty=(DirtyDomain.CUE_MODEL | DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING
                   | DirtyDomain.PROJECT_METADATA | DirtyDomain.ADVANCED_PREVIEW),
            affected_cue_ids=(cue.id for cue in (*self.before, *self.after)),
            snapshot_cues=not owned,
        ):
            super()._apply(cues, selection_override)

    def redo(self):
        self.outcome.update(applied=False, error=None)
        try:
            self._apply(self.after, self._selection_after)
        except Exception as exc:
            # PySide's virtual redo boundary can swallow a Python exception.
            # The existing transaction already restored the project; marking
            # this push obsolete prevents a phantom undo entry after failure.
            self.outcome["error"] = exc
            self.setObsolete(True)
            return
        self.outcome["applied"] = True

    def undo(self):
        self._apply(self.before, self._selection_before if self._selection_after is not None else None)
        self.outcome["applied"] = False


class SpliceCuesCommand(QUndoCommand):
    """Store only affected cues for a contiguous splice or sparse deletion.

    The ReplaceCuesCommand path deep-copies the entire cue list three times
    (helper replacement, ``__init__`` before/after, ``_apply``) plus a fourth
    full-list snapshot inside the state transaction — measured 60-110ms of
    GUI-thread time per razor/merge click on a ~1000-cue project. This command
    stores private copies of only the removed and inserted cues. Snapshot
    isolation still holds: the project never shares cue objects with command
    storage, and every inserted cue is validated (id uniqueness + timing)
    before the splice so the no-snapshot transaction cannot fail after the
    list has been mutated.

    A subclass that changes more in the same step (a deleted track also removes its
    speaker) sets ``also(forward)``, run inside the transaction after the splice, with
    ``also_dirty``, ``also_cue_ids``, ``also_state_keys`` and ``also_generation_keys``.
    """
    also = None
    also_dirty = DirtyDomain.NONE
    also_cue_ids = frozenset()
    also_state_keys = ()
    also_generation_keys = ()

    def __init__(
        self,
        project: SubtitleProject,
        index: int,
        removed_count: int,
        inserted: Iterable[StudioCue],
        text: str,
        changed: ChangedCallback | None = None,
        origin: MutationOrigin = MutationOrigin.SYSTEM,
        selection_after: str | None = None,
        removed_positions: Iterable[int] | None = None,
        translation_stamp=None,
    ) -> None:
        super().__init__(text)
        self.project = project
        self.index = int(index)
        self.removed_count = int(removed_count)
        self._sparse_positions = tuple(removed_positions) if removed_positions is not None else None
        positions = set(self._sparse_positions) if self._sparse_positions is not None else set(
            range(self.index, self.index+self.removed_count))
        self._before_cues = [
            copy.deepcopy(project.cues[i]) for i in sorted(positions) if 0<=i<len(project.cues)
        ]
        self._after_cues = [copy.deepcopy(cue) for cue in inserted]
        runtime=state_for(project)
        self._entity_epochs_before={cue.id:runtime.entity_epochs.get(cue.id,0) for cue in self._before_cues}
        runtime.entity_epoch_sequence+=1
        self._entity_epoch_after=runtime.entity_epoch_sequence
        self._translations=None
        if self._after_cues or project.generation_metadata.get('translations') or project.generation_metadata.get('translation_records'):
            from .caption_translation_splice import TranslationSplice
            self._translations=TranslationSplice(project,self._before_cues,self._after_cues,stamp=translation_stamp)
        from .studio_caption_timeline import caption_replacement_receipts
        self._caption_before, self._caption_after = caption_replacement_receipts(project, self._before_cues, self._after_cues)
        from .hand_typed import HandedOn, families
        self._hand_typed = HandedOn(project, families(self._before_cues, self._after_cues))
        self.changed = changed
        self.origin = MutationOrigin(origin)
        self._selection_before = state_for(project).selected_cue_id
        self._selection_after = selection_after
        for cue in self._before_cues + self._after_cues:
            cue.validate()
        surviving_ids = {
            cue.id for position, cue in enumerate(project.cues)
            if position not in positions
        } if self._after_cues else set()
        inserted_ids = [cue.id for cue in self._after_cues]
        duplicates = surviving_ids.intersection(inserted_ids)
        if len(inserted_ids) != len(set(inserted_ids)):
            duplicates.update(
                {cue_id for cue_id in inserted_ids if inserted_ids.count(cue_id) > 1}
            )
        if duplicates:
            raise ValueError(f"duplicate cue id in splice: {', '.join(sorted(duplicates))}")

    def _apply(self, replacing_count: int, inserted_source: list[StudioCue], caption_receipts=None,
               selection_override: str | None = None) -> None:
        start = self.index
        inserted = [copy.deepcopy(cue) for cue in inserted_source]
        after_ids = {cue.id for cue in inserted}
        sparse = self._sparse_positions is not None
        if sparse:
            removed_ids = {c.id for c in (self._before_cues if inserted_source is self._after_cues else self._after_cues)}
        else:
            removed_ids = {cue.id for cue in self.project.cues[start:start + replacing_count]}
        affected = removed_ids | after_ids
        state = state_for(self.project)
        selection_after = state.selected_cue_id if selection_override is None else selection_override
        surviving_ids = {cue.id for cue in self.project.cues if cue.id not in removed_ids}
        if selection_after and selection_after not in after_ids | surviving_ids:
            if selection_after in removed_ids and inserted:
                # The selected cue was split/merged away: keep the user on
                # the new result so ripple merges and repeated razors keep
                # their working context.
                selection_after = inserted[0].id
            else:
                before_order = [cue.id for cue in self.project.cues]
                if selection_after in before_order:
                    old_index = before_order.index(selection_after)
                    following = [
                        cue.id for cue in self.project.cues if cue.id not in removed_ids
                    ]
                    following[start:start] = [cue.id for cue in inserted]
                    selection_after = (
                        following[min(old_index, len(following) - 1)]
                        if following
                        else ""
                    )
                else:
                    selection_after = next(iter(after_ids), "")

        def mutate() -> None:
            if sparse:
                self.project.cues = [cue for cue in self.project.cues if cue.id not in removed_ids]
                for position, cue in zip(self._sparse_positions, inserted):
                    self.project.cues.insert(min(position,len(self.project.cues)), cue)
            else:
                self.project.cues[start:start + replacing_count] = inserted
            # A split/merge/delete can retain an ID. Existing drafts must not
            # mistake that new entity lifetime for a harmless object rebuild.
            for cue_id in affected:
                epoch=(self._entity_epoch_after if inserted_source is self._after_cues
                       else self._entity_epochs_before.get(cue_id,0)) if cue_id in after_ids else 0
                if epoch:state.entity_epochs[cue_id]=epoch
                else:state.entity_epochs.pop(cue_id,None)
            states = getattr(self, '_translation_states', None)
            if states is not None:
                from ..subtitle_rules.subtitle_translation import restore_snapshot
                restore_snapshot(self.project, states[1 if inserted_source is self._after_cues else 0])
            elif self._translations is not None:
                self._translations.apply(self.project, inserted_source is self._after_cues)
            if caption_receipts is not None:
                from .studio_caption_timeline import KEY
                receipts=self.project.studio_state[KEY].setdefault('instances', {})
                for key,value in caption_receipts.items():
                    if value is None:receipts.pop(key,None)
                    else:receipts[key]=copy.deepcopy(value)
            self._hand_typed.apply(self.project, inserted_source is self._after_cues)
            if self.also is not None:
                self.also(inserted_source is self._after_cues)

        _commit_mutation(
            self.project,
            action_id=self.text(),
            dirty=(
                DirtyDomain.CUE_MODEL
                | DirtyDomain.CUE_CONTENT
                | DirtyDomain.CUE_TIMING
                | DirtyDomain.TIMELINE_INDEX
                | DirtyDomain.TIMELINE_PIXELS
                | DirtyDomain.NATIVE_SUBTITLE
                | DirtyDomain.QC
                | DirtyDomain.AUTOSAVE
                | self.also_dirty
            ),
            cue_ids=affected | self.also_cue_ids,
            mutate=mutate,
            changed=self.changed,
            selection_after=selection_after,
            snapshot_cues=False,
            sync_caption_words=caption_receipts is None, identified_splice=True,
            local_caption_state=True, entries_replaced=caption_receipts is not None,
            studio_state_keys=("caption_timeline","term_word_overrides",*self._hand_typed.keys,*self.also_state_keys),
            generation_metadata_keys=("translations","translation_records",*self.also_generation_keys),
        )

    def redo(self) -> None:
        self._apply(self.removed_count, self._after_cues, self._caption_after, self._selection_after)

    def undo(self) -> None:
        self._apply(len(self._after_cues), self._before_cues, self._caption_before,
                    self._selection_before if self._selection_after is not None else None)


def _splice_split(
    project: SubtitleProject,
    cue: StudioCue,
    split_ms: int,
    left_text: str,
    right_text: str,
    changed: ChangedCallback | None,
    *, stamp=None,
) -> SpliceCuesCommand:
    from ..caption_style.text_marks import boundaries
    if str(left_text) + str(right_text) == cue.text and len(str(left_text)) not in boundaries(cue.text):
        from ..i18n import tr
        raise ValueError(tr('不能在 emoji 或组合字符中间切分'))
    left = copy.deepcopy(cue)
    right = copy.deepcopy(cue)
    left.end_ms = int(split_ms)
    left.text = str(left_text)
    right.id = f"{cue.id}-split-{uuid.uuid4().hex[:8]}"
    right.start_ms = int(split_ms)
    right.text = str(right_text)
    from ..caption_style.caption_keyframes import start_later
    start_later(right, right.start_ms - cue.start_ms)
    from ..caption_style.text_marks import remap_marks, layer_marks, with_marks
    left_marks = ([dict(m,end=min(len(left.text),m['end'])) for m in layer_marks(cue) if m['start']<len(left.text)]
                  if cue.text.startswith(left.text) else remap_marks(cue.text,left.text,layer_marks(cue)))
    left.appearance_override = with_marks(left, left_marks)
    # A split is positional; repeated words must use the known suffix, not a best match.
    cut = len(cue.text) - len(right.text) if cue.text.endswith(right.text) else len(left.text)
    right.appearance_override = with_marks(right, [dict(m, start=max(0,m['start']-cut), end=m['end']-cut)
        for m in layer_marks(cue) if m['end'] > cut])
    index = next(
        position for position, item in enumerate(project.cues) if item.id == cue.id
    )
    command = SpliceCuesCommand(
        project, index, 1, (left, right), "Split subtitle", changed, translation_stamp=stamp
    )
    # 2026-10-22: the translation is divided between the halves with the cues
    # (local estimate, "needs update"); before, the right half had none.
    from ..subtitle_rules.subtitle_translation import split_snapshot
    command._translation_states = split_snapshot(project, cue, left, right,stamp=stamp)
    # 2026-10-24 caption-marks port: the records stay the daily's; Codex's TranslationSplice
    # only carries the translation marks, moved onto the texts the records hold.
    command._translations.follow(command._after_cues, command._translation_states[1])
    if command._caption_after:
        command._caption_after[left.id]['protected_end'] = True
        command._caption_after[right.id]['protected_start'] = True
    return command


def _splice_merge_adjacent(
    project: SubtitleProject,
    first: StudioCue,
    second: StudioCue,
    changed: ChangedCallback | None,
) -> SpliceCuesCommand | None:
    """Merge two cues adjacent in the list; ``None`` falls back to full replace."""
    positions = {
        cue.id: position for position, cue in enumerate(project.cues)
    }
    first_index = positions.get(first.id)
    second_index = positions.get(second.id)
    if first_index is None or second_index is None:
        return None
    low, high = sorted((first_index, second_index))
    if high - low != 1:
        return None
    if (first.start_ms, first.end_ms, first.id) <= (second.start_ms, second.end_ms, second.id):
        earlier, later = first, second
    else:
        earlier, later = second, first
    merged = copy.deepcopy(earlier)
    merged.start_ms = min(first.start_ms, second.start_ms)
    merged.end_ms = max(first.end_ms, second.end_ms)
    from ..subtitle_rules.language_rules import project_language
    if project_language(project) in ("en", "ko", "es", "de", "fr", "pt", "it", "ru"):
        # English (2026-10-14), Korean and European (2026-10-19) words keep a space where two subtitles meet.
        from ..subtitle_rules.english_text import join as english_join
        merged.text = english_join([earlier.text, later.text])
        merged.original_text = english_join([earlier.original_text, later.original_text])
    else:
        merged.text = earlier.text + later.text
        merged.original_text = earlier.original_text + later.original_text
    from ..caption_style.text_marks import layer_marks, with_marks
    offset = len(merged.text) - len(later.text)
    merged.appearance_override = with_marks(merged, list(layer_marks(earlier)) +
        [dict(m, start=m['start']+offset, end=m['end']+offset) for m in layer_marks(later)])
    merged.evidence_refs = list(
        dict.fromkeys([*first.evidence_refs, *second.evidence_refs])
    )
    command = SpliceCuesCommand(
        project, low, 2, (merged,), "Merge subtitles", changed, selection_after=merged.id
    )
    from ..subtitle_rules.subtitle_translation import merged_snapshot
    command._translation_states = merged_snapshot(project, (earlier, later), merged)
    command._translations.follow(command._after_cues, command._translation_states[1])
    return command


def _splice_delete(
    project: SubtitleProject,
    cue_ids: Iterable[str],
    changed: ChangedCallback | None,
) -> SpliceCuesCommand | None:
    """Delete contiguous or sparse selections without copying unaffected cues."""
    targets = set(str(item) for item in cue_ids)
    positions = sorted(
        position for position, cue in enumerate(project.cues) if cue.id in targets
    )
    if not positions:
        return None
    return SpliceCuesCommand(
        project, positions[0], len(positions), (), "Delete subtitles", changed,
        removed_positions=positions if positions[-1]-positions[0]+1 != len(positions) else None,
    )


def _splice_add(
    project: SubtitleProject,
    cue: StudioCue,
    changed: ChangedCallback | None,
) -> SpliceCuesCommand | None:
    """Insert one cue keeping the list chronologically sorted; ``None`` falls back."""

    def key(item: StudioCue) -> tuple[int, int, str]:
        return (item.start_ms, item.end_ms, item.id)

    existing_keys = [key(item) for item in project.cues]
    if existing_keys != sorted(existing_keys):
        return None
    index = bisect.bisect_right(existing_keys, key(cue))
    return SpliceCuesCommand(project, index, 0, (cue,), "Add subtitle", changed, selection_after=cue.id)


class ApplySafeFixesCommand(ReplaceCuesCommand):
    """Apply a prepared QC safe-fix plan as exactly one undo stack entry."""

    def __init__(
        self,
        project: SubtitleProject,
        plan,
        changed: ChangedCallback | None = None,
    ) -> None:
        total = int(getattr(plan, "total", 0) or 0)
        if total <= 0:
            raise ValueError("safe-fix plan does not contain changes")
        self.plan_counts = dict(getattr(plan, "counts", {}) or {})
        super().__init__(
            project,
            getattr(plan, "cues"),
            f"Safe Fix {total} items",
            changed,
            MutationOrigin.SAFE_FIX,
        )
        self._word_state_before, self._word_state_after = _format_only_word_state(
            project, self.before, self.after)

    def _mutate(self, cues: list[StudioCue]) -> None:
        super()._mutate(cues)
        state = self._word_state_after if cues is self.after else self._word_state_before
        _restore_word_state(self.project, state)


def _format_only_word_state(project: SubtitleProject, before, after):
    """Word receipts/term overrides that follow a format-only text fix.

    2026-10-12: a safe fix that only changes spacing/punctuation/case keeps
    every content character, so a caption receipt (char indices) and a term
    word override (keyed by the exact text) are carried to the new text
    instead of silently falling back to re-alignment/pending.  Returns
    ``(before, after)`` snapshots for undo/redo; content changes (merges,
    width fixes) are left to the existing re-alignment path.
    """
    from ..recognition.cue_word_alignment import content_positions
    from .studio_caption_timeline import KEY
    receipts = (project.studio_state.get(KEY) or {}).get('instances', {})
    overrides = project.studio_state.get('term_word_overrides', {}) or {}
    old_by_id = {cue.id: cue for cue in before}
    state_before = {'instances': {}, 'overrides': {}}
    state_after = {'instances': {}, 'overrides': {}}
    for cue in after:
        old = old_by_id.get(cue.id)
        if old is None or old.text == cue.text:
            continue
        old_positions, new_positions = content_positions(old.text), content_positions(cue.text)
        if [c for _, c in old_positions] != [c for _, c in new_positions]:
            continue
        index_map = {}
        for (old_index, _c), (new_index, _d) in zip(old_positions, new_positions):
            index_map.setdefault(old_index, new_index)
        override = overrides.get(cue.id)
        if override and override.get('text') == old.text:
            state_before['overrides'][cue.id] = copy.deepcopy(override)
            state_after['overrides'][cue.id] = {**copy.deepcopy(override), 'text': cue.text}
        receipt = receipts.get(cue.id)
        if not receipt or receipt.get('text') != old.text:
            continue
        moved = copy.deepcopy(receipt)
        try:
            for key in ('words', 'word_base_words'):
                for word in moved.get(key) or ():
                    word['char_end'] = index_map[int(word['char_end']) - 1] + 1
                    word['char_start'] = index_map[int(word['char_start'])]
        except (KeyError, TypeError, ValueError):
            continue  # an index off the content characters: re-align as before
        moved['text'] = cue.text
        state_before['instances'][cue.id] = copy.deepcopy(receipt)
        state_after['instances'][cue.id] = moved
    return state_before, state_after


def _restore_word_state(project: SubtitleProject, state) -> None:
    if not state or not (state['instances'] or state['overrides']):
        return
    from .studio_caption_timeline import KEY
    if state['instances']:
        receipts = project.studio_state.setdefault(KEY, {'version': 1, 'instances': {}}).setdefault('instances', {})
        for cue_id, receipt in state['instances'].items():
            receipts[cue_id] = copy.deepcopy(receipt)
    if state['overrides']:
        overrides = project.studio_state.setdefault('term_word_overrides', {})
        for cue_id, override in state['overrides'].items():
            overrides[cue_id] = copy.deepcopy(override)


def _validate_speaker_references(project: SubtitleProject) -> None:
    speaker_ids = {speaker.id for speaker in project.speakers}
    dangling = sorted({cue.speaker_id for cue in project.cues if cue.speaker_id not in speaker_ids})
    if dangling:
        raise ValueError(f"cue references missing speakers: {', '.join(dangling)}")


class SpeakerStateCommand(QUndoCommand):
    """Speaker metadata and the cue references it changes, as one undo step.

    2026-10-22 (report-eb10 stage 2): keeps only the cues that differ, in
    both directions, plus both cue orders. It used to deep-copy every cue
    four times and fully validate the project, which also deep-copied all
    recognition evidence: seconds for one speaker rename on 2090 cues.
    """

    def __init__(
        self,
        project: SubtitleProject,
        speakers: Iterable[StudioSpeaker],
        cues: Iterable[StudioCue],
        text: str,
        changed: ChangedCallback | None = None,
    ) -> None:
        super().__init__(text)
        self.project = project
        self.before_speakers = copy.deepcopy(project.speakers)
        self.after_speakers = copy.deepcopy(list(speakers))
        after = list(cues)
        before = {cue.id: cue for cue in project.cues}
        after_by_id = {cue.id: cue for cue in after}
        self._before_order = [cue.id for cue in project.cues]
        self._after_order = [cue.id for cue in after]
        differing = [key for key in dict.fromkeys((*before, *after_by_id))
                     if before.get(key) is not after_by_id.get(key) and before.get(key) != after_by_id.get(key)]
        self._before_cues = {key: copy.deepcopy(before[key]) for key in differing if key in before}
        self._after_cues = {key: copy.deepcopy(after_by_id[key]) for key in differing if key in after_by_id}
        self.changed = changed

    @property
    def moves(self) -> dict[str, str | None]:
        """The captions this step changes and the speaker each ends up with; None: it is taken away."""
        after = self._after_cues
        return {key: after[key].speaker_id if key in after else None for key in dict.fromkeys((*self._before_cues, *after))}

    @property
    def before_cues(self) -> list[StudioCue]:
        return self._cue_list(False)

    @property
    def after_cues(self) -> list[StudioCue]:
        return self._cue_list(True)

    def _cue_list(self, forward: bool) -> list[StudioCue]:
        """The cue list of one side: stored cues where they differ, live ones elsewhere."""
        order = self._after_order if forward else self._before_order
        stored = self._after_cues if forward else self._before_cues
        live = {cue.id: cue for cue in self.project.cues}
        missing = [key for key in order if key not in stored and key not in live]
        if missing:
            raise ValueError("字幕已在撤销记录之外改变，无法恢复：" + "、".join(missing[:5]))
        return [copy.deepcopy(stored[key]) if key in stored else live[key] for key in order]

    def _apply(self, forward: bool, **names) -> None:
        """``names``: the remembered speaker names to go back to; ``validate`` only ever adds to them."""
        cues = self._cue_list(forward)
        held = self.project.speakers, self.project.cues, copy.deepcopy(self.project.generation_metadata.get("speaker_names"))
        if names:
            self._remember_names(names["names"])
        self.project.speakers = copy.deepcopy(self.after_speakers if forward else self.before_speakers)
        self.project.cues = cues
        try:
            # The project owns its JSON fields; normalizing them needs no copy.
            self.project.validate(owned=True)
            _validate_speaker_references(self.project)
            if self.changed:
                self.changed()
        except Exception:
            # No transaction stands around this: a refused edit has to put the project back itself.
            self.project.speakers, self.project.cues = held[:2]
            self._remember_names(held[2])
            raise

    def _remember_names(self, names) -> None:
        if names is None:
            self.project.generation_metadata.pop("speaker_names", None)
        else:
            self.project.generation_metadata["speaker_names"] = copy.deepcopy(names)

    def redo(self) -> None:
        self.before_names = copy.deepcopy(self.project.generation_metadata.get("speaker_names"))
        self._apply(True)

    def undo(self) -> None:
        self._apply(False, names=self.before_names)


class _BankPatch:
    """What a prepared copy changed in some banks of a JSON field, entry by entry, for undo and redo.

    Whoever comes back from being ignored brings word times, translations and more: a handful of
    entries in banks that also hold those of every other caption."""

    INNER = {"caption_timeline": "instances", "translation_records": "records"}

    def __init__(self, before, after, keys):
        from ..projects.studio_runtime_state import encode_snapshot
        self.changes = []
        for key in keys:
            old, new = before.get(key), after.get(key)
            if old is new or old == new:
                continue
            inner = self.INNER.get(key)
            entries = [bank if inner is None else (bank or {}).get(inner) for bank in (old, new)]
            if not all(isinstance(rows, dict) for rows in entries):
                self.changes.append((key, None, encode_snapshot(old), encode_snapshot(new)))
                continue
            left, right = entries
            changed = [name for name in left.keys() | right.keys()
                       if name not in left or name not in right or left[name] != right[name]]
            self.changes.append((key, inner, *(
                {name: encode_snapshot(rows[name]) if name in rows else None for name in changed} for rows in entries)))

    def apply(self, field, forward):
        """``field`` is a new dictionary; the banks in it are replaced, not changed."""
        import marshal
        for key, inner, old, new in self.changes:
            value = new if forward else old
            if isinstance(value, bytes):
                field[key] = marshal.loads(value)
                if field[key] is None:
                    del field[key]
                continue
            bank = dict(field[key] if inner is None else field[key][inner])
            for name, packed in value.items():
                if packed is None:
                    bank.pop(name, None)
                else:
                    bank[name] = marshal.loads(packed)
            field[key] = bank if inner is None else {**field[key], inner: bank}


class SetCandidateRoleCommand(SpeakerStateCommand):
    """One speaker role, with only its owned metadata in the undo record."""

    KEYS = ("speaker_recovery", "speaker_organization", "speaker_names")

    def __init__(self, project, recovered, changed=None, *, automatic=False, undo_stack=None):
        super().__init__(project, recovered.speakers, recovered.cues, "设置说话人用途", changed)
        from ..projects.studio_runtime_state import _json_snapshot
        self.before = _json_snapshot({k: project.generation_metadata[k] for k in self.KEYS
                                      if k in project.generation_metadata})
        self.after = _json_snapshot({k: recovered.generation_metadata[k] for k in self.KEYS
                                     if k in recovered.generation_metadata})
        self.automatic, self.undo_stack = automatic, undo_stack
        if automatic:
            # Undoing the default is itself an explicit choice. Persist the
            # opt-out so reopening/refreshing cannot immediately hide it again.
            policy = self.after.get('speaker_organization', {}).get('low_share_policy') or {}
            self.before.setdefault('speaker_organization', {})['low_share_policy'] = {
                **policy, 'ignored': {}, 'reverted_by_user': True}
            self.leaves = {('generation_metadata', 'speaker_organization'): self.before['speaker_organization']}
        self.before_order = project.studio_state.get("speaker_track_order")
        self.after_order = recovered.studio_state.get("speaker_track_order")
        from .set_aside_captions import KEY, STATE_KEYS, METADATA_KEYS
        self._state = _BankPatch(project.studio_state, recovered.studio_state, (KEY, *STATE_KEYS))
        self._metadata = _BankPatch(project.generation_metadata, recovered.generation_metadata, METADATA_KEYS)
        self.error = ""

    def _restore(self, forward):
        from ..projects.studio_runtime_state import _json_snapshot
        project = self.project
        backup = (project.generation_metadata, project.studio_state, project.speakers, project.cues)
        metadata = dict(project.generation_metadata)
        values = _json_snapshot(self.after if forward else self.before)
        for key in self.KEYS:
            metadata.pop(key, None)
        metadata.update(values)
        self._metadata.apply(metadata, forward)
        project.generation_metadata = metadata
        from ..projects.document_read import state_copy
        project.studio_state = state_copy(project.studio_state)
        self._state.apply(project.studio_state, forward)
        order = self.after_order if forward else self.before_order
        if order is None:
            project.studio_state.pop("speaker_track_order", None)
        else:
            project.studio_state["speaker_track_order"] = list(order)
        self.error = ""
        try:
            self._apply(forward)
        except Exception as exc:
            (project.generation_metadata, project.studio_state, project.speakers, project.cues) = backup
            self.error = f"{type(exc).__name__}: {exc}"
            if self.changed:
                self.changed()

    def redo(self):
        self._restore(True)

    def undo(self):
        self._restore(False)
        if self.automatic and self.undo_stack is not None and not self.error:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(0, self.undo_stack, self.undo_stack.resetClean)


class RecoverSpeakersCommand(SpeakerStateCommand):
    """Candidate evidence, track selection and cues form one undo transaction."""

    def __init__(self, project, recovered, changed=None):
        super().__init__(project, recovered.speakers, recovered.cues, "从 MOSS 缓存恢复说话人", changed)
        from .history_steps import OwnKeys
        before = dict(project.generation_metadata)
        if not before.get("speaker_recovery"):
            from ..recognition.speaker_recovery import candidate_snapshot
            source = recovered.generation_metadata["speaker_recovery"]
            before["speaker_recovery"] = candidate_snapshot(
                source["raw_segments"], {cue.speaker_id for cue in project.cues}, source.get("expected_speakers", 0))
            self.leaves = {("generation_metadata", "speaker_recovery"): before["speaker_recovery"]}
        self.metadata = OwnKeys(before, recovered.generation_metadata)
        self.before_evidence = copy.deepcopy(project.asr_evidence)
        self.after_evidence = copy.deepcopy(recovered.asr_evidence)
        self.before_order = list(project.studio_state.get("speaker_track_order", []))
        self.after_order = list(recovered.studio_state.get("speaker_track_order", []))
        self.before_order_present = "speaker_track_order" in project.studio_state
        self.after_order_present = "speaker_track_order" in recovered.studio_state
        self.error = ""
        self._committed = False

    def _restore(self, forward):
        backup = (copy.deepcopy(self.project.generation_metadata), copy.deepcopy(self.project.asr_evidence),
                  copy.deepcopy(self.project.studio_state), copy.deepcopy(self.project.speakers), copy.deepcopy(self.project.cues))
        self.error = ""
        if forward:
            self.before_names = backup[0].get("speaker_names")
        try:
            self.project.generation_metadata = self.metadata.put(self.project.generation_metadata, forward)
            self.project.asr_evidence = copy.deepcopy(self.after_evidence if forward else self.before_evidence)
            if (self.after_order_present if forward else self.before_order_present):
                self.project.studio_state["speaker_track_order"] = list(self.after_order if forward else self.before_order)
            else:
                self.project.studio_state.pop("speaker_track_order", None)
            self._apply(forward, **({} if forward else {"names": self.before_names}))
            self._committed = True
        except Exception as exc:
            (self.project.generation_metadata, self.project.asr_evidence, self.project.studio_state,
             self.project.speakers, self.project.cues) = backup
            self.error = f"{type(exc).__name__}: {exc}"
            if not self._committed:
                self.setObsolete(True)
            try:
                if self.changed:
                    self.changed()
            except Exception as refresh_error:
                self.error += f"；回滚后刷新失败：{refresh_error}"

    def redo(self):
        self._restore(True)

    def undo(self):
        self._restore(False)


class SetSpeakerCommand(SpeakerStateCommand):
    def __init__(
        self,
        project: SubtitleProject,
        speaker_id: str,
        changes: Mapping[str, object],
        text: str = "Update speaker",
        changed: ChangedCallback | None = None,
    ) -> None:
        speakers = copy.deepcopy(project.speakers)
        speaker = next((item for item in speakers if item.id == str(speaker_id)), None)
        if speaker is None:
            raise KeyError(f"speaker not found: {speaker_id}")
        allowed = {"name", "color", "style_id", "hidden", "name_color", "name_font", "name_bold"}
        for key, value in changes.items():
            if key not in allowed:
                raise AttributeError(key)
            setattr(speaker, key, copy.deepcopy(value))
        speaker.validate()
        super().__init__(project, speakers, project.cues, text, changed)


class SetHostSpeakerCommand(SpeakerStateCommand):
    """设定主讲（唯一）：清除其它 speaker 的 is_host（三十八轮）。"""

    def __init__(
        self,
        project: SubtitleProject,
        speaker_id: str,
        changed: ChangedCallback | None = None,
    ) -> None:
        speakers = copy.deepcopy(project.speakers)
        if not any(item.id == str(speaker_id) for item in speakers):
            raise KeyError(f"speaker not found: {speaker_id}")
        for item in speakers:
            item.is_host = item.id == str(speaker_id)
            item.validate()
        super().__init__(
            project, speakers, project.cues, "Set host speaker", changed
        )


class SetSpeakersVisibilityCommand(SpeakerStateCommand):
    """批量设置说话人显示/隐藏（「仅保留此说话人」等，一步一撤销）。"""

    def __init__(
        self,
        project: SubtitleProject,
        hidden_ids: Iterable[str],
        changed: ChangedCallback | None = None,
    ) -> None:
        hidden = {str(value) for value in hidden_ids}
        speakers = copy.deepcopy(project.speakers)
        for item in speakers:
            item.hidden = item.id in hidden
            item.validate()
        super().__init__(
            project, speakers, project.cues, "Set speaker visibility", changed
        )


class MergeSpeakerCommand(SpeakerStateCommand):
    def __init__(
        self,
        project: SubtitleProject,
        source_id: str,
        target_id: str,
        changed: ChangedCallback | None = None,
    ) -> None:
        source_id, target_id = str(source_id), str(target_id)
        if source_id == target_id:
            raise ValueError("source and target speaker must differ")
        source = next((item for item in project.speakers if item.id == source_id), None)
        target = next((item for item in project.speakers if item.id == target_id), None)
        if source is None or target is None:
            raise KeyError("source or target speaker not found")
        speakers = [copy.deepcopy(item) for item in project.speakers if item.id != source_id]
        cues = []
        for cue in project.cues:
            if cue.speaker_id == source_id:
                cue = copy.deepcopy(cue)
                cue.speaker_id = target_id
                if cue.style_id == source.style_id:
                    cue.style_id = target.style_id
            cues.append(cue)
        super().__init__(project, speakers, cues, f"Merge {source_id} into {target_id}", changed)


class AssignSpeakerCommand(SpeakerStateCommand):
    def __init__(
        self,
        project: SubtitleProject,
        cue_ids: Iterable[str],
        target_id: str,
        changed: ChangedCallback | None = None,
    ) -> None:
        target_id = str(target_id)
        if not any(item.id == target_id for item in project.speakers):
            raise KeyError(f"speaker not found: {target_id}")
        selected = {str(item) for item in cue_ids}
        if not selected:
            raise ValueError("at least one cue is required")
        cues = []
        changed_count = 0
        for cue in project.cues:
            if cue.id in selected and cue.speaker_id != target_id:
                cue = copy.deepcopy(cue)
                cue.speaker_id = target_id
                changed_count += 1
            cues.append(cue)
        if not changed_count:
            raise ValueError("selected cues already use this speaker")
        super().__init__(project, project.speakers, cues, f"Assign {changed_count} cues to {target_id}", changed)


class SetCuePresentationCommand(QUndoCommand):
    """Atomically apply text/style/effect plus referenced project definitions."""

    def __init__(
        self,
        project: SubtitleProject,
        cue_id: str,
        *,
        cue_changes: Mapping[str, object],
        styles=None,
        effects=None,
        style_recipes=None,
        text: str,
        changed: ChangedCallback | None = None,
        origin: MutationOrigin = MutationOrigin.USER_EDIT,
    ) -> None:
        super().__init__(text)
        self.project = project
        self.cue_id = cue_id
        cue = cue_by_id(project, cue_id)
        self.before_cue = {key: copy.deepcopy(getattr(cue, key)) for key in cue_changes}
        self.after_cue = copy.deepcopy(dict(cue_changes))
        if 'appearance_override' in self.after_cue:
            for key in ('text_marks', 'original', 'translation', 'translation_group', 'text_alignment'):
                if key not in self.after_cue['appearance_override'] and key in cue.appearance_override:
                    self.after_cue['appearance_override'][key] = copy.deepcopy(cue.appearance_override[key])
        self.before_styles = copy.deepcopy(project.styles)
        self.before_effects = copy.deepcopy(project.effects)
        self.before_style_recipes = copy.deepcopy(project.style_recipes)
        self.after_styles = copy.deepcopy(styles if styles is not None else project.styles)
        self.after_effects = copy.deepcopy(effects if effects is not None else project.effects)
        self.after_style_recipes = copy.deepcopy(
            style_recipes if style_recipes is not None else project.style_recipes
        )
        self.changed = changed
        self.origin = MutationOrigin(origin)

    def _apply(self, cue_values, styles, effects, style_recipes) -> None:
        def mutate() -> None:
            cue = cue_by_id(self.project, self.cue_id)
            appearance_changed = bool(
                set(cue_values)
                & {"style_id", "base_preset_id", "effect_id", "appearance_override"}
            )
            for key, value in cue_values.items():
                setattr(cue, key, copy.deepcopy(value))
            if appearance_changed:
                cue.appearance_generation = int(cue.appearance_generation) + 1
            self.project.styles = copy.deepcopy(styles)
            self.project.effects = copy.deepcopy(effects)
            self.project.style_recipes = copy.deepcopy(style_recipes)

        _commit_mutation(
            self.project,
            action_id=self.text(),
            dirty=(
                _field_domains(cue_values)
                | DirtyDomain.CUE_STYLE
                | DirtyDomain.NATIVE_SUBTITLE
                | DirtyDomain.ADVANCED_PREVIEW
                | DirtyDomain.TRANSFORM
                | DirtyDomain.AUTOSAVE
            ),
            cue_ids=(self.cue_id,),
            mutate=mutate,
            changed=self.changed,
        )

    def redo(self) -> None:
        self._apply(
            self.after_cue, self.after_styles, self.after_effects,
            self.after_style_recipes,
        )

    def undo(self) -> None:
        self._apply(
            self.before_cue, self.before_styles, self.before_effects,
            self.before_style_recipes,
        )


class SetCuesPresentationCommand(QUndoCommand):
    """Apply one presentation preset to many cues with one refresh and undo step."""

    COMMAND_ID = 0x2209

    def __init__(
        self,
        project: SubtitleProject,
        cue_ids: Iterable[str],
        *,
        style_id: str,
        effect_id: str,
        style_ids: Mapping[str, str] | None = None,
        base_preset_id: str | None = None,
        base_preset_ids: Mapping[str, str] | None = None,
        appearance_override: Mapping[str, object] | None = None,
        appearance_overrides: Mapping[str, Mapping[str, object]] | None = None,
        effect_ids: Mapping[str, str] | None = None,
        styles=None,
        effects=None,
        style_recipes=None,
        # 2026-09-19：应用几何（"同时应用位置与缩放"）时需要按 cue 清理
        # transform 里的几何键，否则旧 \pos/\fscx 逐事件覆盖压住新样式。
        transform_overrides: Mapping[str, Mapping[str, object] | None] | None = None,
        merge_enabled: bool = True,
        restore_generation: bool = False,
        text: str,
        changed: ChangedCallback | None = None,
    ) -> None:
        super().__init__(text)
        self.project = project
        selected = {str(cue_id) for cue_id in cue_ids}
        if not selected:
            raise ValueError("at least one cue is required")
        self.before = {
            cue.id: (
                cue.style_id, cue.effect_id, cue.base_preset_id,
                copy.deepcopy(cue.appearance_override),
                copy.deepcopy(dict(cue.transform)) if cue.transform else {},
            )
            for cue in project.cues
            if cue.id in selected
        }
        if len(self.before) != len(selected):
            raise KeyError("one or more cues were not found")
        mapped = dict(style_ids or {})
        mapped_effects = dict(effect_ids or {})
        mapped_presets = dict(base_preset_ids or {})
        mapped_appearance = {
            str(cue_id): copy.deepcopy(dict(value))
            for cue_id, value in dict(appearance_overrides or {}).items()
        }
        mapped_transforms = {
            str(cue_id): (copy.deepcopy(dict(value)) if value else None)
            for cue_id, value in dict(transform_overrides or {}).items()
        }
        self.after = {
            cue_id: (
                str(mapped.get(cue_id, style_id)),
                str(mapped_effects.get(cue_id, effect_id)),
                str(
                    mapped_presets.get(
                        cue_id,
                        base_preset_id
                        if base_preset_id is not None
                        else self.before[cue_id][2],
                    )
                ),
                copy.deepcopy(
                    mapped_appearance.get(
                        cue_id,
                        dict(appearance_override)
                        if appearance_override is not None
                        else self.before[cue_id][3],
                    )
                ),
                (
                    mapped_transforms[cue_id]
                    if cue_id in mapped_transforms
                    else self.before[cue_id][4]
                ),
            )
            for cue_id in self.before
        }
        # Inline formatting and language-layer data belong to the cue, not to
        # the selected preset. Preserve them unless explicitly replaced.
        for cue_id, presentation in self.after.items():
            for key in ('text_marks', 'original', 'translation', 'translation_group', 'text_alignment'):
                if key not in presentation[3] and key in self.before[cue_id][3]:
                    presentation[3][key] = copy.deepcopy(self.before[cue_id][3][key])
        self.before_styles = copy.deepcopy(project.styles)
        self.before_effects = copy.deepcopy(project.effects)
        self.before_style_recipes = copy.deepcopy(project.style_recipes)
        self.after_styles = copy.deepcopy(styles if styles is not None else project.styles)
        self.after_effects = copy.deepcopy(effects if effects is not None else project.effects)
        self.after_style_recipes = copy.deepcopy(
            style_recipes if style_recipes is not None else project.style_recipes
        )
        self.changed = changed

        self.merge_enabled = bool(merge_enabled and not restore_generation)
        self.saved_generations = ({c.id: c.appearance_generation for c in project.cues if c.id in selected}
                                  if restore_generation else {})

    def _apply(self, values, styles, effects, style_recipes) -> None:
        def mutate() -> None:
            for cue in self.project.cues:
                presentation = values.get(cue.id)
                if presentation is not None:
                    (
                        cue.style_id,
                        cue.effect_id,
                        cue.base_preset_id,
                        cue.appearance_override,
                        cue.transform,
                    ) = (
                        presentation[0],
                        presentation[1],
                        presentation[2],
                        copy.deepcopy(presentation[3]),
                        copy.deepcopy(presentation[4]) if presentation[4] else {},
                    )
                    if self.saved_generations and values is self.before:
                        cue.appearance_generation = self.saved_generations[cue.id]
                    elif self.saved_generations:
                        # Undo restores the exact saved record. Keep a runtime-only high-water
                        # mark so new highlight edits and redo never reuse a preview epoch.
                        epoch = max(getattr(self.project, '_presentation_epoch', 0),
                                    int(cue.appearance_generation)) + 1
                        self.project._presentation_epoch = cue.appearance_generation = epoch
                    else:
                        cue.appearance_generation = int(cue.appearance_generation) + 1
            self.project.styles = copy.deepcopy(styles)
            self.project.effects = copy.deepcopy(effects)
            self.project.style_recipes = copy.deepcopy(style_recipes)

        _commit_mutation(
            self.project,
            action_id=self.text(),
            dirty=(
                DirtyDomain.CUE_STYLE
                | DirtyDomain.TIMELINE_PIXELS
                | DirtyDomain.NATIVE_SUBTITLE
                | DirtyDomain.ADVANCED_PREVIEW
                | DirtyDomain.TRANSFORM
                | DirtyDomain.AUTOSAVE
            ),
            cue_ids=values.keys(),
            mutate=mutate,
            changed=self.changed,
        )

    def redo(self) -> None:
        self._apply(self.after, self.after_styles, self.after_effects, self.after_style_recipes)

    def undo(self) -> None:
        self._apply(self.before, self.before_styles, self.before_effects, self.before_style_recipes)

    def id(self) -> int:
        return self.COMMAND_ID if self.merge_enabled else -1

    def mergeWith(self, other: QUndoCommand) -> bool:
        if not isinstance(other, SetCuesPresentationCommand):
            return False
        if self.project is not other.project or self.before.keys() != other.before.keys():
            return False
        self.after = copy.deepcopy(other.after)
        self.after_styles = copy.deepcopy(other.after_styles)
        self.after_effects = copy.deepcopy(other.after_effects)
        self.after_style_recipes = copy.deepcopy(other.after_style_recipes)
        self.setText(other.text())
        # PySide can retain the merged Python wrapper until a later GC pass.
        # Release its 10k-cue payload immediately instead of retaining it per edit.
        other.before.clear()
        other.after.clear()
        other.before_styles = []
        other.before_effects = {}
        other.after_styles = []
        other.after_effects = {}
        other.after_style_recipes = {}
        other.changed = None
        return True


def split_cue_command(
    project: SubtitleProject,
    cue_id: str,
    split_ms: int,
    left_text: str,
    right_text: str,
    changed: ChangedCallback | None = None,
) -> QUndoCommand:
    from .managed_caption_split import prepare_split
    managed=prepare_split(project,cue_id,int(split_ms),left_text,right_text,changed)
    if managed is not None:return managed
    cue = cue_by_id(project, cue_id)
    split_ms = int(split_ms)
    if split_ms <= cue.start_ms or split_ms >= cue.end_ms:
        raise ValueError("split position must be inside the cue")
    return _splice_split(project, cue, split_ms, left_text, right_text, changed)


def merge_cues_command(
    project: SubtitleProject,
    cue_ids: Iterable[str],
    changed: ChangedCallback | None = None,
) -> QUndoCommand:
    selected = set(str(item) for item in cue_ids)
    from .managed_caption_splice import prepare
    managed = prepare(project, 'merge', selected, None, changed)
    if managed is not None:
        return managed
    matches = [cue for cue in project.cues if cue.id in selected]
    if len(matches) < 2:
        raise ValueError("at least two cues are required for merge")
    matches.sort(key=lambda item: (item.start_ms, item.end_ms, item.id))
    spliced = _splice_merge_adjacent(project, matches[0], matches[1], changed) if len(matches) == 2 else None
    if spliced is not None:
        return spliced
    merged = copy.deepcopy(matches[0])
    merged.start_ms = min(item.start_ms for item in matches)
    merged.end_ms = max(item.end_ms for item in matches)
    from ..subtitle_rules.language_rules import project_language
    if project_language(project) in ("en", "ko", "es", "de", "fr", "pt", "it", "ru"):
        from ..subtitle_rules.english_text import join as english_join
        merged.text = english_join(item.text for item in matches)
        merged.original_text = english_join(item.original_text for item in matches)
    else:
        merged.text = "".join(item.text for item in matches)
        merged.original_text = "".join(item.original_text for item in matches)
    from ..caption_style.text_marks import layer_marks, with_marks
    marks, cursor = [], 0
    for item in matches:
        offset = merged.text.find(item.text, cursor)
        if offset < 0: continue
        marks.extend(dict(mark, start=mark['start']+offset, end=mark['end']+offset) for mark in layer_marks(item))
        cursor = offset+len(item.text)
    merged.appearance_override = with_marks(merged, marks)
    merged.evidence_refs = list(
        dict.fromkeys(ref for item in matches for ref in item.evidence_refs)
    )
    first_index = min(index for index, item in enumerate(project.cues) if item.id in selected)
    # ReplaceCuesCommand deep-copies the replacement itself.
    replacement = [item for item in project.cues if item.id not in selected]
    replacement.insert(first_index, merged)
    positions = [index for index, item in enumerate(project.cues) if item.id in selected]
    if positions[-1] - positions[0] + 1 == len(positions):
        command = SpliceCuesCommand(project, first_index, len(matches), (merged,),
                                   "Merge subtitles", changed, selection_after=merged.id)
    else:
        command = ReplaceCuesCommand(project, replacement, "Merge subtitles", changed, selection_after=merged.id)
        from .studio_caption_timeline import caption_replacement_receipts
        command._merge_caption_states = caption_replacement_receipts(project, matches, [merged])
        from .hand_typed import HandedOn
        command._hand_typed = HandedOn(project, [(matches, [merged])])
    from ..subtitle_rules.subtitle_translation import merged_snapshot
    command._translation_states = merged_snapshot(project, matches, merged)
    command._translations.follow(command._after_cues if hasattr(command, '_after_cues') else command.after,
                                 command._translation_states[1])
    return command


def delete_cues_command(
    project: SubtitleProject,
    cue_ids: Iterable[str],
    changed: ChangedCallback | None = None,
) -> QUndoCommand:
    selected = set(str(item) for item in cue_ids)
    from .managed_caption_splice import prepare
    managed = prepare(project, 'delete', selected, None, changed)
    if managed is not None:
        return managed
    spliced = _splice_delete(project, selected, changed)
    if spliced is not None:
        return spliced
    # ReplaceCuesCommand deep-copies the replacement itself.
    replacement = [item for item in project.cues if item.id not in selected]
    if len(replacement) == len(project.cues):
        raise ValueError("no matching cues to delete")
    return ReplaceCuesCommand(project, replacement, "Delete subtitles", changed)


def add_cue_command(
    project: SubtitleProject,
    cue: StudioCue,
    changed: ChangedCallback | None = None,
) -> QUndoCommand:
    from .managed_caption_splice import prepare
    from ..subtitle_rules.punctuation_style import punctuation_epoch
    cue = copy.copy(cue)
    cue.appearance_override = dict(cue.appearance_override or {}, manual_punctuation_epoch=punctuation_epoch(project.studio_state))
    managed = prepare(project, 'add', (), cue, changed)
    if managed is not None:
        return managed
    if any(item.id == cue.id for item in project.cues):
        raise ValueError(f"duplicate cue id {cue.id}")
    spliced = _splice_add(project, cue, changed)
    if spliced is not None:
        return spliced
    replacement = [*project.cues, cue]
    replacement.sort(key=lambda item: (item.start_ms, item.end_ms, item.id))
    return ReplaceCuesCommand(project, replacement, "Add subtitle", changed, selection_after=cue.id)


class SetCuesFieldsCommand(QUndoCommand):
    """Apply the same field changes to many cues as one undoable operation."""
    def __init__(self, project: SubtitleProject, cue_ids: Iterable[str], changes: Mapping[str, object], text: str = "Batch edit subtitles", changed: ChangedCallback | None = None) -> None:
        super().__init__(text)
        self.project = project
        self.ids = {str(item) for item in cue_ids}
        if not self.ids:
            raise ValueError("at least one cue is required")
        self.changes = copy.deepcopy(dict(changes))
        allowed = {"start_ms", "end_ms", "text", "speaker_id", "style_id", "effect_id", "raw_ass_override"}
        if not set(self.changes) <= allowed:
            raise AttributeError(next(iter(set(self.changes) - allowed)))
        self.before = {
            cue.id: {key: copy.deepcopy(getattr(cue, key)) for key in self.changes}
            for cue in project.cues if cue.id in self.ids
        }
        if len(self.before) != len(self.ids):
            raise KeyError("one or more cues were not found")
        self.appearance_before = {c.id:copy.deepcopy(c.appearance_override) for c in project.cues if c.id in self.ids}
        targets = [c for c in project.cues if c.id in self.ids]
        self._retimed = bool(_TIME_FIELDS & set(self.changes))
        self._handoffs = _handoff_marks(targets) if self._retimed else {}
        self._intervals = tuple({c.id: (int(patch.get('start_ms', c.start_ms)), int(patch.get('end_ms', c.end_ms)))
                                 for c in targets} for patch in ({}, self.changes)) if self._retimed else (None, None)
        self.changed = changed

    def _apply(self, values: Mapping[str, Mapping[str, object]] | None = None) -> None:
        def mutate() -> None:
            for cue in self.project.cues:
                if cue.id not in self.ids:
                    continue
                patch = values.get(cue.id, {}) if values is not None else self.changes
                if 'text' in patch:
                    from ..caption_style.text_marks import remapped_override
                    cue.appearance_override = (remapped_override(cue,str(patch['text'])) if values is None
                        else copy.deepcopy(self.appearance_before[cue.id]))
                for key, value in patch.items():
                    setattr(cue, key, copy.deepcopy(value))
                if self._retimed and values is not None:
                    _put_back_handoff(cue, self._handoffs)

        fields = self.changes if values is None else {
            key for patch in values.values() for key in patch
        }
        _commit_mutation(
            self.project,
            action_id=self.text(),
            dirty=_field_domains(fields),
            cue_ids=self.ids,
            mutate=mutate,
            changed=self.changed,
            moved_from=self._intervals[0 if values is None else 1],
        )

    def redo(self) -> None:
        self._apply()

    def undo(self) -> None:
        self._apply(self.before)


class SetCuesAppearanceCommand(QUndoCommand):
    """Give many cues each their own ``appearance_override`` as one undo step and one
    refresh (2026-11-20: AI 生动标记 writes text marks on hundreds of captions)."""

    def __init__(self, project: SubtitleProject, overrides: Mapping[str, Mapping[str, object]],
                 text: str = "Batch caption appearance", changed: ChangedCallback | None = None) -> None:
        super().__init__(text)
        from .studio_edit_sequence import source_cue_id_of
        self.project = project
        self.after = {str(key): copy.deepcopy(dict(value)) for key, value in overrides.items()}
        if not self.after:
            raise ValueError("at least one cue is required")
        self.before = {key: copy.deepcopy(cue_by_id(project, key).appearance_override) for key in self.after}
        timeline = project.render_settings.get('_cue_domain') == 'timeline'
        self.commit_ids = tuple(key if timeline else source_cue_id_of(key) for key in self.after)
        self.changed = changed

    def _apply(self, values: Mapping[str, Mapping[str, object]]) -> None:
        def mutate() -> None:
            for key, value in values.items():
                cue = cue_by_id(self.project, key)
                cue.appearance_override = copy.deepcopy(value)
                cue.appearance_generation = int(cue.appearance_generation) + 1

        _commit_mutation(self.project, action_id=self.text(), dirty=_field_domains(("appearance_override",)),
                         cue_ids=self.commit_ids, mutate=mutate, changed=self.changed)

    def redo(self) -> None:
        self._apply(self.after)

    def undo(self) -> None:
        self._apply(self.before)


class BatchReplaceTextCommand(QUndoCommand):
    """Replace text across many cues with per-cue values in one undo step."""

    def __init__(
        self,
        project: SubtitleProject,
        values: Mapping[str, str],
        *,
        needle: str = "",
        changed: ChangedCallback | None = None,
        origin: MutationOrigin = MutationOrigin.SEARCH_REPLACE,
        learning_observer: TextLearningObserver | None = None,
        learning_meta: Mapping[str, object] | None = None,
        glossary_ids: Iterable[str] | None = None,
        review_receipt: Mapping[str, object] | None = None,
        proofread_records: Mapping[str, object] | None = None,
        translation_values=None,
        end_marks: Mapping[str, bool] | None = None,
    ) -> None:
        super().__init__(f"批量替换“{needle}”" if needle else "Batch replace text")
        self.project = project
        self.after = {str(cue_id): str(value) for cue_id, value in values.items()}
        if MutationOrigin(origin) in {MutationOrigin.MODEL_ADOPTION, MutationOrigin.ASR, MutationOrigin.LLM, MutationOrigin.SAFE_FIX}:
            from ..subtitle_rules.machine_text_policy import machine_text_allowed
            for cue in project.cues:
                if cue.id in self.after and not machine_text_allowed(cue.text,self.after[cue.id]):
                    raise ValueError('机器建议不得删除原文代称与口语表达')
        self.before = {
            cue.id: cue.text for cue in project.cues if cue.id in self.after
        }
        if len(self.before) != len(self.after):
            raise KeyError("one or more cues were not found")
        from ..caption_style.text_marks import remapped_override
        self.appearance_before = {
            c.id: (copy.deepcopy(c.appearance_override) if c.appearance_override else {})
            for c in project.cues if c.id in self.after
        }
        self.appearance_after = {
            c.id: (remapped_override(c, self.after[c.id]) if c.appearance_override else {})
            for c in project.cues if c.id in self.after
        }
        for key,override in self.appearance_after.items():
            if self.before[key] != self.after[key]:
                if MutationOrigin(origin) in LEARNABLE_TEXT_ORIGINS:
                    from ..subtitle_rules.punctuation_style import punctuation_epoch
                    override['manual_punctuation_epoch'] = punctuation_epoch(project.studio_state)
                override['text_alignment']={'text':self.after[key],'status':'needs_alignment'}
        if end_marks:
            # 添加标点: a replacement that removed (or typed back) a caption's final mark.
            from ..subtitle_rules.punctuation_style import NO_END_MARK_KEY, cue_end_mark
            for cue in project.cues:
                if cue.id in self.after and cue.id in end_marks and bool(end_marks[cue.id]) != cue_end_mark(cue):
                    override = self.appearance_after[cue.id]
                    if end_marks[cue.id]:
                        override.pop(NO_END_MARK_KEY, None)
                    else:
                        override[NO_END_MARK_KEY] = True
        self.changed = changed
        self.translation_values = dict(translation_values or {})
        self.translation_before = self.translation_after = None
        if self.translation_values:
            from ..subtitle_rules.subtitle_translation import manual_batch_state
            self.translation_before, self.translation_after = manual_batch_state(project, self.translation_values, source_values=self.after)
            # Match the normal manual translation editor: a retained group
            # display override must not conceal the newly committed record.
            from ..caption_style.text_marks import translation_text_override
            old_records = (self.translation_before.get('translation_records') or {}).get('records', {})
            for cue in project.cues:
                if cue.id not in self.translation_values: continue
                self.appearance_before.setdefault(cue.id, copy.deepcopy(cue.appearance_override))
                styled = copy.copy(cue)
                styled.appearance_override = self.appearance_after.get(cue.id, cue.appearance_override)
                self.appearance_after[cue.id] = translation_text_override(styled,
                    (old_records.get(cue.id) or {}).get('text', ''), self.translation_values[cue.id][0])
        self.origin = MutationOrigin(origin)
        self.needle = str(needle or "")
        self.learning_observer = learning_observer
        self.learning_meta = dict(learning_meta) if learning_meta else None
        self.glossary_before = list(project.glossary_ids)
        self.glossary_after = list(dict.fromkeys(glossary_ids)) if glossary_ids is not None else None
        from ..projects.studio_runtime_state import encode_snapshot
        self.review_present = 'glossary_review_jobs' in project.generation_metadata
        self.review_receipt = None
        self.proofread_before = self.proofread_after = None
        if proofread_records is not None:
            from ..glossary.proofread_retention import review_state
            saved = review_state(project)
            self.proofread_round = saved['round_id']
            self.proofread_before = encode_snapshot({key: saved['rows'].get(key) for key in proofread_records})
            self.proofread_after = encode_snapshot(dict(proofread_records))
        confirmations = project.studio_state.get('manual_caption_text', {})
        self.confirmations_present = 'manual_caption_text' in project.studio_state
        self.manual_confirmations_before = {key: confirmations[key] for key in self.after if key in confirmations}
        self.manual_confirmations_after = None
        if review_receipt is not None:
            receipt = dict(review_receipt)
            receipt['applied_cue_ids'] = list(self.after)
            receipt['applied_texts'] = dict(self.after)
            if self.translation_values:
                from ..studio.subtitle_text_targets import TextTarget
                translated_texts = {TextTarget(key, 'translation', language, 'translation-records:' + language, 'translation').key: text
                                    for key, (text, language) in self.translation_values.items()}
                receipt['applied_cue_ids'] = list(dict.fromkeys([*self.after, *self.translation_values]))
                receipt['applied_texts'].update(translated_texts)
            self.review_receipt = encode_snapshot(receipt)
            self.review_position = len(project.generation_metadata.get('glossary_review_jobs') or ())
            if receipt.get('source') == 'user_confirmed':
                self.manual_confirmations_after = self.after
        # The undo command owns only its edited cues. A long recognition
        # project can retain word evidence for thousands of other cues here.
        # Copying/replacing that whole map for one text edit stalled the GUI
        # and could overwrite unrelated later changes on undo.
        overrides = project.studio_state.get('term_word_overrides', {})
        self.overrides_present = 'term_word_overrides' in project.studio_state
        self.word_overrides_before = encode_snapshot({key: overrides[key] for key in self.after if key in overrides}) if glossary_ids is not None else None
        self.word_overrides_after = {}
        if self.glossary_after is not None:
            from ..glossary.terminology import remap_words
            from ..recognition.transcript_data import WordUnit
            from ..recognition.cue_word_alignment import cue_words
            from .studio_caption_timeline import independent_captions
            from .studio_edit_sequence import source_cue_id_of
            indep_caps = independent_captions(project)
            has_asr_evidence = bool(project.asr_evidence)
            for cue in project.cues:
                if cue.id not in self.after:
                    continue
                # A later case edit cannot turn previously derived or degraded
                # spans into acoustic evidence. Check the current source before
                # creating the next override, while its provenance is intact.
                if (
                    not indep_caps
                    and not has_asr_evidence
                    and not cue.evidence_refs
                    and cue.id not in overrides
                    and not (isinstance(cue.appearance_override, Mapping) and cue.appearance_override.get('_translation_display'))
                ):
                    aligned_words, source_alignment = (), 'missing_word_timestamps'
                else:
                    aligned_words, source_alignment = cue_words(project, cue, source_cue=cue if source_cue_id_of(cue.id) == cue.id else None)
                previous = overrides.get(cue.id, {})
                words = list(previous.get('words') or ()) if previous.get('text') == cue.text else []
                if not words and aligned_words:
                    # cue_words owns clip/independent-caption projection. Raw
                    # ASR rows use source time, which may differ after edits.
                    words = [{'text': w.text, 'start_ms': w.start_ms, 'end_ms': w.end_ms}
                             for w in aligned_words]
                if not words:
                    from .studio_caption_timeline import independent_captions
                    for ref in (() if independent_captions(project) else cue.evidence_refs):
                        row = project.asr_evidence.get(ref, {})
                        words.extend(copy.deepcopy(w) for w in row.get('words', [])
                                     if int(w.get('end_ms', 0)) > cue.start_ms
                                     and int(w.get('start_ms', 0)) < cue.end_ms)
                if words:
                    word_bounds_clipped = any(float(w.get('start_ms', float(w.get('start', 0))*1000)) < cue.start_ms
                        or float(w.get('end_ms', float(w.get('end', 0))*1000)) > cue.end_ms for w in words)
                    tokens = [WordUnit(float(w['start_ms']) / 1000 if 'start_ms' in w else float(w.get('start', 0)),
                                       float(w['end_ms']) / 1000 if 'end_ms' in w else float(w.get('end', 0)),
                                       str(w.get('text', w.get('word', ''))), float(w.get('probability', 0))) for w in words]
                    mapped = remap_words(cue.text, self.after[cue.id], tokens, cue.start_ms / 1000, cue.end_ms / 1000)
                    # Existing independent-caption words can straddle a cut.
                    # Clip only the outer interval; never invent inner anchors.
                    for word in mapped:
                        word.start = max(cue.start_ms / 1000, min(cue.end_ms / 1000, word.start))
                        word.end = max(word.start, min(cue.end_ms / 1000, word.end))
                    original_tokens = ''.join(w.text for w in tokens)
                    verified_tokens = (source_alignment == 'exact_token_text' and not word_bounds_clipped
                                       and ''.join(original_tokens.split()).casefold() == ''.join(cue.text.split()).casefold())
                    exact_source = (verified_tokens
                                    and [(w.start, w.end) for w in mapped] == [(w.start, w.end) for w in tokens])
                    # Deleting characters (stammer cleanup) leaves every
                    # remaining character on its own measured interval.
                    from ..glossary.terminology import deletion_embedding
                    compact_text = lambda value: ''.join(value.split())
                    intervals = {(w.start, w.end) for w in tokens}
                    deletion_only = (verified_tokens
                                     and deletion_embedding(compact_text(cue.text), compact_text(self.after[cue.id])) is not None
                                     and all((w.start, w.end) in intervals for w in mapped))
                    self.word_overrides_after[cue.id] = {
                        'text': self.after[cue.id], 'words': [{'text': w.text, 'start_ms': round(w.start*1000),
                                                             'end_ms': round(w.end*1000)} for w in mapped],
                        'alignment_provenance': ('case_only' if exact_source and cue.text.casefold() == self.after[cue.id].casefold()
                                                 else 'deletion_only' if deletion_only else 'term_local_mapping'),
                        'source_alignment': source_alignment,
                        'time_domain': 'cue',
                        'word_bounds_clipped_to_cue': word_bounds_clipped,
                    }
                else:
                    self.word_overrides_after[cue.id] = {
                        'text': self.after[cue.id], 'words': [],
                        'alignment_provenance': 'term_local_mapping',
                        'requires_acoustic_alignment': True,
                        'source_alignment': source_alignment,
                        'timing': 'segment-only-no-word-alignment',
                        'time_domain': 'cue',
                    }
            self.word_overrides_after = encode_snapshot(self.word_overrides_after)

    def _apply(self, values: Mapping[str, str]) -> None:
        def mutate() -> None:
            if self.proofread_after is not None:
                from ..glossary.proofread_retention import review_state
                if review_state(self.project)['round_id'] == self.proofread_round:
                    saved = review_state(self.project, create=True)
                    self.proofread_round = saved['round_id']
                    # The rollback fence owns the old mapping. Replace the
                    # directory and only the rows this command actually edits.
                    # Undo/redo data itself stays detached in the command bytes.
                    rows = dict(saved['rows'])
                    for key, record in marshal.loads(self.proofread_after if values is self.after else self.proofread_before).items():
                        if record is None:
                            rows.pop(key, None)
                        else:
                            rows[key] = record
                    self.project.studio_state['glossary_proofread_review'] = dict(saved, rows=rows)
            if self.translation_after is not None:
                from ..subtitle_rules.subtitle_translation import restore_snapshot
                restore_snapshot(self.project, self.translation_after if values is self.after else self.translation_before)
            if self.manual_confirmations_after is not None:
                confirmations = self.project.studio_state.setdefault('manual_caption_text', {})
                if values is self.after:
                    confirmations.update(self.manual_confirmations_after)
                else:
                    for key in self.after:
                        if key not in self.manual_confirmations_before:
                            confirmations.pop(key, None)
                    confirmations.update(self.manual_confirmations_before)
                    if not confirmations and not self.confirmations_present:
                        self.project.studio_state.pop('manual_caption_text', None)
            if self.review_receipt is not None:
                receipts = list(self.project.generation_metadata.get('glossary_review_jobs') or ())
                receipt = marshal.loads(self.review_receipt)
                if values is self.after:
                    receipts.insert(self.review_position, receipt)
                elif self.review_position < len(receipts) and receipts[self.review_position] == receipt:
                    receipts.pop(self.review_position)
                elif receipt in receipts:
                    receipts.remove(receipt)
                if receipts or self.review_present:
                    self.project.generation_metadata['glossary_review_jobs'] = receipts
                else:
                    self.project.generation_metadata.pop('glossary_review_jobs', None)
            if self.glossary_after is not None:
                forward = values is self.after
                self.project.glossary_ids = list(self.glossary_after if forward else self.glossary_before)
                overrides = marshal.loads(self.word_overrides_after if forward else self.word_overrides_before)
                current = self.project.studio_state.setdefault('term_word_overrides', {})
                for cue_id in self.after:
                    if cue_id in overrides:
                        current[cue_id] = overrides[cue_id]
                    else:
                        current.pop(cue_id, None)
                if not current and not self.overrides_present:
                    self.project.studio_state.pop('term_word_overrides', None)
            appearance_map = self.appearance_after if values is self.after else self.appearance_before
            for cue in self.project.cues:
                if cue.id in values:
                    cue.text = values[cue.id]
                if cue.id in self.appearance_before:
                    override = appearance_map[cue.id]
                    if not override:
                        cue.appearance_override = {}
                    elif len(override) == 1 and 'text_alignment' in override:
                        cue.appearance_override = {'text_alignment': dict(override['text_alignment'])}
                    else:
                        cue.appearance_override = copy.deepcopy(override)

        dirty = _field_domains(("text",))
        if self.translation_values:
            # Translation records live in generation_metadata. Local source
            # content revisions may reuse that immutable branch, so declare
            # its mutation for render/QC/persistence and undo/redo alike.
            dirty |= DirtyDomain.PROJECT_METADATA
            dirty |= DirtyDomain.CUE_STYLE
        if not values and self.translation_values:
            # Translation records do not change ASR/source-text quality.
            # Running a whole-source QC scan here blocked the bulk operation.
            dirty &= ~DirtyDomain.QC
        try:
            _commit_mutation(
                self.project, action_id=self.text(), dirty=dirty,
                cue_ids=set(values) | set(self.translation_values), mutate=mutate,
                changed=self.changed, snapshot_cues=bool(values or self.translation_values),
                studio_state_keys=('glossary_proofread_review','manual_caption_text','term_word_overrides'),
                replace_state_keys=('glossary_proofread_review',),
                generation_metadata_keys=('translations','translation_records','glossary_review_jobs'),
            )
        except Exception:
            if self.translation_before is not None:
                from ..subtitle_rules.subtitle_translation import restore_snapshot
                restore_snapshot(self.project, self.translation_before if values is self.after else self.translation_after)
            raise
        if (
            values
            and self.learning_observer is not None
            and self.origin in LEARNABLE_TEXT_ORIGINS
        ):
            try:
                self.learning_observer(self, values is self.before)
            except Exception:
                pass

    def redo(self) -> None:
        if getattr(self, '_initial_applied', False):
            self._initial_applied = False
            return
        self._apply(self.after)

    def undo(self) -> None:
        self._apply(self.before)


class EditCueIntervalsCommand(QUndoCommand):
    """Commit a whole timeline gesture, including track changes, atomically."""

    def __init__(self, project, values, changed=None):
        super().__init__("调整字幕时间与轨道")
        self.project, self.changed = project, changed
        # 2026-09-19 P0：values 的键可能是剪辑视图的派生 id（"源id#段id"），
        # 时间是序列域——解析回源 id 并映射回源域；裁边 cue 保持源计时。
        from .studio_edit_sequence import map_timing_to_source, source_cue_id_of
        from .studio_caption_timeline import independent_captions
        independent = independent_captions(project)
        source_by_id = {cue.id: cue for cue in project.cues}
        resolved: dict[str, tuple[int, int, str]] = {}
        for key, value in values.items():
            source_id = str(key) if independent else source_cue_id_of(str(key))
            cue = source_by_id.get(source_id)
            if cue is None:
                raise KeyError(f"edited cue no longer exists: {key}")
            mapped = map_timing_to_source(
                project, cue, int(value.start_ms), int(value.end_ms)
            )
            if mapped is None:
                mapped = (int(cue.start_ms), int(cue.end_ms))
            resolved[source_id] = (mapped[0], mapped[1], str(value.speaker_id))
        self.after = resolved
        self.before = {cue.id: (cue.start_ms, cue.end_ms, cue.speaker_id)
                       for cue in project.cues if cue.id in self.after}
        self._handoffs = _handoff_marks(cue for cue in project.cues if cue.id in self.after)
        if len(self.before) != len(self.after):
            raise KeyError("one or more edited cues no longer exist")
        if any(start < 0 or end-start < 50 for start, end, _ in self.after.values()):
            raise ValueError("subtitle interval must be at least 50ms")

    def _apply(self, values):
        def mutate():
            for cue in self.project.cues:
                if cue.id in values:
                    cue.start_ms, cue.end_ms, cue.speaker_id = values[cue.id]
                    if values is self.before:
                        _put_back_handoff(cue, self._handoffs)
        origin = self.before if values is self.after else self.after
        _commit_mutation(self.project, action_id=self.text(),
                         dirty=_field_domains(("start_ms", "end_ms", "speaker_id")) | DirtyDomain.ADVANCED_PREVIEW,
                         cue_ids=values, mutate=mutate, changed=self.changed, local_caption_state=True, studio_state_keys=("caption_timeline","term_word_overrides"),
                         moved_from={key: value[:2] for key, value in origin.items()})

    def redo(self): self._apply(self.after)

    def undo(self): self._apply(self.before)


class RepairDisplayHandoffsCommand(EditCueIntervalsCommand):
    """Undoable end-only policy repair; acoustic evidence and visual styles stay intact."""
    def __init__(self, project, ends, audit, changed=None):
        from .timeline_cue_gesture import CueInterval
        from ..subtitle_rules.display_timing import handoff_mark
        values={c.id:CueInterval(c.start_ms,ends[c.id],c.speaker_id) for c in project.cues if c.id in ends}
        super().__init__(project,values,changed)
        self.setText("收口说话人交接边界")
        self.before_audit=copy.deepcopy(project.generation_metadata.get('display_overlap_audit'))
        self.after_audit=copy.deepcopy(audit)
        self.transforms_before={c.id:copy.deepcopy(c.transform) for c in project.cues if c.id in self.after}
        self.transforms_after=copy.deepcopy(self.transforms_before)
        for key,(start,end,_) in self.after.items():
            if any(p['left']==key and p['classification']=='editorial_handoff' for p in audit.get('pairs_before',())):
                pair=next(p for p in audit['pairs_before'] if p['left']==key and p['classification']=='editorial_handoff')
                self.transforms_after[key]['display_handoff']=handoff_mark(
                    self.transforms_before[key],self.before[key][:2],end,pair['right'])

    def _apply(self,values):
        forward=values is self.after
        transforms=self.transforms_after if forward else self.transforms_before
        def mutate():
            for cue in self.project.cues:
                if cue.id in values:
                    cue.start_ms,cue.end_ms,cue.speaker_id=values[cue.id]
                    cue.transform=copy.deepcopy(transforms[cue.id])
            self.project.generation_metadata['display_overlap_audit']=(copy.deepcopy(self.after_audit) if forward
                else dict(status='user_undone',previous=copy.deepcopy(self.before_audit)))
        _commit_mutation(self.project,action_id=self.text(),dirty=_field_domains(('start_ms','end_ms','transform'))|
            DirtyDomain.ADVANCED_PREVIEW|DirtyDomain.PROJECT_METADATA,cue_ids=values,mutate=mutate,
            changed=self.changed,sync_caption_words=False,generation_metadata_keys=('display_overlap_audit',))


class BridgeShortGapsCommand(EditCueIntervalsCommand):
    """Undoable end-only bridge of caption gaps of 0.5 s or less (2026-10-10)."""
    def __init__(self, project, ends, changed=None, *, audit=None):
        from .timeline_cue_gesture import CueInterval
        values={c.id:CueInterval(c.start_ms,ends[c.id],c.speaker_id) for c in project.cues if c.id in ends}
        super().__init__(project,values,changed)
        self.setText("衔接短间隙")
        from ..subtitle_rules.display_continuity import FINAL_HANDOFF_VERSION, VERSION
        self.transforms_before = {c.id:copy.deepcopy(c.transform) for c in project.cues if c.id in self.after}
        self.transforms_after = copy.deepcopy(self.transforms_before)
        self.audit_before=copy.deepcopy(project.generation_metadata.get('display_handoff_audit'))
        self.audit_after=copy.deepcopy(audit)
        decisions = {row["cue_id"]:row for row in audit or () if row.get("bridged")}
        speakers = {cue.id:cue.speaker_id for cue in project.cues}
        for key,(start,end,_) in self.after.items():
            successor = decisions.get(key, {}).get("successor_id")
            self.transforms_after[key]['display_handoff'] = dict(version=FINAL_HANDOFF_VERSION if key in decisions else VERSION,
                base_display_interval_ms=list(self.before[key][:2]),display_interval_ms=[start,end],
                successor_id=successor, successor_speaker=speakers.get(successor),
                reason='bounded_display_continuation',stage='studio_bridge_short_gaps',speech_evidence_changed=False)

    def _apply(self, values):
        transforms = self.transforms_after if values is self.after else self.transforms_before
        def mutate():
            for cue in self.project.cues:
                if cue.id in values:
                    cue.start_ms,cue.end_ms,cue.speaker_id=values[cue.id]
                    cue.transform=copy.deepcopy(transforms[cue.id])
            report=self.audit_after if values is self.after else self.audit_before
            if report is None:
                self.project.generation_metadata.pop('display_handoff_audit',None)
            else:
                self.project.generation_metadata['display_handoff_audit']=copy.deepcopy(report)
        _commit_mutation(self.project,action_id=self.text(),
            dirty=_field_domains(('start_ms','end_ms','transform')) | DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.PROJECT_METADATA,
            cue_ids=values,mutate=mutate,changed=self.changed)


class BatchTimingCommand(QUndoCommand):
    def __init__(self, project: SubtitleProject, values: Mapping[str, tuple[int, int]], text: str = "Timing offset", changed: ChangedCallback | None = None) -> None:
        super().__init__(text)
        # 2026-09-19 P0：values 键可能是剪辑视图派生 id——解析回源 id
        # （输入时间本身来自 project.cues 报告，已是源域，不做映射）。
        from .studio_edit_sequence import source_cue_id_of
        self.project, self.changed = project, changed
        independent = project.render_settings.get('_cue_domain') == 'timeline'
        self.after = {(str(k) if independent else source_cue_id_of(str(k))): tuple(map(int, v)) for k, v in values.items()}
        self.before = {cue.id: (cue.start_ms, cue.end_ms) for cue in project.cues if cue.id in self.after}
        self._handoffs = _handoff_marks(cue for cue in project.cues if cue.id in self.after)
        if len(self.before) != len(self.after):
            raise KeyError("one or more cues were not found")

    def _apply(self, values: Mapping[str, tuple[int, int]]) -> None:
        def mutate() -> None:
            for cue in self.project.cues:
                if cue.id in values:
                    cue.start_ms, cue.end_ms = values[cue.id]
                    if values is self.before:
                        _put_back_handoff(cue, self._handoffs)

        # Only start/end and the hand-off note change: this command owns their rollback, so the
        # transaction does not deep-copy every target cue (all of them for
        # "shift all subtitles": ~1 s of copies on 10,000 cues per redo/undo).
        from .cue_delta import owned_timing_rollback
        with owned_timing_rollback(self.project, values.keys()):
            _commit_mutation(
                self.project,
                action_id=self.text(),
                local_caption_state=True, studio_state_keys=("caption_timeline","term_word_overrides"),
                dirty=_field_domains(("start_ms", "end_ms")),
                cue_ids=values.keys(),
                mutate=mutate,
                changed=self.changed,
                snapshot_cues=False,
                moved_from=self.before if values is self.after else self.after,
            )

    def redo(self): self._apply(self.after)
    def undo(self): self._apply(self.before)


def set_cues_timing_offset_command(project: SubtitleProject, cue_ids: Iterable[str], offset_ms: int, *, text: str = "Timing offset", changed: ChangedCallback | None = None) -> BatchTimingCommand:
    from ..projects.project_range import captions_end_ms
    selected = {str(item) for item in cue_ids}
    duration = captions_end_ms(project)
    changes: dict[str, tuple[int, int]] = {}
    for cue in project.cues:
        if cue.id not in selected:
            continue
        start = max(0, cue.start_ms + int(offset_ms))
        end = cue.end_ms + int(offset_ms)
        if duration:
            end = min(duration, end)
        if end <= start:
            continue
        # A single command stores per-cue values while preserving one undo step.
        changes[cue.id] = (start, end)
    if not changes:
        raise ValueError("offset would create invalid timing")
    return BatchTimingCommand(project, changes, text, changed)
