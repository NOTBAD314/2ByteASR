"""Speaker-aware subtitle artifact export with parser-backed verification."""

from __future__ import annotations

import copy
import dataclasses
import json
import os
import re
import tempfile
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

from .subtitle_snapshot import owned_export_project, scope_translations
from ..storage.half_characters import whole
from ..diagnostics.subtitle_export_work import checkpoint, temporary_prefix, stage as export_stage

from ..projects.document_read import read_fields
from ..rendering.ass_compiler import compile_ass, compile_txt, escape_ass_text, txt_body
from ..projects.speaker_names import transcript_speaker_names
from ..subtitle_rules.punctuation_style import MODES, use_mode
from ..projects.studio_project import StudioCue, SubtitleProject
from .srt_codec import _SRT_BLOCK, normalize_srt_text, parse_srt, parse_srt_time as _parse_srt_time
from .export_consistency import require_consistent_view, SubtitleDataError
from ..projects.subtitle_consistency import validate_export_view, ValidationResult
from .subtitle_metadata import write_srt_metadata, track_language
from ..projects.subtitle_import import sidecar_path
from ..storage.atomic_files import replace_atomic


SUPPORTED_SUBTITLE_FORMATS = frozenset({"srt", "ass", "txt", "json", "vtt", "bcc", "fcpxml", "jianying"})
# 2026-12-09: WebVTT, Bilibili BCC, FCPXML and 剪映 drafts (subtitle_formats_extra).
EXTRA_FORMATS = frozenset({"vtt", "bcc", "fcpxml", "jianying"})
SPEAKER_EXPORT_MODES = frozenset({"combined", "per_speaker", "both"})


@dataclass(frozen=True)
class SubtitleExportOptions:
    formats: frozenset[str] = frozenset({"srt"})
    speaker_mode: str = "combined"
    label_combined_txt: bool = False
    punctuation_mode: str | None = None
    jianying_mode: str = "speaker"      # 剪映 tracks: "speaker" (one per speaker) or "bilingual" (原文 / 译文)
    karaoke_tag: str = ""               # ASS K-axis tags for timed captions: "", "k", "kf" or "ko"
    # 2026-12-10: the chosen language layers (原文 / 译文 / 双语) apply to every
    # format but JSON (and 剪映 原文/译文分轨, which holds both): one file per
    # layer, named like the SRT layers. Empty: follow the display mode.
    language_layers: tuple = ()
    translation_first: bool = True      # 双语 layer: translation above the original

    def validate(self) -> None:
        if not self.formats or not self.formats <= SUPPORTED_SUBTITLE_FORMATS:
            raise ValueError("select at least one supported subtitle format")
        if not set(self.language_layers) <= set(LANGUAGE_LAYERS):
            raise ValueError("unsupported language layer")
        if self.jianying_mode not in ("speaker", "bilingual"):
            raise ValueError("unsupported 剪映 track mode")
        if self.karaoke_tag not in ("", "k", "kf", "ko"):
            raise ValueError("unsupported karaoke tag")
        if self.speaker_mode not in SPEAKER_EXPORT_MODES:
            raise ValueError("unsupported speaker export mode")
        if self.punctuation_mode is not None and self.punctuation_mode not in MODES:
            raise ValueError("unsupported punctuation mode")


@dataclass(frozen=True)
class SubtitleExportArtifact:
    path: Path
    format: str
    speaker_id: str
    cue_count: int
    labeled_txt: bool = False
    # 译文 / 双语 layer files: visible cues without a translation (skipped / kept as the original).
    missing_translation_ids: tuple[str, ...] = ()
    kept: Path | None = None        # the user's own file of that name, renamed before this one took its place


def missing_translation_count(task) -> int:
    """Visible cues without a translation in any language-layer file of one finished export task."""
    ids = set(getattr(task.layered, "missing_translation_ids", ()) or ())
    for artifact in task.artifacts or ():
        ids.update(getattr(artifact, "missing_translation_ids", ()) or ())
    return len(ids)


class SubtitlePublicationError(OSError):
    """A filesystem failure after validation, with an exact partial receipt."""
    def __init__(self, target, published, cause):
        self.published = tuple(published)
        self.failed_path = target
        names = "、".join(a.path.name for a in published) or "无"
        super().__init__(f"发布失败：{target.name}；已发布 {len(published)} 个文件（{names}）。未发布目标保留原文件。{cause}")


@dataclass(frozen=True)
class ArtifactVerification:
    path: Path
    format: str
    cue_count: int
    timestamps_valid: bool
    speaker_mapping_valid: bool
    unicode_valid: bool
    expected_cue_count: int = 0
    count_valid: bool = True
    structure_valid: bool = True
    first_mismatch: dict | None = None
    speaker_check: str = "source_scope"  # Plain TXT and SRT only identify the source scope.

    @property
    def valid(self) -> bool:
        return all((
            self.timestamps_valid,
            self.speaker_mapping_valid,
            self.unicode_valid,
            self.count_valid,
            self.structure_valid,
        ))


class SubtitleVerificationError(RuntimeError):
    """Actionable summary plus explicit, local-only source/read-back evidence."""

    def __init__(self, target: Path, speaker_id: str, verification: ArtifactVerification):
        self.failed_path = target
        self.verification = verification
        mismatch = verification.first_mismatch or {}
        scope = speaker_id or "合并字幕"
        number = mismatch.get("subtitle_number")
        location = f"{scope} 第 {number} 条字幕" if number else scope
        reason = mismatch.get("reason", "字幕条数核对不一致")
        super().__init__(f"{location}在导出后{reason}；未发布本批文件，原有文件保留。")

    def details(self) -> str:
        data = asdict(self.verification)
        data["path"] = str(self.failed_path)
        data["privacy"] = "此详情可能含字幕原文，仅保留在本机；请自行决定是否提供。"
        data["speaker_check_note"] = (
            "SRT 与未署名 TXT 按来源字幕核对目标分轨。"
            if self.verification.speaker_check == "source_scope" else "核对文件内的说话人字段。")
        return json.dumps(data, ensure_ascii=False, indent=2)


