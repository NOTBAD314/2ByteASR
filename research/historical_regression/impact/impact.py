#!/usr/bin/env python3
"""修改影響分析：輸入一份 Git diff，列出受影響的功能、同一呼叫鏈上的歷史問題、該跑的測試與要人工確認的操作。

    python impact.py                               # 工作樹對 HEAD（含未提交的修改）
    python impact.py --base v1.3.3 --head HEAD     # 兩個版本之間
    python impact.py --patch fix.patch             # 還沒套用的補丁
    python impact.py --tests-out run.txt && python -m pytest @run.txt

不執行任何產品程式碼，也不修改工作樹。選測試的依據有五種，並逐一寫出理由：
動態覆蓋（1.3.3 上每個測試檔實際執行過哪些函式）、靜態參照圖、匯入與文字參照、歷史修復的重播反例、改動到的測試本身。
"""
from __future__ import annotations

import argparse
import ast
import atexit
import json
import lzma
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from modules import canonical_map, modules_of, product  # noqa: E402
from rules import data_flags, manual_checks  # noqa: E402
from static_index import Index, git, python_files, scan  # noqa: E402

DATA = HERE.parent / "data"
IGNORED = ("twobyteasr/acceptance/", "website/", "third_party/", "docs/", "research/")


def wanted(path):
    return not path.startswith(IGNORED)


def load(name, default):
    path = DATA / name
    try:
        if name.endswith(".xz"):
            return json.loads(lzma.decompress(path.read_bytes()).decode("utf-8"))
        return json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return default


class Coverage:
    """每個測試檔在建立索引時實際執行到的函式。"""

    def __init__(self, data, paths):
        self.tests = data.get("tests", [])
        self.seconds = data.get("seconds", [])
        self.known = data.get("known", {})
        self.base = data.get("base", "")
        self.sets = data.get("sets", [])
        self.sizes = data.get("sizes", [])
        moved = canonical_map(data.get("functions", {}), paths)
        self.functions = {moved[path]: quals for path, quals in data.get("functions", {}).items()}
        self._cache = {}

    def covering(self, path, qual):
        number = self.functions.get(path, {}).get(qual)
        if number is None:
            return ()
        if number not in self._cache:
            out, at = [], 0
            for step in self.sets[number]:
                at += step
                out.append(at)
            self._cache[number] = out
        return self._cache[number]

    def any_of(self, path):
        out = set()
        for qual in self.functions.get(path, {}):
            out.update(self.covering(path, qual))
        return out


# --- diff ---------------------------------------------------------------------------------------

def tree_of_patch(repo, base, *patches):
    """把補丁依序套在 base 上，得到暫時的 tree；物件寫在暫存目錄，不進使用者的倉庫。"""
    folder = tempfile.mkdtemp(prefix="hrm-patch-")
    atexit.register(shutil.rmtree, folder, ignore_errors=True)
    objects = Path(git(repo, "rev-parse", "--path-format=absolute", "--git-path", "objects").strip())
    env = {**os.environ, "GIT_INDEX_FILE": str(Path(folder) / "index"), "GIT_OBJECT_DIRECTORY": str(Path(folder) / "objects"),
           "GIT_ALTERNATE_OBJECT_DIRECTORIES": str(objects)}
    (Path(folder) / "objects").mkdir()

    def call(*args):
        done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, env=env)
        if done.returncode:
            raise SystemExit(f"補丁無法套用到 {base[:12]}：{args[-1]}\n{done.stderr.decode('utf-8', 'replace')}")
        return done.stdout.decode().strip()

    call("read-tree", base)
    for patch in patches:
        call("apply", "--cached", "--whitespace=nowarn", str(Path(patch).resolve()))
    tree = call("write-tree")
    os.environ["GIT_ALTERNATE_OBJECT_DIRECTORIES"] = str(Path(folder) / "objects")
    return tree


def changed_files(repo, base, head):
    args = ["diff", "--name-status", "-M", "-z", base, *([head] if head else [])]
    fields = git(repo, *args).split("\0")
    out, i = [], 0
    while i < len(fields) and fields[i]:
        status = fields[i][0]
        if status in "RC":
            out.append((status, fields[i + 1], fields[i + 2]))
            i += 3
        else:
            out.append((status, fields[i + 1] if status != "A" else None, fields[i + 1] if status != "D" else None))
            i += 2
    if not head:
        for path in git(repo, "ls-files", "--others", "--exclude-standard").splitlines():
            out.append(("A", None, path))
    return out


