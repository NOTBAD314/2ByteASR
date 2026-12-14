"""Finding failed translations from the translation dialog (2026-10-27, user report).

The dialog only said 「失败 1」; in a 1,561-caption video the failed line could not be found.
"""
from types import SimpleNamespace

from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.studio_translation_dialog import SubtitleTranslationDialog, failure_reason
from twobyteasr.subtitle_rules import subtitle_translation as st


def _project():
    project = SubtitleProject(media=StudioMedia(path="synthetic.mp4", duration_ms=60_000),
        cues=[StudioCue(f"c{i}", i * 1000, i * 1000 + 900, f"Line {i} where we open the big door.") for i in range(6)])
    project.generation_metadata["language"] = {"code": "en"}
    return project


def _fail(project, reasons):
    result = st.TranslationResult(target="zh-Hans", model="fixture", provider="fixture",
                                  failed=dict(reasons), sources={cue.id: cue.text for cue in project.cues})
    st.apply_translation_result(project, result)


class _Page(SimpleNamespace):
    """The workbench calls the dialog uses; list order differs from cue ids on purpose."""

    def __init__(self, project):
        order = list(reversed(project.cues))
        super().__init__(project=project, selected_cue_ids=lambda: [], undo_stack=QUndoStack(),
                         _cue_jump_order=order, _cue_jump_index={cue.id: index for index, cue in enumerate(order)},
                         visited=[], _review_mode=False,
                         cue_model=SimpleNamespace(filter_status="critical", row_for_cue_id=lambda _cue_id: -1),
                         filters=[])

    def _go_to_listed_cue(self, cue):
        self.visited.append(cue.id)

    def _activate_filter(self, status):
        self.filters.append(status)
        self.cue_model.filter_status = status


def test_failed_captions_are_named_and_located_one_after_another():
    QApplication.instance() or QApplication([])
    project = _project()
    _fail(project, {"c4": "english_output", "c1": "missing"})
    page = _Page(project)
    dialog = SubtitleTranslationDialog(page)
    try:
        assert not dialog.failed_note.isHidden() and not dialog.locate_failed_button.isHidden()
        # Timeline order (c1 before c4); numbers are the workbench list's #.
        assert dialog.failed_note.text() == "失败的字幕：#5 模型没有给出这一条 · #2 译文不是所选语言"
        assert dialog.locate_failed_button.text() == "定位下一条 1/2"
        dialog.locate_failed_button.click()
        assert page.visited == ["c1"] and page.filters == ["all"]
        assert dialog.locate_failed_button.text() == "定位下一条 2/2"
        dialog.locate_failed_button.click()
        dialog.locate_failed_button.click()
        assert page.visited == ["c1", "c4", "c1"]
    finally:
        dialog.deleteLater()


def test_no_failure_hides_the_locate_row_and_a_retry_success_clears_it():
    QApplication.instance() or QApplication([])
    project = _project()
    page = _Page(project)
    dialog = SubtitleTranslationDialog(page)
    try:
        assert dialog.failed_note.isHidden() and dialog.locate_failed_button.isHidden()
        _fail(project, {"c2": "echo_source"})
        dialog._refresh_counts()
        assert dialog.failed_note.text() == "失败的字幕：#4 模型照抄了原文"
        assert dialog.locate_failed_button.text() == "定位"
        result = st.TranslationResult(target="zh-Hans", model="fixture", provider="fixture",
                                      sources={"c2": project.cues[2].text})
        source = project.cues[2].text
        result.translations["c2"] = st.TranslatedItem("c2", "第 2 行，我们打开大门。", source, st.source_sha(source), "")
        st.apply_translation_result(project, result)
        dialog._refresh_counts()
        assert dialog.failed_note.isHidden() and dialog.locate_failed_button.isHidden()
    finally:
        dialog.deleteLater()


def test_more_than_three_failures_are_summarised():
    QApplication.instance() or QApplication([])
    project = _project()
    _fail(project, {cue.id: "provider_error:timeout: read timed out" for cue in project.cues[:5]})
    dialog = SubtitleTranslationDialog(_Page(project))
    try:
        assert dialog.failed_note.text().endswith("· 等 5 条")
        assert dialog.failed_note.text().count("请求出错") == 3
    finally:
        dialog.deleteLater()


def test_failure_codes_in_plain_words():
    assert failure_reason("english_output") == failure_reason("not_russian") == "译文不是所选语言"
    assert failure_reason("no_chinese") == "译文不是所选语言"
    assert failure_reason("duplicate_id") == "模型没有给出这一条"
    assert failure_reason("timestamp") == "译文格式不对"
    assert failure_reason("something_new") == "没有通过检查"


def _translate(project, texts):
    result = st.TranslationResult(target="zh-Hans", model="fixture", provider="fixture",
                                  sources={cue.id: cue.text for cue in project.cues})
    for cue in project.cues:
        if cue.id in texts:
            result.translations[cue.id] = st.TranslatedItem(cue.id, texts[cue.id], cue.text, st.source_sha(cue.text), "")
    st.apply_translation_result(project, result)


def _require_name(project, source, target):
    project.generation_metadata["translation_terminology"] = dict(enabled=True, selected_ids=["lib"], libraries=[
        dict(id="lib", name="库", source_language="en", target_language="zh-Hans",
             terms=[dict(source=source, target=target)])])


