from hashlib import sha256
from pathlib import Path
import shutil
from unittest.mock import MagicMock

import pytest

from twobyteasr.exports.output_collection import Collection, inspect_output
from twobyteasr.projects.studio_project import save_project, load_project
from twobyteasr.system.processes import run_hidden_subprocess
from twobyteasr.projects.studio_project import StudioMedia, StudioCue, SubtitleProject, StudioSpeaker


def source(path):
    return SubtitleProject(StudioMedia(str(path), duration_ms=3000, width=160, height=90),
        speakers=[StudioSpeaker("S00", "主播")],
        cues=[StudioCue("a", 100, 800, "原稿", original_text="原稿"),
              StudioCue("b", 1200, 1800, "第二句")])


def test_three(tmp_path):
    project = source(tmp_path/"recording.mp4")
    book = Collection(project, tmp_path/"demo.outputs.json")
    a = book.add("橫版")
    book.edit(end=1000, size=40)
    b = book.add("直版", duplicate=True)
    book.edit(start=1000, end=2000, width=90, height=160, cover=1300, gain=-4, size=32)
    c = book.add("精華")
    book.edit(start=2000, cover=2200)
    book.switch(a)
    book.correct("a", "勘誤", targets=[c])
    reopened = Collection(project, book.path)
    assert reopened.active == a
    assert reopened.project(c).cues[0].text == "勘誤"
    assert reopened.project(b).cues[0].text == "原稿"
    reopened.switch(b)
    assert reopened.project(b).styles[0].font_size == 32
    reopened.undo()
    assert reopened.settings(b) == dict(reopened.settings(a), name="直版", corrections={})
    assert reopened.settings(c)["cover"] == 2200
    reopened.redo()
    assert reopened.settings(b)["gain"] == -4
    assert project.cues[0].text == "原稿"
    print("三片重開、指定同步、獨立撤銷重做", reopened.ids)


def test_stale_and_legacy(tmp_path):
    old = tmp_path/"original.2byteasr"
    old = save_project(source(tmp_path/"x.mp4"), old)
    raw = old.read_bytes()
    p = load_project(old)
    with pytest.raises(ValueError):
        Collection(p, old)
    book = Collection(p, tmp_path/"x.outputs.json")
    a = book.add("A")
    other = Collection(load_project(old), book.path)
    book.edit(size=60)
    with pytest.raises(RuntimeError):
        other.edit(size=70)
    with pytest.raises(ValueError):
        book.edit(end=4000)
    p.cues[0].text = "變動"
    with pytest.raises(ValueError):
        Collection(p, book.path)
    assert Collection(load_project(old), book.path).settings(a)["size"] == 60
    book.path.unlink()
    assert old.read_bytes() == raw and load_project(old).cues[0].text == "原稿"
    print("移除旁檔前後原工程 SHA256", sha256(raw).hexdigest())


def test_location_and_block(tmp_path):
    p = source(tmp_path/"missing.mp4")
    p.cues[0].text = ""
    p.cues[1].end_ms = 3400
    book = Collection(p, tmp_path/"demo.outputs.json")
    key = book.add("測試")
    book.edit(translated=True)
    issues = book.check(key, "ffmpeg")
    print([(i.code, i.blocking, i.cue_id) for i in issues])
    assert {"offline","empty_source","translation","bounds"} <= {i.code for i in issues}
    page = MagicMock()
    page.session.project = p
    page.timeline._track_layout.return_value = ({}, None, None)
    page.cue_model.row_for_cue_id.return_value = 0
    assert book.locate(key, next(i for i in issues if i.code == "translation"), page)
    page.select_cue.assert_called_once_with("b")
    page._seek.assert_called_once_with(1.2)
    render = MagicMock()
    assert book.batch("ffmpeg", tmp_path, render)[key]["status"] == "blocked"
    render.assert_not_called()


def ff(*args, cwd=None):
    run_hidden_subprocess([shutil.which("ffmpeg"), "-v", "error", "-nostdin", "-n", *args],
                          purpose="synthetic short clip", cwd=cwd, capture_output=True, check=True, timeout=15)


