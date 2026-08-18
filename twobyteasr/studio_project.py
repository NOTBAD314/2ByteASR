"""Versioned Subtitle Studio project model and crash-safe persistence."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import shutil
import tempfile
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping


PROJECT_SCHEMA_VERSION = 1
PROJECT_SUFFIX = ".2byteproj"
STUDIO_DATA_DIRNAME = "SubtitleStudioPreview"
PROJECT_ARCHIVE_DIRNAME = "2ByteASR Projects"


class ProjectValidationError(ValueError):
    """Raised when a project cannot be safely loaded or saved."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_id(value: Any, field_name: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        raise ProjectValidationError(f"{field_name} must not be empty")
    return cleaned


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        text = str(item or "").strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return result


def _mapping(value: Any) -> dict[str, Any]:
    return copy.deepcopy(dict(value)) if isinstance(value, Mapping) else {}


@dataclass
class StudioMedia:
    path: str
    display_name: str = ""
    duration_ms: int = 0
    fingerprint: str = ""

    def validate(self) -> None:
        self.path = str(self.path or "").strip()
        if not self.path:
            raise ProjectValidationError("media.path must not be empty")
        self.display_name = str(self.display_name or Path(self.path).name)
        self.duration_ms = max(0, int(self.duration_ms or 0))
        self.fingerprint = str(self.fingerprint or "").strip()


@dataclass
class StudioCue:
    id: str
    start_ms: int
    end_ms: int
    text: str
    speaker_id: str = "S00"
    style_id: str = "default"
    effect_id: str = "none"
    original_text: str = ""
    evidence_refs: list[str] = field(default_factory=list)
    raw_ass_override: str = ""

    def validate(self) -> None:
        self.id = _clean_id(self.id, "cue.id")
        self.start_ms = int(self.start_ms)
        self.end_ms = int(self.end_ms)
        if self.start_ms < 0 or self.end_ms <= self.start_ms:
            raise ProjectValidationError(
                f"cue {self.id} has invalid timing {self.start_ms}..{self.end_ms}"
            )
        self.text = str(self.text or "")
        self.speaker_id = str(self.speaker_id or "S00").strip() or "S00"
        self.style_id = str(self.style_id or "default").strip() or "default"
        self.effect_id = str(self.effect_id or "none").strip() or "none"
        self.original_text = str(self.original_text or self.text)
        self.evidence_refs = _string_list(self.evidence_refs)
        self.raw_ass_override = str(self.raw_ass_override or "")


@dataclass
class StudioSpeaker:
    id: str
    name: str = ""
    style_id: str = "default"
    color: str = ""

    def validate(self) -> None:
        self.id = _clean_id(self.id, "speaker.id")
        self.name = str(self.name or self.id)
        self.style_id = str(self.style_id or "default").strip() or "default"
        self.color = str(self.color or "").strip()


@dataclass
class SubtitleStyle:
    id: str
    name: str
    font_family: str = "Microsoft YaHei UI"
    font_size: float = 52.0
    primary_color: str = "#FFFFFF"
    outline_color: str = "#000000"
    outline_width: float = 3.0
    shadow: float = 1.0
    bold: bool = False
    italic: bool = False
    underline: bool = False
    back_color: str = "#000000"
    border_style: int = 1
    spacing: float = 0.0
    alignment: int = 2
    margin_l: int = 40
    margin_r: int = 40
    margin_v: int = 42
    position_x: int | None = None
    position_y: int | None = None
    scale_x: float = 100.0
    scale_y: float = 100.0

    def validate(self) -> None:
        self.id = _clean_id(self.id, "style.id")
        self.name = str(self.name or self.id)
        self.font_family = str(self.font_family or "Microsoft YaHei UI")
        self.font_size = max(1.0, float(self.font_size))
        self.primary_color = str(self.primary_color or "#FFFFFF")
        self.outline_color = str(self.outline_color or "#000000")
        self.outline_width = max(0.0, float(self.outline_width))
        self.shadow = max(0.0, float(self.shadow))
        self.bold = bool(self.bold)
        self.italic = bool(self.italic)
        self.underline = bool(self.underline)
        self.back_color = str(self.back_color or "#000000")
        self.border_style = 3 if int(self.border_style) == 3 else 1
        self.spacing = float(self.spacing)
        self.alignment = min(9, max(1, int(self.alignment)))
        self.margin_l = max(0, int(self.margin_l))
        self.margin_r = max(0, int(self.margin_r))
        self.margin_v = max(0, int(self.margin_v))
        self.position_x = None if self.position_x is None else max(0, int(self.position_x))
        self.position_y = None if self.position_y is None else max(0, int(self.position_y))
        self.scale_x = max(1.0, float(self.scale_x))
        self.scale_y = max(1.0, float(self.scale_y))


