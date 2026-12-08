"""Repository rules that used to be prose in AGENTS.md, as code.

    python -X utf8 scripts/repo_rules.py check      # every rule; exit 1 on a violation
    python -X utf8 scripts/repo_rules.py rotate     # move the oldest dated notes of over-budget docs to docs/history/journal/
    python -X utf8 scripts/repo_rules.py where      # the source tree the daily build comes from

No dependencies.  Only reads git-listed files and the documents named below.
tests/test_repo_rules.py runs each rule, so a violation fails the test run.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
JOURNAL_DIR = "docs/history/journal"

# Size ceilings in bytes.  The first group is what an agent reads at the start
# of every task; the second is opened per task.  A document over its ceiling
# fails `check`; `rotate` moves its oldest dated notes out, word for word.
BUDGETS = {
    "AGENTS.md": 6_000,
    "docs/README.md": 3_000,
    "docs/PROJECT_STATE.md": 16_000,
    "docs/TASKS.md": 6_000,
    "docs/WRITING_GUIDE.md": 6_000,
    "docs/DEVELOPMENT.md": 8_000,
    "ARCHITECTURE.md": 16_000,
    "twobyteasr/README.md": 24_000,
    "docs/RECENT_CHANGES.md": 48_000,
    "docs/CODE_MAP.md": 48_000,
    "docs/VERIFICATION.md": 48_000,
    "docs/KNOWN_ISSUES.md": 120_000,
    "docs/architecture/studio.md": 160_000,
    "docs/architecture/recognition.md": 64_000,
    "docs/architecture/packaging.md": 32_000,
}
# Documents `rotate` may shorten (AGENTS.md and the short guides are edited by hand).
ROTATED = (
    "docs/PROJECT_STATE.md", "docs/RECENT_CHANGES.md", "docs/CODE_MAP.md", "docs/VERIFICATION.md",
    "docs/KNOWN_ISSUES.md", "docs/architecture/studio.md", "docs/architecture/recognition.md",
    "docs/architecture/packaging.md",
)
ROTATE_TO = 0.8  # rotate down to this share of the ceiling, so the next few notes fit
# User data and scratch folders: nothing in them is ever committed.
NEVER_TRACKED = ("tmp/", "reports/", "2ByteASR Projects/")
# Plans created before the date-first naming rule.
LEGACY_PLAN_NAMES = {"round5-completion-gates.md"}
# Evidence files that predate the "one INDEX.md line per archived report" rule.
UNINDEXED_REPORTS = {
    "2026-10-30-review-speaker-multilingual-repair.md", "2026-11-25-external-document-links.json",
    "2026-11-25-haas-and-language-validation.md", "2026-11-26-day1-evidence",
}

_START = re.compile(rb"^(?:\xef\xbb\xbf)?<!--\s*(.+?):start\s*-->\s*$")
_DATE = re.compile(rb"(20\d\d)-(\d\d)-(\d\d)")
_COMPACT_DATE = re.compile(rb"(20\d\d)(\d\d)(\d\d)")
_HEADING = re.compile(rb"^(#{1,6}) ")
_DATED_HEADING = re.compile(rb"^(#{2,6}) (?:\*\*)?20\d\d-\d\d-\d\d")
_DATED_PARAGRAPH = re.compile(rb"^(?:\xef\xbb\xbf)?(?:\*\*)?20\d\d-\d\d-\d\d")
_LINK = re.compile(r"(\]\()([^)\s]+)((?:\s+\"[^\"]*\")?\))")


def _git(*args: str) -> str:
    done = subprocess.run(["git", "-c", "safe.directory=*", "-c", "core.quotepath=off", *args], cwd=ROOT,
                          capture_output=True, timeout=120)
    return done.stdout.decode("utf-8", "replace")


def _read(name: str) -> bytes:
    return (ROOT / name).read_bytes()


# ---------------------------------------------------------------- dated notes

def _block_date(lines: list[bytes], name: bytes = b"") -> str:
    head = b"".join(lines[:3])[:400]
    found = _DATE.search(head) or _COMPACT_DATE.search(name) or _DATE.search(b"".join(lines)[:4000])
    return b"-".join(found.groups()).decode() if found else ""


def find_blocks(lines: list[bytes]) -> list[dict]:
    """Dated notes in a document: marker pairs, dated sections, paragraphs that start with a date."""
    blocks: list[dict] = []
    fenced = False
    index = 0
    count = len(lines)

    def blank(i: int) -> bool:
        return i < count and not lines[i].strip()

    while index < count:
        line = lines[index]
        if line.lstrip().startswith(b"```"):
            fenced = not fenced
            index += 1
            continue
        if fenced:
            index += 1
            continue
        start = _START.match(line)
        dated = _DATED_HEADING.match(line)
        end = None
        name = b""
        if start:
            name = start.group(1)
            closing = re.compile(rb"^<!--\s*" + re.escape(name) + rb":end\s*-->\s*$")
            end = next((j for j in range(index + 1, count) if closing.match(lines[j])), None)
            end = None if end is None else end + 1
        elif dated:
            level = len(dated.group(1))
            end = index + 1
            inner_fence = False
            while end < count:
                if lines[end].lstrip().startswith(b"```"):
                    inner_fence = not inner_fence
                heading = None if inner_fence else _HEADING.match(lines[end])
                if heading and len(heading.group(1)) <= level:
                    break
                if not inner_fence and _START.match(lines[end]) and blank(end - 1):
                    break  # the next note starts its own marker pair
                end += 1
            while end - 1 > index and not lines[end - 1].strip():
                end -= 1
        elif _DATED_PARAGRAPH.match(line) and (index == 0 or blank(index - 1)):
            end = index + 1
            while end < count and lines[end].strip() and not _START.match(lines[end]):
                end += 1
        if end is None:
            index += 1
            continue
        while blank(end):
            end += 1
        blocks.append({"start": index, "end": end, "date": _block_date(lines[index:end], name),
                       "name": name.decode("utf-8", "replace")})
        index = end
    previous = ""
    for block in blocks:  # an undated note sits with the dated one above it
        block["date"] = previous = block["date"] or previous
    return blocks


def _drop_repeated_sections(lines: list[bytes]) -> bytes:
    """Remove a title or section that repeats an earlier one word for word (a merge pasted the file twice)."""
    sections: list[list[bytes]] = [[]]
    fenced = False
    for line in lines:
        if line.lstrip().startswith(b"```"):
            fenced = not fenced
        if not fenced and re.match(rb"^#{1,2} ", line):
            sections.append([])
        sections[-1].append(line)
    seen: set[bytes] = set()
    kept: list[bytes] = []
    for section in sections:
        text = b"".join(section)
        key = hashlib.sha256(b" ".join(text.split())).digest()
        if text.strip() and key in seen and re.match(rb"^#{1,2} ", section[0]):
            continue
        seen.add(key)
        kept.append(text)
    return b"".join(kept)


def _relink(text: bytes, old_dir: str, new_dir: str) -> bytes:
    def fix(match: re.Match) -> str:
        target = match.group(2)
        if re.match(r"^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|#|/|<)", target):
            return match.group(0)
        path, sep, anchor = target.partition("#")
        if not path:
            return match.group(0)
        moved = posixpath.relpath(posixpath.normpath(posixpath.join(old_dir, path)), new_dir)
        return match.group(1) + moved + sep + anchor + match.group(3)
    return _LINK.sub(fix, text.decode("utf-8", "replace")).encode("utf-8")


def journal_name(name: str) -> str:
    stem = name[len("docs/"):] if name.startswith("docs/") else name
    return f"{JOURNAL_DIR}/{stem.replace('/', '-')}"


def _without_repeats(lines: list[bytes]) -> tuple[list[bytes], int]:
    """Drop notes and sections that repeat an earlier one word for word (a merge pasted the file twice)."""
    seen: set[bytes] = set()
    kept: list[bytes] = []
    cursor = repeats = 0
    for block in find_blocks(lines):
        chunk = lines[block["start"]:block["end"]]
        key = hashlib.sha256(b" ".join(b"".join(chunk).split())).digest()
        kept.extend(lines[cursor:block["start"]])
        cursor = block["end"]
        if key in seen:
            repeats += 1
            continue
        seen.add(key)
        kept.extend(chunk)
    kept.extend(lines[cursor:])
    return _drop_repeated_sections(kept).splitlines(keepends=True), repeats


def rotate(name: str, dry_run: bool = False) -> dict:
    data = _read(name)
    budget = BUDGETS[name]
    result = {"doc": name, "before": len(data), "after": len(data), "moved": 0, "budget": budget}
    if len(data) <= budget:
        return result
    newline = b"\r\n" if data.count(b"\r\n") * 2 > data.count(b"\n") else b"\n"
    lines, repeats = _without_repeats(data.splitlines(keepends=True))
    blocks = find_blocks(lines)
    order = sorted(range(len(blocks)), key=lambda i: (blocks[i]["date"] or "0000", -blocks[i]["start"]))
    size = sum(len(x) for x in lines)
    drop: set[int] = set()
    for i in order:  # oldest first; on the same day the lower note is the older one
        if size <= (budget if not drop else budget * ROTATE_TO):
            break
        drop.add(i)
        size -= sum(len(x) for x in lines[blocks[i]["start"]:blocks[i]["end"]])
    moved = [b"".join(lines[blocks[k]["start"]:blocks[k]["end"]]).rstrip() + newline + newline for k in sorted(drop)]
    keep: list[bytes] = []
    cursor = 0
    for k in sorted(drop):
        keep.extend(lines[cursor:blocks[k]["start"]])
        cursor = blocks[k]["end"]
    keep.extend(lines[cursor:])
    body = re.sub(rb"(?:\r?\n){3,}", newline + newline, b"".join(keep))
    result.update(after=len(body), moved=len(moved), repeats_removed=repeats)
    if moved:
        journal_path = ROOT / journal_name(name)
        header = (f"# {name} 移出的旧记录\n\n这里是从 [{posixpath.basename(name)}]"
                  f"({posixpath.relpath(name, JOURNAL_DIR)}) 原样移出的带日期段落，新的在上。"
                  "它们记录当时的情况，不代表现在；现状看原文档。\n\n").encode("utf-8").replace(b"\n", newline)
        old = journal_path.read_bytes() if journal_path.is_file() else b""
        journal = header + _relink(b"".join(moved), posixpath.dirname(name), JOURNAL_DIR) + (
            old[len(header):] if old.startswith(header) else old)
        result["journal"] = journal_name(name)
        if not dry_run:
            journal_path.parent.mkdir(parents=True, exist_ok=True)
            journal_path.write_bytes(journal)
    if not dry_run and body != data:
        (ROOT / name).write_bytes(body)
    return result


# ---------------------------------------------------------------------- rules

def rule_document_budgets() -> list[str]:
    """Documents stay short enough to read; history moves to docs/history/journal/."""
    problems = []
    for name, budget in BUDGETS.items():
        path = ROOT / name
        if path.is_file() and path.stat().st_size > budget:
            fix = "运行 python -X utf8 scripts/repo_rules.py rotate" if name in ROTATED else "直接删改旧内容"
            problems.append(f"{name} 有 {path.stat().st_size:,} 字节，上限 {budget:,}：{fix}")
    return problems


def rule_agents_file_has_no_dated_notes() -> list[str]:
    """AGENTS.md holds standing rules only; delivery notes go to docs/RECENT_CHANGES.md."""
    lines = _read("AGENTS.md").splitlines(keepends=True)
    return [f"AGENTS.md 第 {b['start'] + 1} 行是带日期的交付段落，应写进 docs/RECENT_CHANGES.md"
            for b in find_blocks(lines)]


def rule_no_note_is_pasted_twice() -> list[str]:
    """A dated note appears once per document."""
    problems = []
    for name in ROTATED:
        if not (ROOT / name).is_file():
            continue
        names = [b["name"] for b in find_blocks(_read(name).splitlines(keepends=True)) if b["name"]]
        repeated = sorted({n for n in names if names.count(n) > 1})
        if repeated:
            problems.append(f"{name} 里重复的段落标记：{', '.join(repeated[:5])}")
    return problems


def rule_line_endings_are_kept() -> list[str]:
    """An edit keeps each file's line endings (the tree has LF, CRLF and mixed files)."""
    def numstat(*extra: str) -> dict[str, str]:
        rows = {}
        for row in _git("diff", "--numstat", *extra, "HEAD").splitlines():
            parts = row.split("\t")
            if len(parts) >= 3:
                rows[parts[-1]] = f"{parts[0]}/{parts[1]}"
        return rows
    exact, loose = numstat(), numstat("--ignore-cr-at-eol")
    return [f"{path} 的换行符被整份改写（实际改动 {loose.get(path, '0/0')} 行，却显示 {lines} 行）"
            for path, lines in sorted(exact.items()) if loose.get(path, "0/0") != lines]


