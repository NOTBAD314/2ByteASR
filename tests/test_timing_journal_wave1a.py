import json
from types import SimpleNamespace as NS

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
from twobyteasr.projects.timing_journal import TimingJournal, journal_path


def test_unsaved_split_delete_undo_redo_exact_order_and_text(tmp_path):
    project = SubtitleProject(media=StudioMedia(path="sample", duration_ms=2000),
                              cues=[StudioCue("a", 0, 800, "双语")])
    path = None
    journal = TimingJournal(project, lambda: path)
    runtime = state_for(project)
    def publish(rev, action, ids):
        runtime.reindex_cues(project)
        journal.consume(NS(action_id=action, revision=rev, dirty=DirtyDomain.CUE_MODEL,
                           affected_cue_ids=frozenset(ids)))
    a = project.cues[0]
    a.end_ms = 400
    b = StudioCue("b", 400, 800, "乙")
    project.cues.append(b)
    publish(1, "split", "ab")
    project.cues.remove(a)
    b.start_ms, b.end_ms = 0, 400
    publish(2, "ripple", "b")
    project.cues.insert(0, a)
    b.start_ms, b.end_ms = 400, 800
    publish(3, "undo", "ab")
    project.cues.remove(a)
    b.start_ms, b.end_ms = 0, 400
    publish(4, "redo", "b")
    path = tmp_path / "saved.2byteproj"
    journal.flush(wait=True)
    journal.close()
    rows = [json.loads(line) for line in journal_path(path).read_text("utf8").splitlines()]
    assert [(r["revision"], r["action"], r["cue"], r["before"], r["after"], r["text"]) for r in rows] == [
        (1, "split", "a", [0,800], [0,400], "双语"), (1,"split","b",None,[400,800],"乙"),
        (2, "ripple","a",[0,400],None,""), (2,"ripple","b",[400,800],[0,400],"乙"),
        (3, "undo","a",None,[0,400],"双语"), (3,"undo","b",[0,400],[400,800],"乙"),
        (4, "redo","a",[0,400],None,""), (4,"redo","b",[400,800],[0,400],"乙")]
