#!/usr/bin/env python3
"""函式層級的 SZZ：從一次修復往回找「被修掉的那幾行」最早出現在哪個發行版。

    python szz.py --repo . --fix 0.8.8 [--function twobyteasr/x.py::Class.method …] [--json out.json]
    python szz.py --repo . --patch fix.patch                 # 還沒套用的修復，對照最新的發行版

做法：比較修復版與前一版的同一個函式（以 AST 還原的文字，註解與排版不算），取出被刪除或改寫的敘述；
往回逐版找這些敘述最早連續存在的版本。只有新增、沒有刪除的修復，改用「修復前的函式內容最早出現的版本」。
輸出一律是「推定」，要用 replay.py 在該版與其前一版重播反例後才算證實。
"""
from __future__ import annotations

import argparse
import ast
import difflib
import functools
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "replay"))
import replay  # noqa: E402


class History:
    def __init__(self, repo):
        self.repo = str(repo)
        self.versions = [(row["version"], row["commit"]) for row in replay.releases()]
        self.order = [name for name, _ in self.versions]
        self.commit = dict(self.versions)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.repo, *args], capture_output=True).stdout.decode("utf-8", "replace")

    @functools.lru_cache(400)
    def functions(self, version, path):
        """{函式: 正規化後的敘述行}；找不到檔案時沿著改名往回找。"""
        try:
            tree = ast.parse(self.git("show", f"{self.commit[version]}:{path}"))
        except (SyntaxError, ValueError):
            return {}
        out = {}

        def walk(body, prefix):
            for node in body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    first = node.body[0]
                    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                        node.body = node.body[1:] or [ast.Pass()]
                    out[prefix + node.name] = [line.strip() for line in ast.unparse(node).split("\n") if line.strip()]
                elif isinstance(node, ast.ClassDef):
                    walk(node.body, prefix + node.name + ".")

        walk(tree.body, "")
        return out

    def names_of(self, version):
        return self._names(version)

    @functools.lru_cache(100)
    def _names(self, version):
        return frozenset(self.git("ls-tree", "-r", "--name-only", self.commit[version]).split("\n"))

    def text(self, version, path, qual):
        found = self.functions(version, path).get(qual) if path in self._names(version) else None
        if found is None:                       # 0.8.2 把扁平的套件改成分類資料夾：用同名檔案接上
            stem = path.rsplit("/", 1)[-1]
            others = [p for p in self._names(version) if p.rsplit("/", 1)[-1] == stem and p != path and not p.startswith("tests/")]
            if len(others) == 1:
                found = self.functions(version, others[0]).get(qual)
        return found

    def changed(self, before, after, path):
        a, b = self.functions(before, path), self.functions(after, path)
        return [name for name in {**a, **b} if a.get(name) != b.get(name)]

    def presume(self, fix, path, qual):
        """回傳 {introduced, basis, lines}，introduced 是版本名稱。"""
        place = self.order.index(fix)
        if not place:
            return None
        return self.trace(place, path, qual, self.text(self.order[place - 1], path, qual), self.text(fix, path, qual))

    def trace(self, place, path, qual, old, new):
        """old 是第 place 版之前的寫法，new 是修好的寫法。"""
        if old is None:
            return dict(introduced=None, basis="修復版才有這個函式", lines=[])
        gone = []
        if new is not None:
            for tag, i1, i2, _j1, _j2 in difflib.SequenceMatcher(a=old, b=new, autojunk=False).get_opcodes():
                if tag in ("replace", "delete"):
                    gone += old[i1:i2]
        else:
            gone = old
        since = self.order[place - 1]
        for version in reversed(self.order[:place]):
            now = self.text(version, path, qual)
            if now is None or (now != old if not gone else not set(gone) <= set(now)):
                break
            since = version
        return dict(introduced=since, basis="被改掉的敘述" if gone else "只新增：修復前的函式內容", lines=gone[:6])

    def of_patch(self, *patches):
        """還沒套用的修復：以最新的發行版為修復前。"""
        sys.path.insert(0, str(HERE.parent / "impact"))
        from impact import tree_of_patch

        last = self.order[-1]
        after = tree_of_patch(self.repo, self.commit[last], *patches)
        self.commit["patched"] = after
        names = [n for n in self.git("diff", "--name-only", self.commit[last], after, "--", "*.py").split() if not n.startswith("tests/")]
        return [dict(file=path, function=qual, **self.trace(len(self.order), path, qual, self.functions(last, path).get(qual),
                                                              self.functions("patched", path).get(qual)))
                for path in names for qual in self.changed(last, "patched", path)]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--fix", help="修復所在的發行版")
    parser.add_argument("--patch", nargs="+", help="還沒套用的補丁，可以依序給好幾個")
    parser.add_argument("--function", nargs="*", default=[], help="檔案::函式；省略時列出該版改過的全部產品函式")
    parser.add_argument("--json")
    args = parser.parse_args()
    if bool(args.fix) == bool(args.patch):
        parser.error("--fix 與 --patch 擇一")
    history = History(args.repo)
    if args.patch:
        return show(history.of_patch(*args.patch), args.json)
    previous = history.order[history.order.index(args.fix) - 1]
    chosen = [item.split("::", 1) for item in args.function]
    if not chosen:
        names = history.git("diff", "--name-only", history.commit[previous], history.commit[args.fix], "--", "*.py").split()
        chosen = [(path, qual) for path in names if not path.startswith("tests/") for qual in history.changed(previous, args.fix, path)]
    rows = [dict(file=path, function=qual, **(history.presume(args.fix, path, qual) or {})) for path, qual in chosen]
    show(rows, args.json)


def show(rows, target):
    for row in rows:
        print(f"{row.get('introduced') or '—':<16} {row['file']}::{row['function']}  （推定；{row['basis']}）")
    if target:
        Path(target).write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")


if __name__ == "__main__":
    main()
