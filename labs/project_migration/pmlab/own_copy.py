"""One project of your own through the matrix - a copy that you are allowed to use, never the original.

    python -m pmlab.own_copy <project.2byteproj> [--versions v1.2.3 v1.3.3] [--report <new file.md>]

The file and its attachments are copied into the laboratory's own folder and the copies are used. The original is read
twice: its SHA-256 before and after has to be the same. The report names fields, counts and lengths and never a text, a
path or a name out of the project, so it can be passed on."""
from __future__ import annotations

import argparse
import hashlib
import re
import shutil
import sys
from pathlib import Path

from . import digest, matrix, runner, sources, strategy


def _sum(paths):
    return {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}


def shown(path):
    """A field name without the ids in it, which may be somebody's names: ``cues/<id>/text``."""
    keep = r"[A-Za-z_][A-Za-z0-9_]*|\d+|#order"
    parts = path.split("/")
    return "/".join(part if re.fullmatch(keep, part) and not (at and parts[at - 1] in digest.IDENTITY) else "<id>"
                    for at, part in enumerate(parts))


def examine(project, versions):
    project = Path(project).resolve()
    raw = digest.read(project, resolve=False)
    files = [project, *(project.parent / name for name in strategy.external(raw))]
    before = _sum(files)
    bench, rows = matrix.Bench(runner.sandbox("own")), []
    try:
        home = bench.folder / "home"
        for source in sources.select(versions):
            copy = bench.folder / "trials" / source.name / "project.2byteproj"
            for path in files:
                target = copy if path == project else copy.parent / path.relative_to(project.parent)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, target)
            first = digest.read(copy)
            with runner.Worker(source, bench.folder) as version:
                answer = version("run", path=str(copy), save=str(copy), home=str(home))
            row = matrix.refused(answer) if not answer["ok"] else matrix.judge(first, digest.read(copy))
            rows.append(dict(version=source.name, foretold=strategy.forecast(raw, source.name), **row))
    finally:
        shutil.rmtree(bench.folder, ignore_errors=True)
    if _sum(files) != before:
        raise SystemExit("原始檔案在測試期間改變了。實驗室只讀取它；請確認是不是另一個程式正在存檔。")
    return raw, rows


def report(raw, rows):
    count = digest.summary(raw)
    lines = ["# 工程副本相容性檢查", "", "| 項目 | 數量 |", "|---|---|"]
    lines += [f"| {name} | {value} |" for name, value in count.items() if isinstance(value, int)]
    lines += ["", "| 版本 | 預測 | 實測 | 遺失或改變的欄位（只列名稱與數量） |", "|---|---|---|---|"]
    for row in rows:
        fields = {}
        for item in row["rows"]:
            fields[shown(item["path"])] = fields.get(shown(item["path"]), 0) + 1
        why = "、".join(f"`{name}`×{times}" for name, times in fields.items()) or (row.get("error") or "")
        lines.append(f"| {row['version']} | {row['foretold']} | {row['outcome']}（{row['lost']}） | {why} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("project", type=Path)
    parser.add_argument("--versions", nargs="*", default=list(matrix.MINORS))
    parser.add_argument("--report", type=Path)
    options = parser.parse_args()
    text = report(*examine(options.project, options.versions))
    if options.report:
        if options.report.exists():
            raise SystemExit(f"不覆寫已有的檔案：{options.report}")
        options.report.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
