"""Regression for GitHub #27 in the workbench and recognition outputs."""
from tests.test_add_mode_end_mark import _await, app, page  # noqa: F401
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest


def test_ascii_comma_finds_rendered_pause_commas_in_real_replace_dialog(app, page, tmp_path):
    from twobyteasr.studio.studio_find_replace import FindReplaceDialog
    from twobyteasr.projects.studio_project import load_project, save_project
    from twobyteasr.subtitle_rules.punctuation_style import editor_text
    project = page.session.project
    dialog = FindReplaceDialog(page, page)
    try:
        dialog.show()
        app.processEvents()
        dialog.find_edit.setText(",")
        dialog.replace_edit.setText("")
        QTest.qWait(300)  # let the live-search debounce start before inspecting the result
        _await(lambda: not dialog._search_pending and dialog.preview.count() == 2)
        QTest.keyClick(dialog.find_edit, Qt.Key.Key_Enter)
        _await(lambda: page.session.undo_stack.count() == 1 and not dialog._search_pending)
        assert page.cue_model.original_text(project.cues[0]) == "行こうやみたいなの言ってたんで。"
        page.session.undo_stack.undo()
        assert page.cue_model.original_text(project.cues[0]) == "行こう、やみたいなの言ってたんで。"
        page.session.undo_stack.redo()
        assert page.cue_model.original_text(project.cues[0]) == "行こうやみたいなの言ってたんで。"
        reopened = load_project(save_project(project, tmp_path / "replaced.2byteproj"))
        assert editor_text(reopened, reopened.cues[0]) == "行こうやみたいなの言ってたんで。"
    finally:
        dialog.close()


def test_numeric_symbols_are_not_conversational_commas():
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.studio.studio_text_tools import find_occurrences
    project = SubtitleProject(StudioMedia("", duration_ms=2000), cues=[
        StudioCue("a", 0, 900, "数量 1,000、２，０００，比例 3.14 和 .5，继续"),
        StudioCue("b", 1000, 1800, "一、二,三，四。"),
    ])
    hits = find_occurrences(project, ["a", "b"], ",", "")
    assert [hit.original for hit in hits] == ["、", "，", "，", "、", ",", "，"]
    assert [hit.original for hit in find_occurrences(project, ["a", "b"], "、", "")] == ["、", "、"]
    assert [hit.original for hit in find_occurrences(project, ["a", "b"], "。", "")] == ["。"]
    assert not find_occurrences(project, ["a", "b"], ".", "")
    assert [hit.original for hit in find_occurrences(project, ["a"], "1,000", "")] == ["1,000"]


def test_recognition_and_project_render_same_continuation(tmp_path):
    import subtitle_core  # noqa: F401  initialize the legacy facade before output modules
    from twobyteasr.projects.studio_project import create_studio_outputs, load_project
    from twobyteasr.recognition.transcript_data import SubtitleCue
    from twobyteasr.subtitle_rules.output import write_all_outputs_transactional
    from twobyteasr.subtitle_rules.punctuation_style import style_cues
    cues = [
        SubtitleCue(1, 0, 1, "如果今天下雨", speaker="S01"),
        SubtitleCue(2, 1.16, 2, "就先不出门", speaker="S01"),
        SubtitleCue(3, 2.10, 3.10, "不过我们也可以", speaker="S01"),
        SubtitleCue(4, 3.2, 4.0, "好啊", speaker="S02"),
        SubtitleCue(5, 4.2, 5.2, "まだ雨が降ってるんで", speaker="S02"),
        SubtitleCue(6, 5.3, 6.5, "外には行かない", speaker="S02"),
        SubtitleCue(7, 7.1, 8, "ただし", speaker="S02"),
        SubtitleCue(8, 9.2, 10.1, "時計を見て", speaker="S02"),
    ]
    expected = [
        "如果今天下雨", "就先不出门。", "不过我们也可以。", "好啊。",
        "まだ雨が降ってるんで", "外には行かない。", "ただし。", "時計を見て。",
    ]
    txt, srt, path = (tmp_path / name for name in ("voice.txt", "voice.srt", "archive.2byteproj"))
    write_all_outputs_transactional(cues, str(txt), str(srt), punctuation_mode="add",
                                    include_speaker_tracks=False)
    assert txt.read_text(encoding="utf-8").splitlines() == expected
    for line in expected:
        assert f"{line}\n" in srt.read_text(encoding="utf-8-sig")
    create_studio_outputs(str(tmp_path / "audio.wav"), cues, txt_path=str(txt), srt_path=str(srt),
                          generation_metadata={"subtitle_punctuation": {"mode": "add"}},
                          target_project_path=path)
    project = load_project(path)
    assert [cue.text for cue in project.cues] == [cue.text for cue in cues]
    assert [cue.text for cue in style_cues(project, project.cues)] == expected
    # Loading an older project never backfills the suppression flag.
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.subtitle_rules.punctuation_style import state_value
    legacy = SubtitleProject(StudioMedia("", duration_ms=4000),
        cues=[StudioCue("a", 0, 1000, "如果今天下雨", "S01"),
              StudioCue("b", 1120, 2120, "就先不出门", "S01")],
        studio_state={"punctuation": state_value("add")})
    reopened = load_project(save_project(legacy, tmp_path / "legacy.2byteproj"))
    assert [cue.text for cue in style_cues(reopened, reopened.cues)] == ["如果今天下雨。", "就先不出门。"]


def test_issue27_exact_japanese_period_in_3178_caption_project(app, page, tmp_path):
    from time import monotonic
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    from twobyteasr.studio.studio_find_replace import FindReplaceDialog
    from twobyteasr.subtitle_rules.punctuation_style import state_value, editor_text
    sample = "行こうやみたいなの言ってたんで"
    cues = [StudioCue(str(i), i*1800, i*1800+900, sample if i == 0 else f"字幕の例{i}", "S00")
            for i in range(3178)]
    path = save_project(SubtitleProject(StudioMedia("", duration_ms=5_721_000), cues=cues,
                        studio_state={"punctuation": state_value("add")},
                        generation_metadata={"language": "ja"}), tmp_path / "ticket.2byteproj")
    # The fixture has no real video; load the saved project synchronously as
    # when Studio opens before being shown, then exercise its real window.
    page.hide()
    app.processEvents()
    page.open_project(path, skip_dirty_guard=True)
    page.show()
    app.processEvents()
    assert page.session.project is not None and len(page.session.project.cues) == 3178
    project = page.session.project
    assert editor_text(project, project.cues[0]) == sample + "。"
    dialog = FindReplaceDialog(page, page)
    try:
        dialog.show()
        app.processEvents()
        dialog.find_edit.setText("。")
        dialog.replace_edit.setText("")
        deadline = monotonic() + 20
        while not dialog.all_button.isEnabled() and monotonic() < deadline:
            QTest.qWait(20)
        assert dialog.preview.count() == 3178 and not dialog._search_pending
        assert dialog.all_button.text() == "替换 3178 处"
        assert all(hit.original == "。" for hit in dialog._checked_hits())
    finally:
        dialog.close()
