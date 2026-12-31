"""Explicit per-caption controls. All asynchronous completions are owner and cue bound."""
from __future__ import annotations

from pathlib import Path
import uuid

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit

from ..glossary.adaptive_intent import KINDS, SOUND, digest, clean
from ..glossary.adaptive_service import engine
from ..projects.document_read import read_cue_by_id, read_value
from .adaptive_capture import excerpt, source_job


def _stamp(cue):
    return cue.id, cue.text, cue.start_ms, cue.end_ms, cue.speaker_id


def _hint(page, text):
    if hasattr(page, "_show_studio_hint"):
        page._show_studio_hint(text)


def _head(page):
    return (getattr(page.undo_stack, "graph", {}) or {}).get("head", "")


def _confirm(page, before, after, intent=""):
    dialog = QDialog(page)
    dialog.setWindowTitle("记住这次纠错")
    layout = QFormLayout(dialog)
    original, corrected = QLineEdit(before), QLineEdit(after)
    original.setMinimumWidth(340)
    for field in (original, corrected):
        field.setMaxLength(96)
    layout.addRow("识别写法", original)
    layout.addRow("实际说法", corrected)
    modes = QComboBox()
    for kind in ("correction", "homophone", "name", "tail", "number", "omission"):
        modes.addItem(KINDS[kind], kind)
    # Phonetic classification is reserved for the storage worker.
    if modes.findData(intent) >= 0:
        modes.setCurrentIndex(modes.findData(intent))
    elif before.startswith(after) and len(before) == len(after)+1:
        modes.setCurrentIndex(modes.findData("tail"))
    layout.addRow("分类", modes)
    layout.addRow(QLabel("可只保留需要纠正的词组。仅记录证据，不更改本句。"))
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addRow(buttons)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return
    a, b = clean(original.text()), clean(corrected.text())
    if not a or not b or a == b or a not in before or b not in after:
        _hint(page, "请从识别原文和当前字幕中分别选取不同的写法。")
        return
    return a, b, modes.currentData()


def _suggestion(db, project, cue, job, undo):
    rows = db.applications(project=project, cue=cue)
    if not rows and job:
        rows = db.applications(job=job, cue=cue)
    cfg = db.settings()
    cfg.update(db.profile(project))
    for row in rows:
        if job and row["job"] != job:
            continue
        if undo and row["outcome"] == "applied":
            return row
        if (not undo and row["outcome"] == "suggested" and cfg["mode"] in ("suggest","auto")
                and not cfg["shadow"]):
            rule = db.db.execute("SELECT * FROM rules WHERE id=?", (row["rule"],)).fetchone()
            if (rule and rule["version"] == row["version"] and db.grade(rule) >= 1
                    and not db.db.execute("SELECT 1 FROM ignored WHERE project=? AND cue=?", (project, cue)).fetchone()):
                from ..glossary.adaptive_policy import Plan
                import json
                scope = json.loads(rule["scope"])
                if any(scope.get(k) and scope[k] != cfg[k] for k in ("streamer","game","series")):
                    continue
                check = Plan(db, {**scope, "media": row["media"], "project": project})
                if any(r["id"] == row["rule"] for r in check.relevant(row["before_text"])):
                    return row


def _enrich(db, item, path):
    from ..glossary.adaptive_acoustics import enrich
    return enrich(item, path) if path else item


def _sample_path(project, cue, item):
    """For explicit marks bind the actual audio layer or decline sampling."""
    from ..playback.audio_graph import capture_audio_graph
    try:
        path = Path(project.media.path)
        from ..glossary.adaptive_policy import original_identity
        identity = original_identity({k: read_value(project, "generation_metadata", k, {}) for k in
                                      ("media_identity","input_source_identities")},path)
        if not item["media"] or not identity.get("path") or Path(identity["path"]) != path:
            return ""
        graph = capture_audio_graph(project)
        active = [layer for layer in graph["segments"]
                  if layer["timeline_in_ms"] < cue.end_ms and cue.start_ms < layer["timeline_out_ms"]]
        if len(active) != 1:
            return ""
        layer = active[0]
        if (layer.get("playback_rate",1) != 1 or Path(layer["source_path"]) != path
                or layer.get("stream_index",0) != item["audio_stream"]
                or layer["timeline_in_ms"] > cue.start_ms or cue.end_ms > layer["timeline_out_ms"]
                or cue.start_ms-layer["timeline_in_ms"]+layer["source_in_ms"] != item["start_ms"]):
            return ""
        item["offset_ms"] = layer.get("stream_start_ms",0)
        return str(path)
    except Exception:
        return ""