def test_a_failed_retry_that_keeps_the_old_translation_can_still_be_located():
    """2026-12-12 (user): 待处理 4 · 失败 0 · 需更新 4, 「这一次没翻成功」, and nowhere to jump to."""
    QApplication.instance() or QApplication([])
    project = _project()
    _translate(project, {cue.id: "我们打开大门。" for cue in project.cues})
    _require_name(project, "Line", "台词")
    assert st.status_counts(project, target="zh-Hans")["needs_update"] == 6
    page = _Page(project)
    dialog = SubtitleTranslationDialog(page)
    try:
        assert dialog.failed_box.isHidden()                    # needs an update, but no attempt failed yet
        _fail(project, {"c1": "terminology_mismatch:Line → 台词", "c4": "missing"})
        dialog._refresh_counts()
        counts = st.status_counts(project, target="zh-Hans")
        assert counts["failed"] == 0 and counts["needs_update"] == 6   # the old translations stay
        assert not dialog.failed_box.isHidden() and not dialog.locate_failed_button.isHidden()
        assert dialog.failed_note.text() == ("失败的字幕：#5 没用词库里的译名（Line → 台词） · #2 模型没有给出这一条"
                                             "。原来的译文还在")
        dialog.locate_failed_button.click()
        dialog.locate_failed_button.click()
        assert page.visited == ["c1", "c4"]
    finally:
        dialog.deleteLater()


def test_a_kept_failure_leaves_the_list_once_the_caption_changes_or_is_translated():
    project = _project()
    _translate(project, {cue.id: "我们打开大门。" for cue in project.cues})
    _require_name(project, "Line", "台词")
    _fail(project, {"c1": "missing", "c2": "missing", "c3": "missing"})
    assert list(st.failed_translations(project, target="zh-Hans")) == ["c1", "c2", "c3"]
    project.cues[1].text = "Line one is something else now."   # the failure was about the earlier text
    st.set_manual(project, "c2", "台词二，我们打开大门。")
    _translate(project, {"c3": "台词三，我们打开大门。"})
    assert list(st.failed_translations(project, target="zh-Hans")) == []


def test_this_run_lists_failures_even_where_the_old_translation_is_still_good():
    """「全部」 on finished captions: the old text stays valid, but the run said 失败 N 条."""
    app = QApplication.instance() or QApplication([])
    project = _project()
    _translate(project, {cue.id: "我们打开大门。" for cue in project.cues})
    page = _Page(project)
    dialog = SubtitleTranslationDialog(page)
    try:
        dialog.show()
        result = st.TranslationResult(target="zh-Hans", model="fixture", provider="fixture", failed={"c2": "missing"},
                                      sources={cue.id: cue.text for cue in project.cues})
        dialog._on_finished(result)
        app.processEvents()
        assert st.failed_translations(project, target="zh-Hans") == {}
        assert not dialog.failed_box.isHidden()
        dialog.locate_failed_button.click()
        assert page.visited == ["c2"]
    finally:
        dialog.close()
        dialog.deleteLater()


def test_the_failure_and_its_locate_button_are_in_view_without_scrolling():
    app = QApplication.instance() or QApplication([])
    project = _project()
    _translate(project, {cue.id: "我们打开大门。" for cue in project.cues})
    _require_name(project, "Line", "台词")
    dialog = SubtitleTranslationDialog(_Page(project))
    try:
        dialog.show()
        dialog.advanced_toggle.click()
        app.processEvents()
        dialog._fit_height = lambda: None                      # a low screen: the steps scroll
        dialog.resize(dialog.width(), 520)
        app.processEvents()
        bar = dialog._scroll.verticalScrollBar()
        bar.setValue(bar.maximum())
        result = st.TranslationResult(target="zh-Hans", model="fixture", provider="fixture",
                                      failed={"c1": "missing", "c4": "missing"},
                                      sources={cue.id: cue.text for cue in project.cues})
        dialog._on_finished(result)
        for _ in range(5):
            app.processEvents()
        viewport = dialog._scroll.viewport()
        for widget in (dialog.result_title, dialog.locate_failed_button):
            assert widget.isVisible(), widget.objectName()
            top = widget.mapTo(viewport, widget.rect().topLeft()).y()
            assert top >= 0 and top + widget.height() <= viewport.height(), widget.objectName()
    finally:
        dialog.close()
        dialog.deleteLater()


def test_a_kept_failure_tells_the_next_request_what_was_wrong():
    """A failed caption without a translation already got this hint; one that kept its old text did not."""
    project = _project()
    _translate(project, {cue.id: "我们打开大门。" for cue in project.cues})
    _require_name(project, "Line", "台词")
    _fail(project, {"c1": "terminology_mismatch:Line → 台词"})
    sent = []

    class Provider:
        provider_id = "fixture"
        model = "fixture"

        def complete(self, messages, **_kwargs):
            sent.append(messages[-1]["content"])
            raise RuntimeError("offline")

    st.translate(project, ["c1"], Provider(), target="zh-Hans")
    assert sent and "validation_repairs" in sent[0] and "terminology_mismatch" in sent[0]