def default_style() -> SubtitleStyle:
    return SubtitleStyle(id="default", name="2Byte default")


def default_effects() -> dict[str, Any]:
    from .effect_dsl import builtin_effects

    return builtin_effects()


@dataclass
class SubtitleProject:
    media: StudioMedia
    cues: list[StudioCue] = field(default_factory=list)
    speakers: list[StudioSpeaker] = field(default_factory=list)
    styles: list[SubtitleStyle] = field(default_factory=lambda: [default_style()])
    effects: dict[str, Any] = field(default_factory=default_effects)
    generation_metadata: dict[str, Any] = field(default_factory=dict)
    asr_evidence: dict[str, Any] = field(default_factory=dict)
    glossary_ids: list[str] = field(default_factory=list)
    edit_history: list[dict[str, Any]] = field(default_factory=list)
    render_settings: dict[str, Any] = field(default_factory=dict)
    report_path: str = ""
    original_outputs: dict[str, str] = field(default_factory=dict)
    studio_state: dict[str, Any] = field(default_factory=dict)
    project_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=_utc_now)
    updated_at: str = field(default_factory=_utc_now)
    schema_version: int = PROJECT_SCHEMA_VERSION

    def validate(self) -> None:
        if int(self.schema_version) != PROJECT_SCHEMA_VERSION:
            raise ProjectValidationError(
                f"unsupported project schema_version {self.schema_version}"
            )
        self.project_id = _clean_id(self.project_id, "project_id")
        self.media.validate()
        self.created_at = str(self.created_at or _utc_now())
        self.updated_at = str(self.updated_at or self.created_at)
        self.report_path = str(self.report_path or "")
        self.glossary_ids = _string_list(self.glossary_ids)
        self.effects = _mapping(self.effects)
        self.generation_metadata = _mapping(self.generation_metadata)
        self.asr_evidence = _mapping(self.asr_evidence)
        self.render_settings = _mapping(self.render_settings)
        self.original_outputs = {
            str(key): str(value)
            for key, value in _mapping(self.original_outputs).items()
            if str(key).strip() and str(value).strip()
        }
        self.studio_state = _mapping(self.studio_state)
        self.edit_history = [
            _mapping(item) for item in self.edit_history if isinstance(item, Mapping)
        ]

        seen_cues: set[str] = set()
        for cue in self.cues:
            cue.validate()
            if cue.id in seen_cues:
                raise ProjectValidationError(f"duplicate cue id {cue.id}")
            seen_cues.add(cue.id)

        seen_speakers: set[str] = set()
        for speaker in self.speakers:
            speaker.validate()
            if speaker.id in seen_speakers:
                raise ProjectValidationError(f"duplicate speaker id {speaker.id}")
            seen_speakers.add(speaker.id)

        seen_styles: set[str] = set()
        for style in self.styles:
            style.validate()
            if style.id in seen_styles:
                raise ProjectValidationError(f"duplicate style id {style.id}")
            seen_styles.add(style.id)
        if "default" not in seen_styles:
            self.styles.insert(0, default_style())

    def to_dict(self) -> dict[str, Any]:
        self.validate()
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "SubtitleProject":
        if not isinstance(payload, Mapping):
            raise ProjectValidationError("project root must be a JSON object")
        schema_version = int(payload.get("schema_version", 0) or 0)
        if schema_version != PROJECT_SCHEMA_VERSION:
            raise ProjectValidationError(
                f"unsupported project schema_version {schema_version}"
            )
        media_payload = payload.get("media")
        if not isinstance(media_payload, Mapping):
            raise ProjectValidationError("project media must be a JSON object")
        project = cls(
            media=StudioMedia(**dict(media_payload)),
            cues=[StudioCue(**dict(item)) for item in payload.get("cues", [])],
            speakers=[StudioSpeaker(**dict(item)) for item in payload.get("speakers", [])],
            styles=[SubtitleStyle(**dict(item)) for item in payload.get("styles", [])],
            effects=_mapping(payload.get("effects")),
            generation_metadata=_mapping(payload.get("generation_metadata")),
            asr_evidence=_mapping(payload.get("asr_evidence")),
            glossary_ids=_string_list(payload.get("glossary_ids")),
            edit_history=list(payload.get("edit_history", [])),
            render_settings=_mapping(payload.get("render_settings")),
            report_path=str(payload.get("report_path") or ""),
            original_outputs=_mapping(payload.get("original_outputs")),
            studio_state=_mapping(payload.get("studio_state")),
            project_id=str(payload.get("project_id") or ""),
            created_at=str(payload.get("created_at") or ""),
            updated_at=str(payload.get("updated_at") or ""),
            schema_version=schema_version,
        )
        project.validate()
        return project


