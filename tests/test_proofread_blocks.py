"""The proofread page as one sentence one block (2026-12-22): cutting, joining, deleting, inserting and taking it
back, the remarks about whole sentences, the merge tool, the keys, and passages shown as pictures."""
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from tests.test_bilingual_text_targets import APP
from twobyteasr.glossary import proofread_blocks
from twobyteasr.glossary import proofread_moves as moves
from twobyteasr.glossary import proofread_structure as structure
from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _issue, _StandalonePage
from twobyteasr.glossary.proofread_retention import review_state
from twobyteasr.projects.studio_project import (StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, load_project,
                                                save_project)

CUES = [("a", 0, 1500, "我刚才是不是", "S1"), ("b", 1550, 3000, "按错了古龙", "S1"), ("c", 3100, 5000, "你先别急", "S2"),
        ("d", 5100, 9000, "那我们现在去打本，打完再说，反正不急", "S1"), ("e", 9100, 10000, "请不吝点赞订阅", "S1"),
        ("f", 21000, 23000, "好我们继续", "S1")]


@pytest.fixture
def opened(tmp_path):
    project = SubtitleProject(media=StudioMedia(path="", duration_ms=30000),
                              cues=[StudioCue(cue_id, start, end, text, original_text=text, speaker_id=speaker)
                                    for cue_id, start, end, text, speaker in CUES],
                              speakers=[StudioSpeaker("S1", "主播"), StudioSpeaker("S2", "朋友")])
    page = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
    page._project, page._project_path = project, str(tmp_path / "work.2byteproj")
    page._standalone = _StandalonePage(project)
    page._bind_stack(page._standalone.session.undo_stack)
    page.resize(1400, 850)
    page._build_rows(project, start_checks=False)
    page._apply_filter()
    page.show()
    APP.processEvents()
    yield page, project
    for name in ("_save_timer", "_rematch_timer", "_local_timer"):
        if hasattr(page, name):
            getattr(page, name).stop()
    page.shutdown()
    page.close()
    page.deleteLater()
    APP.processEvents()


def texts(project):
    return [cue.text for cue in sorted(project.cues, key=lambda cue: cue.start_ms)]


def listed(page):
    return [page._rows[index]["base"] for index in page.list.visible]


ALL = [cue[3] for cue in CUES]


# ---- the edits ------------------------------------------------------------------------
def test_cut_keeps_time_speaker_and_open_remarks_and_is_one_undo_step(opened):
    page, project = opened
    page._by_id["b"]["issues"] = [_issue("term", (3, 5), "古龙", "骨龙", checked=False)]
    page._apply_filter()
    right = structure.cut(page, "b", 3)
    left_cue, right_cue = (next(cue for cue in project.cues if cue.id == key) for key in ("b", right))
    assert (left_cue.text, right_cue.text) == ("按错了", "古龙") and right_cue.speaker_id == "S1"
    assert left_cue.start_ms == 1550 and right_cue.end_ms == 3000 and left_cue.end_ms == right_cue.start_ms
    assert listed(page) == ["我刚才是不是", "按错了", "古龙", *ALL[2:]]
    [issue] = page._by_id[right]["issues"]
    assert issue["span"] == (0, 2) and not page._by_id["b"]["issues"]
    assert page._live_stack().count() == 1
    page._toggle_issue(right, 0)
    assert texts(project)[1:3] == ["按错了", "骨龙"]
    page._undo()
    page._undo()
    assert texts(project) == ALL and listed(page) == ALL
    assert all(row["origin"] == row["base"] for row in page._rows)
    [issue] = page._by_id["b"]["issues"]
    assert issue["span"] == (3, 5) and not issue["checked"]
    page._redo()
    assert texts(project)[1:3] == ["按错了", "古龙"]


