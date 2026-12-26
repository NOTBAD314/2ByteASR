#!/usr/bin/env python3
"""結構掃描：蓋掉的定義、重複的字典鍵、重複實作、舊格式相容程式碼、各自實作的檔案替換。

    python structure.py --repo . [--out ../data/structure.json]

只讀目前工作樹；不需要安裝產品的相依套件。
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "impact"))
from impact import repeated_keys, shadowed  # noqa: E402
from modules import modules_of, product  # noqa: E402

LEGACY = re.compile(r"legacy|migrat|compat|upgrade_|_old_|old_(?:project|version|format|path|name)|pre_\d|before_\d|_saved_by|from_v\d|backward|deprecated|retired", re.I)
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


def functions(tree):
    def walk(body, prefix):
        for node in body:
            if isinstance(node, FUNCTION):
                yield prefix + node.name, node
            elif isinstance(node, ast.ClassDef):
                yield from walk(node.body, prefix + node.name + ".")
    return walk(tree.body, "")


def body_of(node):
    body = node.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
        body = body[1:]
    return "\n".join(ast.unparse(item) for item in body)


def replaces_a_file(node):
    for call in ast.walk(node):
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "replace":
            owner = call.func.value
            if isinstance(owner, ast.Name) and owner.id == "os" or len(call.args) == 1 and not call.keywords:
                return True
    return False


def scan(repo):
    names = subprocess.run(["git", "-C", str(repo), "ls-files", "*.py"], capture_output=True, text=True, check=True).stdout.split("\n")
    out = dict(shadowed=[], repeated_keys=[], legacy=[], file_replace=[])
    same, named = defaultdict(list), defaultdict(lambda: defaultdict(list))
    for path in names:
        if not path or not product(path):
            continue
        text = (Path(repo) / path).read_text("utf-8-sig", "replace")
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        out["shadowed"] += [f"{path}::{name}" for name in sorted(shadowed(text))]
        out["repeated_keys"] += [f"{path}:{line} {key}" for line, key in repeated_keys(text)]
        for node in ast.walk(tree):
            if isinstance(node, (*FUNCTION, ast.ClassDef)) and LEGACY.search(node.name):
                out["legacy"].append([modules_of(path)[0], path, node.name, node.end_lineno - node.lineno + 1])
        for name, node in functions(tree):
            body = body_of(node)
            lines = node.end_lineno - node.lineno + 1
            key = hashlib.blake2b((ast.unparse(node.args) + body).encode(), digest_size=8).hexdigest()
            if lines >= 4 and body.count("\n") >= 2:
                same[key].append([path, name, lines])
            if "." not in name:
                named[name][key].append(path)
            if replaces_a_file(node):
                out["file_replace"].append(dict(module=modules_of(path)[0], path=path, function=name, fsync="fsync" in body,
                                                retry="PermissionError" in body or "retry" in body or "sleep" in body))
    out["identical"] = sorted((v for v in same.values() if len({row[0] for row in v}) > 1), key=lambda v: -v[0][2] * (len(v) - 1))
    out["same_name"] = sorted(([name, sum(map(len, bodies.values())), len(bodies)] for name, bodies in named.items()
                               if len(bodies) > 3), key=lambda row: -row[1])
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--out")
    parser.add_argument("--limit", type=int, default=15)
    args = parser.parse_args()
    found = scan(args.repo)
    if args.out:
        Path(args.out).write_text(json.dumps(found, ensure_ascii=False, indent=1), "utf-8")
    print(f"蓋掉的定義 {len(found['shadowed'])}；重複的字典鍵 {len(found['repeated_keys'])}")
    for item in (found["shadowed"] + found["repeated_keys"])[: args.limit * 2]:
        print("  ", item)
    print(f"跨檔案完全相同的函式 {len(found['identical'])} 組，多出 {sum(v[0][2] * (len(v) - 1) for v in found['identical'])} 行")
    for group in found["identical"][: args.limit]:
        print(f"   {group[0][2]:>3} 行 × {len(group)}  {group[0][1]}：" + "、".join(row[0] for row in group[:4]))
    print("同名、內容不同的頂層函式：" + "、".join(f"{n}（{a} 處 {b} 種）" for n, a, b in found["same_name"][: args.limit]))
    legacy = Counter()
    for module, _path, _name, lines in found["legacy"]:
        legacy[module] += lines
    print(f"相容程式碼 {len(found['legacy'])} 處 {sum(legacy.values())} 行：" + "、".join(f"{m} {n}" for m, n in legacy.most_common(8)))
    kinds = Counter((row["fsync"], row["retry"]) for row in found["file_replace"])
    print(f"自己替換檔案的函式 {len(found['file_replace'])} 個；沒有等待占用也沒有落盤 {kinds[False, False]} 個")


if __name__ == "__main__":
    main()
