"""The migration matrix: which version may open what another one wrote, and what is still there afterwards.

Every row is one project that really went through the versions it names. "It opened" is never a pass: the file that
came out is compared value by value with the file that went in (``digest.compare``)."""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from . import digest, generate, runner, sources, strategy

# The versions where a rule or a field changed, and the last patch of every minor line.
TURNS = ("v0.6.5", "v0.7.5", "v0.8.3", "v0.8.4", "v0.8.5", "v0.8.8", "v0.9.8", "v1.0.2", "v1.1.3", "v1.1.4", "v1.2.1",
         "v1.2.2", "v1.2.3", "v1.3.0", "v1.3.1", "v1.3.2", "v1.3.3")
MINORS = ("v0.6.5", "v0.7.5", "v0.8.8", "v0.9.8", "v1.0.2", "v1.1.5", "v1.2.3", "v1.3.3")
NEWEST = "v1.3.3"
# Records a newer version adds to an old project on its own. They take nothing away and are counted by name.
ADDED = (
    ("新版補寫的衍生記錄", lambda row: row["kind"] == "added" and re.search(
        r"/source_context_(basis|cues|identity)$|^generation_metadata/speaker_recovery_error$", row["path"])),
    ("新版才有的欄位，寫入預設值", lambda row: row["kind"] == "added" and row["path"].endswith("/latin_font_family")),
)


def short(value, limit=90):
    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[:limit] + f"…（{len(text)} 字元）"


def judge(before, after, extra=()) -> dict:
    """One answer for a pair of files. ``rows`` are samples, the counts are complete."""
    lanes = {track["id"] for track in after.get("audio_tracks", ()) if track.get("stream_ordinal", -1) >= 0}
    lanes -= {track["id"] for track in before.get("audio_tracks", ())}
    follower = ("0.8.4 起為第二條音訊串流補出的靜音跟隨音軌", lambda row: lanes and row["kind"] == "added" and (
        row["path"] == "audio_tracks/#order" or "/stream_lanes_for" in row["path"]
        or row["path"].startswith(tuple(f"audio_tracks/{name}/" for name in lanes))))
    open_, explained = digest.explain(digest.compare(digest.flatten(before), digest.flatten(after)),
                                      (*ADDED, follower, *extra))
    lost = digest.losses(open_)
    return dict(outcome="遺失或改變" if lost else "多出未說明的值" if open_ else "一致",
                lost=len(lost), added=len(open_) - len(lost), areas=digest.by_area(lost), explained=explained,
                rows=[dict(path=row["path"], area=row["area"], kind=row["kind"], before=short(row["before"]),
                           after=short(row["after"])) for row in (lost or open_)[:12]])


def refused(answer) -> dict:
    """The version said no. After it had opened the project that is worse: there is work in the window by then."""
    return dict(outcome={"save": "開啟後無法儲存", "edit": "開啟後無法編輯"}.get(answer.get("stage"), "拒絕開啟"), error=answer["error"],
                message=re.sub(r"\S*/runs/\S*/", "", answer["message"])[:300], lost=0, added=0, areas={},
                explained={}, rows=[])


class Bench:
    """Folders, projects made once, and copies of them for every trial."""

    def __init__(self, folder=None):
        self.folder = Path(folder) if folder else runner.sandbox("matrix")
        self.made: dict[tuple, Path] = {}

    def make(self, versions, cases):
        """Every case written by every version, in the folder that is copied for the trials."""
        def work(source):
            result = []
            with runner.Worker(source, self.folder / "made" / source.name) as version:
                for case in cases:
                    spec, steps, _ = generate.spec_for(case, source.name)
                    path = self.folder / "made" / source.name / case / f"{case}.2byteproj"
                    answer = version("create", spec=spec, steps=steps, raw=case in generate.RAW, path=str(path),
                                     home=str(self.folder / "made" / source.name / ".home"))
                    if not answer["ok"]:
                        raise RuntimeError(f"{source.name} 無法產生 {case}：{answer['message']}")
                    result.append(((source.name, case), path))
            return result
        for part in runner.each(sources.select(versions), work):
            self.made.update(part)

    def copy(self, writer, case, *into) -> Path:
        """A copy with everything beside it (attachments, backups): what a user hands to the next version."""
        source = self.made[writer, case]
        target = self.folder.joinpath("trials", *into)
        shutil.copytree(source.parent, target, dirs_exist_ok=True)
        return target / source.name


