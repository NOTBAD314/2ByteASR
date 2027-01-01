"""Canonical Studio runtime transactions and scoped state propagation.

This module deliberately has no Qt dependency.  Project/runtime state owns
data and indexes; controllers subscribe to immutable :class:`StateDelta`
values and decide which UI consumers need work.
"""

from __future__ import annotations

import copy
import bisect
import marshal
import re
import warnings
from contextlib import AbstractContextManager
from dataclasses import dataclass
from enum import IntFlag, auto
from operator import attrgetter
from typing import TYPE_CHECKING, Callable, Iterable

from ..diagnostics.event_log import emit, exception_info
from .document_read import FieldDirectory
from .recognition_evidence_store import EvidenceDirectory
from ..timeline.studio_edit_sequence import EditSequence, sequence_of
from ..timeline.interval_end_index import IntervalEndIndex

if TYPE_CHECKING:
    from .studio_project import StudioCue, SubtitleProject


class DirtyDomain(IntFlag):
    """Typed invalidation domains consumed by Studio controllers/views."""

    NONE = 0
    PROJECT_METADATA = auto()
    SEQUENCE_STRUCTURE = auto()
    CUE_MODEL = auto()
    CUE_CONTENT = auto()
    CUE_TIMING = auto()
    CUE_SELECTION = auto()
    CUE_STYLE = auto()
    TIMELINE_INDEX = auto()
    TIMELINE_PIXELS = auto()
    NATIVE_SUBTITLE = auto()
    ADVANCED_PREVIEW = auto()
    TRANSFORM = auto()
    QC = auto()
    CLIP_STATUS = auto()
    AUTOSAVE = auto()
    MEDIA_POOL = auto()
    VIDEO_TRACKS = auto()
    AUDIO_TRACKS = auto()
    MEDIA_TIMING = auto()
    VIDEO_COMPOSITION = auto()
    AUDIO_GAIN = auto()
    ASSET_CATALOG = auto()
    VIDEO_KEYFRAMES = auto()


SEQUENCE_DOMAINS = (
    DirtyDomain.SEQUENCE_STRUCTURE
    | DirtyDomain.TIMELINE_INDEX
    | DirtyDomain.CLIP_STATUS
)
CUE_DOMAINS = (
    DirtyDomain.CUE_MODEL
    | DirtyDomain.CUE_CONTENT
    | DirtyDomain.CUE_TIMING
    | DirtyDomain.CUE_STYLE
)
STYLE_DOMAINS = DirtyDomain.CUE_STYLE | DirtyDomain.ADVANCED_PREVIEW
MEDIA_DOMAINS = (
    DirtyDomain.MEDIA_POOL
    | DirtyDomain.VIDEO_TRACKS
    | DirtyDomain.AUDIO_TRACKS
    | DirtyDomain.MEDIA_TIMING
    | DirtyDomain.VIDEO_COMPOSITION
)
TRACK_STRUCTURE = DirtyDomain.VIDEO_TRACKS | DirtyDomain.AUDIO_TRACKS
# What an edit of captions can touch without a picture or a sound layer being another one.
CAPTION_RECORDS = frozenset(('manual_caption_text', 'caption_timeline', 'term_word_overrides', 'cue_statuses',
                             'translations', 'translation_records'))
CAPTIONS_ALONE = (
    CUE_DOMAINS
    | DirtyDomain.CUE_SELECTION
    | DirtyDomain.TIMELINE_INDEX
    | DirtyDomain.TIMELINE_PIXELS
    | DirtyDomain.NATIVE_SUBTITLE
    | DirtyDomain.ADVANCED_PREVIEW
    | DirtyDomain.QC
    | DirtyDomain.AUTOSAVE
)


@dataclass(frozen=True, slots=True)
class SegmentState:
    id: str
    source_path: str
    source_in_ms: int
    source_out_ms: int
    timeline_in_ms: int
    timeline_out_ms: int

    @property
    def duration_ms(self) -> int:
        return max(0, self.timeline_out_ms - self.timeline_in_ms)

    @property
    def source_duration_ms(self) -> int:
        return max(0, self.source_out_ms - self.source_in_ms)


@dataclass(frozen=True, slots=True)
class SequenceState:
    """Small immutable sequence snapshot used for edit-context mapping."""

    source_path: str
    source_duration_ms: int
    empty_timeline: bool
    video_track_locked: bool
    segments: tuple[SegmentState, ...]
    lineage: tuple[tuple[str, tuple[str, ...]], ...] = ()

    @property
    def segment_lineage(self):
        return dict(self.lineage)

    @property
    def timeline_duration_ms(self) -> int:
        if not self.segments:
            return 0 if self.empty_timeline else int(self.source_duration_ms)
        return int(self.segments[-1].timeline_out_ms)

    @classmethod
    def capture(cls, sequence: EditSequence) -> "SequenceState":
        from ..timeline.sequence_history import Ancestors
        return cls(
            source_path=str(sequence.source_path),
            source_duration_ms=int(sequence.source_duration_ms),
            empty_timeline=bool(sequence.empty_timeline),
            video_track_locked=bool(sequence.video_track_locked),
            lineage=tuple((key, value if isinstance(value, Ancestors) else tuple(value))
                          for key, value in sequence.segment_lineage.items()),
            segments=tuple(
                SegmentState(
                    id=str(item.id),
                    source_path=str(item.source_path),
                    source_in_ms=int(item.source_in_ms),
                    source_out_ms=int(item.source_out_ms),
                    timeline_in_ms=int(item.timeline_in_ms),
                    timeline_out_ms=int(item.timeline_out_ms),
                )
                for item in sequence.segments
            ),
        )


@dataclass(frozen=True, slots=True)
class StateDelta:
    """One immutable logical state commit delivered to scoped consumers."""

    action_id: str
    dirty: DirtyDomain
    affected_cue_ids: frozenset[str]
    affected_sequence_ids: frozenset[str]
    affected_ranges: tuple[tuple[int, int], ...]
    selection_before: str
    selection_after: str
    revision: int
    sequence_before: SequenceState | None = None
    sequence_after: SequenceState | None = None
    studio_state_fields: frozenset[str] | None = None
    generation_metadata_fields: frozenset[str] = frozenset()
    cue_replacement_complete: bool = False
    retained_razor: bool = False
    timing_only_cue_ids: frozenset[str] = frozenset()
    caption_revision: object = None
    keyframe_change: object = None
    local_caption_state: bool = False
    # The ID is used only synchronously against the still-live prior view.
    # Do not retain another root in the delta log just to compute paint damage.
    previous_tree_id: int = 0
    local_geometry_ids: tuple[str, ...] = ()
    preserves_media: bool = False
    # Runtime notification only. Unified undo projects approved graph values
    # as history_checkout without calling the original command again.
    relinked_asset_ids: frozenset[str] = frozenset()

    def touches(self, domains: DirtyDomain) -> bool:
        return bool(self.dirty & domains)


def is_media_relink(delta: StateDelta) -> bool:
    return delta.action_id == "media_relink" or bool(getattr(delta, "relinked_asset_ids", ()))


DeltaSubscriber = Callable[[StateDelta], None]


