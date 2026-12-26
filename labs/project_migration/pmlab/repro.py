"""The smallest file and the fewest steps for every loss found. ``python -m pmlab.repro [R1 ...] [--files <folder>]``

Each one builds a project of a few records with the version named first, does what a user would do, and compares what
is there with what should be. "重現" means the released versions really behave like this today; the program ends with 1
if one no longer does. ``--files`` leaves the project files behind, to be opened by hand on a Windows machine."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from . import digest, faults, generate as g, matrix, runner, sources

CASES = {}


def case(name, title, wrong="", fixed=""):
    def add(work):
        CASES[name] = dict(title=title, work=work, wrong=wrong, fixed=fixed)
        return work
    return add


class Table:
    """One folder, and versions that are started when they are first asked."""

    def __init__(self, name, keep=None):
        self.folder, self.name, self.keep = runner.sandbox("repro"), name, keep
        self.path, self.versions, self.did, self.saved = self.folder / f"{name}.2byteproj", {}, [], 0

    def ask(self, version, op, **request):
        if version not in self.versions:
            self.versions[version] = runner.Worker(sources.select([version])[0], self.folder)
        return self.versions[version](op, home=str(self.folder / ".home"), **request)

    def made(self, version, spec, **request):
        answer = self.ask(version, "create", spec=spec, steps=request.pop("steps", []), path=str(self.path), **request)
        if not answer["ok"]:
            raise RuntimeError(answer["message"])
        self.did.append(f"{version} 建立並存檔")
        self.leave(f"{version} 存檔")

    def saves(self, version, *steps, what="打開，存檔", **request):
        answer = self.ask(version, "run", path=str(self.path), save=str(self.path), steps=list(steps), **request)
        self.did.append(f"{version} {what}" + ("" if answer["ok"] else f" → {answer['message'][:120]}"))
        if answer["ok"]:
            self.leave(f"{version} {what}")
        return answer

    def leave(self, what):
        if self.keep:
            self.saved += 1
            into = self.keep / self.name / f"{self.saved}-{what.replace('，', '、').replace(' ', '-')}"
            shutil.copytree(self.folder, into, ignore=lambda _, names: [
                name for name in names if not name.startswith((self.path.name, "recognition_evidence"))])

    def payload(self):
        return digest.read(self.path)

    def close(self):
        for version in self.versions.values():
            version.close()
        shutil.rmtree(self.folder, ignore_errors=True)


def one(text="一句字幕"):
    return g.base([g.cue(0, text)])


def many_rows():
    """Evidence leaves the project file from 64 KiB on: this is just more than that."""
    cues = [g.cue(i, f"第 {i} 句") for i in range(150)]
    return g.base(cues, asr_evidence=g.evidence(cues), generation_metadata=dict(
        segmentation_source_spans=dict(version=1, cues={cue["id"]: dict(origin="synthetic", parts=[], note="合成" * 300)
                                                        for cue in cues})))


@case("R1", "1.3.2 起存過的工程，1.3.1 以前全部打不開；兩者的 schema_version 都是 1")
def newest_refused(t):
    t.made("v1.3.3", one())
    answer = t.saves("v1.3.1", what="打開")
    return "打得開，或說明「這是較新版本的工程」", answer.get("message") or "打開了", not answer["ok"] and "latin_font" in answer["message"]


@case("R2", "新的混合模式在 1.2.3 以前存一次就變成 normal，沒有提示")
def blend(t):
    spec = one()
    spec["video_tracks"][0]["clips"][0]["effects"] = dict(blendMode="colorDodge")
    t.made("v1.3.1", spec)
    t.saves("v1.2.3")
    got = t.payload()["video_tracks"][0]["clips"][0]["effects"]["blendMode"]
    return "colorDodge", got, got == "normal"


@case("R3", "舊版刪掉一句後，新版從操作歷史「跳转到此步」會改到另一句字幕")
def wrong_caption(t):
    t.made("v1.3.1", g.base([g.cue(0, "第一句"), g.cue(1, "第二句"), g.cue(2, "第三句")]))
    t.saves("v1.3.1", dict(do="text", cue="cue-0002", value="好"), dict(do="text", cue="cue-0001", value="好"),
            what="把第三句、第二句都改成「好」，存檔")
    t.saves("v1.2.1", dict(do="delete", cue="cue-0000"), what="刪掉第一句，存檔")
    t.saves("v1.3.3", dict(do="checkout", back=1), what="在操作歷史回到上一步，存檔")
    got = faults.texts(t.payload())
    return "cue-0001 變回「第二句」，cue-0002 仍是「好」", got, got == {"cue-0001": "好", "cue-0002": "第二句"}


@case("R4", "一個辨識附件損壞，整個工程打不開；旁邊完整的 .bak 只在附件「不見」時才會用上")
def damaged_attachment(t):
    t.made("v1.3.3", many_rows())
    t.path.with_name(t.path.name + ".bak").write_text(json.dumps(t.payload(), ensure_ascii=False), encoding="utf-8")
    part = t.folder / digest.read(t.path, resolve=False)[digest.EVIDENCE]["fields"]["segmentation_source_spans"]["file"]
    raw = part.read_bytes()
    part.write_bytes(raw[:len(raw) // 2])
    t.leave("附件只剩一半")
    cut = t.saves("v1.3.3", what="打開（附件只剩一半，旁邊有完整 .bak）")
    part.unlink()
    gone = t.saves("v1.3.3", what="再打開（把壞掉的附件刪除之後）")
    return "兩次都能從 .bak 復原，或至少讓使用者打開字幕", f"附件損壞：{cut.get('message', '打開了')}；附件刪除後：" \
        f"{gone.get('message', '打開了')}", not cut["ok"] and gone["ok"]


@case("R5", "升級後存兩次檔，舊版寫的原檔就不存在了")
def original_gone(t):
    t.made("v0.9.8", one())
    original = t.path.read_bytes()
    left = []
    for turn in (1, 2):
        t.saves("v1.3.3", dict(do="text", cue="cue-0000", value=f"第 {turn} 次"), what=f"改字，第 {turn} 次存檔")
        left.append([path.name for path in t.folder.rglob("*") if path.is_file() and path.read_bytes() == original])
    return "升級前的檔案有一份不會被之後存檔換掉的備份", f"第 1 次存檔後：{left[0]}；第 2 次存檔後：{left[1]}", bool(left[0]) and not left[1]


@case("R6", "整段平移字幕再撤銷，工程檔每次都變大，沒有上限")
def journal_grows(t):
    t.made("v1.3.3", g.base([g.cue(i, f"第 {i} 句") for i in range(100)]))
    size = []
    for _ in range(4):
        t.saves("v1.3.3", dict(do="shift", by=40), dict(do="shift", by=-40), what="全部字幕後移 40 ms 再移回，存檔")
        payload = t.payload()
        journal = len(json.dumps(payload["studio_state"].pop(digest.JOURNAL), ensure_ascii=False, separators=(",", ":")))
        size.append((journal, len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))))
    return "內容沒有改變，大小應該持平或有上限", "歷史／內容（字元）：" + "、".join(f"{a}/{b}" for a, b in size), \
        size[3][0] > 3 * size[0][0] and size[3][1] - size[0][1] < 200


@case("R7", "0.8.4 以前的 AI 推薦片段，新版打開後變成「待确认」，推薦範圍被清空")
def candidate(t):
    spec = one()
    spec["edit_sequence"] = g.ai_records()["edit_sequence"]
    t.made("v0.8.4", spec)
    first = t.payload()["edit_sequence"]["clip_candidates"][0]
    t.saves("v1.3.3")
    now = t.payload()["edit_sequence"]["clip_candidates"][0]
    names = ("grade", "recommended_range")
    return json.dumps({n: first.get(n) for n in names}, ensure_ascii=False), \
        json.dumps({n: now.get(n) for n in names}, ensure_ascii=False), first["grade"] != now["grade"]


@case("R8", "1.3.0 以前：別的程式存過的內容被直接覆寫，沒有提示", fixed="1.3.1")
def overwritten(t):
    t.made("v1.3.0", g.base([g.cue(0, "原本"), g.cue(1, "原本")]))
    other = t.path.with_name("other.2byteproj")
    result = {}
    for version in ("v1.3.0", "v1.3.1"):
        t.ask(version, "run", path=str(t.path), save=str(other), steps=[dict(do="text", cue="cue-0000", value="別處存的")])
        answer = t.saves(version, dict(do="text", cue="cue-0001", value="這裡存的"), what="打開；此時別處存檔；這裡再存檔",
                         swap=str(other))
        result[version] = "覆寫" if answer["ok"] else "拒絕"
    return "拒絕覆寫並說明", result, result == {"v1.3.0": "覆寫", "v1.3.1": "拒絕"}


@case("R9", "0.8.1 以前：自動存檔沒有寫入說話人的主播標記與隱藏狀態", fixed="0.8.2")
def autosave(t):
    result = {}
    for version in ("v0.8.1", "v0.8.2"):
        spec = one()
        spec["speakers"][0].update(is_host=True, hidden=True)
        t.path.unlink(missing_ok=True)
        t.made(version, spec)
        t.ask(version, "autosave", path=str(t.path), steps=[dict(do="text", cue="cue-0000", value="還沒存檔")])
        shown = t.ask(version, "recover", path=str(t.path))["shown"]
        t.did.append(f"{version} 改字後當掉，下次開啟選擇復原")
        result[version] = [shown["speakers"][0].get("is_host"), shown["speakers"][0].get("hidden")]
    return "is_host、hidden 都是 true", result, result["v0.8.1"] != [True, True] and result["v0.8.2"] == [True, True]


@case("R10", "同樣是未知欄位：有的整個拒絕開啟，有的默默丟掉，有的保留")
def unknown(t):
    seen = {}
    for name, place in (("最上層", lambda p: p), ("edit_sequence", lambda p: p["edit_sequence"]),
                        ("字幕", lambda p: p["cues"][0]), ("studio_state", lambda p: p["studio_state"])):
        t.path.unlink(missing_ok=True)
        t.made("v1.3.3", one())
        payload = t.payload()
        place(payload)["x_future"] = "以後的資料"
        t.path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        answer = t.saves("v1.3.3", what=f"打開並存檔（{name} 有未知欄位）")
        seen[name] = "拒絕開啟" if not answer["ok"] else "保留" if place(t.payload()).get("x_future") else "默默丟掉"
    return "一律保留，或一律說明後以唯讀開啟", seen, sorted(set(seen.values())) == ["保留", "拒絕開啟", "默默丟掉"]


@case("R11", "0.7.5 打開 1.3.1 的工程再存檔，外部辨識附件的內容全部消失，沒有提示")
def evidence_dropped(t):
    t.made("v1.3.1", many_rows())
    before = len(t.payload()["asr_evidence"])
    t.saves("v0.7.5")
    after = len(t.payload().get("asr_evidence") or {})
    return f"{before} 筆辨識依據，或拒絕開啟", f"{after} 筆", before > 0 and after == 0


def carry_out(name, keep=None):
    table = Table(name, keep)
    try:
        want, got, again = CASES[name]["work"](table)
    finally:
        table.close()
    return dict(name=name, title=CASES[name]["title"], fixed=CASES[name]["fixed"], steps=table.did, want=want,
                got=got if isinstance(got, str) else json.dumps(got, ensure_ascii=False), again=bool(again))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("names", nargs="*")
    parser.add_argument("--files", type=Path)
    options = parser.parse_args()
    rows = runner.each(options.names or list(CASES), lambda name: carry_out(name, options.files and options.files.resolve()))
    for row in rows:
        print(f"{row['name']}  {'重現' if row['again'] else '沒有重現'}  {row['title']}" + (f"（{row['fixed']} 已修正）" if row["fixed"] else ""))
        for step in row["steps"]:
            print(f"      {step}")
        print(f"      應該：{row['want']}\n      實際：{row['got']}")
    sys.exit(not all(row["again"] for row in rows))


if __name__ == "__main__":
    main()