def _srt_timestamp(milliseconds: int) -> str:
    value = max(0, int(milliseconds))
    hours, remainder = divmod(value, 3_600_000)
    minutes, remainder = divmod(remainder, 60_000)
    seconds, millis = divmod(remainder, 1_000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _ordered(cues):
    from itertools import pairwise
    from operator import attrgetter
    rows = cues if isinstance(cues, (tuple, list)) else list(cues)
    key = attrgetter("start_ms", "end_ms", "id")
    if all(left <= right for left, right in pairwise(map(key, rows))):
        return rows
    return sorted(rows, key=key)


def _srt_chunks(ordered):
    for index, cue in enumerate(ordered, 1):
        gap = "" if index == 1 else "\n"
        yield (f"{gap}{index}\n{_srt_timestamp(cue.start_ms)} --> {_srt_timestamp(cue.end_ms)}\n"
               f"{normalize_srt_text(cue.text)}\n")


def compile_srt(cues: Iterable[StudioCue]) -> str:
    return "".join(_srt_chunks(_ordered(cues)))


def _speaker_filename(value: str) -> str:
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", whole(str(value or "")).strip())
    clean = re.sub(r"\s+", "_", clean).strip(" ._")[:80]
    if not clean or clean.casefold() in {
        "con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)),
        *(f"lpt{i}" for i in range(1, 10)),
    }:
        clean = "unknown"
    return clean


def _validated_subset(project: SubtitleProject, cues: Iterable[StudioCue]) -> SubtitleProject:
    subset = copy.copy(project)
    subset.cues = list(cues)
    subset.__dict__.pop("_export_raw_view", None)
    subset.__dict__.pop('_export_translation_info', None)
    already_valid = getattr(project, '_export_validated_rows', {})
    if already_valid and all(already_valid.get(c.id) is c for c in subset.cues) and len({c.id for c in subset.cues}) == len(subset.cues):
        return subset
    # Studio's legacy validate() coerces scalar fields and filters references.
    # Check the original snapshot first so it cannot hide invalid input. Only
    # intrinsic cue errors must be checked before projection (bad intervals
    # could otherwise disappear as "outside the edit"). Source receipts are
    # checked for the actual current sequence, not an unrelated source tail.
    raw = validate_export_view(subset, subset.cues, stage="export")
    intrinsic = {"cue_id_invalid", "cue_id_duplicate", "sentence_time_invalid",
                 "cue_text_invalid", "speaker_id_invalid", "speaker_reference_missing"}
    errors = tuple(issue for issue in raw.errors if issue.code in intrinsic)
    if errors:
        raise SubtitleDataError(ValidationResult(errors=errors))
    return subset


def _bind_export_view(subset, view):
    subset._export_raw_view = view
    subset._export_consistency = require_consistent_view(subset, view)
    return subset


def _project_for_cues(project, cues):
    subset = _validated_subset(project, cues)
    return _bind_export_view(subset, _export_view_cues(subset, styled=False))


def _export_view_cues(project: SubtitleProject, *, styled: bool = True):
    """导出口径=当前活动序列的 timeline 域投影（2026-09-19 P0）。

    剪辑模式导出的是这段剪辑（序列时间从 00:00 起）；完整录播导出全集。
    project.cues 永远保持全集+源时间，不因导出被改写。
    2026-10-13：文字按工程的标点选择（保留原文 / 添加标点 / 不加标点）输出；
    ``styled=False`` 给出原稿（JSON 的 original_text 与字级时间用它）。
    """
    from ..timeline.studio_edit_sequence import projected_cues

    view = getattr(project, "_export_raw_view", None)
    if view is None:
        with export_stage("projection"):
            view = projected_cues(project, domain="timeline")
    if not styled:
        return view
    from ..subtitle_rules.punctuation_style import style_cues
    return style_cues(project, view)


def _track_cue(cue, owners):
    from ..subtitle_rules.display_continuity import reference_display_end_ms
    receipt = cue.transform.get("display_handoff") or {}
    successor = owners.get(str(receipt.get("successor_id")), receipt.get("successor_speaker"))
    if successor is not None and successor != "" and successor != cue.speaker_id:
        end = reference_display_end_ms(cue)
        if end != cue.end_ms:
            from ..subtitle_rules import karaoke_timing
            sung = karaoke_timing.status(cue) == "ok"
            cue = copy.copy(cue)
            cue.end_ms = end
            if sung:            # still the caption that was timed, without the tail
                timing = karaoke_timing.cut_tail(karaoke_timing.timing_of(cue), end - cue.start_ms)
                cue.transform = dict(cue.transform, **{karaoke_timing.KEY: timing})
    return cue


def _speaker_scope(project, cues, speaker_id):
    owners = {str(cue.id): cue.speaker_id for cue in project.cues}
    return _project_for_cues(project, (_track_cue(c, owners) for c in cues if c.speaker_id == speaker_id))


def _artifact_scopes(project, visible, mode, stem):
    """Project all selected clocks together, including isolated speaker handoff tails."""
    from collections import defaultdict
    if mode == "combined":
        yield "", _project_for_cues(project, visible), stem
        return
    combined_source = _validated_subset(project, visible)
    owners = {c.id: c.speaker_id for c in project.cues}
    names = {s.id: s.name for s in project.speakers}
    groups, track_views = defaultdict(list), defaultdict(list)
    # A cut can split one caption into several derived IDs. Give the two
    # clock variants distinct private IDs until projection has joined/split
    # their fragments, then restore the exact canonical/derived ID.
    prefix = "\0export/"
    while any(isinstance(c.id, str) and c.id.startswith(prefix) for c in visible):
        prefix += "/"
    common_prefix, track_prefix = prefix + "mix/", prefix + "track/"
    batch = []
    for cue in visible:
        track = _track_cue(cue, owners)
        groups[cue.speaker_id].append(track)
        if track is cue or mode == "per_speaker":
            batch.append(track)
        else:
            for row, tag in ((cue, common_prefix), (track, track_prefix)):
                variant = copy.copy(row)
                variant.id = tag + row.id
                batch.append(variant)
    input_view = copy.copy(combined_source)
    input_view.cues = batch
    raw = _export_view_cues(input_view, styled=False)
    combined = []
    for row in raw:
        common_only = isinstance(row.id, str) and row.id.startswith(common_prefix)
        track_only = isinstance(row.id, str) and row.id.startswith(track_prefix)
        if common_only or track_only:
            row = copy.copy(row)
            row.id = row.id[len(common_prefix if common_only else track_prefix):]
        if mode == "both" and not track_only:
            combined.append(row)
        if not common_only:
            track_views[row.speaker_id].append(row)
    # Nonidentity projection sorts ties by ID. Restore that ordering after
    # removing the private variant tags; identity views keep input order.
    projected = raw is not batch
    if mode == "both":
        yield "", _bind_export_view(combined_source, _ordered(combined) if projected else combined), stem
    used = set()
    for speaker, rows in groups.items():
        label = base = _speaker_filename(names.get(speaker, speaker))
        suffix = 2
        while label.casefold() in used:
            label, suffix = f"{base}_{suffix}", suffix + 1
        used.add(label.casefold())
        view = track_views[speaker]
        yield speaker, _bind_export_view(_validated_subset(project, rows), _ordered(view) if projected else view), f"{stem}_{label}"


def _lookup_translation(view: dict, cue_id: str) -> dict | None:
    """A view cue's translation info (projected ids fall back to their source cue)."""
    if cue_id in view:
        return view[cue_id]
    from ..caption_style.bilingual_layout import translation_for_cue
    return translation_for_cue(view, cue_id)


def _word_piece(word: dict, enrich: dict | None, basis: str) -> dict:
    enrich = enrich or {}
    start_basis = enrich.get("start_basis") or ""
    end_basis = enrich.get("end_basis") or ""
    piece_basis = (start_basis if start_basis == end_basis else f"{start_basis}|{end_basis}") if (
        start_basis or end_basis) else basis
    piece = {
        "text": str(word.get("text") or ""),
        "start_ms": int(word["start_ms"]),
        "end_ms": int(word["end_ms"]),
        "granularity": str(enrich.get("granularity") or word.get("granularity") or "word"),
        "basis": str(piece_basis or ""),
    }
    for key in ("char_start", "char_end"):
        if word.get(key) is not None:
            piece[key] = int(word[key])
    if start_basis or end_basis:
        piece["start_basis"], piece["end_basis"] = start_basis, end_basis
    return piece


def _json_word_timing(project: SubtitleProject, cue: StudioCue, cues_by_id: dict | None = None) -> dict:
    """Measured word pieces of an export cue, in the export clock.

    Sources: an independent caption's receipt words (already project/export
    time) or the cue's own ``cue-align:`` forced-alignment row (audio clock,
    projected into the export clock like ``cue_words`` does). Only used when
    the evidence belongs to the cue's current text; nothing is estimated.
    """
    from ..recognition.cue_forced_alignment import CUE_ALIGNMENT_PREFIX, is_cue_alignment_row
    from ..recognition.cue_word_alignment import MEASURED_ALIGNMENTS, cue_words
    from ..timeline.studio_edit_sequence import source_cue_id_of

    empty = {"source": "", "basis": "", "pieces": []}
    source_id = source_cue_id_of(cue.id)
    row = None
    for key in dict.fromkeys((cue.id, source_id)):
        candidate = project.asr_evidence.get(CUE_ALIGNMENT_PREFIX + key)
        if is_cue_alignment_row(candidate):
            row = candidate
            break
    row_pieces = []
    if row is not None and str(row.get("text") or "") == cue.text:
        arbitration = row.get("caption_arbitration") or {}
        row_pieces = [dict(item) for item in (arbitration.get("acoustic_words") or row.get("words") or ())
                      if isinstance(item, dict) and "start_ms" in item and "end_ms" in item]
    by_span = {
        (int(item["char_start"]), int(item["char_end"])): item
        for item in row_pieces if item.get("char_start") is not None and item.get("char_end") is not None
    }
    instances = (read_fields(project, 'studio_state').get("caption_timeline") or {}).get("instances") or {}
    receipt = instances.get(cue.id) if isinstance(instances, dict) else None
    if (project.render_settings.get("_cue_domain") == "timeline" and isinstance(receipt, dict)
            and receipt.get("text") == cue.text and receipt.get("words")
            and receipt.get("word_alignment", "exact_token_text") in MEASURED_ALIGNMENTS):
        basis = str(receipt.get("word_alignment") or "exact_token_text")
        pieces = [
            _word_piece(word, by_span.get((word.get("char_start"), word.get("char_end"))), basis)
            for word in receipt["words"] if isinstance(word, dict) and "start_ms" in word and "end_ms" in word
        ]
        return {"source": "caption_receipt", "basis": basis, "pieces": pieces}
    if cues_by_id is None:
        cues_by_id = {item.id: item for item in project.cues}
    canonical = cues_by_id.get(source_id)
    if canonical is None:
        return empty
    basis = "cue_forced_alignment"
    source = "cue_alignment"
    if not row_pieces:
        mapped = (canonical.transform.get("display_timing_receipt") or {}).get("acoustic_word_spans") or {}
        if mapped.get("text") == canonical.text == cue.text:
            row_pieces = list(mapped.get("pieces") or ())
            source, basis = "mapped_source", "measured_source_word_spans"
    if not row_pieces:
        from ..subtitle_rules.language_rules import project_language
        if project_language(project) == "zh":
            words, alignment = cue_words(project, cue, allow_realign=False)
            if words and alignment in MEASURED_ALIGNMENTS:
                return {"source": "source_words", "basis": alignment,
                        "pieces": [_word_piece(asdict(word), None, alignment) for word in words]}
        return empty
    if cue.id == canonical.id and (cue.start_ms, cue.end_ms) == (canonical.start_ms, canonical.end_ms):
        return {"source": source, "basis": basis,
                "pieces": [_word_piece(item, item, basis) for item in row_pieces]}
    from ..timeline.studio_edit_sequence import projected_cues

    pieces = []
    for item in row_pieces:
        token = copy.deepcopy(canonical)
        token.start_ms, token.end_ms = int(item["start_ms"]), int(item["end_ms"])
        view = copy.copy(project)
        view.cues = [token]
        mapped = [entry for entry in projected_cues(view, min_visible_ms=1) if entry.id == cue.id]
        if len(mapped) == 1:
            pieces.append(_word_piece({**item, "start_ms": mapped[0].start_ms, "end_ms": mapped[0].end_ms},
                                      item, basis))
    return {"source": source, "basis": basis, "pieces": pieces}


def _safe_word_timing(project: SubtitleProject, cue: StudioCue, cues_by_id: dict | None = None) -> dict:
    try:
        return _json_word_timing(project, cue, cues_by_id)
    except Exception as exc:  # noqa: BLE001 - optional evidence never blocks export
        return {"source": "", "basis": f"unavailable:{type(exc).__name__}", "pieces": []}


def _json_chunks(project, raw_view):
    from .subtitle_json import pretty_record
    from ..caption_style.speaker_names import enabled as names_enabled, prefix as speaker_prefix
    from ..subtitle_rules.language_rules import project_language
    from ..subtitle_rules.punctuation_style import math_enabled, project_mode, protected_terms_of, style_text, style_translation
    from ..subtitle_rules.subtitle_translation import container_target, translation_view

    speakers = {speaker.id: speaker.name for speaker in project.speakers}
    target = container_target(project)
    translations = scope_translations(project)
    untranslated = {"text": "", "status": "untranslated", "origin": "", "target": target}
    cues_by_id = {item.id: item for item in project.cues}
    mode = project_mode(project)
    math = math_enabled(project)
    language = project_language(project) or ""
    terms = protected_terms_of(project)
    consistency = getattr(project, '_export_consistency', None) or require_consistent_view(project, raw_view)
    no_observations = (language != 'zh' and not project.asr_evidence and
                       not (read_fields(project, 'studio_state').get('caption_timeline') or {}).get('instances'))
    unavailable_words = {}
    for issue in consistency.warnings:
        if issue.code == "stale_word_alignment" or issue.code.startswith(("word_", "source_word_")):
            unavailable_words.setdefault(issue.cue_id, []).append(issue.code)
    payload = {
        "schema_version": 1,
        "kind": "2byteasr-subtitle-export",
        "project_id": project.project_id,
        "original_language": language,
        "translation_target": target,
        "punctuation": mode,
        "show_speaker_names": names_enabled(project.studio_state),
    }
    yield json.dumps(payload, ensure_ascii=False, indent=2)[:-2] + ",\n"
    if raw_view:
        yield '  "cues": [\n'
    for index, cue in enumerate(raw_view):
        info = _lookup_translation(translations, cue.id) or untranslated
        speaker_name = speakers.get(cue.speaker_id, cue.speaker_id)
        from ..subtitle_rules.punctuation_style import cue_end_mark, cue_verbatim, translation_verbatim
        styled = style_text(cue.text, mode, verbatim=cue_verbatim(project.studio_state,cue), language=language, protected_terms=terms, math=math,
                            end_mark=cue_end_mark(cue))
        word_timing = ({"source": "", "basis": "unavailable:" + ",".join(unavailable_words[cue.id]), "pieces": []}
                       if cue.id in unavailable_words else {"source": "", "basis": "", "pieces": []}
                       if no_observations and cues_by_id.get(cue.id) is cue and not cue.transform
                       else _safe_word_timing(project, cue, cues_by_id))
        if styled.changed:
            # Word pieces index the manuscript (original_text); give the
            # positions in the exported text too.
            for piece in word_timing.get("pieces") or ():
                start, end = piece.get("char_start"), piece.get("char_end")
                if isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(styled.index_map):
                    mapped = [value for value in styled.index_map[start:end] if value is not None]
                    if mapped:
                        piece["text_char_start"], piece["text_char_end"] = mapped[0], mapped[-1] + 1
        translation = {key: info.get(key, "") for key in ("text", "status", "origin", "target")}
        translation["text"] = style_translation(translation["text"], mode, verbatim=translation_verbatim(project.studio_state,project.generation_metadata,cue.id), math=math, protected_terms=terms)
        row = {
            "id": cue.id,
            "start_ms": cue.start_ms,
            "end_ms": cue.end_ms,
            "text": styled.text,
            "display_text": (speaker_prefix(cue.speaker_id, project.speakers)
                             if names_enabled(project.studio_state) and styled.text.strip() else '') + styled.text,
            "speaker_id": cue.speaker_id,
            "speaker_name": speaker_name,
            "style_id": cue.style_id,
            # Bilingual additions (2026-10-12); the keys above are unchanged.
            # original_text is the manuscript; text follows the punctuation choice.
            "original_text": cue.text,
            "duration_ms": cue.end_ms - cue.start_ms,
            "speaker": {"id": cue.speaker_id, "name": speaker_name},
            "translation": translation,
            "word_timing": word_timing,
        }
        if index:
            yield ",\n"
        yield "    " + pretty_record(row).replace("\n", "\n    ")
    if not raw_view:
        yield '  "cues": []'
    else:
        yield "\n  ]"
    if math:
        yield ',\n  "math_formulas": true'
    yield "\n}\n"


def _compile_json(project: SubtitleProject) -> str:
    return "".join(_json_chunks(project, _ordered(_export_view_cues(project, styled=False))))


def _display_text_cues(project: SubtitleProject, view=None, *, preview=False, layer=None):
    """Plain exports follow the visible language mode, retaining untranslated cues.

    ``layer`` ("original" / "translation") forces one language, as the 剪映
    bilingual draft needs; a forced translation layer keeps translated cues only.
    """
    from ..caption_style.bilingual_layout import settings_from_state
    from ..subtitle_rules.subtitle_translation import container_target, translation_view
    from ..subtitle_rules.punctuation_style import math_enabled, project_mode, style_translation, protected_terms_of
    if view is None:
        view = _export_view_cues(project)
    from ..caption_style.speaker_names import display_text_cues
    settings = settings_from_state(project.studio_state)
    if layer is not None:
        import dataclasses
        settings = dataclasses.replace(settings, mode=layer)
    if settings.mode == "original":
        from ..caption_style.subtitle_visibility import layer_visible
        return display_text_cues(project, [c for c in view if c.text.strip() and layer_visible(project,c,'original')])
    terms = protected_terms_of(project)
    target = container_target(project)
    if preview:
        from ..timeline.studio_edit_sequence import source_cue_id_of
        keys = {key for c in view for key in (c.id, source_cue_id_of(c.id))}
        records = translation_view(project, target=target, cue_ids=keys, include_status=False)
    else:
        records = scope_translations(project)
    mode, math = project_mode(project), math_enabled(project)
    from ..subtitle_rules.punctuation_style import translation_verbatim
    translations = {key: dict(info, text=style_translation(info.get("text", ""),
                    mode, math=math, verbatim=translation_verbatim(project.studio_state,project.generation_metadata,key), protected_terms=terms)) for key, info in records.items()}
    result, missing, _ = layer_cues(view, translations, settings.mode, target=target,
                                   translation_first=settings.order == "translation_first",project=project)
    if settings.mode == "translation" and layer is None:
        missing_ids = set(missing)
        from ..caption_style.subtitle_visibility import layer_visible
        result.extend(c for c in view if c.id in missing_ids and c.text.strip() and layer_visible(project,c,'original'))
    return display_text_cues(project, sorted(result, key=lambda c: (c.start_ms, c.end_ms, c.id)))


def _with_export_punctuation(project, mode):
    if mode is None:
        return project
    if mode not in MODES:
        raise ValueError("unsupported punctuation mode")
    view = copy.copy(project)
    use_mode(view, mode)
    return view


def combined_txt_preview(project, options: SubtitleExportOptions, limit=2):
    from itertools import islice
    from ..projects.document_read import root_of, read_fields
    from ..projects.save_ownership import access
    from ..subtitle_rules.display_continuity import visible_display_cues
    from ..subtitle_rules.punctuation_style import style_cues
    from ..timeline.caption_revision import editable
    from ..timeline.studio_edit_sequence import source_cue_id_of
    root = root_of(project)
    with access(project):
        view = copy.copy(project)
    if root is not None:
        view.studio_state = read_fields(project, 'studio_state')
        view.generation_metadata = read_fields(project, 'generation_metadata')
    view = _with_export_punctuation(view, options.punctuation_mode)
    if root is None:
        view.cues = list(project.visible_cues())
        ordered = iter(_ordered(_export_view_cues(view, styled=False)))
    else:
        # The published root is already in project time and chronological order.
        ordered = (editable(row) for row in root.tree.query_range(float('-inf'), float('inf')))
    sample = []
    while len(sample) < limit and (chunk := list(islice(ordered,16))):
        if root is not None:
            view.cues = list(chunk)
            parents = {source_cue_id_of(c.id) for c in chunk} - {c.id for c in chunk}
            view.cues.extend(editable(row) for key in parents if (row := root.tree.get_by_id(key)) is not None)
            chunk = visible_display_cues(view,chunk)
        styled = style_cues(view,chunk)
        sample.extend(_display_text_cues(view, view=styled, preview=True))
    return compile_txt(view, cues=sample[:limit], validated=True,
                       label_speakers=options.label_combined_txt).rstrip('\n')


_KARAOKE_UNIT = re.compile(r"\{\\(kf|ko|k)(\d+)\}")


def _karaoke_event_clock(chunks, cues, tag, rate):
    """Put generated K steps on the ASS event's clock, without moving project marks."""
    from ..rendering.ass_compiler import _ass_time
    from ..subtitle_rules.karaoke_timing import karaoke_pieces, status, timing_of
    from ..timeline.caption_frame_time import ass_frame_ms

    timed = {cue.id: cue for cue in cues if status(cue) == "ok"}
    cue = None
    for line in chunks:
        if line.startswith("; CollisionCue="):
            cue = timed.get(line.partition("=")[2].strip())
        elif cue is not None and line.startswith("Dialogue:"):
            fields = line.split(",", 9)
            start, end = cue.start_ms, cue.end_ms
            # _dialogue_line uses a containing event with a millisecond
            # envelope for sub-centisecond cues. A whole-grid cue instead
            # has a pair of frame-snapped headers. Ignore motion fragments.
            if start % 10 or end % 10:
                a, b = start // 10 * 10, (end + 9) // 10 * 10
            else:
                a, b = ass_frame_ms(start, rate), ass_frame_ms(end, rate)
            if fields[1:3] == [_ass_time(a), _ass_time(b)]:
                timing = timing_of(cue)
                pieces = karaoke_pieces(timing)
                generated = [(tag if text else "k", str(length)) for text, length in pieces]
                # Only replace the exact unit sequence made by the K-axis
                # compiler. Preserve layout tags, speaker prefixes and text.
                if _KARAOKE_UNIT.findall(fields[9]) == generated:
                    if not start % 10 and not end % 10:
                        fields[1:3] = [_ass_time(start), _ass_time(end)]
                    # Quantize cumulative instants once. A common tie rule
                    # preserves the minimum 10 ms gap even at 5, 15, 25 ms.
                    stops = [(start % 10 + value + 5) // 10 for value in timing["marks"]]
                    lead = rf"{{\k{stops[0]}}}" if stops[0] else ""
                    units = [rf"{{\{tag}{y-x}}}" for x, y in zip(stops, stops[1:])]
                    if pieces[0][0]:
                        units[0] = lead + units[0]
                    else:
                        units.insert(0, lead)
                    replacements = iter(units)
                    fields[9] = _KARAOKE_UNIT.sub(lambda _: next(replacements), fields[9])
                    line = ",".join(fields)
        yield line


def _compile_positioned_ass(project, *, cues, display_cues=None, validated=True, stream=False):
    chunks = _positioned_ass_lines(project, cues, display_cues, validated)
    tag = getattr(project, '_export_karaoke_tag', '')
    from ..timeline.caption_frame_time import project_frame_rate
    from .export_timeline import _range_headers
    shown = display_cues if display_cues is not None else cues
    rate = project_frame_rate(project)
    if tag:
        chunks = _karaoke_event_clock(chunks, shown, tag, rate)
    # A standalone subtitle may be opened on any frame grid. Whole events
    # representable in centiseconds keep their project times, like SRT.
    # The existing range writer also preserves motion fragments and the
    # millisecond opacity envelope of an off-grid event.
    chunks = _range_headers(chunks, shown, rate)
    return chunks if stream else ''.join(chunks)


def _positioned_ass_lines(project, cues, display_cues, validated):
    from ..studio.subtitle_import_ass import PLACEMENT, anchor_fields, export_position_tags, unedited_ass_placement
    from ..caption_style.bilingual_layout import project_display_cues

    from .export_timeline import ass_word_clock
    project = ass_word_clock(project, display_cues if display_cues is not None else cues, exact_headers=True)
    if not any(PLACEMENT in (cue.transform or {}) for cue in cues):
        return compile_ass(project, cues=cues, display_cues=display_cues, validated=validated, stream=True)
    shown = list(display_cues if display_cues is not None else project_display_cues(project, cues))
    placements = {}
    for cue in shown:
        record = unedited_ass_placement(cue.transform, cue.effect_id)
        if record is not None:
            placements[cue.id] = record
    if not placements:
        return compile_ass(project, cues=cues, display_cues=shown, validated=validated, stream=True)
    width, height = (int(project.render_settings.get(key, default)) for key, default in
                     (('play_res_x', 1920), ('play_res_y', 1080)))
    resolutions = {tuple(record['res']) for record in placements.values()}
    if len(placements) == len(shown) and len(resolutions) == 1 and (width,height) not in resolutions:
        source_width, source_height = resolutions.pop()
        projected = copy.copy(project)
        projected.render_settings = dict(project.render_settings, play_res_x=source_width, play_res_y=source_height)
        projected.__dict__.pop('_export_caption_metrics', None)
        projected._subtitle_layout_schedule = {}
        copies = []
        for cue in shown:
            row = copy.copy(cue)
            row.transform = dict(cue.transform, **anchor_fields(placements[cue.id], source_width, source_height))
            copies.append(row)
        width, height = source_width, source_height
        project, shown = projected, copies
    chunks = compile_ass(project, cues=cues, display_cues=shown, validated=validated, stream=True)
    def positioned():
        tags = ''
        for line in chunks:
            if line.startswith('; CollisionCue='):
                record = placements.get(line.partition('=')[2].strip())
                tags = export_position_tags(record, width, height) if record else ''
            elif tags and line.startswith('Dialogue:'):
                fields = line.split(',', 9)
                first = re.match(r'^\{([^}]*)\}', fields[9])
                if first:
                    remaining = re.sub(r'\\(?:an[1-9](?!\d)|(?:pos|move)\([^()]*\))', '', first[1])
                    fields[9] = '{' + tags + remaining + '}' + fields[9][first.end():]
                else:
                    fields[9] = '{' + tags + '}' + fields[9]
                line = ','.join(fields)
            yield line
    return positioned()


def _compile_format(project: SubtitleProject, format_name: str) -> str:
    """Compile a single in-memory format for existing preview and audit callers."""
    if format_name == "srt":
        return compile_srt(_display_text_cues(project))
    if format_name == "ass":
        return _compile_positioned_ass(project, cues=_export_view_cues(project, styled=False), validated=True)
    if format_name == "txt":
        return compile_txt(project, cues=_display_text_cues(project), validated=True)
    if format_name == "json":
        return _compile_json(project)
    raise ValueError(f"unsupported subtitle format: {format_name}")


def _atomic_text_write(path: Path, content: str | Iterable[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # The final filename can already be close to the filesystem component limit.
    descriptor, temporary = tempfile.mkstemp(prefix=".sub-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            if isinstance(content, str):
                stream.write(content)
            else:
                stream.writelines(content)
            stream.flush()
            os.fsync(stream.fileno())
        replace_atomic(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass


def _layered_formats(options: SubtitleExportOptions) -> frozenset[str]:
    """Formats written once per chosen language layer.

    JSON already carries both languages; a 剪映 draft with 原文 / 译文 tracks too.
    """
    if not options.language_layers:
        return frozenset()
    kept = {"json"} | ({"jianying"} if options.jianying_mode == "bilingual" else set())
    return frozenset(options.formats - kept)


def _language_layer_project(project, layer: str, translation_first: bool = True):
    """A view of ``project`` that displays one language layer (original / translation / bilingual).

    Only ``studio_state["bilingual"]`` of the copy changes. The workspace's own
    look is kept when it already shows that layer; an old boolean-switch project
    starts from the current defaults, as the 显示 menu does on its first choice.
    """
    from ..caption_style.bilingual_layout import BilingualSettings, compact_defaults, settings_from_state
    view = copy.copy(project)
    view._export_language_layer = layer
    current = settings_from_state(project.studio_state)
    order = "translation_first" if translation_first else "original_first"
    if current.mode == layer and (layer != "bilingual" or current.order == order):
        return view
    values = (BilingualSettings(mode=layer) if current.legacy else current).to_dict()
    if "bilingual" not in project.studio_state and not current.legacy and layer == "bilingual":
        values.update(compact_defaults())
    values.update(mode=layer, order=order)
    view.studio_state = dict(project.studio_state, bilingual=values, bilingual_mode=layer != "original")
    return view


def _layer_suffixes(project):
    """``suffix(layer, speaker_id)``: the language-layer part of a file name (``ja`` / ``zh`` / ``bilingual``)."""
    from ..subtitle_rules.language_rules import project_language
    from ..subtitle_rules.subtitle_translation import container_target
    original = project_language(project) or "und"
    translation = _translation_suffix(container_target(project))

    def suffix(layer, speaker_id=""):
        source = (track_language(project, speaker_id, original) or "und") if speaker_id else original
        return _layer_suffix(layer, source, translation)
    return suffix


def _target_view(project, requested=None):
    """Filter the detached export copy before splitting by speaker or format."""
    from ..subtitle_rules import subtitle_translation as st
    meta = project.generation_metadata
    bank = meta.get(st.RECORDS_KEY) or {}
    records = bank.get('records') or {}
    legacy = meta.get(st.RENDER_KEY) or {}
    default = bank.get('target') or st.DEFAULT_TARGET
    target = st.normalize_target(requested) if requested else st.container_target(project)
    blocked = set()
    for cue_id in records.keys() | legacy.keys():
        record = records.get(cue_id) or {}
        if record.get('cleared') or st.record_target(record.get('target'), default) != target:
            blocked.add(cue_id)
    changed = {}
    for cue in project.cues:
        group = cue.appearance_override.get('translation_group')
        if not group:
            continue
        locale = group.get('target') or (records.get(cue.id) or {}).get('target') or default
        if cue.id in blocked or st.record_target(locale) != target:
            clone = copy.copy(cue)
            clone.appearance_override = dict(cue.appearance_override)
            clone.appearance_override.pop('translation_group')
            changed[cue.id] = clone
    if not blocked and not changed and target == st.container_target(project):
        return project
    view = copy.copy(project)
    view.__dict__.pop('_export_translation_info', None)
    if changed:
        view.cues = [changed.get(c.id, c) for c in project.cues]
    selected = {key: row for key, row in records.items() if key not in blocked}
    view.generation_metadata = dict(meta, translation_records=dict(bank, version=st.RECORDS_VERSION,
                                    target=target, records=selected),
                                    translations={key: value for key, value in legacy.items() if key not in blocked})
    return view


def _translated_cues(project, cues):
    """Cues that have a visible translation; the 译文 layer leaves the others out, as the SRT layer does."""
    from ..caption_style.bilingual_layout import translation_for_cue, translations_of
    from ..caption_style.subtitle_visibility import layer_visible
    records = scope_translations(project)
    rendered = translations_of(project.generation_metadata)
    kept = []
    for cue in cues:
        text = ((cue.appearance_override.get("translation_group") or {}).get("text")
                or (_lookup_translation(records, cue.id) or {}).get("text")
                or translation_for_cue(rendered, cue.id) or "")
        if str(text).strip() and layer_visible(project, cue, "translation"):
            kept.append(cue)
    return kept


def _export_passes(project, options: SubtitleExportOptions):
    """(project view, formats, layer) per staging pass: display-mode formats, then each chosen layer."""
    layered = _layered_formats(options)
    if options.formats - layered:
        yield project, options.formats - layered, None
    if layered:
        for layer in dict.fromkeys(options.language_layers):
            yield _language_layer_project(project, layer, options.translation_first), layered, layer


def _pass_scopes(view, layer, speaker_mode, stem):
    visible_cues = view.visible_cues()
    if layer in ("translation", "bilingual"):
        translated = _translated_cues(view, visible_cues)
        kept = {cue.id for cue in translated}
        view._export_missing_translations = {cue.id: cue.speaker_id for cue in visible_cues if cue.id not in kept}
    if layer == "translation":
        if not translated:
            from ..subtitle_rules.subtitle_translation import container_target
            raise ValueError(f"当前范围没有可导出的译文（目标语言 {container_target(view)}，缺译 {len(visible_cues)} 条）。"
                             "请先补译，或选择原文／双语导出；未发布本批文件。")
        visible_cues = translated
    view._export_validated_rows = {c.id: c for c in visible_cues}
    scopes = _artifact_scopes(view, visible_cues, speaker_mode, stem)
    if not layer:
        return scopes
    suffix = _layer_suffixes(view)
    return ((sid, scoped, f"{scope_stem}.{suffix(layer, sid)}") for sid, scoped, scope_stem in scopes)


def _pass_items(project, options, stem, displays):
    """Every staged (pass number, layer, display projection, staging item) of one export."""
    from .subtitle_snapshot import ExportDisplayProjection
    for number, (view, formats, layer) in enumerate(_export_passes(project, options)):
        scopes = _pass_scopes(view, layer, options.speaker_mode, stem)
        display = displays.enter_context(ExportDisplayProjection())
        for item in _staging_order(scopes, formats, display):
            yield number, layer, display, item


def _staging_order(scopes, formats, display):
    deferred = []
    serial = 0
    for speaker_id, scoped, stem in scopes:
        styled = _export_view_cues(scoped)
        if not speaker_id and 'ass' in formats:
            display.start(scoped, styled)
        layer = getattr(scoped, '_export_language_layer', None)
        plain = (_ordered(_display_text_cues(scoped, styled, layer=layer))
                 if formats & ({'srt','txt'} | EXTRA_FORMATS) else ())
        raw = scoped._export_raw_view
        checked = {id(styled): styled} if len(raw) == len(styled) and all(a is b for a,b in zip(raw, styled)) else {}
        for fmt in sorted(formats):
            item = serial, speaker_id, scoped, stem, styled, plain, checked, fmt
            serial += 1
            if fmt == 'ass' and display.pending is not None:
                deferred.append(item)
            else:
                yield item
    yield from deferred


from ..diagnostics.event_bridge import service_boundary


@service_boundary("subtitle.export")
def export_subtitle_artifacts(
    project: SubtitleProject,
    directory: str | os.PathLike[str],
    base_name: str,
    options: SubtitleExportOptions,
) -> tuple[SubtitleExportArtifact, ...]:
    options.validate()
    project = _target_view(_with_export_punctuation(copy.copy(owned_export_project(project)), options.punctuation_mode))
    from ..caption_style.export_caption_metrics import ExportCaptionMetrics
    project._export_caption_metrics = ExportCaptionMetrics()
    # Before any scope is laid out: a large one is compiled ahead of its turn (ExportDisplayProjection.start).
    project._export_karaoke_tag = options.karaoke_tag
    target_dir = Path(directory).resolve()
    # The base is shared with video naming. Speaker-label normalization would
    # replace intentional spaces and truncate a long confirmed affix/base.
    from .export_preferences import output_basename
    stem = output_basename(base_name or 'subtitles')
    artifacts: list[SubtitleExportArtifact] = []
    export_id = uuid.uuid4().hex
    # 三十八轮：被隐藏的说话人轨不进成片/导出（编辑器内仍可见可改）。
    project._export_track_visibility = {}
    target_dir.mkdir(parents=True, exist_ok=True)
    # All candidates use the destination filesystem and pass read-back before
    # any existing user file is replaced. Multi-file rename is not atomic:
    # a later locked target produces an explicit partial-publication receipt.
    from contextlib import ExitStack
    with ExitStack() as displays, tempfile.TemporaryDirectory(prefix=temporary_prefix("export"), dir=target_dir, ignore_cleanup_errors=True) as stage:
        pending = []
        from .subtitle_formats_extra import artifact_name
        for number, layer, display, (order, speaker_id, scoped_project, scoped_stem, styled, plain, checked,
                                     format_name) in _pass_items(project, options, stem, displays):
            target = target_dir / artifact_name(scoped_stem, format_name)
            candidate = Path(stage) / f"{number}-{order}" / target.relative_to(target_dir)
            expected = copy.copy(scoped_project)
            expected.cues = styled
            if format_name in {"srt", "txt"} | EXTRA_FORMATS:
                expected.cues = plain
            elif format_name == "ass":
                expected.cues = display.for_scope(scoped_project, styled, speaker_id)
                if layer == "translation":
                    # An untranslated line is drawn as its original; the 译文 file leaves it out.
                    expected.cues = [row for row in expected.cues
                                     if (row.transform or {}).get("_language_materialized") == "translation"]
            if id(expected.cues) not in checked:
                require_consistent_view(scoped_project, expected.cues, speaker_id=speaker_id)
                checked[id(expected.cues)] = expected.cues
            labeled_txt = format_name == "txt" and not speaker_id and options.label_combined_txt
            extra_rows = companion = None
            with export_stage("formatting"):
                if format_name in EXTRA_FORMATS:
                    content, extra_rows, companion = _compile_extra(
                        format_name, scoped_project, plain, options, scoped_stem, target, candidate)
                elif format_name == "srt":
                    content = _srt_chunks(plain)
                elif format_name == "txt":
                    labels = transcript_speaker_names(scoped_project) if labeled_txt else {}
                    content = ((labels[c.speaker_id] + "：" if labeled_txt else "") +
                               txt_body(c, labeled=labeled_txt) + "\n" for c in plain)
                elif format_name == "ass":
                    content = _compile_positioned_ass(scoped_project, cues=styled, display_cues=expected.cues,
                                                      validated=True, stream=True)
                else:
                    content = _json_chunks(scoped_project, _ordered(scoped_project._export_raw_view))
            with export_stage("write"):
                _atomic_text_write(candidate, content)
            artifact = SubtitleExportArtifact(candidate, format_name, speaker_id,
                                              len(extra_rows) if extra_rows is not None else len(expected.cues), labeled_txt)
            with export_stage("readback"):
                verification = (_verify_extra(artifact, extra_rows) if extra_rows is not None
                                else verify_subtitle_artifact(artifact, expected))
            count_invalid = (
                verification.cue_count < artifact.cue_count
                if format_name == "ass"
                else verification.cue_count != artifact.cue_count
            )
            if format_name == "jianying":
                from .subtitle_formats_extra import valid_draft_pair
                if not valid_draft_pair(candidate.read_text(encoding="utf-8"),
                                        companion[0].read_text(encoding="utf-8"), target.parent):
                    raise OSError(f"剪映草稿内容和伴档不一致：{target.parent.name}")
            if not verification.valid or count_invalid:
                raise SubtitleVerificationError(target, speaker_id, verification)
            if format_name == "srt":
                companion = (write_srt_metadata(candidate, scoped_project, expected.cues,
                             export_id=export_id, layer=layer or "display"), sidecar_path(target))
            missing = tuple(cue_id for cue_id, owner in getattr(scoped_project, "_export_missing_translations", {}).items()
                            if not speaker_id or owner == speaker_id) if layer else ()
            pending.append(((number, order), candidate, SubtitleExportArtifact(target, format_name, speaker_id, artifact.cue_count,
                                                                               labeled_txt, missing), companion))
        for _, candidate, artifact, companion in sorted(pending, key=lambda item:item[0]):
            checkpoint(artifacts)
            from .own_exports import publish
            try:
                if artifact.format == "jianying":
                    from .subtitle_formats_extra import publish_draft
                    kept = publish_draft(candidate.parent, artifact.path.parent)
                    companion = None  # Both files moved together.
                else:
                    artifact.path.parent.mkdir(parents=True, exist_ok=True)
                    kept = publish(candidate, artifact.path)
            except OSError as exc:
                raise SubtitlePublicationError(artifact.path, artifacts, exc) from exc
            artifact = dataclasses.replace(artifact, kept=kept)
            artifacts.append(artifact)
            if companion is not None:
                source, destination = companion
                try:
                    replace_atomic(source, destination)
                except OSError as exc:
                    raise SubtitlePublicationError(destination, artifacts, exc) from exc
    return tuple(artifacts)


def _compile_extra(format_name, project, plain, options, stem, target, candidate):
    """(file content, rows the read-back must find, companion (staged, final) or None)."""
    from . import subtitle_formats_extra as extra
    media = getattr(project, "media", None)
    fps = _project_fps(project)
    width, height = getattr(media, "width", 0) or 0, getattr(media, "height", 0) or 0
    if format_name == "vtt":
        rows = [extra.Row(c.start_ms, c.end_ms, c.text) for c in plain]
        return extra.compile_vtt(plain), rows, None
    if format_name == "bcc":
        from ..subtitle_rules.language_rules import project_language
        from ..subtitle_rules.subtitle_translation import container_target
        rows = [extra.Row(c.start_ms, c.end_ms, normalize_srt_text(c.text)) for c in plain]
        translated = getattr(project, "_export_language_layer", None) == "translation"
        language = _translation_suffix(container_target(project)) if translated else project_language(project)
        return extra.compile_bcc(plain, language=language or ""), rows, None
    if format_name == "fcpxml":
        order = list(dict.fromkeys(c.speaker_id for c in plain))
        lanes = {speaker: index + 1 for index, speaker in enumerate(order)}
        rows = [extra.Row(c.start_ms, c.end_ms, normalize_srt_text(c.text)) for c in plain]
        return (extra.compile_fcpxml(plain, name=stem, fps=fps, width=width, height=height, lanes=lanes),
                rows, None)
    if options.jianying_mode == "bilingual":
        view = _export_view_cues(project)
        rows = extra.bilingual_rows(_ordered(_display_text_cues(project, view, layer="original")),
                                    _ordered(_display_text_cues(project, view, layer="translation")))
    else:
        rows = extra.speaker_rows(project, plain)
    content, meta = extra.compile_jianying(rows, name=target.parent.name, fps=fps, width=width, height=height,
                                           folder=str(target.parent))
    staged_meta = candidate.parent / "draft_meta_info.json"
    _atomic_text_write(staged_meta, meta)
    return content, rows, (staged_meta, target.parent / "draft_meta_info.json")


def _project_fps(project) -> float:
    """Frame rate of the film the project also takes its width and height from, 30 while that film does not say."""
    from ..projects.studio_project import canvas_asset
    from ..timeline.media_edit_time import asset_frame_rate
    return float(asset_frame_rate(canvas_asset(project)) or 30)


def _verify_extra(artifact, rows):
    from .subtitle_formats_extra import verify_rows
    count, mismatches, structure = verify_rows(artifact.format, artifact.path.read_text(encoding="utf-8"), rows)
    fields = {item["field"] for item in mismatches}
    return ArtifactVerification(artifact.path, artifact.format, count, "timestamps" not in fields, True,
                                "text" not in fields, len(rows), count == len(rows), structure,
                                mismatches[0] if mismatches else None, "embedded")


def _ass_visible_text(text: str) -> str:
    """Decode visible ASS text once, without treating escaped literals as tags."""
    text = re.sub(r"\{[^}]*\}", "", text).replace("\\\u2060", "\\\\")
    escapes = {r"\\": "\\", r"\N": "\n", r"\n": "\n", r"\h": " "}
    return re.sub(r"\\\\|\\[Nnh]", lambda match: escapes[match.group()], text)


@service_boundary("subtitle.export_readback")
def verify_subtitle_artifact(
    artifact: SubtitleExportArtifact,
    expected_project: SubtitleProject,
) -> ArtifactVerification:
    content = artifact.path.read_text(encoding="utf-8")
    expected = sorted(expected_project.cues, key=lambda item: (item.start_ms, item.end_ms, item.id))
    timestamps_valid = True
    speaker_mapping_valid = True
    unicode_valid = True
    cue_count = 0
    structure_valid = True
    mismatches = []
    def mismatch(index, field, reason, actual=None):
        cue = expected[index - 1] if index <= len(expected) else None
        mismatches.append({"cue_id": cue.id if cue else None, "subtitle_number": index,
                           "field": field, "reason": reason,
                           "expected": asdict(cue) if cue else None, "actual": actual})
    if artifact.format == "srt":
        rows, errors = parse_srt(content)
        cue_count = len(rows)
        timestamps_valid = unicode_valid = cue_count == len(expected)
        structure_valid = not errors
        for index, (row, cue) in enumerate(zip(rows, expected), 1):
            if (row.start_ms, row.end_ms) != (cue.start_ms, cue.end_ms):
                timestamps_valid = False
                mismatch(index, "timestamps", "时间戳核对不一致", asdict(row))
            if row.text != normalize_srt_text(cue.text):
                unicode_valid = False
                mismatch(index, "text", "文字核对不一致", asdict(row))
        for index, cue in enumerate(expected, 1):
            if artifact.speaker_id and cue.speaker_id != artifact.speaker_id:
                speaker_mapping_valid = False
                mismatch(index, "speaker", "说话人归属核对不一致", {"speaker_id": artifact.speaker_id})
        for index, reason in errors:
            mismatch(index, "structure", reason, asdict(rows[index - 1]) if index <= len(rows) else None)
    elif artifact.format == "ass":
        lines = content.splitlines()
        rows = [line for line in lines if line.startswith("Dialogue:")]
        cue_count = len(rows)
        timestamps_valid = cue_count >= len(expected)
        speakers = {cue.speaker_id for cue in expected}
        speaker_mapping_valid = all(any(f',{speaker},' in row for row in rows) for speaker in speakers)
        # Automatic layout inserts ASS line breaks into long subtitles. Keep
        # every source character and explicit newline required, while allowing
        # additional visual breaks; text inside override tags is not evidence.
        from ..caption_style.caption_text_layout import normalized_caption_text
        # A caption animated letter by letter has one row per piece. It is
        # rebuilt from its own named pieces alone, and those are no evidence
        # for any other caption.
        from .ass_letter_readback import read_captions
        whole, letters = read_captions(lines, _ass_visible_text)
        visible = [_ass_visible_text(row.split(",", 9)[-1]) for row in whole]
        exact_visible = set(visible)
        for index, cue in enumerate(expected, 1):
            source = normalized_caption_text(cue.text).replace("{", "｛").replace("}", "｝")
            # A hard space is still the source space. Added visual newlines
            # are allowed between characters, while source newlines remain
            # required. Never combine separate Dialogue rows into evidence.
            if cue.id in letters:
                if not letters[cue.id].shows(source):
                    unicode_valid = False
                    mismatch(index, "text", "ASS 可见文字核对不一致", {"text": letters[cue.id].text()})
                continue
            if source in exact_visible:
                continue
            pattern = r"\n*".join(re.escape(char) for char in source)
            if not any(re.search(pattern, row) for row in visible):
                unicode_valid = False
                mismatch(index, "text", "ASS 可见文字核对不一致")
    elif artifact.format == "txt":
        # TXT stores one LF-delimited row per cue; U+2028/U+2029 are text.
        rows = content.removesuffix("\n").split("\n") if content else []
        cue_count = len(rows)
        timestamps_valid = cue_count == len(expected)
        speaker_mapping_valid = all(
            not artifact.speaker_id or cue.speaker_id == artifact.speaker_id for cue in expected
        )
        unicode_valid = cue_count == len(expected)
        labels = transcript_speaker_names(expected_project) if artifact.labeled_txt else {}
        for index, (cue, row) in enumerate(zip(expected, rows), 1):
            body = txt_body(cue, labeled=artifact.labeled_txt)
            if artifact.labeled_txt:
                # Either field can contain colons. On a mismatched label, an
                # intact body must still pass the independent text check.
                name = labels[cue.speaker_id]
                if row.endswith('：' + body):
                    actual_name, row = row[:-(len(body) + 1)], body
                elif row.startswith(name + '：'):
                    actual_name, row = name, row[len(name) + 1:]
                elif row == body:
                    actual_name = None
                else:
                    actual_name, _, row = row.partition('：')
                if actual_name != name:
                    speaker_mapping_valid = False
                    mismatch(index, "speaker", "TXT 说话人归属核对不一致", {"label": actual_name, "expected_name": name})
            if body != row:
                unicode_valid = False
                mismatch(index, "text", "文字核对不一致", {"text": row})
            if artifact.speaker_id and cue.speaker_id != artifact.speaker_id:
                mismatch(index, "speaker", "说话人归属核对不一致", {"speaker_id": artifact.speaker_id})
    elif artifact.format == "json":
        try:
            payload = json.loads(content)
        except ValueError as exc:
            payload = None
            structure_valid = False
            mismatch(1, "structure", "JSON 文件无法完整解析", {"error": str(exc)})
        rows = payload.get("cues") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            if structure_valid:
                mismatch(1, "structure", "JSON 文件缺少有效字幕列表", {"type": type(rows).__name__})
            structure_valid = False
            rows = []
        cue_count = len(rows)
        timestamps_valid = speaker_mapping_valid = unicode_valid = cue_count == len(expected)
        for index, (row, cue) in enumerate(zip(rows, expected), 1):
            if not isinstance(row, dict):
                structure_valid = False
                mismatch(index, "structure", "字幕记录不是对象", row)
                continue
            if any(type(row.get(key)) is not int or row[key] != getattr(cue, key) for key in ("start_ms", "end_ms")):
                timestamps_valid = False
                mismatch(index, "timestamps", "时间戳核对不一致", row)
            if row.get("text") != cue.text:
                unicode_valid = False
                mismatch(index, "text", "文字核对不一致", row)
            if row.get("speaker_id") != cue.speaker_id or (artifact.speaker_id and cue.speaker_id != artifact.speaker_id):
                speaker_mapping_valid = False
                mismatch(index, "speaker", "说话人归属核对不一致", row)
            if row.get("id") != cue.id:
                structure_valid = False
                mismatch(index, "cue_id", "字幕来源 ID 核对不一致", row)
    else:
        raise ValueError(f"unsupported subtitle format: {artifact.format}")
    count_valid = cue_count >= len(expected) if artifact.format == "ass" else cue_count == len(expected)
    if not count_valid:
        mismatch(min(cue_count, len(expected)) + 1, "count",
                 f"字幕条数核对不一致（预期 {len(expected)}，实际 {cue_count}）")
    if not mismatches and not all((timestamps_valid, speaker_mapping_valid, unicode_valid)):
        mismatch(1, "content", "文件内容核对不一致")
    return ArtifactVerification(
        artifact.path,
        artifact.format,
        cue_count,
        timestamps_valid,
        speaker_mapping_valid,
        unicode_valid,
        len(expected), count_valid, structure_valid,
        min(mismatches, key=lambda item: item["subtitle_number"]) if mismatches else None,
        "embedded" if artifact.format in {"json", "ass"} or artifact.labeled_txt else "source_scope",
    )


# ---------------------------------------------------------------------------
# Language layers (2026-10-12): original / translation / bilingual SRT + JSON,
# never overwriting an existing file.

LANGUAGE_LAYERS = ("original", "translation", "bilingual")
SUPPORTED_LANGUAGE_LAYERS = frozenset({*LANGUAGE_LAYERS, "json"})
LANGUAGE_CHOICE_SETTING = "subtitle/export_language_layers"
TRANSLATION_FIRST_SETTING = "subtitle/export_translation_first"


def saved_language_choice(settings) -> tuple[tuple[str, ...], bool]:
    """The last (language layers, 双语译文在上) choice; all three and translation first before any export."""
    stored = settings.value(LANGUAGE_CHOICE_SETTING, None)
    if stored is None:
        layers = LANGUAGE_LAYERS
    else:
        values = stored if isinstance(stored, (list, tuple)) else str(stored).split(",")
        layers = tuple(layer for layer in LANGUAGE_LAYERS if layer in {str(value).strip() for value in values})
    first = settings.value(TRANSLATION_FIRST_SETTING, True)
    return layers, str(first).strip().lower() not in {"false", "0", "no"}


def remember_language_choice(settings, layers, translation_first: bool) -> None:
    """Shared by the 导出字幕 window and the export page; an empty choice is remembered too."""
    settings.setValue(LANGUAGE_CHOICE_SETTING, ",".join(layer for layer in LANGUAGE_LAYERS if layer in set(layers)))
    settings.setValue(TRANSLATION_FIRST_SETTING, bool(translation_first))


@dataclass(frozen=True)
class LanguageLayerArtifact:
    path: Path
    layer: str
    format: str
    speaker_id: str
    cue_count: int
    missing_translation_ids: tuple[str, ...] = ()
    needs_update_ids: tuple[str, ...] = ()

    @property
    def missing_translation_count(self) -> int:
        return len(self.missing_translation_ids)

    @property
    def needs_update_count(self) -> int:
        return len(self.needs_update_ids)


@dataclass(frozen=True)
class LanguageLayerExport:
    artifacts: tuple[LanguageLayerArtifact, ...]
    target: str
    original_suffix: str
    translation_suffix: str
    missing_translation_ids: tuple[str, ...] = ()
    needs_update_ids: tuple[str, ...] = ()

    @property
    def missing_translation_count(self) -> int:
        return len(self.missing_translation_ids)

    @property
    def needs_update_count(self) -> int:
        return len(self.needs_update_ids)


def _srt_lines(text: str) -> str:
    """Language layers use the same lossless wire normalization as plain SRT."""
    return normalize_srt_text(text)


def layer_cues(
    cues: Iterable[StudioCue],
    translations: dict,
    layer: str,
    *,
    translation_first: bool = True,
    project=None,
    target: str | None = None,
) -> tuple[list[StudioCue], tuple[str, ...], tuple[str, ...]]:
    """Cue copies carrying one language layer's text.

    Returns ``(cues, missing_translation_ids, needs_update_ids)``. The
    translation layer omits cues without translation; the bilingual layer
    keeps them as original-only. Outdated (needs_update) translations are
    included and reported.
    """
    if layer not in LANGUAGE_LAYERS:
        raise ValueError(f"unsupported language layer: {layer}")
    result, missing, stale = [], [], []
    visibility = {}
    from ..caption_style.subtitle_visibility import layer_visible
    for cue in sorted(cues, key=lambda item: (item.start_ms, item.end_ms, item.id)):
        original = _srt_lines(cue.text)
        translated = ""
        if layer != "original":
            info = _lookup_translation(translations, cue.id) or {}
            group = cue.appearance_override.get('translation_group') or {}
            # Split captions can carry the previous language in an appearance override.
            # Keep the mismatched record as a tombstone so projected IDs cannot fall
            # through to a different source translation.
            if target is None or info.get('target') == target:
                from ..subtitle_rules.subtitle_translation import record_target
                use_group = target is None or record_target(group.get('target'), target) == target
                translated = _srt_lines((group.get('text') if use_group else '') or info.get("text", ""))
            if not translated.strip():
                missing.append(cue.id)
            elif info.get("status") == "needs_update":
                stale.append(cue.id)
        if project is not None:
            if cue.speaker_id not in visibility:
                visibility[cue.speaker_id] = layer_visible(project, cue, 'original'), layer_visible(project, cue, 'translation')
            original_visible, translation_visible = visibility[cue.speaker_id]
            if not original_visible:original=''
            if not translation_visible:translated=''
        if layer == "original":
            if not original:continue
            text = original
        elif layer == "translation":
            if not translated.strip():
                continue
            text = translated
        else:
            parts = [translated, original] if translation_first else [original, translated]
            text = "\n".join(part for part in parts if part)
            if not text:continue
        copied = copy.copy(cue)
        copied.text = text
        # Only the temporary export row knows which lines survived visibility
        # and missing translations. Carry that choice to the SRT companion.
        copied._export_text_layer = layer
        if layer == "bilingual" and not (original and translated):
            copied._export_text_layer = "original" if original else "translation"
        result.append(copied)
    return result, tuple(missing), tuple(stale)


def _translation_suffix(target: str) -> str:
    from ..subtitle_rules.subtitle_translation import TARGET_SUFFIX
    return TARGET_SUFFIX.get(target, "zh")


def has_translations(project: SubtitleProject) -> bool:
    """Read the canonical records too, even if the legacy render view is absent."""
    from collections.abc import Mapping
    from ..projects.document_read import read_fields, read_records_only
    from ..subtitle_rules.subtitle_translation import RECORDS_KEY, RENDER_KEY, _valid_container
    meta = read_fields(project, "generation_metadata") or {}
    bank = meta.get(RECORDS_KEY)
    records = bank["records"] if _valid_container(bank) else {}
    legacy = meta.get(RENDER_KEY) or {}
    if not records and not legacy:
        return False
    # A nonblank legacy value wins reconciliation. Otherwise the canonical
    # record survives. Status/term calculation cannot change text presence.
    for cue in read_records_only(project):
        if str(legacy.get(cue.id) or "").strip():
            return True
        record = records.get(cue.id)
        if isinstance(record, Mapping) and str(record.get("text") or "").strip():
            return True
    return False


def _layer_filename(scope_stem: str, layer: str, original_suffix: str, translation_suffix: str,
                    counter: int) -> str:
    stem = scope_stem if counter <= 1 else f"{scope_stem} ({counter})"
    if layer == "json":
        return f"{stem}.json"
    return f"{stem}.{_layer_suffix(layer, original_suffix, translation_suffix)}.srt"


def _layer_suffix(layer: str, original_suffix: str, translation_suffix: str) -> str:
    suffix = {"original": original_suffix, "translation": translation_suffix, "bilingual": "bilingual"}[layer]
    if layer == "translation" and original_suffix.casefold() == translation_suffix.casefold():
        suffix = "translation." + suffix
    return suffix


def _publish_new(candidate: Path, target: Path) -> None:
    """Move a verified candidate to ``target``; fail if it exists (no overwrite)."""
    if os.name == "nt":
        os.rename(candidate, target)  # Windows rename never replaces an existing file.
        return
    os.link(candidate, target)
    os.unlink(candidate)


def export_language_layers(
    project: SubtitleProject,
    directory: str | os.PathLike[str],
    stem: str,
    layers: Iterable[str] = LANGUAGE_LAYERS,
    *,
    translation_first: bool = True,
    speaker_mode: str = "combined",
    target: str | None = None,
    original_suffix: str | None = None,
    punctuation_mode: str | None = None,
) -> LanguageLayerExport:
    """Export original / translation / bilingual SRT (and optional JSON).

    Names: ``{stem}.<source>.srt`` (``.ja`` / ``.zh`` / ``.en``),
    ``{stem}.<target>.srt`` (``.zh`` / ``.zh-Hant`` / ``.en`` / ``.ja`` / ``.ko``),
    ``{stem}.bilingual.srt``, ``{stem}.json``. Existing files are never
    replaced: when any planned name exists the whole set moves to
    ``{stem} (2).ja.srt`` etc. Every candidate is parsed back before
    publication. Translations come from the project's translation records
    (old projects: the legacy ``translations`` dict).
    """
    from .export_preferences import output_basename
    from ..subtitle_rules.language_rules import project_language
    from ..subtitle_rules.subtitle_translation import container_target, normalize_target, translation_view

    project = _with_export_punctuation(owned_export_project(project), punctuation_mode)
    layers = tuple(dict.fromkeys(str(layer) for layer in layers))
    if not layers or not set(layers) <= SUPPORTED_LANGUAGE_LAYERS:
        raise ValueError("select at least one supported language layer")
    if speaker_mode not in SPEAKER_EXPORT_MODES:
        raise ValueError("unsupported speaker export mode")
    resolved_target = normalize_target(target) if target else container_target(project)
    project = _target_view(project, resolved_target)
    translations = translation_view(project, target=resolved_target)
    from ..subtitle_rules.punctuation_style import MODE_ADD, math_enabled, project_mode, style_translation, protected_terms_of
    math = math_enabled(project)
    if (project_mode(project) != MODE_ADD or math) and translations:
        # 不加标点 and math formulas apply to every layer; translations are copied, never rewritten.
        mode = project_mode(project)
        terms = protected_terms_of(project)
        from ..subtitle_rules.punctuation_style import translation_verbatim
        translations = {key: (dict(value, text=style_translation(value.get("text", ""), mode, verbatim=translation_verbatim(project.studio_state,project.generation_metadata,key), math=math, protected_terms=terms))
                              if isinstance(value, dict) else value)
                        for key, value in translations.items()}
    original_suffix = original_suffix or project_language(project) or "und"
    translation_suffix = _translation_suffix(resolved_target)
    base = output_basename(stem or "subtitles")
    target_dir = Path(directory).resolve()
    export_id = uuid.uuid4().hex
    from ..subtitle_rules.display_continuity import visible_display_cues
    visible_cues = visible_display_cues(project,mode='bilingual')
    scopes: list[tuple[str, SubtitleProject, str]] = []
    if speaker_mode in {"combined", "both"}:
        scopes.append(("", _project_for_cues(project, visible_cues), base))
    if speaker_mode in {"per_speaker", "both"}:
        mapping = {speaker.id: speaker.name for speaker in project.speakers}
        used_names: set[str] = set()
        for speaker_id in dict.fromkeys(cue.speaker_id for cue in visible_cues):
            label = _speaker_filename(mapping.get(speaker_id, speaker_id))
            original_label, suffix = label, 2
            while label.casefold() in used_names:
                label = f"{original_label}_{suffix}"
                suffix += 1
            used_names.add(label.casefold())
            scopes.append((speaker_id, _speaker_scope(project, visible_cues, speaker_id), f"{base}_{label}"))
    def source_suffix(sid):
        return track_language(project, sid, original_suffix) or "und" if sid else original_suffix
    counter = 1
    while any(path.exists() or sidecar_path(path).exists()
              for sid, _scoped, scope_stem in scopes for layer in layers
              for path in [target_dir / _layer_filename(scope_stem, layer, source_suffix(sid), translation_suffix, counter)]):
        counter += 1
    target_dir.mkdir(parents=True, exist_ok=True)
    published: list[LanguageLayerArtifact] = []
    all_missing: dict[str, None] = {}
    all_stale: dict[str, None] = {}
    with tempfile.TemporaryDirectory(prefix=temporary_prefix("layers"), dir=target_dir, ignore_cleanup_errors=True) as stage:
        pending: list[tuple[Path, LanguageLayerArtifact]] = []
        for speaker_id, scoped_project, scope_stem in scopes:
            view = _export_view_cues(scoped_project)
            for layer in layers:
                name = _layer_filename(scope_stem, layer, source_suffix(speaker_id), translation_suffix, counter)
                candidate = Path(stage) / name
                expected = copy.copy(scoped_project)
                missing: tuple[str, ...] = ()
                stale: tuple[str, ...] = ()
                if layer == "json":
                    expected.cues = view
                    format_name = "json"
                else:
                    expected.cues, missing, stale = layer_cues(
                        view, translations, layer, translation_first=translation_first,
                        project=scoped_project, target=resolved_target)
                    from ..caption_style.speaker_names import display_text_cues
                    expected.cues = display_text_cues(scoped_project, expected.cues)
                    format_name = "srt"
                    if layer == "translation" and not expected.cues:
                        scope = speaker_id or "当前范围"
                        raise ValueError(f"{scope}没有可导出的译文（目标语言 {resolved_target}，缺译 {len(missing)} 条）。"
                                         "请先补译，或选择原文／双语导出；未发布本批文件。")
                require_consistent_view(scoped_project, expected.cues, speaker_id=speaker_id)
                with export_stage("formatting"):
                    content = _compile_json(scoped_project) if layer == "json" else compile_srt(expected.cues)
                with export_stage("write"):
                    _atomic_text_write(candidate, content)
                check = SubtitleExportArtifact(candidate, format_name, speaker_id, len(expected.cues))
                with export_stage("readback"):
                    verification = verify_subtitle_artifact(check, expected)
                if not verification.valid or verification.cue_count != len(expected.cues):
                    raise SubtitleVerificationError(target_dir / name, speaker_id, verification)
                all_missing.update(dict.fromkeys(missing))
                all_stale.update(dict.fromkeys(stale))
                companion = write_srt_metadata(candidate, scoped_project, expected.cues, export_id=export_id,
                    layer=layer, source_language=original_suffix, target=resolved_target) if format_name == "srt" else None
                pending.append((candidate, LanguageLayerArtifact(
                    target_dir / name, layer, format_name, speaker_id, len(expected.cues), missing, stale), companion))
        for candidate, artifact, companion in pending:
            checkpoint(published)
            final = artifact
            for _attempt in range(100):
                try:
                    _publish_new(candidate, final.path)
                    break
                except FileExistsError:
                    # Appeared after planning: take the next free numbered name.
                    counter += 1
                    final = LanguageLayerArtifact(
                        target_dir / _layer_filename(
                            next(name for sid, _p, name in scopes if sid == artifact.speaker_id),
                            artifact.layer, source_suffix(artifact.speaker_id), translation_suffix, counter),
                        artifact.layer, artifact.format, artifact.speaker_id, artifact.cue_count,
                        artifact.missing_translation_ids, artifact.needs_update_ids)
                except OSError as exc:
                    raise SubtitlePublicationError(final.path, published, exc) from exc
            else:
                raise SubtitlePublicationError(final.path, published, FileExistsError(str(final.path)))
            published.append(final)
            if companion is not None:
                try:
                    _publish_new(companion, sidecar_path(final.path))
                except OSError as exc:
                    raise SubtitlePublicationError(sidecar_path(final.path), published, exc) from exc
    return LanguageLayerExport(tuple(published), resolved_target, original_suffix, translation_suffix,
                               tuple(all_missing), tuple(all_stale))


@dataclass(frozen=True)
class PlannedSubtitleFile:
    name: str
    format: str
    speaker_id: str
    # "new"; "replace" (an existing file is replaced after read-back);
    # "renamed" (language layers never replace: the set moves to "(2)").
    status: str = "new"
    layer: str = ""         # the language layer it holds ("" = as the editor shows it)


def _planned_scope_stems(project: SubtitleProject, stem: str, speaker_mode: str, *, all_language_layers=False,
                         visible=None) -> list[tuple[str, str]]:
    """Same scopes and per-speaker names as the two export functions.

    ``visible`` (a callable) gives the cues of one language layer.
    """
    scopes: list[tuple[str, str]] = []
    if speaker_mode in {"combined", "both"}:
        scopes.append(("", stem))
    if speaker_mode in {"per_speaker", "both"}:
        from ..subtitle_rules.display_continuity import visible_display_cues
        visible_cues = (visible() if visible is not None else visible_display_cues(project, mode='bilingual')
                        if all_language_layers else project.visible_cues())
        mapping = {speaker.id: str(speaker.name or "").strip() or speaker.id for speaker in project.speakers}
        used_names: set[str] = set()
        for speaker_id in dict.fromkeys(cue.speaker_id for cue in visible_cues):
            label = _speaker_filename(mapping.get(speaker_id, speaker_id))
            original_label, suffix = label, 2
            while label.casefold() in used_names:
                label = f"{original_label}_{suffix}"
                suffix += 1
            used_names.add(label.casefold())
            scopes.append((speaker_id, f"{stem}_{label}"))
    return scopes


def planned_subtitle_files(
    project: SubtitleProject,
    directory: str | os.PathLike[str] | None,
    base_name: str,
    options: SubtitleExportOptions,
    layers: Iterable[str] = (),
) -> tuple[PlannedSubtitleFile, ...]:
    """File names an export with these choices would write, without writing.

    With language ``layers`` the SRT (and JSON) files come from
    ``export_language_layers``; the other formats from
    ``export_subtitle_artifacts`` — the same split the export dialogs use —
    one file per layer, except JSON and 剪映 原文/译文分轨.
    ``directory`` may be ``None`` when the folder is chosen later.
    """
    from .export_preferences import output_basename

    target_dir = Path(directory) if directory else None
    formats = set(options.formats) & SUPPORTED_SUBTITLE_FORMATS
    if options.speaker_mode not in SPEAKER_EXPORT_MODES:
        return ()
    scopes = _planned_scope_stems(project, output_basename(base_name or "subtitles"), options.speaker_mode)
    planned: list[PlannedSubtitleFile] = []
    layers = tuple(dict.fromkeys(layer for layer in (layers or options.language_layers) if layer in LANGUAGE_LAYERS))
    if layers and "srt" in formats:
        layer_scopes=_planned_scope_stems(project,output_basename(base_name or "subtitles"),options.speaker_mode,all_language_layers=True)
        from ..subtitle_rules.language_rules import project_language
        from ..subtitle_rules.subtitle_translation import container_target
        layer_list = layers + (("json",) if "json" in formats else ())
        original_suffix = project_language(project) or "und"
        translation_suffix = _translation_suffix(container_target(project))
        def source_suffix(sid):
            return track_language(project, sid, original_suffix) or "und" if sid else original_suffix
        counter = 1
        while target_dir is not None and any(
                path.exists() or sidecar_path(path).exists()
                for sid, scope_stem in layer_scopes for layer in layer_list
                for path in [target_dir / _layer_filename(scope_stem, layer, source_suffix(sid), translation_suffix, counter)]):
            counter += 1
        for speaker_id, scope_stem in layer_scopes:
            for layer in layer_list:
                planned.append(PlannedSubtitleFile(
                    _layer_filename(scope_stem, layer, source_suffix(speaker_id), translation_suffix, counter),
                    "json" if layer == "json" else "srt", speaker_id, "renamed" if counter > 1 else "new",
                    "" if layer == "json" else layer))
        formats -= {"srt", "json"}
    from dataclasses import replace
    from .subtitle_formats_extra import artifact_name
    layered = (_layered_formats(replace(options, formats=frozenset(formats), language_layers=layers))
               if layers and formats else frozenset())

    def add(scope_list, format_names, layer=None):
        for speaker_id, scope_stem in scope_list:
            for format_name in sorted(format_names):
                name = artifact_name(f"{scope_stem}.{suffix(layer, speaker_id)}" if layer else scope_stem, format_name)
                exists = target_dir is not None and (target_dir / name).exists()
                planned.append(PlannedSubtitleFile(name, format_name, speaker_id, "replace" if exists else "new", layer or ""))
    add(scopes, formats - layered)
    if layered:
        from ..subtitle_rules.display_continuity import visible_display_cues
        suffix = _layer_suffixes(project)
        for layer in layers:
            def visible(layer=layer):
                cues = visible_display_cues(project, mode=layer)
                return _translated_cues(project, cues) if layer == "translation" else cues
            add(_planned_scope_stems(project, output_basename(base_name or "subtitles"), options.speaker_mode,
                                     visible=visible), layered, layer)
    return tuple(planned)


__all__ = [
    "ArtifactVerification",
    "LANGUAGE_LAYERS",
    "LanguageLayerArtifact",
    "LanguageLayerExport",
    "PlannedSubtitleFile",
    "SubtitleExportArtifact",
    "SubtitleExportOptions",
    "compile_srt",
    "export_language_layers",
    "export_subtitle_artifacts",
    "layer_cues",
    "planned_subtitle_files",
    "verify_subtitle_artifact",
]
