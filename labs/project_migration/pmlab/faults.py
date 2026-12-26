"""What is left after something went wrong: a save cut off, an attachment damaged, two writers, an old undo history.

The question is always the same two: is the user's work still on the disk, and does the version say what happened."""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import shutil
from pathlib import Path

from . import digest, matrix, runner, sources

CHANGE = dict(do="text", cue="cue-0001", value="升級後第一次修改")


def _files(folder: Path) -> dict:
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(folder.rglob("*")) if path.is_file() and ".home" not in path.parts}


def _table(path):
    """The values of a project file with its attachments, or why there are none."""
    try:
        return digest.flatten(digest.read(path)), ""
    except FileNotFoundError:
        return None, "不存在"
    except digest.DamagedEvidence as error:
        return None, f"附件損壞：{error}"
    except (ValueError, UnicodeDecodeError) as error:
        return None, f"無法解析：{error}"


def _equal(left, right) -> bool:
    """The same work. An undo step has a random id and a time, so two runs of one edit differ only there."""
    if left is None or right is None:
        return False
    rows = digest.explain(digest.compare(left, right))[0]
    steps = "studio_state/" + digest.JOURNAL
    return (all(row["path"].startswith(steps) for row in rows) and
            len([key for key in left if key.startswith(steps)]) == len([key for key in right if key.startswith(steps)]))


# ------------------------------------------------------------------------------------- opening alone, and backups

def open_only(bench, writers, readers, case="tracks"):
    """Opening an old project without saving must leave every byte beside it alone."""
    def work(source):
        rows = []
        with runner.Worker(source, bench.folder) as version:
            for writer in writers:
                path = bench.copy(writer, case, "open", writer, source.name)
                before = _files(path.parent)
                answer = version("run", path=str(path), home=str(bench.folder / "trials" / "open" / f".home-{source.name}"))
                after = _files(path.parent)
                rows.append(dict(writer=writer, reader=source.name, case=case, outcome="一致" if before == after else "檔案被改動",
                                 opened=answer["ok"], changed=sorted(k for k in before.keys() | after.keys()
                                                                      if before.get(k) != after.get(k))))
        return rows
    return [row for part in runner.each(sources.select(readers), work) for row in part]


def backups(bench, writers, readers, saves=3, case="old_history"):
    """After an upgrade: where is the file as the old version wrote it, after the first save and after the later ones?"""
    def work(source):
        rows = []
        with runner.Worker(source, bench.folder) as version:
            for writer in writers:
                path = bench.copy(writer, case, "backups", writer, source.name)
                for extra in path.parent.rglob("*.bak"):
                    extra.unlink()                              # the lab's own copy: only what this version keeps counts
                shutil.rmtree(path.parent / "backup", ignore_errors=True)
                original = hashlib.sha256(path.read_bytes()).hexdigest()
                kept = []
                for turn in range(saves):
                    answer = version("run", path=str(path), save=str(path),
                                     steps=[dict(CHANGE, value=f"第 {turn + 1} 次修改")], home=str(path.parent / ".home"))
                    if not answer["ok"]:
                        break
                    kept.append(sorted(name for name, value in _files(path.parent).items() if value == original))
                if not answer["ok"]:
                    rows.append(dict(writer=writer, reader=source.name, case=case, **matrix.refused(answer)))
                    continue
                rows.append(dict(writer=writer, reader=source.name, case=case, kept=kept,
                                 outcome="原檔仍在" if all(kept) else
                                 f"第 {next(n for n, row in enumerate(kept, 1) if not row)} 次存檔後原檔已不存在"))
        return rows
    return [row for part in runner.each(sources.select(readers), work) for row in part]


# --------------------------------------------------------------------------------------------- a save cut off

