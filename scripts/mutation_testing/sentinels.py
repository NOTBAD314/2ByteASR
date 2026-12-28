"""必殺清單：提交在倉庫裡的「已知抓得到」變異，用來確認重要測試沒有失去作用。

sentinels.json   由變異活動自動挑出，每一項記著當初殺死它的測試。
historical.json  人工重建的歷史錯誤，每一項附事故說明與指定測試。
兩者都用文字內容定位，不記行號；程式改寫到對不上時明確回報「失效」，不會默默略過。
"""
from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from . import model, operators, targets
from .sandbox import REPO

HERE = Path(__file__).resolve().parent
SENTINELS = HERE / "sentinels.json"
HISTORICAL = HERE / "historical.json"
COVERAGE_MAP = HERE / "coverage_map.json"


@dataclass
class Entry:
    name: str
    title: str
    paths: list
    tests: dict            # 測試 -> 秒數
    mutant: object = None  # 找不到原本的程式碼時為 None
    problem: str = ""
    historical: bool = False


def read(path, default):
    return json.loads(path.read_text("utf-8")) if path.exists() else default


def load():
    return read(SENTINELS, {"sentinels": []})["sentinels"]


def locate(rows, repo=REPO):
    """把清單對應到目前的原始碼。"""
    by_path, entries = defaultdict(list), []
    for row in rows:
        by_path[row["path"]].append(row)
    for path, items in by_path.items():
        found = {}
        if (repo / path).is_file():
            wanted = {row["id"] for row in items}
            found = {m.ident: m for m in operators.generate(path, (repo / path).read_bytes()) if m.ident in wanted}
        for row in items:
            mutant = found.get(row["id"])
            if mutant is not None:
                mutant.group = row.get("group", "")
            entries.append(Entry(row["id"], f"{path} {row['qualname']} [{row['operator']}] {row['old']} -> {row['new']}",
                                 [path], row["tests"], mutant,
                                 "" if mutant else "the mutated statement is no longer in this function"))
    return entries


def locate_historical(rows=None, repo=REPO):
    entries = []
    for row in rows if rows is not None else read(HISTORICAL, {"historical": []})["historical"]:
        edits, problem = [], ""
        for edit in row["edits"]:
            path = repo / edit["path"]
            source = path.read_bytes() if path.is_file() else b""
            old = edit["old"].encode("utf-8")
            begin = 0
            if edit.get("after"):  # 同樣的文字出現多次時，從這段文字之後開始找
                begin = source.find(edit["after"].encode("utf-8"))
            position = source.find(old, begin) if begin >= 0 else -1
            unique = edit.get("after") or source.count(old) == 1
            if position < 0 or not unique:
                problem = f"{edit['path']} no longer contains the expected code exactly once"
                break
            edits.append(model.Edit(edit["path"], position, position + len(old), edit["old"], edit["new"]))
        mutant = None
        if not problem:
            source = (repo / edits[0].path).read_bytes()
            line = source[:edits[0].start].count(b"\n") + 1
            mutant = model.Mutant(edits[0].path, row["name"], line, "historical", row.get("category", "historical"), edits,
                                  hot=False, group=row.get("group", ""), ident="hist-" + row["name"])
            mutant.lines = sorted({(repo / e.path).read_bytes()[:e.start].count(b"\n") + 1
                                   for e in edits if e.path == edits[0].path})
        entries.append(Entry(row["name"], row["title"], sorted({e["path"] for e in row["edits"]}), row.get("tests", {}),
                             mutant, problem, True))
    return entries


