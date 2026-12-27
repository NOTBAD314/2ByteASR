"""``MATRIX.md`` out of ``evidence/*.json``. No number in it is written by hand. ``python -m pmlab.report``"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict

from . import generate, matrix, stages
from .sources import LAB

SIGNS = {"一致": "✓", "遺失或改變": "△", "多出未說明的值": "＋"}


def load(name):
    return json.loads((stages.EVIDENCE / f"{name}.json").read_text(encoding="utf-8"))


def table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head),
            *("| " + " | ".join(str(cell).replace("|", "\\|").replace("\n", " ") for cell in row) + " |" for row in rows), ""]


def cells(name):
    """(first version, last version) -> outcome of every trial between them, with the case."""
    found = defaultdict(list)
    for group in load(name)["groups"]:
        for where in group["versions"]:
            route = where.split("→")
            found[route[0], route[-1]].append((group["case"], group["outcome"], group))
    return found


def sign(trials):
    count = Counter("✗" if outcome not in SIGNS else SIGNS[outcome] for _, outcome, _ in trials)
    bad = [f"{mark}{count[mark]}" for mark in "✗△＋" if count[mark]]
    return " ".join(bad) or "✓"


def grid(found, versions):
    names = [name.lstrip("v") for name in versions]
    return table(["寫入 ＼ 讀取", *names], [
        [f"**{writer.lstrip('v')}**", *(sign(found[writer, reader]) for reader in versions)] for writer in versions])


def spans(names, order):
    """v0.6.5, v0.7.0, v0.7.1 -> 0.6.5–0.7.1, along the versions that were tried."""
    at, parts = sorted({order.index(name) for name in names}), []
    for number in at:
        if parts and parts[-1][1] == number - 1:
            parts[-1][1] = number
        else:
            parts.append([number, number])
    return "、".join(order[a].lstrip("v") + (f"–{order[b].lstrip('v')}" if b > a else "") for a, b in parts)


def why(group):
    if group.get("message"):
        return re.sub(r"CRC check failed .*", "CRC check failed", group["message"])[:110]
    seen = list(dict.fromkeys(next((part for part in reversed(row["path"].split("/")) if not part.isdigit()), "")
                              for row in group.get("rows", ())))
    return "、".join(f"`{name}`" for name in seen[:5]) + ("…" if len(seen) > 5 else "")


def write():
    names = list(stages.STAGES)
    lines = ["# 跨版本相容矩陣", "", "由 `python -m pmlab.report` 從 `evidence/*.json` 產生，請勿手改。每一次都是真正的歷史版本打開、"
             "儲存檔案後，與原檔逐欄比較的結果。版本範圍（如 1.2.2–1.3.1）只指該階段實際測過的版本。", "", "## 全部測試", ""]
    lines += table(["階段", "內容", "次數", "結果"], [
        [f"`{name}`", data["title"], data["trials"], "、".join(f"{key} {value}" for key, value in data["outcomes"].items())]
        for name, data in ((name, load(name)) for name in names)])
    lines += [f"合計 {sum(load(name)['trials'] for name in names)} 次。", ""]

    order = list(matrix.TURNS)
    lines += ["## 任兩版互開（17 × 17 版，每格 15 種工程）", "",
              "列是寫檔的版本，欄是打開後再存檔的版本。✓＝15 種全部一致；✗n＝n 種拒絕開啟（檔案沒有改動）；"
              "△n＝n 種打開了，但存檔後有資料遺失或改變。對角線右上是升級，左下是把新工程交給舊版。", ""]
    found = cells("pairs")
    lines += grid(found, order)
    lines += ["### 為什麼", ""]
    causes = defaultdict(lambda: [set(), set(), set(), 0])
    for (writer, reader), trials in found.items():
        for case, outcome, group in trials:
            if outcome != "一致":
                row = causes[outcome, why(group)]
                row[0].add(writer), row[1].add(reader), row[2].add(case)
                row[3] += 1
    lines += table(["結果", "寫檔版本", "讀檔版本", "工程", "次數", "欄位或訊息"], [
        [outcome, spans(row[0], order), spans(row[1], order), "、".join(sorted(row[2])), row[3], reason]
        for (outcome, reason), row in sorted(causes.items(), key=lambda item: -item[1][3])])

    every = [name for name in dict.fromkeys(writer for writer, _ in cells("every_pair"))]
    lines += ["## 全部 42 版互開（多軌工程）", ""]
    odd = defaultdict(set)
    for (writer, reader), trials in cells("every_pair").items():
        for _, outcome, group in trials:
            odd[outcome, why(group)].add((writer, reader))
    lines += table(["結果", "寫檔版本", "讀檔版本", "組合數", "說明"], [
        [outcome, spans({a for a, _ in rows}, every), spans({b for _, b in rows}, every), len(rows), reason if outcome != "一致" else ""]
        for (outcome, reason), rows in odd.items()])

    lines += ["## 升級：42 版各自直升 1.3.3", ""]
    direct, by = cells("direct"), defaultdict(lambda: defaultdict(set))
    for (writer, _), trials in direct.items():
        for case, outcome, group in trials:
            by[case][outcome, "" if outcome == "一致" else why(group)].add(writer)
    lines += table(["工程", "內容", "結果"], [
        [f"`{case}`", generate.CASES[case][0], "；".join(
            f"{outcome}：{spans(writers, every)}" + (f"（{reason}）" if reason else "") for (outcome, reason), writers in rows.items())]
        for case, rows in sorted(by.items(), key=lambda item: list(generate.CASES).index(item[0]))])

    for name, head in (("unknown", "未知欄位"), ("duplicates", "重複 ID"), ("optional", "缺少欄位"), ("encodings", "檔案編碼")):
        data, rows = load(name), []
        tried = [version for version in every if any(where.endswith("→" + version) for group in data["groups"]
                                                     for where in group["versions"])]
        for group in data["groups"]:
            if name == "optional" and group["outcome"] == "一致":
                continue
            readers = [where.split("→")[-1] for where in group["versions"]]
            rows.append([group["case"], group["outcome"], spans(readers, tried), why(group) if group["outcome"] != "一致" else ""])
        note = f"其餘 {data['outcomes']['一致']} 次缺少後以預設值補回，沒有其他改變。" if name == "optional" else ""
        lines += [f"## {head}", "", *([note, ""] if note else []), *table(["情況", "結果", "讀檔版本", "說明"], rows)]

    lines += ["## 附件損壞", ""]
    rows = defaultdict(set)
    for group in load("attachments")["groups"]:
        for where in group["versions"]:
            rows[group["case"], "有" if group["spare"] else "沒有", group["outcome"], why(group)].add(where.split("→")[-1])
    lines += table(["附件", "旁邊有完整 .bak", "結果", "讀檔版本", "訊息"], [
        [case, spare, outcome, spans(readers, ["v1.2.2", "v1.2.3", "v1.3.1", "v1.3.2", "v1.3.3"]), message] for (case, spare, outcome, message), readers in rows.items()])

    lines += ["## 存檔中斷與磁碟已滿", ""]
    rows = []
    for name in ("cut_off", "disk_full"):
        data, state = load(name), Counter()
        for group in data["groups"]:
            state[group["state"]] += group["trials"]
        rows.append([data["title"], data["trials"], "、".join(f"{key} {value}" for key, value in state.items()),
                     "、".join(f"{key} {value}" for key, value in data["outcomes"].items())])
    lines += table(["情況", "次數", "主檔的內容", "結果"], rows)

    lines += ["## 原檔、兩個程式、自動存檔、撤銷歷史、策略原型", ""]
    rows = []
    for name in ("backups", "two_writers", "autosaves", "history_conflicts", "there_and_back", "carried", "snapshots", "nodes"):
        data, merged = load(name), defaultdict(lambda: [set(), 0, ""])
        for group in data["groups"]:
            row = merged[group["case"] if name == "history_conflicts" else "", group["outcome"]]
            row[0].update(group["versions"])
            row[1] += group["trials"]
            row[2] = row[2] or group.get("told") or (why(group) if group["outcome"] != "一致" else "")
        for (case, outcome), (where, trials, told) in merged.items():
            last = [route.split("→")[-1] if name != "carried" else route.split("→")[1] for route in where]
            rows.append([data["title"] + (f"：{case}" if case else ""), outcome, trials, spans(last, order), told])
    lines += table(["階段", "結果", "次數", "版本", "訊息或欄位"], rows)

    lines += ["## 長期反覆", ""]
    lines += table(["路線", "工程", "輪數", "漂移的值", "歷史拒絕撤銷（舊版改過）", "內容 位元組", "歷史 位元組", "歷史節點"], [
        [row["route"], row["case"], row["turns"], row["moved_count"], row["undo_refused"],
         f"{row['before']['content']} → {row['after']['content']}", f"{row['before']['journal']} → {row['after']['journal']}",
         f"{row['before']['nodes']} → {row['after']['nodes']}"] for row in load("endure")["groups"]])
    lines += ["600 句字幕整段平移再撤銷，每輪存檔一次：", ""]
    lines += table(["版本", "輪數", "內容 位元組", "歷史 位元組", "歷史／內容"], [
        [row["version"].lstrip("v"), row["turns"], row["after"]["content"], row["after"]["journal"],
         f"{row['after']['journal'] / row['after']['content']:.1f}"] for row in load("ripples")["groups"]])
    (LAB / "MATRIX.md").write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(LAB / "MATRIX.md", sum(load(name)["trials"] for name in names))


if __name__ == "__main__":
    write()
