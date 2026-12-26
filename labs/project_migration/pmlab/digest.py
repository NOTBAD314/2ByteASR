"""A project file as a flat table of values with stable names, and the comparison of two such tables.

Written from the format alone. Nothing here imports the product, so a mistake in its reader cannot hide itself. A
caption is named by its id and not by its place in the list: ``cues/<id>/text``. Nothing is rounded, lower-cased,
stripped or filled in; what a version turned into something else is a difference and has to be explained."""
from __future__ import annotations

import gzip
import hashlib
import json
import math
from pathlib import Path

EVIDENCE = "recognition_evidence_files"
JOURNAL = "editor_branch_journal_v1"
# Lists whose items have an identity of their own.
IDENTITY = {"cues": "id", "speakers": "id", "styles": "id", "media_pool": "asset_id", "video_tracks": "id",
            "audio_tracks": "id", "av_track_groups": "id", "clips": "id", "segments": "id", "clip_candidates": "id",
            "markers": "id", "clip_transitions": "id"}

AREAS = (                                    # the first that fits; what fits none is 其他
    ("歷史", ("edit_history", f"studio_state/{JOURNAL}")),
    ("辨識附件", ("asr_evidence", EVIDENCE, "generation_metadata/speaker_recovery", "generation_metadata/speech_coverage",
              "generation_metadata/independent_asr_runs", "generation_metadata/transcript_acceptance",
              "generation_metadata/segmentation_source_spans")),
    ("翻譯", ("generation_metadata/translation", "studio_state/bilingual")),
    ("詞庫", ("glossary", "studio_state/glossary", "generation_metadata/glossary", "studio_state/term_word",
            "generation_metadata/source_glossary")),
    ("說話人", ("speakers", "generation_metadata/speaker", "studio_state/speaker", "studio_state/locked_speakers",
             "studio_state/show_speaker")),
    ("樣式", ("styles", "style_recipes", "effects", "studio_state/caption_group")),
    ("轉場", ("studio_state/clip_transitions", "studio_state/default_video_transition")),
    ("音訊", ("audio_tracks", "av_track_groups", "studio_state/audio", "studio_state/loudness", "studio_state/project_gain")),
    ("媒體來源", ("media", "studio_state/link_imports")),
    ("畫面片段", ("video_tracks", "edit_sequence", "studio_state/nested")),
    ("字幕時間軸狀態", ("studio_state/caption_timeline", "studio_state/cue_statuses", "studio_state/locked_cue_ids",
                "studio_state/manual_caption_text")),
    ("AI 記錄", ("generation_metadata",)),
    ("工作台設定", ("studio_state", "render_settings", "original_outputs", "report_path")),
    ("工程標識", ("project_id", "created_at", "updated_at", "schema_version")),
)


def area(path: str) -> str:
    if path.startswith("cues/"):
        name = path.split("/")[2] if path.count("/") > 1 else path
        if path == "cues/#order":
            return "字幕 ID"
        return {"text": "字幕文字", "original_text": "字幕文字", "id": "字幕 ID", "start_ms": "字幕時間",
                "end_ms": "字幕時間", "speaker_id": "說話人", "evidence_refs": "辨識附件"}.get(name, "樣式")
    if "/effects/" in path and path.startswith("video_tracks/"):
        return "動畫與片段效果"
    for name, starts in AREAS:
        if any(path == start or path.startswith(start) for start in starts):
            return name
    return "其他"


FORMATS = {}            # first bytes of a file -> reader(raw) -> payload, for a container that is no JSON


class DamagedEvidence(ValueError):
    pass


def read(path, resolve=True) -> dict:
    """The payload as it is on disk. ``resolve`` puts attached recognition evidence back where it belongs."""
    path = Path(path)
    raw = path.read_bytes()
    for start, reader in FORMATS.items():
        if raw.startswith(start):
            return reader(raw)
    payload = json.loads(raw.decode("utf-8-sig"))
    if resolve and isinstance(payload.get(EVIDENCE), dict):
        folder = path.parent.parent if path.parent.name == "backup" else path.parent
        for field, ref in payload[EVIDENCE]["fields"].items():
            try:
                raw = gzip.decompress((folder / ref["file"]).read_bytes())
            except (OSError, EOFError) as error:
                raise DamagedEvidence(f"{field}: {error}") from error
            if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
                raise DamagedEvidence(f"{field}: 內容與摘要不符")
            owner = payload if field == "asr_evidence" else payload["generation_metadata"]
            owner[field] = json.loads(raw)
        del payload[EVIDENCE]
    return payload


