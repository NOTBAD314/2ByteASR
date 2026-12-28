"""「重翻此句」：只動那一句。等待期間改了原文、換了工程或關掉視窗，舊的回覆都不能蓋上來；失敗後可以再試。"""
import copy
import threading
import time
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QUndoStack

from tests.test_bilingual_cuelist import APP, _bilingual_project, _MockProvider
from twobyteasr.studio.translation_actions import capture_intent, intent_current, retranslate_cue
from twobyteasr.subtitle_rules import subtitle_translation as st
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand

NEW = "派蒙，那边有个传说中的宝箱！"


class Status:
    def __init__(self):
        self.said = []

    def setText(self, text):
        self.said.append(text)


class Table:
    """字幕表：記下哪一句正在轉圈、哪一列重畫過。"""

    def __init__(self):
        self.spinning, self.drawn = {}, []

    def set_retranslating(self, key, active):
        self.spinning[key] = active

    def refresh_cue(self, key, _columns):
        self.drawn.append(key)


class Slow(_MockProvider):
    """按下 go 之後才回答。"""

    def __init__(self, answers, error=None):
        super().__init__(answers)
        self.asked, self.go, self.error = threading.Event(), threading.Event(), error

    def structured_complete(self, *args, **options):
        self.asked.set()
        assert self.go.wait(20)
        if self.error:
            raise self.error
        return super().structured_complete(*args, **options)


@pytest.fixture
def page():
    project = _bilingual_project(with_records=True)
    return SimpleNamespace(project=project, undo_stack=QUndoStack(), save_state=Status(), cue_model=Table(), session=SimpleNamespace(generation=1))


def translations(project):
    return dict(project.generation_metadata["translations"])


def finished(page, key="c1"):
    end = time.monotonic() + 20
    while time.monotonic() < end and key in page._retranslating_cue_ids:
        APP.processEvents()
        time.sleep(0.005)
    APP.processEvents()
    assert page.cue_model.spinning[key] is False and page._single_retranslate_relays == []


def start(page, provider, key="c1"):
    assert retranslate_cue(page, key, provider=provider) is True
    assert provider.asked.wait(20) and page.cue_model.spinning[key] is True
    return provider


def test_only_that_line_changes_even_if_it_was_written_by_hand(page):
    st.set_manual(page.project, "c1", "我自己写的译文")
    before, metadata = translations(page.project), copy.deepcopy(page.project.generation_metadata)
    provider = start(page, Slow({"c1": NEW, "c2": "不该出现"}))
    assert translations(page.project) == before                                                       # 回來之前什麼都不變
    provider.go.set()
    finished(page)
    assert translations(page.project) == {**before, "c1": NEW} and provider.requested_ids == [["c1"]]
    assert page.undo_stack.count() == 1 and "c1" in page.cue_model.drawn
    page.undo_stack.undo()
    assert page.project.generation_metadata == metadata
    page.undo_stack.redo()
    assert translations(page.project)["c1"] == NEW


def test_pressing_twice_asks_once(page):
    provider = start(page, Slow({"c1": NEW}))
    assert retranslate_cue(page, "c1", provider=provider) is False
    other = start(page, Slow({"c2": "第二句的新译文"}), "c2")                                          # 別的句子可以同時進行
    provider.go.set()
    other.go.set()
    finished(page)
    finished(page, "c2")
    assert provider.requested_ids == [["c1"]] and page.undo_stack.count() == 2
    assert (translations(page.project)["c1"], translations(page.project)["c2"]) == (NEW, "第二句的新译文")


def test_an_answer_for_the_old_words_is_thrown_away(page):
    before = translations(page.project)
    provider = start(page, Slow({"c1": NEW}))
    page.undo_stack.push(SetCueFieldsCommand(page.project, "c1", {"text": "페이몬, 여기는 완전히 다른 문장이야."}, "編輯字幕"))
    provider.go.set()
    finished(page)
    assert translations(page.project)["c1"] == before["c1"] and page.undo_stack.count() == 1
    assert st.cue_status(page.project, "c1") == st.NEEDS_UPDATE and "未覆盖" in page.save_state.said[-1]


@pytest.mark.parametrize("leave", ["other-project", "opened-again", "closing"])
def test_an_answer_that_comes_after_leaving_changes_nothing(page, leave):
    first, before = page.project, copy.deepcopy(page.project.generation_metadata)
    provider = start(page, Slow({"c1": NEW}))
    if leave == "other-project":
        page.project = _bilingual_project(with_records=True)
    elif leave == "opened-again":
        page.session = SimpleNamespace(generation=2)
    else:
        page._close_requested = True
    second = copy.deepcopy(page.project.generation_metadata)
    provider.go.set()
    finished(page)
    assert first.generation_metadata == before and page.project.generation_metadata == second and page.undo_stack.count() == 0


def test_a_failure_changes_nothing_says_so_and_can_be_tried_again(page):
    before = copy.deepcopy(page.project.generation_metadata)
    provider = start(page, Slow({}, RuntimeError("服務忙線 sk-" + "abcdefghijklmnopqrstuvwxyz123456")))
    provider.go.set()
    finished(page)
    assert page.project.generation_metadata == before and page.undo_stack.count() == 0
    assert "正在" not in page.save_state.said[-1] and "sk-abcdefghijkl" not in page.save_state.said[-1]
    assert retranslate_cue(page, "c1", provider=_MockProvider({"c1": NEW}), sync=True) is True
    assert translations(page.project)["c1"] == NEW


@pytest.mark.parametrize("key", ["", "  ", "不存在"])
def test_a_line_that_is_not_there_is_not_asked_about(page, key):
    provider = _MockProvider({})
    assert not retranslate_cue(page, key, provider=provider, sync=True)
    assert provider.requested_ids == [] and page.undo_stack.count() == 0


def test_an_empty_line_or_the_same_language_is_not_sent(page):
    provider = _MockProvider({"c1": NEW})
    page.project.cues[0].text = "   "
    assert retranslate_cue(page, "c1", provider=provider, sync=True) is False
    page.project.cues[0].text = "페이몬"
    page.project.generation_metadata["language"] = {"code": st.container_target(page.project)}
    assert retranslate_cue(page, "c1", provider=provider, sync=True) is False
    assert provider.requested_ids == [] and page.undo_stack.count() == 0 and len(page.save_state.said) == 2


def test_a_prepared_request_knows_when_the_words_have_changed(page):
    target = "zh-Hans"
    everything, one = capture_intent(page, None, target), capture_intent(page, ["c2"], target)
    assert intent_current(page, everything, target) and intent_current(page, one, target) and not intent_current(page, one, "ja")
    page.undo_stack.push(SetCueFieldsCommand(page.project, "c1", {"text": "페이몬, 다른 문장."}, "編輯字幕"))
    assert not intent_current(page, everything, target) and intent_current(page, one, target)
    page.undo_stack.push(SetCueFieldsCommand(page.project, "c2", {"text": "또 다른 문장."}, "編輯字幕"))
    assert not intent_current(page, one, target)
    again = capture_intent(page, ["c3"], target)
    page.project = _bilingual_project(with_records=True)
    assert not intent_current(page, again, target)
