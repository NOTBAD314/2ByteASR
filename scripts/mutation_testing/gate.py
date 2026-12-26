"""Codex 與 CI 的關卡：重要測試還抓得到已知錯誤嗎？新改的程式碼有測試守著嗎？

結束碼 0 = 全部抓到；1 = 有已知錯誤抓不到（或測試本身已壞）；2 = 環境無法執行，不可當成通過。
"""
from __future__ import annotations

import json
import re
import subprocess

from . import campaign, model, sandbox, sentinels, targets
from .impact import ImpactMap, run_baseline


def changed_lines(base):
    """{檔案: 改動後的行號集合}，含尚未提交的修改與新檔案。"""
    diff = subprocess.run(["git", "diff", "-U0", "--no-color", "--no-ext-diff", base, "--"], cwd=sandbox.REPO,
                          check=True, capture_output=True).stdout.decode("utf-8", "replace")
    result, path = {}, None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            path = line[6:] if line.startswith("+++ b/") else None
        elif line.startswith("@@") and path:
            start, count = re.search(r"\+(\d+)(?:,(\d+))?", line).groups()
            result.setdefault(path, set()).update(range(int(start), int(start) + int(count or 1)))
    fresh = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "-z"], cwd=sandbox.REPO, check=True,
                           capture_output=True).stdout.decode("utf-8", "replace")
    for name in filter(None, fresh.split("\0")):
        if name.endswith(".py"):
            result[name] = set(range(1, (sandbox.REPO / name).read_bytes().count(b"\n") + 2))
    return result


class FixedTests:
    """每個變異都用清單指定的測試，不查影響圖。"""

    def __init__(self, tests):
        self.tests = tests
        self.stable = {name: float(seconds) for row in tests.values() for name, seconds in row.items()}

    def covering(self, mutant):
        return set(self.tests[mutant.ident])

    def choose(self, mutant):
        return list(self.tests[mutant.ident]), False, False


def report_open(say, paths=None):
    for row in sentinels.still_in_product(paths):
        say(f"  STILL IN THE PRODUCT: {row['title']}\n      {row['test']} is marked as a known defect until it is fixed")


def run_entries(context, entries, name, say):
    """回傳 {項目名稱: 結果列}。每次都真的執行，不沿用舊結果。"""
    store = campaign.Store(context.work / f"{name}.sqlite")
    ready = [entry for entry in entries if entry.mutant is not None and entry.tests]
    store.save_mutants([(entry.mutant, float(i)) for i, entry in enumerate(ready)],
                       {entry.mutant.path: campaign.file_digest(entry.mutant.path) for entry in ready})
    if ready:
        selector = FixedTests({entry.mutant.ident: entry.tests for entry in ready})
        pool = context.pool()
        with context.guard():
            campaign.execute(store, None, pool, [entry.mutant for entry in ready], name, selector, say, force=True)
    return {entry.name: dict(store.result(entry.mutant.ident)) for entry in ready}


def judge(entries, results, say):
    failed, blocked, stale, passed = [], [], [], 0
    for entry in entries:
        row = results.get(entry.name)
        if entry.mutant is None:
            stale.append((entry, entry.problem))
        elif row is None:
            failed.append((entry, "no test is recorded for it"))
        elif row["status"] == model.KILLED:
            passed += 1
        elif row["status"] in (model.ENVIRONMENT, model.COMPILE_ERROR, model.INVALID):
            blocked.append((entry, row["status"] + ": " + row["detail"]))
        elif row["status"] == model.UNSTABLE:
            failed.append((entry, "its test is missing, or fails without the mutation: " + ", ".join(entry.tests)))
        elif row["status"] == model.EQUIVALENT:
            stale.append((entry, "the change no longer has any effect"))
        else:
            failed.append((entry, f"{row['status']}: {', '.join(entry.tests)} did not notice"))
    say(f"known mistakes caught: {passed} of {len(entries)}")
    for title, rows in (("NOT CAUGHT", failed), ("COULD NOT RUN", blocked), ("STALE, refresh the list", stale)):
        for entry, why in rows:
            say(f"  {title}: {entry.title}\n      {why}")
    return failed, blocked, stale


