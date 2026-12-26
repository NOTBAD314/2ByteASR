"""Runs inside one historical tree, in a process of its own, and does what that version does.

The parent sends one JSON request per line and gets one JSON answer per line. Everything that reads, edits or writes a
project here is that version's own code: its dataclasses, its loader, its undo commands, its writer. This file only
finds them (packages moved in 0.8.2) and calls them in the order that version's window does.

Python 3.10, standard library, no import from the lab: the historical tree must be the only ``twobyteasr`` around.
"""
from __future__ import annotations

import copy
import errno
import importlib
import inspect
import json
import os
import sys
import traceback
from dataclasses import asdict, fields, is_dataclass
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
SANDBOX = Path(sys.argv[2]).resolve()
HOME_KEYS = ("LOCALAPPDATA", "APPDATA", "HOME", "USERPROFILE", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME",
             "XDG_STATE_HOME", "TEMP", "TMP", "TMPDIR")


def _use_home(folder):
    folder = _inside(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for key in HOME_KEYS:
        os.environ[key] = str(folder)
    import tempfile
    tempfile.tempdir = None


def _inside(path) -> Path:
    """Only the sandbox may be read or written: this lab never touches anybody's own project."""
    path = Path(path).resolve()
    if path != SANDBOX and SANDBOX not in path.parents:
        raise PermissionError(f"不在實驗室沙箱內：{path}")
    return path


_use_home(SANDBOX / "home")
sys.path.insert(0, str(ROOT))
_PLACES = {}


def module(name):
    """``studio_commands`` wherever this version keeps it."""
    if name not in _PLACES:
        found = [path for path in (ROOT / "twobyteasr").rglob(name + ".py")]
        if len(found) != 1:
            raise LookupError(f"{name}: {len(found)}")
        _PLACES[name] = ".".join(found[0].relative_to(ROOT).with_suffix("").parts)
    return importlib.import_module(_PLACES[name])


def has(name) -> bool:
    try:
        module(name)
        return True
    except LookupError:
        return False


def _application():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- building a project with this version's records

NESTED = {"media": "StudioMedia", "media_pool": "MediaAsset", "video_tracks": "VideoTrack",
          "audio_tracks": "AudioTrack", "av_track_groups": "AVTrackGroup", "cues": "StudioCue",
          "speakers": "StudioSpeaker", "styles": "SubtitleStyle"}


def _record(sp, name, value, omitted):
    cls = getattr(sp, name)
    known = {item.name for item in fields(cls)}
    for key in value.keys() - known:
        omitted.append([name, key])
    row = {key: copy.deepcopy(item) for key, item in value.items() if key in known}
    if name == "VideoTrack":
        row["clips"] = [_record(sp, "VideoClip", clip, omitted) for clip in row.get("clips", [])]
    elif name == "AudioTrack":
        row["clips"] = [_record(sp, "AudioClip", clip, omitted) for clip in row.get("clips", [])]
    elif name == "VideoClip" and "transform" in row:
        row["transform"] = _record(sp, "VideoTransform", row["transform"], omitted)
    return cls(**row)


def build(spec):
    """A project of this version out of a neutral description. What the version has no field for is reported."""
    sp, omitted = module("studio_project"), []
    values = {}
    known = {item.name for item in fields(sp.SubtitleProject)}
    for key, value in spec.items():
        if key == "schema_version":
            continue
        if key not in known:
            omitted.append(["SubtitleProject", key])
        elif key == "media":
            values[key] = _record(sp, NESTED[key], value, omitted)
        elif key in NESTED:
            values[key] = [_record(sp, NESTED[key], row, omitted) for row in value]
        else:
            values[key] = copy.deepcopy(value)
    project = sp.SubtitleProject(**values)
    project.validate()
    return project, sorted(set(map(tuple, omitted)))


# ------------------------------------------------------------------------------------------ opening and saving

def load(path, depth="window"):
    """``file``: the loader alone. ``window``: also what the Studio window does before it shows the project."""
    sp = module("studio_project")
    project = sp.load_project(_inside(path))
    if depth == "file":
        return project
    if has("save_ownership"):
        module("save_ownership").bind_studio_reader(project)
    if has("project_open_preparation"):
        prep = module("project_open_preparation")
        if prep.prepared(project) is None:
            prep.prepare(project)
        return project
    # Before 0.9.2 the controller did these itself. Which of them exist is read from its source.
    source = _source("studio_project_controller")
    timeline, sources = module("studio_caption_timeline"), module("caption_source_receipts")
    if "ensure_independent_captions(project)" in source:
        timeline.ensure_independent_captions(project)
    if "recover_caption_sources(project)" in source:
        sources.recover_caption_sources(project)
    if "recover_caption_words(project" in source:
        words = timeline.recover_caption_words
        words(project, allow_realign=False) if "allow_realign" in inspect.signature(words).parameters else words(project)
    if "refresh_automatic_roles(project" in source:
        module("speaker_roles").refresh_automatic_roles(project, sp.speaker_track_preference())
    if "validate_project(project" in source:    # 0.8.2: a project that fails this is not shown
        rules = module("subtitle_consistency")
        checked = rules.validate_project(project, stage="load")
        if not checked.ok:
            raise rules.SubtitleConsistencyError(checked)
    return project


def module_file(name) -> Path:
    return next((ROOT / "twobyteasr").rglob(name + ".py"))


def _source(name) -> str:
    try:
        return module_file(name).read_text(encoding="utf-8")
    except StopIteration:
        return ""


def snapshot(project):
    """The frozen revision this version's window hands to its writer."""
    keeper = vars(project).get("_pmlab_store")
    if keeper is None:
        keeper = module("studio_revisions").StudioRevisionStore(project)
        vars(project)["_pmlab_store"] = keeper
    if "refresh_persistence(generation, deep=True)" in _source("studio_save"):
        return keeper.refresh_persistence(1, deep=True)
    return keeper.refresh_persistence(1)


def store(project, path, writer="window"):
    """``window``: what Ctrl+S runs. ``plain``: ``save_project``, which Ctrl+S was until 0.8.1.

    0.8.2 hands a frozen revision to a writer thread, 0.9.6 writes it compact, 1.3.1 first compares the file on disk
    with the one that was opened. Each is read from that version's own source, not from its number."""
    sp, path = module("studio_project"), _inside(path)
    if writer == "plain" or not _source("studio_save"):
        return sp.save_project(project, path)
    options = {"compact": True} if "request.revision, request.path, compact=True" in _source("persistence_queue") else {}
    revision = snapshot(project)
    if not has("project_disk"):
        return sp.save_project_revision(revision, path, **options)[0]
    with module("project_disk").writing(path, vars(project).get("_studio_disk_version")) as ticket:
        saved = sp.save_project_revision(revision, path, **options)[0]
        vars(project)["_studio_disk_version"] = ticket.receipt()
    return saved


def shown(project):
    """The project as this version would write it, without touching the open one."""
    twin = copy.deepcopy(project)
    twin.__dict__.pop("_pmlab_store", None)
    return json.loads(json.dumps(twin.to_dict(), ensure_ascii=True))


# ------------------------------------------------------------------------------------- editing with undo steps

class Session:
    """An open project and the undo stack its window would have."""

    warned = ""

    def __init__(self, project):
        _application()
        from PySide6.QtCore import QObject
        from PySide6.QtGui import QUndoStack
        self.owner = QObject()
        self.owner.project = self.project = project
        self.journalled = has("history_drawer_ui")
        self.stack = module("history_drawer_ui").HistoryStack(self.owner) if self.journalled else QUndoStack(self.owner)
        self.owner.undo_stack = self.stack

    def cue(self, cue_id):
        return next(cue for cue in self.project.cues if cue.id == cue_id)

    def do(self, step):
        kind, project, commands = step["do"], self.project, module("studio_commands")
        if step.get("saved_history") and not self.journalled:
            return
        if kind == "undo":
            for _ in range(step.get("n", 1)):
                self.stack.undo()
        elif kind == "redo":
            for _ in range(step.get("n", 1)):
                self.stack.redo()
        elif kind == "text":
            self.stack.push(commands.SetCueFieldsCommand(project, step["cue"], {"text": step["value"]}, "编辑字幕"))
        elif kind == "fields":
            self.stack.push(commands.SetCueFieldsCommand(project, step["cue"], step["value"], "编辑字幕"))
        elif kind == "time":
            moved = copy.deepcopy(self.cue(step["cue"]))
            moved.start_ms, moved.end_ms = step["start"], step["end"]
            self.stack.push(commands.EditCueIntervalsCommand(project, {step["cue"]: moved}))
        elif kind == "shift":                   # what a ripple edit does: every later caption moves
            moved = {}
            for cue in list(project.cues)[step.get("start", 0):]:
                moved[cue.id] = copy.deepcopy(cue)
                moved[cue.id].start_ms += step["by"]
                moved[cue.id].end_ms += step["by"]
            self.stack.push(commands.EditCueIntervalsCommand(project, moved))
        elif kind == "translate":
            self.translate(step["cue"], step["value"])
        elif kind == "speaker":
            speakers = copy.deepcopy(list(project.speakers))
            for speaker in speakers:
                if speaker.id == step["speaker"]:
                    for key, value in step["value"].items():
                        setattr(speaker, key, value)
            self.stack.push(commands.SpeakerStateCommand(project, speakers, list(project.cues), "编辑说话人"))
        elif kind == "delete":
            self.stack.push(commands.ReplaceCuesCommand(
                project, [cue for cue in project.cues if cue.id != step["cue"]], "删除字幕"))
        elif kind == "insert":
            sp = module("studio_project")
            cue, rows = _record(sp, "StudioCue", step["value"], []), list(project.cues)
            rows.append(cue)
            rows.sort(key=lambda row: (row.start_ms, row.end_ms))
            self.stack.push(commands.ReplaceCuesCommand(project, rows, "添加字幕"))
        elif kind == "clip":
            self.clip(step["clip"], step["value"])
        elif kind == "checkout":
            self.checkout(step)
        else:
            raise ValueError(kind)

    def translate(self, cue_id, value):
        commands = module("studio_commands")
        if not has("subtitle_translation"):
            self.stack.push(commands.SetCueTranslationCommand(self.project, cue_id, value))
            return
        rules = module("subtitle_translation")
        before = rules.snapshot(self.project)
        twin = copy.deepcopy(self.project)
        twin.__dict__.pop("_pmlab_store", None)
        _, after = rules.set_manual(twin, cue_id, value)
        self.stack.push(module("studio_bilingual").ApplyTranslationSnapshotCommand(
            self.project, before, after, (cue_id,), "编辑译文"))

    def clip(self, clip_id, values):
        project = self.project
        tracks = copy.deepcopy(list(project.video_tracks))
        for track in tracks:
            for clip in track.clips:
                if clip.id == clip_id:
                    for key, value in values.items():
                        target, name = (clip.transform, key[10:]) if key.startswith("transform.") else (clip, key)
                        setattr(target, name, copy.deepcopy(value))
        self.stack.push(module("studio_media_commands").MediaGraphCommand(
            project, list(project.media_pool), tracks, list(project.audio_tracks), list(project.av_track_groups),
            "编辑片段"))

    def graph(self):
        if not self.journalled:
            return None
        graph = module("history_drawer_ui").journal(self.project)
        return {"head": graph["head"], "nodes": {
            key: {"parent": node["parent"], "label": node["label"], "records": len(list(node["delta"]))}
            for key, node in graph["nodes"].items()}}

    def checkout(self, step):
        """Go to a node of the saved history: ``back`` steps above the head, or a node by its id."""
        graph = self.graph()
        target = step.get("node") or graph["head"]
        for _ in range(step.get("back", 0)):
            target = graph["nodes"][target]["parent"]
        self.stack.checkout(target)


# ---------------------------------------------------------------------------------- stopping a save half way

class Stop:
    """Counts what a writer does to the disk and ends the process, or fails like a full disk, at the n-th.

    The process ends *before* the n-th call, so every state a power cut could leave between two calls is produced.
    Files opened for writing count too: a project written in place would show up as ``open <project>``."""
    CALLS = ("replace", "link", "rename", "fsync", "unlink")
    active = None

    def __init__(self, at=0, how="exit"):
        self.at, self.how, self.count, self.log = at, how, 0, []

    def __enter__(self):
        if Stop.active is None:
            sys.addaudithook(Stop._audit)       # cannot be taken off again; it looks at ``active``
        Stop.active = self
        self.real = {name: getattr(os, name) for name in self.CALLS}
        for name, call in self.real.items():
            setattr(os, name, self._wrap(name, call))
        return self

    def __exit__(self, *_):
        Stop.active = False
        for name, call in self.real.items():
            setattr(os, name, call)

    @staticmethod
    def _audit(event, args):
        stop = Stop.active
        if not stop or event != "open" or not isinstance(args[0], str) or not isinstance(args[2], int):
            return
        if args[2] & (os.O_WRONLY | os.O_RDWR) and Path(args[0]).resolve().is_relative_to(SANDBOX):
            stop._count("open", args[:1])

    def _count(self, name, args):
        self.count += 1
        where = " ".join(Path(os.fspath(a)).name for a in args if isinstance(a, (str, os.PathLike)))
        self.log.append(f"{name} {where}".strip())
        if self.count == self.at:
            if self.how == "exit":
                os._exit(75)
            raise OSError(errno.ENOSPC, "No space left on device")

    def _wrap(self, name, call):
        def run(*args, **kwargs):
            self._count(name, args)
            return call(*args, **kwargs)
        return run


# ------------------------------------------------------------------------------------------------- requests

STAGE = ""


def run(request):
    global STAGE
    op, STAGE = request["op"], "open"
    if request.get("home"):
        _use_home(request["home"])
    sp = module("studio_project")
    if op == "hello":
        return {"schema_version": sp.PROJECT_SCHEMA_VERSION, "suffix": sp.PROJECT_SUFFIX,
                "revision_writer": hasattr(sp, "save_project_revision"), "history": has("history_drawer_ui"),
                "translation_records": has("subtitle_translation"),
                "records": {name: [item.name for item in fields(getattr(sp, name))]
                            for name in (*NESTED.values(), "VideoClip", "VideoTransform", "AudioClip")}}
    if op == "create":
        # What recognition leaves is ``raw``. A project anybody worked on was opened, edited and saved in the window.
        project, omitted = build(request["spec"])
        path = str(store(project, request["path"], "plain"))
        if not request.get("raw"):
            project = load(path)
            session = Session(project)
            for step in request.get("steps", ()):
                session.do(step)
            path = str(store(project, path))
        return {"omitted": omitted, "path": path}
    if op == "autosave":
        project = load(request["path"], request.get("depth", "window"))
        session = Session(project)
        for step in request.get("steps", ()):
            session.do(step)
        made = module("studio_revisions").StudioRevisionStore(project).refresh_persistence(1)
        target, _ = sp.save_autosave_revision(made, request["path"], session_id="pmlabsession")
        return {"path": str(target), "shown": shown(project)}
    if op == "recover":
        project = load(request["path"], "file")
        found = sp.recoverable_autosave(request["path"], official=project)
        if isinstance(found, tuple):
            found = found[0]
        answer = {"candidate": str(found) if found else ""}
        if found:
            answer["shown"] = shown(sp.load_project(_inside(found)))
            if request.get("into"):             # what a window that accepted the offer saves
                store(load(found), request["into"])
        return answer
    if op != "run":
        raise ValueError(op)

    project = load(request["path"], request.get("depth", "window"))
    answer = {}
    if request.get("dump"):
        answer["opened"] = shown(project)
    session, done, STAGE = Session(project), [], "edit"
    answer["steps"] = done
    for step in request.get("steps", ()):
        try:
            session.do(step)
            done.append({"ok": True})
        except (ValueError, KeyError, StopIteration, IndexError, TypeError, AttributeError, RuntimeError) as error:
            done.append({"ok": False, "error": type(error).__name__, "message": str(error)[:300]})
            if not step.get("may_fail"):
                raise
    if request.get("graph"):
        answer["graph"] = session.graph()
        answer["warned"] = session.warned           # what the window tells the user about this history when it opens
    if request.get("swap"):                     # somebody else saves the same file while this window has it open
        import shutil
        shutil.copyfile(_inside(request["swap"]), _inside(request["path"]))
    if request.get("save"):
        STAGE = "save"
        stop = Stop(request.get("stop_at", 0), request.get("stop_how", "exit"))
        with stop:
            try:
                answer["path"] = str(store(project, request["save"], request.get("writer", "window")))
            finally:
                answer["disk"] = stop.log
    if request.get("dump_after"):
        answer["after"] = shown(project)
    return answer


def main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    import socket

    def offline(*_args, **_kwargs):
        raise OSError("實驗室不連線")
    socket.socket.connect = offline
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)                               # what a historical module prints is no answer
    out.write('{"ready": true}\n')
    out.flush()
    for line in sys.stdin:
        try:
            answer = {"ok": True, **run(json.loads(line))}
        except BaseException as error:  # noqa: BLE001 - the parent records it as this version's answer
            if isinstance(error, (KeyboardInterrupt, SystemExit)):
                raise
            answer = {"ok": False, "stage": STAGE, "error": type(error).__name__, "message": str(error)[:600],
                      "trace": traceback.format_exc(limit=-4)[-1500:]}
        out.write(json.dumps(answer, ensure_ascii=True) + "\n")
        out.flush()


if __name__ == "__main__":
    main()
