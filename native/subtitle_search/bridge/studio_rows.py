"""An open Studio project as the engine's rows. Reads only, through the Studio's own listing of texts.

The Studio itself compares frozen texts before each search (`twobyteasr/studio/caption_search.py`). `ProjectFeed` is the
other way, for something that stays open beside the project: whole rows once, and after that only the captions that
`StateDelta.affected_cue_ids` names.
"""
from __future__ import annotations

from uuid import uuid4


def protection(project, locked_speakers=()):
    """cue -> the reasons a replacement must leave its text alone; the same rules as `studio_reasr.protected_reasr_ids`."""
    from twobyteasr.studio.studio_text_tools import cue_locked
    from twobyteasr.timeline.studio_caption_timeline import locked_caption_speakers
    from twobyteasr.timeline.studio_edit_sequence import source_cue_id_of
    state = project.studio_state or {}
    speakers = locked_caption_speakers(project, None, locked_speakers)
    locked = set(state.get("locked_cue_ids") or ())
    confirmed = state.get("review_confirmations") or {}
    manual = state.get("manual_caption_text") or {}

    def of(cue):
        source = source_cue_id_of(cue.id)
        reasons = []
        if cue_locked(cue, locked) or source in locked:
            reasons.append("locked")
        if cue.speaker_id in speakers:
            reasons.append("speaker_locked")
        if confirmed.get(cue.id) or confirmed.get(source):
            reasons.append("confirmed")
        if cue.id in manual or source in manual:
            reasons.append("manual")
        return reasons
    return of


def rows(project, *, cue_ids=None, locked_speakers=()):
    from twobyteasr.studio.subtitle_text_targets import iter_text_entries
    of = protection(project, locked_speakers)
    wanted = None if cue_ids is None else set(cue_ids)
    protect = {cue.id: of(cue) for cue in project.cues if wanted is None or cue.id in wanted}
    tracks = ((project.generation_metadata or {}).get("subtitle_imports") or {}).get("tracks", {})
    for entry in iter_text_entries(project, cue_ids=wanted):
        target, reasons = entry.target, protect[entry.target.cue_id]
        translation = target.storage == "translation"
        yield {
            "cue_id": target.cue_id, "text": entry.text, "start_ms": entry.start_ms, "end_ms": entry.end_ms, "speaker_id": entry.speaker_id,
            "layer": target.layer, "storage": target.storage, "language": target.language, "track_id": target.track_id,
            "source": "translation" if translation else "import" if entry.speaker_id in tracks else "asr",
            # A confirmation is about the original text. Locks hold for both.
            "protect": [r for r in reasons if not translation or r in ("locked", "speaker_locked")],
        }


def key(row):
    from twobyteasr.studio.subtitle_text_targets import TextTarget
    return TextTarget(row["cue_id"], row["layer"], row["language"], row["track_id"], row["storage"]).key


def sound_events(project):
    from twobyteasr.studio.studio_sound_events import read_events
    return [{"id": e.id, "kind": e.kind, "start_ms": e.start_ms, "end_ms": e.end_ms, "confirmed": e.confirmed} for e in read_events(project)]


class ProjectFeed:
    """Keeps the engine at the revision of one open project."""

    def __init__(self, search, project):
        self.search, self.project = search, project
        # Runtime revisions start again whenever a project is opened; the epoch tells one opening from another.
        self.epoch = uuid4().hex
        self.revision = None
        self.known: dict[str, set[str]] = {}

    def _now(self):
        from twobyteasr.projects.studio_runtime_state import state_for
        return state_for(self.project).revision

    def expect(self):
        return [{"project_id": self.project.project_id, "epoch": self.epoch, "revision": self._now()}]

    def reconcile(self):
        """Everything; the engine indexes only what differs from what it has."""
        revision, everything = self._now(), list(rows(self.project))
        speakers = [{"id": s.id, "name": s.name} for s in self.project.speakers]
        info = {"project_id": self.project.project_id, "epoch": self.epoch, "revision": revision, "speakers": speakers, "events": sound_events(self.project)}
        result = self.search.update(op="reconcile", project=info, rows=everything)
        if result["outcome"] == "applied":
            self.revision, self.known = revision, {}
            for row in everything:
                self.known.setdefault(row["cue_id"], set()).add(key(row))
        return result

    def edited(self, delta):
        """Give this a `StateDelta`. Only its captions are listed again."""
        if self.revision is None or delta.revision != self.revision + 1:
            return self.reconcile()
        ids, changes = set(delta.affected_cue_ids), []
        for row in rows(self.project, cue_ids=ids):
            changes.append({"op": "put", "row": row})
        fresh: dict[str, set[str]] = {}
        for change in changes:
            fresh.setdefault(change["row"]["cue_id"], set()).add(key(change["row"]))
        for cue_id in ids:
            changes += [{"op": "remove", "key": gone} for gone in sorted(self.known.get(cue_id, set()) - fresh.get(cue_id, set()))]
        result = self.search.update(op="apply", project_id=self.project.project_id, epoch=self.epoch, base_revision=self.revision,
                                    revision=delta.revision, changes=changes)
        if result["outcome"] != "applied":
            return self.reconcile()
        self.revision = delta.revision
        for cue_id in ids:
            self.known[cue_id] = fresh.get(cue_id, set())
        return result

    def current(self, plan):
        """The rows of a plan as the project has them now, for `SubtitleSearch.finish`."""
        wanted = {row["key"] for row in plan["rows"]}
        listed = rows(self.project, cue_ids={row["cue_id"] for row in plan["rows"]})
        return [{"project_id": self.project.project_id, "key": key(row), "text": row["text"], "protect": row["protect"]} for row in listed if key(row) in wanted]