def changed_lines(repo, base, head):
    out, path = defaultdict(list), None
    for line in git(repo, "diff", "-U0", "-M", base, *([head] if head else [])).splitlines():
        if line.startswith("+++ ") or line.startswith("--- "):
            if line[4:6] in ("a/", "b/"):
                path = line[6:]
        elif path and line[:1] in "+-":
            out[path].append(line[1:])
    return out


def source_at(repo, tree, path):
    if tree is None:
        full = Path(repo) / path
        return full.read_bytes().decode("utf-8-sig", "replace") if full.is_file() else None
    done = subprocess.run(["git", "-C", str(repo), "show", f"{tree}:{path}"], capture_output=True)
    return done.stdout.decode("utf-8-sig", "replace") if done.returncode == 0 else None


def shadowed(source):
    """同一個範圍裡重複定義的函式或類別：後面的會蓋掉前面的，合併兩份修改時最常留下。"""
    try:
        tree = ast.parse(source or "")
    except (SyntaxError, ValueError):
        return set()
    out = set()
    kinds = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    for prefix, body in [("", tree.body), *((c.name + ".", c.body) for c in ast.walk(tree) if isinstance(c, ast.ClassDef))]:
        seen = set()
        for node in body:
            if isinstance(node, kinds) and not any(
                    ast.unparse(d).endswith((".setter", ".getter", ".deleter", "overload")) or "register" in ast.unparse(d)
                    for d in node.decorator_list):
                if node.name in seen:
                    out.add(prefix + node.name)
                seen.add(node.name)
    return out


def repeated_keys(source):
    """同一個字典常值裡重複的鍵：只有最後一個有效。"""
    try:
        tree = ast.parse(source or "")
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            seen = set()
            for key, value in zip(node.keys, node.values):
                if isinstance(key, ast.Constant):
                    mark = (type(key.value).__name__, key.value)
                    if mark in seen:
                        out.append((key.lineno, repr(key.value)))
                    seen.add(mark)
    return out


class Change:
    """一次修改：哪些函式、常數與資源變了。"""

    def __init__(self, repo, base, head):
        self.files = changed_files(repo, base, head)
        self.lines = changed_lines(repo, base, head)
        self.functions, self.removed, self.constants = {}, {}, {}
        self.tests, self.resources, self.deleted_files, self.formatting = [], [], [], []
        self.hashes, self.before, self.shadowed = {}, {}, []
        for status, old, new in self.files:
            path = new or old
            if path.startswith("tests/") and path.endswith(".py"):
                if new:
                    self.tests.append(new)
                continue
            if path.startswith(IGNORED) and not path.startswith("twobyteasr/acceptance/"):
                continue
            if not path.endswith(".py"):
                self.resources.append(path)
                continue
            old_text = source_at(repo, base, old) if old else None
            new_text = source_at(repo, head, new) if new else None
            before = scan(old, old_text or "") if old else None
            after = scan(new, new_text or "") if new else None
            self.shadowed += [f"{new}::{name}" for name in sorted(shadowed(new_text) - shadowed(old_text))]
            known = {key for _, key in repeated_keys(old_text)}
            self.shadowed += [f"{new}:{line} 字典鍵 {key}" for line, key in repeated_keys(new_text) if key not in known]
            if new and after is None:
                self.functions[new, "<module>"] = "無法解析"
                continue
            a, b = (before or {}).get("functions", {}), (after or {}).get("functions", {})
            touched = False
            for qual, item in b.items():
                self.hashes[path, qual] = item[2]
                if qual == "<module>":
                    continue
                if qual not in a:
                    self.functions[path, qual] = "新增"
                    touched = True
                elif a[qual][2] != item[2]:
                    self.functions[path, qual] = "修改"
                    self.before[path, qual] = a[qual][2]
                    touched = True
            for qual in a:
                if qual not in b and qual != "<module>":
                    self.removed[old, qual] = path
                    touched = True
            ca, cb = (before or {}).get("constants", {}), (after or {}).get("constants", {})
            names = {n for n in {*ca, *cb} if ca.get(n) != cb.get(n)}
            if names:
                self.constants[path] = sorted(names)
                touched = True
            if status == "D":
                self.deleted_files.append(old)
            elif not touched and a.get("<module>", [0, 0, 0])[2] != b.get("<module>", [0, 0, 1])[2]:
                self.functions[path, "<module>"] = "模組層級"
            elif not touched and status == "M":
                self.formatting.append(path)


