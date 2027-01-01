"""The UI acquires a document ticket. Only the consumer reads its projection."""
from __future__ import annotations

from copy import copy
from dataclasses import dataclass, replace
import os

from .save_ownership import access
from .studio_project import _media_fields, _utc_now
from .studio_revisions import EDIT_JOURNAL_KEY, FrozenBlob, PersistenceRevision, _qc_fields
from .unified_document import attached


_TRACKS = ('video_tracks', 'audio_tracks', 'edit_sequence')
_EXTRAS = ('media_pool', 'av_track_groups')


class UnpublishedMedia(RuntimeError):
    """A writable compatibility alias changed outside the Rust transaction."""


def _said_of_films(project):
    """What the user has in the pool. Whether a file is there now can change while a save is written."""
    from .project_fields import formal_media
    return [formal_media(_media_fields(row)) for row in project.media_pool]


def _track_proof(owner, project, *, all_fields=False):
    """Pin exposed mutable rows as bytes. No validation or mutation of GUI rows."""
    import marshal
    import orjson
    from ..timeline.studio_edit_sequence import sequence_of
    result = {}
    for name in ('video_tracks', 'audio_tracks', 'media', *_EXTRAS):
        if all_fields or (name in _TRACKS and name in owner.exposed):
            value = getattr(project, name) if name != 'media_pool' else _said_of_films(project)
            result[name] = orjson.dumps(value, option=orjson.OPT_NON_STR_KEYS)
    if all_fields or owner.exposed.intersection(('edit_sequence', '_edit_sequence_runtime')):
        seq = sequence_of(project)
        fields = {name: getattr(seq, name) for name in seq.__dataclass_fields__}
        fields['segment_lineage'] = seq.lineage_records(borrow=True)
        result['edit_sequence'] = orjson.dumps(fields, option=orjson.OPT_NON_STR_KEYS)
        raw = vars(project).get('edit_sequence')
        if (raw is not None and getattr(owner, '_sequence_payload', None) is raw
                and owner._sequence_bytes != marshal.dumps(raw, 2)):
            result['borrowed_sequence_changed'] = True
    return result


def _caption_proof(project):
    """The captions and formal notes that a compatibility command has borrowed, as bytes (10 ms at 10,000 captions)."""
    import orjson
    from . import project_fields
    proof = [orjson.dumps(project.cues, option=orjson.OPT_NON_STR_KEYS)]
    for group in project_fields.GROUPS:
        held = getattr(project, group)      # by key: the archives beside it are read from disk when asked for
        proof.append(orjson.dumps({key: held[key] for key in held if project_fields.kind(group, key) == project_fields.FORMAL},
                                  option=orjson.OPT_NON_STR_KEYS, default=str))
    return proof


def _saved_candidates(sequence):
    """The edit sequence with its clip candidates as a file has them: the ranges are spelled out there (QA F90)."""
    from ..timeline.studio_edit_sequence import HighlightCandidate
    rows = sequence.get('clip_candidates')
    if not rows:
        return sequence
    # Fill absent legacy/derived fields only. Normalizing an existing value
    # (e.g. numeric 1 instead of true) would hide an unpublished change.
    def saved(row):
        return {**HighlightCandidate.from_dict(row).to_dict(), **row}

    return {**sequence, 'clip_candidates': [saved(row) for row in rows]}


def _verify_tracks(proof, root, checked):
    """``checked`` maps a field to the exact bytes and Rust checksum that last matched."""
    import orjson
    from hashlib import sha256
    from ..studio.history_drawer_ui import _whole
    from .studio_revisions import DeferredJSON, thaw_json
    from .unified_storage import _Packed
    for name, raw in proof.items():
        if name == 'borrowed_sequence_changed':
            raise UnpublishedMedia('edit_sequence 缓存已被外部修改，已停止保存')
        field = root[name]
        digest = (field.source.digest if isinstance(field, DeferredJSON) and isinstance(field.source, _Packed)
                  else None)
        if digest is not None and checked.get(name) == (raw, digest):
            continue
        # Ordinary Python equality treats a boolean as an integer. A clip
        # enabled flag must not compare equal to a forged numeric value.
        held = orjson.loads(raw)
        if name == 'media_pool':
            from .project_fields import formal_media
            held, field = [formal_media(row) for row in held], [formal_media(row) for row in thaw_json(field)]
        elif name == 'audio_tracks':
            # orjson sees dataclass defaults. The original Rust anchor omits
            # absent optional effects; keep non-empty extension records exact.
            for lane in held:
                for clip in lane['clips']:
                    if clip.get('effects') == {}:
                        clip.pop('effects')
        elif name == 'edit_sequence':
            held = _saved_candidates(held)
        projected = orjson.dumps(_whole(held, name), option=orjson.OPT_SORT_KEYS)
        if digest is not None and sha256(projected).hexdigest() == digest:
            checked[name] = raw, digest
            continue
        # Older audio lanes may omit stream_ordinal. Normalize both forms
        # when the exact compact bytes differ.
        accepted = _whole(thaw_json(field), name)
        if name == 'edit_sequence':
            accepted = _saved_candidates(accepted)
        accepted = orjson.dumps(accepted, option=orjson.OPT_SORT_KEYS)
        if projected != accepted:
            raise UnpublishedMedia(f'{name} 投影与 Rust 不一致，已停止保存')


