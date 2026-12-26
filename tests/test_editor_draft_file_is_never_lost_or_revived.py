"""打字草稿檔：新的一份寫好之後才刪舊的；使用者已經放棄的草稿不能又冒出來。"""
import json
import threading

from twobyteasr.projects import editor_recovery


def snapshot(folder, text="打到一半", previous=None):
    valid = threading.Event()
    valid.set()
    return dict(valid=valid, path=str(folder / "now.json"), previous_file=previous and str(previous), revision=1,
                payload=dict(version=1, project_id="p", cue_id="c", base_text="", text=text, saved_at=1.0))


def test_a_draft_is_written_and_replaces_the_previous_one(tmp_path):
    old = tmp_path / "old.json"
    old.write_text("{}", "utf-8")
    assert editor_recovery.persist_snapshot(snapshot(tmp_path, previous=old), tmp_path / "auto.2byteproj")
    kept = json.loads((tmp_path / "now.json").read_text("utf-8"))
    assert kept["text"] == "打到一半" and kept["autosave"] == str(tmp_path / "auto.2byteproj")
    assert not old.exists()


def test_a_given_up_draft_is_not_written(tmp_path):
    draft = snapshot(tmp_path)
    draft["valid"].clear()
    assert not editor_recovery.persist_snapshot(draft, "")
    assert not list(tmp_path.iterdir())


def test_a_draft_given_up_while_it_was_being_written_does_not_come_back(tmp_path, monkeypatch):
    draft, write = snapshot(tmp_path), editor_recovery.write_draft

    def slow_write(path, payload):
        write(path, payload)
        draft["valid"].clear()
    monkeypatch.setattr(editor_recovery, "write_draft", slow_write)
    assert not editor_recovery.persist_snapshot(draft, "")
    assert not (tmp_path / "now.json").exists()


def test_when_the_new_draft_cannot_be_written_the_old_one_stays(tmp_path, monkeypatch):
    old = tmp_path / "old.json"
    old.write_text("{}", "utf-8")

    def full_disk(*_args):
        raise OSError("disk full")
    monkeypatch.setattr(editor_recovery, "write_draft", full_disk)
    try:
        editor_recovery.persist_snapshot(snapshot(tmp_path, previous=old), "")
    except OSError:
        pass
    assert old.exists()
