#!/usr/bin/env python3
"""工程檔的跨版本實驗：每一版用自己的程式存檔，另一版開啟後再存一次，逐欄比對。

    python project_formats.py --repo . --reader 1.3.3                 # 舊檔 → 新版（升級）
    python project_formats.py --repo . --writer 1.3.3                 # 新檔 → 各舊版（降級）

只用資料模型，不開視窗；差異以「開啟後少了或變了的欄位」列出。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import replay  # noqa: E402

COMMON = r'''
import importlib, json, sys, dataclasses
def pick():
    for name in ("twobyteasr.projects.studio_project", "twobyteasr.studio_project"):
        try: return importlib.import_module(name)
        except ModuleNotFoundError as e:
            if not name.startswith(e.name or "?"): raise
m = pick()
'''
WRITE = COMMON + r'''
from pathlib import Path
folder = Path(sys.argv[1]); media = folder / "talk.mp4"; media.write_bytes(b"mp4")
fields = {f.name for f in dataclasses.fields(m.StudioCue)}
def cue(i, start, end, text, **more):
    return m.StudioCue(i, start, end, text, **{k: v for k, v in more.items() if k in fields})
cues = [cue("a", 0, 1200, "第一句 one", speaker_id="S01", original_text="第一句 one"),
        cue("b", 1300, 2600, "第二句\n换行", speaker_id="S02", evidence_refs=["seg:1"]),
        cue("c", 2600, 4000, "third 3000", speaker_id="S01", effect_id="pop")]
people = [m.StudioSpeaker("S01", "主播", "default", "#477f59"), m.StudioSpeaker("S02", "来宾", "default", "#9a6f55")]
p = m.SubtitleProject(media=m.StudioMedia(path=str(media), duration_ms=5000, width=1280, height=720), cues=cues, speakers=people)
if hasattr(m, "AudioTrack") and isinstance(getattr(p, "audio_tracks", None), list) and not p.audio_tracks:
    known = {f.name for f in dataclasses.fields(m.AudioTrack)}
    p.audio_tracks.append(m.AudioTrack(**{k: v for k, v in dict(id="A2", name="配音", order=1).items() if k in known}))
if isinstance(getattr(p, "studio_state", None), dict):
    p.studio_state["markers"] = [{"id": "m1", "ms": 900, "label": "note"}]
path = m.save_project(p, folder / "old.2byteproj")
print("SAVED", path)
'''
READ = COMMON + r'''
from pathlib import Path
source, target = Path(sys.argv[1]), Path(sys.argv[2])
p = m.load_project(source)
m.save_project(p, target)
q = m.load_project(target)
row = lambda x: [[c.id, c.start_ms, c.end_ms, c.text, getattr(c, "speaker_id", "")] for c in x.cues]
print("READ " + json.dumps(dict(first=row(p), second=row(q)), ensure_ascii=False))
'''


def tree(repo, commit, where):
    if where.is_dir():
        return
    where.mkdir(parents=True)
    names = subprocess.run(["git", "-C", repo, "ls-tree", "--name-only", commit], capture_output=True, text=True, check=True).stdout.split("\n")
    wanted = [n for n in names if n and n not in ("tests", "docs", "website", "third_party", "native", "installer", "packaging")]
    archive = subprocess.Popen(["git", "-C", repo, "archive", commit, "--", *wanted], stdout=subprocess.PIPE)
    with tarfile.open(fileobj=archive.stdout, mode="r|") as stream:
        stream.extractall(where, filter="data") if hasattr(tarfile, "data_filter") else stream.extractall(where)
    if archive.wait():
        raise RuntimeError(commit)


def call(python, where, code, *args):
    home = tempfile.mkdtemp(prefix="hrm-home-")
    env = {k: v for k, v in os.environ.items() if not k.endswith(("_API_KEY", "_TOKEN"))}
    env.update(HOME=home, LOCALAPPDATA=home, APPDATA=home, PYTHONPATH=str(where), PYTHONUTF8="1", QT_QPA_PLATFORM="offscreen", PYTHONDONTWRITEBYTECODE="1")
    try:
        done = subprocess.run([python, "-c", code, *map(str, args)], cwd=where, env=env, capture_output=True, text=True, timeout=120)
        return done.returncode, done.stdout, done.stderr.strip().split("\n")[-1][:300]
    except subprocess.TimeoutExpired:
        return 124, "", "逾時"
    finally:
        shutil.rmtree(home, ignore_errors=True)


def read_file(path):
    raw = Path(path).read_bytes()
    if raw[:2] == b"\x1f\x8b":
        import gzip
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8-sig"))


def leaves(value, prefix=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from leaves(item, f"{prefix}.{key}" if prefix else str(key))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from leaves(item, f"{prefix}[{index}]")
    else:
        yield prefix, value


def compare(before, after, ignore=("updated_at", "saved_at", "app_version", "revision", "created_at", "modified")):
    a, b = dict(leaves(before)), dict(leaves(after))
    skip = lambda k: any(name in k for name in ignore)
    lost = [k for k in a if k not in b and not skip(k) and a[k] not in (None, "", 0, False)]
    changed = [f"{k}: {a[k]!r} → {b[k]!r}" for k in a if k in b and a[k] != b[k] and not skip(k)]
    return lost, changed


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", default=str(HERE.parents[2]))
    parser.add_argument("--versions", default="releases")
    side = parser.add_mutually_exclusive_group(required=True)
    side.add_argument("--reader", help="用這一版開啟所有版本的檔案")
    side.add_argument("--writer", help="把這一版的檔案交給所有版本開啟")
    side.add_argument("--step-back", action="store_true", help="每一版的檔案交給它的前一版開啟")
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--jobs", type=int, default=2)
    parser.add_argument("--out")
    args = parser.parse_args()
    versions = replay.resolve(args.repo, args.versions)
    work = Path(tempfile.mkdtemp(prefix="hrm-formats-"))
    if args.step_back:
        fixed = ("", "")
        before = {now[1]: old[1] for old, now in zip(versions, versions[1:])}
        versions = versions[1:]
    else:
        fixed = replay.resolve(args.repo, args.reader or args.writer)[0]
        tree(args.repo, fixed[1], work / fixed[1][:12])

    lock = threading.Lock()

    def one(item):
        version, commit = item
        if args.step_back:
            writer, reader = commit, before[commit]
        else:
            writer, reader = (commit, fixed[1]) if args.reader else (fixed[1], commit)
        for needed in {writer, reader}:
            with lock:
                tree(args.repo, needed, work / needed[:12])
        folder = work / f"files-{commit[:12]}"
        folder.mkdir()
        code, out, error = call(args.python, work / writer[:12], WRITE, folder)
        row = dict(version=version, commit=commit)
        source = next(folder.glob("*.2byteproj"), None)
        if code or not source:
            row.update(state="此版存檔失敗", detail=error)
        else:
            kept = source.read_bytes()
            code, out, error = call(args.python, work / reader[:12], READ, source, folder / "new.2byteproj")
            if code:
                row.update(state="開啟失敗", detail=error, source_untouched=source.read_bytes() == kept)
            else:
                data = json.loads(out.split("READ ", 1)[1])
                lost, changed = compare(read_file(source), read_file(folder / "new.2byteproj"))
                row.update(state="可開啟", lost=lost, changed=changed, second_save_same=data["first"] == data["second"],
                           cues=data["first"], source_untouched=source.read_bytes() == kept)
        if commit != fixed[1] and not args.step_back:
            shutil.rmtree(work / commit[:12], ignore_errors=True)
        return row

    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(one, versions))
    shutil.rmtree(work, ignore_errors=True)
    if args.out:
        Path(args.out).write_text(json.dumps(rows, ensure_ascii=False, indent=1), "utf-8")
    print("每一版的檔案由前一版開啟" if args.step_back else ("舊檔由 %s 開啟" if args.reader else "%s 的檔案由各版開啟") % fixed[0])
    for row in rows:
        if row["state"] != "可開啟":
            print(f"  {row['version']:<16} {row['state']}：{row['detail']}")
        else:
            print(f"  {row['version']:<16} 可開啟；少了 {len(row['lost'])} 欄、變了 {len(row['changed'])} 欄；再存一次{'相同' if row['second_save_same'] else '不同'}；原檔{'未變' if row['source_untouched'] else '被改動'}"
                  + (f"  少：{row['lost'][:4]}" if row["lost"] else "") + (f"  變：{row['changed'][:3]}" if row["changed"] else ""))


if __name__ == "__main__":
    main()