def test_join_moves_the_remarks_and_delete_and_insert_can_be_taken_back(opened):
    page, project = opened
    page._by_id["b"]["issues"] = [_issue("term", (3, 5), "古龙", "骨龙", checked=False)]
    page._apply_filter()
    assert page._join(["a", "b"]) == "a"
    assert texts(project) == ["我刚才是不是按错了古龙", *ALL[2:]] and page.list.current == "a"
    [issue] = page._by_id["a"]["issues"]
    assert issue["span"] == (9, 11) and page._by_id["a"]["origin"] == page._by_id["a"]["base"]
    page._undo()
    assert texts(project) == ALL and page._by_id["b"]["issues"][0]["span"] == (3, 5)
    page.list.current = "c"
    page._delete_captions()
    assert texts(project) == [*ALL[:2], *ALL[3:]] and page.list.current == "d"
    page._undo()
    assert texts(project) == ALL and listed(page) == ALL
    # The draft does not enter the project until there are words to write.
    page._insert_after("e")
    assert texts(project) == ALL and page.list.editing()
    page.list.cancel_edit()
    assert texts(project) == ALL
    page._insert_after("e")
    page.list.editor.setText("补一句")
    QTest.keyClick(page.list.editor, Qt.Key.Key_Return)
    assert texts(project) == [*ALL[:5], "补一句", ALL[5]] == listed(page)
    page._undo()
    assert texts(project) == ALL
    page._redo()
    assert texts(project) == [*ALL[:5], "补一句", ALL[5]] == listed(page)


def test_cancelled_insertion_keeps_redo_and_does_not_save(opened, monkeypatch):
    page, project = opened
    page._delete_keys(["c"])
    page._undo()
    stack = page._live_stack()
    assert (stack.index(), stack.count(), stack.canRedo()) == (0, 1, True)
    saves = []
    monkeypatch.setattr(page, "_persist_soon", lambda *args: saves.append(args))
    for draft, key in (("不要了", Qt.Key.Key_Escape), ("  ", Qt.Key.Key_Return)):
        page._insert_after("e")
        page.list.editor.setText(draft)
        page.list.repaint()
        assert page.list.editing() and texts(project) == ALL
        assert page.list.editor.geometry() == page.list.under_rect().toRect()
        assert not any(action == "move_yes" and cue == "e" for _, action, cue, _ in page.list._hit_boxes)
        assert (stack.index(), stack.count(), stack.canRedo()) == (0, 1, True)
        QTest.keyClick(page.list.editor, key)
        APP.processEvents()
        assert not page.list.editing() and texts(project) == ALL and not saves
        page.list.repaint()
        assert any(action == "move_yes" and cue == "e" for _, action, cue, _ in page.list._hit_boxes)
        assert (stack.index(), stack.count(), stack.canRedo()) == (0, 1, True)
    page._redo()
    assert texts(project) == [*ALL[:2], *ALL[3:]]
    page._insert_after("e")
    page.list.editor.setText("  补一句  ")
    from tests.test_memory_ui_readability import capture
    capture(page, "proofread-insertion")
    QTest.keyClick(page.list.editor, Qt.Key.Key_Return)
    assert (stack.index(), stack.count()) == (2, 2)
    assert texts(project) == [*ALL[:2], *ALL[3:5], "补一句", ALL[5]]
    page._undo()
    assert texts(project) == [*ALL[:2], *ALL[3:]]


def test_empty_translation_and_cutting_all_its_words_never_delete_source(opened):
    page, project = opened
    from twobyteasr.subtitle_rules import subtitle_translation
    subtitle_translation.set_manual(project, "b", "A translation", target="zh-Hans")
    page.text_targets.bind(project)
    page._prefer_both()
    page._build_rows(project, start_checks=False)
    page._apply_filter()
    key = next(row["cue_id"] for row in page._rows if row["target"].layer == "translation")
    assert page.list.slot_of(key) == page.list.slot_of("b") >= 0

    def timeline():
        return [(cue.id, cue.start_ms, cue.end_ms, cue.text) for cue in project.cues]

    before = timeline()
    page._edit(key)
    page.list.editor.setText("")
    QTest.keyClick(page.list.editor, Qt.Key.Key_Return)
    assert timeline() == before and page._live_stack().count() == 0
    assert "译文" in page.status_label.text()
    page.list._selection = (key, 0, len("A translation"))
    assert page.list.selection()[3] == "A translation"
    page._cut_out_words()
    assert timeline() == before and page._live_stack().count() == 0
    assert page._by_id[key]["base"] == "A translation" and "译文" in page.status_label.text()


