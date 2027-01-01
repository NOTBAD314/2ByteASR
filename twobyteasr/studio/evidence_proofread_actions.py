"""Review-only evidence. A checked, immutable set of character spans is the unit of approval."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING

from ..i18n import tr
from ..projects.document_read import read_selected
from ..subtitle_rules.machine_text_policy import machine_text_allowed
from ..timeline.caption_locks import locked_ids
from ..timeline.studio_caption_timeline import locked_caption_speakers
from ..timeline.studio_commands import BatchReplaceTextCommand, MutationOrigin
from .director_guard import editor_idle
from .studio_reasr import protected_reasr_ids

if TYPE_CHECKING:
    from ..recognition.evidence_graph import EvidenceCard


def _hash(items):
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode("utf8")).hexdigest()


class ExceptionsList:
    """A private exception for this spelling of this entity in this film. Store no transcript."""

    def __init__(self, project):
        from ..runtime_paths import user_data_root

        self.path = Path(user_data_root()) / "evidence-proofread" / "exceptions.sqlite3"
        self.scope = _hash([project.project_id, project.media.fingerprint or str(project.media.path)])

    @staticmethod
    def key(card):
        return _hash([card.entity_id, card.before, card.after])

    def entries(self):
        if not self.path.exists():
            return set()
        with closing(sqlite3.connect(self.path, timeout=.3)) as db:
            return {item[0] for item in db.execute("SELECT pair FROM exceptions WHERE film=?", (self.scope,))}

    def set_ignored(self, card, value):
        if not card.before or not card.after or not card.entity_id:
            raise ValueError("missing spelling")
        self.path.parent.mkdir(exist_ok=True, parents=True)
        with closing(sqlite3.connect(self.path, timeout=.3)) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS exceptions(film TEXT, pair TEXT, PRIMARY KEY(film,pair))")
            db.execute("INSERT OR IGNORE INTO exceptions VALUES (?,?)" if value else
                       "DELETE FROM exceptions WHERE film=? AND pair=?", (self.scope, self.key(card)))


def revision(page):
    """The same film, session and edit head. The media and plain-text fallback can change without a command."""
    from .text_search_snapshot import text_key
    from ..timeline.studio_edit_sequence import sequence_of

    project = page.project
    if project is None:
        return None
    return (id(project), getattr(getattr(page, "session", None), "generation", None),
            getattr(getattr(project, "_studio_state_runtime", None), "revision", 0),
            page.undo_stack.index(), text_key(project, mode="original"),
            repr(sequence_of(project).to_dict()), tuple(project.glossary_ids),
            frozenset(locked_caption_speakers(project, page)))


def idle(page):
    from ..subtitle_rules import listen_label_set

    listen = getattr(page, "_listen_controller", None)
    editor = getattr(getattr(listen, "strip", None), "editor", None)
    return (editor_idle(page) and listen_label_set.info(page.project) is None
            and not (editor is not None and editor.isVisible()))


@dataclass(frozen=True)
class Change:
    cue_id: str
    speaker: str
    start_ms: int
    end_ms: int
    before: str
    after: str
    cards: tuple[EvidenceCard, ...]


def planned_changes(page, cards, *, ignored=()):
    """Resolve occurrences, never a global string replace. Reject an ambiguous set as a whole."""
    from .studio_cue_table import _cue_explicitly_confirmed

    if not cards or not idle(page):
        return ()
    project = page.project
    grouped = defaultdict(list)
    first = cards[0]
    for card in cards:
        if (not card.entity_id or card.entity_id != first.entity_id or card.after != first.after
                or len(cards) > 1 and not card.batchable
                or card.review_only
                or not card.before or not card.after.strip() or card.before == card.after or card.protected
                or ExceptionsList.key(card) in ignored or not 0 <= card.start < card.end <= len(card.text)
                or card.text[card.start:card.end] != card.before):
            return ()
        grouped[card.cue_id].append(card)
    cues = read_selected(project, grouped)
    if (len(cues) != len(grouped) or locked_ids(project, page, grouped)
            or protected_reasr_ids(project, cues, locked_caption_speakers(project, page))):
        return ()
    changes = []
    for cue in cues:
        if (cue.original_text and cue.original_text != cue.text) or _cue_explicitly_confirmed(project, cue):
            return ()
        row = sorted(grouped[cue.id], key=lambda item: item.start)
        result, end = [], 0
        for item in row:
            if (item.start < end or item.text != cue.text or item.speaker_id != cue.speaker_id
                    or (item.start_ms, item.end_ms) != (cue.start_ms, cue.end_ms)):
                return ()
            result.extend((cue.text[end:item.start], item.after))
            end = item.end
        after = "".join(result) + cue.text[end:]
        if not machine_text_allowed(cue.text, after) or after == cue.text:
            return ()
        changes.append(Change(cue.id, cue.speaker_id, cue.start_ms, cue.end_ms, cue.text, after, tuple(row)))
    return tuple(changes)


def adopt(page, preview, expected):
    """One click accepts exactly these diffs. No callback from OCR, playback or ASR calls this."""
    if not preview or not idle(page) or revision(page) != expected:
        return False
    project = page.project
    cards = tuple(card for change in preview for card in change.cards)
    if planned_changes(page, cards, ignored=ExceptionsList(project).entries()) != preview:
        return False
    receipt = dict(kind="evidence_proofread", source="user_confirmed", project_id=project.project_id,
                   media_fingerprint=project.media.fingerprint, media_path=str(project.media.path),
                   canonical=cards[0].after, entity_id=cards[0].entity_id, audio_verified_by_model=False,
                   confirmed_occurrences=[dict(cue_id=c.cue_id, start_ms=c.start_ms, end_ms=c.end_ms,
                                               text=c.text, alias=c.before, span=[c.start, c.end]) for c in cards])
    values = {change.cue_id: change.after for change in preview}
    from ..projects.save_ownership import access
    with access(project):
        command = BatchReplaceTextCommand(project, values, origin=MutationOrigin.MODEL_ADOPTION,
                                          glossary_ids=project.glossary_ids, review_receipt=receipt,
                                          changed=page._changed)
    command.setText(tr("采用听校建议"))
    command.memory_origin = "model_adoption"

    def written():
        return {c.id: c.text for c in read_selected(command.project, values)} == values

    command.first_check = written
    page.undo_stack.push(command)
    return command.failure is None and {c.id: c.text for c in read_selected(project, values)} == values
