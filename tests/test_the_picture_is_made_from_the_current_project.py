"""預覽、匯出、存檔用的快照是一步一步更新的；每一步之後都必須和「從頭重新讀一次工程」完全一樣，否則畫面或檔案會停在舊的內容。"""
import os
import random

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from tests.test_every_timing_change_is_on_record import change
from tests.test_long_projects_edit_like_short_ones import project as film
from twobyteasr.projects.studio_revisions import StudioRevisionStore, thaw_json
from twobyteasr.projects.studio_runtime_state import state_for
from twobyteasr.studio.studio_bilingual import ManualTranslationCommand
from twobyteasr.timeline.studio_clip_edit import ripple_ranges_command
from twobyteasr.timeline.studio_commands import SetCueFieldsCommand


@pytest.fixture(autouse=True)
def app():
    return QApplication.instance() or QApplication([])


def plain(value):
    """只比內容：同一份清單在記憶體裡可能是 list 或 tuple。"""
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    return [plain(item) for item in value] if isinstance(value, (list, tuple)) else value


def shown(render):
    rows = lambda items: None if items is None else [item.to_dict() for item in items]
    return dict(cues=rows(render.cues), timeline=rows(render.timeline_cues), styles=rows(render.styles), speakers=rows(render.speakers), size=(render.play_res_x, render.play_res_y),
                rate=render.frame_rate, words=thaw_json(render.word_animations), glossary=tuple(render.glossary_ids),
                **{name: thaw_json(getattr(render, name)) for name in ("effects", "style_recipes", "generation_metadata", "studio_state")})


def edit(project, pick):
    cues = list(project.cues)[:20]
    cue = pick.choice(cues)
    kind = pick.choice(["caption"] * 4 + ["translate", "speaker", "ripple", "look"])
    if kind == "translate":
        return ManualTranslationCommand(project, cue, pick.choice(["譯文", "another line", ""]))
    if kind == "speaker":
        return SetCueFieldsCommand(project, cue.id, dict(speaker_id=pick.choice(["S01", "S02"])), "說話人")
    if kind == "ripple":
        return ripple_ranges_command(project, [(cue.start_ms, cue.start_ms + pick.choice([200, 900]))])
    if kind == "look":
        return SetCueFieldsCommand(project, cue.id, dict(appearance_override=dict(primary_color=pick.choice(["#ff0000", "#00ff00"]))), "顏色")
    return change(project, pick)


@pytest.mark.parametrize("count", [40, 80])
@pytest.mark.parametrize("seed", range(6))
def test_each_step_shows_exactly_the_current_project(tmp_path, seed, count):
    project = film(tmp_path, seed, count)
    pick, stack, runtime = random.Random(seed), QUndoStack(), state_for(project)
    store = StudioRevisionStore(project, revision=runtime.revision)
    runtime.subscribe(store.consume)
    for step in range(25):
        kind = pick.random()
        if kind < .25 and stack.canUndo():
            stack.undo()
        elif kind < .4 and stack.canRedo():
            stack.redo()
        else:
            stack.push(edit(project, pick))
        fresh = StudioRevisionStore(project, revision=runtime.revision)
        now, wanted = shown(store.materialize_render()), shown(fresh.render)
        for name in wanted:
            assert plain(now[name]) == plain(wanted[name]), (step, stack.undoText(), name)
        assert store.render.revision_id == runtime.revision
        saved, again = store.persistence.to_payload(), fresh.persistence.to_payload()
        for name in again:
            assert plain(saved[name]) == plain(again[name]), (step, stack.undoText(), name)
