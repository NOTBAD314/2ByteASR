"""主機重播：把只能在 Windows 執行的歷史修復，分別放到修正前、修正後與現行版本執行。

    python host_replay.py --repo C:\\path\\to\\2ByteASR                    # 全部
    python host_replay.py --repo … --only W06,W08 --head HEAD            # 指定項目，再加上目前的程式

需要產品的主環境（.venv-main，另裝 pytest）。每個版本都解到暫存資料夾，設定與資料也指到暫存資料夾，
不會動到已安裝的兔白字幕或使用者資料。標示 desktop 的項目會開真的視窗，執行時請不要操作滑鼠。

判讀：修正後「通過」、修正前「失敗」＝案例有效；現行版本「失敗」＝修好的行為已不見。
修正前若是「缺少當時還沒有的函式」，只代表測試不適用於那一版，不能當成證據。
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import replay  # noqa: E402

MISSING = ("has no attribute", "cannot import name", "No module named", "unexpected keyword", "is not defined")


def verdict(rows):
    cases = [item for row in rows for item in row["cases"].values()]
    codes = {row["code"] for row in rows}
    bad = [item for item in cases if item[0] in ("failed", "error")]
    if not cases:
        return f"沒有結果（結束代碼 {sorted(codes)}）"
    if bad:
        absent = sum(any(word in item[1] for word in MISSING) for item in bad)
        return f"失敗 {len(bad)}/{len(cases)}" + (f"，其中 {absent} 項是缺少函式" if absent else "")
    if codes - {0, 5}:
        return f"程序異常結束 {sorted(codes)}"
    return "通過" if any(item[0] == "passed" for item in cases) else "全部跳過"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parents[3]))
    parser.add_argument("--only", help="項目代號，逗號分隔")
    parser.add_argument("--head", default="1.3.3", help="當作現行版本的版本或提交")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--out", default="host_replay.jsonl")
    args = parser.parse_args()
    items = json.loads((HERE / "host_replay.json").read_text("utf-8"))
    if args.only:
        items = [item for item in items if item["id"] in args.only.split(",")]
    if os.name != "nt":
        print("提醒：目前不是 Windows，這些測試多半會跳過。\n")
    for item in items:
        print(f"{item['id']} {item['problem']}")
        fixed = replay.resolve(args.repo, item["fix"])[0][1]
        for label, version in (("修正前", item["before"]), ("修正後", item["fix"]), ("現行", args.head)):
            commit = replay.resolve(args.repo, version)[0][1]
            rows = []
            with tempfile.TemporaryDirectory(prefix="hrm-host-", ignore_cleanup_errors=True) as work:
                where = Path(work) / commit[:12]
                replay.prepare(args.repo, commit, where, [], fixed, None)
                extra = {"QT_QPA_PLATFORM": "windows"} if item.get("desktop") and os.name == "nt" else None
                for _ in range(item.get("repeat", 1)):
                    code, cases, tail = replay.run(args.python, where, item["tests"], args.timeout, True, extra)
                    rows += [dict(id=item["id"], version=version, commit=commit, file=name, code=code, cases=found, tail=tail)
                             for name, found in cases.items()]
            with open(args.out, "a", encoding="utf-8") as sink:
                for row in rows:
                    sink.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(f"    {label} {version:<8} {verdict(rows)}", flush=True)
        if item.get("script"):
            print(f"    另外執行：python {HERE / item['script']} --source {args.repo}")


if __name__ == "__main__":
    main()