def rule_user_data_and_scratch_are_never_committed() -> list[str]:
    """tmp/, reports/ and user projects stay out of git."""
    tracked = [p for p in _git("ls-files", "-z", "--", *NEVER_TRACKED).split("\0") if p]
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8", errors="replace").splitlines()
    missing = [folder for folder in NEVER_TRACKED if folder not in ignored and "/" + folder not in ignored]
    return [f"已入库的用户数据或临时文件：{p}" for p in tracked[:10]] + [f".gitignore 缺少 {m}" for m in missing]


def rule_reports_live_in_the_archive() -> list[str]:
    """No report files in the repository root; each archived report has an INDEX.md line."""
    problems = [f"报告请放 docs/reports/archive/：{p.name}" for p in ROOT.glob("*.md")
                if re.search(r"REPORT|AUDIT|FORENSIC", p.name)]
    archive = ROOT / "docs/reports/archive"
    index = (archive / "INDEX.md").read_text(encoding="utf-8", errors="replace") if archive.is_dir() else ""
    for entry in sorted(archive.iterdir()) if archive.is_dir() else []:
        if entry.name != "INDEX.md" and entry.name not in index and entry.name not in UNINDEXED_REPORTS:
            problems.append(f"docs/reports/archive/INDEX.md 缺少一行：{entry.name}")
    return problems


