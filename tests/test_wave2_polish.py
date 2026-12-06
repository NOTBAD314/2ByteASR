import json
from types import SimpleNamespace

from twobyteasr.glossary.query_index import CardIndex, rebuild
from twobyteasr.projects import timing_journal


def test_expanded_legacy_pages_keep_independent_editable_fields(tmp_path):
    rows = [("cue-" + str(i), "Term" + str(i), [
        {"from": "Alias" + str(i), "to": "Term" + str(i), "confirmed": True, "origin": "手动"}])
        for i in range(53)]
    path = tmp_path / "cards.sqlite"
    rebuild(path, "A", "current", "source", rows, len(rows), lambda: True)
    reader = CardIndex.open(path, "A", "current")
    try:
        card = reader.query()[52]
        card["heard"].clear()
        card["categories"].clear()
        term = card["concept"]
        term["names"]["und"]["sources"][0]["from"] = "Changed"
        assert term["names"]["und"]["mishearings"] == ["Alias52"]
        assert term["categories"] == ["其他"]
        assert term["legacy_records"][0]["from"] == "Alias52"
        assert reader.record("cue-52")["heard"] == ["Alias52"]
    finally:
        reader.db.close()


def test_journal_resumes_from_last_acknowledged_tree_on_process_loss(tmp_path, monkeypatch):
    class Rows(list):
        def timing_rows(self):
            return iter(self)

        def _transport_owner(self):
            return self

    class LostProcess:
        def record(self, *_args):
            raise EOFError("closed")

        def close(self):
            pass

    target = tmp_path / "timing.jsonl"
    monkeypatch.setattr(timing_journal, "journal_path", lambda _path: target)
    journal = timing_journal.TimingJournal(SimpleNamespace(cues=[]))
    journal._process = LostProcess()
    journal._remote_tree = Rows([("a", 0, 4, "甲"), ("b", 7, 9, "乙")])
    rows = Rows([("a", 0, 3, "甲"), ("c", 4, 8, "丙")])
    batch = timing_journal._Batch(2, "undo", "now", SimpleNamespace(after=rows), None, rows, True)
    journal._prepare(batch, "project")
    journal._persist("project")
    values = [json.loads(line) for line in target.read_bytes().splitlines()]
    assert [(row["cue"], row["before"], row["after"], row["text"]) for row in values] == [
        ("a", [0, 4], [0, 3], "甲"), ("b", [7, 9], None, ""), ("c", None, [4, 8], "丙")]