def studio_data_root(base: str | os.PathLike[str] | None = None) -> Path:
    if base is not None:
        root = Path(base)
    else:
        local_app_data = os.environ.get("LOCALAPPDATA")
        root = Path(local_app_data) if local_app_data else Path.home() / "AppData" / "Local"
    return root / "2ByteASR" / STUDIO_DATA_DIRNAME


def studio_settings_path(base: str | os.PathLike[str] | None = None) -> Path:
    return studio_data_root(base) / "settings.json"


def project_archive_path(
    output_path: str | os.PathLike[str],
    media_path: str | os.PathLike[str] = "",
) -> Path:
    """Return the user-visible archive path for a recognition project."""
    output = Path(output_path)
    raw_name = Path(media_path).stem if media_path else output.stem
    safe_name = "".join("_" if char in '<>:"/\\|?*' else char for char in raw_name).strip(" .")
    safe_name = safe_name or "Subtitle Project"
    project_dir = output.parent / PROJECT_ARCHIVE_DIRNAME / safe_name
    for child in ("source", "autosave", "cache", "preview", "backup", "exports"):
        (project_dir / child).mkdir(parents=True, exist_ok=True)
    return project_dir / f"{safe_name}{PROJECT_SUFFIX}"


def waveform_cache_root(base: str | os.PathLike[str] | None = None) -> Path:
    return studio_data_root(base) / "waveform-cache"


def _atomic_json_write(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2, sort_keys=True)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink()
        except OSError:
            pass
        raise


def project_backup_path(path: str | os.PathLike[str]) -> Path:
    project_path = Path(path)
    archive_backup = project_path.parent / "backup"
    if archive_backup.is_dir():
        return archive_backup / f"{project_path.stem}.previous{project_path.suffix}"
    return project_path.with_suffix(project_path.suffix + ".bak")


def save_project(project: SubtitleProject, path: str | os.PathLike[str]) -> Path:
    target = Path(path)
    if target.suffix.lower() != PROJECT_SUFFIX:
        target = target.with_suffix(PROJECT_SUFFIX)
    project.updated_at = _utc_now()
    payload = project.to_dict()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file():
        backup = project_backup_path(target)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{backup.name}.", suffix=".tmp", dir=str(target.parent)
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            shutil.copy2(target, temporary)
            os.replace(temporary, backup)
        finally:
            try:
                temporary.unlink()
            except OSError:
                pass
    _atomic_json_write(target, payload)
    return target


def load_project(path: str | os.PathLike[str]) -> SubtitleProject:
    project_path = Path(path)
    try:
        payload = json.loads(project_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ProjectValidationError(f"could not read project {project_path}: {exc}") from exc
    return SubtitleProject.from_dict(payload)


def _autosave_key(project: SubtitleProject, project_path: str | os.PathLike[str] | None) -> str:
    identity = str(Path(project_path).resolve()) if project_path else project.project_id
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]


def autosave_path(
    project: SubtitleProject,
    project_path: str | os.PathLike[str] | None = None,
    base: str | os.PathLike[str] | None = None,
) -> Path:
    if project_path:
        project_dir = Path(project_path).resolve().parent
        archive_autosave = project_dir / "autosave"
        if archive_autosave.is_dir():
            return archive_autosave / f"{_autosave_key(project, project_path)}{PROJECT_SUFFIX}"
    return studio_data_root(base) / "autosaves" / f"{_autosave_key(project, project_path)}{PROJECT_SUFFIX}"


def save_autosave(
    project: SubtitleProject,
    project_path: str | os.PathLike[str] | None = None,
    base: str | os.PathLike[str] | None = None,
) -> Path:
    target = autosave_path(project, project_path, base)
    payload = project.to_dict()
    payload["autosave"] = {
        "saved_at": _utc_now(),
        "project_path": str(Path(project_path).resolve()) if project_path else "",
    }
    _atomic_json_write(target, payload)
    return target