def interrupted(bench, routes, case="attached_evidence", how="exit"):
    """An old project opened, edited and saved by a newer version that ends at every single disk call of that save.

    ``主檔`` afterwards must be the old project or the new one, whole and with its attachments, and the version that was
    interrupted must open it again."""
    def work(route):
        writer, source = route[0], sources.select([route[1]])[0]
        rows, at = [], 1
        with runner.Worker(source, bench.folder) as version:
            path = bench.copy(writer, case, "cut", how, writer, source.name, "whole")
            old = _table(path)[0]
            answer = version("run", path=str(path), save=str(path), steps=[CHANGE], home=str(path.parent / ".home"))
            if not answer["ok"]:
                return [dict(writer=writer, reader=source.name, case=case, **matrix.refused(answer))]
            new, calls = _table(path)[0], answer["disk"]
            if digest.explain(digest.compare(old, new))[0] == []:
                raise RuntimeError("這次存檔沒有改變任何東西，中斷測試沒有意義")
            for at in range(1, len(calls) + 1):
                path = bench.copy(writer, case, "cut", how, writer, source.name, str(at))
                told = ""
                try:
                    answer = version("run", path=str(path), save=str(path), steps=[CHANGE], stop_at=at, stop_how=how,
                                     home=str(path.parent / ".home"))
                    told = "" if answer["ok"] else answer["message"]
                except runner.Stopped as stopped:
                    if stopped.code != 75:
                        raise
                table, why = _table(path)
                state = "舊工程" if _equal(table, old) else "新工程" if _equal(table, new) else why or "內容不符"
                again = version("run", path=str(path), save=str(path), home=str(path.parent / ".home"))
                after = _table(path)[0]
                whole = again["ok"] and (_equal(after, old) or _equal(after, new)
                                         or not digest.losses(_open(old, after)) or not digest.losses(_open(new, after)))
                left = sorted(name for name in _files(path.parent) if ".tmp" in name or ".partial" in name)
                rows.append(dict(
                    writer=writer, reader=source.name, case=case, at=at, call=_plain(calls[at - 1], path), how=how,
                    state=state, told=told[:200], reopened=again["ok"], message="" if again["ok"] else again["message"][:200],
                    left=len(left), outcome="一致" if state in ("舊工程", "新工程") and whole else "工程不完整"))
        return rows
    return [row for part in runner.each(routes, work) for row in part]


def _open(before, after):
    return digest.explain(digest.compare(before, after), matrix.ADDED)[0] if after is not None else [
        dict(kind="lost", path="", before=None, after=None)]


def _plain(call, path):
    """A disk call without this run's random names."""
    call = re.sub(r"(\.2byte-|2byteproj\.)\w{8}\.tmp", r"\1….tmp", call.replace(path.stem, "工程"))
    return re.sub(r"[0-9a-f]{8,}", "…", call)


# ------------------------------------------------------------------------------------------ recognition attachments

def _refs(path):
    return json.loads(path.read_text(encoding="utf-8")).get(digest.EVIDENCE, {}).get("fields", {})


