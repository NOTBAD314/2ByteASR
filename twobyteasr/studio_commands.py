"""QUndoStack commands for all mutable Subtitle Studio project operations."""

from __future__ import annotations

import copy
import uuid
from typing import Callable, Iterable, Mapping

from PySide6.QtGui import QUndoCommand

from .studio_project import StudioCue, StudioSpeaker, SubtitleProject


ChangedCallback = Callable[[], None]


def cue_by_id(project: SubtitleProject, cue_id: str) -> StudioCue:
    for cue in project.cues:
        if cue.id == cue_id:
            return cue
    raise KeyError(f"cue not found: {cue_id}")


class SetCueFieldsCommand(QUndoCommand):
    def __init__(
        self,
        project: SubtitleProject,
        cue_id: str,
        changes: Mapping[str, object],
        text: str,
        changed: ChangedCallback | None = None,
    ) -> None:
        super().__init__(text)
        self.project = project
        self.cue_id = str(cue_id)
        cue = cue_by_id(project, self.cue_id)
        self.before = {key: copy.deepcopy(getattr(cue, key)) for key in changes}
        self.after = {key: copy.deepcopy(value) for key, value in changes.items()}
        self.changed = changed

    def _apply(self, values: Mapping[str, object]) -> None:
        cue = cue_by_id(self.project, self.cue_id)
        for key, value in values.items():
            if key not in StudioCue.__dataclass_fields__:
                raise AttributeError(key)
            setattr(cue, key, copy.deepcopy(value))
        cue.validate()
        if self.changed:
            self.changed()

    def redo(self) -> None:
        self._apply(self.after)

    def undo(self) -> None:
        self._apply(self.before)

    def mergeWith(self, other: QUndoCommand) -> bool:
        if not isinstance(other, SetCueFieldsCommand):
            return False
        if self.cue_id != other.cue_id or set(self.after) != set(other.after):
            return False
        if set(self.after) != {"text"}:
            return False
        self.after = copy.deepcopy(other.after)
        return True

    def id(self) -> int:
        return 0x2B17 if set(self.after) == {"text"} else -1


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
        translations = self.project.generation_metadata.setdefault("translations", {})
        if not isinstance(translations, dict):
            translations = {}
            self.project.generation_metadata["translations"] = translations
        if value:
            translations[self.cue_id] = value
        else:
            translations.pop(self.cue_id, None)
        if self.changed:
            self.changed()

    def redo(self) -> None:
        self._apply(self.after)

    def undo(self) -> None:
        self._apply(self.before)

    def mergeWith(self, other: QUndoCommand) -> bool:
        if not isinstance(other, SetCueTranslationCommand) or self.cue_id != other.cue_id:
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
    ) -> None:
        super().__init__(text)
        self.project = project
        self.before = copy.deepcopy(project.cues)
        self.after = copy.deepcopy(list(replacement))
        self.changed = changed

    def _apply(self, cues: list[StudioCue]) -> None:
        self.project.cues = copy.deepcopy(cues)
        self.project.validate()
        if self.changed:
            self.changed()

    def redo(self) -> None:
        self._apply(self.after)

    def undo(self) -> None:
        self._apply(self.before)


def _validate_speaker_references(project: SubtitleProject) -> None:
    speaker_ids = {speaker.id for speaker in project.speakers}
    dangling = sorted({cue.speaker_id for cue in project.cues if cue.speaker_id not in speaker_ids})
    if dangling:
        raise ValueError(f"cue references missing speakers: {', '.join(dangling)}")