def _shared_fields(owner, project, *, deep):
    """Freeze borrowed aliases without rebuilding all the mutable timeline rows.

    The owner also serves compatibility commands that compare the entire
    media graph. Never teach it that our partial capture covered those rows.
    """
    view = copy(owner)
    view.exposed = owner.exposed.difference(_TRACKS, _EXTRAS, {'_edit_sequence_runtime'})
    view._evidence = owner._evidence.copy()
    with access(project):
        snapshot = view.pin(project, deep=deep)
        extras = {}
        said = {}
        for name in _EXTRAS:
            if name not in owner.exposed:
                continue
            rows = [_media_fields(row) for row in getattr(project, name)]
            extras[name] = FrozenBlob.capture(rows)
            if name == 'media_pool':
                from .project_fields import formal_media
                # The formal proof must describe exactly the rows just pinned.
                said[name] = FrozenBlob.capture([formal_media(row) for row in rows])
            else:
                said[name] = extras[name]
        tracks = _track_proof(owner, project) if deep else {}
    # Keep a proof of borrowed values, not a mutable SaveOwner or page reference.
    return replace(snapshot, **extras), (owner.snapshot.content_token, view._last_pin[1], said, tracks)


@dataclass(frozen=True)
class DocumentStamp:
    session: object
    revision: int
    head: str

    def current(self, project):
        return (attached(project) is self.session and not self.session.broken
                and self.session.client.revision == self.revision and self.session.head == self.head)


@dataclass(frozen=True)
class BackgroundRevision:
    stamp: DocumentStamp
    ticket: object
    snapshot: PersistenceRevision
    proof: object = None
    legacy_media: object = None
    legacy_captions: object = None
    extensions: bytes = b''

    @property
    def project_id(self):
        return self.snapshot.project_id

    @property
    def generation(self):
        return self.snapshot.generation

    def current(self, project):
        if not self.stamp.current(project):
            return False
        owner = vars(project).get('_formal_owner')
        if self.proof is not None:
            if owner is None or owner.legacy or owner.snapshot is None:
                return False
            owner.watched_change()
            try:
                return owner.snapshot is not None and _shared_fields(owner, project, deep=True)[1] == self.proof
            except (TypeError, ValueError, AttributeError):
                # An alias can become invalid after capture. The original
                # receipt is still durable, but cannot mark this head clean.
                return False
        token = self.snapshot.content_token
        if self.legacy_media is not None:
            try:
                with access(project):
                    if (self.legacy_media != _track_proof(owner, project, all_fields=True)
                            or self.legacy_captions is not None and self.legacy_captions != _caption_proof(project)):
                        return False
            except (TypeError, ValueError, AttributeError):
                return False
        return token is None or (owner is not None and not owner.legacy
                                 and owner.pin(project).content_token is token)

    def resolve(self, *, qc=False, stopped=None):
        """``stopped``: nobody waits for this one. It gives way to the window, and ``Superseded`` ends it."""
        from ..playback.playback_gc_budget import gui_collection_window
        from .window_first import after_the_window
        # The receipts of all captions are taken apart here and dropped again. A collection on the window's
        # thread in the middle walked every one of them: 200 ms.
        with gui_collection_window('document_check', max_seconds=5):
            if stopped is None:
                return self._resolve(qc)
            with after_the_window(stopped):
                return self._resolve(qc)

    def for_recovery(self, *, stopped=None):
        """The writer's word for a recovery point, or None: then the window's own content has to do.

        The project file waits until both agree. What the user made since the last save may not wait with it."""
        from ..studio.document_client import WorkerLost
        try:
            return self.resolve(stopped=stopped)
        except WorkerLost as error:
            # A delivered Rust receipt that disagrees with the window is a
            # rejection. Do not replace the last good recovery with that window.
            if self.ticket.received:
                raise
            self.stamp.session.note('compatibility', reason='recovery_as_shown', error=f'{type(error).__name__}: {error}'[:300])
            return None

    def as_shown(self):
        """What the window showed when this was taken, tracks that a compatibility command had borrowed included."""
        import orjson
        borrowed = self.proof[3] if self.proof is not None else {}
        tracks = {name: FrozenBlob.capture(orjson.loads(borrowed[name]))
                  for name in _TRACKS if name in borrowed}
        return replace(self.snapshot, recovery_extensions=self.extensions, **tracks)

    def _resolve(self, qc):
        root = self.ticket.read()
        if self.proof is not None:
            _verify_tracks(self.proof[3], root, self.stamp.session.checked_tracks)
        elif self.legacy_media is not None:
            _verify_tracks(self.legacy_media, root, self.stamp.session.checked_tracks)
        revision = self.stamp.session.pin(self.snapshot, root=root, rust_tracks=self.proof is not None,
                                          expected_head=self.stamp.head, writes=not qc)
        if qc:
            revision = replace(revision,
                studio_state=_qc_fields(revision.studio_state, EDIT_JOURNAL_KEY),
                generation_metadata=_qc_fields(revision.generation_metadata, 'independent_asr_runs'))
        return revision


