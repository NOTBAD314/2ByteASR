"""Every stage of the laboratory by name. ``python -m pmlab.stages [names]`` runs them and writes ``evidence/<name>.json``.

A stage prints how many trials ended how. It fails (exit 1) only when a trial could not be carried out: what the
versions do with a project is a result to be read, not an error of the run."""
from __future__ import annotations

import argparse
import json
import shutil
import time
from collections import Counter

from . import endurance, faults, generate, handover, matrix, sources
from .sources import LAB

EVIDENCE = LAB / "evidence"
STAGES = {}
EVERY = [name for name in generate.CASES if name != "never_opened"]
PAIR_CASES = ("single", "bilingual", "old_speakers", "old_history", "history", "tracks", "streams", "animation",
              "new_effects", "styles", "glossary", "ai_records", "attached_evidence", "unknown_maps", "extremes")


def stage(title):
    def add(work):
        STAGES[work.__name__] = (title, work)
        return work
    return add


@stage("同一版開啟再另存自己的工程")
def self_trip(bench):
    versions = sources.tags()
    bench.make(versions, EVERY)
    return matrix.spread(bench, versions, None, EVERY)


@stage("42 個舊版各自直升最新正式版")
def direct(bench):
    versions = sources.tags()
    bench.make(versions, EVERY)
    return matrix.spread(bench, versions, matrix.NEWEST, EVERY)


@stage("第一次在工作台打開辨識原稿")
def first_open(bench):
    versions = sources.tags()
    bench.make(versions, ["never_opened"])
    return matrix.spread(bench, versions, None, ["never_opened"])


@stage("一個工程依序經過全部 42 版")
def all_versions(bench):
    versions = sources.tags()
    bench.make(versions[:1], EVERY)
    return matrix.chain(bench, versions, EVERY)


@stage("經過每個次版本的最後一版")
def minors(bench):
    bench.make(matrix.MINORS[:1], EVERY)
    return matrix.chain(bench, matrix.MINORS, EVERY, "minors")


@stage("任兩版互開：每版寫、每版讀後再存")
def pairs(bench):
    bench.make(matrix.TURNS, PAIR_CASES)
    return matrix.pairs(bench, matrix.TURNS, matrix.TURNS, PAIR_CASES)


@stage("42 × 42：多軌工程互開")
def every_pair(bench):
    versions = sources.tags()
    bench.make(versions, ["tracks"])
    return matrix.pairs(bench, versions, versions, ["tracks"])


@stage("匯入舊工程後修改再存")
def edits(bench):
    cases = ("old_history", "glossary", "assets", "special_paths")
    versions = sources.tags()
    bench.make(versions, cases)
    return matrix.edits(bench, versions, cases=cases)


@stage("新版工程交給舊版修改，再回到最新版")
def there_and_back(bench):
    bench.make(("v1.3.1", "v1.2.3", "v0.9.8"), ("glossary", "old_history"))
    rows = []
    for first, middles in (("v1.3.1", matrix.TURNS[:-3]), ("v1.2.3", matrix.TURNS[:-5]), ("v0.9.8", matrix.TURNS[:6])):
        for case in ("glossary", "old_history"):
            rows += matrix.there_and_back(bench, first, middles, case=case)
    return rows


@stage("另存、打開、再另存 10 次")
def repeat(bench):
    cases = ("tracks", "ai_records", "animation", "bilingual", "history", "attached_evidence")
    bench.make(matrix.MINORS, cases)
    return matrix.repeat(bench, matrix.MINORS, cases)


@stage("各層的未知欄位")
def unknown(bench):
    bench.make(("v0.9.8",), ("tracks", "ai_records", "old_history"))
    return matrix.tampered(bench, matrix.MINORS, matrix.unknown_variants("v0.9.8"), "unknown")


@stage("重複 ID")
def duplicates(bench):
    bench.make(("v0.9.8",), ("tracks", "ai_records", "styles"))
    return matrix.tampered(bench, matrix.MINORS, matrix.duplicate_variants("v0.9.8"), "duplicates")


@stage("逐一缺少欄位")
def optional(bench):
    bench.make(("v0.9.8",), ("tracks", "ai_records"))
    return matrix.tampered(bench, ("v0.9.8", "v1.2.3", "v1.3.3"), matrix.optional_variants("v0.9.8"), "optional")


@stage("檔案編碼")
def encodings(bench):
    bench.make(("v0.6.5",), ("scripts",))
    return matrix.encodings(bench, matrix.MINORS)


@stage("只打開不儲存")
def open_only(bench):
    bench.make(matrix.MINORS, ("tracks",))
    return faults.open_only(bench, matrix.MINORS, matrix.MINORS)


@stage("升級前的原檔還在不在")
def backups(bench):
    bench.make(("v0.6.5", "v1.2.3"), ("old_history",))
    return faults.backups(bench, ("v0.6.5", "v1.2.3"), matrix.TURNS)


CUTS = (("v0.6.5", "v0.8.1"), ("v0.6.5", "v0.8.8"), ("v0.6.5", "v0.9.8"), ("v0.6.5", "v1.2.3"), ("v0.6.5", "v1.3.3"),
        ("v1.2.2", "v1.3.3"), ("v1.3.1", "v1.3.3"), ("v1.3.3", "v1.3.3"))


@stage("升級存檔在每一次磁碟操作前中斷")
def cut_off(bench):
    bench.make(sorted({writer for writer, _ in CUTS}), ("attached_evidence",))
    return faults.interrupted(bench, CUTS)


@stage("升級存檔在每一次磁碟操作時磁碟已滿")
def disk_full(bench):
    bench.make(sorted({writer for writer, _ in CUTS}), ("attached_evidence",))
    return faults.interrupted(bench, CUTS, how="full")