class SpeakerStateCommand(QUndoCommand):
    """Atomic snapshot for speaker metadata and all affected cue references."""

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
        self.before_cues = copy.deepcopy(project.cues)
        self.after_speakers = copy.deepcopy(list(speakers))
        self.after_cues = copy.deepcopy(list(cues))
        self.changed = changed

    def _apply(self, speakers: list[StudioSpeaker], cues: list[StudioCue]) -> None:
        self.project.speakers = copy.deepcopy(speakers)
        self.project.cues = copy.deepcopy(cues)
        self.project.validate()
        _validate_speaker_references(self.project)
        if self.changed:
            self.changed()

    def redo(self) -> None:
        self._apply(self.after_speakers, self.after_cues)

    def undo(self) -> None:
        self._apply(self.before_speakers, self.before_cues)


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
        allowed = {"name", "color", "style_id"}
        for key, value in changes.items():
            if key not in allowed:
                raise AttributeError(key)
            setattr(speaker, key, copy.deepcopy(value))
        speaker.validate()
        super().__init__(project, speakers, project.cues, text, changed)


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
        cues = copy.deepcopy(project.cues)
        for cue in cues:
            if cue.speaker_id != source_id:
                continue
            cue.speaker_id = target_id
            if cue.style_id == source.style_id:
                cue.style_id = target.style_id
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
        cues = copy.deepcopy(project.cues)
        changed_count = 0
        for cue in cues:
            if cue.id in selected and cue.speaker_id != target_id:
                cue.speaker_id = target_id
                changed_count += 1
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
        text: str,
        changed: ChangedCallback | None = None,
    ) -> None:
        super().__init__(text)
        self.project = project
        self.cue_id = cue_id
        cue = cue_by_id(project, cue_id)
        self.before_cue = {key: copy.deepcopy(getattr(cue, key)) for key in cue_changes}
        self.after_cue = copy.deepcopy(dict(cue_changes))
        self.before_styles = copy.deepcopy(project.styles)
        self.before_effects = copy.deepcopy(project.effects)
        self.after_styles = copy.deepcopy(styles if styles is not None else project.styles)
        self.after_effects = copy.deepcopy(effects if effects is not None else project.effects)
        self.changed = changed

    def _apply(self, cue_values, styles, effects) -> None:
        cue = cue_by_id(self.project, self.cue_id)
        for key, value in cue_values.items():
            setattr(cue, key, copy.deepcopy(value))
        self.project.styles = copy.deepcopy(styles)
        self.project.effects = copy.deepcopy(effects)
        self.project.validate()
        if self.changed:
            self.changed()

    def redo(self) -> None:
        self._apply(self.after_cue, self.after_styles, self.after_effects)

    def undo(self) -> None:
        self._apply(self.before_cue, self.before_styles, self.before_effects)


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
        styles=None,
        effects=None,
        text: str,
        changed: ChangedCallback | None = None,
    ) -> None:
        super().__init__(text)
        self.project = project
        selected = {str(cue_id) for cue_id in cue_ids}
        if not selected:
            raise ValueError("at least one cue is required")
        self.before = {
            cue.id: (cue.style_id, cue.effect_id)
            for cue in project.cues
            if cue.id in selected
        }
        if len(self.before) != len(selected):
            raise KeyError("one or more cues were not found")
        self.after = {
            cue_id: (str(style_id), str(effect_id)) for cue_id in self.before
        }
        self.before_styles = copy.deepcopy(project.styles)
        self.before_effects = copy.deepcopy(project.effects)
        self.after_styles = copy.deepcopy(styles if styles is not None else project.styles)
        self.after_effects = copy.deepcopy(effects if effects is not None else project.effects)
        self.changed = changed

    def _apply(self, values, styles, effects) -> None:
        for cue in self.project.cues:
            presentation = values.get(cue.id)
            if presentation is not None:
                cue.style_id, cue.effect_id = presentation
        self.project.styles = copy.deepcopy(styles)
        self.project.effects = copy.deepcopy(effects)
        self.project.validate()
        if self.changed:
            self.changed()

    def redo(self) -> None:
        self._apply(self.after, self.after_styles, self.after_effects)

    def undo(self) -> None:
        self._apply(self.before, self.before_styles, self.before_effects)

    def id(self) -> int:
        return self.COMMAND_ID

    def mergeWith(self, other: QUndoCommand) -> bool:
        if not isinstance(other, SetCuesPresentationCommand):
            return False
        if self.project is not other.project or self.before.keys() != other.before.keys():
            return False
        self.after = copy.deepcopy(other.after)
        self.after_styles = copy.deepcopy(other.after_styles)
        self.after_effects = copy.deepcopy(other.after_effects)
        self.setText(other.text())
        # PySide can retain the merged Python wrapper until a later GC pass.
        # Release its 10k-cue payload immediately instead of retaining it per edit.
        other.before.clear()
        other.after.clear()
        other.before_styles = []
        other.before_effects = {}
        other.after_styles = []
        other.after_effects = {}
        other.changed = None
        return True