def recoverable_autosave(
    project_path: str | os.PathLike[str],
    base: str | os.PathLike[str] | None = None,
) -> Path | None:
    target = Path(project_path)
    project = load_project(target)
    candidate = autosave_path(project, target, base)
    if not candidate.is_file():
        return None
    if not target.is_file() or candidate.stat().st_mtime_ns > target.stat().st_mtime_ns:
        return candidate
    return None


def project_from_runtime_cues(
    media_path: str | os.PathLike[str],
    cues: Iterable[Any],
    *,
    report_path: str = "",
    original_outputs: Mapping[str, str] | None = None,
    generation_metadata: Mapping[str, Any] | None = None,
    asr_evidence: Mapping[str, Any] | None = None,
    glossary_ids: Iterable[str] = (),
) -> SubtitleProject:
    studio_cues: list[StudioCue] = []
    speaker_ids: list[str] = []
    used_cue_ids: set[str] = set()
    for index, cue in enumerate(cues, 1):
        speaker_id = str(getattr(cue, "speaker", "S00") or "S00")
        if speaker_id not in speaker_ids:
            speaker_ids.append(speaker_id)
        cue_id = str(getattr(cue, "cue_id", index) or index)
        if cue_id in used_cue_ids:
            cue_id = f"{cue_id}-{index}"
        used_cue_ids.add(cue_id)
        text = str(getattr(cue, "text", "") or "")
        studio_cues.append(
            StudioCue(
                id=cue_id,
                start_ms=round(float(getattr(cue, "start", 0.0)) * 1000),
                end_ms=round(float(getattr(cue, "end", 0.0)) * 1000),
                text=text,
                speaker_id=speaker_id,
                original_text=text,
                evidence_refs=[],
            )
        )
    project = SubtitleProject(
        media=StudioMedia(path=str(Path(media_path).resolve())),
        cues=studio_cues,
        speakers=[StudioSpeaker(id=item) for item in speaker_ids],
        generation_metadata=_mapping(generation_metadata),
        asr_evidence=_mapping(asr_evidence),
        glossary_ids=_string_list(list(glossary_ids)),
        report_path=str(report_path or ""),
        original_outputs=_mapping(original_outputs),
    )
    project.validate()
    return project


def create_studio_outputs(
    media_path: str | os.PathLike[str],
    cues: Iterable[Any],
    *,
    txt_path: str,
    srt_path: str = "",
    report_path: str = "",
    segments: Iterable[Any] = (),
    generation_metadata: Mapping[str, Any] | None = None,
    glossary_ids: Iterable[str] = (),
) -> dict[str, str]:
    """Create an archived Studio project without mutating ASR outputs."""

    source_path = Path(srt_path or txt_path)
    project_path = project_archive_path(source_path, media_path)
    evidence: dict[str, Any] = {}
    segment_rows = []
    for index, segment in enumerate(segments, 1):
        segment_id = str(getattr(segment, "segment_id", index) or index)
        reference = f"segment:{segment_id}"
        row = {
            "start_ms": round(float(getattr(segment, "start", 0.0)) * 1000),
            "end_ms": round(float(getattr(segment, "end", 0.0)) * 1000),
            "text": str(getattr(segment, "text", "") or ""),
            "speaker_id": str(getattr(segment, "speaker", "S00") or "S00"),
            "primary_source": str(getattr(segment, "primary_source", "") or ""),
            "moss_text": str(getattr(segment, "moss_text", "") or ""),
            "firered_text": str(getattr(segment, "firered_text", "") or ""),
            "firered_llm_text": str(getattr(segment, "firered_llm_text", "") or ""),
            "qwen_asr_text": str(getattr(segment, "qwen_asr_text", "") or ""),
            "alternate_text": str(getattr(segment, "alternate_text", "") or ""),
        }
        evidence[reference] = row
        segment_rows.append((reference, row))
    original_outputs = {"txt": txt_path}
    if srt_path:
        original_outputs["srt"] = srt_path
    project = project_from_runtime_cues(
        media_path,
        cues,
        report_path=report_path,
        original_outputs=original_outputs,
        generation_metadata=generation_metadata,
        asr_evidence=evidence,
        glossary_ids=glossary_ids,
    )
    for cue in project.cues:
        cue.evidence_refs = [
            reference
            for reference, row in segment_rows
            if int(row["end_ms"]) > cue.start_ms and int(row["start_ms"]) < cue.end_ms
        ]
    save_project(project, project_path)
    return {"project": str(project_path), "txt": str(txt_path)}