def _action_id(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "_", str(value or "state_change").lower())
    return cleaned.strip("_") or "state_change"


class ProjectStateRuntime:
    """Project-lifetime cue indexes plus one nested transaction coordinator."""

    selection_wanted = None         # where the next step puts the selection, when it does not say so itself

    def __init__(self, project: "SubtitleProject") -> None:
        self.revision = 0
        self.language_source_revision = 0
        self.presentation_revision = 0
        self.playback_revision = 0
        self.composition_revision = 0       # like playback_revision, but not for captions alone
        self.qc_revision = 0
        self.playback_invalidation = 'project_open'
        self._playback_plan = None
        self._content_revisions: dict[str, int] = {}
        self._pending_content_roots = []
        # Transient entity lifecycle, separate from visual/content revisions.
        self.entity_epochs: dict[str, int] = {}
        self.entity_epoch_sequence = 0
        self.commit_count = 0
        self.last_delta: StateDelta | None = None
        self.delta_history: list[StateDelta] = []
        self.subscriber_errors: list[str] = []
        self.selected_cue_id = ""
        self._subscribers: list[DeltaSubscriber] = []
        self._active: StateTransaction | None = None
        self._cue_by_id: dict[str, StudioCue] = {}
        self._cue_starts: tuple[int, ...] = ()
        self._cue_order: tuple[str, ...] = ()
        self._cue_prefix_max_end: tuple[int, ...] = ()
        self._cue_interval_index = IntervalEndIndex()
        self._sequence_runtime = getattr(project, "_edit_sequence_runtime", None)
        self.reindex_cues(project)

    def __deepcopy__(self, memo):
        clone = object.__new__(type(self))
        memo[id(self)] = clone
        clone.revision = self.revision
        clone.language_source_revision = self.language_source_revision
        clone.presentation_revision = self.presentation_revision
        clone.playback_revision = self.playback_revision
        clone.composition_revision = self.composition_revision
        clone.qc_revision = self.qc_revision
        clone.playback_invalidation = 'project_copy'
        clone._playback_plan = None
        clone._content_revisions = dict(self._content_revisions)
        clone._pending_content_roots = list(self._pending_content_roots)
        clone.entity_epochs = dict(self.entity_epochs)
        clone.entity_epoch_sequence = self.entity_epoch_sequence
        clone.commit_count = self.commit_count
        clone.last_delta = self.last_delta
        clone.delta_history = list(self.delta_history)
        clone.subscriber_errors = []
        clone.selected_cue_id = self.selected_cue_id
        clone._subscribers = []
        clone._active = None
        clone._cue_by_id = {}
        clone._view_by_id = {}
        clone._view_cues = ()
        clone._canonical_objects = {}
        clone._cue_starts = ()
        clone._cue_order = ()
        clone._cue_prefix_max_end = ()
        clone._cue_interval_index = IntervalEndIndex()
        clone._cue_ends = ()
        clone._cue_end_order = ()
        clone._sequence_runtime = copy.deepcopy(self._sequence_runtime, memo)
        return clone

    @property
    def content_revisions(self):
        # Translation requests need a version per caption. Root transactions
        # retain their changes until a caller actually asks for that table.
        for ids, revision in self._pending_content_roots:
            self._content_revisions.update(dict.fromkeys(ids, revision))
        self._pending_content_roots.clear()
        return self._content_revisions

    @property
    def has_subscribers(self) -> bool:
        return bool(self._subscribers)

    @property
    def read_by_id(self):
        return self._view_by_id if getattr(self, '_caption_tree', None) is not None else self.cue_by_id

    @property
    def cue_by_id(self) -> dict[str, "StudioCue"]:
        if self._cue_by_id is None:
            project = self._caption_project()
            project.cues  # Compatibility commands write through their lookup.
            self.reindex_cues(project)
        return self._cue_by_id

    def view_cue(self, cue_id: str):
        """The timeline-domain caption for ``cue_id`` (``cue_by_id`` resolves
        derived ids back to source captions, whose times are source time)."""
        return getattr(self, "_view_by_id", {}).get(str(cue_id))

    def cues_at(self, milliseconds: int) -> tuple["StudioCue", ...]:
        value = int(milliseconds)
        if getattr(self, '_caption_tree', None) is not None:
            return self.visible_cues(value, value + 1)
        stop = bisect.bisect_right(self._cue_starts, value)
        left = bisect.bisect_right(self._cue_prefix_max_end, value, 0, stop)
        index = getattr(self, '_cue_interval_index', None)
        candidates = (index.before_with_end_after(stop, value)
                      if index is not None and stop-left > 32 else range(left, stop))
        return tuple(cue for i in candidates
                     if (cue := self._view_by_id[self._cue_order[i]]).start_ms <= value < cue.end_ms)

    def visible_cues(self, start_ms: int, end_ms: int) -> tuple["StudioCue", ...]:
        start, end = int(start_ms), int(end_ms)
        if getattr(self, '_caption_tree', None) is not None:
            from ..timeline.caption_revision import editable
            return tuple(editable(c) for c in self._caption_tree.query_range(start, end))
        stop = bisect.bisect_left(self._cue_starts, end)
        left = bisect.bisect_right(self._cue_prefix_max_end, start, 0, stop)
        index = getattr(self, '_cue_interval_index', None)
        candidates = (index.before_with_end_after(stop, start)
                      if index is not None and stop-left > 32 else range(left, stop))
        return tuple(cue for i in candidates if (cue := self._view_by_id[self._cue_order[i]]).end_ms > start)

    def started_by(self, milliseconds: int) -> int:
        """How many captions start at or before this time (the place of the next one in ``_cue_order``)."""
        tree = getattr(self, '_caption_tree', None)
        return tree.starts_before(milliseconds + 1) if tree is not None else bisect.bisect_right(self._cue_starts, milliseconds)

    def cues_before(self, milliseconds: int):
        """Nearest completed timeline cues first, without scanning future cues."""
        if getattr(self, '_caption_tree', None) is not None:
            from ..timeline.caption_revision import editable
            yield from (editable(c) for c in self._caption_tree.ending_by(int(milliseconds)))
            return
        index = bisect.bisect_right(self._cue_ends, int(milliseconds)) - 1
        while index >= 0:
            yield self._view_by_id[self._cue_end_order[index]]
            index -= 1

    def adopt_caption_root(self, project, revision):
        from weakref import ref
        from ..timeline.caption_revision import TimeColumn, TimelineRows, TreeLookup
        self._caption_project = ref(project)
        self._caption_tree = revision.tree
        self._view_cues = TimelineRows(revision.tree)
        self._cue_starts = TimeColumn(revision.tree, 'start_ms')
        self._cue_order = TimeColumn(revision.tree, 'id')
        self._cue_prefix_max_end = self._cue_ends = self._cue_end_order = ()
        self._canonical_objects = self._view_by_id = TreeLookup(revision.tree)
        self._cue_by_id = None

    def reindex_cues(self, project: "SubtitleProject") -> None:
        attrs = vars(project)
        if 'cues' not in attrs and attrs.get('_caption_revision') is not None:
            self.adopt_caption_root(project, attrs['_caption_revision'])
            return
        self._caption_tree = None
        # 2026-09-19 P0：剪辑序列下索引的是"投影视图"（派生 cue，序列
        # 时间）。双映射：_view_by_id 供 cues_at/visible_cues 做序列域
        # 查询；_cue_by_id（对外命令回写入口）把派生 id 解析回源 cue
        # 对象——编辑作用于源数据，投影在事务重建时刷新。
        from ..timeline.studio_edit_sequence import projected_cues, source_cue_id_of

        view = projected_cues(project, domain="timeline")
        self._canonical_objects = {cue.id: id(cue) for cue in project.cues}
        self._view_cues = view
        self._view_by_id = {cue.id: cue for cue in view}
        if view is project.cues:
            self._cue_by_id = dict(self._view_by_id)
        else:
            source_by_id = {cue.id: cue for cue in project.cues}
            self._cue_by_id = dict(source_by_id)
            for cue in view:
                resolved = source_by_id.get(source_cue_id_of(cue.id))
                if resolved is not None:
                    self._cue_by_id[cue.id] = resolved
        ordered = sorted(view, key=attrgetter('start_ms','end_ms','id'))
        self._cue_order = tuple(str(cue.id) for cue in ordered)
        self._cue_starts = tuple(int(cue.start_ms) for cue in ordered)
        self._cue_interval_index = IntervalEndIndex(cue.end_ms for cue in ordered)
        ends = self._cue_interval_index.ordered_ends
        if ends is not None and (not ends or ends[0] >= 0):
            # Overlaps are allowed here: only the ordering of end times
            # matters. Equal ends already have the right start/ID tie order.
            self._cue_prefix_max_end = self._cue_ends = ends
            self._cue_end_order = self._cue_order
            return
        running_end = 0
        prefix: list[int] = []
        for cue in ordered:
            running_end = max(running_end, int(cue.end_ms))
            prefix.append(running_end)
        self._cue_prefix_max_end = tuple(prefix)
        ended = sorted(view, key=attrgetter('end_ms','start_ms','id'))
        self._cue_ends = tuple(int(cue.end_ms) for cue in ended)
        self._cue_end_order = tuple(cue.id for cue in ended)

    @property
    def view_cues(self) -> tuple["StudioCue", ...]:
        """当前活动序列的展示 cue（identity=源列表；剪辑=派生投影）。"""
        if getattr(self, '_caption_tree', None) is not None:
            from ..timeline.caption_revision import editable
            return tuple(editable(c) for c in self._caption_tree)
        return tuple(self._view_cues) if hasattr(self, "_view_cues") else tuple()

    def committed_caption_index(self, canonical_rows):
        """Read-only interval geometry for a view consuming this published canonical revision."""
        if self._view_cues is not canonical_rows:
            return None
        return self._cue_order, self._view_by_id, self._cue_starts, self._cue_prefix_max_end, self._cue_interval_index

    def subscribe(self, callback: DeltaSubscriber) -> None:
        if callback not in self._subscribers:
            self._subscribers.append(callback)

    def unsubscribe(self, callback: DeltaSubscriber) -> None:
        try:
            self._subscribers.remove(callback)
        except ValueError:
            pass

    def transaction(
        self,
        project: "SubtitleProject",
        *,
        action_id: str,
        dirty: DirtyDomain = DirtyDomain.NONE,
        affected_cue_ids: Iterable[str] = (),
        affected_sequence_ids: Iterable[str] = (),
        affected_ranges: Iterable[tuple[int, int]] = (),
        selection_before: str | None = None,
        selection_after: str | None = None,
        snapshot_cues: bool = True,
        studio_state_keys: Iterable[str] | None = None,
        replace_state_keys: Iterable[str] = (),
        generation_metadata_keys: Iterable[str] = (),
        replace_generation_keys: Iterable[str] = (),
        replace_media: bool = False,
        media_untouched: bool = False,
        replace_cues: bool = False,
        caption_switch=None,
    ) -> "StateTransaction":
        return StateTransaction(
            self,
            project,
            action_id=_action_id(action_id),
            dirty=dirty,
            affected_cue_ids=affected_cue_ids,
            affected_sequence_ids=affected_sequence_ids,
            affected_ranges=affected_ranges,
            selection_before=selection_before,
            selection_after=selection_after,
            snapshot_cues=snapshot_cues,
            studio_state_keys=studio_state_keys,
            replace_state_keys=replace_state_keys,
            generation_metadata_keys=generation_metadata_keys,
            replace_generation_keys=replace_generation_keys,
            replace_media=replace_media,
            media_untouched=media_untouched,
            replace_cues=replace_cues,
            caption_switch=caption_switch,
        )

    def _emit(self, delta: StateDelta) -> None:
        for subscriber in tuple(self._subscribers):
            try:
                subscriber(delta)
            except Exception as exc:  # state is committed; a UI failure must not corrupt it
                emit("view.failed", level="ERROR", result="failed", revision_after=delta.revision,
                     exception=exception_info(exc), consumer=getattr(subscriber,"__qualname__",type(subscriber).__name__))
                self.subscriber_errors.append(
                    f"{delta.action_id}: {type(exc).__name__}: {exc}"
                )
                warnings.warn(
                    f"Studio state subscriber failed for {delta.action_id}: {exc}",
                    RuntimeWarning,
                    stacklevel=2,
                )