def pick(rows, seconds, per_file, refused=()):
    """每個檔案挑幾個不同類別、由斷言殺死、測試又快的變異；``refused`` 是試過而不能用的。"""
    chosen, used = defaultdict(list), defaultdict(set)
    for unique in (True, False):  # 先讓每個類別、每個函式各出現一次，再補滿
        for row in rows:
            path = row["path"]
            if (len(chosen[path]) >= per_file or row["id"] in refused
                    or row["killer"] not in seconds or seconds[row["killer"]] > 5):
                continue
            key = (row["category"], row["qualname"])
            if row["id"] in used[path] or unique and (key[0] in used[path] or key[1] in used[path]):
                continue
            used[path].update((row["id"], *key))
            edit = json.loads(row["edits"])[0]
            chosen[path].append({
                "id": row["id"], "path": path, "qualname": row["qualname"], "operator": row["operator"],
                "category": row["category"], "group": row["grp"], "old": model.short(edit["old"], 120),
                "new": model.short(edit["new"], 120), "tests": {row["killer"]: round(max(0.05, seconds[row["killer"]]), 2)}})
    return [item for path in sorted(chosen) for item in chosen[path]]


def proven(choose, run, times=2):
    """只留下「單獨跑那一個測試、連續幾次都在時限內抓得到」的；其餘換成下一個候選，直到全部確認過。

    活動裡抓到，不代表關卡裡也抓得到：有的要整檔一起跑才失敗，有的要等半分鐘才失敗，有的時好時壞。
    這種項目留在清單裡，沒有人改壞任何東西，關卡也會失敗。回傳（清單，換掉的編號）。"""
    good, refused = set(), set()
    while True:
        listed = choose(refused)
        waiting = [item for item in listed if item["id"] not in good]
        if not waiting:
            return listed, refused
        for _ in range(times):
            caught = run(waiting)
            refused.update(item["id"] for item in waiting if item["id"] not in caught)
            waiting = [item for item in waiting if item["id"] in caught]
        good.update(item["id"] for item in waiting)


def refresh(context, args, say):
    """由變異活動的結果挑出必殺清單，逐一重放確認後寫檔；另寫測試與原始碼的關聯圖。"""
    from . import gate
    store, impact = context.store(), context.impact()
    seconds = impact.stable_tests()
    rows = store.db.execute(
        "SELECT m.*, r.killer, r.kind FROM mutants m JOIN results r USING(id) WHERE r.status='killed' AND r.kind='assert'"
        " AND r.killer<>'' ORDER BY m.rank").fetchall()

    def run(items):
        results = gate.run_entries(context, locate(items), "sentinels", say)
        return {name for name, row in results.items() if row["status"] == model.KILLED}

    listed, refused = proven(lambda known: pick(rows, seconds, args.per_file, known), run)
    dump(SENTINELS, "sentinels", listed)
    say(f"{SENTINELS.name}: {len(listed)} sentinels in {len({item['path'] for item in listed})} files;"
        f" {len(refused)} candidates left out because their test alone did not catch them twice in a row")
    write_coverage_map(impact, say)
    return 0


def still_in_product(paths=None):
    """正式產品裡還沒修好的歷史問題：沒有東西可以變異，由標記為已知缺陷（xfail strict）的測試看著。"""
    rows = read(HISTORICAL, {}).get("still_in_product", [])
    return [row for row in rows if paths is None or set(paths) & set(row["paths"])]


def dump(path, key, rows, **more):
    """一項一行，合併衝突容易處理。"""
    parts = [f'"{name}": [\n' + ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in items) + "\n]"
             for name, items in {key: rows, **more}.items()]
    path.write_text('{"version": 1, ' + ", ".join(parts) + "}\n", "utf-8", newline="\n")


def write_coverage_map(impact, say, limit=16):
    from .campaign import Selector
    selector = Selector(impact)
    known = impact.paths()
    groups = targets.assign(known)
    good = {name.split("::", 1)[0] for name in selector.stable}
    table = {}
    for path in sorted(groups):
        ranked = [file for file in sorted(selector.file_rank(path), key=selector.file_rank(path).get) if file in good]
        table[path] = ranked[:limit]
    body = ",\n".join(f"  {json.dumps(path)}: {json.dumps(files)}" for path, files in table.items())
    COVERAGE_MAP.write_text("{\n%s\n}\n" % body, "utf-8", newline="\n")
    say(f"{COVERAGE_MAP.name}: {len(table)} source files")
