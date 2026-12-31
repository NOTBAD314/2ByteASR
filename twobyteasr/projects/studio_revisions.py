"""Immutable render and persistence revisions for Subtitle Studio.

The GUI owns the mutable project graph.  Workers only receive the frozen DTOs
defined here, so a background compile or autosave can never observe a project
halfway through a transaction.
"""

from __future__ import annotations

import hashlib
import json
import logging
import marshal
from zlib import crc32
from dataclasses import dataclass, field, replace
from collections.abc import Mapping
from typing import Any

from ..timeline.studio_edit_sequence import sequence_of
from .studio_project import (
    PROJECT_SCHEMA_VERSION,
    STYLE_FIELDS_WRITTEN_WHEN_SET,
    StudioCue,
    StudioMedia,
    StudioSpeaker,
    SubtitleProject,
    SubtitleStyle,
    borrowed_media_records,
)
from .studio_runtime_state import DirtyDomain, StateDelta
from .recognition_evidence_store import EvidenceDirectory, EvidenceRef


@dataclass(frozen=True, slots=True)
class FrozenMap:
    items: tuple[tuple[str, "FrozenJSON"], ...] = ()


def render_translation_fields(project):
    """A display-only target. The record bank and translation history stay with the owner."""
    from ..subtitle_rules.subtitle_translation import DEFAULT_TARGET, container_target
    target = container_target(project)
    return {} if target == DEFAULT_TARGET else {"_render_translation_target": target}


@dataclass(frozen=True, slots=True)
class FieldChanges:
    source: object
    replacements: tuple
    deleted: frozenset

    def thaw(self):
        if (isinstance(self.source, CaptionField) and self.source.key is None
                and (self.source.name == 'generation_metadata'
                     or (self.source.name == 'studio_state' and EDIT_JOURNAL_KEY in self.deleted))):
            from .document_read import field_map
            return thaw_json(field_map(self))
        value=thaw_json(self.source)
        for key in self.deleted:value.pop(key,None)
        for key,item in self.replacements:value[key]=thaw_json(item)
        return value

    def without(self, key):
        return FieldChanges(self.source, tuple(pair for pair in self.replacements if pair[0] != key),
                            self.deleted | {key})


@dataclass(frozen=True,slots=True)
class CaptionRowsPatch:
    source: object
    nested: str
    rows: tuple

    def thaw(self):
        value=thaw_json(self.source)
        target=value.setdefault(self.nested,{}) if self.nested else value
        for key,blob in self.rows:
            if blob is None:target.pop(key,None)
            else:target[key]=thaw_json(blob)
        return value


@dataclass(frozen=True, slots=True, eq=False)
class CaptionField:
    revision: object
    name: str
    key: str | None = None

    def __reduce__(self):
        # Root replay happens in the receiving process. The IPC thread never
        # expands the word archive or migrates an entire translation bank.
        return type(self),(self.revision,self.name,self.key)

    def thaw(self):
        if self.name == "studio_state" and self.key not in (None, EDIT_JOURNAL_KEY):
            return self.revision.field(self.name, history=False)[self.key]
        if self.name == 'generation_metadata' and self.key is not None:
            banks = self.revision.translation_banks() if self.key in ('translations', 'translation_records') else None
            return self.revision.field(self.name, lazy=True)[self.key] if banks is None else banks[self.key]
        value = self.revision.field(self.name)
        return value[self.key] if self.key is not None else value


@dataclass(frozen=True, slots=True, eq=False)
class DeferredJSON:
    """An immutable value its owner writes out on demand (``source.thaw()``)."""
    source: object

    def thaw(self):
        return self.source.thaw()


@dataclass(frozen=True, slots=True)
class FrozenBlob:
    """A large, rarely read JSON value kept as its marshal bytes.

    2026-10-22: recognition evidence frozen as FrozenMap trees was millions
    of GC-tracked objects (each full collection on the GUI thread took
    0.3-0.6 s on 2090 cues) and a second in-memory copy of ~50 MB of rows.
    One bytes object per row is untracked and compact. ``plain`` says the
    value has only str-keyed dicts and lists, so loading it gives exactly
    what thawing a FrozenMap tree would; None means not checked yet. Capture
    does not check: walking 50 MB of rows in Python cost ~0.7 s of GUI time
    when a project opened. Whoever thaws checks (autosave thread, worker),
    and a value JSON cannot hold raises TypeError there.
    """
    data: bytes
    plain: bool | None = field(default=None, compare=False)

    @classmethod
    def capture(cls, value, data: bytes | None = None) -> "FrozenBlob":
        import marshal
        if data is None:
            try:
                data = marshal.dumps(value, 2)
            except ValueError:
                from ..storage.atomic_files import storable
                data = marshal.dumps(storable(value), 2)
        return cls(data)


@dataclass(frozen=True, slots=True)
class FrozenReceiptRows:
    """Large cue receipt maps in independently replaceable immutable blocks."""
    blocks: tuple[bytes, ...]
    BLOCKS = 64

    @classmethod
    def _index(cls, key):
        return crc32(key.encode("utf-8", errors="surrogatepass")) % cls.BLOCKS

    @classmethod
    def capture(cls, rows, previous=None):
        groups = [{} for _ in range(cls.BLOCKS)]
        for key in sorted(rows):
            groups[cls._index(key)][key] = rows[key]
        blocks = []
        for index, group in enumerate(groups):
            data = marshal.dumps(group, 2)
            old = previous.blocks[index] if previous is not None else None
            blocks.append(old if data == old else data)
        result = tuple(blocks)
        return previous if previous is not None and result == previous.blocks else cls(result)

    def patch(self, rows, changed_ids):
        touched = {}
        for key in changed_ids:
            touched.setdefault(self._index(key), []).append(key)
        blocks = list(self.blocks)
        for index, keys in touched.items():
            group = marshal.loads(blocks[index])
            for key in keys:
                if key in rows:
                    group[key] = rows[key]
                else:
                    group.pop(key, None)
            data = marshal.dumps(dict(sorted(group.items())), 2)
            if data != blocks[index]:
                blocks[index] = data
        result = tuple(blocks)
        return self if result == self.blocks else FrozenReceiptRows(result)

    def thaw(self, previous=None, plain=None):
        incremental = isinstance(previous, FrozenReceiptRows) and isinstance(plain, dict)
        rows = dict(plain) if incremental else {}
        for i, data in enumerate(self.blocks):
            if incremental and (data is previous.blocks[i] or data == previous.blocks[i]):
                continue
            group = marshal.loads(data)
            if incremental:
                for removed in marshal.loads(previous.blocks[i]).keys() - group.keys():
                    rows.pop(removed, None)
            for key, row in group.items():
                rows[key] = row if _plain_json(row) else thaw_json(freeze_json(row))
        return dict(sorted(rows.items()))


def _plain_json(value) -> bool:
    if isinstance(value, dict):
        return all(type(key) is str and _plain_json(item) for key, item in value.items())
    if isinstance(value, list):
        return all(_plain_json(item) for item in value)
    return value is None or isinstance(value, (str, int, float))


FrozenJSON = None | bool | int | float | str | tuple["FrozenJSON", ...] | FrozenMap | FrozenBlob | FrozenReceiptRows | EvidenceRef
# The reversible edit journal (studio/history_drawer_ui.py) lives in studio_state and grows by
# one node per undo step: a bulk edit of 250 captions adds 500+ records. Nothing that draws a
# caption reads it, so it is saved with the project but kept out of render revisions. With it
# inside, every edit froze the whole journal on the GUI thread, sent it to the ASS process,
# thawed it on the caption threads and rebuilt every caption (the state "had changed").
EDIT_JOURNAL_KEY = 'editor_branch_journal_v1'
_EMPTY_FROZEN_MAP = FrozenMap()


