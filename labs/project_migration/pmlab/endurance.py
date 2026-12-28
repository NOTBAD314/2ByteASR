"""The same project opened, edited, saved, handed to the next version, undone, redone and saved again, many times.

Every cycle ends in a state this file can write down on its own: an edit that stays, and one that is taken back. What
a cycle may add is therefore known, and so is what must never move: every time, every float, every style and every id."""
from __future__ import annotations

import json
import time

from . import digest, matrix, runner, sources

ROUTES = {
    # every version that can still read what the others write, handed on in a circle
    "同一版反覆（1.3.3）": ("v1.3.3",),
    "同一版反覆（1.2.3）": ("v1.2.3",),
    "無保存歷史的版本輪替（0.6.5 → 1.2.1）": ("v0.6.5", "v0.7.5", "v0.8.8", "v0.9.8", "v1.0.2", "v1.1.5", "v1.2.1"),
    "有保存歷史的版本輪替（1.2.2 → 1.3.1）": ("v1.2.2", "v1.2.3", "v1.3.0", "v1.3.1"),
    "新舊往返（1.3.1 ⇄ 1.0.2）": ("v1.3.1", "v1.0.2"),
    "新舊往返（1.3.3 ⇄ 1.3.2）": ("v1.3.3", "v1.3.2"),
}


def _compact(value) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def _measure(path):
    """Sizes as compact JSON: 0.9.6 stopped indenting, and that is no growth."""
    payload = digest.read(path, resolve=False)
    blobs = list(path.parent.glob("recognition_evidence.*"))
    journal = (payload.get("studio_state") or {}).get(digest.JOURNAL) or {}
    total, history = _compact(payload), _compact(journal)
    return dict(content=total - history, journal=history, nodes=len(journal.get("nodes") or ()),
                attachments=len(blobs), attachment_bytes=sum(blob.stat().st_size for blob in blobs),
                files=sum(1 for item in path.parent.iterdir() if item.is_file()),
                edit_history=len(payload.get("edit_history") or ()), cues=len(payload["cues"]),
                media=len(payload.get("media_pool") or ()))


def _records(text_id, translated_id, timed_id, payload):
    """What the two edits that stay may touch, by the ids of their captions. Everything else has to hold still.

    ``payload`` is the last state: a value an undone edit writes out for the first time has to repeat what the project
    says already, and is explained only then."""
    cue = next(cue for cue in payload["cues"] if cue["id"] == timed_id)
    clock = f"studio_state/caption_timeline/instances/{timed_id}/"
    repeated = {clock + "display_interval/0": cue["start_ms"], clock + "display_interval/1": cue["end_ms"],
                clock + "word_clock_offset_ms": 0,
                "edit_sequence/video_track_locked": next(t["locked"] for t in payload["video_tracks"] if t["id"] == "V1")}
    text = {text_id, text_id.split("#")[0]}
    return (
        ("這一輪改的字幕", lambda row: text & set(row["path"].split("/")) and not row["path"].endswith(("_ms", "/id"))),
        ("這一輪改的譯文", lambda row: translated_id in row["path"].split("/")
            and row["path"].startswith("generation_metadata/translation")),
        ("譯文修改清單（產品自己限制長度）", lambda row: row["path"].startswith("generation_metadata/translation_records/history")),
        ("雙語記錄容器", lambda row: row["kind"] == "added" and row["path"].startswith("generation_metadata/translation_records")),
        ("撤銷後第一次寫出、與工程其他欄位相同的值", lambda row: row["path"] in repeated
            and digest.same(repeated[row["path"]], row["after"])),
        ("可撤銷歷史", lambda row: row["path"].startswith("studio_state/" + digest.JOURNAL)),
    )