@stage("部分附件損壞")
def attachments(bench):
    bench.make(("v1.2.2", "v1.3.1", "v1.3.3"), ("attached_evidence",))
    return faults.attachments(bench, ("v1.2.2", "v1.3.1"), ("v1.2.2", "v1.2.3", "v1.3.1", "v1.3.3")) + \
        faults.attachments(bench, ("v1.3.3",), ("v1.3.2", "v1.3.3"))


@stage("自動存檔跨版本復原")
def autosaves(bench):
    bench.make(matrix.TURNS, ("old_speakers",))
    routes = [(name, name) for name in matrix.TURNS] + [(name, matrix.NEWEST) for name in matrix.TURNS[:-1]] + \
        [("v1.3.1", name) for name in matrix.TURNS[:-3]]
    return faults.autosaves(bench, routes, "old_speakers")


@stage("兩個程式先後存同一個檔案")
def two_writers(bench):
    bench.make(matrix.TURNS, ("old_history",))
    return faults.two_writers(bench, matrix.TURNS)


@stage("舊版改過之後，新版使用保存的撤銷歷史")
def history_conflicts(bench):
    bench.make(("v1.2.2", "v1.2.3", "v1.3.1"), ("old_history",))
    return faults.history_conflicts(bench, (
        ("v1.2.2", "v1.1.5", "v1.2.3"), ("v1.2.3", "v1.2.1", "v1.3.3"), ("v1.3.1", "v0.9.8", "v1.3.3"),
        ("v1.3.1", "v0.6.5", "v1.3.3"), ("v1.3.1", "v1.3.1", "v1.3.3")))


HARD = ("new_effects", "styles", "streams", "ai_records", "attached_evidence", "history")


@stage("降級副本：給舊版修改，再接回新版")
def carried(bench):
    bench.make((matrix.NEWEST,), HARD)
    return handover.carried(bench, matrix.TURNS[:-2], HARD)


@stage("升級前快照：原檔與附件之後還在不在")
def snapshots(bench):
    bench.make(("v0.6.5", "v1.2.3", "v1.3.1"), ("attached_evidence",))
    return handover.snapshots(bench, ("v0.6.5", "v1.2.3", "v1.3.1"), "attached_evidence")


@stage("每個歷史節點各自恢復成獨立工程")
def nodes(bench):
    bench.make(("v1.2.2", "v1.2.3", "v1.3.1", "v1.3.3"), ("old_history",))
    return handover.nodes(bench, ("v1.2.2", "v1.2.3", "v1.3.1", "v1.3.3"), "old_history")


@stage("反覆開啟、修改、儲存、換版本、撤銷重做")
def endure(bench):
    cases = ("old_history", "animation")
    bench.make(sorted({route[0] for route in endurance.ROUTES.values()}), cases)
    return endurance.run(bench, cases, seconds=OPTIONS["seconds"])


@stage("600 句字幕整段平移，工程檔大小")
def ripples(bench):
    versions = ("v1.2.1", "v1.2.2", "v1.3.1", "v1.3.3")
    bench.make(versions, ("many",))
    return endurance.ripples(bench, versions)


OPTIONS = {"seconds": 15.0}
_KEYS = ("lost", "added", "areas", "explained", "sizes", "original_untouched", "told", "stopped_at", "state", "field", "spare")


def grouped(rows):
    """The trials that ended alike, as one entry with one sample. The number of trials is kept."""
    groups = {}
    for row in rows:
        if "series" in row:                     # endurance: every row is a measurement of its own
            groups[len(groups)] = dict(row)
            continue
        where = "→".join(row[key] for key in ("writer", "between", "reader") if row.get(key))
        key = json.dumps([row.get("case"), row["outcome"], row.get("message", ""), row.get("told", ""), row.get("spare"),
                          row.get("field"), row.get("call"), row.get("foretold"), sorted((r["path"], r["kind"], r["after"]) for r in row.get("rows", ())
                                                                    )], ensure_ascii=False)
        if key not in groups:
            groups[key] = {name: value for name, value in row.items() if name not in ("writer", "between", "reader")}
            groups[key].update(trials=0, versions=[])
        groups[key]["trials"] += 1
        groups[key]["versions"].append(where)
    return list(groups.values())


def carry_out(name):
    title, work = STAGES[name]
    begin, bench = time.monotonic(), matrix.Bench()
    try:
        rows = work(bench)
    finally:
        shutil.rmtree(bench.folder, ignore_errors=True)
    seconds = round(time.monotonic() - begin, 1)
    count = Counter(row["outcome"] for row in rows)
    result = dict(stage=name, title=title, trials=len(rows), seconds=seconds, outcomes=dict(count.most_common()),
                  groups=grouped(rows))
    text = json.dumps(result, ensure_ascii=False, indent=1).replace(str(LAB), "<lab>")
    EVIDENCE.mkdir(exist_ok=True)
    (EVIDENCE / f"{name}.json").write_text(text + "\n", encoding="utf-8")
    print(f"{name:18s} {len(rows):5d} 次 {seconds:6.1f} 秒  {dict(count.most_common())}", flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stages", nargs="*", help="沒有指定就全部執行：" + "、".join(STAGES))
    parser.add_argument("--seconds", type=float, default=OPTIONS["seconds"], help="耐久測試每條路線的秒數")
    options = parser.parse_args()
    OPTIONS["seconds"] = options.seconds
    unknown_names = set(options.stages) - set(STAGES)
    if unknown_names:
        parser.error("沒有這個階段：" + "、".join(sorted(unknown_names)))
    for name in options.stages or STAGES:
        carry_out(name)


if __name__ == "__main__":
    main()