def fresh_mutants(context, args, lines, say):
    """在這次改動的行上產生新變異，只跑關聯圖上的測試檔。"""
    known = sentinels.read(sentinels.COVERAGE_MAP, {})
    paths = [path for path in lines if path in targets.assign(context.names) and (sandbox.REPO / path).is_file()]
    if not paths:
        return []
    ranked, digests = campaign.universe(paths)
    chosen = [row for row in ranked if row[0].line in lines[row[0].path]][:args.fresh]
    if not chosen:
        return []
    files = sorted({file for path in paths for file in known.get(path, ())[:args.max_files]
                    if (sandbox.REPO / file).is_file()} |
                   {path for path in lines if path.startswith("tests/test_") and path.endswith(".py")
                    and (sandbox.REPO / path).is_file()})
    if not files:
        say("no test file is known for:", *paths)
        return []
    round_name = sandbox.tree_hash(sandbox.REPO, context.names)[:16]
    database = context.work / "gate-impact.sqlite"
    impact = ImpactMap(database)
    if any(row[0] != round_name for row in impact.db.execute("SELECT DISTINCT round FROM runs")):
        impact.db.close()
        database.unlink()
        impact = ImpactMap(database)
    pool = context.pool()
    say(f"baseline of {len(files)} related test files")
    run_baseline(impact, pool, files, round_name, "lines", progress=say)
    broken = [row[0] for row in impact.db.execute("SELECT test FROM tests WHERE outcome IN ('failed','error')")]
    if broken:
        say(f"{len(broken)} related tests already fail without any mutation and are not used:", *broken[:10])
    store = campaign.Store(context.work / "gate-fresh.sqlite")
    store.save_mutants(chosen, digests)
    selector = campaign.Selector(impact, args.max_seconds, args.max_tests, args.max_files)
    mutants = [mutant for mutant, _ in chosen]
    with context.guard():
        campaign.execute(store, impact, pool, mutants, "fresh", selector, say, force=True)
    return [(mutant, dict(store.result(mutant.ident))) for mutant in mutants]


def run(context, args, say):
    entries = sentinels.locate(sentinels.load()) + sentinels.locate_historical()
    lines, wanted = {}, None
    if args.changed or args.path:
        lines = changed_lines(args.changed or "HEAD")
        wanted = set(args.path or lines)
        entries = [entry for entry in entries if wanted & set(entry.paths)]
        lines = {path: rows for path, rows in lines.items() if path in wanted or path.startswith("tests/test_")}
        say("checking:", *(sorted(path for path in wanted if path in targets.assign(context.names)) or ["no high-risk file changed"]))
    results = run_entries(context, entries, "gate", say)
    failed, blocked, stale = judge(entries, results, say)
    report_open(say, wanted)
    fresh = fresh_mutants(context, args, lines, say) if lines and args.fresh else []
    survivors = [(m, row) for m, row in fresh if row["status"] in (model.SURVIVED, model.NO_COVERAGE)]
    if fresh:
        killed = sum(row["status"] == model.KILLED for _, row in fresh)
        say(f"new mistakes placed on the changed lines: {killed} of {len(fresh)} caught")
        for mutant, row in survivors:
            say(f"  {row['status']}: {mutant.ident} {mutant.label}")
        if survivors:
            say("for each one: add a behaviour test, or explain in the change why the result is the same")
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump({"checked": len(entries), "not_caught": [[e.title, why] for e, why in failed],
                       "could_not_run": [[e.title, why] for e, why in blocked],
                       "stale": [[e.title, why] for e, why in stale],
                       "fresh": [{"id": m.ident, "label": m.label, "status": row["status"], "killer": row["killer"]}
                                 for m, row in fresh]}, handle, ensure_ascii=False, indent=1)
    if failed or args.strict and survivors:
        return 1
    return 2 if blocked else 0


def historical(context, args, say):
    entries = [entry for entry in sentinels.locate_historical() if not args.names or entry.name in args.names]
    if args.survey:
        impact = context.impact()
        selector = campaign.Selector(impact, args.max_seconds, args.max_tests, args.max_files)
        for entry in entries:
            if entry.mutant is not None:
                entry.tests = {name: selector.stable[name] for name in selector.choose(entry.mutant)[0]}
    if args.tests:
        known = context.impact().stable_tests()
        for entry in entries:
            entry.tests = {name: known.get(name, 5.0) for name in args.tests}
    results = run_entries(context, entries, "historical", say)
    if args.save:
        rows = sentinels.read(sentinels.HISTORICAL, {"historical": []})["historical"]
        for row in rows:
            result = results.get(row["name"])
            if result and result["status"] == model.KILLED and result["killer"]:
                seconds = next(entry.tests for entry in entries if entry.name == row["name"])[result["killer"]]
                row["tests"] = {**row.get("tests", {}), result["killer"]: round(max(0.05, seconds), 2)}
        sentinels.dump(sentinels.HISTORICAL, "historical", rows, still_in_product=sentinels.still_in_product())
    for entry in entries:
        row = results.get(entry.name)
        if row:
            say(f"{row['status']:20} {entry.name}: {entry.title}\n    {row['ran']} of {row['planned']} tests; {row['killer']} {row['detail'][:160]!r}")
        else:
            say(f"{'not run':20} {entry.name}: {entry.problem or 'no test covers it'}")
    failed, blocked, stale = judge(entries, results, say)
    report_open(say)
    return 1 if failed else 2 if blocked or stale else 0