def cycle(bench, name, route, case, seconds=20.0, most=400):
    """Cycles until the time is up. Returns the growth and every value that moved without an edit asking for it."""
    path = bench.copy(route[0], case, "endurance", name, case)
    home, begin = str(path.parent / ".home"), digest.read(path)
    ids = [cue["id"] for cue in begin["cues"]]
    clip = next(clip["id"] for track in begin["video_tracks"] if not track.get("locked") for clip in track["clips"])
    workers = [runner.Worker(source, bench.folder) for source in sources.select(route)]
    turn, moved, stopped, refused, text, line = 0, [], "", 0, "", ""
    try:
        # The first save of a version may add its own defaults: what must hold is the state after one round of all.
        for worker in workers:
            answer = worker("run", path=str(path), save=str(path), home=home)
            if not answer["ok"]:
                return dict(route=name, case=case, turns=0, stopped=f"{worker.source.name}：{answer['message']}"[:200])
        settled, sizes = digest.flatten(digest.read(path)), [dict(_measure(path), turn=0)]
        first = digest.explain(digest.compare(digest.flatten(begin), settled), matrix.ADDED)[0]
        end = time.monotonic() + seconds
        while turn < most and time.monotonic() < end:
            worker = workers[turn % len(workers)]
            turn += 1
            text, line = f"第 {turn} 輪 ✎", f"第 {turn} 輪譯文"
            steps = [dict(do="checkout", back=1, saved_history=True, may_fail=True) if turn > 1 else dict(do="undo"),
                     dict(do="undo"),                                              # the last cycle's step, back and again
                     dict(do="text", cue=ids[1], value=text),                      # stays
                     dict(do="translate", cue=ids[2], value=line),                 # stays
                     dict(do="time", cue=ids[3], start=700_001 + turn, end=700_903 + turn), dict(do="undo"),
                     dict(do="clip", clip=clip, value={"transform.position_x": 0.1 * (turn % 49), "transform.rotation": 1 / 3}),
                     dict(do="undo"), dict(do="redo"), dict(do="undo")]
            answer = worker("run", path=str(path), save=str(path), steps=steps, home=home)
            if not answer["ok"]:
                stopped = f"第 {turn} 輪 {worker.source.name}：{answer['message']}"[:200]
                break
            refused += not answer["steps"][0]["ok"]
            if turn in (1, 2, 5) or turn % 10 == 0:
                sizes.append(dict(_measure(path), turn=turn))
        payload = digest.read(path)
        final = digest.flatten(payload)
    finally:
        for worker in workers:
            worker.close()
    if turn and not stopped:
        for key, want in ((f"cues/{ids[1]}/text", text), (f"generation_metadata/translations/{ids[2]}", line)):
            if final.get(key) != want:
                moved.append(dict(path=key, kind="wrong", before=want, after=matrix.short(final.get(key))))
    open_, explained = digest.explain(digest.compare(settled, final), _records(ids[1], ids[2], ids[3], payload))
    moved += [dict(path=row["path"], kind=row["kind"], before=matrix.short(row["before"]), after=matrix.short(row["after"]))
              for row in open_]
    last = _measure(path)
    return dict(route=name, versions=list(route), case=case, turns=turn, stopped=stopped,
                outcome="沒有漂移" if turn and not stopped and not moved else "有變動" if moved else "中途停止",
                first=len(digest.losses(first)), moved=moved[:12], moved_count=len(moved), explained=explained,
                undo_refused=refused, before=sizes[0], after=last,
                grown={key: last[key] - sizes[0][key] for key in last}, series=sizes)


def run(bench, cases=("old_history", "animation"), seconds=20.0):
    work = [(name, route, case) for name, route in ROUTES.items() for case in cases]
    return runner.each(work, lambda item: cycle(bench, *item, seconds=seconds))


def ripples(bench, versions=("v1.2.1", "v1.2.2", "v1.3.1", "v1.3.3"), times=6, case="many"):
    """The dearest ordinary edit: every caption moves. What stays in the file after ``times`` of them, each undone."""
    def work(source):
        path = bench.copy(source.name, case, "ripples", source.name)
        sizes = [dict(_measure(path), turn=0)]
        with runner.Worker(source, bench.folder) as version:
            for turn in range(1, times + 1):
                answer = version("run", path=str(path), save=str(path), home=str(path.parent / ".home"),
                                 steps=[dict(do="shift", by=40), dict(do="shift", by=-40)])
                if not answer["ok"]:
                    return dict(version=source.name, turns=turn, outcome="中途停止", stopped=answer["message"][:200])
                sizes.append(dict(_measure(path), turn=turn))
        return dict(version=source.name, turns=times, outcome="歷史持續增長" if sizes[-1]["journal"] > 2 * sizes[1]["journal"]
                    else "沒有增長", before=sizes[0], after=sizes[-1], series=sizes)
    return runner.each(sources.select(versions), work)
