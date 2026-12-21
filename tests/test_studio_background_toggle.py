"""Style tab: the background switch / color reach the renderer; one label grid (2026-10-17/18)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QCheckBox, QScrollArea, QToolButton

from tests.test_studio_style_controller import _finish, _page
from twobyteasr.caption_design.visual_design_graph import apply_background_to_graph
from twobyteasr.caption_style.studio_style_widgets import ink_paper
from twobyteasr.caption_style.style_resolution import resolve_cue_visual
from twobyteasr.caption_style.visual_snapshot import build_visual_cue_snapshot
from twobyteasr.design.theme_manager import theme_key
from twobyteasr.design.ui_theme import theme_definition


def _panel(page, cue_id="a"):
    recipe = build_visual_cue_snapshot(page.session.project, cue_id).style_recipe or {}
    panel = (recipe.get("visualGraph") or {}).get("panelLayer") or {}
    return panel.get("primitive"), (panel.get("params") or {}).get("color")


def _border(page, cue_id="a"):
    cue = page.session._cue_lookup[cue_id]
    return resolve_cue_visual(page.session.project, cue).style.border_style


def _rich_shadow(page):
    page._updating_style_ui = True
    try:
        page.style_shadow_opacity.setValue(48)
        page.style_shadow_blur.setValue(3)
        page.style_shadow_offset_x.setValue(2)
        page.style_shadow_offset_y.setValue(2)
    finally:
        page._updating_style_ui = False
    page._apply_style()


def test_background_switch_commits_and_color_turns_background_back_on(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch)
    page._set_style_color(page.style_back_color, "#FFFF0000")
    assert _border(page) == 3 and page.style_background.isChecked()
    steps = page.undo_stack.count()

    page.style_background.click()  # switch off
    app.processEvents()
    assert _border(page) == 1
    assert page.undo_stack.count() == steps + 1
    assert not page.style_background.isChecked()

    page._set_style_color(page.style_back_color, "#FFFFC0CB")
    assert _border(page) == 3
    assert page.style_background.isChecked()
    assert resolve_cue_visual(page.session.project, page.session._cue_lookup["a"]).style.back_color == "#FFFFC0CB"
    _finish(page)


def test_graph_panel_follows_background_edits_after_rich_shadow(tmp_path, monkeypatch):
    # A rich shadow turns the style into a visual graph; its panel layer is
    # what LIVE and Remotion draw, so it must follow every background edit.
    app, page = _page(tmp_path, monkeypatch)
    page._set_style_color(page.style_back_color, "#FFFF0000")
    _rich_shadow(page)
    assert _panel(page) == ("ROUNDED_PANEL", "#FFFF0000")

    page._set_style_color(page.style_back_color, "#FFFFC0CB")
    assert _panel(page) == ("ROUNDED_PANEL", "#FFFFC0CB")

    page.style_background.click()
    app.processEvents()
    assert _panel(page)[0] == "NONE"

    page.style_background.click()
    app.processEvents()
    assert _panel(page) == ("ROUNDED_PANEL", "#FFFFC0CB")
    _finish(page)


def test_unrelated_edit_keeps_a_designed_panel(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch)
    _rich_shadow(page)
    cue = page.session._cue_lookup["a"]
    recipes = page.session.project.style_recipes
    graph = dict(recipes[cue.style_id]["visualGraph"])
    graph["panelLayer"] = {"id": "panel", "primitive": "COMIC_BURST",
                           "params": {"color": "#FF112233", "gradient": {"type": "linear-gradient"}}}
    recipes[cue.style_id] = dict(recipes[cue.style_id], visualGraph=graph)
    page._load_style_inspector()
    page._updating_style_ui = True
    try:
        page.style_font_size.setValue(60)
    finally:
        page._updating_style_ui = False
    page._apply_style()
    payload = page.session.project.style_recipes[page.session._cue_lookup["a"].style_id]
    assert payload["visualGraph"]["panelLayer"]["primitive"] == "COMIC_BURST"
    assert "gradient" in payload["visualGraph"]["panelLayer"]["params"]
    _finish(page)


def test_saved_stale_panel_renders_the_overridden_background(tmp_path, monkeypatch):
    # Projects saved before the fix keep a red panel although the cue's
    # explicit override says pink (the user's 未命名工程 36).
    app, page = _page(tmp_path, monkeypatch)
    page._set_style_color(page.style_back_color, "#FFFF0000")
    _rich_shadow(page)
    page._set_style_color(page.style_back_color, "#FFFFC0CB")
    cue = page.session._cue_lookup["a"]
    recipes = page.session.project.style_recipes
    graph = dict(recipes[cue.style_id]["visualGraph"])
    graph["panelLayer"] = {"id": "panel", "primitive": "ROUNDED_PANEL", "params": {"color": "#FFFF0000"}}
    recipes[cue.style_id] = dict(recipes[cue.style_id], visualGraph=graph)
    assert cue.appearance_override.get("back_color") == "#FFFFC0CB"
    assert _panel(page) == ("ROUNDED_PANEL", "#FFFFC0CB")
    _finish(page)


def test_apply_background_to_graph_keeps_shape_and_unchanged_gradient():
    graph = {"panelLayer": {"id": "panel", "primitive": "COMIC_BURST",
                            "params": {"color": "#CC111111", "gradient": {"type": "linear-gradient"}}}}
    same = apply_background_to_graph(graph, enabled=True, color="#CC111111")
    assert same["panelLayer"]["primitive"] == "COMIC_BURST"
    assert "gradient" in same["panelLayer"]["params"]

    off = apply_background_to_graph(graph, enabled=False, color="#CC111111")
    assert off["panelLayer"]["primitive"] == "NONE"
    back_on = apply_background_to_graph(off, enabled=True, color="#FF00FF00")
    assert back_on["panelLayer"]["primitive"] == "COMIC_BURST"
    assert back_on["panelLayer"]["params"]["color"] == "#FF00FF00"
    assert "gradient" not in back_on["panelLayer"]["params"]
    assert graph["panelLayer"]["primitive"] == "COMIC_BURST"  # input untouched


def _shown_style_tab(page, app):
    page.resize(1700, 1000)
    page.show()
    # The fixture's page starts on the project library; the editor (and with
    # it the style tab) is only laid out once it is the current layer.
    layers = getattr(page, "workspace_layers", None)
    if layers is not None:
        layers.setCurrentWidget(page.workspace_splitter)
    page.context_drawer.setCurrentIndex(1)
    for row in page._appearance_rows.values():
        row.set_expanded(False)
    page._appearance_rows["outline"].set_expanded(True)
    app.processEvents()
    widget = page.style_apply_geometry.parentWidget()
    while not isinstance(widget, QScrollArea):
        widget = widget.parentWidget()
    root = widget.widget()
    for header in root.findChildren(QToolButton, "styleSectionHeader"):
        if header.isVisibleTo(root):
            header.setChecked(True)
    app.processEvents()
    return lambda item: item.mapTo(root, QPoint(0, 0)).x()


def _plates(page):
    """The plates of the 样式 tab, row by row, left to right (2026-12-20, 工具面板 B)."""
    def plate(control):
        while not (control.property("tile") or control.property("styleTile")):
            control = control.parentWidget()
        return control
    rows = [[plate(page.style_scope)],
            [plate(page.style_preset), plate(page.style_layer), page.findChild(QToolButton, "styleTileMore")],
            [page.style_apply_mode],
            [plate(page.style_font)], [plate(page.style_font_latin)],
            [plate(page.style_font_size), plate(page.style_spacing)],
            [plate(page.style_bold)]]
    return rows + [[row.capsule] for row in page._appearance_rows.values()]


def _edges(page, rows):
    root = page.context_drawer
    left = {row[0].mapTo(root, QPoint(0, 0)).x() for row in rows}
    right = {row[-1].mapTo(root, QPoint(0, 0)).x() + row[-1].width() for row in rows}
    return left, right


def test_every_plate_of_the_style_tab_starts_and_ends_on_the_same_lines(tmp_path, monkeypatch):
    # 2026-12-20 (user, 工具面板 B): the caption is inside its plate, so no
    # column of captions leaves the rows with an empty left side.
    app, page = _page(tmp_path, monkeypatch)
    x = _shown_style_tab(page, app)
    rows = _plates(page)
    left, right = _edges(page, rows)
    assert len(left) == 1 and len(right) == 1, (left, right)
    assert all(not row.title_label.isVisibleTo(row) for row in page._appearance_rows.values())
    switches = (page.style_fill_switch, page.style_outline_switch, page.style_background,
                page.style_shadow_switch, page.style_glow)
    assert not page.style_shadow_switch.isHidden()
    assert len({x(switch) for switch in switches}) == 1
    assert all(page._appearance_rows[name].capsule.isAncestorOf(switch)
               for name, switch in zip(("fill", "outline", "background", "shadow", "glow"), switches))
    checks = [box for box in page.findChildren(QCheckBox)
              if box.isVisibleTo(page) and box.text() and page.context_drawer.isAncestorOf(box)]
    assert {box.objectName() for box in checks} <= {"styleInlineCheck"}
    _finish(page)


def test_the_plate_writes_the_name_of_its_property_in_the_interface_language(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch)
    _shown_style_tab(page, app)
    row = page._appearance_rows["background"]
    assert page.style_back_button._ink_name() == row.title_label.text()
    row.title_label.setText("Background")
    assert page.style_back_button._ink_name() == "Background"
    _finish(page)


def test_preset_combo_ends_a_long_name_in_an_ellipsis(tmp_path, monkeypatch):
    from twobyteasr.caption_style.studio_style_widgets import ElidedComboBox

    app, page = _page(tmp_path, monkeypatch)
    assert isinstance(page.style_preset, ElidedComboBox)
    combo = ElidedComboBox()
    combo.addItem("2Byte 默认 · 已修改 · 一个很长很长的预设名字")
    combo.resize(120, 34)
    combo.show()
    app.processEvents()
    shown = combo.displayed_text()
    assert shown.endswith("…") and len(shown) < len(combo.currentText())
    combo.resize(900, 34)
    app.processEvents()
    assert combo.displayed_text() == combo.currentText()
    combo.grab()  # paints through the elided label without errors
    combo.deleteLater()
    _finish(page)


def test_plates_fill_the_panel_at_every_width(tmp_path, monkeypatch):
    # prepare_controls() caps combos at 360 px; the font row then stood in the
    # middle of a panel wider than ~480 px.
    from PySide6.QtWidgets import QSplitter

    app, page = _page(tmp_path, monkeypatch)
    _shown_style_tab(page, app)
    splitter = page.context_drawer.parentWidget()
    while not isinstance(splitter, QSplitter):
        splitter = splitter.parentWidget()
    page.resize(2400, 1000)
    app.processEvents()
    for width in (440, 560, 640):
        splitter.setSizes([320, 2400 - 320 - width, width])
        app.processEvents()
        app.processEvents()
        left, right = _edges(page, _plates(page))
        assert len(left) == 1 and len(right) == 1, (width, left, right)
    _finish(page)


def test_appearance_rows_are_colour_wells_without_captions(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QLabel

    app, page = _page(tmp_path, monkeypatch)
    x = _shown_style_tab(page, app)
    # 2026-11-11 (user): the rows are wide wells filled with their colour and
    # naming it. 2026-11-12: 阴影 too. 2026-11-13: the colour is ink on the
    # row's capsule; the shadow's opacity is the number in its capsule.
    wells = [getattr(page, name) for name in ("style_fill_swatch", "style_outline_swatch",
                                               "style_back_swatch", "style_shadow_swatch", "style_glow_swatch")]
    for well in wells:
        assert well.width() >= 2 * well.height(), well.size()
    assert not page._appearance_rows["shadow"].inline_summary.isVisible()
    page._set_style_color(page.style_outline_color, "#FF112233")
    app.processEvents()
    assert page.style_outline_button.value_text() == "#112233"
    assert page.style_outline_button.value_ink().lightness() > 200  # light text on a dark colour
    page._set_style_color(page.style_outline_color, "#FFFFEE88")
    assert page.style_outline_button.value_ink().lightness() < 80
    # A row with more to set ends its capsule with the same round button.
    rows = page._appearance_rows
    more = [rows[name].chevron for name in ("fill", "outline", "shadow")]
    assert len({x(chevron) for chevron in more}) == 1
    assert {(chevron.width(), chevron.height()) for chevron in more} == {(26, 26)}
    assert rows["background"].chevron.isHidden() and rows["glow"].chevron.isHidden()
    # The last control of every row is its switch, and they end on one line.
    def end(row):
        assert not row.trailing.isHidden()
        return row.trailing.mapTo(row, row.trailing.rect().topRight()).x()
    assert len({end(row) for row in rows.values()}) == 1
    assert rows["fill"].chevron.text() == rows["shadow"].chevron.text()  # the same word, no pencil
    # 套用预设: two buttons, one of them always on.
    assert page.style_apply_style_only.isChecked() and not page.style_apply_geometry.isChecked()
    page.style_apply_geometry.click()
    assert page.style_apply_geometry.isChecked() and not page.style_apply_style_only.isChecked()
    page.style_apply_style_only.click()
    assert page.style_apply_style_only.isChecked() and not page.style_apply_geometry.isChecked()
    page.style_apply_style_only.click()
    assert page.style_apply_style_only.isChecked()
    texts = {label.text() for row in page._appearance_rows.values() for label in row.findChildren(QLabel)
             if label.isVisibleTo(row)}
    assert not texts & {"宽度", "半径", "方向", "透明"}
    assert not page.style_preview.isVisibleTo(page)
    assert page.style_background.objectName() == "styleSwitch"
    _finish(page)


def test_active_rows_show_their_color_in_the_well_without_a_row_fade(tmp_path, monkeypatch):
    # 2026-11-12 (user): the colour lives in the row's well; the right-edge
    # fade behind the controls (2026-10-18) read as a grey band and is gone.
    app, page = _page(tmp_path, monkeypatch)
    _shown_style_tab(page, app)
    rows = page._appearance_rows
    assert rows["fill"]._tint_colors  # the fill is always on
    assert not rows["background"]._tint_colors
    page._set_style_color(page.style_back_color, "#FFFF0000")
    app.processEvents()
    assert rows["background"]._tint_colors == ["#FFFF0000"]
    # Right of the switch the row is the plain plate again.
    image = rows["background"].grab().toImage()
    right = image.pixelColor(image.width() - 4, image.height() // 2)
    paper, _edge = ink_paper(theme_definition(theme_key()), page.style_back_button.ink_color())
    assert all(abs(a - b) <= 6 for a, b in zip(right.getRgb(), paper.getRgb()))
    # 2026-11-13: the colour is an ink wash, full strength in the pool at the left.
    well = page.style_back_swatch.grab().toImage()
    pool = well.pixelColor(5, well.height() // 2)
    assert pool.red() > 200 and pool.green() < 70
    page.style_background.click()
    app.processEvents()
    assert not rows["background"]._tint_colors
    _finish(page)


def test_new_font_family_drops_the_old_face_in_the_recipe(tmp_path, monkeypatch):
    from twobyteasr.projects.studio_project import default_style

    app, page = _page(tmp_path, monkeypatch)
    page.session.project.styles[0] = default_style()
    page._load_style_inspector()
    page._updating_style_ui = True
    try:
        page.style_shadow_opacity.setValue(48)
        page.style_shadow_blur.setValue(3)
    finally:
        page._updating_style_ui = False
    page._apply_style()
    page.style_font.commit_family("Microsoft YaHei UI")
    app.processEvents()
    cue = page.session._cue_lookup["a"]
    typography = page.session.project.style_recipes[cue.style_id]["typography"]
    assert typography["fontFamily"] == "Microsoft YaHei UI"
    assert typography["fontStyleName"] == "" and typography["fontWeight"] == 0
    _finish(page)


def test_missing_weight_message_names_the_face_in_use():
    from twobyteasr.caption_style.font_metadata import local_faces, resolve_local_face

    faces = [face for face in local_faces() if face.family == "Source Han Sans SC"]
    family = faces[0].aliases[0] if faces else "Source Han Sans SC"
    _face, reason = resolve_local_face(family, 950, "NoSuchStyle")
    assert "缺失" not in reason and "没有 NoSuchStyle 字重" in reason and "正在使用" in reason


def test_motion_category_filter_back_to_all_does_not_stack_tiles(tmp_path, monkeypatch):
    app, page = _page(tmp_path, monkeypatch)
    page.resize(1700, 1000)
    page.show()
    page.context_drawer.setCurrentIndex(page.motion_tab_index)
    app.processEvents()
    panel = page.motion_inspector
    stage = panel.stages[panel.tabs.currentIndex()]

    def overlapping():
        rects = [tile.geometry() for (s, _key), tile in panel.cards.items() if s == stage and tile.isVisible()]
        return sum(1 for i, a in enumerate(rects) for b in rects[i + 1:] if a.intersects(b))

    first = next(category for category in panel.chips[stage] if category != "all")
    panel.chips[stage][first].click()
    app.processEvents()
    panel.chips[stage]["all"].click()
    app.processEvents()
    assert overlapping() == 0
    assert panel.stack.height() >= panel.hosts[stage].sizeHint().height()
    _finish(page)