def _projected_ids(before, after):
    """The captions that a view made straight from ``before`` changed; None: it was not, or it moved time too."""
    if getattr(after, 'native_previous_tree_id', None) != id(before.tree) or after.native_translate:
        return None
    return after.native_removed | after.native_inserted | after.native_modified


def _snapshot_tree(value, *, lazy):
    if isinstance(value, EvidenceDirectory):
        if lazy:
            return value.snapshot(_json_snapshot)
        value = dict(value.snapshot(dict))
    if isinstance(value, FieldDirectory):
        if lazy and value.name == 'generation_metadata':
            return value.snapshot_metadata(_json_snapshot)
        value = value.copy()
    if type(value) is dict:
        return {key: _snapshot_tree(item, lazy=lazy) for key, item in value.items()}
    if type(value) in (tuple, list):
        return type(value)(_snapshot_tree(item, lazy=lazy) for item in value)
    from .edit_journal import JournalRecords
    if type(value) is JournalRecords:       # one packed step of the history, never changed
        return value if lazy else value.expand()
    return marshal.loads(encode_snapshot(value)) if lazy else value


def encode_snapshot(value):
    """Seal a data-only transaction value without invoking extension copy hooks."""
    # Resolve the same complete input as a plain mapping. Report damaged
    # attachments before falling back to a conversion of wrapper types.
    if isinstance(value, EvidenceDirectory):
        # Resolve on a private directory. A backup must not consume the live
        # project's lazy references, even if reading a later attachment fails.
        detached = value.snapshot(dict)
        value = detached.copy()
    elif isinstance(value, FieldDirectory):
        value = value.copy()
    try:
        return marshal.dumps(value)
    except (ValueError, TypeError):
        value = _snapshot_tree(value, lazy=False)
    try:
        return marshal.dumps(value)
    except (ValueError, TypeError) as exc:
        pending=[value];visited=set();bad=type(value).__name__
        for _ in range(100000):
            if not pending:break
            item=pending.pop()
            if id(item) in visited:continue
            visited.add(id(item))
            if type(item) is dict:pending.extend(item.values())
            elif type(item) in (list,tuple):pending.extend(item)
            elif item is not None and type(item) not in (str,int,float,bool,bytes):
                bad=type(item).__module__+'.'+type(item).__qualname__;break
        emit('snapshot.rejected',module='projects',result='failed',object_type=bad,
             inspected_objects=len(visited),values_included=False)
        raise TypeError("Project snapshot contains non-serializable runtime data: "+bad) from exc