def _damage(path, how, field):
    """Damage one of the attachments."""
    refs = _refs(path)
    blob = path.parent / refs[field]["file"]
    raw = blob.read_bytes()
    if how == "遺失一個附件":
        blob.unlink()
    elif how == "遺失全部附件":
        for ref in refs.values():
            (path.parent / ref["file"]).unlink(missing_ok=True)
    elif how == "附件被截短":
        blob.write_bytes(raw[:len(raw) // 2])
    elif how == "附件翻轉一個位元":
        middle = len(raw) // 2
        blob.write_bytes(raw[:middle] + bytes([raw[middle] ^ 1]) + raw[middle + 1:])
    elif how == "附件換成另一份有效內容":
        blob.write_bytes(gzip.compress(b"[]"))
    elif how == "附件是空檔":
        blob.write_bytes(b"")
    elif how == "工程檔裡的摘要被改":
        payload = json.loads(path.read_text(encoding="utf-8"))
        payload[digest.EVIDENCE]["fields"][field]["sha256"] = "0" * 64
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    else:
        raise ValueError(how)


FIELDS = ("asr_evidence", "segmentation_source_spans")      # one kept beside the captions, one inside generation_metadata
DAMAGE = ("遺失一個附件", "遺失全部附件", "附件被截短", "附件翻轉一個位元", "附件換成另一份有效內容", "附件是空檔", "工程檔裡的摘要被改")


def attachments(bench, versions, readers=None, case="attached_evidence"):
    """One damaged attachment, with and without an older copy of the project beside it. Then a save, and a look at all.

    ``其餘資料`` is everything outside the damaged field: it has to be there whatever happened to the attachment."""
    def work(source):
        rows = []
        with runner.Worker(source, bench.folder) as version:
            for writer in versions:
                for spare in (False, True):
                    for how, field in ((how, field) for how in DAMAGE for field in FIELDS):
                        path = bench.copy(writer, case, "attachments", source.name, writer, str(spare), how, field)
                        for extra in [*path.parent.rglob("*.bak"), *path.parent.rglob("*.previous*")]:
                            extra.unlink()
                        before = digest.flatten(digest.read(path))
                        if spare:                                       # an older whole copy, evidence inline
                            path.with_name(path.name + ".bak").write_text(
                                json.dumps(digest.read(path), ensure_ascii=False), encoding="utf-8")
                        _damage(path, how, field)
                        damaged = _files(path.parent)
                        answer = version("run", path=str(path), save=str(path), dump=True, home=str(path.parent / ".home"))
                        row = dict(writer=writer, reader=source.name, case=how, spare=spare, field=field)
                        if not answer["ok"]:
                            rows.append(dict(row, **matrix.refused(answer),
                                             original_untouched=_files(path.parent) == damaged))
                            continue
                        after, why = _table(path)
                        if after is None:
                            rows.append(dict(row, outcome="遺失或改變", message=why, lost=0, rows=[]))
                            continue
                        rows_ = digest.losses(_open(before, after))
                        other = [r for r in rows_ if r["area"] != "辨識附件"]
                        rows.append(dict(row, outcome="一致" if not rows_ else "只少了附件內容" if not other else "遺失或改變",
                                         lost=len(rows_), other=len(other), files=sorted(set(_files(path.parent)) - set(damaged)),
                                         rows=[dict(path=r["path"], kind=r["kind"], before=matrix.short(r["before"]),
                                                    after=matrix.short(r["after"])) for r in rows_[:6]]))
        return rows
    return [row for part in runner.each(sources.select(readers or versions), work) for row in part]


# --------------------------------------------------------------------------------------------- unsaved work

RECOVER_STEPS = [dict(do="text", cue="cue-0002", value="還沒有存檔的一句"),
                 dict(do="translate", cue="cue-0001", value="還沒有存檔的譯文")]


def autosaves(bench, routes, case="old_history"):
    """Work that was only autosaved, then the program was replaced by another version, which offers the recovery."""
    def work(route):
        writer, reader = route
        path = bench.copy(writer, case, "autosave", writer, reader)
        home, row = str(path.parent / ".home"), dict(writer=writer, reader=reader, case=case)
        with runner.Worker(sources.select([writer])[0], bench.folder) as version:
            made = version("autosave", path=str(path), steps=RECOVER_STEPS, home=home)
        if not made["ok"]:
            return dict(row, **matrix.refused(made))
        with runner.Worker(sources.select([reader])[0], bench.folder) as version:
            found = version("recover", path=str(path), home=home)
        if not found["ok"]:
            return dict(row, **matrix.refused(found))
        if not found["candidate"]:
            return dict(row, outcome="沒有提供復原", lost=0, rows=[], areas={})
        return dict(row, **matrix.judge(made["shown"], found["shown"], RECOVERY))
    return runner.each(routes, work)


RECOVERY = (("復原檔自己的標記", lambda row: row["kind"] == "added" and "autosave" in row["path"]),)


# ----------------------------------------------------------------------------------------------- two writers

def two_writers(bench, readers, case="old_history"):
    """A window has a project open, another program saves the same file, then the window saves."""
    def work(source):
        path = bench.copy(source.name, case, "two", source.name)
        other = path.with_name("other.2byteproj")
        with runner.Worker(source, bench.folder) as version:
            answer = version("run", path=str(path), save=str(other), steps=[dict(CHANGE, value="另一個視窗存的內容")],
                             home=str(path.parent / ".home"))
            if not answer["ok"]:
                return dict(writer=source.name, reader=source.name, case=case, **matrix.refused(answer))
            theirs = other.read_bytes()
            answer = version("run", path=str(path), save=str(path), swap=str(other),
                             steps=[dict(do="text", cue="cue-0002", value="這個視窗的內容")], home=str(path.parent / ".home"))
        kept = [name for name, value in _files(path.parent).items()
                if value == hashlib.sha256(theirs).hexdigest() and not name.startswith("other")]
        main = path.read_bytes() == theirs
        return dict(writer=source.name, reader=source.name, case=case, told=answer.get("message", "")[:200],
                    kept=kept, outcome="拒絕覆寫並說明" if not answer["ok"] and main else
                    "覆寫，對方內容只剩備份" if kept else "覆寫，對方內容已不存在")
    return runner.each(sources.select(readers), work)


# ------------------------------------------------------------------------------------- the saved undo history

def texts(payload):
    return {cue["id"]: cue["text"] for cue in payload["cues"]}


HISTORY = (
    # label, first version's edits, what an older version does to the same file, then: how far back, and what is right.
    # ``right`` is the text of every caption once the first version's own edits are taken back and the older version's
    # are kept. "拒絕" is just as good: nothing was changed and the user was told.
    ("沒有衝突：舊版改的是別的句子",
     [dict(do="text", cue="cue-0001", value="甲")], [dict(do="text", cue="cue-0004", value="舊版改的")]),
    ("舊版改了同一句",
     [dict(do="text", cue="cue-0001", value="甲")], [dict(do="text", cue="cue-0001", value="舊版改成別的")]),
    ("舊版刪掉前一句，位置前移，文字不同",
     [dict(do="text", cue="cue-0001", value="甲")], [dict(do="delete", cue="cue-0000")]),
    ("舊版刪掉前一句，位置前移，兩句文字相同",
     [dict(do="text", cue="cue-0002", value="好"), dict(do="text", cue="cue-0001", value="好")],
     [dict(do="delete", cue="cue-0000")]),
    ("舊版在前面插入一句，位置後移，兩句文字相同",
     [dict(do="text", cue="cue-0000", value="好"), dict(do="text", cue="cue-0001", value="好")],
     [dict(do="insert", value=dict(id="cue-old", start_ms=0, end_ms=10, text="舊版插入", speaker_id="S01",
                                   style_id="default"))]),
    ("舊版插入一句，再撤銷刪除",
     [dict(do="delete", cue="cue-0001")],
     [dict(do="insert", value=dict(id="cue-old", start_ms=0, end_ms=10, text="舊版插入", speaker_id="S01",
                                   style_id="default"))]),
)


def _took_back(start, steps, older, back):
    """The captions after ``older`` with the last ``back`` of ``steps`` taken back, worked out by id."""
    states = [texts(start)]
    for step in steps:
        states.append(applied(states[-1], step))
    want = states[-1]
    for step in older:
        want = applied(want, step)
    now, then = states[-1], states[len(steps) - back]
    for key in now.keys() | then.keys():
        if now.get(key) != then.get(key):
            if key in then:
                want[key] = then[key]
            else:
                want.pop(key, None)
    return want


def applied(texts, step):
    texts = dict(texts)
    if step["do"] == "text":
        texts[step["cue"]] = step["value"]
    elif step["do"] == "delete":
        texts.pop(step["cue"], None)
    elif step["do"] == "insert":
        texts[step["value"]["id"]] = step["value"]["text"]
    return texts


def history_conflicts(bench, routes, case="old_history"):
    """Saved undo steps of a newer version, an edit by a version that knows no such steps, then back one step."""
    def work(route):
        first, between, last = route
        rows = []
        for number, (label, steps, older) in enumerate(HISTORY):
            path = bench.copy(first, case, "history", *route, str(number))
            home, start = str(path.parent / ".home"), digest.read(path)
            row = dict(writer=first, between=between, reader=last, case=label)
            failed = None
            for name, request in ((first, dict(steps=steps)), (between, dict(steps=older))):
                with runner.Worker(sources.select([name])[0], bench.folder) as version:
                    answer = version("run", path=str(path), save=str(path), home=home, **request)
                if not answer["ok"]:
                    failed = dict(row, **matrix.refused(answer), stopped_at=name)
                    break
            if failed:
                rows.append(failed)
                continue
            middle = digest.read(path)
            with runner.Worker(sources.select([last])[0], bench.folder) as version:
                answer = version("run", path=str(path), save=str(path), home=home, graph=True,
                                 steps=[dict(do="checkout", back=1, may_fail=True)])
            if not answer["ok"]:
                rows.append(dict(row, **matrix.refused(answer)))
                continue
            step, after = answer["steps"][0], digest.read(path)
            recorded = len(answer["graph"]["nodes"]) > len(steps)
            # The older version's edit became a step too, written by itself or by the reader when it opened the file:
            # one step back takes that one back.
            want = _took_back(start, steps + older, [], 1) if recorded else _took_back(start, steps, older, 1)
            got, kept = texts(after), texts(middle)
            wrong = {key: [want.get(key), got.get(key)] for key in want.keys() | got.keys() if want.get(key) != got.get(key)}
            if not step["ok"]:
                outcome = "拒絕並保留現狀" if got == kept else "拒絕，但內容變了"
            else:
                outcome = "正確撤銷" if not wrong else "撤銷到錯的字幕"
            rows.append(dict(row, outcome=outcome, told=step.get("message", ""), wrong=wrong if step["ok"] else {},
                             warned=answer["warned"][:160], nodes=len(answer["graph"]["nodes"])))
        return rows
    return [row for part in runner.each(routes, work) for row in part]
