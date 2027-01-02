"""What a person does with a held sentence (``recognition.held_sentences``), each as one undo step.

Placing one adds a caption with the recognizer's own words at the time the person
chose. No caption that is there changes, and a sentence is never placed by the
program itself. The caption counts as typed by hand: recognizing again leaves it alone.
"""
from __future__ import annotations

import copy
import uuid

from PySide6.QtGui import QUndoCommand

from ..projects.studio_project import StudioCue
from ..projects.studio_runtime_state import DirtyDomain
from ..recognition.held_sentences import DISMISSED, KEY, PLACED, add_runs
from .hand_typed import HandedOn
from .studio_commands import MutationOrigin, SpliceCuesCommand, _commit_mutation

SHORTEST_MS = 50


def placement_problem(project, start_ms, end_ms, speaker_id, locked=()) -> str:
    """Why a caption cannot be put there; '' when it can (Chinese source text)."""
    from .studio_caption_timeline import independent_captions
    from .studio_edit_sequence import timeline_duration_ms
    if start_ms is None or end_ms is None:
        return '先听一遍，定好开头和结尾'
    if end_ms - start_ms < SHORTEST_MS:
        return '结尾要在开头之后'
    total = int(timeline_duration_ms(project) or project.media.duration_ms or 0)
    if start_ms < 0 or total and end_ms > total:
        return '时间超出了时间轴'
    if not independent_captions(project) and project.cues:
        return '这个工程还没有转换成时间轴字幕'
    if speaker_id not in {speaker.id for speaker in project.speakers}:
        return '先选一条字幕轨'
    if speaker_id in set(locked):
        return '轨道已锁定，请先解锁'
    if any(cue.speaker_id == speaker_id and cue.start_ms < end_ms and start_ms < cue.end_ms for cue in project.cues):
        return '这条轨在这段时间里已经有字幕，不会替你改它；请改时间、换一条轨，或先自己缩短那条字幕'
    return ''


def likely_track(project, row, locked=()) -> str:
    """The track a sentence most likely belongs to: the speaker the service named, else the one beside it."""
    known = [speaker.id for speaker in project.speakers if speaker.id not in set(locked)]
    if row.get('speaker') in known:
        return row['speaker']
    at = row.get('start_ms') or 0
    near = min((cue for cue in project.cues if cue.speaker_id in known),
               key=lambda cue: (max(cue.start_ms - at, at - cue.end_ms, 0), cue.start_ms), default=None)
    return near.speaker_id if near is not None else known[0] if known else ''


def _decide(project, row_id, value) -> None:
    state = copy.deepcopy(project.generation_metadata[KEY])
    decisions = dict(state.get('decisions') or {})
    if value is None:
        decisions.pop(row_id, None)
    else:
        decisions[row_id] = copy.deepcopy(value)
    project.generation_metadata[KEY] = dict(state, decisions=decisions)


class PlaceHeldSentenceCommand(SpliceCuesCommand):
    also_dirty = DirtyDomain.PROJECT_METADATA
    also_generation_keys = (KEY,)

    def __init__(self, project, row, start_ms, end_ms, speaker_id, locked=(), changed=None):
        problem = placement_problem(project, start_ms, end_ms, speaker_id, locked)
        if problem:
            raise ValueError(problem)
        start_ms, end_ms = int(start_ms), int(end_ms)
        beside = min((cue for cue in project.cues if cue.speaker_id == speaker_id),
                     key=lambda cue: abs(cue.start_ms - start_ms), default=None)
        cue = StudioCue(id=f'cue-{uuid.uuid4().hex[:10]}', start_ms=start_ms, end_ms=end_ms, text=row['text'],
                        original_text=row['text'], speaker_id=speaker_id,
                        style_id=beside.style_id if beside is not None else 'default',
                        # The recognizer's punctuation, not a person's: the project's punctuation setting applies.
                        appearance_override={'manual_punctuation_epoch': -1})
        order = (cue.start_ms, cue.end_ms, cue.id)
        index = next((position for position, other in enumerate(project.cues)
                      if (other.start_ms, other.end_ms, other.id) > order), len(project.cues))
        super().__init__(project, index, 0, (cue,), '放进识别服务返回的句子', changed, MutationOrigin.USER_EDIT,
                         selection_after=cue.id)
        self._hand_typed = HandedOn(project, [([], [cue])], typed=True)
        self.cue_id, self.row_id = cue.id, row['id']
        self._decision_before = copy.deepcopy((project.generation_metadata[KEY].get('decisions') or {}).get(row['id']))

    def also(self, forward):
        _decide(self.project, self.row_id, dict(status=PLACED, cue_id=self.cue_id) if forward else self._decision_before)

    def journal_scope(self):
        """What the edit history compares: this caption, its own entries and this one decision."""
        paths = {('generation_metadata', KEY, 'decisions', self.row_id)}
        paths.update(('studio_state', *path, self.cue_id) for path in
                     (('manual_caption_text',), ('term_word_overrides',), ('caption_timeline', 'instances')))
        paths.update(('generation_metadata', *path, self.cue_id) for path in
                     (('translations',), ('translation_records', 'records')))
        return {self.cue_id}, paths


class DecideHeldSentencesCommand(QUndoCommand):
    """「不需要」 for these sentences, or list them again. No caption changes."""

    def __init__(self, project, ids, dismiss=True, changed=None):
        super().__init__('标记识别句不需要' if dismiss else '重新列出识别句')
        self.project, self.changed = project, changed
        self.before = copy.deepcopy(project.generation_metadata[KEY].get('decisions') or {})
        self.after = {key: value for key, value in self.before.items() if key not in set(ids)}
        if dismiss:
            self.after.update({key: dict(status=DISMISSED) for key in ids})

    def _apply(self, decisions):
        def mutate():
            self.project.generation_metadata[KEY] = dict(self.project.generation_metadata[KEY],
                                                         decisions=copy.deepcopy(decisions))
        _metadata_step(self, mutate)

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


class AddHeldSentencesCommand(QUndoCommand):
    """A stretch was recognized again and gave no caption: its sentences join the list all the same."""

    def __init__(self, project, state, changed=None):
        super().__init__('留下没放进字幕的识别句')
        self.project, self.changed = project, changed
        self.before = copy.deepcopy(project.generation_metadata.get(KEY))
        holder = {} if self.before is None else {KEY: copy.deepcopy(self.before)}
        add_runs(holder, state)
        self.after = holder.get(KEY)

    def _apply(self, state):
        def mutate():
            if state is None:
                self.project.generation_metadata.pop(KEY, None)
            else:
                self.project.generation_metadata[KEY] = copy.deepcopy(state)
        _metadata_step(self, mutate)

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


def _metadata_step(command, mutate):
    _commit_mutation(command.project, action_id='held_sentence_decision',
                     dirty=DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE, cue_ids=(), mutate=mutate,
                     changed=command.changed, snapshot_cues=False, studio_state_keys=(), generation_metadata_keys=(KEY,))
