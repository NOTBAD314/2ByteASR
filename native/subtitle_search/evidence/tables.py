"""Prints the tables of REPORT.md from the measurements, so that no number is copied by hand.

    python evidence/tables.py > evidence/TABLES.md
"""
import json
from pathlib import Path

HERE = Path(__file__).parent
sizes = json.loads((HERE / "bench.json").read_text("utf-8"))["sizes"]
NAMES = {"engine": "**本原型**", "sqlite-trigram": "SQLite FTS5 trigram", "sqlite-bigram": "SQLite FTS5 兩字詞", "tantivy-bigram": "Tantivy 兩字詞",
         "character-index": "單字倒排索引", "parallel-scan": "Rust 四核心掃描", "sqlite-scan": "SQLite 逐條掃描"}


ASKED = {
    "names, exact": "遊戲名詞，`exact`", "two characters, exact": "任意兩個字，`exact`", "names, find": "遊戲名詞，`find`（建議給 Ctrl+F）", "two characters, find": "任意兩個字，`find`",
    "names, smart": "遊戲名詞，`smart`", "two characters, smart": "任意兩個字，`smart`", "names, all": "遊戲名詞，`all`",
    "typed pinyin": "打拼音", "typed initials": "打拼音首字母", "regex with words in it": "正規表示式，裡面有固定的字", "regex without words": "正規表示式，沒有固定的字",
    "regex that looks back": "正規表示式，有前後查看", "two words within ten seconds": "兩個詞相距十秒以內", "somebody speaks, others laugh": "某人說完，其他人立刻笑",
    "all laughter": "所有笑聲", "repeated sentences": "所有重複的句子", "similar sentences": "相似句", "question: 刚才说的那个BOSS": "問：刚才说的那个BOSS",
    "question: first introduction": "問：第一次介紹", "compare a whole unchanged project, ms": "整個工程比對一遍，沒有變動", "compare a whole project with 1% changed, ms": "整個工程比對一遍，1% 有變",
    "compact, ms": "壓緊索引（可以照常查詢）", "move the second half, ms": "後半段平移",
}


def ms(value):
    if value is None:
        return "—"
    return f"{value / 1000:.1f} 秒" if value >= 1000 else f"{value:.0f} 毫秒" if value >= 10 else f"{value:.1f} 毫秒" if value >= 1 else f"{value:.2g} 毫秒"


def mb(value):
    return "—" if value is None else f"{value:.0f} MB" if value >= 10 else f"{value:.1f} MB"


def table(head, rows):
    print("| " + " | ".join(head) + " |\n|" + " --- |" * len(head))
    for row in rows:
        print("| " + " | ".join(row) + " |")
    print()


for size, runs in sizes.items():
    print(f"### {int(size):,} 條\n")
    table(["方案", "首次建立", "記憶體", "索引檔", "查詢中位數", "查詢 P95", "改一條 P95", "整片平移", "重開到第一個答案"],
          [[NAMES[n], ms(r["build_ms"]), mb(r["memory_mb"]), mb(r.get("disk_mb")), ms(r["query_ms"]["p50"]), ms(r["query_ms"]["p95"]), ms(r["edit_ms"]["p95"]),
            ms((r.get("shift_ms") or {}).get("p50")), ms(r.get("open_and_first_answer_ms"))] for n, r in runs.items()])

print("### 本原型的其他查詢（P95）\n")
many = {n: json.loads((HERE / f"queries_{n}.json").read_text("utf-8")) for n in sizes}
table(["查詢", *(f"{int(n):,}" for n in sizes)],
      [[ASKED[k], *(ms(v["queries_ms"][k]["p95"] if isinstance(v["queries_ms"][k], dict) else v["queries_ms"][k]) if k in v["queries_ms"] else "—" for v in many.values())]
       for k in ASKED])