def pairs(bench, writers, readers, cases, edits=()):
    """Every writer's projects opened, edited and saved over by every reader."""
    def work(source):
        rows = []
        with runner.Worker(source, bench.folder) as version:
            for writer in writers:
                for case in cases:
                    path = bench.copy(writer, case, "pairs", writer, source.name, case)
                    before = digest.read(path)
                    foretold = strategy.forecast(digest.read(path, resolve=False), source.name)
                    answer = version("run", path=str(path), save=str(path), steps=list(edits),
                                     home=str(path.parent / ".home"))
                    row = refused(answer) if not answer["ok"] else judge(before, digest.read(path))
                    rows.append(dict(writer=writer, reader=source.name, case=case, **row,
                                     foretold=foretold == row["outcome"] or foretold))
                    shutil.rmtree(path.parent)
        return rows
    return [row for part in runner.each(sources.select(readers), work) for row in part]


def spread(bench, writers, reader, cases):
    """Every writer's projects opened and saved by one reader (or each by its own writer), several writers at a time."""
    def work(source):
        rows, by = [], sources.select([reader])[0] if reader else source
        with runner.Worker(by, bench.folder) as version:
            for case in cases:
                path = bench.copy(source.name, case, "spread", source.name, case)
                before = digest.read(path)
                answer = version("run", path=str(path), save=str(path), home=str(path.parent / ".home"))
                row = refused(answer) if not answer["ok"] else judge(before, digest.read(path))
                rows.append(dict(writer=source.name, reader=by.name, case=case, **row))
                shutil.rmtree(path.parent)
        return rows
    return [row for part in runner.each(sources.select(writers), work) for row in part]


def chain(bench, route, cases, name="chain", jobs=4):
    """One project handed on through every version of a route, saved by each, compared with what the first one wrote."""
    parts = [cases[number::jobs] for number in range(jobs)]
    return [row for part in runner.each(parts, lambda part: _chain(bench, route, part, name), jobs) for row in part]


def _chain(bench, route, cases, name):
    rows, paths = [], {case: bench.copy(route[0], case, name, case) for case in cases}
    first = {case: digest.read(path) for case, path in paths.items()}
    at = {case: "" for case in cases}
    for source in sources.select(route[1:]):
        with runner.Worker(source, bench.folder) as version:
            for case, path in paths.items():
                if at[case]:
                    continue
                answer = version("run", path=str(path), save=str(path), home=str(bench.folder / "trials" / name / ".home"))
                if not answer["ok"]:
                    at[case] = source.name
                    rows.append(dict(writer=route[0], reader=source.name, case=case, **refused(answer)))
    for case, path in paths.items():
        if not at[case]:
            rows.append(dict(writer=route[0], reader=route[-1], case=case, hops=len(route) - 1,
                             **judge(first[case], digest.read(path))))
    return rows


# ------------------------------------------------------------------------------------------- edits after an import

EDITS = [dict(do="text", cue="cue-0001", value="匯入後改過的字 ✎"), dict(do="time", cue="cue-0002", start=4_111, end=5_222),
         dict(do="translate", cue="cue-0000", value="匯入後補上的譯文"),
         dict(do="speaker", speaker="S01", value=dict(name="匯入後改名")), dict(do="delete", cue="cue-0003"),
         dict(do="insert", value=dict(id="cue-new", start_ms=50_000, end_ms=51_000, text="匯入後新增", speaker_id="S01",
                                  style_id="default")),
         dict(do="text", cue="cue-0004", value="這次會被撤銷"), dict(do="undo"),
         dict(do="undo"), dict(do="redo")]


def edited(payload):
    """``EDITS`` applied by this file and not by the product: what the user expects to find afterwards."""
    payload = json.loads(json.dumps(payload))
    cues = {cue["id"]: cue for cue in payload["cues"]}
    cues["cue-0001"]["text"] = EDITS[0]["value"]
    cues["cue-0002"].update(start_ms=4_111, end_ms=5_222)
    payload["generation_metadata"].setdefault("translations", {})["cue-0000"] = EDITS[2]["value"]
    next(row for row in payload["speakers"] if row["id"] == "S01")["name"] = "匯入後改名"
    payload["cues"] = [cue for cue in payload["cues"] if cue["id"] != "cue-0003"] + [dict(EDITS[5]["value"])]
    return payload