def rule_plans_are_named_by_date() -> list[str]:
    """New plans are named date-topic.md."""
    folder = ROOT / "docs/exec-plans/active"
    return [f"计划文件名要以日期开头：{p.name}" for p in sorted(folder.glob("*.md"))
            if not re.match(r"20\d\d-\d\d", p.name) and p.name not in LEGACY_PLAN_NAMES]


def rule_document_catalogue_is_current() -> list[str]:
    """docs/CATALOG.md and the entry links match the documents on disk."""
    done = subprocess.run([sys.executable, "-X", "utf8", "scripts/document_library.py", "check"], cwd=ROOT,
                          capture_output=True, timeout=300)
    text = done.stdout.decode("utf-8", "replace")
    try:
        report = json.loads(text[text.index("{"):])
    except ValueError:
        return [f"document_library.py check 没有给出结果：{text[-300:]}{done.stderr.decode('utf-8', 'replace')[-300:]}"]
    if report.get("passed"):
        return []
    found = [str(item) for value in report.values() if isinstance(value, list) for item in value]
    return found[:20] or ["document_library.py check 未通过；先运行 build"]


RULES = [value for key, value in list(globals().items()) if key.startswith("rule_")]


def current_source() -> dict:
    """The tree the daily build comes from (the checkout root may hold an older copy)."""
    for folder in reversed((ROOT, *ROOT.parents)):  # outermost first: a tree carries its own older copy
        pointer = folder / "sources" / "CURRENT.json"
        if not pointer.is_file():
            continue
        data = json.loads(pointer.read_text(encoding="utf-8-sig"))
        tree = (folder / data.get("repository_relative", "")).resolve()
        if tree.is_dir():
            return {"pointer": str(pointer), "tree": str(tree), "branch": data.get("branch"),
                    "head": data.get("head"), "here": tree == ROOT.resolve()}
    return {"pointer": None, "tree": str(ROOT), "branch": None, "head": None, "here": True}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    turn = sub.add_parser("rotate")
    turn.add_argument("--dry-run", action="store_true")
    sub.add_parser("where")
    args = parser.parse_args()
    if args.command == "where":
        print(json.dumps(current_source(), ensure_ascii=False, indent=2))
        return 0
    if args.command == "rotate":
        for name in ROTATED:
            if (ROOT / name).is_file():
                print(json.dumps(rotate(name, args.dry_run), ensure_ascii=False))
        return 0
    failed = 0
    for rule in RULES:
        problems = rule()
        failed += bool(problems)
        print(("FAIL " if problems else "ok   ") + rule.__name__[5:] + " — " + (rule.__doc__ or "").strip())
        for problem in problems:
            print("     " + problem)
    return 1 if failed else 0


if __name__ == "__main__":
    os.environ.setdefault("PYTHONUTF8", "1")
    raise SystemExit(main())
