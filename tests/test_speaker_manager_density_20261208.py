"""2026-12-08 speaker manager: ignored chips flow across the width, one-click 「全部忽略」,
several sample lines per speaker, and a sample never moves the workbench."""
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.speaker_organization import apply_new_project_policy
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.recognition.speaker_recovery import candidate_snapshot
from twobyteasr.studio import studio_speaker_manager
from twobyteasr.studio.studio_speaker_cards import spread_samples
from twobyteasr.studio.studio_speaker_manager import SpeakerManagerDialog
from tests.test_speaker_board import _project as grouped_project
from tests.test_speaker_manager_cards import _page

APP = QApplication.instance() or QApplication([])


class FakeSamplePlayer(QObject):
    """Stands in for CuePlayer: records plans, emits the same signals, no audio device."""
    state_changed = Signal(str, str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.plans, self.volume, self.stopped, self.cue_id = [], 1.0, 0, ""

    def play_plan(self, plan, key):
        self.plans.append(plan)
        self.cue_id = key
        self.state_changed.emit(key, "loading")

    def finish(self):
        key, self.cue_id = self.cue_id, ""
        self.state_changed.emit(key, "")

    def stop(self):
        self.stopped += 1
        if self.cue_id:
            self.state_changed.emit(self.cue_id, "")
        self.cue_id = ""

    def shutdown(self):
        self.stop()


def _many_labels_project():
    """Like the user's screenshot: one talkative label and 34 that said one or two lines."""
    rows, start = [], 0.0
    labels = ["S01"] * 60 + [f"S{n:02d}" for n in range(35) if n != 1]
    for index, label in enumerate(labels):
        rows.append({"speaker": label, "start": start, "end": start + 1.0, "text": f"{label} 第{index}句话",
                     "utterance_id": index + 1})
        start += 1.5
    cues = [StudioCue(f"c{i}", round(r["start"] * 1000), round(r["end"] * 1000), r["text"], speaker_id=r["speaker"])
            for i, r in enumerate(rows)]
    project = SubtitleProject(media=StudioMedia("fixture.mp4", duration_ms=round(start * 1000)),
                              speakers=[StudioSpeaker(label, label) for label in dict.fromkeys(labels)], cues=cues)
    snapshot = candidate_snapshot(rows, source="filetrans")
    snapshot["allow_raw_recovery"] = False
    project.generation_metadata["speaker_recovery"] = snapshot
    apply_new_project_policy(project)
    return project


def _open(project, *, width=SpeakerManagerDialog.WIDTH, height=SpeakerManagerDialog.HEIGHT):
    page = _page(project)
    dialog = SpeakerManagerDialog(page)
    dialog.resize(width, height)
    dialog.show()
    APP.processEvents()
    return page, dialog


def _settle():
    for _ in range(4):
        APP.processEvents()


def test_ignored_chips_fill_the_row_and_an_empty_game_box_stays_one_row():
    page, dialog = _open(_many_labels_project())
    try:
        dialog._apply_move([key for key in dialog._data if key != "S01"], "ignore")
        _settle()
        box = dialog.boxes["ignore"]
        box.fold.click()                        # 2026-12-23: voices of a few seconds are one row until opened
        _settle()
        chips = [tile for tile in box.tiles if not tile.isHidden()]
        assert len(chips) == 34
        rows = {}
        for tile in chips:
            rows.setdefault(tile.geometry().y(), []).append(tile)
        # Before: the title column sat beside the chips in a half-width box (1–2 per row).
        assert min(len(row) for row in list(rows.values())[:-1]) >= 4
        assert len(rows) <= 9
        board_width = dialog.board.width()
        assert box.width() >= board_width - 20 and dialog.boxes["game"].width() >= board_width - 20
        game = dialog.boxes["game"]
        assert game.hint.isVisible() and not game.body.isVisible()
        assert game.height() <= 64
        # The title and count stay in one row at the top, not stretched over the chips.
        assert box.count.height() <= 30 and box.count.geometry().bottom() < chips[0].mapTo(box, chips[0].rect().topLeft()).y()
    finally:
        dialog.close()
        page.deleteLater()
        APP.processEvents()


def test_one_click_ignores_the_whole_secondary_group_and_one_undo_restores_it():
    page, dialog = _open(grouped_project())
    try:
        members = set(dialog._box_keys("secondary"))
        assert members == {"API_S03", "API_S04", "API_S05", "API_S06"}
        assert dialog.group_ignore_button.isVisible()
        dialog.group_ignore_button.click()
        _settle()
        assert dialog._box_keys("secondary") == [] and set(dialog._box_keys("ignore")) == members
        assert not dialog.group_ignore_button.isVisible()
        assert page.undo_stack.count() == 1
        page.undo_stack.undo()
        _settle()
        assert set(dialog._box_keys("secondary")) == members and dialog._box_keys("ignore") == []
        # The 「⋯」 menu entry is still there.
        dialog._fill_group_menu()
        assert any(action.text().startswith("全部忽略") for action in dialog.group_more_menu.actions())
    finally:
        dialog.close()
        page.deleteLater()
        APP.processEvents()


def test_spread_samples_cover_beginning_middle_end_and_skip_the_shown_line():
    lines = [(index * 1000, index * 1000 + 800, f"第{index}句内容") for index in range(30)]
    picked = spread_samples(lines, 3, avoid=(0, 900))
    assert len(picked) == 3 and [row[0] for row in picked] == sorted(row[0] for row in picked)
    assert picked[0][0] < 10_000 and 10_000 <= picked[1][0] < 20_000 and picked[2][0] >= 20_000
    assert all(row[0] != 0 for row in picked)
    assert spread_samples(lines[:2], 3, avoid=(0, 900)) == [lines[1]]
    # Clear text beats a short interjection of the same run.
    assert spread_samples([(0, 3000, "嗯"), (4000, 5000, "这个Boss会跳")], 1)[0][2] == "这个Boss会跳"
    # The same sentence repeated (the longest one) does not fill every row when others exist.
    repeated = [(i * 1000, i * 1000 + (900 if i % 2 else 500), "同一句很长很长的话" if i % 2 else f"别的话{i}号")
                for i in range(12)]
    texts = [row[2] for row in spread_samples(repeated, 3, shown_text="同一句很长很长的话")]
    assert len(set(texts)) == 3 and "同一句很长很长的话" not in texts
    assert [row[2] for row in spread_samples([(0, 900, "一样的话"), (1000, 1900, "一样的话")], 2)] == ["一样的话"] * 2


def test_cards_show_several_sample_lines_each_with_time_and_play():
    page, dialog = _open(grouped_project())
    try:
        card = dialog.cards["API_S01"]
        samples = card.data["samples"]
        assert len(samples) == 3
        assert all(sample["time"] and sample["text"] and sample["range"][1] > sample["range"][0] for sample in samples)
        assert [sample["range"][0] for sample in samples] == sorted(sample["range"][0] for sample in samples)
        assert card.excerpt_label.full_text() not in [sample["text"] for sample in samples]
        shown = [row for row in card.samples.rows if row[0].isVisibleTo(card)]
        assert len(shown) == 3 and all(row[1].text() for row in shown)
        tile = dialog.tiles["API_S01"]
        assert len([row for row in tile.samples.rows if row[0].isVisibleTo(tile)]) == 2
        # An ignored label has no captions; its samples come from its original speech turns.
        dialog._apply_move(["API_S03"], "ignore")
        _settle()
        assert not dialog.cards["API_S03"].data["present"]
        assert len(dialog.cards["API_S03"].data["samples"]) == 1
    finally:
        dialog.close()
        page.deleteLater()
        APP.processEvents()


def test_a_sample_leaves_the_workbench_position_selection_and_play_state_alone(monkeypatch, tmp_path):
    media = tmp_path / "fixture.mp4"
    media.write_bytes(b"\0")
    project = grouped_project()
    project.media.path = str(media)
    monkeypatch.setattr(studio_speaker_manager, "_make_sample_player", FakeSamplePlayer)
    page, dialog = _open(project)
    selected = []
    page.select_cue = lambda cue_id, **_kw: selected.append(cue_id)
    page.video._paused = True
    try:
        card = dialog.cards["API_S01"]
        card.samples.rows[1][0].click()           # the second extra line
        player = dialog._sample_player
        plan = player.plans[-1]
        assert plan.play_range_ms == tuple(card.data["samples"][1]["range"])
        assert plan.layers[0]["source_path"] == str(media)
        assert card.samples.rows[1][0].property("playing") is True
        assert card.play_button.property("playing") is False
        # A cold ffmpeg decode can take ~10 s: the safety timer waits for "playing"
        # before it counts down the sample's own length.
        assert dialog._preview_timer.interval() == dialog.SAMPLE_LOADING_MS
        player.state_changed.emit(player.cue_id, "playing")
        start, end = plan.play_range_ms
        assert dialog._preview_timer.interval() == end - start + 1500
        assert card.samples.rows[1][0].property("playing") is True
        assert page.seeks == [] and selected == [] and page.video.calls == []
        player.finish()
        assert card.samples.rows[1][0].property("playing") is False and not dialog._preview_timer.isActive()
        # A playing workbench pauses for the sample and carries on from where it was.
        page.video._paused = False
        dialog.tiles["API_S01"].play_button.click()
        assert page.video.calls == [("paused", True)]
        dialog.cards["API_S02"].play_button.click()   # another sample: still paused, not resumed between
        assert page.video.calls == [("paused", True)]
        player.finish()
        assert page.video.calls == [("paused", True), ("paused", False)]
        assert page.seeks == [] and selected == []
        # Closing the dialog stops a sample and shuts its player down.
        dialog.cards["API_S02"].play_button.click()
        dialog.reject()
        APP.processEvents()
        assert player.stopped and dialog._sample_player is None
    finally:
        dialog.close()
        page.deleteLater()
        APP.processEvents()