def test_a_sentence_is_written_where_it_stands_on_as_many_lines_as_it_takes(opened):
    page, project = opened
    page._edit("a")
    field, rect = page.list.editor, page.list._text_rect(0)
    one = field.height()
    assert field.text() == ALL[0] and field.geometry().contains(rect.toRect().adjusted(1, 1, -1, -1))
    paste = QMimeData()
    paste.setText("这里再补\n" + "很长很长的一段话" * 12)
    field.setSelection(len(ALL[0]), 0)
    field.insertFromMimeData(paste)
    assert "\n" not in field.text() and field.height() > 1.8 * one and field.geometry().right() <= page.list.width()
    written = field.text()
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert texts(project)[0] == written and not field.isVisible() and page._live_stack().count() == 1
    page._edit("a")
    field.setText("不要了")
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert texts(project)[0] == written and page._live_stack().count() == 1


def test_nothing_happens_to_a_locked_sentence(opened):
    page, project = opened
    project.studio_state["locked_cue_ids"] = ["b"]
    assert not structure.cut(page, "b", 3) and not structure.join(page, ["a", "b"]) and not structure.delete(page, ["b"])
    assert texts(project) == ALL and page._live_stack().count() == 0 and "锁定" in page.status_label.text()


def test_deleting_every_word_deletes_the_sentence_and_saving_keeps_it_all(opened, tmp_path):
    page, project = opened
    page._edit_committed("c", "")
    structure.cut(page, "d", 9)
    assert texts(project) == [*ALL[:2], "那我们现在去打本，", "打完再说，反正不急", *ALL[4:]]
    path = tmp_path / "kept.2byteproj"
    save_project(project, path)
    assert texts(load_project(path)) == texts(project)


# ---- remarks about whole sentences -------------------------------------------------------
def test_local_remarks_only_name_what_cannot_be_right(opened):
    page, project = opened
    assert [(row["cue_id"], move["kind"]) for row in page._rows for move in row.get("moves") or ()] == [("e", "drop")]
    # Repeated as nobody can say it; a tail left alone. Slow repeats and the same words of somebody else stay.
    cues = [("1", 0, 2000, "这个打完了", "S1"), ("2", 2000, 2300, "吧", "S1"), ("3", 2310, 4000, "走这边走这边", "S1"),
            ("4", 4000, 4150, "走这边走这边", "S1"), ("5", 4200, 5000, "快快快快", "S1"), ("6", 5000, 5800, "快快快快", "S1"),
            ("7", 6000, 6900, "对对对对", "S1"), ("8", 6900, 7000, "对对对对", "S2"), ("9", 7100, 7600, "了解", "S1")]
    project.cues[:] = [StudioCue(key, a, b, text, speaker_id=who) for key, a, b, text, who in cues]
    page._build_rows(project, start_checks=False)
    assert [(row["cue_id"], move["kind"], move["next"]) for row in page._rows for move in row.get("moves") or ()] == [
        ("1", "join", "2"), ("4", "drop", "")]
    assert not review_state(project)["rows"]        # looking at a project never writes into it


def test_an_ai_reply_is_read_strictly(opened):
    page, _project = opened
    lines = moves.request_lines(page, [cue[0] for cue in CUES])
    assert [line[0] for line in lines] == [cue[0] for cue in CUES]
    reply = [dict(kind="join", line=1, why="一句话被断开"), dict(kind="join", line=2, why="换人了"),
             dict(kind="cut", line=4, at=["去打本", "打完再说"], why="三句"), dict(kind="cut", line=6, at=["没有的字"], why="x"),
             dict(kind="join", line=5, why="停了三秒"), dict(kind="drop", line=99, why="x"), dict(kind="drop", line=3),
             dict(kind="who", line=3, why="x"), "junk", dict(kind="cut", line=1, at=["我刚才"], why="一行只算一次")]
    found = moves.read_reply(reply, lines, range(len(lines)))
    assert [(key, move["kind"], move["next"], move["at"]) for key, move in found] == [
        ("a", "join", "b", ()), ("d", "cut", "", (9, 14))]
    assert moves.read_reply("nonsense", lines, range(6)) == []


