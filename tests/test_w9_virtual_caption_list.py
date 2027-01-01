"""W9 reading projection, Qt identities, and Studio's actual edit/search path."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QAbstractListModel, QModelIndex, QPersistentModelIndex, QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QHeaderView, QStyledItemDelegate, QStyleOptionViewItem, QWidget,
)

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.studio.studio_cue_table import CueReadingDelegate, CueTableModel
from twobyteasr.studio.studio_workspace import ResponsiveCueTableView
from twobyteasr.studio.virtual_caption_list import (
    VirtualCaptionDelegate, VirtualCaptionListModel, VirtualCueTableModel,
)


def project(n=5):
    return SubtitleProject(
        media=StudioMedia(path="synthetic.mp4", duration_ms=n * 216),
        speakers=[StudioSpeaker(id="S00", name="Narrator", color="#117799")],
        render_settings={"_cue_domain": "timeline"},
        cues=[StudioCue(f"c{i}", i * 216, i * 216 + 195, f"第{i}句", speaker_id="S00") for i in range(n)],
        generation_metadata={"translations": {f"c{i}": f"Line {i}" for i in range(n)}},
    )


def test_list_roles_are_the_actual_table_text_source_and_dispatch_edits(monkeypatch):
    app = QApplication.instance() or QApplication([])
    table = VirtualCueTableModel(project())
    cards = table.captions
    assert isinstance(cards, QAbstractListModel)
    assert cards.hasIndex(0, 0) and table.columnCount() == 5
    assert not cards.index(0, 1).isValid()
    first = cards.index(0)
    assert cards.rowCount(first) == 0
    assert cards.data(first, Qt.UserRole) == "c0"
    assert first.data(cards.SpeakerRole) == "Narrator"
    assert first.data(cards.SpeakerColorRole) == QColor("#117799")
    assert first.data(cards.StatusRole)
    assert first.data(cards.OriginalTextRole) == "第0句"
    assert first.data(cards.TranslationTextRole) == "Line 0"
    assert first.data() == "Line 0"
    table.set_active_cues({"c0"})
    assert first.data(cards.ActiveCueRole)
    seen = []
    original = cards.data

    def observe(index, role):
        seen.append((index.row(), index.column(), role))
        return original(index, role)

    monkeypatch.setattr(cards, "data", observe)
    assert table.index(0, 3).data(Qt.UserRole) == "c0"
    assert (0, 0, Qt.UserRole) in seen
    edits = []
    table.text_edit_requested.connect(lambda key, text: edits.append(("orig", key, text)))
    table.translation_edit_requested.connect(lambda key, text: edits.append(("trans", key, text)))
    assert table.setData(table.index(0, 3), "New translation")
    table.set_text_layer("original")
    assert cards.setData(first, "New text")
    assert edits == [("trans", "c0", "New translation"), ("orig", "c0", "New text")]
    # The model is not a second writer. The command handler decides whether to apply a change.
    assert first.data() == "第0句"
    assert not cards.setData(QModelIndex(), "bad")
    assert not cards.setData(table.index(0, 3), "foreign")
    assert not table.setData(first, "foreign")
    assert not table.setData(table.index(0, 2), "speaker")
    assert len(edits) == 2
    app.processEvents()


def test_list_persistent_indexes_follow_insert_remove_sort_and_filter():
    app = QApplication.instance() or QApplication([])
    source = project()
    table = VirtualCueTableModel(source)
    cards = table.captions
    moved = QPersistentModelIndex(cards.index(1))
    removed = QPersistentModelIndex(cards.index(3))
    source.cues[1].start_ms = 950
    source.cues[1].end_ms = 970
    table.refresh_cue("c1")
    assert moved.row() == 4 and moved.data(Qt.UserRole) == "c1"
    assert removed.row() == 2 and removed.data(Qt.UserRole) == "c3"
    source.cues.pop(3)
    assert table.refresh_ordered_splice({"c3"})
    assert cards.rowCount() == 4 and moved.row() == 3
    assert not removed.isValid()
    source.cues.insert(1, StudioCue("born", 230, 256, "新行", speaker_id="S00"))
    assert table.refresh_ordered_splice({"born"})
    assert cards.rowCount() == 5 and moved.row() == 4 and moved.data(Qt.UserRole) == "c1"
    table.set_query("译:Line 2")
    assert cards.rowCount() == 1 and cards.index(0).data(Qt.UserRole) == "c2"
    assert not moved.isValid()
    table.set_query("")
    table.set_scope_ids(("born", "c0"))
    assert [cards.index(i).data(Qt.UserRole) for i in range(cards.rowCount())] == ["c0", "born"]
    table.set_project(None)
    assert not cards.rowCount() and cards.data(moved) is None
    app.processEvents()


def test_100k_published_rows_only_request_pages_for_visible_cards(monkeypatch):
    app = QApplication.instance() or QApplication([])
    source = project(0)
    source.media.duration_ms = 21_600_000
    requested = []

    class Tree:
        def __len__(self):
            return 100_000

        def __iter__(self):
            raise AssertionError("Opening or scrolling enumerated the entire revision")

        def row_number(self, key):
            return int(key[1:])

        def page_records(self, first, size):
            requested.append(first)
            for row in range(first, min(len(self), first + size)):
                yield StudioCue(f"c{row}", 216 * row, 216 * row + 195, f"原文 {row}", speaker_id="S00")

    # Published state without a writable caption loan. The tree above rejects a full traversal.
    del vars(source)["cues"]
    vars(source)["_caption_revision"] = SimpleNamespace(tree=Tree())
    source.generation_metadata["translations"] = {f"c{i}": f"Translation {i}" for i in range(100_000)}
    table = ResponsiveCueTableView()
    try:
        model = VirtualCueTableModel(parent=table)
        table.setModel(model)
        delegate = VirtualCaptionDelegate(table)
        assert isinstance(delegate, QStyledItemDelegate)
        table.setItemDelegateForColumn(3, delegate)
        table.reading = True
        table.setShowGrid(False)
        table.verticalHeader().hide()
        table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        table.verticalHeader().setDefaultSectionSize(delegate.row_height(table.font(), bilingual=True))
        table.horizontalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        table.apply_responsive_layout()
        table.resize(440, 680)
        table.show()
        app.processEvents()
        widgets = set(table.findChildren(QWidget))
        model.set_project(source)
        assert model.rowCount() == model.captions.rowCount() == 100_000
        assert not requested
        painted = []
        original = VirtualCaptionDelegate._shared_frame
        regular = CueReadingDelegate.paint

        def traced(delegate, option, card, *args):
            assert card.model() is model.captions and card.column() == 0
            painted.append(card.row())
            return original(delegate, option, card, *args)

        def direct(delegate, painter, option, card):
            assert card.model() is model.captions and card.column() == 0
            painted.append(card.row())
            return regular(delegate, painter, option, card)

        monkeypatch.setattr(VirtualCaptionDelegate, "_shared_frame", traced)
        monkeypatch.setattr(CueReadingDelegate, "paint", direct)
        for row in (0, 5_500, 16_837, 31_253, 50_000, 68_731, 71_111, 78_997, 85_301, 91_520, 99_999):
            index = model.index(row, 3)
            table.scrollTo(index, QAbstractItemView.ScrollHint.PositionAtCenter)
            app.processEvents()
            table.viewport().repaint()
            assert table.visualRect(index).intersects(table.viewport().rect())
            assert index.data() == f"Translation {row}"
            assert row in painted
            assert len(model._view_cues.pages) <= 8
            assert 0 < delegate._bytes <= delegate.CACHE_BYTES - delegate.FRAME_BYTES
            assert sum(p.width() * p.height() * 4 for p in delegate._frames.values()) <= delegate.FRAME_BYTES
            assert len(delegate._cards) <= delegate.MAX_CARDS
        assert len(requested) < 40 and len(painted) < 200
        assert set(table.findChildren(QWidget)) == widgets
        assert "cues" not in vars(source)
        source.generation_metadata["translations"]["c99999"] = "Edited"
        model.refresh_cue("c99999", (3,))
        assert 99_999 not in delegate._cards
        before = len(painted)
        table.viewport().repaint()
        assert len(painted) == before + 1 and painted[-1] == 99_999
        assert model.captions.index(99_999).data() == "Edited"
        table.viewport().repaint()
        assert len(painted) == before + 1
        source._review_risks_cache = {"c99999": {"level": "high", "reasons": ["短句"]}}
        status = model.index(99_999, 4)
        assert table.isColumnHidden(4)
        model.dataChanged.emit(status, status)
        app.processEvents()
        assert len(painted) > before + 1 and painted[-1] == 99_999
        assert model.captions.index(99_999).data(model.captions.StatusRole) == "需要检查"
        model.set_project(None)
        assert delegate._bytes == 0 and not delegate._cards and not delegate._frames
    finally:
        table.close()
        table.deleteLater()
        app.processEvents()


def test_small_card_actions_do_not_cover_text_and_cached_state_tracks_metadata():
    app = QApplication.instance() or QApplication([])
    source = project()
    source.cues[0].original_text = "before"
    table = ResponsiveCueTableView()
    model = VirtualCueTableModel(source, table)
    table.setModel(model)
    delegate = VirtualCaptionDelegate(table)
    try:
        option = QStyleOptionViewItem()
        option.rect = QRect(0, 0, 210, 104)
        option.font = table.font()
        action = delegate._retranslate_rect(option, model, 0)
        assert action.top() > delegate._meta_line_height(option)
        assert delegate._text_rect(option).right() < action.left()
        assert delegate.hit_action_button(option, model, 0, action.center()) == "retranslate"
        option.rect.setWidth(440)
        wide = delegate._retranslate_rect(option, model, 0)
        assert wide.bottom() < delegate._text_rect(option).top()
        assert delegate._text_rect(option).right() == option.rect.right() - delegate.PAD_X

        def picture():
            result = QImage(option.rect.size(), QImage.Format_ARGB32_Premultiplied)
            result.fill(Qt.transparent)
            with QPainter(result) as painter:
                delegate.paint(painter, option, model.index(0, 3))
            return result

        initial = picture()
        assert initial == picture()
        from twobyteasr.design import theme_manager
        saved = theme_manager.theme_key()
        try:
            theme_manager.save_theme_key("sand" if saved != "sand" else "grape")
            assert picture() != initial
        finally:
            theme_manager.save_theme_key(saved)
        assert picture() == initial
        prior_key = delegate._cards[0][1].cacheKey()
        replacement = table.font()
        replacement.setItalic(not replacement.italic())
        option.font = replacement
        picture()
        assert delegate._cards[0][1].cacheKey() != prior_key
        option.font = table.font()
        assert picture() == initial
        source.speakers[0].color = "#cc2266"
        assert picture() != initial
        source.speakers[0].color = "#117799"
        assert picture() == initial
        model.set_active_cues({"c0"})
        assert picture() != initial
        model.set_active_cues(())
        assert picture() == initial
        source.generation_metadata["translations"]["c0"] = "A different subtitle"
        assert picture() != initial
        source.generation_metadata["translations"]["c0"] = "Line 0"
        assert picture() == initial
        model.set_text_layer("original")
        assert picture() != initial
        source.studio_state["rough_cut_marks"] = {"c0": {"keep": False, "reason": "停顿"}}
        for i in range(200):
            delegate._rough_cut_rects[100 + i] = action
            delegate._hidden_retranslate_rows.add(100 + i)
        assert picture() != initial
        assert len(delegate._rough_cut_rects) == 1 and not delegate._hidden_retranslate_rows
        assert delegate.hit_action_button(option, model, 0, delegate._rough_cut_rects[0].center()) == "rough_cut"
        source.studio_state["rough_cut_marks"].clear()
        picture()
        assert 0 in delegate._cards
        source.cues[0].start_ms = 550
        source.cues[0].end_ms = 620
        model.refresh_cue("c0")
        assert not delegate._cards and model.captions.index(0).data(Qt.UserRole) == "c1"
        assert picture() != initial
    finally:
        table.close()
        table.deleteLater()
        app.processEvents()


def test_shared_frames_keep_the_same_badges_and_text_as_full_paint():
    from twobyteasr.design import theme_manager
    from PySide6.QtWidgets import QStyle
    app = QApplication.instance() or QApplication([])
    table = ResponsiveCueTableView()
    source = project(12)
    for cue in source.cues:
        cue.original_text = cue.text
    model = VirtualCueTableModel(source, table)
    table.setModel(model)
    delegate = VirtualCaptionDelegate(table)
    saved = theme_manager.theme_key()

    def image(option, row, dpr, *, shared):
        result = QImage(option.rect.size() * dpr, QImage.Format_ARGB32_Premultiplied)
        result.setDevicePixelRatio(dpr)
        result.fill(Qt.transparent)
        with QPainter(result) as painter:
            if shared:
                delegate.paint(painter, option, model.index(row, 3))
            else:
                delegate._paint_card(painter, option, model.captions.index(row))
        return result

    try:
        for theme in ("warm", "grape"):
            theme_manager.save_theme_key(theme)
            for dpr in (1.0, 1.75):
                for state in (QStyle.State_Enabled, QStyle.State_Selected, QStyle.State_MouseOver):
                    option = QStyleOptionViewItem()
                    option.rect = QRect(0, 0, 420, 104)
                    option.font = app.font()
                    option.state = state
                    for row in (0, 1, 11):
                        actual = image(option, row, dpr, shared=True)
                        assert actual == image(option, row, dpr, shared=False)
                        assert actual == image(option, row, dpr, shared=True)
                    assert delegate._frames
    finally:
        theme_manager.save_theme_key(saved)
        table.deleteLater()
        app.processEvents()


def test_wrap_uses_qt_unicode_offsets_and_bounded_layout_storage():
    app = QApplication.instance() or QApplication([])
    table = ResponsiveCueTableView()
    table.setModel(VirtualCueTableModel(parent=table))
    delegate = VirtualCaptionDelegate(table)
    try:
        font = delegate.primary_font(app.font())
        metrics = QFontMetrics(font)
        text = "🎬 字幕翻译第十句"
        width = metrics.horizontalAdvance("🎬 字幕翻译")
        lines = delegate._wrapped(text, font, width, 2)
        assert len(lines) == 2 and "".join(lines) == text
        assert all(metrics.horizontalAdvance(line) <= width + 1 for line in lines)
        for i in range(700):
            delegate._wrapped(f"Line {i}", font, 320)
        assert len(delegate._layout_cache) <= 512
        assert len(delegate._wrapped("🎬 字幕" * 800, font, 180, 2)) <= 2
        assert all(len(key[0]) <= 2048 for key in delegate._layout_cache)
    finally:
        table.deleteLater()
        app.processEvents()


@pytest.mark.parametrize("flag", ["0", "1"])
def test_studio_double_click_multiselect_find_and_undo_redo(tmp_path, monkeypatch, flag):
    from tests.test_cue_list_inline_edit import _bilingual, _cues, _double_click, _row_point
    from tests.test_review_replay_and_window_bounds import _page
    from tests.test_studio_search_lag import drain

    monkeypatch.setenv("TWOBYTEASR_NATIVE_TIMELINE", flag)
    app, page = _page(tmp_path, monkeypatch, _cues())
    try:
        table, model = page.cue_table, page.cue_model
        assert type(model) is (VirtualCueTableModel if flag == "1" else CueTableModel)
        assert type(page.cue_reading_delegate) is (VirtualCaptionDelegate if flag == "1" else CueReadingDelegate)
        _bilingual(page)
        table.setFocus()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=_row_point(page, "c1"))
        QTest.keyClick(table, Qt.Key_Down)
        app.processEvents()
        assert table.currentIndex().row() == 1
        QTest.mouseClick(table.viewport(), Qt.LeftButton, Qt.ControlModifier, _row_point(page, "c3"))
        app.processEvents()
        assert {i.row() for i in table.selectionModel().selectedRows()} == {1, 2}
        table.clearSelection()
        editor = _double_click(page, "c1", "primary")
        assert editor.is_open and editor.focus_layer == "translation"
        editor.fields["translation"].setPlainText("译文改了")
        QTest.keyClick(editor.fields["translation"], Qt.Key_Tab)
        editor.fields["original"].setPlainText("edited original")
        QTest.keyClick(editor.fields["original"], Qt.Key_Return)
        assert not editor.is_open and page.undo_stack.index() == 1
        for action, original, translated in (
            (None, "edited original", "译文改了"),
            (page.undo_stack.undo, "first caption", "第一句"),
            (page.undo_stack.redo, "edited original", "译文改了"),
        ):
            if action is not None:
                action()
            app.processEvents()
            first = model.index(model.row_for_cue_id("c1"), 3)
            assert first.data(model.OriginalTextRole) == original
            assert first.data(model.TranslationTextRole) == translated
        table.setFocus()
        QTest.keyClick(table, Qt.Key_F, Qt.ControlModifier)
        app.processEvents()
        dialog = page._find_dialog
        assert dialog.isVisible()
        dialog.find_edit.setText("third caption")
        drain(dialog)
        assert dialog.preview.count() == 1
        item = dialog.preview.item(0)
        QTest.mouseClick(dialog.preview.viewport(), Qt.LeftButton, pos=dialog.preview.visualItemRect(item).center())
        app.processEvents()
        assert page.selected_cue_id == "c3"
        assert [i.row() for i in table.selectionModel().selectedRows()] == [2]
        assert page.undo_stack.index() == 1
        dialog.reject()
        page._set_cue_list_view("table", remember=False)
        assert table.itemDelegateForColumn(3) is page._cue_text_delegate
        page._set_cue_list_view("reading", remember=False)
        assert table.itemDelegateForColumn(3) is page.cue_reading_delegate
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()


def test_translated_inspector_reuses_only_complete_immutable_leaves(monkeypatch):
    """Typing one line must not unpack an entire bilingual document at idle."""
    from twobyteasr.caption_style.scope_faces import ScopeFaces
    from twobyteasr.projects.document_read import IndexedDictionary
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    from twobyteasr.timeline.caption_interval_tree import CaptionTree, EditCost
    from twobyteasr.timeline.caption_revision import CaptionRevision, PackedRows

    monkeypatch.setenv("TWOBYTEASR_NATIVE_TIMELINE", "1")
    data = project(1600)
    tree = CaptionTree.capture(RenderCueDTO.capture(cue) for cue in data.cues)
    all_ids = {cue.id for cue in data.cues}
    words = data.generation_metadata["translations"]
    words.update(c27="하늘", c255="", c301="ソラ", c511="そら")
    base = CaptionRevision()
    base.tree, base.translation_view = tree, PackedRows(words)
    base.seal()
    faces = ScopeFaces()
    reads = []
    read = IndexedDictionary.get

    def counted(obj, identity, default=None):
        reads.append(identity)
        return read(obj, identity, default)

    monkeypatch.setattr(IndexedDictionary, "get", counted)

    def check(root, ids, expected):
        reads.clear()
        translation = IndexedDictionary(root.translation_at, lambda: pytest.fail("materialized bank"))
        layers = ("original", "translation")
        actual = list(faces.each(root.tree, ids, layers, translation))
        reference = list(ScopeFaces().each(root.tree, ids, layers, expected))
        assert {(language, key) for _, language, key in actual} == {
            (language, key) for _, language, key in reference
        }
        assert all(row.id in ids and (language == "original" or expected.get(row.id))
                   for row, language, _ in actual)
        return len(reads)

    assert check(base, all_ids, words) == len(all_ids)
    assert check(base, all_ids, words) == 0
    assert check(base, {"c26", "c27"}, words) == 2
    # The translated layer changes without touching any row of the caption tree.
    revision = CaptionRevision()
    revision.tree, revision.base = tree, base
    revision._translations_since = ({"c255": ("하늘", None), "c301": (None, None)}, None)
    revision.seal()
    alternate = dict(words, c255="하늘", c301=None)
    assert 0 < check(revision, all_ids, alternate) <= 128
    assert check(revision, all_ids, alternate) == 0
    assert 0 < check(base, all_ids, words) <= 128
    # Replacing one original keeps the untouched leaves.
    from dataclasses import replace
    take = replace(data.cues[841], text="修改原文", appearance_override={"translation": {"font_size": 71}})
    changed = CaptionRevision()
    changed.base = base
    changed.tree = tree.replace_row(take.id, (RenderCueDTO.capture(take),), EditCost())
    changed.seal()
    assert 0 < check(changed, all_ids, words) <= 128
    assert 0 < check(base, all_ids, words) <= 128
    assert tree.get_by_id(take.id).text == data.cues[841].text != take.text
    # An unrelated project with the very same IDs cannot borrow a prior answer.
    other = CaptionRevision()
    other.tree, other.translation_view = tree, PackedRows({"c501": "日本語"})
    other.seal()
    assert check(other, all_ids, {"c501": "日本語"}) == len(all_ids)
    for value in ("0", "true"):
        monkeypatch.setenv("TWOBYTEASR_NATIVE_TIMELINE", value)
        assert check(other, all_ids, {"c501": "日本語"}) == len(all_ids)


def test_unbound_caption_summary_does_not_rebuild_av_plan_or_drop_mixed_parents(monkeypatch):
    from twobyteasr.studio import parenting_ui

    calls = []
    family = SimpleNamespace(clips={"v0": object(), "v1": object()}, find=lambda raw: raw, rig=lambda ref: ref)
    timeline = SimpleNamespace(native_active=True)
    doc = SimpleNamespace(video_tracks=[SimpleNamespace(clips=[1, 2])])
    page = SimpleNamespace(timeline=timeline, project=doc,
                           _layer_family=lambda: calls.append("build") or family)
    card = SimpleNamespace(page=page)
    card._ref = lambda *args: parenting_ui.ParentCard._ref(card, *args)
    target = ["c1", "c2"]
    refs = []
    monkeypatch.setattr(parenting_ui.caption_parents, "summary_refs", lambda *_: iter(refs))
    summary = parenting_ui.ParentCard._summary
    assert summary(card, "caption", target) == (None, None, False, 2)
    assert not calls
    refs.extend([None, {"clip_id": "v0"}])
    assert summary(card, "caption", target) == (family, None, True, 2)
    refs.reverse()
    assert summary(card, "caption", target) == (family, refs[0], True, 2)
    refs.clear()
    timeline.native_active = False
    assert summary(card, "caption", target) == (family, None, False, 2)
    assert len(calls) == 3


def test_small_next_project_releases_prior_translated_leaf_and_bulk_ids(monkeypatch):
    from twobyteasr.caption_style.scope_faces import ScopeFaces
    from twobyteasr.caption_style.studio_style_controller import StudioStyleController

    monkeypatch.setenv("TWOBYTEASR_NATIVE_TIMELINE", "1")
    original, small = project(128), project(1)
    controls = SimpleNamespace(
        page=SimpleNamespace(), session=SimpleNamespace(project=original),
        _scope_project_ref=None, _scope_project_seen=False, _mixed_value_cache={},
        _scope_faces=ScopeFaces(), _update_single_cue_scope_hint=lambda: None,
    )
    sync = StudioStyleController._sync_scope_for_project
    sync(controls)
    controls._scope_faces.leaves[1] = object()
    controls._mixed_value_cache[2] = object()
    sync(controls)
    assert controls._scope_faces.leaves and controls._mixed_value_cache
    controls.session.project = small
    sync(controls)
    assert not controls._scope_faces.leaves and not controls._mixed_value_cache