def capture_recovery(page, project, generation):
    """The state for a recovery point. Losing the Rust worker for good must not lose what is on screen.

    Without a worker the ordinary recovery file holds the window's own content. The project file
    itself still waits for Rust."""
    from ..studio.document_client import WorkerLost
    from .studio_save import _capture_projection, _check_capture
    try:
        return capture_background(page, project, generation, storage=True)
    except WorkerLost:
        _check_capture(page, project)
        attached(project).note('compatibility', reason='recovery_without_worker')
        return replace(_capture_projection(page, project, generation),
                       recovery_extensions=vars(project).get('_checkpoint_extensions', b''))


def capture_background(page, project, generation, *, qc=False, storage=False, freeze_timeout=None):
    """GUI only. The legacy mode still supplies an ordinary frozen revision."""
    from .studio_save import _capture_projection, _check_capture
    session = attached(project)
    if session is None:
        if os.environ.get('TWOBYTE_UNIFIED_STUDIO') == '1':
            raise RuntimeError('Rust 工程尚未绑定，无法获取快照')
        if qc:
            return page._revision_store.qc_snapshot()
        return _capture_projection(page, project, generation)
    _check_capture(page, project)
    owner = vars(project).get('_formal_owner')
    if owner is not None:
        owner.watched_change()
    from ..timeline.caption_interval_tree import CaptionTree
    managed = (owner is not None and owner.studio_bound and owner.snapshot is not None
               and owner.snapshot.content_token is not None and isinstance(owner.snapshot.cues, CaptionTree))
    proof = None
    legacy_media = legacy_captions = None
    if managed and os.environ.get('TWOBYTE_STUDIO_VERIFY_PROJECTION') != '1':
        snapshot, proof = _shared_fields(owner, project, deep=not qc)
        snapshot = replace(snapshot, generation=int(generation), updated_at=_utc_now())
    else:
        if not managed:
            session.note('compatibility', reason='unmanaged_snapshot', qc=qc)
        snapshot = _capture_projection(page, project, generation)
        if not qc:
            with access(project):
                legacy_media = _track_proof(owner, project, all_fields=True)
                if owner is not None and owner.legacy:
                    legacy_captions = _caption_proof(project)
    # The quality scan reads captions, not tracks. The packed form keeps both out of the GUI's interpreter,
    # and an autosave of the same revision reuses the ticket.
    options = {'within': freeze_timeout} if freeze_timeout is not None else {}
    from .rust_native_commands import binary_only
    packed = (storage or qc) and proof is not None or storage and binary_only()
    ticket = session.freeze(storage=True, **options) if packed else session.freeze(**options)
    stamp = DocumentStamp(session, ticket.revision, ticket.head)
    if not stamp.current(project):
        raise RuntimeError('获取快照时工程版本已变化，请重试')
    return BackgroundRevision(stamp, ticket, snapshot, proof, legacy_media, legacy_captions,
                              vars(project).get('_checkpoint_extensions', b''))