def _with_ai(page):
    lines = moves.request_lines(page, [cue[0] for cue in CUES])
    found = {}
    for key, move in moves.read_reply([dict(kind="join", line=1, why="一句话被断开"),
                                       dict(kind="cut", line=4, at=["去打本", "打完再说"], why="三句")], lines, range(6)):
        found.setdefault(key, []).append(move)
    return moves.show(page, found, {line[0]: line[4] for line in lines}, [line[0] for line in lines])


def test_drop_cannot_delete_a_newly_committed_sentence(opened):
    page, project = opened
    [drop] = page._by_id["e"]["moves"]
    assert drop["kind"] == "drop"
    page._edit("e")
    page.list.editor.setText("这是刚刚改好的字幕")
    moves.answer(page, "e", drop["id"], True)
    assert texts(project) == [*ALL[:4], "这是刚刚改好的字幕", ALL[5]]
    assert page._live_stack().count() == 1
    page._undo()
    assert texts(project) == ALL


def test_invalid_cut_never_opens_a_macro_or_replaces_redo(opened):
    page, project = opened
    page._delete_keys(["c"])
    page._undo()
    stack = page._live_stack()
    assert not moves._cut_all(page, "d", (0, len(ALL[3])))
    project.studio_state["locked_cue_ids"] = ["d"]
    assert not moves._cut_all(page, "d", (3, 5))
    assert texts(project) == ALL
    assert (stack.index(), stack.count(), stack.canRedo()) == (0, 1, True)
    page._redo()
    assert texts(project) == [*ALL[:2], *ALL[3:]]


def test_remarks_are_answered_taken_back_and_kept_with_the_project(opened):
    page, project = opened
    assert _with_ai(page) == 2
    assert {key for key, row in review_state(project)["rows"].items() if row.get("moves")} == {"a", "d"}
    page._set_all(True)
    assert texts(project) == ALL            # 全部改好 never cuts, joins or deletes
    [cut] = page._by_id["d"]["moves"]
    moves.answer(page, "d", cut["id"], True)
    assert texts(project)[3:6] == ["那我们现在去打本，", "打完再说，", "反正不急"] and page._live_stack().count() == 1
    page._undo()
    assert texts(project) == ALL and [move["reviewed"] for move in page._by_id["d"]["moves"]] == [False]
    # ✕: it is not said again, not by a second run either; Ctrl+Z brings it back.
    [join] = page._by_id["a"]["moves"]
    moves.answer(page, "a", join["id"], False)
    assert page._by_id["a"]["moves"][0]["reviewed"] and _with_ai(page) == 1
    page._build_rows(project, start_checks=False)
    page._apply_filter()
    assert page._by_id["a"]["moves"][0]["reviewed"]
    page._undo()
    assert not page._by_id["a"]["moves"][0]["reviewed"]
    moves.answer(page, "a", join["id"], True)
    assert texts(project)[0] == "我刚才是不是按错了古龙" and not page._by_id["a"].get("moves")


def test_remarks_follow_the_words_or_go(opened):
    page, _project = opened
    _with_ai(page)
    page._edit_committed("d", "那好，我们现在去打本，打完再说，反正不急")
    [cut] = page._by_id["d"]["moves"]
    assert cut["at"] == (11, 16)
    page._delete_keys(["b"])
    assert not page._by_id["a"].get("moves")        # there is nothing left to join it with
    page._edit_committed("e", "点赞的事以后再说")
    assert not page._by_id["e"].get("moves")


def test_a_failed_or_missing_answer_leaves_the_corrections_alone(monkeypatch):
    from twobyteasr.providers import ai_providers, subtitle_request_policy
    policy = dict(max_output_tokens=100, enable_thinking=False, thinking_protocol=None)
    monkeypatch.setattr(subtitle_request_policy, "provider_policy", lambda provider: policy)
    token = SimpleNamespace(raise_if_cancelled=lambda: None)
    lines = [(str(number), "S1", number * 1000, number * 1000 + 900, f"第{number}句话说到一半") for number in range(200)]
    asked = []

    def complete(messages, **options):
        asked.append(messages[1]["content"].splitlines())
        if len(asked) == 1:
            raise RuntimeError("断线")
        return '{"moves": [{"kind": "drop", "line": 161, "why": "套话"}, {"kind": "drop", "line": 150, "why": "上一批的"}]}'

    monkeypatch.setattr(ai_providers, "provider_for_stage", lambda settings, stage: SimpleNamespace(complete=complete))
    found, failures = moves.ask(lines, {}, token)
    assert list(found) == ["160"] and failures == ["断线"] and len(asked) == 2
    assert asked[0][0].startswith("1|说话人1|0.0|") and len(asked[1]) == 40 + moves.AROUND