# --- analysis -----------------------------------------------------------------------------------

def modules_in(paths):
    return {p[:-12 if p.endswith("/__init__.py") else -3].replace("/", ".") for p in paths}


def dangling(index, modules):
    """匯入了 twobyteasr 底下不存在的模組：{(檔案, 目標)}"""
    out = set()
    packages = {m.rsplit(".", k)[0] for m in modules for k in range(1, m.count(".") + 1)}
    for path, item in index.files.items():
        for module, name, _ in item["imports"]:
            if module.startswith("twobyteasr") and module not in modules and module not in packages:
                out.add((path, module))
    return out


class Analysis:
    def __init__(self, repo, base, head, *, cache=None):
        self.repo, self.head = repo, head
        self.index = Index(repo, head, cache=cache, wanted=wanted)
        self.change = Change(repo, base, head)
        self.coverage = Coverage(load("coverage.json.xz", {}), self.index.files)
        self.history = load("history.json", {"fixes": [], "regressions": []})
        self.lineage = load("function_history.json.xz", {"versions": [], "functions": {}})
        self.cochange = load("cochange.json", {})
        self.base = base
        self.new_files = {new for status, _, new in self.change.files if status == "A" and new}
        self.touched_files = {new for _, _, new in self.change.files if new}

    def callers_of(self, unit):
        """會用到這個函式的函式。

        整個檔案都是新的時，沒改過又沒有匯入它的檔案不可能用到它；名稱相同只是巧合。
        """
        parents = self.index.callers().get(unit, ())
        if unit[0] not in self.new_files:
            return parents
        near = {unit[0], *self.index.importers.get(unit[0], ()), *self.touched_files}
        return {p for p in parents if p[0] in near}

    # 受影響的程式單元：{(檔案, 函式): 距離}
    def reach(self, depth=2):
        start = {unit: 0 for unit, kind in self.change.functions.items()}
        for path, names in self.change.constants.items():
            start.setdefault((path, "<module>"), 0)
            for unit in self.users_of_constants(path, names):
                start.setdefault(unit, 0)
        for (path, qual), now in self.change.removed.items():
            for unit in self.users_of_name(now, qual.rsplit(".", 1)[-1]):
                start.setdefault(unit, 1)
        seen, edge = dict(start), list(start)
        for step in range(1, depth + 1):
            following = []
            for unit in edge:
                if unit[1] == "<module>":
                    continue
                parents = self.callers_of(unit)
                if len(parents) > 40:        # 到處都用的工具函式：不再往外擴，改由動態覆蓋決定
                    continue
                for parent in parents:
                    if parent not in seen:
                        seen[parent] = step
                        following.append(parent)
            edge = following
        return seen

    def users_of_constants(self, path, names):
        out = []
        item = self.index.files.get(path)
        if not item:
            return out
        short = {n.split(".")[-1] for n in names}
        top = {n for n in names if "." not in n}
        for qual, references in item["references"].items():
            if any(r in top or r.partition(".")[2] in short for r in references):
                out.append((path, qual))
        module = path[:-3].replace("/", ".")
        for user in self.index.importers.get(path, ()):
            if user.startswith("tests/"):
                continue
            other = self.index.files[user]
            aliases = {alias for m, n, alias in other["imports"] if m == module and n in top}
            holders = {alias for m, n, alias in other["imports"] if f"{m}.{n}" == module or (m == module and not n)}
            if not aliases and not holders:
                continue
            for qual, references in other["references"].items():
                if any(r in aliases or (r.partition(".")[0] in holders and r.partition(".")[2] in top) for r in references):
                    out.append((user, qual))
        return out

    def users_of_name(self, path, name):
        out = []
        for user in {path, *self.index.importers.get(path, ())}:
            item = self.index.files.get(user)
            if not item or user.startswith("tests/"):
                continue
            for qual, references in item["references"].items():
                if any(r == name or r.endswith("." + name) for r in references):
                    out.append((user, qual))
        return out

    def rollbacks(self):
        """新寫法等於更早某一版的寫法，而對照版本不是這樣寫：中間那幾版的修改會被抹掉。"""
        limit = git(self.repo, "show", "-s", "--format=%cI", self.base).strip().replace("Z", "+00:00")
        limit = datetime.fromisoformat(limit)
        versions = [v for v in self.lineage["versions"] if datetime.fromisoformat(v[2]) <= limit]
        out = []
        for (path, qual), kind in self.change.functions.items():
            now = self.change.hashes.get((path, qual))
            if kind == "無法解析" or now is None:
                continue
            row = self.lineage["functions"].get(path, {}).get(qual, ())
            seen = [(versions[i][0], h) for i, h in row if i < len(versions)]
            same = [k for k, (_, h) in enumerate(seen) if h == now]
            if not same:
                continue
            later = [v for v, h in seen[same[-1] + 1:] if h] or ["最近一次發行之後"]
            if kind == "修改" or len(seen) > same[-1] + 1:
                out.append(dict(path=path, function=qual, same_as=seen[same[-1]][0], undoes=later,
                                action="恢復已刪除的寫法" if kind == "新增" else "退回舊寫法"))
        for (path, qual), now in self.change.removed.items():
            row = self.lineage["functions"].get(now, {}).get(qual, ())
            seen = [versions[i][0] for i, _ in row if i < len(versions)]
            if not seen or (len(seen) == 1 and seen[0] in [v[0] for v in versions[-2:]]):
                out.append(dict(path=path, function=qual, same_as="加入之前", undoes=seen or ["最近一次發行之後"], action="刪除最近才加入的函式"))
        return out

    def missing_imports(self):
        now = dangling(self.index, modules_in(python_files(self.repo, self.head)))
        before = modules_in(python_files(self.repo, self.base))
        renamed = {new: old for _, old, new in self.change.files if new}
        new = []
        for path, module in sorted(now):
            old = scan(path, source_at(self.repo, self.base, renamed.get(path, path)) or "") if module not in before else None
            if not old or not any(m == module for m, _, _ in old["imports"]):       # 對照版本就已經壞掉的不重複報
                new.append((path, module))
        for (path, qual), current in self.change.removed.items():
            if "." in qual:
                continue
            module = current[:-3].replace("/", ".")
            target = self.index.files.get(current)
            if target and (qual in target["constants"] or any(a == qual for _, _, a in target["imports"])):
                continue
            for user in self.index.importers.get(current, ()):
                if any(m == module and n == qual for m, n, _ in self.index.files[user]["imports"]):
                    new.append((user, f"{module}.{qual}"))
        return sorted(set(new)), len(now)

    def past_problems(self, reach):
        by_unit = defaultdict(list)
        for item in self.history["fixes"]:
            for unit in item["functions"]:
                by_unit[tuple(unit.split("::", 1))].append(item)
        near = {unit: d for unit, d in reach.items()}
        edges = self.index.edges()
        for unit, distance in list(reach.items()):
            if distance == 0:
                for callee in edges.get(unit, ()):
                    near.setdefault(callee, 1)
        found = {}
        for unit, distance in near.items():
            for item in by_unit.get(unit, ()):
                if item["id"] not in found or found[item["id"]][0] > distance:
                    found[item["id"]] = (distance, "::".join(unit), item)
        rank = sorted(found.values(), key=lambda t: (t[0], len(t[2]["functions"]), t[2]["id"]))
        return [dict(distance=d, through=u, **{k: i[k] for k in ("id", "version", "test", "failure", "note") if k in i}) for d, u, i in rank]

    def select(self, reach, budget, seconds):
        cov, tests = self.coverage, {}
        exists = {p for p in self.index.files if p.startswith("tests/") and p.rsplit("/", 1)[-1].startswith("test_")}
        order = {name: i for i, name in enumerate(cov.tests)}

        def add(name, score, reason, must=False, limit=None):
            if name not in exists:
                return
            row = tests.setdefault(name, dict(score=0.0, reasons=[], must=False, far=0.0))
            if limit is not None:        # 間接的理由再多，也不能壓過直接的理由
                score = max(0.0, min(score, limit - row["far"]))
                row["far"] += score
            row["score"] += score
            row["must"] |= must
            if reason not in row["reasons"] and len(row["reasons"]) < 5:
                row["reasons"].append(reason)

        for name in self.change.tests:
            if name in exists:
                add(name, 100, "這次改動的測試", must=True)
            else:
                for user in self.index.importers.get(name, ()):
                    add(user, 5, f"使用改動過的測試輔助檔 {name}")
        # 歷史修復的重播反例
        direct = {unit for unit, d in reach.items() if d == 0}
        for item in self.history["fixes"]:
            hit = [u for u in item["functions"] if tuple(u.split("::", 1)) in direct]
            if hit:
                add(item["test"], 6 + 4 / len(item["functions"]), f"{item['version']} 修過同一個函式 {hit[0].split('::')[-1]}", must=True)
        # 動態覆蓋
        uncovered, wide, per_unit = [], [], {}
        size = lambda i: cov.sizes[i] if i < len(cov.sizes) else 1000
        for unit in sorted(direct):
            path, qual = unit
            if not product(path):
                continue
            who = cov.covering(path, qual)
            if not who:
                if qual != "<module>":
                    uncovered.append("::".join(unit))
                continue
            per_unit[unit] = who
            weight = 3 / math.log2(1 + len(who)) if len(who) > 1 else 4
            if len(who) > 400:
                wide.append((f"{path}::{qual}", len(who)))
            words = {w for w in re.split(r"[^a-z0-9]+|_", (Path(path).stem + " " + qual).lower()) if len(w) > 3}
            for i in who:
                name = cov.tests[i]
                focus = 1 / math.log2(4 + size(i) / 50)
                shared = len(words & set(re.split(r"[^a-z0-9]+|_", name.lower())))
                add(name, weight * focus * (1 + 0.6 * min(3, shared)), f"執行過 {qual}")
        # 靜態：匯入改動的模組，且用到改動的名稱；或以文字指到改動的檔案
        changed_names = defaultdict(set)
        for path, qual in direct:
            changed_names[path].add(qual.rsplit(".", 1)[-1])
            changed_names[path].add(qual.split(".")[0])
        for path in {p for p, _ in direct} | set(self.change.deleted_files):
            names = changed_names.get(path, set())
            for user in self.index.importers.get(path, ()):
                if user not in exists:
                    continue
                used = {r.rsplit(".", 1)[-1] for refs in self.index.files[user]["references"].values() for r in refs}
                used |= {n for _, n, _ in self.index.files[user]["imports"]}
                hit = names & used
                fresh = user not in order
                if hit or fresh:
                    add(user, (2.0 if hit else 0.4) * (1.5 if fresh else 1), f"直接使用 {sorted(hit)[0]}" if hit else f"匯入 {path}（尚無覆蓋資料）")
        changed_paths = {p for _, a, b in self.change.files for p in (a, b) if p}
        for path in changed_paths:
            base_name = path.rsplit("/", 1)[-1]
            if base_name in ("__init__.py", "README.md"):
                continue
            for name in exists:
                strings = self.index.files[name]["strings"]
                if any(s == path or s.endswith("/" + base_name) or (s == base_name and not path.endswith(".py")) for s in strings):
                    add(name, 2.5, f"讀取 {base_name}")
        for path in self.change.resources:
            base_name = path.rsplit("/", 1)[-1]
            for user, item in self.index.files.items():
                if product(user) and any(s == base_name or s.endswith("/" + base_name) for s in item["strings"]):
                    for i in cov.any_of(user):
                        add(cov.tests[i], 0.3, f"{user} 會載入 {base_name}")
        # 覆蓋資料之後才加入的測試若（經過新檔案）匯入該檔案，只能說「還沒有紀錄」，不能說沒有測試
        def newly_tested(path):
            seen, edge = {path}, [path]
            while edge:
                users = {u for p in edge for u in self.index.importers.get(p, ())} - seen
                if any(u in exists and u not in order for u in users):
                    return True
                seen |= users
                edge = [u for u in users if u in self.new_files]
            return False

        fresh_files = {p for p in {u.split("::")[0] for u in uncovered} if newly_tested(p)}
        unknown = [u for u in uncovered if u.split("::")[0] in fresh_files]
        uncovered = [u for u in uncovered if u.split("::")[0] not in fresh_files]
        # 沒有測試執行到的函式：往上找呼叫者
        for text in uncovered:
            unit, seen, edge = tuple(text.split("::", 1)), set(), [tuple(text.split("::", 1))]
            for step in range(1, 4):
                edge = [p for u in edge for p in self.callers_of(u) if p not in seen][:60]
                seen.update(edge)
                for path, qual in edge:
                    for i in list(cov.covering(path, qual))[:40]:
                        add(cov.tests[i], 0.8 / step, f"執行過呼叫者 {qual}（{unit[1]} 本身沒有測試執行到）", limit=2.0)
        # 挑選：先讓每個改動的函式都有最專注的測試，再依分數補到預算
        chosen, spent = [], 0.0
        cost = lambda name: cov.seconds[order[name]] if name in order and order[name] < len(cov.seconds) else 5.0

        def take(name):
            nonlocal spent
            if name in chosen or name not in tests:
                return
            chosen.append(name)
            spent += cost(name)

        for name, row in tests.items():
            if row["must"]:
                take(name)
        ranked = sorted(tests, key=lambda n: (-tests[n]["score"], cost(n), n))
        need = 3
        for unit, who in sorted(per_unit.items(), key=lambda t: len(t[1])):
            names = [cov.tests[i] for i in who]
            have = sum(n in chosen for n in names)
            for name in sorted((n for n in names if n in tests), key=lambda n: (-tests[n]["score"], cost(n))):
                if have >= need or len(chosen) >= budget:
                    break
                if name not in chosen:
                    take(name)
                    have += 1
        for name in ranked:
            if len(chosen) >= budget or (seconds and spent >= seconds):
                break
            take(name)
        chosen.sort(key=lambda n: (-tests[n]["score"], n))
        return dict(
            run=[dict(file=n, score=round(tests[n]["score"], 2), reasons=tests[n]["reasons"], seconds=round(cost(n), 1),
                      known_failures=cov.known.get(n, 0)) for n in chosen],
            others=[n for n in ranked if n not in set(chosen)], uncovered=uncovered, unknown=unknown, wide=wide,
            seconds=round(sum(cost(n) for n in chosen)), total=len(exists))

    def companions(self):
        """歷史上常一起改、這次沒有改到的檔案。"""
        touched = {p for _, a, b in self.change.files for p in (a, b) if p}
        out = {}
        for path in touched:
            for other, share, times in self.cochange.get(path, ()):
                if other not in touched and other in self.index.files and (other not in out or out[other][1] < share):
                    out[other] = (path, share, times)
        return [dict(file=f, with_file=p, share=s, times=n) for f, (p, s, n) in sorted(out.items(), key=lambda t: -t[1][1])[:12]]

    def report(self, budget=80, seconds=None, depth=2):
        reach = self.reach(depth)
        units = ["::".join(u) for u, d in reach.items() if d == 0]
        touched = sorted({p for _, a, b in self.change.files for p in (a, b) if p})
        features = {}
        for (path, qual), distance in reach.items():
            if not product(path):
                continue
            for k, module in enumerate(modules_of(path)):
                row = features.setdefault(module, dict(direct=0, near=0, examples=[]))
                row["direct" if distance == 0 else "near"] += 1 if k == 0 or distance == 0 else 0
                if len(row["examples"]) < 4 and (distance == 0 or not row["direct"]):
                    row["examples"].append(f"{path}::{qual}")
        for path in self.change.resources:
            for module in modules_of(path):
                features.setdefault(module, dict(direct=0, near=0, examples=[]))["examples"].append(path)
        tests = self.select(reach, budget, seconds)
        missing, known_missing = self.missing_imports()
        regressions = [r for r in self.history.get("regressions", ()) if any(tuple(f.split("::", 1)) in reach for f in r.get("functions", ()))]
        return dict(
            base=self.base, files=touched, functions={"::".join(k): v for k, v in sorted(self.change.functions.items())},
            removed=["::".join(k) for k in sorted(self.change.removed)], constants=self.change.constants,
            formatting_only=self.change.formatting,
            features=dict(sorted(features.items(), key=lambda t: (-t[1]["direct"], -t[1]["near"]))),
            shadowed=self.change.shadowed, rollbacks=self.rollbacks(), missing_imports=[dict(file=p, missing=m) for p, m in missing],
            known_missing_imports=known_missing, past_problems=self.past_problems(reach), regressions=regressions,
            data=data_flags([*units, *touched], self.change.lines),
            manual=manual_checks([*units, *(p for p in touched if not p.startswith("tests/"))]),
            companions=self.companions(), tests=tests, coverage_base=self.coverage.base)