_TOUCHED = re.compile(r"/cue-(0000|0001|0002|0003|0004|new)(#[^/]*)?(/|$)|^generation_metadata/speaker_names/entries/S01")
EDIT_RECORDS = (
    ("編輯動作自己的記錄", lambda row: _TOUCHED.search(row["path"]) and not re.search(
        r"^cues/[^/]+/(text|start_ms|end_ms|speaker_id|style_id|id)$|/translations/", row["path"])),
    ("可撤銷歷史", lambda row: row["path"].startswith("studio_state/" + digest.JOURNAL)),
    ("雙語記錄容器", lambda row: row["kind"] == "added" and row["path"].startswith("generation_metadata/translation_records")),
    ("字幕來源封存的順序", lambda row: row["kind"] == "added" and row["path"].startswith("studio_state/caption_timeline")),
    ("人工文字清單", lambda row: row["kind"] == "added" and row["path"].startswith("studio_state/manual_caption_text")),
)


def edits(bench, writers, reader=NEWEST, cases=("old_history", "glossary", "assets", "special_paths")):
    rows, source = [], sources.select([reader])[0]

    def work(writer):
        mine = []
        with runner.Worker(source, bench.folder) as version:
            for case in cases:
                path = bench.copy(writer, case, "edits", writer, case)
                before = digest.read(path)
                answer = version("run", path=str(path), save=str(path), steps=EDITS, home=str(path.parent / ".home"))
                row = refused(answer) if not answer["ok"] else judge(edited(before), digest.read(path), EDIT_RECORDS)
                mine.append(dict(writer=writer, reader=reader, case=case, **row))
        return mine
    for part in runner.each(writers, work):
        rows += part
    return rows


def there_and_back(bench, first, middles, last=NEWEST, case="old_history"):
    """A project of a newer version edited by an older one and handed back: the older one's edits have to win."""
    def work(middle):
        path = bench.copy(first, case, "back", first, middle.name)
        home, before = str(path.parent / ".home"), digest.read(path)
        row = dict(writer=first, between=middle.name, reader=last, case=case)
        with runner.Worker(middle, bench.folder) as version:
            answer = version("run", path=str(path), save=str(path), steps=EDITS, home=home)
        if not answer["ok"]:
            return dict(row, **refused(answer), stopped_at=middle.name)
        with runner.Worker(sources.select([last])[0], bench.folder) as version:
            answer = version("run", path=str(path), save=str(path), dump=True, home=home)
        if not answer["ok"]:
            return dict(row, **refused(answer), stopped_at=last)
        return dict(row, **judge(edited(before), digest.read(path), EDIT_RECORDS))
    return runner.each(sources.select(middles), work)


def repeat(bench, versions, cases, times=10):
    """Save as, open the copy, save as again ... The second copy must already be the last one."""
    def work(source):
        rows = []
        with runner.Worker(source, bench.folder) as version:
            for case in cases:
                path, sizes = bench.copy(source.name, case, "repeat", source.name, case), []
                begin = digest.read(path)
                for turn in range(times):
                    after = path.with_name(f"copy-{turn}.2byteproj")
                    answer = version("run", path=str(path), save=str(after), home=str(path.parent / ".home"))
                    if not answer["ok"]:
                        rows.append(dict(writer=source.name, reader=source.name, case=case, **refused(answer)))
                        break
                    path = after
                    sizes.append(after.stat().st_size)
                else:
                    rows.append(dict(writer=source.name, reader=source.name, case=case, sizes=[sizes[0], sizes[-1]],
                                     **judge(begin, digest.read(path))))
        return rows
    return [row for part in runner.each(sources.select(versions), work) for row in part]


# ------------------------------------------------------------------------------------- files somebody else touched