def _json_snapshot(value):
    """Copy data only; never call extension/Qt object's deepcopy hooks."""
    from .edit_journal import KEY, set_aside
    value, history = set_aside(value)
    try:
        result = marshal.loads(marshal.dumps(value))
    except (ValueError, TypeError):
        result = _snapshot_tree(value, lazy=True)
    if history is not None:
        result[KEY] = history
    return result


def _restore_generation(metadata, snapshot):
    for key, (present, value) in snapshot.items():
        if present is None:
            metadata.restore_ref(key, *value)
        elif present:
            metadata[key] = value
        elif key in metadata:
            del metadata[key]


class StateTransaction(AbstractContextManager["StateTransaction"]):
    """Nested-safe, rollback-capable mutation boundary for one user action."""

    def __init__(
        self,
        state: ProjectStateRuntime,
        project: "SubtitleProject",
        *,
        action_id: str,
        dirty: DirtyDomain,
        affected_cue_ids: Iterable[str],
        affected_sequence_ids: Iterable[str],
        affected_ranges: Iterable[tuple[int, int]],
        selection_before: str | None,
        selection_after: str | None,
        snapshot_cues: bool = True,
        studio_state_keys: Iterable[str] | None = None,
        replace_state_keys: Iterable[str] = (),
        generation_metadata_keys: Iterable[str] = (),
        replace_generation_keys: Iterable[str] = (),
        replace_media: bool = False,
        media_untouched: bool = False,
        replace_cues: bool = False,
        caption_switch=None,
    ) -> None:
        self.caption_switch = caption_switch
        self.preserved_captions = None
        self._owner = None
        self.state = state
        self.project = project
        self.action_id = action_id
        self.dirty = DirtyDomain(dirty)
        self.snapshot_cues = bool(snapshot_cues)
        self._replace_media = bool(replace_media)
        # Only settings change what is seen or heard: no list of media is copied or looked through again.
        self._media_untouched = bool(media_untouched)
        self._replace_state_keys = set(replace_state_keys)
        self.retained_razor = False
        self.timing_only_cue_ids = frozenset()
        self.captions_alone = False     # the metadata it changes belongs to captions
        self._replace_cues = bool(replace_cues)
        self._cue_list_before = None
        self.affected_cue_ids = {str(item) for item in affected_cue_ids if str(item)}
        self.affected_sequence_ids = {
            str(item) for item in affected_sequence_ids if str(item)
        }
        self.affected_ranges = {
            (max(0, int(start)), max(0, int(end)))
            for start, end in affected_ranges
        }
        self.selection_before = (
            state.selected_cue_id if selection_before is None else str(selection_before)
        )
        self.selection_after = (
            (self.selection_before if state.selection_wanted is None else state.selection_wanted)
            if selection_after is None else str(selection_after)
        )
        self._parent: StateTransaction | None = None
        self._sequence_snapshot: EditSequence | None = None
        self._sequence_before: SequenceState | None = None
        self._cues_snapshot = None
        self._cues_snapshot_is_full = False
        self._geometry_snapshot = None
        self._styles_snapshot = None
        self._effects_snapshot = None
        self._recipes_snapshot = None
        self._metadata_snapshot = None
        self._studio_state_keys=None if studio_state_keys is None else frozenset(studio_state_keys)
        self._studio_key_snapshot=None
        self._generation_keys=frozenset(generation_metadata_keys)
        self._replace_generation_keys=frozenset(replace_generation_keys)
        if self._replace_generation_keys and (not self._replace_cues or
                not self._replace_generation_keys <= self._generation_keys or self._studio_state_keys is None):
            raise ValueError("Replacement metadata requires an owned cue replacement with declared fields")
        self._generation_snapshot={}
        self._media_pool_snapshot = None
        self._video_tracks_snapshot = None
        self._audio_tracks_snapshot = None
        self._av_track_groups_snapshot = None
        self._entity_epoch_snapshot = None

    def apply_prepared_geometry(self, values) -> None:
        """Replace owned transform fields and retain exact rollback references."""
        compatible = (DirtyDomain.CUE_STYLE | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.NATIVE_SUBTITLE |
                      DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.TRANSFORM | DirtyDomain.AUTOSAVE)
        parent_owns_cues = self._parent is None or self._parent.snapshot_cues
        if (self.snapshot_cues or not parent_owns_cues or self.dirty & ~compatible
                or values.keys() != self.affected_cue_ids):
            raise ValueError("invalid prepared caption geometry transaction")
        targets = [(cue, values[cue.id]) for cue in self.project.cues if cue.id in values]
        if len(targets) != len(values) or any(type(transform) is not dict for _, transform in targets):
            raise ValueError("prepared caption geometry does not match the project")
        # A parent transaction already owns its general cue snapshots.
        if self._parent is None:
            self._geometry_snapshot = [(cue, cue.transform, cue.appearance_generation) for cue, _ in targets]
        for cue, transform in targets:
            cue.transform = transform
            cue.appearance_generation += 1

    def mark_dirty(
        self,
        domains: DirtyDomain,
        *,
        cue_ids: Iterable[str] = (),
        sequence_ids: Iterable[str] = (),
        ranges: Iterable[tuple[int, int]] = (),
    ) -> None:
        target = self._parent or self
        if domains & MEDIA_DOMAINS:
            target._media_untouched = False
        target.affected_cue_ids.update(str(item) for item in cue_ids if str(item))
        target.affected_sequence_ids.update(
            str(item) for item in sequence_ids if str(item)
        )
        target.affected_ranges.update(
            (max(0, int(start)), max(0, int(end))) for start, end in ranges
        )
        target._capture_domains(DirtyDomain(domains))
        target.dirty |= DirtyDomain(domains)

    def __enter__(self) -> "StateTransaction":
        active = self.state._active
        if active is not None:
            if getattr(active,'keyframe_change',None) or getattr(active,'clip_composition_before',None):
                raise RuntimeError("a scoped clip replacement must own the transaction")
            if self._replace_media or active._replace_media or self._replace_cues or active._replace_cues:
                raise RuntimeError("prepared replacements must own the transaction")
            self._parent = active
            if self.dirty & DirtyDomain.PROJECT_METADATA:
                active._adopt_metadata_scope(self._studio_state_keys)
                active._generation_keys |= self._generation_keys
            active.mark_dirty(
                self.dirty,
                cue_ids=self.affected_cue_ids,
                sequence_ids=self.affected_sequence_ids,
                ranges=self.affected_ranges,
            )
            active.selection_after = self.selection_after
            return self
        owner = vars(self.project).get('_formal_owner')
        if owner is not None and self.caption_switch and not owner.legacy:
            # Undo of an edit made before the captions were borrowed and taken back
            # (caption_reclaim): its revisions know nothing of the edits in between.
            # The ordinary document keeps those when the old revision is installed.
            opened = lambda root: getattr(root, 'base', None) or root
            live = vars(self.project).get('_caption_revision')
            if live is not None and opened(live) is not opened(self.caption_switch[0]):
                owner.retire()
                for name in ('cues', 'studio_state', 'generation_metadata'):getattr(self.project, name)
        self.state._active = self
        if owner is not None:
            if self.caption_switch or (owner.studio_bound and self.action_id in ('video_keyframe', 'razor_splice')):
                self._owner = owner
                owner.read_depth += 1
            elif not owner.studio_bound and self.action_id != 'select_cue' and self.dirty & ~(DirtyDomain.CUE_SELECTION | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.QC | DirtyDomain.AUTOSAVE):
                owner.lend()
        from ..diagnostics.studio_events import begin_transaction, release_transaction
        self._diagnostic = begin_transaction(self)
        try:
            self._capture_domains(self.dirty)
            if self._studio_state_keys is not None:
                self._capture_domains(DirtyDomain.PROJECT_METADATA)
        except BaseException:
            self._end_owned_access()
            self.state._active = None
            release_transaction(self._diagnostic)
            raise
        return self

    def _end_owned_access(self):
        if self._owner is not None:
            self._owner.read_depth -= 1
            self._owner = None

    def _adopt_metadata_scope(self,keys):
        if self._studio_state_keys is None:return
        # A nested writer need not share its parent's replace-only contract.
        detached=self._replace_state_keys if keys is None else self._replace_state_keys.intersection(keys)
        for key in detached:
            if self._studio_key_snapshot and key in self._studio_key_snapshot:
                present,value=self._studio_key_snapshot[key]
                self._studio_key_snapshot[key]=(present,_json_snapshot(value))
        self._replace_state_keys.difference_update(detached)
        if keys is not None:
            missing=set(keys)-self._studio_state_keys
            if self._studio_key_snapshot is not None:
                for key in missing:
                    self._studio_key_snapshot[key]=(key in self.project.studio_state,_json_snapshot(self.project.studio_state.get(key)))
            self._studio_state_keys|=frozenset(keys)
            return
        saved=self._studio_key_snapshot
        generation_saved=dict(self._generation_snapshot)
        self._studio_state_keys=None
        self._capture_domains(DirtyDomain.PROJECT_METADATA)
        if saved is not None:
            state=self._metadata_snapshot[1]
            for key,(present,value) in saved.items():
                if present:state[key]=_json_snapshot(value)
                else:state.pop(key,None)
        if generation_saved:
            _restore_generation(self._metadata_snapshot[2], generation_saved)

    def _caption_index_only(self, extra=DirtyDomain(0)):
        """A managed caption splice is not a mutation of the edit sequence."""
        if (not self.caption_switch or not self._replace_cues or self._replace_media
                or self.affected_sequence_ids
                or (self.dirty | extra) & (MEDIA_DOMAINS | DirtyDomain.SEQUENCE_STRUCTURE
                    | DirtyDomain.CLIP_STATUS | DirtyDomain.ASSET_CATALOG
                    | DirtyDomain.AUDIO_GAIN | DirtyDomain.VIDEO_KEYFRAMES)):
            return False
        before,after = self.caption_switch
        if _projected_ids(before, after) is not None:
            return True
        if self._studio_state_keys or self._generation_keys or (self.dirty | extra) & DirtyDomain.PROJECT_METADATA:
            return False
        step = after if after.parent is before else before if before.parent is after else None
        return bool(getattr(step, "split_ids", None) or getattr(step, "splice_ids", None))

    def _capture_domains(self, domains: DirtyDomain) -> None:
        if domains & DirtyDomain.CUE_MODEL:
            if self._entity_epoch_snapshot is None:self._entity_epoch_snapshot={}
            keys=self.affected_cue_ids or set(self.state.entity_epochs)
            for key in keys:
                if key not in self._entity_epoch_snapshot:
                    self._entity_epoch_snapshot[key]=self.state.entity_epochs.get(key)
        if (domains & SEQUENCE_DOMAINS and self._sequence_snapshot is None
                and not self._caption_index_only(domains)):
            current = sequence_of(self.project)
            self._sequence_snapshot = current if self._replace_media else copy.deepcopy(current)
            self._sequence_before = SequenceState.capture(current)
        if domains & CUE_DOMAINS:
            if self.caption_switch:
                attrs = vars(self.project)
                self._caption_before = {k:attrs[k] for k in ('_caption_revision','cues','studio_state','generation_metadata') if k in attrs}
            elif self._replace_cues and self._cue_list_before is None:
                self._cue_list_before = self.project.cues
            # snapshot_cues=False is the splice-command contract: the caller
            # pre-validates every cue it inserts (timing + unique ids) so the
            # post-mutation validation in _validate_and_commit cannot fail,
            # and it owns rollback semantics for its own splice. Skipping the
            # full-list deepcopy here is what keeps O(affected) commands from
            # paying an O(all cues) snapshot on every apply.
            wants_full = bool(domains & DirtyDomain.CUE_MODEL) or not self.affected_cue_ids
            if self.snapshot_cues and not self._replace_cues:
                if self._cues_snapshot is None and wants_full:
                    self._cues_snapshot = copy.deepcopy(self.project.cues)
                    self._cues_snapshot_is_full = True
                elif self._cues_snapshot is None:
                    self._cues_snapshot = {
                        cue.id: copy.deepcopy(cue)
                        for cue in self.project.cues
                        if cue.id in self.affected_cue_ids
                    }
                elif not self._cues_snapshot_is_full:
                    for cue in self.project.cues:
                        if (
                            cue.id in self.affected_cue_ids
                            and cue.id not in self._cues_snapshot
                        ):
                            self._cues_snapshot[cue.id] = copy.deepcopy(cue)
                if wants_full and not self._cues_snapshot_is_full:
                    partial = self._cues_snapshot
                    self._cues_snapshot = [
                        copy.deepcopy(partial.get(cue.id, cue))
                        for cue in self.project.cues
                    ]
                    self._cues_snapshot_is_full = True
        if domains & STYLE_DOMAINS and self._styles_snapshot is None and not self.caption_switch:
            self._styles_snapshot = copy.deepcopy(self.project.styles)
            self._effects_snapshot = copy.deepcopy(self.project.effects)
            self._recipes_snapshot = copy.deepcopy(self.project.style_recipes)
        if domains & DirtyDomain.PROJECT_METADATA and self._metadata_snapshot is None and not self.caption_switch:
            if self._studio_state_keys is not None:
                metadata = self.project.generation_metadata
                for key in self._generation_keys:
                    if key not in self._generation_snapshot:
                        if isinstance(metadata, EvidenceDirectory) and key in metadata.refs:
                            self._generation_snapshot[key] = (None, (metadata.refs[key], metadata.locations.get(key)))
                            continue
                        value = metadata.get(key)
                        self._generation_snapshot[key]=(key in metadata,
                            value if key in self._replace_generation_keys else _json_snapshot(value))
                if self._studio_key_snapshot is None:
                    from .document_read import EDIT_JOURNAL_KEY,read_value
                    self._studio_key_snapshot={
                        key:(key in self.project.studio_state,
                             # The journal is replaced whole; lending it would write out every packed node.
                             read_value(self.project,'studio_state',key) if key==EDIT_JOURNAL_KEY and key in self._replace_state_keys
                             else self.project.studio_state.get(key)
                             if key in self._replace_state_keys else _json_snapshot(self.project.studio_state.get(key)))
                        for key in self._studio_state_keys}
            else:
                self._metadata_snapshot = (
                    copy.deepcopy(self.project.media),
                    _json_snapshot(self.project.studio_state),
                    _json_snapshot(self.project.generation_metadata),
                    _json_snapshot(self.project.render_settings),
                )
        if domains & DirtyDomain.ASSET_CATALOG and self._media_pool_snapshot is None:
            self._media_pool_snapshot = copy.deepcopy(self.project.media_pool)
        if domains & MEDIA_DOMAINS and not self._media_untouched and not (getattr(self,'keyframe_change',None) or getattr(self,'clip_composition_before',None)):
            if self._media_pool_snapshot is None:
                self._media_pool_snapshot = copy.deepcopy(self.project.media_pool)
            if self._video_tracks_snapshot is None:
                # A prepared replacement mutates only the new lists. Rollback
                # can put the original objects back without traversing them.
                own = (lambda value: value) if self._replace_media else copy.deepcopy
                self._video_tracks_snapshot = own(self.project.video_tracks)
                self._audio_tracks_snapshot = own(self.project.audio_tracks)
                self._av_track_groups_snapshot = own(self.project.av_track_groups)

    def _rollback(self) -> None:
        for clip,effects,transform in getattr(self,"clip_composition_before",()):
            clip.effects,clip.transform = effects,transform
        if change := getattr(self, "keyframe_change", None):
            clip, previous = change
            clip.effects = previous
        if self._geometry_snapshot is not None:
            for cue, transform, generation in self._geometry_snapshot:
                cue.transform = transform
                cue.appearance_generation = generation
        if self._metadata_snapshot is None:
            _restore_generation(self.project.generation_metadata, self._generation_snapshot)
        if self._entity_epoch_snapshot is not None:
            for key,value in self._entity_epoch_snapshot.items():
                if value is None:self.state.entity_epochs.pop(key,None)
                else:self.state.entity_epochs[key]=value
        if self._studio_key_snapshot is not None:
            for key,(present,value) in self._studio_key_snapshot.items():
                if present:self.project.studio_state[key]=value if key in self._replace_state_keys else _json_snapshot(value)
                else:self.project.studio_state.pop(key,None)
        if self._sequence_snapshot is not None:
            from ..timeline.studio_edit_sequence import replace_runtime_sequence

            sequence = self._sequence_snapshot
            replace_runtime_sequence(
                self.project, sequence if self._replace_media else copy.deepcopy(sequence), validate=False
            )
        if self.caption_switch:
            attrs = vars(self.project)
            for k in ('_caption_revision','cues','studio_state','generation_metadata'):
                attrs.pop(k, None)
            attrs.update(self._caption_before)
        elif self._cue_list_before is not None:
            self.project.cues = self._cue_list_before
        elif self._cues_snapshot is not None:
            if self._cues_snapshot_is_full:
                self.project.cues = copy.deepcopy(self._cues_snapshot)
            else:
                snapshots = self._cues_snapshot
                self.project.cues = [
                    copy.deepcopy(snapshots.get(cue.id, cue))
                    for cue in self.project.cues
                ]
        if self._styles_snapshot is not None:
            self.project.styles = copy.deepcopy(self._styles_snapshot)
            self.project.effects = copy.deepcopy(self._effects_snapshot)
            self.project.style_recipes = copy.deepcopy(self._recipes_snapshot)
        if self._metadata_snapshot is not None:
            (
                self.project.media,
                self.project.studio_state,
                self.project.generation_metadata,
                self.project.render_settings,
            ) = self._metadata_snapshot
        if self._media_pool_snapshot is not None:
            self.project.media_pool = copy.deepcopy(self._media_pool_snapshot)
        own = (lambda value: value) if self._replace_media else copy.deepcopy
        if self._video_tracks_snapshot is not None:
            self.project.video_tracks = own(self._video_tracks_snapshot)
        if self._audio_tracks_snapshot is not None:
            self.project.audio_tracks = own(self._audio_tracks_snapshot)
        if self._av_track_groups_snapshot is not None:
            self.project.av_track_groups = own(self._av_track_groups_snapshot)
        self.state.selected_cue_id = self.selection_before
        self.state.reindex_cues(self.project)
        # Rollback replaces canonical objects; derived indexes must not retain
        # the objects from the failed transaction even though no commit emits.
        self.state.playback_revision += 1
        self.state.composition_revision += 1
        self.state.playback_invalidation = 'transaction_rollback'
        self.state._playback_plan = None

    def _validate_and_commit(self) -> StateDelta:
        selection_domains = DirtyDomain.CUE_SELECTION | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.TRANSFORM
        if (self.action_id == "select_cue" and self.dirty & DirtyDomain.CUE_SELECTION
                and not self.dirty & ~selection_domains and not self.caption_switch
                and not self.affected_sequence_ids and self._studio_state_keys is None
                and not self._generation_keys and not self._replace_cues):
            # Selecting is a real UI commit. It neither rewrites the document
            # nor makes a pending media/word result stale. A nested writer
            # widens the mask/scope and still takes the validated path below.
            self.state.selected_cue_id = self.selection_after
            self.state.commit_count += 1
            return StateDelta(self.action_id, self.dirty, frozenset(self.affected_cue_ids),
                              frozenset(), tuple(sorted(self.affected_ranges)),
                              self.selection_before, self.selection_after, self.state.revision)
        if (not self.caption_switch and
                (self.dirty == DirtyDomain.VIDEO_KEYFRAMES | DirtyDomain.AUTOSAVE
                 or self.action_id == 'history_head' and self.dirty == DirtyDomain.AUTOSAVE)):
            self.state.revision += 1
            self.state.commit_count += 1
            change = getattr(self, 'keyframe_change', None)
            if change and self.state._playback_plan is not None:
                clip, _ = change
                if hasattr(self.state._playback_plan, "_catalog_index"):
                    del self.state._playback_plan._catalog_index
                proxy = self.state._playback_plan.window_clips.get(clip.id)
                if proxy is not None:
                    proxy.effects = clip.effects
            return StateDelta(self.action_id, self.dirty, frozenset(), frozenset(self.affected_sequence_ids),
                              tuple(self.affected_ranges), self.selection_before, self.selection_after,
                              self.state.revision, studio_state_fields=self._studio_state_keys,
                              keyframe_change=getattr(self, 'keyframe_change', None))
        light = marshal.loads(self.caption_switch[1].light) if self.caption_switch else self.project.studio_state
        visibility=(tuple((s.id,s.hidden) for s in self.project.speakers),
            tuple(sorted(light.get('subtitle_track_visibility',{}).items())))
        old_visibility=getattr(self.project,'_editorial_visibility_signature',visibility)
        self.project._editorial_visibility_signature=visibility
        # A jump in the history puts back what was there, a caption end shortened for the next one included:
        # planned again here, with less to go by than when it was shortened, it came back long (2026-12-24).
        if (not self.caption_switch and self.action_id not in ('caption_editor_preview', 'history_checkout', 'history.checkout')
                and self.project.generation_metadata.get('display_overlap_audit',{}).get('status') != 'user_undone'
                and (self.dirty & (DirtyDomain.CUE_CONTENT|DirtyDomain.CUE_TIMING|DirtyDomain.CUE_MODEL)
                     or visibility!=old_visibility)):
            from ..subtitle_rules.display_timing import reconcile_editorial_handoffs
            changed=reconcile_editorial_handoffs(self.project,
                () if visibility!=old_visibility else self.affected_cue_ids,self.state.cue_by_id,apply=False)
            if changed:
                self.timing_only_cue_ids = self.timing_only_cue_ids.difference(changed)
                self.mark_dirty(DirtyDomain.CUE_TIMING|DirtyDomain.TRANSFORM|DirtyDomain.QC|
                    DirtyDomain.AUTOSAVE|DirtyDomain.NATIVE_SUBTITLE|DirtyDomain.ADVANCED_PREVIEW,
                    cue_ids=changed)
                for index, cue in enumerate(self.project.cues):
                    if cue.id in changed:
                        if self._replace_cues:
                            # The prepared list shares unedited rows with the
                            # original. Reconciliation owns a new row for any
                            # neighbor it reaches before mutating that row.
                            cue = self.project.cues[index] = copy.copy(cue)
                        capture=vars(self.project).get('_journal_handoff_capture')
                        if capture is not None:
                            capture(index,cue,changed[cue.id])
                        cue.end_ms,cue.transform=changed[cue.id]
        local_index = self._caption_index_only()
        preserves_media = (local_index and not self._studio_state_keys and self.caption_switch[0].tree.max_end_ms
                           == self.caption_switch[1].tree.max_end_ms)
        if self.dirty & SEQUENCE_DOMAINS and not local_index:
            from ..timeline.studio_edit_sequence import runtime_of

            if not self.retained_razor:
                runtime_of(self.project).reindex(validate=True)
        if self.dirty & CUE_DOMAINS and self._geometry_snapshot is None and not self.caption_switch:
            targets = (
                [cue for cue in self.project.cues if cue.id in self.affected_cue_ids]
                if self.affected_cue_ids
                else list(self.project.cues)
            )
            for cue in targets:
                cue.validate(owned=self.action_id=="speaker_edit")
            if (
                self.dirty & DirtyDomain.CUE_MODEL
                and len({cue.id for cue in self.project.cues}) != len(self.project.cues)
            ):
                raise ValueError("duplicate cue id in state transaction")
        if self.dirty & (DirtyDomain.CUE_STYLE if self.caption_switch else STYLE_DOMAINS):
            for style in self.project.styles:
                style.validate()
            if self.project.style_recipes:
                from ..caption_style.style_recipe import StyleRecipe

                normalized = {}
                for recipe_id, payload in self.project.style_recipes.items():
                    normalized[str(recipe_id)] = StyleRecipe.from_dict(payload).to_dict()
                if not self.caption_switch or normalized != self.project.style_recipes:
                    self.project.style_recipes = normalized
        if self.dirty & DirtyDomain.PROJECT_METADATA:
            self.project.media.validate()
        if self.dirty & MEDIA_DOMAINS and not self.retained_razor and not self._media_untouched:
            from ..timeline.studio_media_pool import validate_media_graph

            if not (getattr(self,"keyframe_change",None) or getattr(self,"clip_composition_before",None)):
                validate_media_graph(self.project)
        elif self.dirty & DirtyDomain.ASSET_CATALOG:
            for asset in self.project.media_pool:asset.validate()
        if self.caption_switch:
            self.state.reindex_cues(self.project)
        elif self.dirty & CUE_DOMAINS:
            # Timeline projections are detached copies, including style/text.
            # Updating only the command lookup leaves playback routing on the
            # previous style even when the render revision is already current.
            # Canonical timeline views hold the actual cue objects. In-place
            # text/style edits are already visible there and change no interval
            # index. Detached projections still need the full refresh.
            shared_view = getattr(self.state, '_view_cues', None) is self.project.cues
            structural = DirtyDomain.CUE_MODEL | DirtyDomain.CUE_TIMING | DirtyDomain.PROJECT_METADATA | SEQUENCE_DOMAINS | MEDIA_DOMAINS
            if not shared_view or self.dirty & structural:
                self.state.reindex_cues(self.project)
        self.state.selected_cue_id = self.selection_after
        self.state.revision += 1
        selection = DirtyDomain.CUE_SELECTION | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.TRANSFORM
        picked_only = self.dirty & DirtyDomain.CUE_SELECTION and not self.dirty & ~selection     # no look changed
        # One caption's words or translation on a managed timeline: every look stays.
        own_words = self.caption_switch and getattr(self, 'local_caption_state', False) and not self.dirty & (
            DirtyDomain.CUE_STYLE | DirtyDomain.TRANSFORM | DirtyDomain.CUE_MODEL)
        if not picked_only and not own_words and self.dirty & (DirtyDomain.CUE_STYLE | DirtyDomain.TRANSFORM | DirtyDomain.PROJECT_METADATA | DirtyDomain.CUE_MODEL):
            self.state.presentation_revision += 1
        if self.dirty & (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING | DirtyDomain.CUE_MODEL
                         | SEQUENCE_DOMAINS):
            self.state.language_source_revision += 1
        # Fragment-merge QC requires matching style and effect on adjacent cues.
        if not self.retained_razor and self.dirty & (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING | DirtyDomain.CUE_MODEL | DirtyDomain.CUE_STYLE
                         | SEQUENCE_DOMAINS | MEDIA_DOMAINS | DirtyDomain.PROJECT_METADATA):
            # A proven partition of one continuous source changes editable clip
            # IDs, but no caption, source sample, translation or QC input.
            self.state.qc_revision += 1
        # A committed edit is the invalidation boundary, including undo/redo.
        # Selection, paint, QC and autosave alone do not rebuild media indexes.
        changed = self.dirty & ~CAPTIONS_ALONE
        named = self._studio_state_keys is not None and {*self._studio_state_keys, *self._generation_keys}
        if changed and not (changed == DirtyDomain.PROJECT_METADATA
                            and (self.captions_alone or named and named <= CAPTION_RECORDS)):
            self.state.composition_revision += 1
        if not picked_only and self.dirty & (MEDIA_DOMAINS | SEQUENCE_DOMAINS | CUE_DOMAINS
                         | DirtyDomain.PROJECT_METADATA | DirtyDomain.AUDIO_GAIN
                         | DirtyDomain.TRANSFORM):
            self.state.playback_revision += 1
            self.state.playback_invalidation = self.action_id
            plan = getattr(self,'retained_playback_plan',None) if self.retained_razor else None
            # A managed text edit invalidates pending lyric/alignment requests,
            # but it cannot change the media graph or the timeline's duration.
            # Retain the decoder map only for this proven narrow transaction.
            if preserves_media or (own_words and not self.dirty & (
                    MEDIA_DOMAINS | SEQUENCE_DOMAINS | DirtyDomain.CUE_TIMING |
                    DirtyDomain.PROJECT_METADATA | DirtyDomain.AUDIO_GAIN)
                    and not self.affected_sequence_ids):
                previous = getattr(self.state, '_playback_plan', None)
                if previous is not None and previous.project_identity == id(self.project):
                    plan = previous
            if plan is not None:
                plan.revision = self.state.playback_revision
            self.state._playback_plan = plan
        if self.dirty & (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_MODEL):
            if self.affected_cue_ids:
                # Never enumerates the ripples before it: that took 4 s in a 10,000-caption project.
                self.state._pending_content_roots.append((tuple(self.affected_cue_ids), self.state.revision))
        if self.dirty & (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING | DirtyDomain.CUE_MODEL):
            # Intent to omit an empty source belongs to one committed state.
            # Text/track/timing edits (including undo) retire that intent; style
            # and selection transactions leave unrelated confirmations alone.
            decisions = light.get('intentional_empty_sources')
            if isinstance(decisions, dict):
                for cue_id in self.affected_cue_ids:
                    decisions.pop(cue_id, None)
        self.state.commit_count += 1
        sequence_after = None
        if self.dirty & SEQUENCE_DOMAINS and not local_index:
            sequence_after = SequenceState.capture(sequence_of(self.project))
        ids = frozenset(self.affected_cue_ids)
        local_geometry_ids = ()
        if self.caption_switch:
            from ..timeline.caption_revision import ChangedIds
            before, after = self.caption_switch
            local = after if after.parent is before else before if before.parent is after else None
            local_ids = (getattr(local, 'split_ids', None) or getattr(local, 'splice_ids', None)
                         or _projected_ids(before, after))
            if local_ids and len(local_ids) <= 400 and not self.dirty & (MEDIA_DOMAINS | SEQUENCE_DOMAINS & ~DirtyDomain.TIMELINE_INDEX):
                local_geometry_ids = tuple(local_ids)
            ids = getattr(self, 'caption_ids', None) or getattr(local, 'splice_ids', None)
            if ids is None:
                ids = ChangedIds(before.tree, after.tree)
            self.state._pending_content_roots.append((ids, self.state.revision))
        relinked = frozenset()
        if self._media_pool_snapshot is not None and self.action_id in ('history_checkout', 'media_relink'):
            from ..media.media_availability import changed_bindings
            relinked = changed_bindings(self._media_pool_snapshot, self.project.media_pool,
                                        explicit=self.action_id == 'media_relink')
        return StateDelta(
            action_id=self.action_id,
            dirty=self.dirty,
            relinked_asset_ids=relinked,
            affected_cue_ids=ids,
            previous_tree_id=id(before.tree) if self.caption_switch else 0,
            local_geometry_ids=local_geometry_ids,
            preserves_media=preserves_media,
            caption_revision=((self.caption_switch[1] if self.caption_switch else self.preserved_captions)
                              if all(k not in vars(self.project) for k in ('cues','studio_state','generation_metadata')) else None),
            affected_sequence_ids=frozenset(self.affected_sequence_ids),
            affected_ranges=tuple(sorted(self.affected_ranges)),
            selection_before=self.selection_before,
            selection_after=self.selection_after,
            revision=self.state.revision,
            sequence_before=self._sequence_before,
            sequence_after=sequence_after,
            local_caption_state=getattr(self,"local_caption_state",False),
            studio_state_fields=self._studio_state_keys,
            generation_metadata_fields=self._generation_keys,
            cue_replacement_complete=self._replace_cues or getattr(self,"identified_splice",False),
            retained_razor=self.retained_razor,
            keyframe_change=getattr(self, "keyframe_change", None),
            timing_only_cue_ids=self.timing_only_cue_ids,
        )

    def __exit__(self, exc_type, exc, traceback) -> bool:
        if self._parent is not None:
            return False
        from ..diagnostics.studio_events import end_transaction, release_transaction
        handle = getattr(self, "_diagnostic", None)
        self.state._active = None
        try:
            if exc_type is not None:
                self._rollback()
                end_transaction(self, handle, error=exc)
                return False
            try:
                delta = self._validate_and_commit()
            except Exception as error:
                self._rollback()
                end_transaction(self, handle, error=error)
                raise
            if self._owner is not None:
                try:
                    self._owner.committed_clip(self.project, delta)
                except (TypeError, ValueError, OverflowError):
                    # An extension record outside the immutable schema still
                    # gets the formal writer's complete compatibility capture.
                    self._owner.retire()
            if delta.relinked_asset_ids:
                from ..media.media_availability import rebind_sources
                rebind_sources(self.project, delta.relinked_asset_ids,
                               superseded=getattr(self, 'superseded_media', None))
            self._end_owned_access()
            end_transaction(self, handle, committed=True)
            self.state.last_delta = delta
            self.state.delta_history.append(delta)
            if len(self.state.delta_history) > 128:
                del self.state.delta_history[:-128]
            self.state._emit(delta)
            return False
        finally:
            self._end_owned_access()
            release_transaction(handle)


