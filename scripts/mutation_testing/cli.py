"""變異測試平台的命令列。完整說明見 docs/mutation-testing.md。

    python -m scripts.mutation_testing gate --changed        改完核心演算法後的例行確認
    python -m scripts.mutation_testing baseline              建立未變異基準與測試影響圖
    python -m scripts.mutation_testing run --count 500       依固定順序跑前 500 個變異
    python -m scripts.mutation_testing replay <id>           重現一個變異
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import campaign, model, operators, sandbox, targets
from .impact import ImpactMap, run_baseline
from .pool import Pool

HERE = Path(__file__).resolve().parent


def say(*parts):
    print(*parts, flush=True)


def default_workers():
    return max(1, min(8, (os.cpu_count() or 2)))


def test_files(names):
    return sorted(name for name in names if name.startswith("tests/test_") and name.endswith(".py") and name.count("/") == 1)


class Context:
    """一次命令共用的副本、工作者與資料庫。"""

    def __init__(self, args):
        self.args = args
        self.names = sandbox.tracked_files()
        self.work = sandbox.WORK
        self.impact_path = Path(getattr(args, "impact", None) or self.work / "impact.sqlite")
        self.store_path = Path(getattr(args, "store", None) or self.work / "campaign.sqlite")
        self.boxes = []

    def pool(self):
        self.boxes = [sandbox.make_sandbox(self.args.sandbox, self.names)]
        return Pool(self.boxes, self.args.workers, spawn=self.args.spawn)

    def guard(self):
        return sandbox.IntegrityGuard(self.boxes, self.names)

    def impact(self):
        return ImpactMap(self.impact_path)

    def store(self):
        return campaign.Store(self.store_path)


def report_guard(guard):
    say("tracked source files unchanged: yes")
    if guard.dirty_sandboxes:
        say("note: tests wrote to tracked files inside the disposable copy:", *guard.dirty_sandboxes)


def pytest_lines(box, *options):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", PYTHONUTF8="1", PYTHONPATH="")
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *options], cwd=box, env=env, capture_output=True)
    return done.stdout.decode("utf-8", "replace").splitlines()


def expand_tests(names, box):
    """把測試檔展開成一個個測試；已經寫到測試名稱的照舊。"""
    files = [name for name in names if "::" not in name]
    found = [name for name in names if "::" in name]
    if files:
        found += [line.strip() for line in pytest_lines(box, "--collect-only", *files) if line.startswith("tests/") and "::" in line]
    if not found:
        raise SystemExit("no test found in: " + " ".join(names))
    return found


def passing_tests(names, box):
    """沒有任何變異時通過的測試與各花幾秒；其餘的不能拿來判斷有沒有抓到錯誤。"""
    lines = pytest_lines(box, "--tb=no", "-rA", "--durations=0", "--durations-min=0", *names)
    passed = [line[len("PASSED "):] for line in lines if line.startswith("PASSED tests/")]
    others = [line for line in lines if line.startswith(("FAILED tests/", "ERROR tests/"))]
    for line in others:
        say("not used, does not pass here without any change:", line.split(" - ", 1)[0])
    if not passed:
        raise SystemExit("none of these tests pass here: " + " ".join(names))
    seconds = dict.fromkeys(passed, 0.01)
    for line in lines:
        part = line.split(None, 2)
        if len(part) == 3 and part[1] in ("setup", "call", "teardown") and part[2] in seconds:
            seconds[part[2]] += float(part[0].rstrip("s"))
    return seconds


# ---- 子命令 -----------------------------------------------------------------

def cmd_baseline(args):
    context = Context(args)
    files = args.files or test_files(context.names)
    impact, pool = context.impact(), context.pool()
    digests = {path: campaign.file_digest(path) for path in context.names
               if path.startswith(("twobyteasr/", "tests/")) and path.endswith(".py")}
    old = impact.outdated(digests)
    if old:
        again = sorted(set(impact.touching([path for path in old if path.startswith("twobyteasr/")]))
                       | {path for path in old if path.startswith("tests/")})
        impact.forget(again)
        say(f"{len(old)} files changed since the stored baseline; measuring {len(again)} test files again in every round")
    if args.again:
        again = impact.not_passing(args.round)
        impact.forget(again, args.round)
        say(f"measuring {len(again)} test files that did not pass in round {args.round} again")
    impact.remember_sources(digests)
    with context.guard() as guard:
        run_baseline(impact, pool, files, args.round, None if args.mode == "none" else args.mode, args.timeout, say)
    report_guard(guard)
    rows = impact.db.execute("SELECT outcome, COUNT(*) FROM tests WHERE round=? GROUP BY outcome", (args.round,)).fetchall()
    say(f"round {args.round}:", dict(rows), "stable tests:", len(impact.stable_tests()))
    return 0


def select_mutants(context, args):
    groups = targets.assign(context.names)
    gone = targets.missing(context.names)
    if gone:
        say("targets.py names files that no longer exist:", *gone)
    ranked, digests = campaign.universe(groups)
    if args.group:
        ranked = [row for row in ranked if row[0].group in args.group]
    if args.path:
        ranked = [row for row in ranked if row[0].path in args.path]
    if args.category:
        ranked = [row for row in ranked if row[0].category in args.category]
    return ranked, digests


def cmd_plan(args):
    context = Context(args)
    ranked, _ = select_mutants(context, args)
    chosen = [mutant for mutant, _ in ranked[args.skip:args.skip + args.count if args.count else None]]
    for title, key in (("group", lambda m: m.group), ("category", lambda m: m.category)):
        counts = {}
        for mutant in chosen:
            counts[key(mutant)] = counts.get(key(mutant), 0) + 1
        say(title, json.dumps(dict(sorted(counts.items(), key=lambda row: -row[1])), ensure_ascii=False))
    say("total", len(chosen), "of", len(ranked))
    if args.list:
        for mutant in chosen:
            say(mutant.ident, mutant.label)
    return 0


def cmd_run(args):
    context = Context(args)
    ranked, digests = select_mutants(context, args)
    chosen = ranked[args.skip:args.skip + args.count if args.count else None]
    store, impact = context.store(), context.impact()
    store.save_mutants(chosen, digests)
    selector = campaign.Selector(impact, args.max_seconds, args.max_tests, args.max_files)
    if not selector.stable:
        say("no baseline yet: run `baseline` first")
        return 2
    old = impact.outdated({mutant.path: digests[mutant.path] for mutant, _ in chosen})
    if old:
        say("changed since the baseline, run `baseline` again to refresh:", *old)
        return 2
    pool = context.pool()
    with context.guard() as guard:
        for start in range(0, len(chosen), args.chunk):
            part = [mutant for mutant, _ in chosen[start:start + args.chunk]]
            campaign.execute(store, impact, pool, part, args.stage, selector, say, force=args.force)
    report_guard(guard)
    summary(store, [mutant.ident for mutant, _ in chosen])
    return 0


def summary(store, idents):
    counts, wanted = {}, set(idents)
    for row in store.db.execute("SELECT id, status FROM results"):
        if row["id"] in wanted:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
    say(json.dumps(counts))
    killed, survived = counts.get(model.KILLED, 0), counts.get(model.SURVIVED, 0)
    missing = counts.get(model.NO_COVERAGE, 0)
    if killed + survived:
        say(f"mutation score {killed / (killed + survived + missing):.1%}; "
            f"covered code only {killed / (killed + survived):.1%}")


def cmd_confirm(args):
    """存活且因上限沒跑完全部相關測試的變異，用大得多的上限再跑一次。"""
    context = Context(args)
    store, impact = context.store(), context.impact()
    rows = store.load("id IN (SELECT id FROM results WHERE status='survived' AND truncated=1)")
    rows = rows[:args.count] if args.count else rows
    selector = campaign.Selector(impact, args.max_seconds, args.max_tests, args.max_files)
    pool = context.pool()
    with context.guard() as guard:
        campaign.execute(store, impact, pool, rows, args.stage, selector, say, force=True)
    report_guard(guard)
    summary(store, [mutant.ident for mutant in rows])
    return 0


def cmd_reproduce(args):
    """抽樣重跑已殺死與存活的變異，量測結果的可重現率。"""
    context = Context(args)
    store, impact = context.store(), context.impact()
    rows = [m for m in store.load("id IN (SELECT id FROM results WHERE status IN ('killed','survived'))")
            if campaign.uniform("reproduce", m.ident) < args.share]
    before = {m.ident: store.result(m.ident)["status"] for m in rows}
    again = campaign.Store(context.work / "reproduce.sqlite")
    again.save_mutants([(m, float(i)) for i, m in enumerate(rows)], {m.path: campaign.file_digest(m.path) for m in rows})
    selector = campaign.Selector(impact, args.max_seconds, args.max_tests, args.max_files)
    pool = context.pool()
    with context.guard() as guard:
        campaign.execute(again, impact, pool, rows, "reproduce", selector, say, force=True)
    report_guard(guard)
    different = [(m.label, before[m.ident], again.result(m.ident)["status"]) for m in rows
                 if again.result(m.ident)["status"] != before[m.ident]]
    say(f"same result: {len(rows) - len(different)} of {len(rows)}")
    for row in different:
        say(" ", *row)
    return 0


def show_mutant(mutant):
    say(mutant.ident, mutant.group, mutant.category)
    say(mutant.label)
    import difflib
    paths = sorted({edit.path for edit in mutant.edits})
    for path in paths:
        source = (sandbox.REPO / path).read_bytes()
        changed = model.apply_edits(source, [edit for edit in mutant.edits if edit.path == path])
        say("\n".join(difflib.unified_diff(source.decode("utf-8").splitlines(), changed.decode("utf-8").splitlines(),
                                           path, path + " (mutant)", lineterm="", n=4)))


def find_mutant(store, name):
    """編號開頭、歷史事故名稱或必殺清單名稱 -> 唯一的變異；找不到或不唯一就停。"""
    mutants = store.load("id LIKE ?", (name + "%",))
    if not mutants:
        from . import sentinels
        entries = [entry for entry in sentinels.locate_historical() + sentinels.locate(sentinels.load()) if entry.mutant]
        mutants = ([entry.mutant for entry in entries if entry.name == name]
                   or [entry.mutant for entry in entries if entry.mutant.ident.startswith(name)])
    if len(mutants) != 1:
        raise SystemExit(f"{len(mutants)} mutants match {name}")
    return mutants[0]


def cmd_replay(args):
    """顯示並重跑指定的變異；結果只印出來，不改動已存的紀錄。"""
    context = Context(args)
    store = context.store()
    mutants = [find_mutant(store, name) for name in args.idents]
    if args.show or len(mutants) == 1:
        for mutant in mutants:
            show_mutant(mutant)
            result = store.result(mutant.ident)
            if result is not None:
                say("recorded:", result["status"], result["kind"], result["killer"], result["detail"])
    if args.show:
        return 0
    tests = expand_tests(args.tests, sandbox.make_sandbox(args.sandbox, context.names)) if args.tests else None
    impact = context.impact()
    selector = campaign.Selector(impact, args.max_seconds, args.max_tests, args.max_files)
    if tests:
        selector.choose = lambda _mutant: (list(tests), False, False)
        selector.stable = {**{name: 5.0 for name in tests}, **selector.stable}
    scratch = campaign.Store(context.work / f"replay{args.sandbox}.sqlite")
    scratch.save_mutants([(mutant, 0.0) for mutant in mutants],
                         {mutant.path: campaign.file_digest(mutant.path) for mutant in mutants})
    pool = context.pool()
    with context.guard():
        campaign.execute(scratch, impact, pool, mutants, "replay", selector, lambda *_: None, force=True)
    for mutant in mutants:
        row, before = scratch.result(mutant.ident), store.result(mutant.ident)
        say(mutant.ident[:8], (before["status"] if before else "new") + " ->", row["status"], row["kind"], row["killer"],
            f"({row['ran']} tests ran)", row["detail"][:200] if row["detail"] else "")
    return 0


def cmd_try(args):
    """一個產品檔的全部變異對上指定的測試。補測試時用：馬上看出這些測試還漏掉什麼；不影響已存的紀錄。"""
    from . import report
    context = Context(args)
    path = args.path.replace("\\", "/")
    mutants = operators.generate(path, (sandbox.REPO / path).read_bytes())
    if args.lines:
        first, last = (int(part) for part in args.lines.split("-"))
        mutants = [mutant for mutant in mutants if first <= mutant.line <= last]
    tests = passing_tests(args.tests, sandbox.make_sandbox(args.sandbox, context.names))
    impact = context.impact()
    selector = campaign.Selector(impact, args.max_seconds, args.max_tests, args.max_files)
    selector.choose = lambda _mutant: (list(tests), False, False)
    selector.stable = {**selector.stable, **tests}
    target = context.work / f"try{args.sandbox}.sqlite"
    target.unlink(missing_ok=True)
    store = campaign.Store(target)
    store.save_mutants([(mutant, 0.0) for mutant in mutants], {path: campaign.file_digest(path)})
    pool = context.pool()
    with context.guard():
        campaign.execute(store, impact, pool, mutants, "try", selector, lambda *_: None, force=True)
    judged, counts = report.load_judged(), {}
    for mutant in sorted(mutants, key=lambda mutant: mutant.line):
        status = store.result(mutant.ident)["status"]
        status = "equivalent" if status == "survived" and mutant.ident in judged else status
        counts[status] = counts.get(status, 0) + 1
        if status not in ("killed", "equivalent"):
            say(status, mutant.ident[:8], mutant.label)
    say(json.dumps(counts))
    return 0


def cmd_judge(args):
    from . import report
    store = Context(args).store()
    count = report.judge([find_mutant(store, name) for name in args.idents], args.same)
    say(f"{count} mutants judged to behave the same: {report.JUDGED}")
    return 0


def cmd_inventory(args):
    from . import audit
    context = Context(args)
    impact = context.impact() if context.impact_path.exists() else None
    folder = Path(args.out) if args.out else context.work / "inventory"
    say(audit.write(sandbox.REPO, context.names, test_files(context.names), impact, folder))
    return 0


def cmd_report(args):
    from . import report
    context = Context(args)
    folder = Path(args.out) if args.out else context.work / "report"
    say(report.write(context.store(), context.impact(), folder))
    return 0


def cmd_gate(args):
    from . import gate
    return gate.run(Context(args), args, say)


def cmd_historical(args):
    from . import gate
    context = Context(args)
    if args.tests:
        args.tests = expand_tests(args.tests, sandbox.make_sandbox(args.sandbox, context.names))
    return gate.historical(context, args, say)


def cmd_rust(args):
    from . import rust
    return rust.run(sandbox.WORK, args.name, args.extra, args.jobs, say)


def cmd_sentinels(args):
    from . import sentinels
    return sentinels.refresh(Context(args), args, say)


def build_parser():
    parser = argparse.ArgumentParser(prog="python -m scripts.mutation_testing", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    def add(name, function, text, budget=(15.0, 250, 16)):
        item = commands.add_parser(name, help=text, description=text)
        item.set_defaults(function=function)
        item.add_argument("--workers", type=int, default=default_workers())
        item.add_argument("--sandbox", type=int, default=0, help="編號不同的副本可以同時跑不同命令")
        item.add_argument("--spawn", action="store_true", default=not hasattr(os, "fork"),
                          help="每個變異開新的 Python（Windows 一律如此）")
        item.add_argument("--impact", help="影響圖資料庫")
        item.add_argument("--store", help="變異結果資料庫")
        item.add_argument("--max-seconds", type=float, default=budget[0], help="每個變異最多跑多少秒的測試")
        item.add_argument("--max-tests", type=int, default=budget[1])
        item.add_argument("--max-files", type=int, default=budget[2])
        return item

    def add_filters(item):
        item.add_argument("--count", type=int, default=0, help="只取前 N 個（順序固定，較大的 N 包含較小的 N）")
        item.add_argument("--skip", type=int, default=0)
        item.add_argument("--group", action="append", choices=[group.key for group in targets.GROUPS])
        item.add_argument("--path", action="append")
        item.add_argument("--category", action="append")

    item = add("baseline", cmd_baseline, "跑未變異的測試，記錄每個測試執行到哪些行")
    item.add_argument("--round", default="r1")
    item.add_argument("--mode", choices=("lines", "branch", "none"), default="lines")
    item.add_argument("--timeout", type=float, default=900)
    item.add_argument("--again", action="store_true", help="這一輪沒通過的測試檔重跑（例如補上 FFmpeg 之後）")
    item.add_argument("files", nargs="*")

    item = add("plan", cmd_plan, "列出將要執行的變異與分布，不執行")
    add_filters(item)
    item.add_argument("--list", action="store_true")

    item = add("run", cmd_run, "執行變異；已有結果的自動沿用")
    add_filters(item)
    item.add_argument("--stage", default="run")
    item.add_argument("--chunk", type=int, default=1000)
    item.add_argument("--force", action="store_true", help="忽略已有結果重跑")

    item = add("confirm", cmd_confirm, "用更大的測試上限複核存活的變異", (120.0, 3000, 200))
    item.add_argument("--count", type=int, default=0)
    item.add_argument("--stage", default="confirm")

    item = add("reproduce", cmd_reproduce, "抽樣重跑，量測可重現率")
    item.add_argument("--share", type=float, default=0.05)

    item = add("replay", cmd_replay, "重跑指定的變異並顯示差異")
    item.add_argument("idents", nargs="+", metavar="編號或名稱")
    item.add_argument("--show", action="store_true", help="只顯示差異")
    item.add_argument("--tests", action="append", help="改用指定的測試檔或測試；可重複")

    item = add("try", cmd_try, "一個產品檔的全部變異對上指定的測試，列出漏掉的")
    item.add_argument("path", metavar="產品檔")
    item.add_argument("--tests", action="append", required=True, help="測試檔或測試；可重複")
    item.add_argument("--lines", metavar="起-迄", help="只試這幾行")

    item = add("judge", cmd_judge, "記下人工判定：這個存活的變異使用者看不出差別")
    item.add_argument("idents", nargs="+", metavar="編號或名稱")
    item.add_argument("--same", required=True, metavar="理由", help="為什麼行為相同，例如另一層以同樣方式擋住")

    item = add("inventory", cmd_inventory, "測試品質盤點")
    item.add_argument("--out")
    item = add("report", cmd_report, "變異分數與盲區報告")
    item.add_argument("--out")

    item = add("gate", cmd_gate, "確認最重要的測試仍抓得到已知錯誤；失敗時結束碼非零", (20.0, 120, 12))
    item.add_argument("--changed", nargs="?", const="HEAD", metavar="BASE",
                      help="只檢查相對 BASE 有改動的檔案（預設 HEAD，含未提交的修改）")
    item.add_argument("--path", action="append", help="只檢查這些檔案")
    item.add_argument("--fresh", type=int, default=40, help="在改動的行上另外產生最多幾個新變異")
    item.add_argument("--strict", action="store_true", help="新變異存活也算失敗")
    item.add_argument("--json", help="把結果寫成 JSON")

    item = add("historical", cmd_historical, "重現歷史上真的發生過的錯誤，確認有測試抓得到", (60.0, 1500, 80))
    item.add_argument("names", nargs="*")
    item.add_argument("--survey", action="store_true", help="不用指定的測試，改用影響圖找現有測試")
    item.add_argument("--tests", nargs="*", help="改用這些測試（檔案或單一測試）")
    item.add_argument("--save", action="store_true", help="把真正抓到它的測試寫回 historical.json")

    item = add("rust", cmd_rust, "以 cargo-mutants 測試 Rust 合成內核；-- 之後的參數原樣傳給它")
    item.add_argument("--name", default="all", help="這一批的名稱；不同批次的結果會合併")
    item.add_argument("--jobs", type=int, default=2)
    item.add_argument("extra", nargs="*")

    item = add("sentinels", cmd_sentinels, "由變異結果更新必殺清單 sentinels.json")
    item.add_argument("--per-file", type=int, default=6)
    return parser


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args(argv)
    began = time.monotonic()
    code = args.function(args)
    if time.monotonic() - began > 30:
        print(f"{time.monotonic() - began:.0f}s", file=sys.stderr, flush=True)      # 最後一行輸出是結果，不能被用時蓋過
    return code


if __name__ == "__main__":
    sys.exit(main())