# ---- the mouse and the keys --------------------------------------------------------------
def middle(page, cue_id):
    return page.list.rect_of(cue_id).center().toPoint()


def test_the_merge_tool_slides_left_and_right_and_stops_at_nothing_but_the_ends(opened):
    page, project = opened
    QTest.keyClick(page.list, Qt.Key.Key_B)
    assert page.list.tool == "b"
    QTest.mousePress(page.list, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle(page, "b"))
    QTest.mouseMove(page.list, middle(page, "a"))
    assert [page._rows[page.list._primary(slot)]["cue_id"] for slot in page.list.fused_slots()] == ["a", "b"]
    QTest.mouseMove(page.list, middle(page, "c"))
    assert [page._rows[page.list._primary(slot)]["cue_id"] for slot in page.list.fused_slots()] == ["b", "c"]
    QTest.mouseMove(page.list, middle(page, "a"))
    QTest.mouseRelease(page.list, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, middle(page, "a"))
    assert texts(project) == ["我刚才是不是按错了古龙", *ALL[2:]]
    QTest.keyClick(page.list, Qt.Key.Key_Escape)
    assert page.list.tool == "v"
    page.toast.undo_requested.emit()
    assert texts(project) == ALL


def test_c_cuts_where_it_is_clicked(opened):
    page, project = opened
    page.list.current = "d"
    page.list.repaint()
    QTest.keyClick(page.list, Qt.Key.Key_C)
    line = page.list._chars["d"][0]
    a, _b, index = next(box for box in line[3] if box[2] == 9)
    spot = QPointF(a + 1, (line[0] + line[1]) / 2).toPoint()
    QTest.mouseClick(page.list, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, spot)
    assert texts(project)[3:5] == ["那我们现在去打本，", "打完再说，反正不急"]


def test_the_keys_answer_remarks_join_neighbours_and_delete(opened):
    page, project = opened
    _with_ai(page)
    page.list.current = "a"
    page._speed_adopt_and_advance(-1)
    assert texts(project)[0] == "我刚才是不是按错了古龙" and page.list.current == "d"
    page._speed_dismiss_and_advance()
    assert page._by_id["d"]["moves"][0]["reviewed"] and page.list.current == "e"
    page.list.current = "c"
    QTest.keyClick(page.list, Qt.Key.Key_W, Qt.KeyboardModifier.ShiftModifier)
    assert texts(project)[1] == "你先别急" + ALL[3]
    QTest.keyClick(page.list, Qt.Key.Key_Delete)
    assert texts(project) == ["我刚才是不是按错了古龙", *ALL[4:]]


def test_esc_closes_what_is_open_wherever_the_keyboard_is(opened):
    page, _project = opened
    page.show_library(True, remember=False)
    page.show_find(True, "古龙")
    page.setFocus()
    QTest.keyClick(page, Qt.Key.Key_Escape)
    assert not page.replace_bar.isVisible() and page.left_panel.isVisible() and page.search.text() == ""
    QTest.keyClick(page, Qt.Key.Key_Escape)
    assert not page.left_panel.isVisible()


def test_a_passage_shown_as_a_picture_is_the_passage_itself(opened):
    page, _project = opened
    page.list.current = "f"         # its own passage; the others are pictures
    page.list.repaint()
    assert page.list._pictures

    def seen():
        image = page.list.grab().toImage()
        boxes = sorted((action, key, str(ref), *(round(value, 2) for value in box.getRect()))
                       for box, action, key, ref in page.list._hit_boxes)
        return image, boxes, {key: [line[3] for line in lines] for key, lines in page.list._chars.items()}
    pictured = seen()
    page.list._touched = lambda index: True
    painted = seen()
    assert pictured[1:] == painted[1:]
    assert pictured[0] == painted[0]


