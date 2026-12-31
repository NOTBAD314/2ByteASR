"""Verified cut-preview handoff for a clean Studio library visit.

Keep only a receipt for one file, scoped to the revision store parked by
the editor. The normal actor still retires its queue, text and wire base.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from weakref import ReferenceType, WeakKeyDictionary, ref

from ..projects.studio_revisions import StudioRevisionStore, SubtitleRenderRevision
from ..rendering import ass_preview_wire as wire
from ..rendering.ass_compile_actor import AssCompileActor


@dataclass(frozen=True, slots=True)
class _File:
    path: Path
    size: int
    digest: bytes
    worker: ReferenceType
    serial: int

    def read(self) -> str | None:
        # Same length and timestamp do not guarantee the same contents.
        try:
            with self.path.open("rb") as stream:
                data = stream.read(self.size + 1)
            if len(data) == self.size and sha256(data).digest() == self.digest:
                return data.decode("utf-8")
        except (OSError, UnicodeError):
            pass
        return None


@dataclass(slots=True)
class _Ticket:
    source: SubtitleRenderRevision
    path: Path
    generation: int
    offered: _File | None = None
    written: _File | None = None
    applied: bool = False
    parked: bool = False


class StudioPreviewActor(AssCompileActor):
    """Apply a parked file through the existing actor and generation gates."""

    def __init__(self, on_ready, on_failed):
        self._tickets = WeakKeyDictionary()
        super().__init__(on_ready, on_failed)

    def _ticket(self, generation):
        # Caller holds the actor condition. Never keep a project/store alive.
        current = next(iter(self._tickets.values()), None)
        return current if current and current.generation == generation else None

    def submit_preview(self, generation, revision, store, path, shift):
        source = store.render if isinstance(store, StudioRevisionStore) else None
        # The unmodified timeline projection shares its exact immutable rows.
        # Hidden rows, live overrides and shifted files use normal compilation.
        eligible = (source is not None and path and not shift
                    and getattr(store, "_render_pending_revision", None) is None
                    and revision.preview_key == "cut-preview:" and revision.cues
                    and revision.cues is source.timeline_cues
                    and revision == replace(source, cues=source.timeline_cues, preview_key="cut-preview:"))
        with self._condition:
            prior = self._tickets.get(store) if eligible else None
            self._tickets.clear()
            if eligible and not self._stopping:
                ticket = _Ticket(source, path, generation)
                if prior and prior.applied and prior.source is source and prior.path == path:
                    # A same-session memory hit can keep the original proof,
                    # but only a library handoff authorizes reading the file.
                    ticket.offered = prior.written
                    ticket.parked = prior.parked
                self._tickets[store] = ticket
            super().submit(generation, revision)

    def record_file(self, generation: int, path: Path, data: bytes) -> None:
        # Called on the actor thread after the original atomic write. The serial
        # identifies the worker's last acknowledged delta base, not the file name.
        with self._condition:
            ticket = self._ticket(generation)
            if ticket is None or self._base is None or self._process is None or not data:
                return
            serial = self._base[0]
            worker = ref(self._process)
        output = _File(path, len(data), sha256(data).digest(), worker, serial)
        if serial != generation:
            # The compiler did not execute this request. Never certify a key-
            # only cache hit for a different render snapshot.
            prior = ticket.offered
            if (not prior or prior.serial != serial or prior.worker() is not worker()
                    or prior.size != output.size or prior.digest != output.digest):
                return
        with self._condition:
            if self._ticket(generation) is ticket:
                ticket.written = output
                ticket.offered = None

    def note_publication(self, generation, status, **values):
        if status == "applied":
            with self._condition:
                ticket = self._ticket(generation)
                if ticket:
                    ticket.applied = True
        super().note_publication(generation, status, **values)

    def invalidate_cache(self, *, parking: StudioRevisionStore | None = None) -> None:
        with self._condition:
            ticket = self._tickets.get(parking) if isinstance(parking, StudioRevisionStore) else None
            transfer = (ticket and ticket.applied and ticket.written and not ticket.parked
                        and not self._stopping and self._pending is None
                        and parking.render is ticket.source and self._base is not None
                        and self._base[0] == ticket.written.serial
                        and self._process is not None and self._process is ticket.written.worker())
            self._tickets.clear()
            super().invalidate_cache()
            if transfer:
                ticket.parked = True
                self._tickets[parking] = ticket

    def _compile(self, generation, revision):
        with self._condition:
            ticket = self._ticket(generation)
            offer = ticket.offered if ticket and ticket.parked else None
            if ticket:
                ticket.parked = False
            epoch = self._compile_cache_epoch
        if offer:
            self._restore(offer, epoch, revision)
        return super()._compile(generation, revision)

    def _restore(self, offer: _File, epoch: int, revision: SubtitleRenderRevision) -> None:
        # File IO and projection stay off the GUI thread and outside the lock.
        content = offer.read()
        if content is None:
            return
        current = wire.inputs(revision)
        key = revision.compile_key
        with self._condition:
            if (self._superseded(epoch) or self._base is not None or self._last_key is not None
                    or self._process is None or self._process is not offer.worker()
                    or self._connection is None or not self._process.is_alive()):
                return
            # Rebuild both halves of the acknowledged checkpoint together.
            # A text-only hit would make the first edit send a full snapshot.
            self._base = (offer.serial, current)
            self._last_content = content
            self._last_key = (epoch, key)