def media_state_for(project):
    """A sample-preserving edit neither reads nor reconciles legacy cue aliases."""
    state = vars(project).get('_studio_state_runtime')
    return state if isinstance(state, ProjectStateRuntime) else state_for(project)


def state_for(project: "SubtitleProject") -> ProjectStateRuntime:
    state = getattr(project, "_studio_state_runtime", None)
    if not isinstance(state, ProjectStateRuntime):
        state = ProjectStateRuntime(project)
        setattr(project, "_studio_state_runtime", state)
    current_sequence_runtime = vars(project).get('_edit_sequence_runtime')
    if state._sequence_runtime is not current_sequence_runtime:
        sequence_of(project)
        state._sequence_runtime = getattr(project, "_edit_sequence_runtime", None)
    # Command lookup also contains derived projection IDs for old edited
    # projects. Compare only canonical rows at this legacy mutation boundary;
    # a replacement with the same cue ID still has to rebind the lookup.
    attrs = vars(project)
    owner = attrs.get('_caption_revision')
    if owner is not None and 'cues' not in attrs:
        if getattr(state, '_caption_tree', None) is not owner.tree:
            state.adopt_caption_root(project, owner)
        return state
    if getattr(state, '_caption_tree', None) is not None or len(state._canonical_objects)!=len(project.cues) or state._canonical_objects != {cue.id: id(cue) for cue in project.cues}:
        state.reindex_cues(project)
    return state


def notify_legacy_if_unbound(
    project: "SubtitleProject", callback: Callable[..., None] | None, *args
) -> None:
    """Compatibility adapter for non-Studio callers that still pass callbacks."""

    if callback is not None and not state_for(project).has_subscribers:
        callback(*args)