# --- output -------------------------------------------------------------------------------------

def render(r, limit=25):
    out = []
    say = out.append
    say(f"# 修改影響分析（對照 {r['base']}）\n")
    say(f"改動 {len(r['files'])} 個檔案：函式 {len(r['functions'])} 個修改或新增、{len(r['removed'])} 個刪除，"
        f"常數或類別屬性 {sum(map(len, r['constants'].values()))} 個。" + (f"另有 {len(r['formatting_only'])} 個檔案只改了排版或註解。" if r["formatting_only"] else ""))
    if r["missing_imports"]:
        say("\n## ✗ 會直接壞掉：匯入的目標不存在\n")
        for item in r["missing_imports"][:limit]:
            say(f"- `{item['file']}` 匯入 `{item['missing']}`")
    if r["shadowed"]:
        say("\n## ✗ 重複定義：後面的會蓋掉前面的\n")
        for item in r["shadowed"][:limit]:
            say(f"- `{item}`")
    if r["rollbacks"]:
        say("\n## ✗ 請先確認：函式退回舊版的寫法\n")
        say("新的寫法與更早版本完全相同，中間版本的修改會消失。歷史上多次修正就是這樣被整包覆蓋掉的。\n")
        for item in r["rollbacks"][:limit]:
            say(f"- `{item['path']}::{item['function']}`：{item['action']}（與 {item['same_as']} 相同），會抹掉 {'、'.join(item['undoes'])} 的修改")
        if len(r["rollbacks"]) > limit:
            say(f"- 另有 {len(r['rollbacks']) - limit} 個，見 JSON 輸出。")
    say("\n## 可能受影響的功能\n")
    say("| 功能 | 直接改到的函式 | 會用到它們的函式 | 例子 |\n|---|--:|--:|---|")
    for name, row in r["features"].items():
        if name != "其他":
            say(f"| {name} | {row['direct']} | {row['near']} | {'、'.join('`' + e.split('/')[-1] + '`' for e in row['examples'][:2])} |")
    if r["regressions"]:
        say("\n## 這裡有已由反例證實的歷史回歸\n")
        for item in r["regressions"][:limit]:
            say(f"- **{item['id']}** {item['title']}（{item['introduced']} 引入，{'現在仍存在' if item.get('open') else item.get('fixed', '') + ' 修復'}）")
    say("\n## 同一呼叫鏈上修過的問題\n")
    if not r["past_problems"]:
        say("沒有找到重播過的歷史修復。這不代表安全，只代表資料庫裡沒有。")
    for item in r["past_problems"][:limit]:
        near = "同一個函式" if item["distance"] == 0 else f"距離 {item['distance']}"
        say(f"- {item['version']}｜{near} `{item['through'].split('/')[-1]}`｜`{item['test']}`：{item['failure'][:110]}")
    if len(r["past_problems"]) > limit:
        say(f"- 另有 {len(r['past_problems']) - limit} 筆，見 JSON 輸出。")
    t = r["tests"]
    say(f"\n## 要執行的測試：{len(t['run'])} 個檔案（全部共 {t['total']} 個），單一行程約 {max(1, round(t['seconds'] / 60))} 分鐘\n")
    say("| 測試 | 理由 |\n|---|---|")
    for item in t["run"][:limit]:
        note = f"（1.3.3 在 Linux 上原本就有 {item['known_failures']} 個失敗）" if item["known_failures"] else ""
        say(f"| `{item['file'][6:]}` | {'；'.join(item['reasons'][:2])}{note} |")
    if len(t["run"]) > limit:
        say(f"\n其餘 {len(t['run']) - limit} 個見 `--tests-out` 或 `--json`。")
    if t["others"]:
        say(f"\n另有 {len(t['others'])} 個測試檔也碰得到這次的修改，超過預算沒有列入；發佈前用 `--budget 0` 全部列出。")
    if t["unknown"]:
        say(f"\n另有 {len(t['unknown'])} 個改動的函式有新的測試匯入它們的檔案，但覆蓋資料比這些測試舊，無法確認是否執行到。更新方式見 README。")
    if t["uncovered"]:
        say(f"\n**沒有任何測試執行到的改動函式（{len(t['uncovered'])} 個）：**")
        for name in t["uncovered"][:limit]:
            say(f"- `{name}`")
    if r["data"]:
        say("\n## 涉及舊格式、儲存或使用者資料\n")
        for item in r["data"]:
            say(f"- **{item['kind']}**：{item['check']}\n  - 依據：{'、'.join('`' + b + '`' for b in item['because'][:3])}")
    if r["manual"]:
        say("\n## 需要人工確認的操作\n")
        for item in r["manual"]:
            say(f"- **{item['kind']}**：{item['check']}")
    if r["companions"]:
        say("\n## 歷史上常一起改、這次沒有改到\n")
        for item in r["companions"][:8]:
            say(f"- `{item['file']}`（與 `{item['with_file'].split('/')[-1]}` 在小型提交中 {item['times']} 次一起改）")
    say(f"\n覆蓋資料取自 {r['coverage_base'][:8] or '（未建立）'}。之後新增的函式沒有動態資料，只能靠參照圖；大改之後請重建，見 README。")
    return "\n".join(out) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=".")
    parser.add_argument("--base", default="HEAD", help="對照的版本：提交、分支或發行版號（預設 HEAD）")
    parser.add_argument("--head", help="新版本；省略時使用工作樹")
    parser.add_argument("--patch", nargs="+", help="分析尚未套用的補丁（套在 --base 上）")
    parser.add_argument("--budget", type=int, default=80, help="最多選幾個測試檔；0 表示全部")
    parser.add_argument("--minutes", type=float, help="單一行程的時間上限")
    parser.add_argument("--json", help="完整結果寫到這個檔案")
    parser.add_argument("--tests-out", help="測試清單寫到這個檔案，可用 pytest @檔案 執行")
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--cache", help="索引快取檔（預設在 .git 內）")
    parser.add_argument("--fail-on-risk", action="store_true", help="有失效匯入、重複定義或退回舊寫法時以 2 結束，可放進 CI")
    args = parser.parse_args(argv)
    try:
        repo = git(args.repo, "rev-parse", "--show-toplevel").strip()
    except subprocess.CalledProcessError:
        repo = args.repo          # 沒有工作樹的倉庫；只能用 --base 與 --head 比較
    versions = []
    releases = {r["version"]: r["commit"] for r in json.loads((HERE.parent / "replay/releases.json").read_text("utf-8"))}
    for name in filter(None, (args.base, args.head)):
        name = releases.get(name, name)
        try:
            versions.append(git(repo, "rev-parse", "--verify", name + "^{commit}").strip())
        except subprocess.CalledProcessError:
            parser.error(f"找不到版本 {name}。淺層複製請先執行 git fetch --unshallow。")
    base, head = versions[0], versions[1] if args.head else None
    if args.patch:
        head = tree_of_patch(repo, base, *args.patch)
    analysis = Analysis(repo, base, head, cache=args.cache)
    if not analysis.change.files:
        print("沒有任何修改。")
        return 0
    result = analysis.report(args.budget or 10**6, args.minutes and args.minutes * 60)
    result["base"] = args.base
    if args.json:
        Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=1), "utf-8")
    if args.tests_out:
        Path(args.tests_out).write_text("\n".join(item["file"] for item in result["tests"]["run"]) + "\n", "utf-8")
    sys.stdout.reconfigure(encoding="utf-8") if hasattr(sys.stdout, "reconfigure") else None
    print(render(result, args.limit))
    return 2 if args.fail_on_risk and (result["missing_imports"] or result["shadowed"] or result["rollbacks"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
