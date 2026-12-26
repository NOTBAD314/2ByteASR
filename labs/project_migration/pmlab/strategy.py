"""Section four of the task as code that can be tried: what may be done with a project before another version gets it.

Nothing here is part of the product. It reads and writes plain schema 1 files and is held against the real versions by
the stages ``pairs`` (is the forecast right?), ``carried`` (does a lowered copy come back whole?), ``snapshots`` and
``nodes``.

    python -m pmlab.strategy needs   <project>              which released versions open it, and what each would drop
    python -m pmlab.strategy lower   <project> v1.0.2 <new> a copy for an older version, with what it cannot hold packed in
    python -m pmlab.strategy restore <project> <new>        after the older version saved that copy: put it back
    python -m pmlab.strategy snapshot <project> <folder>    a copy with its attachments that no later save touches"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
from pathlib import Path

from . import digest
from .sources import _TAG

CARRIED = "carried_from_newer_v1"               # studio_state keeps keys it does not know in all 42 versions
FIRST_BLENDS = {"normal", "screen", "multiply", "overlay", "softLight", "addition"}      # normalize_clip_effects, ≤ 1.2.3
CANDIDATE = ("boundary_refs", "clip_reason", "event_summary", "evidence", "key_moment_ms", "key_moment_ref", "range_status",
             "source_duration_ms", "source_path", "user_adjusted", "user_confirmed")
NOTHING = (None, "", [], {}, False)


def number(version):
    return tuple(map(int, _TAG.match(version).groups()))


def records(payload):
    """(place, id, record) of everything that has shown a difference between versions."""
    for name in ("styles", "speakers", "audio_tracks"):
        for row in payload.get(name) or ():
            yield name, row["id"], row
    for track in payload.get("video_tracks") or ():
        for clip in track.get("clips") or ():
            yield "video_clips", clip["id"], clip
    for row in (payload.get("edit_sequence") or {}).get("clip_candidates") or ():
        yield "clip_candidates", row["id"], row


def features(payload) -> list[dict]:
    """What in this file is newer than 0.6.5: since when it is understood, and what an older version does with it.

    ``refuses`` - the older version does not open the project. ``drops`` - it opens it, and its next save is without."""
    found = []

    def add(name, since, does, place="", row_id="", key="", value=None):
        found.append(dict(name=name, since=since, does=does, place=place, id=row_id, key=key, value=value))
    for place, row_id, row in records(payload):
        if place == "styles" and "latin_font_family" in row:
            add("英文字型欄位", "v1.3.2", "refuses", place, row_id, "latin_font_family", row["latin_font_family"])
        elif place == "speakers":
            for key in ("name_color", "name_font", "name_bold"):
                if key in row:
                    add("說話人名牌樣式", "v1.1.4", "refuses", place, row_id, key, row[key])
        elif place == "audio_tracks" and "stream_ordinal" in row:
            add("多音訊串流", "v0.8.4", "refuses", place, row_id, "stream_ordinal", row["stream_ordinal"])
        elif place == "video_clips":
            blend = (row.get("effects") or {}).get("blendMode")
            if isinstance(blend, str) and blend not in FIRST_BLENDS:
                add("新的混合模式", "v1.3.0", "drops", place, row_id, "effects.blendMode", blend)
        elif place == "clip_candidates":
            for key in CANDIDATE:
                if row.get(key) not in NOTHING:
                    add("精彩片段的依據與確認狀態", "v0.8.5", "drops", place, row_id, key, row[key])
    return found


def external(payload):
    """The recognition evidence that lives in files beside the project (since 1.2.2): the files, or []."""
    return [ref["file"] for ref in ((payload.get(digest.EVIDENCE) or {}).get("fields") or {}).values()]


def reread(payload):
    """AI candidates written before 0.8.5 have no ``range_status``: from 0.8.5 on they count as not confirmed, and their
    grade and recommended range are replaced when the project is opened. This is a loss on the way *up*."""
    return [row["id"] for row in (payload.get("edit_sequence") or {}).get("clip_candidates") or ()
            if (row.get("origin") or "ai") != "manual" and "range_status" not in row]


def forecast(raw_payload, version) -> str:
    """What ``version`` does with this file: "拒絕開啟", "遺失或改變" or "一致". ``raw_payload`` has its references unresolved."""
    ours = number(version)
    newer = [row["does"] for row in features(raw_payload) if number(row["since"]) > ours]
    if external(raw_payload) and ours < (1, 2, 2):
        newer.append("refuses" if ours >= (0, 8, 3) else "drops")
    if reread(raw_payload) and ours >= (0, 8, 5):
        newer.append("drops")
    return "拒絕開啟" if "refuses" in newer else "遺失或改變" if newer else "一致"


def _fingerprint(payload):
    """Of all a saved undo step can point at. A step is only safe on the very content it was recorded on."""
    content = {key: value for key, value in payload.items() if key not in ("updated_at", "studio_state")}
    content["studio_state"] = {key: value for key, value in (payload.get("studio_state") or {}).items()
                               if key not in (digest.JOURNAL, CARRIED)}
    text = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def lower(payload, version) -> dict:
    """A copy that ``version`` opens. ``payload`` has its evidence resolved: older versions keep it inside the project.

    What the older version refuses is taken out, what it would drop stays in, and both are packed whole."""
    payload, packed = json.loads(json.dumps(payload)), []
    by = {(place, row_id): row for place, row_id, row in records(payload)}
    for item in features(payload):
        if number(item["since"]) <= number(version):
            continue
        row, left = by[item["place"], item["id"]], None
        if item["does"] == "refuses":
            row.pop(item["key"])
        elif item["key"] == "effects.blendMode":
            left = row["effects"]["blendMode"] = "normal"
        packed.append({key: item[key] for key in ("place", "id", "key", "value")} | {"left": left})
    state = payload.setdefault("studio_state", {})
    history = state.pop(digest.JOURNAL, None)
    state[CARRIED] = dict(version=1, rows=packed, history=history, on=_fingerprint(payload))
    return payload


def restore(payload) -> tuple[dict, list[str]]:
    """Takes the pack out again. A record that is gone, or that the older version changed, is left as it is now.

    Returns the project and what could not go back, in words. The undo history only goes back on the content it was
    recorded on; otherwise it stays packed (nothing points at it, so it can do no harm, and nothing is thrown away)."""
    payload, told = json.loads(json.dumps(payload)), []
    state = payload.get("studio_state") or {}
    pack = state.pop(CARRIED, None)
    if not pack:
        return payload, ["這個工程沒有打包過的新版資料"]
    unchanged = _fingerprint(payload) == pack["on"]
    by = {(place, row_id): row for place, row_id, row in records(payload)}
    for item in pack["rows"]:
        row, name = by.get((item["place"], item["id"])), f"{item['place']}/{item['id']}/{item['key']}"
        if row is None:
            told.append(f"{name}：舊版已刪除這一筆")
        elif item["key"] == "effects.blendMode":
            if (row.get("effects") or {}).get("blendMode") in (None, item["left"]):
                row.setdefault("effects", {})["blendMode"] = item["value"]
            else:
                told.append(f"{name}：舊版改過混合模式，保留舊版的選擇")
        elif row.get(item["key"]) in NOTHING:
            row[item["key"]] = item["value"]
        elif row[item["key"]] != item["value"]:
            told.append(f"{name}：舊版寫了別的值，保留現在的值")
    if pack["history"] is not None:
        if unchanged:
            state[digest.JOURNAL] = pack["history"]
        else:
            state[CARRIED] = dict(version=1, rows=[], history=pack["history"], on=pack["on"])
            told.append("撤銷歷史：內容在舊版改過，歷史已封存，沒有接回")
    return payload, told


def write(payload, path):
    path = Path(path)
    if path.exists():
        raise FileExistsError(f"不覆寫已有的檔案：{path}")
    path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return path


def snapshot(path, folder) -> Path:
    """The project and its attachments under their own SHA-256, checked after writing. A second call changes nothing."""
    path, folder = Path(path), Path(folder)
    parts = {path.name: path.read_bytes()}
    for name in external(digest.read(path, resolve=False)):
        parts[name] = (path.parent / name).read_bytes()
    names = {name: hashlib.sha256(raw).hexdigest() for name, raw in parts.items()}
    key = hashlib.sha256(json.dumps(names, sort_keys=True).encode()).hexdigest()[:16]
    target = folder / f"{path.stem}.{key}"
    if not target.is_dir():
        beside = folder / f".{path.stem}.{key}.{os.getpid()}.tmp"
        for name, raw in parts.items():
            part = beside / name
            part.parent.mkdir(parents=True, exist_ok=True)
            part.write_bytes(raw)
        (beside / "SHA256.json").write_text(json.dumps(names, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(beside, target)              # whole or not there at all
    for name, want in json.loads((target / "SHA256.json").read_text(encoding="utf-8")).items():
        if hashlib.sha256((target / name).read_bytes()).hexdigest() != want:
            raise ValueError(f"快照已損壞：{target / name}")
    return target / path.name


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("do", choices=("needs", "lower", "restore", "snapshot"))
    parser.add_argument("project", type=Path)
    parser.add_argument("rest", nargs="*")
    options = parser.parse_args()
    if options.do == "needs":
        from . import sources
        raw = digest.read(options.project, resolve=False)
        for item in sorted({(row["since"], row["name"], row["does"]) for row in features(raw)}):
            print(f"  {item[0]} 起  {item[1]}  更舊的版本：{'拒絕開啟' if item[2] == 'refuses' else '打開後存檔會丟掉'}")
        if external(raw):
            print("  v1.2.2 起  外部辨識附件  0.8.3–1.2.1：拒絕開啟；更舊：打開後存檔會丟掉")
        if reread(raw):
            print("  舊版的 AI 推薦片段  0.8.5 起打開會改成「待确认」並清空推薦範圍")
        for name in sources.tags():
            print(f"  {name:8s}{forecast(raw, name)}")
    elif options.do == "lower":
        print(write(lower(digest.read(options.project), options.rest[0]), options.rest[1]))
    elif options.do == "restore":
        payload, told = restore(digest.read(options.project))
        print(write(payload, options.rest[0]), *told, sep="\n  ")
    else:
        print(snapshot(options.project, options.rest[0]))


if __name__ == "__main__":
    main()
