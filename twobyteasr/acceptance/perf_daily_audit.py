"""Exercise the local daily using the normal window and an isolated fixture."""
from pathlib import Path
import json
import os


def run(window, output, check, wait_for):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QFontInfo
    from PySide6.QtTest import QTest
    from ..design.theme_manager import apply_theme
    from ..exports.studio_export_ui import SubtitleExportDialog
    from ..glossary.literal_automaton import LiteralAutomaton
    from ..projects.document_read import read_records_only
    from ..projects.timing_journal import _encode
    from ..timeline.studio_clip_edit import ripple_ranges_command
    from ..test_isolation import require_isolated_paths

    require_isolated_paths("performance daily")
    path = Path(os.environ["TWOBYTEASR_STARTUP_PROJECT"]).resolve()
    check("isolated fixture", path.is_file() and path.parent == output.resolve())
    legacy = window.legacy
    check("isolated glossary", Path(legacy.LEARNED_TERMS_PATH).resolve().is_relative_to(output))
    theme = os.environ.get("TWOBYTEASR_PERF_AUDIT_THEME", "grape")
    apply_theme(theme)
    window.showNormal()
    window.resize(1440, 900)
    window._return_to_settings()
    yield from wait_for(lambda: window.isVisible() and window.add_glossary_button.isVisible(), "home")
    check("home paints", window.grab().save(str(output/"home.png")))

    matcher = LiteralAutomaton(("紫藤",))
    check("literal matching backend", [(m.start(),m.end()) for m in matcher.finditer("一株紫藤")] == [(2,4)], matcher.backend)
    check("journal JSON backend", json.loads(_encode({"词": 1})) == {"词": 1}, _encode.__module__)

    identity = legacy.create_learned_content("日常实窗验收词库", create_new=True)
    legacy.RUNTIME_SETTINGS.setdefault("glossary", {})["enabled_glossary_ids"] = [identity]
    window.terms.setChecked(True)
    window._save_glossary_settings()
    yield from wait_for(lambda: "0" in window.term_state_label.text()
                        and window._home_term_feedback.empty == 1, "empty glossary feedback")
    check("pre-recognition empty count",window._home_term_feedback.effective == 0,
          window.term_state_label.text())
    legacy.add_learned_mapping(identity, "紫滕", "紫藤", origin="手动")
    window._refresh_glossary_chips()
    yield from wait_for(lambda: "1" in window.term_state_label.text()
                        and window._home_term_feedback.effective == 1, "recognition term count")
    check("pre-recognition usable count", window.term_state_label.isVisible(), window.term_state_label.text())
    window.settings_scroll.ensureWidgetVisible(window.add_glossary_button)
    window.add_glossary_button.click()
    yield from wait_for(lambda: window.term_library_page.page_settled(), "glossary opens")
    library = window.term_library_page.library
    row = next(i for i in range(library.game_list.count())
               if library.game_list.item(i).data(Qt.UserRole+1) == identity)
    library.game_list.setCurrentRow(row)
    library.search.setText("紫藤")
    model = library._term_model
    yield from wait_for(lambda: model.rowCount()==1 and model.data_for_row(0)["target"]=="紫藤", "search hits saved word")
    check("glossary search", library.listing.isVisible() and library.listing.isEnabled(), model.data_for_row(0)["target"])
    check("glossary paints", window.grab().save(str(output/"glossary.png")))
    library.term_editor.setText("路标")
    library.term_alias_editor.setText("路表")
    library.add_single_term()
    library.search.setText("路标")
    yield from wait_for(lambda: model.rowCount()==1 and model.data_for_row(0)["target"]=="路标", "edited term readback")
    check("edited word persisted", any(r["to"]=="路标" for r in legacy.learned_mappings_for_game(identity)))
    window._return_to_settings()

    window.open_studio_project(str(path), source="daily_window_check")
    def editor_ready():
        p = window.built_page("studio")
        return p is not None and p.project is not None and p.timeline.isVisible() and p.cue_more_button.isVisible() and (
            window.childAt(p.cue_more_button.mapTo(window,p.cue_more_button.rect().center())) is p.cue_more_button)
    yield from wait_for(editor_ready, "editable Studio window")
    page = window.built_page("studio")
    slider, button = page.timeline_zoom_slider, page.cue_more_button
    point = slider.mapTo(window,slider.rect().center())
    check("zoom and toolbar", slider.isVisible() and window.childAt(point) is slider
          and not button.icon().isNull() and bool(button.toolTip()) and bool(QFontInfo(button.font()).family()),
          dict(geometry=slider.geometry().getRect(),tooltip=button.toolTip(),font=QFontInfo(button.font()).family()))
    check("editor paints", window.grab().save(str(output/"editor.png")))
    menu = button.menu()
    pos = button.mapTo(window,button.rect().center())
    QTest.mousePress(window.windowHandle(),Qt.LeftButton,pos=pos)
    check("press waits for release", not menu.isVisible())
    QTest.mouseRelease(window.windowHandle(),Qt.LeftButton,pos=pos)
    yield from wait_for(menu.isVisible,"menu opens on release")
    action = next(a for a in menu.actions() if a.menu())
    fired = []
    menu.triggered.connect(lambda a: fired.append(a.text()))
    QTest.mouseMove(menu.windowHandle(),menu.actionGeometry(action).center())
    yield from wait_for(action.menu().isVisible,"hovered submenu")
    check("menu paints", menu.grab().save(str(output/"menu.png")))
    QTest.keyClick(action.menu().windowHandle(),Qt.Key_Escape)
    check("submenu escape preserves parent", menu.isVisible() and not action.menu().isVisible())
    QTest.mouseClick(menu.windowHandle(),Qt.LeftButton,pos=menu.mapFromGlobal(button.mapToGlobal(button.rect().center())))
    check("owner closes without triggering an action", not menu.isVisible() and not fired)

    project = page.project
    def rows(p):
        return [(c.id,c.start_ms,c.end_ms,c.text,c.speaker_id) for c in read_records_only(p)]
    check("opened managed timeline",vars(project).get("_caption_revision") is not None)
    before = rows(project)
    cmd = ripple_ranges_command(project,[(1000,2000)],page=page)
    page.undo_stack.push(cmd)
    edited = rows(project)
    expected = [(key, start-(1000 if start>=2000 else 0), end-(1000 if start>=2000 else 0), text, speaker)
                for key,start,end,text,speaker in before if key!="cut"]
    check("ripple deletes and shifts", edited==expected and edited[1][1]==1600, len(edited))
    page.undo_stack.undo()
    check("undo restores fields", rows(project)==before)
    page.undo_stack.redo()
    check("redo restores fields", rows(project)==edited)
    done = []
    page.project_controller.save(on_finished=lambda target,error:done.append(error),message_box_fn=lambda *_:None)
    yield from wait_for(lambda: bool(done),"formal save")
    disk = json.loads(path.read_bytes())
    check("formal save persists revision", done==[None] and [(c["id"],c["start_ms"]) for c in disk["cues"]]==[(r[0],r[1]) for r in edited])
    owner = vars(project)["_formal_owner"]
    check("edit/save retained ownership", owner.cue_borrows==0, dict(cue_borrows=owner.cue_borrows,legacy=owner.legacy))
    page.show_project_hub(skip_dirty_guard=True)
    yield from wait_for(lambda: page.project is None, "project closed")
    # The hub can park the same clean document. This isolated check requires
    # an actual disk deserialization, not a hit in either Studio reader cache.
    from ..projects.project_read_cache import clear
    clear()
    window.open_studio_project(str(path),source="daily_window_reopen")
    yield from wait_for(lambda: editor_ready() and page.project is not project,"reopen saved revision")
    check("reopened fields", rows(page.project)==edited)

    dialog = SubtitleExportDialog(page.project,path,parent=window,export_on_accept=True)
    dialog.show()
    for fmt,box in dialog.format_checks.items():
        box.setChecked(fmt in {"txt","srt"})
    for layer,box in dialog.language_checks.items():
        box.setChecked(layer=="bilingual")
    dialog.text_options.labels.setChecked(True)
    preview = dialog.text_options.preview.text()
    check("chronological manuscript preview", preview.startswith("甲：") and "\n乙：" in preview, preview)
    QTest.mouseClick(dialog.export_button,Qt.LeftButton)
    yield from wait_for(lambda: bool(dialog.artifacts) or not dialog.warning.isHidden(), "subtitle export readback")
    check("artifacts delivered", bool(dialog.artifacts),dialog.warning.text())
    files = [Path(a.path).resolve() for a in dialog.artifacts]
    check("isolated export paths", all(f.is_relative_to(output) for f in files))
    txt = next(f for f in files if f.suffix==".txt")
    bilingual = next(f for f in files if f.name.endswith(".bilingual.srt"))
    text,subs = txt.read_text("utf-8-sig").rstrip("\n"), bilingual.read_text("utf-8-sig")
    lines = text.splitlines()
    check("ordered speaker TXT",len(lines)==len(edited) and "\n".join(lines[:2])==preview and
          all(line.startswith(("甲" if cue[4]=="S0" else "乙")+"：") and cue[3] in line
              for line,cue in zip(lines,edited)), dict(rows=len(lines),first_two=preview))
    check("bilingual SRT", all(t in subs for t in ("起点","终点","Start","Finish")), bilingual.name)
    owner=vars(page.project)["_formal_owner"]
    check("export retained ownership",owner.cue_borrows==0 and not owner.legacy,
          dict(cue_borrows=owner.cue_borrows,legacy=owner.legacy))
    dialog.accept()