@pytest.mark.parametrize("every", [5000, 30000])
def test_pauses_do_not_leave_a_sentence_alone_on_its_line(opened, every):
    """A film with many pauses showed one sentence a line and an empty page beside it (2026-12-22)."""
    page, project = opened
    project.cues[:] = [StudioCue(f"n{number}", number * every, number * every + 1200, "跑了跑了", speaker_id="S1")
                       for number in range(40)]
    page._rebuild_rows(project)
    # Windows can adjust an initial top-level size when the monitors use
    # different scales. Exercise the specified logical width after exposure.
    page.resize(1400, 850)
    APP.processEvents()
    page.list.repaint()
    first = page.list._place(0)
    assert all(b - a >= 6 for a, b in page.list.spans[:-1]) and first.blocks[4].line == 0
    gap = first.blocks[1].x - first.blocks[0].x - first.blocks[0].w
    if every == 5000:
        assert not page.list._thin and gap > page.list._z(10)       # the pause is a wider gap
    else:       # after a long silence each one says when it is
        assert page.list._thin and page.list._tag_of(3).startswith("01:30")


def test_a_long_sentence_written_anew_stays_inside_its_block(opened):
    page, project = opened
    long = "这是一句很长很长的话，" * 9 + "the_end_of_it"
    page.list.walk_to("a")
    page._edit_committed("a", long)
    page._apply_filter()
    page.list.repaint()
    row, column = page._by_id["a"], page.list._column_width()
    for full in (True, False):
        layout = page.list._words(row, 0, full, column - page.list._z(30))
        assert layout["width"] <= column and len(layout["lines"]) >= 3
        assert "".join(unit["top"] for line in layout["lines"] for unit in line) == long
        assert [unit["start"] for line in layout["lines"] for unit in line][0] == 0
        assert all(long[unit["start"]:unit["end"]] == unit["top"] for line in layout["lines"] for unit in line)
    short = proofread_blocks._folded([dict(top="短", below="原来是很长很长的一句话" * 4, mark={"style": "applied"}, start=0, end=1)],
                                     300, page.list._fonts[0].advances)
    assert len(short) == 1 and short[0]["below"].endswith("…")


def test_nothing_is_written_between_the_lines_of_sentences(opened):
    """「新增」 stood on the translation, or in the gap under a changed sentence, away from the one being read."""
    page, _project = opened
    page._edit_committed("a", page._by_id["a"]["base"] + "呀")
    page._apply_filter()
    page.list.current = "f"         # its passage is another one
    page.toast.hide()
    picture = page.list.grab().toImage()
    rect, ratio = page.list.rect_of("a"), picture.devicePixelRatio()
    below = round((rect.bottom() + 3) * ratio)
    colours = {picture.pixel(round(x * ratio), below) for x in range(round(rect.left()) + 4, round(rect.right()) - 4)}
    assert len(colours) == 1


def test_the_picture_of_a_stopped_sentence_goes_when_something_else_begins(opened):
    page, _project = opened
    picture = page.picture
    picture.token, picture.cue_id, picture.frames, picture.times = object(), "b", [page.grab().toImage()], [0]
    picture.follow_player("playing", "b", None)
    picture.follow()
    page.list.current = "d"
    assert picture.isVisible()          # still being heard
    picture.follow_player("paused", "b", None)
    assert picture.isVisible()
    page._edit("a")
    assert not picture.isVisible()
    page.list.cancel_edit()
    picture.follow()
    assert not picture.isVisible()
    picture.follow_player("playing", "b", None)
    picture.follow()
    assert picture.isVisible()
    picture.stop()


def test_the_page_follows_a_narrow_window(opened):
    page, _project = opened
    page.resize(900, 640)
    APP.processEvents()
    assert page.width() == 900 and page.minimumSizeHint().width() <= 640
    assert page.rect().contains(page.select_all.geometry().translated(page.select_all.parentWidget().mapTo(page, QPoint())))
    assert QApplication.topLevelAt(QPoint(-1, -1)) is None
