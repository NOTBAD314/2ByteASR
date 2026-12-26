"""請兔白助理改字幕，要和自己動手改一樣：畫面馬上更新、每次修改各是一步、能復原。用真的工作室頁面。"""
import pytest

from tests.test_bunny_round4 import app, no_saved_chats, private_notice, studio  # noqa: F401 - 同一個工作室頁面
from twobyteasr.app import bunny_subtitle_tools as tools
from twobyteasr.projects.studio_revisions import thaw_json

STALE = pytest.mark.xfail(strict=True, raises=AssertionError, reason="已知缺陷：助理改譯文後，畫面用的快照仍是舊譯文，要等下一次別的修改才更新")
MERGED = pytest.mark.xfail(strict=True, raises=tools.ToolError, reason="已知缺陷：助理連續兩次改同一句譯文時，第二次併進第一次，回報「没改成」但其實已改")


@pytest.fixture
def say(studio, app):
    page, window = studio

    def put(who, layer, text, number=0):
        if who == "assistant":
            tools._edit_cue(window, dict(number=number + 1, layer=layer, text=text))
        elif layer == "translation":
            page.cue_controller.set_translation(page.project.cues[number].id, text)
        else:
            page.cue_controller.set_text(page.project.cues[number].id, text)
        app.processEvents()
    return page, put


def picture(page, layer):
    """預覽拿來畫字的內容。"""
    render = page._revision_store.materialize_render()
    if layer == "translation":
        return (thaw_json(render.generation_metadata).get("translations") or {}).get("c0", "")
    return next(cue.text for cue in (render.timeline_cues or render.cues) if cue.id == "c0")


def saved(page, layer):
    return (page.project.generation_metadata.get("translations") or {}).get("c0", "") if layer == "translation" else page.project.cues[0].text


@pytest.mark.parametrize("who, layer", [("person", "original"), ("person", "translation"), ("assistant", "original"), pytest.param("assistant", "translation", marks=STALE)])
def test_the_picture_follows_the_edit(say, who, layer):
    page, put = say
    put(who, layer, "第0句元神啟動")
    assert saved(page, layer) == picture(page, layer) == "第0句元神啟動"
    page.undo_stack.undo()
    assert picture(page, layer) == saved(page, layer) == ("第0句元神" if layer == "original" else "")


@pytest.mark.parametrize("layer", ["original", pytest.param("translation", marks=MERGED)])
def test_two_edits_by_the_assistant_are_two_steps(say, layer):
    page, put = say
    put("assistant", layer, "第0句元神啟動")
    put("assistant", layer, "第0句元神啟動了")
    assert saved(page, layer) == "第0句元神啟動了"
    page.undo_stack.undo()
    assert saved(page, layer) == "第0句元神啟動"
