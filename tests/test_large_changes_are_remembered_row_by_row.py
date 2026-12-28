"""整份字幕一次換掉的操作（自動斷句、分組、匯入）：復原紀錄只存有變的句子，但復原、重做、中途失敗後，每一句都要和完整備份的結果一模一樣，也不把別的操作後來改的內容帶進歷史。"""
import copy
import random

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.cue_delta import CueListDelta, owned_cue_rollback, owned_timing_rollback, tracking_handoffs


def lines(count=8):
    return [StudioCue(f"c{index}", index * 1000, index * 1000 + 900, f"第{index}句") for index in range(count)]


def values(cues):
    return [copy.deepcopy(vars(cue)) for cue in cues]


def changed_list(cues, seed):
    """像真的操作一樣：沒動的句子沿用同一個物件，動到的是新的。"""
    pick, result = random.Random(seed), []
    for cue in cues:
        what = pick.choice(["keep", "keep", "equal", "text", "drop", "split"])
        if what == "drop":
            continue
        row = cue if what == "keep" else copy.deepcopy(cue)
        if what == "text":
            row.text += "改"
        result.append(row)
        if what == "split":
            row.end_ms = row.start_ms + 400
            result.append(StudioCue(f"{cue.id}-b", cue.start_ms + 400, cue.end_ms, "後半"))
    if pick.random() < .5:
        pick.shuffle(result)
    return result


@pytest.mark.parametrize("seed", range(12))
def test_going_back_and_forth_gives_exactly_the_full_lists(seed):
    live = lines()
    after = changed_list(live, seed)
    want_before, want_after = values(live), values(after)
    delta = CueListDelta(live, after)
    assert delta.changed is (want_before != want_after)
    for _ in range(3):
        live = delta.materialize(delta.after, live)
        assert values(live) == want_after and delta.affected(delta.after, live) == set()
        moved = {row["id"] for row in want_before if row not in want_after} | {row["id"] for row in want_after if row not in want_before}
        assert delta.affected(delta.before, live) == moved
        live = delta.materialize(delta.before, live)
        assert values(live) == want_before
    assert [cue.id for cue in delta.private_rows(delta.after)] == [row["id"] for row in want_after if row["id"] in delta.private] and delta.owns(delta.after) and not delta.owns(live)


def test_only_what_changed_is_copied():
    live = lines(50)
    after = [copy.deepcopy(cue) for cue in live]
    after[7].text = "改了"
    delta = CueListDelta(live, after)
    assert delta.private == {"c7"} and [cue.id for cue in delta.private_rows(delta.before)] == ["c7"] and delta.private_rows(delta.before)[0].text == "第7句" and delta.private_rows(delta.after)[0].text == "改了"
    assert not CueListDelta(live, [copy.deepcopy(cue) for cue in live]).changed and CueListDelta(live, live[::-1]).changed


def test_history_is_not_changed_by_what_happens_later():
    live = lines(4)
    after = [live[0], copy.deepcopy(live[1]), live[3]]
    after[1].text = "改了"
    delta = CueListDelta(live, after)
    now = delta.materialize(delta.after, live)
    now[0].text, now[1].text = "別的操作改了第零句", "別的操作改了第一句"                                         # 之後直接改在工程的句子上
    back = delta.materialize(delta.before, now)
    assert [cue.text for cue in back] == ["別的操作改了第零句", "第1句", "第2句", "第3句"]                          # 自己的那幾句回到從前；別人的不動
    back[1].text = "又改了"
    assert [cue.text for cue in delta.materialize(delta.after, back)] == ["別的操作改了第零句", "改了", "第3句"]


def test_two_lines_with_the_same_name_are_kept_as_they_were():
    live = lines(3)
    twice = [*live, StudioCue("c1", 9000, 9900, "同名")]
    delta = CueListDelta(live, twice)
    assert delta.full and delta.changed and values(delta.materialize(delta.after, live)) == values(twice) and values(delta.materialize(delta.before, twice)) == values(live)
    assert [cue.id for cue in delta.private_rows(delta.after)] == ["c0", "c1", "c2", "c1"] and delta.affected(delta.after, live) == {"c1"}
    delta.adopt(live[0])
    assert values(delta.materialize(delta.before, twice)) == values(live)


def test_a_neighbour_shortened_along_the_way_comes_back_too():
    live = lines(4)
    after = [copy.deepcopy(cue) if cue.id == "c1" else cue for cue in live]
    after[1].text = "改了"
    delta = CueListDelta(live, after)
    project = SubtitleProject(media=StudioMedia("", duration_ms=9000), cues=live)
    with tracking_handoffs(project, delta) as touched:
        vars(project)["_journal_handoff_capture"](0, live[0], None)
        live[0].end_ms = 700                                                                                   # 讓位時被縮短
        vars(project)["_journal_handoff_capture"](1, live[1], None)                                            # 本來就有存的不必再存
    assert "_journal_handoff_capture" not in vars(project) and [(cue.id, end) for cue, end, _transform in touched] == [("c0", 900), ("c1", 1900)]
    back = delta.materialize(delta.before, live)
    assert back[0].end_ms == 900 and back[2] is live[2] and delta.private == {"c0", "c1"} and values(delta.materialize(delta.after, live))[1]["text"] == "改了"


def test_one_watch_inside_another_tells_both():
    project = SubtitleProject(media=StudioMedia("", duration_ms=9000), cues=lines(2))
    with tracking_handoffs(project, None) as outer:
        with tracking_handoffs(project, None) as inner:
            vars(project)["_journal_handoff_capture"](0, project.cues[0], None)
        vars(project)["_journal_handoff_capture"](1, project.cues[1], None)
    assert [row[0].id for row in inner] == ["c0"] and [row[0].id for row in outer] == ["c0", "c1"]


@pytest.mark.parametrize("which", ["timing", "list"])
def test_a_failure_half_way_puts_everything_back(which):
    project = SubtitleProject(media=StudioMedia("", duration_ms=9000), cues=lines(5))
    project.validate()
    before, held = values(project.cues), project.cues
    with pytest.raises(OSError):
        with (owned_timing_rollback(project, {"c1", "c2"}) if which == "timing" else owned_cue_rollback(project, None)):
            if which == "list":
                project.cues = lines(2)
            else:
                for cue in project.cues[1:3]:
                    cue.start_ms += 300
                    cue.end_ms += 300
            for end in (800, 700):                                                                              # 同一句被縮短兩次
                vars(project)["_journal_handoff_capture"](0, held[0], None)
                held[0].end_ms = end
            raise OSError("寫到一半")
    assert project.cues is held and values(project.cues) == before and "_journal_handoff_capture" not in vars(project)
    with owned_timing_rollback(project, {"c1"}):
        project.cues[1].end_ms = 1950
    assert project.cues[1].end_ms == 1950
