"""Cut, join, delete, insert captions and change who speaks, from the proofread page (2026-12-22).

Each is one undo step of the document the page shows: Studio's own stack when Studio has it open, the page's
private one otherwise. What the review knows about a caption (what was heard, remarks, answers) goes with its
words into the halves of a cut and into the sentence joined, and comes back with undo.
"""
from __future__ import annotations

from difflib import SequenceMatcher
from uuid import uuid4

from PySide6.QtGui import QUndoCommand

from ..i18n import tr
from .proofread_retention import put_records, review_state, row_record
from .proofread_rules import text_version

INSERT_MS, SHORTEST_MS = 2000, 120


class _ReviewFollows(QUndoCommand):
    """The review's records of the captions a structural edit touched."""

    def __init__(self, project, after, before=None, label=""):
        """``before``: what undo puts back for captions the review had no record of (what was heard, their remarks)."""
        super().__init__(label or tr("校对记录"))
        self.project = project
        rows = review_state(project)["rows"]
        self.before = {key: rows.get(key) or (before or {}).get(key) for key in after}
        self.after = after

    def _apply(self, records):
        from ..projects.studio_runtime_state import DirtyDomain, state_for
        with state_for(self.project).transaction(self.project, action_id=self.text(), dirty=DirtyDomain.AUTOSAVE,
                                                 affected_cue_ids=tuple(records), snapshot_cues=False):
            put_records(self.project, records)

    def redo(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


# ---- where the edit goes ------------------------------------------------------------
def _host(page):
    """(project, the page whose undo stack takes the edit, what it calls afterwards)"""
    project, studio = page._live_project()
    if project is None:
        return None, None, None
    host = studio or page._standalone
    if host is None:
        from .glossary_proofread import _StandalonePage
        host = page._standalone = _StandalonePage(project)
        page._bind_stack(host.session.undo_stack)
    changed = studio.cue_controller.model_changed if studio is not None else host._changed
    return project, host, changed


def _locked(page, project, cues):
    """The captions that Studio keeps from being changed."""
    from ..studio.studio_text_tools import cue_locked, locked_caption_ids
    timeline = getattr(page._live_project()[1], "timeline", None)
    ids = locked_caption_ids(project, timeline)
    return {cue.id for cue in cues if cue_locked(cue, ids)}


def _push(page, host, command, label, records=None, rows=()):
    """``records(project)`` is asked once the captions have changed: the new halves have their names only then.
    ``rows``: the ones whose words the edit moves."""
    project = page._live_project()[0]
    before = {row["cue_id"]: row_record(row) for row in rows}
    page._writing = True
    from ..studio.rehearsal import one_step
    try:
        with one_step(host.session.undo_stack, project, label) as step:
            step.push(command)
            if step.refused:
                return False
            after = records(step.project) if records is not None else {}
            if after:
                step.push(_ReviewFollows(step.project, after, before))
    finally:
        page._writing = False
    page._structure_changed()
    return True


def _fresh(page, project, ids):
    """The rows still say what the project says."""
    texts = {cue.id: cue.text for cue in project.cues}
    for cue_id in ids:
        row = page._by_id.get(cue_id)
        if cue_id not in texts or row is None or row["target"].storage == "cue" and row["target"].cue_id == cue_id \
                and texts[cue_id] != row["base"]:
            page._sync_from_project()
            return False
    return True


def cue_ids_of(page, keys, *, translations=True):
    """The project's captions behind these rows, in the order of time."""
    project, _studio = page._live_project()
    order = {cue.id: number for number, cue in enumerate(project.cues)}
    found = set()
    for key in keys:
        row = page._by_id.get(key)
        if row is None:
            continue
        for field in row.get("group_fields", (key,)) if translations else (row.get("group_id", key),):
            other = page._by_id.get(field)
            if other is not None and other["target"].storage == "cue" and (
                    translations or other["target"].layer == "original"):
                found.add(other["target"].cue_id)
    return sorted((cue_id for cue_id in found if cue_id in order), key=order.get)


# ---- the review's records -----------------------------------------------------------
def _mapped(text, other, place):
    """Where ``place`` of ``text`` is in ``other``."""
    if text == other:
        return place
    for kind, a, b, c, d in SequenceMatcher(None, text, other, autojunk=False).get_opcodes():
        if a <= place <= b:
            return c + place - a if kind == "equal" else d if place == b else c
    return len(other)


def _moved(issue, by, text):
    """``issue`` after its words moved ``by`` letters, in ``text``."""
    from .glossary_proofread import _context
    a, b = issue["span"][0] + by, issue["span"][1] + by
    kept = {key: value for key, value in issue.items() if key != "anchor"}
    return dict(kept, span=(a, b), context=_context(text, a, b))


def _part(record, start, end, text):
    """The record of ``text``, which stands at ``start`` to ``end`` in the record's own text."""
    issues = []
    for issue in record["issues"]:
        a, b = issue["span"]
        length = len(issue["replacement"]) if issue.get("checked") else b - a
        if issue.get("stale") or not start <= a <= a + length <= end:
            continue
        issues.append(_moved(issue, -start, text))
    return dict(record, base=text, issues=issues)


def _split_records(row, cut_right, left_text, right_text, right_id):
    record = row_record(row)
    record.pop("moves", None)
    base, origin = row["base"], row["origin"]
    at = _mapped(base, origin, cut_right)
    halves = {}
    for cue_id, start, end, text, heard in ((row["cue_id"], 0, len(left_text), left_text, origin[:at].rstrip()),
                                            (right_id, cut_right, len(base), right_text, origin[at:].lstrip())):
        half = _part(record, start, end, text)
        target = dict(record["target"], cue_id=cue_id) if record.get("target") else None
        halves[cue_id] = dict(half, cue_id=cue_id, target=target, text_sha=text_version(text),
                              origin=text if base == origin else heard or text)
    return halves


def _joined_records(rows, text, kept):
    issues, origins, at, retained = [], [], 0, False
    for row in rows:
        record = row_record(row)
        start = text.find(row["base"], at)
        if start < 0:
            return {}
        issues.extend(_moved(issue, start, text) for issue in record["issues"] if not issue.get("stale"))
        origins.append((text[at:start], row["origin"]))
        at = start + len(row["base"])
        retained = retained or record["retained"]
    record = row_record(rows[0])
    record.pop("moves", None)
    heard = "".join(gap + origin for gap, origin in origins)
    record.update(cue_id=kept, base=text, text_sha=text_version(text), origin=heard, issues=issues, retained=retained,
                  dismissed=all(row.get("review_dismissed") for row in rows))
    return {kept: record, **{row["cue_id"]: None for row in rows if row["cue_id"] != kept}}


# ---- the edits -------------------------------------------------------------------------
def cut(page, cue_id, position, *, before_push=None):
    """Cut exactly where it was clicked: at the measured time when the words have one, else at an estimate.
    Returns the right half's id, or "" (and says why)."""
    project, host, changed = _host(page)
    if project is None or not _fresh(page, project, [cue_id]):
        return ""
    row = page._by_id[cue_id]
    if row["target"].storage != "cue":
        page._set_status(tr("译文跟着原文一起切：请点原文要切开的地方"))
        return ""
    cue = next(cue for cue in project.cues if cue.id == cue_id)
    if _locked(page, project, [cue]):
        page._set_status(tr("这一句已锁定，请先在字幕工作台解锁"))
        return ""
    from ..timeline.studio_commands import made_by, split_cue_command
    from ..timeline.studio_edit_sequence import map_timing_to_source
    from ..timeline.text_split import split_here
    view, evidence = cue, project
    if host.cue_controller is not None:
        from ..projects.document_read import evidence_view, lookup_for_runtime
        view = lookup_for_runtime(host.session.runtime).get(cue_id, cue)
        evidence = evidence_view(project)
    choice = split_here(evidence, view, position)
    if choice is None:
        page._set_status(tr("这里切不开：前后都要有字，每半句也不能短于 0.05 秒"))
        return ""
    mapped = map_timing_to_source(project, cue, choice.split_ms, choice.split_ms + 1)
    before = {item.id for item in project.cues}
    try:
        if mapped is None:
            raise ValueError(tr("这一句跨了两段剪辑，请在字幕工作台切"))
        command = made_by(split_cue_command(project, cue.id, mapped[0], choice.left_text, choice.right_text, changed))
    except ValueError as error:
        page._set_status(str(error.args[0] if error.args else error))
        return ""
    made = []

    def records(project):
        made.extend(item.id for item in project.cues if item.id not in before)
        return _split_records(row, len(row["base"]) - len(choice.right_text), choice.left_text, choice.right_text,
                              made[0]) if made else {}

    if before_push is not None:
        before_push(host.session.undo_stack)
    _push(page, host, command, tr("切开字幕"), records, [row])
    page._set_status(tr("切成两句：「{left}」和「{right}」", left=choice.left_text[-8:], right=choice.right_text[:8])
                     + (tr("；这里的时间是估的，听一下再走") if choice.kind == "estimate" else ""))
    return made[0] if made else ""


def join(page, keys):
    """One sentence from several; it is the first one's from then on. Returns its id, or ""."""
    project, host, changed = _host(page)
    if project is None:
        return ""
    ids = cue_ids_of(page, keys, translations=False)
    if len(ids) < 2 or not _fresh(page, project, ids):
        return ""
    cues = {cue.id: cue for cue in project.cues if cue.id in set(ids)}
    if _locked(page, project, cues.values()):
        page._set_status(tr("里面有锁定的句子，请先在字幕工作台解锁"))
        return ""
    from ..studio.studio_text_tools import locked_translations
    if locked_translations(project, cues.values(), getattr(host, 'timeline', None)):
        page._set_status(tr("译文轨已锁定，合并会改到译文，请先解锁"))
        return ""
    from ..timeline.studio_commands import made_by, merge_cues_command
    ordered = sorted(cues.values(), key=lambda item: (item.start_ms, item.end_ms, item.id))
    rows = [page._by_id[cue.id] for cue in ordered if cue.id in page._by_id]
    names = list(dict.fromkeys(row["speaker"][0] for row in rows))
    try:
        command = made_by(merge_cues_command(project, ids, changed))
    except ValueError as error:
        page._set_status(str(error))
        return ""
    kept = ordered[0].id

    def records(project):
        text = next((cue.text for cue in project.cues if cue.id == kept), None)
        return _joined_records(rows, text, kept) if text is not None else {}

    if not _push(page, host, command, tr("合并字幕"), records, rows[:1]):
        page._set_status(tr("字幕或轨道已锁定，未修改。"))
        return ""
    page._set_status(tr("{count} 句接成一句", count=len(ids))
                     + (tr("，算「{name}」说的", name=names[0]) if len(names) > 1 and names[0] else ""))
    return kept


def delete(page, keys):
    """Returns how many sentences went."""
    # Expanding a translated field to its group would also select the source
    # cue. A text deletion in that field never authorizes a structural edit.
    if any(page._by_id[key]["target"].layer == "translation" for key in keys if key in page._by_id):
        page._set_status(tr("译文") + " · " + tr("字幕文字不能为空；如需删除这条字幕，请在字幕工作台操作"))
        return 0
    project, host, changed = _host(page)
    if project is None:
        return 0
    ids = cue_ids_of(page, keys)
    cues = [cue for cue in project.cues if cue.id in set(ids)]
    locked = _locked(page, project, cues)
    ids = [cue_id for cue_id in ids if cue_id not in locked]
    if not ids or not _fresh(page, project, ids):
        if locked:
            page._set_status(tr("这一句已锁定，请先在字幕工作台解锁"))
        return 0
    from ..timeline.studio_commands import delete_cues_command
    gone = {page._by_id[cue_id].get("group_id", cue_id) for cue_id in ids if cue_id in page._by_id}
    rows = review_state(project)["rows"]
    records = {cue_id: None for cue_id in ids if cue_id in rows}
    words = page._by_id[ids[0]]["base"] if ids[0] in page._by_id else ""
    _push(page, host, delete_cues_command(project, ids, changed), tr("删除字幕"), lambda _project: records)
    page._set_status((tr("已删除「{text}」", text=words if len(words) <= 16 else words[:15] + "…") if len(gone) == 1
                      else tr("已删除 {count} 句", count=len(gone)))
                     + (tr("；{count} 句锁定着，没有删", count=len(locked)) if locked else ""))
    return len(gone)


def insertion_slot(page, key):
    """Find a pause without touching the project or its history."""
    project, _studio = page._live_project()
    ids = cue_ids_of(page, [key], translations=False) if project is not None else []
    if not ids:
        return None
    cue = next(cue for cue in project.cues if cue.id == ids[0])
    if _locked(page, project, [cue]):
        page._set_status(tr("这一句已锁定，请先在字幕工作台解锁"))
        return None
    start = int(cue.end_ms)
    others = [other.start_ms for other in project.cues if other.speaker_id == cue.speaker_id and other.start_ms >= start
              and other.id != cue.id]
    end = min([start + INSERT_MS, *others])
    if end - start < SHORTEST_MS:
        page._set_status(tr("后面紧接着下一句，没有空的时间；可以先把这一句切开"))
        return None
    return cue, start, end


def insert_after(page, key, text=""):
    """A sentence in the pause after ``key``, by the same speaker. Returns its id, or ""."""
    text = text.strip()
    slot = insertion_slot(page, key) if text else None
    if not slot:
        return ""
    from ..timeline.studio_commands import add_cue_command
    from ..projects.studio_project import StudioCue
    project, host, changed = _host(page)
    cue, start, end = slot
    made = StudioCue(id=f"cue-{uuid4().hex[:10]}", start_ms=start, end_ms=end, text=text, original_text="",
                     speaker_id=cue.speaker_id, style_id=cue.style_id)
    try:
        command = add_cue_command(project, made, changed)
    except ValueError as error:
        page._set_status(str(error))
        return ""
    _push(page, host, command, tr("插入字幕"))
    return made.id


def give_to(page, keys, speaker_id):
    """These sentences are ``speaker_id``'s. Returns how many changed."""
    project, host, changed = _host(page)
    ids = cue_ids_of(page, keys) if project is not None else []
    cues = {cue.id: cue for cue in project.cues} if ids else {}
    locked = _locked(page, project, [cues[cue_id] for cue_id in ids])
    ids = [cue_id for cue_id in ids if cue_id not in locked and cues[cue_id].speaker_id != speaker_id]
    if not ids:
        return 0
    from ..timeline.studio_commands import AssignSpeakerCommand
    controller = host.cue_controller
    command = AssignSpeakerCommand(project, ids, speaker_id,
                                   controller.speaker_structure_changed if controller is not None else changed)
    _push(page, host, command, tr("改说话人"))
    name = next((speaker.name for speaker in project.speakers if speaker.id == speaker_id), speaker_id)
    page._set_status(tr("{count} 句改成「{name}」说的", count=len(ids), name=name or speaker_id))
    return len(ids)


def _shown_cue(host, project, cue_id):
    """The sentence as it stands on the finished film (Studio may have cut the film)."""
    if host.cue_controller is not None:
        from ..projects.document_read import lookup_for_runtime
        found = lookup_for_runtime(host.session.runtime).get(cue_id)
        if found is not None:
            return found
    return next((cue for cue in project.cues if cue.id == cue_id), None)


def times_of(page, key):
    """(start, end, length of the film) in ms, or None (and says why)."""
    project, host, _changed = _host(page)
    ids = cue_ids_of(page, [key], translations=False) if project is not None else []
    cue = _shown_cue(host, project, ids[0]) if ids else None
    if cue is None:
        return None
    if _locked(page, project, [cue]):
        page._set_status(tr("这一句已锁定，请先在字幕工作台解锁"))
        return None
    from ..timeline.studio_edit_sequence import timeline_duration_ms
    return int(cue.start_ms), int(cue.end_ms), int(timeline_duration_ms(project) or 0)


def set_times(page, key, start, end):
    project, host, changed = _host(page)
    ids = cue_ids_of(page, [key], translations=False) if project is not None else []
    if not ids or not _fresh(page, project, ids):
        return False
    from ..timeline.managed_caption_splice import prepare_intervals
    from ..timeline.studio_commands import SetCueFieldsCommand
    from ..timeline.studio_edit_sequence import map_timing_to_source
    cue = next(cue for cue in project.cues if cue.id == ids[0])
    mapped = map_timing_to_source(project, cue, int(start), int(end))
    if mapped is None or not 0 <= mapped[0] < mapped[1]:
        page._set_status(tr("时间范围无法映射回原字幕"))
        return False
    label = tr("改字幕时间")
    try:
        command = prepare_intervals(project, {cue.id: (*mapped, cue.speaker_id)}, label, changed) or SetCueFieldsCommand(
            project, cue.id, {"start_ms": mapped[0], "end_ms": mapped[1]}, label, changed)
        _push(page, host, command, label)
    except ValueError as error:
        page._set_status(str(error))
        return False
    page._set_status(tr("时间改好了"))
    return True


def speakers_of(page):
    """[(id, name)] of the project, for the menu."""
    project = page._live_project()[0]
    return [(speaker.id, speaker.name or speaker.id) for speaker in getattr(project, "speakers", ())]


__all__ = ['cue_ids_of', 'cut', 'delete', 'give_to', 'insert_after', 'insertion_slot', 'join', 'set_times', 'speakers_of', 'times_of']