def freeze_json(value: Any) -> FrozenJSON:
    if value is None or type(value) in (bool, int, float, str):
        return value
    if type(value) is dict and not value:
        return _EMPTY_FROZEN_MAP
    if isinstance(value, Mapping):
        return FrozenMap(tuple(
            (str(key), freeze_json(item))
            for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))
        ))
    if isinstance(value, (list, tuple)):
        return tuple(freeze_json(item) for item in value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    # Refusing it here stopped the save and the recovery point of the whole project together.
    from ..storage.atomic_files import storable
    logging.getLogger(__name__).warning("工程里有存不进文件的值（%s），已换成最接近的写法", type(value).__name__)
    return freeze_json(storable(value))


def _freeze_auxiliary(value, previous=None):
    """Detach large, opaque state fields without building a second Python tree.

    Recovery captures also run the manual-save direct-write fence. Even when
    the word receipts match, an edit journal or retained review can dwarf them.
    Compare exact bytes, never object identity, including for in-place writes.
    Caption receipts keep their own structural patch representation.
    """
    if type(value) in (dict, list, tuple):
        try:
            data = marshal.dumps(value, 2)
        except (ValueError, TypeError):
            pass  # Mapping subclasses still use the normal JSON conversion.
        else:
            if isinstance(previous, FrozenBlob) and previous.data == data:
                return previous
            if len(data) >= 8192:
                return FrozenBlob(data)
    return freeze_json(value)


def thaw_json(value: FrozenJSON) -> Any:
    if isinstance(value, (CaptionField, FieldChanges, CaptionRowsPatch, DeferredJSON, EvidenceRef)):
        return value.thaw()
    if isinstance(value, FrozenReceiptRows):
        return value.thaw()
    if isinstance(value, FrozenMap):
        return {key: thaw_json(item) for key, item in value.items}
    if isinstance(value, tuple):
        return [thaw_json(item) for item in value]
    if isinstance(value, FrozenBlob):
        import marshal
        loaded = marshal.loads(value.data)
        plain = value.plain
        if plain is None:
            plain = _plain_json(loaded)
            object.__setattr__(value, 'plain', plain)       # the bytes never change: ask once
        # Tuples and non-str keys: the shape a FrozenMap tree would thaw to.
        return loaded if plain else thaw_json(freeze_json(loaded))
    return value


def _freeze_transform(value, freeze):
    """Leave render keys addressable, pack the unique per-word timing proof."""
    receipt = value.get('display_timing_receipt') if type(value) is dict else None
    if type(receipt) is not dict or not all(type(k) is str for k in value) or not _plain_json(receipt):
        return freeze(value)
    try:
        packed = FrozenBlob(marshal.dumps(receipt, 2), plain=True)
    except (ValueError, TypeError):
        return freeze(value)
    return FrozenMap(tuple((k, packed if k == 'display_timing_receipt' else freeze(value[k]))
                           for k in sorted(value)))


def _initial_cues(rows):
    """Share identical immutable appearance/layout fields within this capture only."""
    memo = {}

    def share(value):
        if type(value) is not dict or not value:
            return freeze_json(value)
        try:
            key = marshal.dumps(value, 2)
        except (ValueError, TypeError):
            return freeze_json(value)
        if key not in memo:
            if len(memo) >= 512 or len(key) > 8192:
                return freeze_json(value)
            memo[key] = freeze_json(value)
        return memo[key]

    return tuple(RenderCueDTO.capture(cue, freeze=share) for cue in rows)


@dataclass(frozen=True, slots=True)
class RenderCueDTO:
    id: str
    start_ms: int
    end_ms: int
    text: str
    speaker_id: str
    style_id: str
    effect_id: str
    original_text: str
    evidence_refs: tuple[str, ...]
    raw_ass_override: str
    appearance_override: FrozenJSON
    transform: FrozenJSON
    base_preset_id: str = ""
    appearance_generation: int = 0

    def with_interval(self, start_ms: int, end_ms: int) -> "RenderCueDTO":
        return RenderCueDTO(self.id, start_ms, end_ms, self.text, self.speaker_id,
                            self.style_id, self.effect_id, self.original_text,
                            self.evidence_refs, self.raw_ass_override, self.appearance_override,
                            self.transform, self.base_preset_id, self.appearance_generation)

    @classmethod
    def capture(cls, cue: StudioCue, *, freeze=freeze_json) -> "RenderCueDTO":
        return cls(
            id=str(cue.id),
            start_ms=int(cue.start_ms),
            end_ms=int(cue.end_ms),
            text=str(cue.text),
            speaker_id=str(cue.speaker_id),
            style_id=str(cue.style_id),
            effect_id=str(cue.effect_id),
            original_text=str(cue.original_text),
            evidence_refs=tuple(str(item) for item in cue.evidence_refs),
            raw_ass_override=str(cue.raw_ass_override),
            appearance_override=freeze(cue.appearance_override),
            transform=_freeze_transform(cue.transform, freeze),
            base_preset_id=str(cue.base_preset_id),
            appearance_generation=int(cue.appearance_generation),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "text": self.text,
            "speaker_id": self.speaker_id,
            "style_id": self.style_id,
            "effect_id": self.effect_id,
            "original_text": self.original_text,
            "evidence_refs": list(self.evidence_refs),
            "raw_ass_override": self.raw_ass_override,
            "appearance_override": thaw_json(self.appearance_override),
            "transform": thaw_json(self.transform),
            "base_preset_id": self.base_preset_id,
            "appearance_generation": self.appearance_generation,
        }


@dataclass(frozen=True, slots=True)
class RenderStyleDTO:
    id: str
    name: str
    font_family: str
    font_size: float
    primary_color: str
    outline_color: str
    outline_width: float
    outline2_color: str
    outline2_width: float
    shadow: float
    bold: bool
    italic: bool
    underline: bool
    back_color: str
    border_style: int
    spacing: float
    alignment: int
    margin_l: int
    margin_r: int
    margin_v: int
    position_x: int | None
    position_y: int | None
    scale_x: float
    scale_y: float
    font_style_name: str = ""
    font_weight: int = 0
    font_file: str = ""
    font_face_index: int = 0
    latin_font_family: str = ""

    @classmethod
    def capture(cls, style: SubtitleStyle) -> "RenderStyleDTO":
        return cls(**{
            field: getattr(style, field)
            for field in cls.__dataclass_fields__
        })

    def to_dict(self) -> dict[str, Any]:
        # Must agree with SubtitleProject.to_dict, or fingerprints differ.
        return {
            field: getattr(self, field)
            for field in self.__dataclass_fields__
            if getattr(self, field) or field not in STYLE_FIELDS_WRITTEN_WHEN_SET
        }


@dataclass(frozen=True, slots=True)
class SpeakerDTO:
    id: str
    name: str
    style_id: str
    color: str
    hidden: bool = False
    is_host: bool = False
    name_color: str = ""
    name_font: str = ""
    name_bold: bool = False

    @classmethod
    def capture(cls, speaker: StudioSpeaker) -> "SpeakerDTO":
        return cls(str(speaker.id), str(speaker.name), str(speaker.style_id), str(speaker.color),
                   bool(speaker.hidden), bool(speaker.is_host),
                   str(getattr(speaker, "name_color", "") or ""), str(getattr(speaker, "name_font", "") or ""),
                   bool(getattr(speaker, "name_bold", False)))

    def to_dict(self) -> dict[str, Any]:
        result = {
            "id": self.id, "name": self.name,
            "style_id": self.style_id, "color": self.color,
            "hidden": self.hidden, "is_host": self.is_host,
        }
        # Unstyled names keep the earlier record (and its cache keys).
        for key in ("name_color", "name_font", "name_bold"):
            if getattr(self, key):
                result[key] = getattr(self, key)
        return result


@dataclass(frozen=True, slots=True)
class MediaDTO:
    path: str
    display_name: str
    duration_ms: int
    fingerprint: str
    width: int
    height: int

    @classmethod
    def capture(cls, media: StudioMedia) -> "MediaDTO":
        return cls(
            str(media.path), str(media.display_name), int(media.duration_ms),
            str(media.fingerprint), int(media.width), int(media.height),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path, "display_name": self.display_name,
            "duration_ms": self.duration_ms, "fingerprint": self.fingerprint,
            "width": self.width, "height": self.height,
        }


@dataclass(frozen=True, slots=True)
class SubtitleRenderRevision:
    project_id: str
    revision_id: int
    mapping_revision: int
    visual_revision: int
    play_res_x: int
    play_res_y: int
    cues: tuple[RenderCueDTO, ...]
    styles: tuple[RenderStyleDTO, ...]
    speakers: tuple[SpeakerDTO, ...]
    effects: FrozenJSON
    style_recipes: FrozenJSON
    preview_key: str = ""
    generation_metadata: FrozenJSON = ""
    studio_state: FrozenJSON = ""
    frame_rate: object = None
    # LIVE consumers select cues in project time; native ASS uses source time.
    timeline_cues: tuple[RenderCueDTO, ...] | None = None
    word_animations: FrozenJSON = None
    glossary_ids: tuple[str, ...] = ()
    # (evidence reference, kind) of every recognition row, never the rows: see recognition/word_sources.py.
    word_sources: tuple[tuple[str, str], ...] = ()

    @property
    def compile_key(self) -> tuple[str, int, int, str]:
        # The bilingual flag rides inside preview_key so toggling the mode
        # produces a new key (and thus a fresh ASS compile) without changing
        # the tuple arity consumers compare.
        from .studio_revisions import thaw_json

        # Only these two small keys affect bilingual layout. Thawing the
        # caption archive here used to hold the actor lock for hundreds of ms.
        if isinstance(self.studio_state, FrozenMap):
            state = {key: thaw_json(value) for key, value in self.studio_state.items
                     if key in {"bilingual", "bilingual_mode"}}
        else:
            state = self.studio_state if isinstance(self.studio_state, Mapping) else {}
        from ..caption_style.bilingual_layout import settings_from_state
        settings = settings_from_state(state if isinstance(state, Mapping) else {})
        flag = "mono" if settings.mode == "original" else "bi:" + repr(sorted(settings.to_dict().items()))
        return (
            self.project_id,
            self.mapping_revision,
            self.visual_revision,
            f"{self.preview_key}|{flag}",
        )


@dataclass(frozen=True, slots=True)
class PersistenceRevision:
    generation: int
    project_id: str
    schema_version: int
    created_at: str
    updated_at: str
    media: MediaDTO
    media_pool: FrozenJSON
    video_tracks: FrozenJSON
    audio_tracks: FrozenJSON
    av_track_groups: FrozenJSON
    cues: tuple[RenderCueDTO, ...]
    speakers: tuple[SpeakerDTO, ...]
    styles: tuple[RenderStyleDTO, ...]
    effects: FrozenJSON
    style_recipes: FrozenJSON
    generation_metadata: FrozenJSON
    asr_evidence: FrozenJSON
    glossary_ids: tuple[str, ...]
    edit_history: FrozenJSON
    render_settings: FrozenJSON
    report_path: str
    original_outputs: FrozenJSON
    studio_state: FrozenJSON
    edit_sequence: FrozenJSON
    content_token: object = field(default=None, compare=False, repr=False)
    # Only for a recovery taken from the window without the writer's confirmation.
    # Empty bytes mean that the opened project had no extension blocks.
    recovery_extensions: bytes | None = field(default=None, repr=False)

    def to_payload(self, *, skip: frozenset[str] | set[str] = frozenset()) -> dict[str, Any]:
        """Thawed project payload; fields in ``skip`` are left empty (the
        formal writer encodes those straight from their frozen values)."""
        if skip:
            payload = replace(self, **{name: FrozenMap() for name in skip}).to_payload()
            return payload
        return {
            "media": self.media.to_dict(),
            "media_pool": thaw_json(self.media_pool),
            "video_tracks": thaw_json(self.video_tracks),
            "audio_tracks": thaw_json(self.audio_tracks),
            "av_track_groups": thaw_json(self.av_track_groups),
            "cues": [cue.to_dict() for cue in self.cues],
            "speakers": [speaker.to_dict() for speaker in self.speakers],
            "styles": [style.to_dict() for style in self.styles],
            "effects": thaw_json(self.effects),
            "style_recipes": thaw_json(self.style_recipes),
            "generation_metadata": thaw_json(self.generation_metadata),
            "asr_evidence": thaw_json(self.asr_evidence),
            "glossary_ids": list(self.glossary_ids),
            "edit_history": thaw_json(self.edit_history),
            "render_settings": thaw_json(self.render_settings),
            "report_path": self.report_path,
            "original_outputs": thaw_json(self.original_outputs),
            "studio_state": thaw_json(self.studio_state),
            "edit_sequence": thaw_json(self.edit_sequence),
            "project_id": self.project_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "schema_version": self.schema_version,
        }


def _reuse_equal(captured, previous) -> tuple:
    """``captured`` DTOs, with the previous object kept wherever it is equal.

    Autosave text and caption previews are reused by DTO identity."""
    by_id = {item.id: item for item in previous or ()}
    result = []
    for dto in captured:
        old = by_id.get(dto.id)
        result.append(old if old is not None and old == dto else dto)
    return tuple(result)


_CUE_DIRTY = (
    DirtyDomain.CUE_MODEL | DirtyDomain.CUE_CONTENT
    | DirtyDomain.CUE_TIMING | DirtyDomain.CUE_STYLE
)
_STYLE_DIRTY = DirtyDomain.CUE_STYLE | DirtyDomain.ADVANCED_PREVIEW
_MAPPING_DIRTY = (
    DirtyDomain.CUE_MODEL | DirtyDomain.CUE_TIMING
    | DirtyDomain.SEQUENCE_STRUCTURE | DirtyDomain.PROJECT_METADATA
)
_VISUAL_DIRTY = (
    DirtyDomain.CUE_MODEL | DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_TIMING
    | DirtyDomain.CUE_STYLE | DirtyDomain.ADVANCED_PREVIEW
    | DirtyDomain.PROJECT_METADATA
)


class StudioRevisionStore:
    """Project-lifetime structural-sharing boundary for worker inputs."""

    def __init__(self, project: SubtitleProject, *, revision: int = 0) -> None:
        from .save_ownership import access
        with access(project):
            self._initialize(project, revision)
        owner = vars(project).get('_formal_owner')
        if owner is not None:
            owner.publish(self._persistence)
            with access(project):
                owner.know_evidence('pin', self._persistence.asr_evidence, project.asr_evidence or {})

    def _initialize(self, project, revision):
        from ..timeline.caption_revision import current
        initial_root = current(project)
        self.project = project
        owner = vars(project).get('_formal_owner')
        self._evidence_protocol = 4
        if initial_root is not None and owner is not None and not owner.legacy and 'asr_evidence' not in owner.exposed:
            evidence = project.asr_evidence
            packed = initial_root.evidence.data
            if evidence.keys() == packed.keys():
                self._evidence_protocol = 2
                self._evidence_rows = {key:(row, packed[key], FrozenBlob(packed[key])) for key,row in evidence.items()}
                self._evidence_frozen = FrozenMap(tuple((key,self._evidence_rows[key][2]) for key in sorted(evidence)))
        self.mapping_revision = 1
        self.visual_revision = 1
        self._cues = initial_root.tree if initial_root is not None else _initial_cues(project.cues)
        # Protocol 4 encodes reference sharing based on transient refcounts.
        # Use the same value-based signature on both sides of a manual save.
        self._manual_cue_memo = {}
        import marshal
        for cue,dto in zip(project.cues,self._cues):
            try:self._manual_cue_memo[cue.id]=(marshal.dumps(cue.__dict__,2),dto)
            except (TypeError,ValueError):pass
        self._render_cues = self._capture_render_cues()
        self._timeline_cues = self._capture_timeline_cues()
        self._styles = tuple(RenderStyleDTO.capture(style) for style in project.styles)
        self._speakers = tuple(SpeakerDTO.capture(speaker) for speaker in project.speakers)
        self._effects = freeze_json(project.effects)
        self._recipes = freeze_json(project.style_recipes)
        self._persistence = self._capture_persistence(revision)
        self._qc_base = self._persistence
        self._qc_base_current = True
        self._persistence_pending = None
        self.render = self._capture_render(revision)
        if initial_root is not None:
            initial_root.install(project)
            runtime = getattr(project, '_studio_state_runtime', None)
            if runtime is not None:
                runtime.adopt_caption_root(project, initial_root)

    def journal_cues(self, revision):
        """Immutable canonical rows if presentation has captured this exact edit."""
        return self._cues if self.render.revision_id == revision else None

    def authoring_render(self):
        """Presentation inputs with persisted cue IDs rather than render projections.

        Independent captions have no source-ASS rows. An edit still needs the
        current authored DTOs when one source has several display instances.
        """
        return replace(self.render, cues=self._cues, timeline_cues=None)

    def _capture_render_cues(self) -> tuple:
        """2026-09-19 P0：预览渲染（native ASS）用 source 域投影。

        mpv 在 mapped 序列下时钟恒在源域——此前 ASS 事件是 remap 出来的
        序列时间，剪辑模式视频字幕永不命中。identity 序列零开销直通
        （直接复用持久化捕获的同一批 DTO，不重复 capture）。
        持久化（autosave/保存）仍捕获 project.cues 全集，永不被片段视图
        污染。
        """
        from ..timeline.studio_edit_sequence import projected_cues, sequence_of
        from ..timeline.studio_caption_timeline import independent_captions
        if independent_captions(self.project):
            # Independent objects are rendered once by CaptionScene against
            # the project clock. A native source-time event is ambiguous when
            # the same media is reused or the bottom video lane is disabled.
            return ()
        if sequence_of(self.project).is_identity():
            return tuple(self._cues)
        return _reuse_equal(
            (RenderCueDTO.capture(cue) for cue in projected_cues(self.project, domain="source")),
            getattr(self, "_render_cues", ()))

    def _capture_timeline_cues(self) -> tuple:
        from ..timeline.studio_edit_sequence import projected_cues, sequence_of
        if self.project.render_settings.get('_cue_domain') == 'timeline':
            # Independent caption objects already use the project clock;
            # projected_cues returns this exact canonical list regardless of
            # video cuts. Reuse the incrementally captured DTOs as well.
            return self._cues
        if sequence_of(self.project).is_identity():
            return self._cues
        return _reuse_equal((RenderCueDTO.capture(c) for c in projected_cues(self.project, domain='timeline')),
                            getattr(self, "_timeline_cues", ()))

    def _frozen_studio_state(self, *, history: bool = True) -> FrozenJSON:
        """studio_state is ~280 KB on a long project (caption timeline) and
        most render revisions do not touch it. Reuse the previous frozen value
        when the content (marshal bytes: exact types and key order) is equal.

        ``history=False`` leaves the edit journal out (see ``EDIT_JOURNAL_KEY``):
        what a render revision carries. Saves keep the default."""
        state = self.project.studio_state or {}
        from .document_read import FieldDirectory
        if isinstance(state,FieldDirectory):return state.frozen_map(history=history)
        if not history:
            if EDIT_JOURNAL_KEY in state:
                state = {key: value for key, value in state.items() if key != EDIT_JOURNAL_KEY}
            return self._frozen_state(state, '_render_state_memo', '_render_heavy_signatures')
        from .edit_journal import freezer_of, packed
        if packed(state.get(EDIT_JOURNAL_KEY)):
            # Freeze the history by node, never via a full graph walk.
            graph = freezer_of(vars(self.project).get('_formal_owner') or self).freeze(state[EDIT_JOURNAL_KEY])
            rest = {k: v for k, v in state.items() if k != EDIT_JOURNAL_KEY}
            frozen = self._frozen_state(rest, '_studio_state_memo', '_studio_heavy_signatures')
            return FrozenMap(tuple(sorted((*frozen.items, (EDIT_JOURNAL_KEY, graph)))))
        return self._frozen_state(state, '_studio_state_memo', '_studio_heavy_signatures')

    def _frozen_state(self, state, memo_name, signatures_name) -> FrozenJSON:
        import marshal
        memo = getattr(self, memo_name, None)
        heavy = ('caption_timeline', 'term_word_overrides')
        signatures = tuple(hashlib.sha256(marshal.dumps(state.get(key), 4)).digest() for key in heavy)
        if isinstance(memo, FrozenMap) and getattr(self, signatures_name, None) == signatures:
            previous = dict(memo.items)
            frozen = FrozenMap(tuple((str(key), previous[key] if key in heavy and key in previous
                                      else _freeze_auxiliary(value, previous.get(str(key))))
                for key, value in sorted(state.items(), key=lambda pair: str(pair[0]))))
            from ..diagnostics.save_trace import current as current_save_trace
            trace = current_save_trace()
            if trace:
                trace.counters['studio_heavy_snapshot_cache_hits'] = 1
            if frozen == memo:
                return memo
            setattr(self, memo_name, frozen)
            return frozen
        frozen = self._freeze_studio_state_sharing(state, memo)
        # Each heavy receipt is already compared exactly below. Marshalling
        # the complete state first duplicated all word evidence on every save.
        setattr(self, signatures_name, signatures)
        if frozen == memo:return memo
        setattr(self, memo_name, frozen)
        return frozen

    def manual_save_cues(self):
        """Exact direct-write fence, sharing unchanged immutable cue DTOs."""
        import marshal
        previous=self._manual_cue_memo
        current={}
        result=[]
        for cue in self.project.cues:
            try:signature=marshal.dumps(cue.__dict__,2)
            except (TypeError,ValueError):signature=None
            hit=previous.get(cue.id)
            dto=hit[1] if signature is not None and hit is not None and hit[0]==signature else RenderCueDTO.capture(cue)
            result.append(dto)
            current[cue.id]=(signature,dto)
        self._manual_cue_memo=current
        return tuple(result)

    def _freeze_studio_state_sharing(self, state, memo=None) -> FrozenJSON:
        """``freeze_json(state)``, reusing every unchanged caption receipt.

        One timing/text edit changes one or two of thousands of caption
        receipts (with their word lists), but re-freezing all of them was
        ~78% of a Q/W commit on a 3000-caption project. A receipt is reused
        only when its marshal bytes (exact types and key order) are equal."""
        import marshal
        from ..timeline.studio_caption_timeline import KEY
        timeline = state.get(KEY)
        instances = timeline.get("instances") if isinstance(timeline, Mapping) else None
        prior_fields = dict(memo.items) if isinstance(memo, FrozenMap) else {}
        def frozen_state_item(key, item):
            if key != 'term_word_overrides' or not isinstance(item, Mapping):
                return _freeze_auxiliary(item, prior_fields.get(str(key))) if key != KEY else freeze_json(item)
            # Word overrides are opaque JSON to render/persistence consumers.
            # Keep each cue as an immutable blob, using exact content bytes
            # rather than object identity to detect in-place edits too.
            previous = getattr(self, '_word_override_freeze_memo', {})
            current = {}
            for cue_id, row in item.items():
                try:
                    data = marshal.dumps(row, 2)
                except (ValueError, TypeError):
                    return freeze_json(item)
                old = previous.get(str(cue_id))
                frozen = old[1] if old is not None and old[0] == data else FrozenBlob.capture(row, data)
                current[str(cue_id)] = (data, frozen)
            self._word_override_freeze_memo = current
            return FrozenMap(tuple((name, current[name][1]) for name in sorted(current)))
        if not isinstance(instances, Mapping):
            self._receipt_blocks = None
            self._receipt_freeze_memo = {}
            return FrozenMap(tuple((str(key), frozen_state_item(key, item))
                                   for key, item in sorted(state.items(), key=lambda pair: str(pair[0]))))
        if len(instances) >= 512 and all(type(k) is str for k in instances):
            try:
                frozen_instances = FrozenReceiptRows.capture(instances, getattr(self, "_receipt_blocks", None))
            except (ValueError, TypeError):
                return freeze_json(state)
            self._receipt_blocks = frozen_instances
            self._receipt_freeze_memo = {}
        else:
            self._receipt_blocks = None
            previous = getattr(self, "_receipt_freeze_memo", {})
            current = {}
            entries = []
            for name, receipt in sorted(instances.items(), key=lambda pair: str(pair[0])):
                try:
                    data = marshal.dumps(receipt, 2)
                except ValueError:
                    return freeze_json(state)
                hit = previous.get(str(name))
                frozen = hit[1] if hit is not None and hit[0] == data else FrozenBlob.capture(receipt, data)
                current[str(name)] = (data, frozen)
                entries.append((str(name), frozen))
            self._receipt_freeze_memo = current
            frozen_instances = FrozenMap(tuple(entries))

        # The original caption archive is large and normally unchanged. It
        # was still recursively frozen for every character despite receipt
        # sharing above. Compare bytes (not identity: callers may mutate it)
        # and retain exactly one immutable value, owned by this project store.
        def frozen_aux(key, item):
            if key != "source_archive":
                return freeze_json(item)
            try:
                data = marshal.dumps(item, 2)
            except ValueError:
                return freeze_json(item)
            prior = getattr(self, "_source_archive_freeze_memo", None)
            if prior is not None and prior[0] == data:
                return prior[1]
            # The archive is opaque evidence to live captions. Keep one byte
            # blob instead of thousands of GC-tracked dict/tuple trees. Its
            # persisted JSON is unchanged and formal saves still compare bytes.
            frozen = FrozenBlob.capture(item, data)
            self._source_archive_freeze_memo = (data, frozen)
            return frozen

        def frozen_timeline():
            return FrozenMap(tuple(
                (str(key), frozen_instances if key == "instances" else frozen_aux(key, item))
                for key, item in sorted(timeline.items(), key=lambda pair: str(pair[0]))))
        return FrozenMap(tuple(
            (str(key), frozen_timeline() if key == KEY else frozen_state_item(key, item))
            for key, item in sorted(state.items(), key=lambda pair: str(pair[0]))))

    def _scoped_caption_state(self, delta):
        from ..timeline.studio_caption_timeline import KEY
        previous=self.render.studio_state
        if not isinstance(previous,FrozenMap):return self._frozen_studio_state(history=False)
        state=dict(previous.items)
        current=self.project.studio_state
        for key in (delta.studio_state_fields or ()):
            if key==EDIT_JOURNAL_KEY: continue
            if key not in current:
                state.pop(key,None)
                continue
            before=state.get(key)
            if key in (KEY,'term_word_overrides','manual_caption_text') and before is not None:
                nested='instances' if key==KEY else ''
                value=current[key]
                rows=value.get(nested,{}) if nested else value
                old=dict(before.rows) if isinstance(before,CaptionRowsPatch) else {}
                for cid in delta.affected_cue_ids:
                    old[cid]=FrozenBlob.capture(rows[cid]) if cid in rows else None
                state[key]=CaptionRowsPatch(before.source if isinstance(before,CaptionRowsPatch) else before,nested,tuple(old.items()))
            else:
                state[key]=FrozenBlob.capture(current[key])
        return FrozenMap(tuple(sorted(state.items())))

    def _cue_edit_studio_state(self, affected: frozenset[str]) -> FrozenJSON:
        """Capture a typed content edit without hashing unrelated word receipts.

        Content-only commands may update the target's word override/receipt
        and small bookkeeping maps. They do not rewrite the source archive or
        unrelated receipts. Structure, timing, metadata and formal saves keep
        the full content check. No mutable project objects enter the revision.
        """
        from ..timeline.studio_caption_timeline import KEY
        previous = self.render.studio_state
        if not isinstance(previous, FrozenMap):
            return self._frozen_studio_state(history=False)
        old_state = dict(previous.items)

        def rows(value, before):
            if isinstance(before, FrozenReceiptRows) and isinstance(value, Mapping):
                return before.patch(value, affected)
            if not isinstance(value, Mapping) or not isinstance(before, FrozenMap):
                return freeze_json(value)
            frozen = dict(before.items)
            changed = False
            for cue_id in affected:
                if cue_id not in value:
                    changed |= cue_id in frozen
                    frozen.pop(cue_id, None)
                    continue
                row = FrozenBlob.capture(value[cue_id])
                prior = frozen.get(cue_id)
                frozen[cue_id] = prior if row == prior else row
                changed |= row != prior
            if not changed:
                return before
            return FrozenMap(tuple(sorted(frozen.items())))

        captured = []
        for name, value in sorted((self.project.studio_state or {}).items()):
            if name == EDIT_JOURNAL_KEY:
                continue                       # saved with the project, never render state
            before = old_state.get(name)
            if name == KEY and isinstance(value, Mapping) and isinstance(before, FrozenMap):
                old_timeline = dict(before.items)
                timeline = []
                for key, item in sorted(value.items()):
                    prior = old_timeline.get(key)
                    if key == 'instances':
                        frozen = rows(item, prior)
                    elif key == 'source_archive' and prior is not None:
                        frozen = prior
                    else:
                        frozen = freeze_json(item)
                    timeline.append((key, frozen))
                frozen = FrozenMap(tuple(timeline))
            elif name == 'term_word_overrides':
                frozen = rows(value, before)
            else:
                frozen = _freeze_auxiliary(value, before)
            captured.append((name, frozen))
        return FrozenMap(tuple(captured))

    def _capture_render(self, revision: int, *, style_only: bool = False,
                        content_ids: frozenset[str] = frozenset(), refresh_metadata: bool = False, local_delta=None) -> SubtitleRenderRevision:
        settings = self.project.render_settings
        from ..timeline.caption_frame_time import project_frame_rate
        from ..caption_style.word_animation import build_word_animation, needs_word_plan
        from ..timeline.studio_edit_sequence import source_cue_id_of
        from .document_read import read_cues
        source_cues = {c.id: c for c in read_cues(self.project)} if self._render_cues else {}
        word_plans = {}
        # Independent captions use CaptionScene; do not realign the entire
        # project for the empty legacy ASS revision on every style edit.
        for rendered in self._render_cues:
            if not needs_word_plan(self.project.effects.get(rendered.effect_id, {})):
                continue
            source = source_cues.get(source_cue_id_of(rendered.id))
            if source is None:
                continue
            plan = build_word_animation(self.project, source, rendered.text)
            plan['original_duration_ms'] = plan['duration_ms']
            plan['clock_offset_ms'] = rendered.start_ms-source.start_ms
            plan['duration_ms'] = rendered.end_ms-rendered.start_ms
            for span in plan.get('spans', ()):
                span['start_ms'] += source.start_ms-rendered.start_ms
                span['end_ms'] += source.start_ms-rendered.start_ms
            word_plans[rendered.id] = plan
        from ..glossary.glossary_binding import applied_library_ids
        return SubtitleRenderRevision(
            project_id=str(self.project.project_id),
            revision_id=int(revision),
            mapping_revision=self.mapping_revision,
            visual_revision=self.visual_revision,
            play_res_x=max(1, int(settings.get("play_res_x", 1920))),
            play_res_y=max(1, int(settings.get("play_res_y", 1080))),
            cues=self._render_cues,
            styles=self._styles,
            speakers=self._speakers,
            effects=self._effects,
            style_recipes=self._recipes,
            # ASS/CaptionScene need translations, their target and display
            # metadata. Recognition histories and terminology/source receipts
            # belong to persistence, not every live visual revision.
            generation_metadata=(self.render.generation_metadata if content_ids and not refresh_metadata
                                 else self._render_metadata()),
            studio_state=(self._scoped_caption_state(local_delta) if local_delta is not None else self.render.studio_state if style_only else
                          self._cue_edit_studio_state(content_ids) if content_ids else
                          self._frozen_studio_state(history=False)),
            frame_rate=project_frame_rate(self.project),
            timeline_cues=self._timeline_cues,
            word_animations=freeze_json(word_plans),
            glossary_ids=applied_library_ids(self.project)[0],
            word_sources=self._word_sources(),
        )

    def _word_sources(self) -> tuple[tuple[str, str], ...]:
        """Which recognition rows exist, and which of them measured their words.

        Every edit asks. Rows seen before are recognized by identity, as in
        ``_frozen_evidence``; only new ones are looked into."""
        from operator import is_
        from .save_ownership import access
        with access(self.project):      # nothing of the rows leaves here, so they are not lent out
            evidence = self.project.asr_evidence
        if not isinstance(evidence, Mapping):
            return ()
        rows, sources = getattr(self, '_word_source_memo', None) or ({}, ())
        if len(rows) == len(evidence) and all(map(is_, evidence.values(), map(rows.get, evidence))):
            return sources
        from ..recognition.word_sources import source_kind
        kinds = dict(sources)
        sources = tuple(sorted((str(key), kinds[str(key)] if key in rows and rows[key] is row else source_kind(row))
                               for key, row in evidence.items()))
        self._word_source_memo = dict(evidence), sources
        return sources

    def _render_metadata(self):
        """Keep the immutable translation view across edits to unrelated rows."""
        import marshal
        metadata = self.project.generation_metadata or {}
        from .document_read import FieldDirectory
        if isinstance(metadata,FieldDirectory):
            return self._render_punctuation_metadata(metadata.frozen_map(('translations','speaker_names')))
        view = metadata.get('translations', {})
        memo = getattr(self, '_render_translation_view', None)
        try:
            content = marshal.dumps(view, 2)
        except (ValueError, TypeError):
            content = None
        if content is not None and memo is not None and content == memo[0]:
            frozen = memo[1]
        elif type(view) is dict and all(type(k) is str and type(v) is str for k,v in view.items()):
            frozen = FrozenMap(tuple(sorted(view.items())))
        else:
            frozen = freeze_json(view)
        self._render_translation_view = (content,frozen) if content is not None else None
        return self._render_punctuation_metadata(FrozenMap((
            ('speaker_names', freeze_json(metadata.get('speaker_names', {}))), ('translations', frozen))))

    def _render_punctuation_metadata(self, fields):
        from ..subtitle_rules.punctuation_style import protected_terms_of
        from .document_read import read_value
        language = read_value(self.project, 'generation_metadata', 'language') or {}
        from ..subtitle_rules.punctuation_style import manual_translation_epochs
        from .document_read import FieldDirectory
        metadata=self.project.generation_metadata
        if isinstance(metadata,FieldDirectory) and metadata.released is None:
            epochs=metadata.root.manual_epochs()
        else:
            epochs=freeze_json(manual_translation_epochs(
                {'translation_records':read_value(self.project,'generation_metadata','translation_records')}))
        return FrozenMap((*fields.items, ('manual_translation_epochs',epochs),
                *render_translation_fields(self.project).items(),
                ('canonical_terms', freeze_json(protected_terms_of(self.project))),
                          ('language', freeze_json(language.get('code', '') if isinstance(language, dict) else language))))

    def _frozen_evidence(self, *, deep: bool = False) -> FrozenJSON:
        """``freeze_json(project.asr_evidence)`` without re-reading unchanged rows.

        Recognition evidence is most of a large project (about 50 MB of word
        rows in report-eb10) and editing does not change it, yet marshalling
        all of it to notice that took ~80 ms of every autosave snapshot on the
        GUI thread (2026-10-22). A row object seen before is reused as it is;
        a new object is compared by its marshal bytes, so an equal copy (undo
        restores a deepcopy) keeps sharing the frozen row. Editing code only
        adds or replaces rows; ``deep`` compares every row's bytes anyway
        (formal saves and the idle check), which also catches a row changed in
        place.
        """
        import marshal
        evidence = self.project.asr_evidence
        if not isinstance(evidence, dict) or any(type(key) is not str for key in evidence):
            return self._frozen_metadata("asr_evidence")
        previous = getattr(self, "_evidence_rows", None) or {}
        from ..diagnostics.save_trace import current as current_save_trace
        trace = current_save_trace()
        if trace:
            trace.counters['evidence_rows_checked'] = len(evidence)
        rows = {}
        changed = len(previous) != len(evidence) or getattr(self, "_evidence_frozen", None) is None
        for key, row in evidence.items():
            hit = previous.get(key)
            if hit is not None and hit[0] is row and not deep:
                rows[key] = hit
                continue
            try:
                data = marshal.dumps(row, self._evidence_protocol)
            except ValueError:
                self._evidence_rows = self._evidence_frozen = None
                return self._frozen_metadata("asr_evidence")
            if hit is not None and hit[1] == data:
                rows[key] = (row, hit[1], hit[2])
                continue
            rows[key] = (row, data, FrozenBlob.capture(row, data))
            changed = True
        self._evidence_rows = rows
        if changed:
            self._evidence_frozen = FrozenMap(tuple((key, rows[key][2]) for key in sorted(rows)))
        return self._evidence_frozen

    def evidence_rows_changed_in_place(self, keys) -> list[str]:
        """Rows among ``keys`` whose content no longer matches their frozen copy.

        The idle check walks the evidence a slice at a time; a mismatch drops
        the row from the memo so the next snapshot freezes it again.
        """
        import marshal
        rows = getattr(self, "_evidence_rows", None) or {}
        evidence = self.project.asr_evidence if isinstance(self.project.asr_evidence, Mapping) else {}
        stale = []
        for key in keys:
            hit = rows.get(key)
            row = evidence.get(key)
            if hit is None or row is None or hit[0] is not row:
                continue
            try:
                same = marshal.dumps(row, self._evidence_protocol) == hit[1]
            except ValueError:
                same = False
            if not same:
                stale.append(key)
                rows[key] = (None, hit[1], hit[2])
        return stale

    def _frozen_metadata(self, name):
        import marshal
        value = getattr(self.project, name)
        from .document_read import FieldDirectory
        if isinstance(value,FieldDirectory):return value.frozen_value()
        if isinstance(value, EvidenceDirectory):
            if value.refs:
                items = {k: _freeze_auxiliary(v) for k, v in value.plain.items()}
                items.update(value.attachments())
                return FrozenMap(tuple(sorted(items.items())))
            value = value.plain
        try:
            signature = marshal.dumps(value, 2)
        except (ValueError, TypeError):
            return freeze_json(value)
        memo = getattr(self, "_metadata_freeze_memo", None)
        if memo is None:
            memo = self._metadata_freeze_memo = {}
        previous = memo.get(name)
        if previous is not None and previous[0] == signature:
            return previous[1]
        frozen = FrozenBlob.capture(value, signature)
        memo[name] = (signature, frozen)
        return frozen

    def _capture_persistence(self, generation: int, *, deep: bool = False, for_qc: bool = False) -> PersistenceRevision:
        project = self.project
        state = getattr(project, '_studio_state_runtime', None)
        if state is not None and state._active is not None:
            raise RuntimeError("不能在媒体编辑事务提交前捕获保存快照")
        if not for_qc:
            from ..timeline.studio_media_pool import validate_media_graph
            validate_media_graph(project)
        return PersistenceRevision(
            generation=int(generation),
            project_id=str(project.project_id),
            schema_version=int(project.schema_version or PROJECT_SCHEMA_VERSION),
            created_at=str(project.created_at), updated_at=str(project.updated_at),
            media=MediaDTO.capture(project.media),
            **{name: FrozenBlob.capture(rows) for name, rows in borrowed_media_records(project).items()},
            cues=self._cues, speakers=self._speakers, styles=self._styles,
            effects=self._effects, style_recipes=self._recipes,
            # Marshal bytes decide reuse: ~10x cheaper than freezing again
            # (generation metadata: 2 ms instead of 21 ms on 2090 cues).
            generation_metadata=self._frozen_metadata("generation_metadata"),
            asr_evidence=self._frozen_evidence(deep=deep),
            glossary_ids=tuple(str(item) for item in project.glossary_ids),
            edit_history=self._frozen_metadata("edit_history"),
            render_settings=freeze_json(project.render_settings),
            report_path=str(project.report_path),
            original_outputs=self._frozen_metadata("original_outputs"),
            # Same content as the render revision's copy; usually a memo hit.
            studio_state=(self._autosave_studio_state() if not deep else self._frozen_studio_state()),
            edit_sequence=FrozenBlob.capture(sequence_of(project).to_dict()),
        )

    def _autosave_studio_state(self):
        """Use committed immutable word data; capture current view/decision state.

        Caption/word mutations belong to content/timing/model/metadata commands,
        which already captured their render revision. Save-only commands and
        viewport capture change the other keys. An initial/hidden revision and
        every explicit deep save retain the full compatibility content check.
        This is the same typed-input trust boundary used for ASR evidence rows.
        """
        state=self.project.studio_state
        from .document_read import FieldDirectory
        if isinstance(state,FieldDirectory):return state.frozen_map()
        previous=getattr(getattr(self,'render',None),'studio_state',None)
        owner=vars(self.project).get("_formal_owner")
        # Plain/legacy projects permit in-place changes outside the typed
        # command stream. A render handle alone cannot vouch for those rows.
        if owner is None or owner.legacy:
            return self._frozen_studio_state()
        if (not isinstance(state,Mapping) or not isinstance(previous,FrozenMap)
                or getattr(self,'_render_pending_revision',None) is not None):
            return self._frozen_studio_state() if state is not None else freeze_json(None)
        old=dict(previous.items)
        heavy={'caption_timeline','term_word_overrides'}
        return FrozenMap(tuple((key, old[key] if key in heavy and key in old else _freeze_auxiliary(value, old.get(key)))
                               for key,value in sorted(state.items())))

    @property
    def persistence(self) -> PersistenceRevision:
        if self._persistence_pending is not None:
            self.refresh_persistence(self._persistence_pending)
        return self._persistence

    def qc_snapshot(self) -> PersistenceRevision:
        """Current QC inputs without recapturing a save on every local edit.

        Content/presentation commands change cue DTOs and scoped studio state;
        their recognition evidence, source media and model metadata are shared
        immutable inputs. Other mutations invalidate that base. Formal saves
        and autosaves still use their own complete persistence boundary.
        """
        owner=vars(self.project).get('_formal_owner')
        if owner is not None and owner.studio_bound and owner.snapshot is not None:
            snapshot = owner.pin(self.project, deep=False)
            return replace(snapshot, generation=self.render.revision_id,
                           studio_state=_qc_fields(snapshot.studio_state, EDIT_JOURNAL_KEY),
                           generation_metadata=_qc_fields(snapshot.generation_metadata, 'independent_asr_runs'))
        if not self._qc_base_current:
            runtime = getattr(self.project, '_studio_state_runtime', None)
            generation=getattr(runtime, 'revision', self._persistence.generation)
            # The QC child hydrates and validates its private graph before
            # running rules. A QC scan must not normalize the live editor
            # or acknowledge the still-pending save.
            self._qc_base=self._capture_persistence(generation, for_qc=True)
            self._qc_base_current=True
        render = self.materialize_render()
        return replace(self._qc_base, generation=render.revision_id,
                       generation_metadata=_qc_fields(self._qc_base.generation_metadata, 'independent_asr_runs'),
                       cues=self._cues, speakers=self._speakers, styles=self._styles,
                       effects=self._effects, style_recipes=self._recipes,
                       studio_state=render.studio_state,
                       glossary_ids=tuple(str(item) for item in self.project.glossary_ids))

    def consume(self, delta: StateDelta, *, prepare_render: bool = True) -> None:
        project = self.project
        dirty = delta.dirty
        root = getattr(delta, 'caption_revision', None)
        if root is not None and not delta.retained_razor:
            banks=getattr(vars(project).get('_formal_owner'),'banks',{})
            state_bank=banks.get('studio_state')
            meta_bank=banks.get('generation_metadata')
            self._cues = self._timeline_cues = root.tree
            self._render_cues = ()
            if not delta.local_caption_state or dirty & DirtyDomain.CUE_TIMING:
                self.mapping_revision += 1
            self.visual_revision += 1
            # These edits keep every recognition row. Only an edit made while the page was hidden,
            # and not captured since, may have changed one.
            sources = (self.render.word_sources if getattr(self, '_render_pending_revision', None) is None
                       else self._word_sources())
            self.render = replace(self.render, revision_id=delta.revision, cues=(), timeline_cues=root.tree,
                word_sources=sources,
                visual_revision=self.visual_revision, mapping_revision=self.mapping_revision,
                generation_metadata=(self._render_punctuation_metadata(meta_bank.frozen_map(('translations','speaker_names'))) if meta_bank is not None
                                     else CaptionField(root,'render_metadata')),
                studio_state=state_bank.frozen_map(history=False) if state_bank is not None else root.render_state())
            self._render_pending_revision = None
            self._persistence_pending = delta.revision
            self._qc_base_current = False
            return
        if delta.retained_razor or (dirty & DirtyDomain.VIDEO_KEYFRAMES and not dirty & ~(DirtyDomain.VIDEO_KEYFRAMES | DirtyDomain.AUTOSAVE)):
            # The splice preserves every source sample and caption. The save
            # snapshot still captures the new clip IDs and lineage.
            self.render = replace(self.render, revision_id=delta.revision)
            self._persistence_pending = delta.revision
            return
        from ..subtitle_rules.current_issues import LEGACY_INPUTS
        scoped_metadata = bool(dirty & DirtyDomain.PROJECT_METADATA
            and delta.studio_state_fields is not None
            and delta.studio_state_fields <= {'glossary_proofread_review','manual_caption_text','term_word_overrides',LEGACY_INPUTS}
            and delta.generation_metadata_fields <= {'translations','translation_records','glossary_review_jobs'})
        local_domains = (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_STYLE | DirtyDomain.CUE_SELECTION
                         | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.NATIVE_SUBTITLE
                         | DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.TRANSFORM
                         | DirtyDomain.QC | DirtyDomain.AUTOSAVE | DirtyDomain.ASSET_CATALOG)
        if dirty & ~local_domains:
            self._qc_base_current = False
        if dirty and not dirty & ~(DirtyDomain.AUTOSAVE | DirtyDomain.ASSET_CATALOG):
            # Review retention/ignore and panel state are save-only. They
            # cannot invalidate the visible caption/geometry revision.
            self.render = replace(self.render, revision_id=delta.revision)
            self._persistence_pending = delta.revision
            return
        if (dirty and not dirty & ~(DirtyDomain.PROJECT_METADATA | DirtyDomain.AUTOSAVE)
                and delta.studio_state_fields == {EDIT_JOURNAL_KEY} and not delta.generation_metadata_fields
                and not delta.affected_cue_ids):
            # The edit journal's head or a new node (written after every undo
            # step): save-only too, the journal is not in the render revision.
            self.render = replace(self.render, revision_id=delta.revision)
            self._persistence_pending = delta.revision
            return
        if not dirty & (_VISUAL_DIRTY | _MAPPING_DIRTY | _STYLE_DIRTY | DirtyDomain.AUTOSAVE):
            # Selection/paint/QC is not a render revision. Re-freezing all ASR
            # metadata here made selection cost grow with the entire project.
            self.render = replace(self.render, revision_id=delta.revision)
            return
        if dirty & _CUE_DIRTY:
            current = {cue.id: cue for cue in project.cues}
            # Immutable equal presentation records can be shared within one
            # capture. This bounded transaction-local memo needs no invalidation.
            import marshal
            presentation = {}
            def freeze_presentation(value):
                if type(value) is dict and not value:
                    return _EMPTY_FROZEN_MAP
                if delta.action_id=='speaker_edit' and type(value) is dict and len(value)==1 and 'display_handoff' in value:
                    # A unique display receipt per subtitle. Interning thousands of
                    # these as nested tuples provides no reuse; keep exact JSON bytes.
                    return FrozenMap((('display_handoff',FrozenBlob.capture(value['display_handoff'])),))
                try:key = marshal.dumps(value, 2)
                except (TypeError, ValueError):return freeze_json(value)
                if key not in presentation:presentation[key] = freeze_json(value)
                return presentation[key]
            # Speaker reassignment keeps every caption ID and order. Any
            # accompanying display timing change adds its ID to the delta.
            stable_speaker_edit = (delta.action_id == 'speaker_edit' and len(current) == len(self._cues)
                                   and all(item.id in current for item in self._cues))
            from ..timeline.caption_interval_tree import CaptionTree,EditCost
            local_tree=(isinstance(self._cues,CaptionTree) and delta.local_caption_state
                        and not dirty & DirtyDomain.CUE_MODEL and not delta.cue_replacement_complete
                        and 0<len(delta.affected_cue_ids)<=16 and len(current)==len(self._cues)
                        and all(k in current and self._cues.get_by_id(k) is not None for k in delta.affected_cue_ids))
            if local_tree:
                cost=EditCost()
                for key in delta.affected_cue_ids:
                    updated=RenderCueDTO.capture(current[key],freeze=freeze_presentation)
                    self._cues=self._cues.replace_row(key,(updated,),cost)
            elif delta.cue_replacement_complete and delta.affected_cue_ids:
                previous = {item.id: item for item in (self._cues.query_range(float('-inf'),float('inf'))
                            if isinstance(self._cues,CaptionTree) else self._cues)}
                affected = delta.affected_cue_ids
                retimed = delta.timing_only_cue_ids
                rows = []
                for cue in project.cues:
                    prior = previous.get(cue.id)
                    if prior is None or (cue.id in affected and cue.id not in retimed):
                        # A history jump can name every caption. One that is still equal keeps its object.
                        captured = RenderCueDTO.capture(cue, freeze=freeze_presentation)
                        prior = prior if prior == captured else captured
                    elif cue.id in retimed:
                        prior = prior.with_interval(cue.start_ms, cue.end_ms)
                    rows.append(prior)
                self._cues = tuple(rows)
            elif (dirty & DirtyDomain.CUE_MODEL and not stable_speaker_edit) or not delta.affected_cue_ids:
                # A split or delete keeps every unchanged cue's DTO object.
                self._cues = _reuse_equal((RenderCueDTO.capture(cue) for cue in project.cues), self._cues)
            else:
                affected = delta.affected_cue_ids
                self._cues = tuple(
                    RenderCueDTO.capture(current[item.id], freeze=freeze_presentation)
                    if item.id in affected and item.id in current else item
                    for item in self._cues
                    if item.id in current
                )
            # 文本/时间编辑也要反映进 source 域投影（剪辑模式重派生；
            # identity 走快路径复用 _cues）。
            self._render_cues = self._capture_render_cues()
        if dirty & _STYLE_DIRTY:
            self._styles = tuple(RenderStyleDTO.capture(style) for style in project.styles)
            self._effects = freeze_json(project.effects)
            self._recipes = freeze_json(project.style_recipes)
        if dirty & (DirtyDomain.PROJECT_METADATA | DirtyDomain.CUE_MODEL):
            # A speaker renamed, added or hidden may be announced as a change of the captions only.
            self._speakers = _reuse_equal((SpeakerDTO.capture(speaker) for speaker in project.speakers), self._speakers)
        if dirty & (_MAPPING_DIRTY & ~DirtyDomain.PROJECT_METADATA if scoped_metadata else _MAPPING_DIRTY):
            self.mapping_revision += 1
            # 序列结构变化会改变 source 域投影（预览 ASS 的 cue 集合与
            # 裁边时间），必须重捕获渲染 cue。
            self._render_cues = self._capture_render_cues()
        if dirty & _VISUAL_DIRTY:
            self.visual_revision += 1
        if dirty & (_CUE_DIRTY | _MAPPING_DIRTY):
            self._timeline_cues = self._capture_timeline_cues()
        style_domains = (DirtyDomain.CUE_STYLE | DirtyDomain.TIMELINE_PIXELS | DirtyDomain.NATIVE_SUBTITLE
                         | DirtyDomain.ADVANCED_PREVIEW | DirtyDomain.TRANSFORM | DirtyDomain.AUTOSAVE)
        style_only = bool(dirty & DirtyDomain.CUE_STYLE) and not bool(dirty & ~style_domains)
        content_domains = (DirtyDomain.CUE_CONTENT | DirtyDomain.CUE_STYLE | DirtyDomain.TIMELINE_PIXELS
                           | DirtyDomain.NATIVE_SUBTITLE | DirtyDomain.ADVANCED_PREVIEW
                           | DirtyDomain.TRANSFORM | DirtyDomain.QC | DirtyDomain.AUTOSAVE)
        content_ids = (delta.affected_cue_ids if delta.affected_cue_ids
                       and dirty & DirtyDomain.CUE_CONTENT and not dirty & ~(content_domains | (DirtyDomain.PROJECT_METADATA if scoped_metadata else DirtyDomain.NONE))
                       and project.render_settings.get('_cue_domain') == 'timeline' else frozenset())
        # A field-only presentation transaction changes no caption receipts or
        # other studio metadata. Reuse the immutable state for that exact set
        # of typed domains; text/timing/structure/metadata changes recapture.
        # Explicitly scoped media commands never edit caption receipts.
        # Reuse their immutable rows instead of hashing the whole caption timeline.
        media_scope = (dirty & (DirtyDomain.VIDEO_TRACKS | DirtyDomain.AUDIO_TRACKS)
                       and not dirty & (_CUE_DIRTY | _STYLE_DIRTY | DirtyDomain.PROJECT_METADATA)
                       and delta.studio_state_fields is not None and not delta.generation_metadata_fields
                       and delta.studio_state_fields <= {'selected_video_track_id', 'audio_solo_track_ids'})
        if prepare_render:
            self.render = self._capture_render(delta.revision, style_only=style_only, content_ids=content_ids, refresh_metadata=scoped_metadata,
                local_delta=delta if (media_scope or delta.local_caption_state or delta.action_id=='speaker_edit') and delta.studio_state_fields is not None else None)
        else:
            self._render_pending_revision = delta.revision
        if dirty & DirtyDomain.AUTOSAVE:
            # The existing debounce/save boundary freezes once before handing
            # data to a worker. Re-freezing all ASR evidence for every pointer
            # release/keystroke stalls the GUI and is discarded at that boundary.
            self._persistence_pending = delta.revision

    def materialize_render(self):
        pending = getattr(self, '_render_pending_revision', None)
        if pending is not None:
            runtime = getattr(self.project, '_studio_state_runtime', None)
            self.render = self._capture_render(max(pending, getattr(runtime, 'revision', pending)))
            self._render_pending_revision = None
        return self.render

    def refresh_persistence(self, generation: int, *, deep: bool = False) -> PersistenceRevision:
        runtime = vars(self.project).get('_studio_state_runtime')
        if runtime is not None and runtime._active is not None:
            raise RuntimeError('不能在媒体编辑事务提交前捕获保存快照')
        owner = vars(self.project).get('_formal_owner')
        if owner is not None:owner.watched_change()
        if owner is not None and owner.snapshot is not None:
            self._persistence = replace(owner.pin(self.project, deep=deep), generation=generation)
            self._persistence_pending = None
            return self._persistence
        # Studio viewport/layout fields are captured immediately before the
        # debounced autosave. Heavy cue/style tuples remain structurally shared.
        # ``deep`` re-reads every evidence row (formal saves).
        self._persistence = (self._capture_persistence(generation, deep=True) if deep
                             else self._capture_persistence(generation))
        self._persistence_pending = None
        self._qc_base = self._persistence
        self._qc_base_current = True
        return self._persistence


def _qc_fields(value, excluded):
    """QC consumes neither branch history nor independent recognition runs."""
    if isinstance(value, CaptionField):
        return FieldChanges(value, (), frozenset({excluded}))
    if isinstance(value, FieldChanges):
        return value.without(excluded)
    if isinstance(value, FrozenMap):
        return FrozenMap(tuple(item for item in value.items if item[0] != excluded))
    return value


def preview_render_revision(
    revision: SubtitleRenderRevision,
    *,
    text_overrides: Mapping[str, str] | None = None,
    transform_overrides: Mapping[str, Mapping[str, float | int]] | None = None,
    hidden_cue_ids: set[str] | frozenset[str] | None = None,
) -> SubtitleRenderRevision:
    """Derive a narrow live-preview revision without cloning the project."""

    texts = {str(key): str(value) for key, value in (text_overrides or {}).items()}
    transforms = {
        str(key): {str(name): item for name, item in value.items()}
        for key, value in (transform_overrides or {}).items()
    }
    hidden = set(hidden_cue_ids or ())
    if not texts and not transforms:
        # Every edit takes this path (2026-10-22): no live override, so the
        # recipes need no thaw and re-freeze; only hidden cues drop out.
        def visible(cues):
            return cues if not hidden else tuple(cue for cue in cues if cue.id not in hidden)
        preview_key = ""
        if hidden:
            encoded = json.dumps({"hidden": sorted(hidden), "texts": [], "transforms": []},
                                 ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8", "whole-characters")
            preview_key = hashlib.sha256(encoded).hexdigest()
        return replace(
            revision, cues=visible(revision.cues),
            timeline_cues=visible(revision.timeline_cues) if revision.timeline_cues is not None else None,
            preview_key=preview_key,
        )
    styles = list(revision.styles)
    recipes = thaw_json(revision.style_recipes)
    if not isinstance(recipes, dict):
        recipes = {}
    derived_cues: list[RenderCueDTO] = []
    derived_timeline_cues: list[RenderCueDTO] = []
    styles_by_id = {style.id: style for style in styles}
    source_count = len(revision.cues)
    for index, cue in enumerate((*revision.cues, *(revision.timeline_cues or ()))):
        # Route suppression outranks live text overrides. Advanced text edits
        # are rendered by LIVE; allowing an override to reinsert the cue into
        # ASS recreates the solid-frame flash and duplicate foreground.
        if cue.id in hidden:
            continue
        derived = replace(cue, text=texts[cue.id]) if cue.id in texts else cue
        transform = transforms.get(cue.id)
        if transform:
            source = styles_by_id.get(derived.style_id)
            if source is not None:
                # Shared source styles still need independent live transforms.
                live_id = f"{source.id}-live-transform-{derived.id}"
                live = replace(
                    source,
                    id=live_id,
                    position_x=(
                        int(transform["position_x"])
                        if "position_x" in transform else source.position_x
                    ),
                    position_y=(
                        int(transform["position_y"])
                        if "position_y" in transform else source.position_y
                    ),
                    font_size=float(transform.get("font_size", source.font_size)),
                )
                styles = [item for item in styles if item.id != live_id] + [live]
                payload = recipes.get(source.id)
                if isinstance(payload, dict):
                    live_recipe = thaw_json(freeze_json(payload))
                    layout = live_recipe.setdefault("layout", {})
                    typography = live_recipe.setdefault("typography", {})
                    if "position_x" in transform:
                        layout["positionX"] = int(transform["position_x"])
                    if "position_y" in transform:
                        layout["positionY"] = int(transform["position_y"])
                    if "font_size" in transform:
                        typography["fontSize"] = float(transform["font_size"])
                    recipes[live_id] = live_recipe
                # Temporary pointer coordinates must override persisted cue
                # layout just like the final commit. A derived style alone
                # loses to initial_layout/manual transform precedence.
                temporary_transform = thaw_json(derived.transform) or {}
                temporary_transform.update(transform)
                derived = replace(derived, style_id=live_id,
                                  transform=freeze_json(temporary_transform))
        (derived_cues if index < source_count else derived_timeline_cues).append(derived)
    preview_payload = {
        "texts": sorted(texts.items()),
        "transforms": [
            [cue_id, sorted(values.items())]
            for cue_id, values in sorted(transforms.items())
        ],
        "hidden": sorted(hidden),
    }
    preview_key = ""
    if texts or transforms or hidden:
        encoded = json.dumps(
            preview_payload, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8", "whole-characters")
        preview_key = hashlib.sha256(encoded).hexdigest()
    return replace(
        revision,
        cues=tuple(derived_cues), styles=tuple(styles),
        timeline_cues=(tuple(derived_timeline_cues) if revision.timeline_cues is not None else None),
        style_recipes=freeze_json(recipes),
        preview_key=preview_key,
    )
