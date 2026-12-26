"""把變異結果整理成分數、各模組表格與盲區清單。"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path

from . import model, targets

JUDGED = Path(__file__).with_name("judged.json")
TITLES = {model.KILLED: "殺死", model.SURVIVED: "存活", model.NO_COVERAGE: "無測試執行到", model.EQUIVALENT: "等價",
          model.INVALID: "無效", model.COMPILE_ERROR: "編譯失敗", model.ENVIRONMENT: "環境阻擋", model.UNSTABLE: "測試不穩定",
          model.TIMEOUT: "超時"}


def score(counts):
    """變異分數 = 殺死 / (殺死 + 存活 + 無測試)。超時、等價、無效、環境阻擋與不穩定都不進分母，也不算成功。"""
    valid = counts[model.KILLED] + counts[model.SURVIVED] + counts[model.NO_COVERAGE]
    return counts[model.KILLED] / valid if valid else None


def strength(counts):
    ran = counts[model.KILLED] + counts[model.SURVIVED]
    return counts[model.KILLED] / ran if ran else None


def percent(value):
    return "–" if value is None else f"{value:.1%}"


def collect(store):
    rows = [dict(row) for row in store.db.execute(
        "SELECT m.id, m.path, m.qualname, m.line, m.operator, m.category, m.grp, m.edits, r.status, r.killer, r.kind, r.detail,"
        " r.ran, r.planned, r.truncated, r.stage, r.seconds FROM mutants m JOIN results r USING(id) ORDER BY m.rank")]
    judged = load_judged()
    for row in rows:  # 人工判定行為相同的存活變異另列；不算殺死，也不算盲區
        reason = judged.get(row["id"], {}).get("reason")
        if reason and row["status"] == model.SURVIVED:
            row.update(status=model.EQUIVALENT, reason=reason)
    return rows


def load_judged():
    return json.loads(JUDGED.read_text("utf-8")) if JUDGED.exists() else {}


def judge(mutants, reason):
    """記下「看過了，使用者看不出差別」與理由。編號由原始碼內容算出，敘述改寫後判定自然失效。"""
    judged = load_judged()
    for mutant in mutants:
        judged[mutant.ident] = {"where": mutant.label, "reason": reason}
    JUDGED.write_text(json.dumps(dict(sorted(judged.items(), key=lambda row: row[1]["where"])), ensure_ascii=False, indent=1) + "\n", "utf-8")
    return len(judged)


def table(rows, key, title=lambda value: value):
    grouped = defaultdict(Counter)
    for row in rows:
        grouped[row[key]][row["status"]] += 1
    lines = ["| 項目 | 變異 | 殺死 | 存活 | 無測試 | 超時 | 其他 | 變異分數 | 只看有執行到的 |", "|---|--:|--:|--:|--:|--:|--:|--:|--:|"]
    order = sorted(grouped, key=lambda name: (score(grouped[name]) is None, score(grouped[name]) or 0))
    for name in order:
        c = grouped[name]
        main = (c[model.KILLED], c[model.SURVIVED], c[model.NO_COVERAGE], c[model.TIMEOUT])
        lines.append(f"| {title(name)} | {sum(c.values())} | " + " | ".join(map(str, main))
                     + f" | {sum(c.values()) - sum(main)} | {percent(score(c))} | {percent(strength(c))} |")
    return "\n".join(lines)


def write(store, impact, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    rows = collect(store)
    total = Counter(row["status"] for row in rows)
    kinds = Counter(row["kind"] for row in rows if row["status"] == model.KILLED)
    survivors = [row for row in rows if row["status"] in (model.SURVIVED, model.NO_COVERAGE)]
    weak = Counter((row["path"], row["qualname"]) for row in survivors)
    tried = Counter((row["path"], row["qualname"]) for row in rows if row["status"] in (model.KILLED, model.SURVIVED, model.NO_COVERAGE))
    lines = ["# 變異測試結果", "", f"變異分數 **{percent(score(total))}**；只看有測試執行到的程式碼 **{percent(strength(total))}**。", "",
             "| 分類 | 數量 |", "|---|--:|"]
    lines += [f"| {TITLES[status]} | {total[status]} |" for status in model.STATUSES]
    lines += ["", f"殺死的方式：斷言 {kinds['assert']}、例外 {kinds['exception']}、程序中止 {kinds['crash']}。", "",
              "## 各模組", "", table(rows, "grp", lambda key: targets.TITLES.get(key, key)), "",
              "## 各類錯誤", "", table(rows, "category"), "", "## 各檔案", "", table(rows, "path"), "",
              "## 漏掉最多的函式", "", "| 函式 | 漏掉 / 試過 |", "|---|--:|"]
    lines += [f"| `{path}` {name} | {count} / {tried[(path, name)]} |" for (path, name), count in weak.most_common(60)]
    (folder / "report.md").write_text("\n".join(lines) + "\n", "utf-8")
    with open(folder / "survivors.jsonl", "w", encoding="utf-8") as handle:
        for row in survivors:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return f"{sum(total.values())} mutants, score {percent(score(total))}, {len(survivors)} not caught: {folder}"