def flatten(value, path="", into=None) -> dict:
    into = {} if into is None else into
    if isinstance(value, dict):
        if not value and path:
            into[path] = {}
        for key, item in value.items():
            flatten(item, f"{path}/{key}" if path else str(key), into)
    elif isinstance(value, list):
        name = path.rsplit("/", 1)[-1]
        key = IDENTITY.get(name)
        if key and value and all(isinstance(item, dict) and item.get(key) not in (None, "") for item in value):
            names = [str(item[key]) for item in value]
            into[path + "/#order"] = names
            count = {}
            for label, item in zip(names, value):
                count[label] = count.get(label, 0) + 1
                flatten(item, f"{path}/{label}" + (f"#{count[label]}" if count[label] > 1 else ""), into)
        elif not value:
            into[path] = []
        else:
            for index, item in enumerate(value):
                flatten(item, f"{path}/{index}", into)
    else:
        into[path] = value
    return into


def same(before, after) -> bool:
    if isinstance(before, bool) or isinstance(after, bool):
        return before is after
    if isinstance(before, float) and isinstance(after, float) and math.isnan(before) and math.isnan(after):
        return True
    if isinstance(before, (int, float)) and isinstance(after, (int, float)):
        return before == after                  # 52 and 52.0 are one number in JSON
    return type(before) is type(after) and before == after


def empty(value) -> bool:
    return value in (None, "", [], {}) and not isinstance(value, bool)


def _within(few, many) -> bool:
    rest = iter(many)
    return all(name in rest for name in few)


def compare(before: dict, after: dict) -> list[dict]:
    """Every value that is not the same in both tables."""
    rows = []
    for path in sorted(before.keys() | after.keys()):
        if path not in after:
            kind = "lost"
        elif path not in before:
            kind = "added"
        elif not same(before[path], after[path]):
            # A list that only gained items, the old ones still there and still in their order, has lost nothing.
            kind = "added" if path.endswith("/#order") and _within(before[path], after[path]) else "changed"
        else:
            continue
        rows.append(dict(path=path, area=area(path), kind=kind, before=before.get(path), after=after.get(path)))
    return rows


# What a save changes by design. Every rule says why; the report counts what each of them explained.
EXPLAINED = (
    ("存檔時間", lambda row: row["path"] == "updated_at"),
    ("空值沒有寫出或補成空值", lambda row: (row["kind"] == "lost" and empty(row["before"]))
        or (row["kind"] == "added" and empty(row["after"]))),
    ("這台電腦上找不到素材檔（離線標記）", lambda row: row["path"].startswith("media_pool/")
        and row["path"].endswith(("/offline", "/relink_state"))),
)


def explain(rows, extra=()) -> tuple[list[dict], dict]:
    """(differences nobody explained, how many each rule explained)."""
    open_, counted = [], {}
    for row in rows:
        for why, rule in (*EXPLAINED, *extra):
            if rule(row):
                counted[why] = counted.get(why, 0) + 1
                break
        else:
            open_.append(row)
    return open_, counted


def losses(rows) -> list[dict]:
    """Values that were there and are gone or different. Added values are no loss."""
    return [row for row in rows if row["kind"] != "added"]


def by_area(rows) -> dict:
    count = {}
    for row in rows:
        count[row["area"]] = count.get(row["area"], 0) + 1
    return dict(sorted(count.items(), key=lambda item: -item[1]))


def summary(payload: dict) -> dict:
    """A short description of a project: sizes, and one hash per area to tell at a glance which area moved."""
    table = flatten(payload)
    areas: dict[str, list] = {}
    for path, value in sorted(table.items()):
        if path != "updated_at":
            areas.setdefault(area(path), []).append([path, value])
    return dict(
        schema_version=payload.get("schema_version"), project_id=payload.get("project_id"),
        cues=len(payload.get("cues") or ()), characters=sum(len(cue["text"]) for cue in payload.get("cues") or ()),
        speakers=len(payload.get("speakers") or ()), media=len(payload.get("media_pool") or ()),
        video_clips=sum(len(track["clips"]) for track in payload.get("video_tracks") or ()),
        audio_clips=sum(len(track["clips"]) for track in payload.get("audio_tracks") or ()),
        history_nodes=len(((payload.get("studio_state") or {}).get(JOURNAL) or {}).get("nodes") or ()),
        values=len(table),
        areas={name: dict(values=len(rows), sha256=hashlib.sha256(
            json.dumps(rows, ensure_ascii=True, sort_keys=True).encode()).hexdigest()[:16])
            for name, rows in areas.items()})