def tampered(bench, readers, variants, name):
    """``variants``: (label, writer, case, change(payload) -> payload). One file each, never opened before.

    What the same version does to the same file without the change is found out first and is not blamed on it."""
    def work(source):
        rows, usual = [], {}
        with runner.Worker(source, bench.folder) as version:
            def through(path):
                before = digest.read(path)
                answer = version("run", path=str(path), save=str(path), home=str(path.parent / ".home"))
                return before, answer

            for number, (label, writer, case, change) in enumerate(variants):
                if (writer, case) not in usual:
                    path = bench.copy(writer, case, name, source.name, "usual", writer, case)
                    before, answer = through(path)
                    if not answer["ok"]:
                        raise RuntimeError(f"{source.name} 打不開沒有改動的 {writer} {case}：{answer['message']}")
                    usual[writer, case] = {(row["path"], row["kind"]) for row in digest.compare(
                        digest.flatten(before), digest.flatten(digest.read(path)))}
                path = bench.copy(writer, case, name, source.name, str(number))
                whole = digest.flatten(json.loads(path.read_text(encoding="utf-8")))
                payload = change(json.loads(path.read_text(encoding="utf-8")))
                path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
                raw = path.read_bytes()
                before, answer = through(path)
                if answer["ok"]:
                    gone = whole.keys() - digest.flatten(before).keys()
                    row = judge(before, digest.read(path), (
                        ("沒有改動的同一檔案也有的差異", lambda row: (row["path"], row["kind"]) in usual[writer, case]),
                        ("補回省略的欄位", lambda row: row["kind"] == "added" and row["path"] in gone)))
                else:
                    row = dict(refused(answer), original_untouched=path.read_bytes() == raw)
                rows.append(dict(writer=writer, reader=source.name, case=label, **row))
        return rows
    return [row for part in runner.each(sources.select(readers), work) for row in part]


def _at(payload, path):
    for part in path:
        payload = payload[part]
    return payload


UNKNOWN_PLACES = (
    ("最上層", "tracks", ()), ("media", "tracks", ("media",)), ("media_pool[0]", "tracks", ("media_pool", 0)),
    ("video_tracks[0]", "tracks", ("video_tracks", 0)), ("video_tracks[0].clips[0]", "tracks", ("video_tracks", 0, "clips", 0)),
    ("clip.transform", "tracks", ("video_tracks", 0, "clips", 0, "transform")),
    ("clip.effects", "tracks", ("video_tracks", 0, "clips", 0, "effects")),
    ("clip.effects.chromaKey", "tracks", ("video_tracks", 0, "clips", 0, "effects", "chromaKey")),
    ("audio_tracks[0]", "tracks", ("audio_tracks", 0)), ("audio_tracks[0].clips[0]", "tracks", ("audio_tracks", 0, "clips", 0)),
    ("av_track_groups[0]", "tracks", ("av_track_groups", 0)), ("cues[0]", "tracks", ("cues", 0)),
    ("cues[0].appearance_override", "tracks", ("cues", 0, "appearance_override")),
    ("speakers[0]", "tracks", ("speakers", 0)), ("styles[0]", "tracks", ("styles", 0)),
    ("studio_state", "tracks", ("studio_state",)), ("studio_state.clip_transitions[0]", "tracks", ("studio_state", "clip_transitions", 0)),
    ("generation_metadata", "tracks", ("generation_metadata",)), ("render_settings", "tracks", ("render_settings",)),
    ("effects", "tracks", ("effects",)), ("edit_sequence", "ai_records", ("edit_sequence",)),
    ("edit_sequence.markers[0]", "ai_records", ("edit_sequence", "markers", 0)),
    ("edit_sequence.segments[0]", "ai_records", ("edit_sequence", "segments", 0)),
    ("edit_sequence.clip_candidates[0]", "ai_records", ("edit_sequence", "clip_candidates", 0)),
    ("edit_history[0]", "old_history", ("edit_history", 0)),
)


def unknown_variants(writer):
    def put(path):
        def change(payload):
            _at(payload, path)["x_future"] = dict(value="未來版本的資料", number=1.5)
            return payload
        return change
    rows = [(f"未知欄位在 {label}", writer, case, put(path)) for label, case, path in UNKNOWN_PLACES]
    rows.append(("未知的混合模式名稱", writer, "tracks", lambda p: (
        _at(p, ("video_tracks", 0, "clips", 0, "effects")).update(blendMode="futureBlend"), p)[1]))
    rows.append(("schema_version = 2", writer, "tracks", lambda p: dict(p, schema_version=2)))
    return rows


