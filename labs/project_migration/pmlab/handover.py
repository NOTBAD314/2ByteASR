"""The strategies of ``strategy.py`` held against the real versions."""
from __future__ import annotations

import json
from pathlib import Path

from . import digest, faults, matrix, runner, sources, strategy


def carried(bench, versions, cases, first=matrix.NEWEST):
    """The newest version's project, lowered, opened, edited and saved by an older version, restored, opened again."""
    def work(source):
        rows = []
        with runner.Worker(source, bench.folder) as older, runner.Worker(sources.select([first])[0], bench.folder) as newest:
            for case in cases:
                for edit in (False, True):
                    path = bench.copy(first, case, "carried", source.name, case, "edited" if edit else "saved")
                    before, home = digest.read(path), str(path.parent / ".home")
                    steps, want = _edit(before) if edit else ([], before)
                    row = dict(writer=first, between=source.name, reader=first, case=case, field="舊版修改" if edit else "舊版只另存")
                    down = strategy.write(strategy.lower(before, source.name), path.with_name("lowered.2byteproj"))
                    answer = older("run", path=str(down), save=str(down), steps=steps, home=home)
                    if not answer["ok"]:
                        rows.append(dict(row, **matrix.refused(answer), stopped_at=source.name))
                        continue
                    payload, told = strategy.restore(digest.read(down))
                    back = strategy.write(payload, path.with_name("restored.2byteproj"))
                    answer = newest("run", path=str(back), save=str(back), home=home)
                    if not answer["ok"]:
                        rows.append(dict(row, **matrix.refused(answer), stopped_at=first))
                        continue
                    rows.append(dict(row, **matrix.judge(want, digest.read(back), (*(matrix.EDIT_RECORDS if edit else ()), SEALED)),
                                     told="；".join(told)))
        return rows
    return [row for part in runner.each(sources.select(versions), work) for row in part]


def _edit(payload):
    """A changed text and a new caption, as steps and as the file they should lead to (worked out here, not by a version)."""
    want, first = json.loads(json.dumps(payload)), payload["cues"][0]["id"]
    new = dict(id="cue-new", start_ms=50_000, end_ms=51_000, text="舊版新增", speaker_id=payload["speakers"][0]["id"],
               style_id=payload["styles"][0]["id"])
    want["cues"][0]["text"] = "舊版改過的字"
    want["cues"] = sorted(want["cues"] + [dict(new)], key=lambda cue: (cue["start_ms"], cue["end_ms"]))
    return [dict(do="text", cue=first, value="舊版改過的字"), dict(do="insert", value=new)], want


SEALED = ("撤銷歷史封存在打包欄位裡", lambda row: row["path"].startswith((
    f"studio_state/{digest.JOURNAL}", f"studio_state/{strategy.CARRIED}")))


def snapshots(bench, versions, case):
    """A snapshot, then three saves of the newest version over the original: does the snapshot still open in the first?"""
    rows = []
    for source in sources.select(versions):
        path = bench.copy(source.name, case, "snapshots", source.name)
        home, before = str(path.parent / ".home"), digest.read(path)
        copy = strategy.snapshot(path, path.parent / "snapshots")
        again = strategy.snapshot(path, path.parent / "snapshots")
        raw = copy.read_bytes()
        with runner.Worker(sources.select([matrix.NEWEST])[0], bench.folder) as newest:
            for turn in range(3):
                answer = newest("run", path=str(path), save=str(path), home=home,
                                steps=[dict(do="text", cue="cue-0001", value=f"升級後第 {turn} 次")])
                if not answer["ok"]:
                    raise RuntimeError(answer["message"])
        with runner.Worker(source, bench.folder) as version:
            answer = version("run", path=str(copy), save=str(copy.with_name("out.2byteproj")), home=home)
        row = matrix.refused(answer) if not answer["ok"] else matrix.judge(before, digest.read(copy.with_name("out.2byteproj")))
        rows.append(dict(writer=source.name, between=matrix.NEWEST, reader=source.name, case=case, **row,
                         told="快照沒有變動，重複建立得到同一份" if again == copy and copy.read_bytes() == raw else "快照被改動"))
    return rows


def nodes(bench, versions, case):
    """Every step of a saved history taken out into a project of its own; the project it came from stays as it was."""
    steps = [dict(do="text", cue="cue-0000", value="第一步"), dict(do="text", cue="cue-0001", value="第二步"),
             dict(do="delete", cue="cue-0002"), dict(do="undo"), dict(do="text", cue="cue-0003", value="另一個分支")]
    rows = []
    for source in sources.select(versions):
        path = bench.copy(source.name, case, "nodes", source.name)
        home, start = str(path.parent / ".home"), digest.read(path)
        texts = [faults.texts(start)]
        for step in steps[:3]:
            texts.append(faults.applied(texts[-1], step))
        texts.append(faults.applied(texts[2], steps[4]))           # the branch leaves after the second step
        with runner.Worker(source, bench.folder) as version:
            answer = version("run", path=str(path), save=str(path), steps=steps, home=home, graph=True)
            if not answer["ok"]:
                raise RuntimeError(answer["message"])
            raw = path.read_bytes()
            for node in ["root", *answer["graph"]["nodes"]]:
                alone = path.with_name(f"node-{len(rows)}.2byteproj")
                saved = version("run", path=str(path), save=str(alone), steps=[dict(do="checkout", node=node)], home=home)
                if node == answer["graph"]["head"] and not saved["ok"]:
                    raise RuntimeError(saved["message"])
                got = faults.texts(digest.read(alone)) if saved["ok"] else None
                label = "起點" if node == "root" else answer["graph"]["nodes"][node].get("label", "")
                rows.append(dict(
                    writer=source.name, reader=source.name, case=f"節點「{label}」", rows=[],
                    outcome="一致" if got in texts and path.read_bytes() == raw else "無法恢復",
                    message="" if saved["ok"] else saved["message"][:200], state=texts.index(got) if got in texts else None))
        found = {row["state"] for row in rows if row["writer"] == source.name}
        if found != set(range(len(texts))):
            rows.append(dict(writer=source.name, reader=source.name, case="全部節點", outcome="缺少狀態", rows=[],
                             message=json.dumps(sorted(set(range(len(texts))) - found, key=str))))
    return rows