def test_media(tmp_path):
    from PySide6.QtWidgets import QApplication
    from twobyteasr.exports.export_timeline import write_export_ass
    app = QApplication.instance() or QApplication([])
    tool = shutil.which("ffmpeg")
    recording = tmp_path/"one.mp4"
    ff("-f","lavfi","-i","testsrc2=s=160x90:r=30:d=3","-f","lavfi","-i","sine=duration=3",
       "-threads","1","-c:v","libx264","-c:a","aac",str(recording))
    p = source(recording)
    original = sha256(recording.read_bytes()).hexdigest()
    book = Collection(p, tmp_path/"demo.outputs.json")
    a = book.add("A")
    book.edit(end=1000, size=90, cover=300)
    book.correct("a", "Manual")
    b = book.add("B", duplicate=True)
    book.edit(start=1000, end=2000, cover=1100, width=90, height=160, gain=-6, size=65, bitrate=800)
    c = book.add("C")
    book.edit(start=2000, cover=2100, width=100, height=100, audio=False)
    calls = []

    def render(project, s, target):
        assert Path(project.media.path) == recording
        with pytest.raises(RuntimeError, match="其他作业"):
            Collection(p, book.path)
        calls.append(s["name"])
        bad = s["name"] == "B" and calls.count("B") == 1
        audio = ["-af", f"volume={s['gain']}dB"] if s["audio"] else ["-an"]
        filters = f"scale={s['width']}:{s['height']},setsar=1"
        ass = target.with_suffix(".ass")
        write_export_ass(project, ass, start_ms=s["start"], end_ms=s["end"],
                         width=s["width"], height=s["height"], fps=30)
        if s["name"] == "A":
            assert "Manual" in ass.read_text(encoding="utf-8-sig")
        offset = s["start"]/1000
        filters += f",setpts=PTS+{offset}/TB,ass=film.ass,setpts=PTS-STARTPTS"
        if s["name"] == "C":
            filters += ",drawbox=color=black:t=fill:enable='lt(t,0.4)'"
        ff("-ss",str(s["start"]/1000),"-i",str(recording),"-t","0.4" if bad else "1",
           "-vf",filters,"-threads","1","-c:v","libx264","-b:v",str(s["bitrate"])+"k",*audio,str(target),cwd=target.parent)
        if not bad:
            cover = target.with_suffix(".png")
            ff("-ss",str((s["cover"]-s["start"])/1000),"-i",str(target),
               "-frames:v","1","-threads","1",str(cover))
            assert cover.stat().st_size > 0
            print("字幕和封面", ass.name, s["name"], s["cover"], cover.stat().st_size)

    first = book.batch(tool,tmp_path,render)
    print("首次", first)
    assert [r["status"] for r in first.values()] == ["done","failed","done"]
    assert "时长" in first[b]["issues"][-1]["reason"]
    assert any(i["code"] == "black" and not i["blocking"] for i in first[c]["issues"])
    def stamps():
        return [(f.stat().st_mtime_ns,sha256(f.read_bytes()).hexdigest())
                for f in (Path(first[k]["output"]) for k in (a,c))]
    saved = stamps()
    book = Collection(p,book.path)
    final = book.batch(tool,tmp_path,render,retry=b)
    assert all(r["status"] == "done" for r in final.values())
    assert book.batch(tool,tmp_path,render) == final
    assert calls == ["A","B","C","B"] and stamps() == saved
    assert sha256(recording.read_bytes()).hexdigest() == original
    print("重試後", final, calls, "A/C 時戳與 SHA256 不變", saved, "來源", original)
    with pytest.raises(ValueError):
        book.batch(tool,tmp_path,render,retry=a)
    black = tmp_path/"black.mp4"
    ff("-f","lavfi","-i","color=black:s=160x90:r=30:d=1","-threads","1",str(black))
    with pytest.raises(RuntimeError,match="音频"):
        inspect_output(tool,black,book.settings(a))
    assert any(i.blocking and i.code == "black"
               for i in inspect_output(tool,black,dict(book.settings(a),audio=False)))
    print("全黑及缺音軌阻斷通過")
    target = Path(final[b]["output"])
    target.rename(target.with_name("moved.mp4"))
    assert book.batch(tool,tmp_path,render)[b]["status"] == "failed"
    assert calls == ["A","B","C","B"]
    book.switch(a)
    book.edit(end=600)
    assert any(i.code == "trim" and not i.blocking for i in book.check(a,tool))
    book.edit(size=500,width=90,height=160)
    book.correct("a", "TOO LONG " * 80)
    assert any(i.code == "layout" and i.blocking for i in book.check(a,tool))


def test_panel(tmp_path):
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QEventLoop, QTimer
    from twobyteasr.exports.output_collection_ui import OutputPanel

    app = QApplication.instance() or QApplication([])
    p = source(tmp_path/"missing.mp4")
    book = Collection(p, tmp_path/"ui.outputs.json")
    panel = OutputPanel(book, "ffmpeg", tmp_path, MagicMock())
    click = lambda name: panel.buttons[name].click()
    click("新增")
    panel.fields["end"].setValue(1000)
    click("应用设置")
    click("复制")
    click("新增")
    assert panel.films.count() == 3
    panel.films.setCurrentRow(1)
    assert book.active == book.ids[1] and panel.fields["end"].value() == 1000
    panel.fields["gain"].setValue(-8)
    panel.films.setCurrentRow(2)
    assert book.active == book.ids[1] and panel.fields["gain"].value() == -8
    click("应用设置")
    panel.text.setText("人工採用")
    panel.sync.setChecked(True)
    click("采用勘误")
    assert all(book.project(k).cues[0].text == "人工採用" for k in book.ids)
    click("撤销")
    assert book.project(book.active).cues[0].text == "原稿"
    assert book.project(book.ids[0]).cues[0].text == "人工採用"
    for name in ("一键检查", "批次交付"):
        click(name)
        loop = QEventLoop()
        panel.worker.finished.connect(loop.quit)
        QTimer.singleShot(5000, loop.quit)
        loop.exec()
        app.processEvents()
        assert panel.worker is None and panel.isEnabled()
        assert panel.issues.count() == 3, panel.note.text()
        panel.films.setCurrentRow(0)
        assert panel.issues.count() == 3
        print(name, panel.note.text())
    assert all(book.receipt(k)["status"] == "blocked" for k in book.ids)
    panel.close()


def test_interruption_and_atomic_correction(tmp_path):
    import json
    p = source(tmp_path/"x.mp4")
    book = Collection(p, tmp_path/"draft.outputs.json")
    a = book.add("一")
    b = book.add("二")
    with pytest.raises(KeyError):
        book.correct("a", "不應採用", targets=(a,"missing"))
    assert all(book.project(k).cues[0].text == "原稿" for k in book.ids)
    state = json.loads(book.path.read_bytes())
    state["films"][a]["status"] = "running"
    state["films"][b]["status"] = "queued"
    book.path.write_text(json.dumps(state), encoding="utf8")
    recovered = Collection(p, book.path)
    assert recovered.receipt(a)["status"] == "failed"
    assert recovered.receipt(a)["issues"][0]["code"] == "interrupted"
    assert recovered.receipt(b)["status"] == "queued"
    print("中斷待確認、未執行仍排隊、同步失敗無局部寫入")