DUPLICATES = (("字幕", "tracks", ("cues",)), ("說話人", "tracks", ("speakers",)), ("樣式", "styles", ("styles",)),
              ("素材", "tracks", ("media_pool",)), ("視訊軌", "tracks", ("video_tracks",)),
              ("視訊片段", "tracks", ("video_tracks", 0, "clips")), ("音訊片段", "tracks", ("audio_tracks", 0, "clips")),
              ("音訊軌", "tracks", ("audio_tracks",)), ("軌道分組", "tracks", ("av_track_groups",)),
              ("轉場", "tracks", ("studio_state", "clip_transitions")), ("標記", "ai_records", ("edit_sequence", "markers")),
              ("來源段落", "ai_records", ("edit_sequence", "segments")),
              ("精彩片段", "ai_records", ("edit_sequence", "clip_candidates")))


def duplicate_variants(writer):
    def twice(path):
        def change(payload):
            rows = _at(payload, path)
            rows.append(json.loads(json.dumps(rows[0])))
            return payload
        return change

    def other_text(payload):
        """Two captions with one id and different words: the case where dropping one loses a sentence."""
        payload["cues"].append(dict(payload["cues"][0], text="同一編號的另一句", start_ms=70_000, end_ms=71_000))
        return payload
    return [(f"重複 ID：{label}", writer, case, twice(path)) for label, case, path in DUPLICATES] + [
        ("重複 ID：兩句不同的字幕", writer, "tracks", other_text)]


def optional_variants(writer, case="tracks", more="ai_records"):
    """Every key left out once. A key the format needs is refused; any other must cost nothing but itself."""
    def without(path):
        def change(payload):
            del _at(payload, path[:-1])[path[-1]]
            return payload
        return change
    rows = [(f"缺少 {key}", writer, case, without((key,))) for key in (
        "media", "media_pool", "video_tracks", "audio_tracks", "av_track_groups", "cues", "speakers", "styles", "effects",
        "style_recipes", "generation_metadata", "asr_evidence", "glossary_ids", "edit_history", "render_settings",
        "report_path", "original_outputs", "studio_state", "edit_sequence", "project_id", "created_at", "updated_at",
        "schema_version")]
    places = dict(media=("media",), 素材=("media_pool", 0), 視訊軌=("video_tracks", 0), 視訊片段=("video_tracks", 0, "clips", 0),
                  變形=("video_tracks", 0, "clips", 0, "transform"), 音訊軌=("audio_tracks", 0),
                  音訊片段=("audio_tracks", 0, "clips", 0), 分組=("av_track_groups", 0), 字幕=("cues", 0),
                  說話人=("speakers", 0), 樣式=("styles", 0))
    fields = dict(media="display_name duration_ms fingerprint width height path",
                  素材="display_name fingerprint duration_ms video_metadata audio_metadata proxy_identity offline relink_state asset_id",
                  視訊軌="name enabled muted soloed locked z_index kind id",
                  視訊片段="source_in_ms source_out_ms timeline_in_ms timeline_out_ms playback_rate enabled audio_enabled transform effects id",
                  變形="position_x scale_x rotation opacity fit_mode", 音訊軌="name muted linked_video_track_id z_index id",
                  音訊片段="stream_index linked_video_clip_id link_group_id playback_rate gain_db id",
                  分組="video_track_id linked id audio_track_id",
                  字幕="speaker_id style_id original_text evidence_refs appearance_override transform text start_ms end_ms id",
                  說話人="name style_id color hidden is_host id", 樣式="font_family font_size outline_width font_weight id")
    for place, names in fields.items():
        rows += [(f"缺少 {place}.{name}", writer, case, without((*places[place], name))) for name in names.split()]
    for name in "version video_track_locked source_path source_duration_ms segments in_point_ms selected_segment_id".split():
        rows.append((f"缺少 edit_sequence.{name}", writer, more, without(("edit_sequence", name))))
    return rows


def encodings(bench, readers, writer="v0.6.5"):
    """The same project in the encodings other tools write."""
    def work(source):
        rows = []
        with runner.Worker(source, bench.folder) as version:
            for number, (label, encode) in enumerate(generate.ENCODINGS.items()):
                path = bench.copy(writer, "scripts", "encodings", source.name, str(number))
                text = path.read_text(encoding="utf-8")
                path.write_bytes(encode(text))
                raw = path.read_bytes()
                answer = version("run", path=str(path), save=str(path), home=str(path.parent / ".home"))
                row = judge(json.loads(text), digest.read(path)) if answer["ok"] else dict(
                    refused(answer), original_untouched=path.read_bytes() == raw)
                rows.append(dict(writer=writer, reader=source.name, case=label, **row))
        return rows
    return [row for part in runner.each(sources.select(readers), work) for row in part]
