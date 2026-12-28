"""The engine next to the Studio's own classes. Needs the Studio's environment and a built `subsearch`.

    cargo build --release -p ss-cli
    python -m pytest native/subtitle_search/bridge -p no:cacheprovider
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT)]
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("TWOBYTEASR_TEST_ROOT", tempfile.mkdtemp(prefix="subtitle-search-"))
from twobyteasr.test_isolation import install

install()
import studio_rows
from subtitle_search import SearchFailed, SubtitleSearch
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, load_project, save_project

PROGRAM = os.environ.get("SUBSEARCH") or next((str(p) for name in ("subsearch", "subsearch.exe") if (p := HERE.parent / "target/release" / name).exists()), None)
pytestmark = pytest.mark.skipif(PROGRAM is None, reason="subsearch is not built")


@pytest.fixture
def search():
    with SubtitleSearch(PROGRAM) as client:
        yield client


def text(words, match="exact"):
    return {"kind": "text", "text": words, "match": match}


def keys(answer):
    assert answer["status"] == "ok", answer
    return [caption["key"] for result in answer["results"] for caption in result["captions"]]


# ---------------------------------------------------------------- the two readers of a project agree

def imported():
    """Imported tracks, translations in all three places they can be, locks, clips that share a caption."""
    cues = [
        StudioCue("a", 0, 1000, "你好", "S01"), StudioCue("a#2", 1000, 2000, "你好", "S01"), StudioCue("b", 2000, 3000, "世界", "S01"),
        StudioCue("c", 2000, 3000, "world", "EN"), StudioCue("d", 3000, 4000, "单独的轨道", "IND"), StudioCue("e", 3000, 4000, "bonjour", "FR"),
        StudioCue("f", 5000, 6000, "  ", "S01"), StudioCue("g", 6000, 7000, "没有语言", "NONE"), StudioCue("h", 7000, 8000, "一组", "S01"),
        StudioCue("k", 9000, 9500, "有纪录", "S01"), StudioCue("l", 9000, 9500, "两边都有", "S01"),
        StudioCue("i", 8000, 9000, "👍🏽 emoji\n第二行", "S02"), StudioCue("j", 9000, 9500, "旧的译文", "S01"),
    ]
    cues[8].appearance_override["translation_group"] = {"id": "g1", "text": "a group line"}
    project = SubtitleProject(media=StudioMedia("clip.mp4", duration_ms=10_000), cues=cues)
    project.generation_metadata.update({
        "language": {"requested": "auto", "code": "zh"},
        "subtitle_imports": {"tracks": {"EN": {"role": "translation", "language": "en"}, "IND": {"role": "independent", "language": "zh-Hans"},
                                        "FR": {"role": "independent", "language": "fr"}, "NONE": {"role": "independent"}}, "cues": {}},
        "translations": {"j": "an old line", "l": "the older table"},
        "translation_records": {"version": 1, "target": "ja", "history": [], "records": {"k": {"text": "a record", "target": "en"}, "l": {"text": "the record", "target": "en"}}},
    })
    project.studio_state.update({
        "locked_cue_ids": ["a"], "locked_speakers": ["S02"], "review_confirmations": {"b": True, "c": False}, "manual_caption_text": {"d": "单独的轨道"},
        "sound_event_notes": [{"id": "n1", "kind": "laugh", "start_ms": 100, "end_ms": 900, "confirmed": True}, {"id": "n1", "kind": "cry", "start_ms": 1, "end_ms": 2},
                              {"id": "bad", "kind": "laugh", "start_ms": 5, "end_ms": 5}, {"id": "odd", "kind": "unheard of", "start_ms": 5, "end_ms": 6}],
    })
    return project


@pytest.mark.parametrize("which", ["stream", "imported"])
def test_a_saved_project_reads_the_same_in_both(tmp_path, which):
    path = HERE.parent / "scenarios/stream.2byteproj" if which == "stream" else save_project(imported(), tmp_path / "p.2byteproj")
    project = load_project(path)
    here = list(studio_rows.rows(project))
    there = [json.loads(line) for line in subprocess.run([PROGRAM, "rows", str(path)], capture_output=True, check=True).stdout.decode("utf-8").splitlines()]
    blank = {"protect": [], "source": "", "language": "", "track_id": "", "speaker_id": "", "layer": "original", "storage": "cue"}
    there = [{**blank, **row} for row in there]
    by = lambda rows: {studio_rows.key(row): row for row in rows}
    assert by(there) == by(here)
    assert len(there) == len(here) == len(by(here))


def test_the_key_is_the_studios_key(search):
    project = imported()
    everything = list(studio_rows.rows(project))
    search.update(op="reconcile", project={"project_id": "p", "epoch": "", "revision": 1}, rows=everything)
    for row in everything:
        assert studio_rows.key(row) in keys(search.search({"find": text(row["text"].strip())}))


# ---------------------------------------------------------------- an open project

@pytest.fixture
def page(tmp_path):
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    app = widgets.QApplication.instance() or widgets.QApplication([])
    texts = ["迪莫和迪莫的朋友", "底墨来了", "轨道锁住的迪莫", "锁住的迪莫", "别的事情"]
    project = SubtitleProject(media=StudioMedia(str(tmp_path / "video.mp4"), duration_ms=60_000),
                              cues=[StudioCue(f"c{i}", i * 3000, i * 3000 + 1500, t, "S02" if i == 2 else "S01") for i, t in enumerate(texts)],
                              studio_state={"locked_cue_ids": ["c3"], "locked_speakers": ["S02"]})
    page = SubtitleStudioPage()
    page.open_project(save_project(project, tmp_path / "studio.2byteproj"))
    app.processEvents()
    yield page
    page.close_page()
    page.deleteLater()
    app.processEvents()


def submit(page, values):
    from twobyteasr.studio.subtitle_text_targets import entry_lookup
    from twobyteasr.studio.text_edit_submission import submit_text_changes
    live = entry_lookup(page.session.project)
    return submit_text_changes(page, values, {key: live[key] for key in values}, label="test")


def test_edits_reach_the_index_one_caption_at_a_time(search, page):
    from twobyteasr.projects.studio_runtime_state import state_for
    project = page.session.project
    feed = studio_rows.ProjectFeed(search, project)
    assert feed.reconcile()["outcome"] == "applied"
    deltas = []
    state_for(project).subscribe(deltas.append)
    submit(page, {"c4": "终末地下个月公测"})
    old = {"find": text("终末地"), "expect": feed.expect()}
    # The project has moved on and the index has not: no results rather than old ones.
    assert search.search(old)["status"] == "stale"
    results = [feed.edited(delta) for delta in deltas]
    assert results[-1]["outcome"] == "applied" and sum(r["retexted"] for r in results) == 1 and all(r["unchanged"] == 0 for r in results)
    assert keys(search.search({"find": text("终末地"), "expect": feed.expect()})) == ["c4"]
    page.session.undo_stack.undo()
    for delta in deltas[len(results):]:
        feed.edited(delta)
    assert keys(search.search({"find": text("终末地"), "expect": feed.expect()})) == []
    assert keys(search.search({"find": text("别的事情"), "expect": feed.expect()})) == ["c4"]


def test_a_missed_edit_is_noticed(search, page):
    from twobyteasr.projects.studio_runtime_state import state_for
    feed = studio_rows.ProjectFeed(search, page.session.project)
    feed.reconcile()
    submit(page, {"c4": "没有人通知索引"})
    deltas = []
    state_for(page.session.project).subscribe(deltas.append)
    submit(page, {"c0": "这次有通知"})
    result = feed.edited(deltas[0])
    assert result["retexted"] == 2 and result["unchanged"] == 3
    assert keys(search.search({"find": text("没有人通知"), "expect": feed.expect()})) == ["c4"]


def test_replacing_goes_through_the_studios_own_command(search, page):
    project = page.session.project
    feed = studio_rows.ProjectFeed(search, project)
    feed.reconcile()
    plan = search.plan(text("迪莫", "all"), "迪摩", feed.expect())
    assert plan["status"] == "ok"
    assert [s["text"] for s in plan["surfaces"] if s["selected"]] == ["迪莫"]
    assert "底墨" in [s["text"] for s in plan["surfaces"]]
    assert {s["key"]: s["reason"] for s in plan["skipped"]} == {"c2": "speaker_locked", "c3": "locked"}
    done = search.finish(plan, ["迪莫", "底墨"], feed.current(plan))
    values = {v["key"]: v["after"] for v in done["values"]}
    assert values == {"c0": "迪摩和迪摩的朋友", "c1": "迪摩来了"}
    assert submit(page, values).changed == {"c0", "c1"}
    assert [c.text for c in project.cues] == ["迪摩和迪摩的朋友", "迪摩来了", "轨道锁住的迪莫", "锁住的迪莫", "别的事情"]
    page.session.undo_stack.undo()
    assert project.cues[0].text == "迪莫和迪莫的朋友"


def test_an_edit_between_plan_and_yes_stops_everything(search, page):
    feed = studio_rows.ProjectFeed(search, page.session.project)
    feed.reconcile()
    plan = search.plan(text("迪莫"), "迪摩", feed.expect())
    submit(page, {"c0": "刚刚改了迪莫"})
    done = search.finish(plan, ["迪莫"], feed.current(plan))
    assert done["values"] == [] and done["refused"][0]["reason"] == "changed" and done["error"]


# ---------------------------------------------------------------- the process

def test_questions_that_cannot_be_read_do_not_end_the_process(search):
    with pytest.raises(SearchFailed):
        search.call("unheard of")
    with pytest.raises(SearchFailed):
        search.search({"find": {"kind": "text", "text": "a", "match": "nonsense"}})
    with pytest.raises(SearchFailed):
        search.search({"find": text("a"), "a field this version has not heard of": 1})
    # Half of an emoji, as a text field may hand it over.
    assert search.search({"find": text("\ud83d迪莫")})["status"] == "ok"
    assert search.search({"find": {"kind": "regex", "pattern": "("}})["status"] == "invalid"


def test_an_old_question_can_be_called_off(search):
    lines = [{"cue_id": f"c{i}", "text": "迪莫的技能是什么呢我们再看一次" * 3, "start_ms": i, "end_ms": i + 1} for i in range(60_000)]
    search.update(op="reconcile", project={"project_id": "p", "epoch": "", "revision": 1}, rows=lines)
    slow = {"find": {"kind": "regex", "pattern": "(?=.*一.*二)(迪|莫|的)+技"}}
    asked = [search.send("search", query=slow) for _ in range(4)]
    began = time.monotonic()
    for future in asked:
        search.cancel(future)
    states = [future.result(30)["status"] for future in asked]
    assert states[1:] == ["cancelled"] * 3 and time.monotonic() - began < 5
    after = search.search({"find": text("技能"), "limit": 1})
    assert (after["total"], after["places"]) == (60_000, 180_000)


def test_the_index_survives_the_process(tmp_path):
    path = tmp_path / "cache.ssidx"
    line = {"cue_id": "a", "text": "迪莫", "start_ms": 0, "end_ms": 1}
    with SubtitleSearch(PROGRAM, "--index", path) as first:
        first.update(op="reconcile", project={"project_id": "p", "epoch": "run", "revision": 7, "stamp": "file-1"}, rows=[line])
    with SubtitleSearch(PROGRAM, "--index", path) as second:
        assert second.hello["projects"] == [{"project_id": "p", "epoch": "run", "revision": 7, "stamp": "file-1"}]
        assert keys(second.search({"find": text("迪莫")})) == ["a"]
    path.write_bytes(path.read_bytes()[:-9])
    with SubtitleSearch(PROGRAM, "--index", path) as third:
        assert third.hello["projects"] == []


def test_a_process_that_ends_says_so():
    client = SubtitleSearch(PROGRAM)
    client._process.kill()
    client._process.wait()
    with pytest.raises(SearchFailed):
        client.call("stats")
    client.close()


def test_reading_leaves_the_project_as_it_was():
    project = imported()
    before = copy.deepcopy((project.cues, project.generation_metadata, project.studio_state))
    list(studio_rows.rows(project))
    studio_rows.sound_events(project)
    assert (project.cues, project.generation_metadata, project.studio_state) == before