def _run(page, project, key, action):
    if page.project is not project:
        return
    try:
        cue = read_cue_by_id(project, key)
    except KeyError:
        return
    service = engine()
    cfg = service.config
    project_id = str(project.project_id)
    job = source_job(str(read_value(project, "generation_metadata", "job_id", "") or ""), key)
    node = _head(page)
    stamp = _stamp(cue)
    generation = getattr(page.session, "generation", None)

    def same():
        if (page.project is not project or node != _head(page)
                or generation != getattr(page.session, "generation", None)):
            return False
        try:
            return _stamp(read_cue_by_id(project, key)) == stamp
        except KeyError:
            return False

    def later(future, callback):
        timer = QTimer(page)
        def poll():
            if not future.done():
                return
            timer.stop()
            timer.deleteLater()
            if not same():
                return
            try:
                callback(future.result())
            except Exception:
                _hint(page, "本次操作未完成。请在兔白记忆中检查设置和数据库状态。")
        timer.timeout.connect(poll)
        timer.start(25)

    if action in ("view","manage"):
        from ..glossary.adaptive_ui import open_memory
        options = (dict(cue_id=key, job=job) if job else dict(project_id=project_id, cue_id=key))
        open_memory(page, **(options if action=="view" else {}))
        return
    original = str(getattr(cue, "original_text", "") or cue.text)
    if action == "term":
        from ..glossary.adaptive_ui import promote_term
        _hint(page, promote_term(page, original, cue.text))
        return
    if action in ("bind","local"):
        if cfg["mode"]=="off":
            _hint(page, "记忆已关闭。")
            return
        selected = cfg if action=="bind" else {}
        label = "、".join(selected.get(k,"") for k in ("streamer","game","series") if selected.get(k))
        later(service.submit("bind", project_id, selected, expected={"epoch":cfg["epoch"]}),
              lambda _: _hint(page, "本工程的后续学习范围已更新为" + (label or "仅此工程") + "。"))
        return
    if action == "ignore":
        later(service.submit("ignore", project_id, key), lambda _: _hint(page, "本句已排除，原学习证据已移除。"))
        return
    if action in ("undo", "accept"):
        undo = action == "undo"
        def apply(row):
            from ..timeline.studio_commands import MutationOrigin
            if (not row or cue.text != row["after_text" if undo else "before_text"]
                    or cue.start_ms != row["start_ms"] or cue.end_ms != row["end_ms"]
                    or cue.speaker_id in getattr(page.timeline, "locked_speakers", ())
                    or (not undo and key in (read_value(project,"studio_state","manual_caption_text",{}) or {}))):
                _hint(page, "没有仍适用于本句的操作，或字幕已修改、锁定。")
                return
            target = row["before_text" if undo else "after_text"]
            changed = page.cue_controller.set_text(key, target, command_text="撤销自动纠错" if undo else "采纳记忆建议",
                origin=MutationOrigin.USER_EDIT if undo else MutationOrigin.MODEL_ADOPTION)
            if changed:
                _hint(page, "已还原识别原文，可撤销。" if undo else "已采纳本句建议，可撤销。")
        later(service.submit(_suggestion, project_id, key, job, undo), apply)
        return
    if cfg["mode"] == "off" or not cfg["learn"]:
        _hint(page, "学习已关闭或暂停，请先在兔白记忆中开启。")
        return
    expected = {"epoch":cfg["epoch"]}
    item = excerpt(project, cue, cfg, before=cue.text, action=action, origin="explicit")
    item["node"] = node or "mark-"+uuid.uuid4().hex
    def record(row):
        if same() and service.config.get("epoch") == cfg["epoch"]:
            later(service.submit("record",[row],expected=expected),
                  lambda n: _hint(page, "已记入兔白记忆。" if n else "记录已存在，或本句不符合学习条件。"))
    if action in SOUND:
        path = _sample_path(project, cue, item)
        if not path:
            _hint(page, "无法唯一对应到原音轨，未记录这段声音。")
            return
        item["node"] = "mark-"+uuid.uuid4().hex
        item["kind"] = action
        item["action"] = "sound-"+action
        later(service.submit(_enrich, item, path), record)
    elif action == "confirm":
        def confirm(latest):
            before = original
            if (latest and latest.get("source") and latest.get("target") == cue.text
                    and latest["intent"] not in SOUND):
                before = latest["source"]
                item["node"] = latest["node"]
            if not before.strip() or before == cue.text:
                _hint(page, "本句还没有可确认的修改，请先修正原文。")
                return
            result = _confirm(page, before, cue.text, (latest or {}).get("intent",""))
            if result:
                a,b,kind = result
                record(dict(item, before=a, after=b, kind=kind, action="confirm-"+digest(a,b,kind)))
        later(service.submit("latest",project_id,key), confirm)


def add_memory_menu(page, menu, cue_id):
    project = page.project
    group = menu.addMenu("兔白记忆")
    entries = (("记住这次纠错…","confirm"), ("这是剪辑改写，不要学习","ignore"),
               ("标记为背景歌词","lyrics"), ("标记为正常对白","speech"),
               ("标记为游戏对白","game_voice"), ("标记为主播跟唱","singalong"), ("不要再恢复这段","exclude"),
               ("添加到术语库…","term"), ("查看本句应用的记忆","view"),
               ("采纳本句建议","accept"), ("撤销自动纠错","undo"), ("管理兔白记忆…","manage"))
    cfg=engine().config
    profile=" / ".join(cfg[k] for k in ("streamer","game","series") if cfg[k])
    if profile:
        entries += (("本工程绑定当前档案（"+profile[:24]+"）","bind"),)
    entries += (("取消档案绑定，仅在本工程学习","local"),)
    def invoke(action):
        try:
            _run(page, project, cue_id, action)
        except Exception:
            _hint(page, "兔白记忆暂不可用，字幕保持原样。")
    for title, action in entries:
        if action in ("lyrics","term","view"):
            group.addSeparator()
        group.addAction(title, lambda checked=False, key=action: invoke(key))
    return group