def split_cue_command(
    project: SubtitleProject,
    cue_id: str,
    split_ms: int,
    left_text: str,
    right_text: str,
    changed: ChangedCallback | None = None,
) -> ReplaceCuesCommand:
    cue = cue_by_id(project, cue_id)
    split_ms = int(split_ms)
    if split_ms <= cue.start_ms or split_ms >= cue.end_ms:
        raise ValueError("split position must be inside the cue")
    left = copy.deepcopy(cue)
    right = copy.deepcopy(cue)
    left.end_ms = split_ms
    left.text = str(left_text)
    right.id = f"{cue.id}-split-{uuid.uuid4().hex[:8]}"
    right.start_ms = split_ms
    right.text = str(right_text)
    replacement: list[StudioCue] = []
    for item in project.cues:
        if item.id == cue_id:
            replacement.extend((left, right))
        else:
            replacement.append(copy.deepcopy(item))
    return ReplaceCuesCommand(project, replacement, "Split subtitle", changed)


def merge_cues_command(
    project: SubtitleProject,
    cue_ids: Iterable[str],
    changed: ChangedCallback | None = None,
) -> ReplaceCuesCommand:
    selected = set(str(item) for item in cue_ids)
    matches = [cue for cue in project.cues if cue.id in selected]
    if len(matches) < 2:
        raise ValueError("at least two cues are required for merge")
    matches.sort(key=lambda item: (item.start_ms, item.end_ms, item.id))
    merged = copy.deepcopy(matches[0])
    merged.start_ms = min(item.start_ms for item in matches)
    merged.end_ms = max(item.end_ms for item in matches)
    merged.text = "".join(item.text for item in matches)
    merged.original_text = "".join(item.original_text for item in matches)
    merged.evidence_refs = list(
        dict.fromkeys(ref for item in matches for ref in item.evidence_refs)
    )
    first_index = min(index for index, item in enumerate(project.cues) if item.id in selected)
    replacement = [copy.deepcopy(item) for item in project.cues if item.id not in selected]
    replacement.insert(first_index, merged)
    return ReplaceCuesCommand(project, replacement, "Merge subtitles", changed)


def delete_cues_command(
    project: SubtitleProject,
    cue_ids: Iterable[str],
    changed: ChangedCallback | None = None,
) -> ReplaceCuesCommand:
    selected = set(str(item) for item in cue_ids)
    replacement = [copy.deepcopy(item) for item in project.cues if item.id not in selected]
    if len(replacement) == len(project.cues):
        raise ValueError("no matching cues to delete")
    return ReplaceCuesCommand(project, replacement, "Delete subtitles", changed)


def add_cue_command(
    project: SubtitleProject,
    cue: StudioCue,
    changed: ChangedCallback | None = None,
) -> ReplaceCuesCommand:
    if any(item.id == cue.id for item in project.cues):
        raise ValueError(f"duplicate cue id {cue.id}")
    replacement = [*copy.deepcopy(project.cues), copy.deepcopy(cue)]
    replacement.sort(key=lambda item: (item.start_ms, item.end_ms, item.id))
    return ReplaceCuesCommand(project, replacement, "Add subtitle", changed)
