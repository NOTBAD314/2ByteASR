"""Real-window look at 智能听校 in four interface languages.

Runs only for ``TWOBYTEASR_ACCEPTANCE_SCENARIO=listen-languages`` (isolated data, started by
``scripts/verify_listen_languages_headed.py``). For 简体中文, 繁體中文, English and 日本語 it switches the
interface language the way the settings page does, enters the mode on a real recording's project,
opens the details, the options, the list's menu, the 「修改」 editor, the key settings and the personal
learning panel, takes a picture of each, and reads every piece of text the widgets hold.

It reports, per language: interface text still in the source language (a string that is a key of
the translation tables, or Simplified characters left in 繁體中文), text wider than the widget that
shows it, and text the widget itself shortened (with the whole sentence on hover). Caption text is the recording's and is not counted.
Rows of the list are painted, not widgets: their sentences are taken from the same functions the
painter uses. A picture is still the only proof of how a row looks.

The pointer is not moved and the workbench volume is zero.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

LANGUAGES = ('zh', 'zh-Hant', 'en', 'ja')


def start(window, output: Path):
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QLineEdit, QScrollArea
    app = QApplication.instance()
    output.mkdir(parents=True, exist_ok=True)
    spec = json.loads((output / 'cases.json').read_text('utf-8'))
    result = dict(steps=[], errors=[], passed=False, pid=os.getpid(), frozen=bool(getattr(sys, 'frozen', False)),
                  shots=[], languages={})
    page = None

    def write():
        (output / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str), 'utf-8')

    def settle(ms=300, until=None):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.002)
        return until() if until is not None else True

    def note(name, ok, **facts):
        result['steps'].append(dict(name=name, ok=bool(ok), **facts))
        write()

    def shot(name, widget=None):
        settle(350)
        (widget or window).grab().save(str(output / f'{name}.png'))
        result['shots'].append(name)

    def studio():
        return window.built_page('studio')

    def open_project(path, wait=120000):
        window.open_studio_project(str(path))
        return settle(wait, until=lambda: studio() is not None and studio().project is not None and studio().isVisible()
                      and not window._studio_loading_session.active and studio()._readiness.ready
                      and Path(str(studio().project_path or '')).name == Path(str(path)).name)

    def control():
        return page._listen_check()

    def view():
        return control().panel.view

    def cjk(text):
        return any('\u4e00' <= char <= '\u9fff' for char in text)

    def kana(text):
        return any('\u3040' <= char <= '\u30ff' for char in text)

    def texts_of(root, where):
        """Every visible piece of text a widget under ``root`` holds, with whether it fits."""
        found = []
        widgets = [root]
        for kind in (QLabel, QAbstractButton, QComboBox):
            widgets += root.findChildren(kind)
        for widget in widgets:
            if not widget.isVisible() or isinstance(widget, QLineEdit):
                continue
            if isinstance(widget, QComboBox):
                values = [widget.itemText(i) for i in range(widget.count())]
            elif isinstance(widget, (QLabel, QAbstractButton)):
                values = [widget.text()]
            else:
                continue
            for value in values:
                value = str(value or '')
                if not value.strip():
                    continue
                plain = value
                if '<' in value and '>' in value:
                    from PySide6.QtGui import QTextDocument
                    document = QTextDocument()
                    document.setHtml(value)
                    plain = document.toPlainText()
                row = dict(where=where, widget=type(widget).__name__, name=widget.objectName(), text=plain[:400])
                wraps = isinstance(widget, QLabel) and widget.wordWrap()
                if not wraps and not isinstance(widget, QComboBox) and '\n' not in plain:
                    need = widget.fontMetrics().horizontalAdvance(plain)
                    room = widget.contentsRect().width()
                    if isinstance(widget, QAbstractButton):
                        room -= 2 + (widget.iconSize().width()+4 if not widget.icon().isNull() else 0)
                    if need > room + 4:
                        # A label that shortens itself and gives the whole sentence on hover is not clipped.
                        self_shortening = type(widget).__name__ == 'ElidedLabel' and widget.toolTip() == plain
                        row['shortened_with_hover' if self_shortening else 'too_wide'] = dict(need=need, room=room)
                full = widget.property('full_text') or widget.toolTip()
                if plain.endswith('…') and isinstance(full, str) and full and not full.endswith('…') and len(full) > len(plain):
                    row['shortened_from'] = full[:400]
                tip = widget.toolTip()
                if tip:
                    row['tooltip'] = tip[:300]
                found.append(row)
        return found

    def menu_texts(menu, where):
        return [dict(where=where, widget='QAction', name='', text=action.text()) for action in menu.actions()
                if action.text()]

    def judge(language, rows, captions):
        """Which of these texts are interface text left in the wrong language."""
        from .. import i18n
        source_keys = set(i18n.language_table('en')) | set(i18n.language_table('ja'))
        try:
            chars = json.loads((i18n.LOCALE_DIR / 'zh-Hant-chars.json').read_text('utf-8'))
        except (OSError, ValueError):
            chars = {}
        simplified = {key for key, value in chars.items() if key != value}

        quoted = re.compile('「[^」]*」|“[^”]*”')

        def is_caption(text):
            return any(part and part in captions for part in (text, text.strip('「」“”"\' 。，')))

        def own_words(text):
            """The sentence without what it quotes from the recording and without caption lines."""
            return '\n'.join(line for line in quoted.sub('', text).splitlines() if line.strip() not in captions)

        problems = []
        for row in rows:
            for field in ('text', 'tooltip'):
                value = row.get(field) or ''
                if not value or is_caption(value):
                    continue
                if language == 'en' and cjk(own_words(value)):
                    problems.append(dict(row, field=field, problem='Chinese text in the English interface'))
                elif language == 'ja' and value in source_keys and cjk(value) and not kana(value) \
                        and value not in i18n.language_table('ja'):
                    problems.append(dict(row, field=field, problem='a source sentence shown as it is in the Japanese interface'))
                elif language == 'zh-Hant':
                    left = sorted({char for char in value if char in simplified})
                    if left and value in source_keys | set(i18n.language_table('zh-Hant')):
                        problems.append(dict(row, field=field, problem='Simplified characters left: ' + ''.join(left)))
        return problems

    def look(language, index):
        from .. import i18n
        from ..studio import shortcut_registry as registry
        from ..studio.studio_shortcuts import ShortcutSettingsPanel
        from ..glossary.listen_learning_ui import PersonalPanel
        tag = f'{index:02d}-{language}'
        i18n.save_language(language)
        settle(1500)
        own = control()
        if not page._listen_mode:
            page.listen_entry_chip.click()
            settle(700)
        # From the second language on the mode stays open across the switch, as it does for a user
        # who changes the language in the settings: what it shows must follow without re-entering.
        window.activateWindow()
        view().setFocus()
        settle(200)
        captions = {cue.text for cue in page.project.cues}
        rows = []
        model = own.panel.model
        # a caption item that takes every decision, so the whole button row shows
        target = next((row for row in range(model.rowCount()) if model.item(row).get('cue_id')
                       and model.item(row)['state'] == 'open'), 0)
        index_of = model.index(target)
        view().scrollTo(index_of)
        QTest.mouseClick(view().viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         view().visualRect(index_of).center())
        settle(900)
        own.player.stop() if hasattr(own.player, 'stop') else None
        rows += texts_of(own.panel, 'list panel') + texts_of(own.frame, 'strip')
        rows += texts_of(page.listen_entry_chip.parentWidget(), 'caption filter row')
        # the painted rows: the same sentences the painter asks for
        from ..studio import listen_check_widgets as widgets
        painted = []
        for row in range(min(model.rowCount(), 60)):
            item = model.item(row)
            for name in ('suggestion_text', 'state_text', 'tr_reason'):
                function = getattr(widgets, name, None)
                if function is None:
                    continue
                try:
                    value = function(item)
                except Exception:  # noqa: BLE001
                    continue
                if isinstance(value, str) and value:
                    painted.append(dict(where='painted row', widget=name, name=item['kind'], text=value[:300]))
        rows += painted
        shot(f'{tag}-a-list-and-strip')
        # details
        own.strip.details_button.click()
        settle(500)
        rows += texts_of(own.strip.details_scroll, 'details')
        shot(f'{tag}-b-details')
        own.strip.details_button.click()
        settle(200)
        # options menu and the list's menu
        menu = own.options_menu()
        menu.popup(own.strip.options_button.mapToGlobal(QPoint(0, own.strip.options_button.height()+2)))
        settle(400)
        menu.grab().save(str(output / f'{tag}-c-options-menu.png'))
        result['shots'].append(f'{tag}-c-options-menu')
        rows += menu_texts(menu, 'options menu')
        menu.close()
        more = own.panel.more_menu()
        more.popup(own.panel.more.mapToGlobal(QPoint(0, own.panel.more.height()+4)))
        settle(400)
        more.grab().save(str(output / f'{tag}-d-list-menu.png'))
        result['shots'].append(f'{tag}-d-list-menu')
        rows += menu_texts(more, 'list menu')
        more.close()
        settle(200)
        # the 「修改」 editor
        view().setFocus()
        QTest.keyClick(view(), Qt.Key.Key_D)
        editor = own.strip.editor
        opened = settle(1500, until=lambda: editor.isVisible())
        if opened:
            rows += texts_of(editor, 'correction editor')
            shot(f'{tag}-e-editor')
            QTest.keyClick(editor.input, Qt.Key.Key_Escape)
            settle(400)
        view().setFocus()
        # key settings
        keys_panel = ShortcutSettingsPanel(page._shortcut_values, None)
        keys_panel.resize(640, 780)
        keys_panel.show()
        wanted = [i18n.translate(action.label, language) for action in registry.ACTIONS if action.scope == 'studio.listen']
        listed = lambda: {label.text() for label in keys_panel.findChildren(QLabel)}  # noqa: E731
        settle(8000, until=lambda: all(any(name in text for text in listed()) for name in wanted))
        first = next((label for label in keys_panel.findChildren(QLabel) if wanted and wanted[0] in label.text()), None)
        area = keys_panel.findChild(QScrollArea)
        if first is not None and area is not None:
            area.verticalScrollBar().setValue(max(0, first.mapTo(area.widget(), QPoint(0, 0)).y()-70))
        settle(500)
        key_rows = [row for row in texts_of(keys_panel, 'key settings')
                    if any(name in row['text'] for name in wanted) or row.get('too_wide')]
        rows += key_rows
        keys_panel.grab().save(str(output / f'{tag}-f-key-settings.png'))
        result['shots'].append(f'{tag}-f-key-settings')
        listed_all = all(any(name in text for text in listed()) for name in wanted)
        keys_panel.close()
        keys_panel.deleteLater()
        # the personal learning panel (its own store in the isolated folder)
        personal = PersonalPanel(None)
        personal.resize(760, 620)
        personal.show()
        i18n.apply_ui_language(personal, language)
        settle(900)
        rows += texts_of(personal, 'personal learning panel')
        personal.grab().save(str(output / f'{tag}-g-personal-panel.png'))
        result['shots'].append(f'{tag}-g-personal-panel')
        personal.close()
        personal.deleteLater()
        settle(200)
        problems = judge(language, rows, captions)
        too_wide = [row for row in rows if row.get('too_wide')]
        shortened = [row for row in rows if row.get('shortened_from') or row.get('shortened_with_hover')]
        result['languages'][language] = dict(texts=len(rows), wrong_language=problems, too_wide=too_wide,
                                             shortened=shortened, key_commands_listed=listed_all, all_texts=rows)
        note(f'{language}: the mode, its menus, editor, keys and personal panel were shown and read',
             opened and listed_all and len(rows) > 30, texts=len(rows), wrong_language=len(problems),
             too_wide=len(too_wide), shortened=len(shortened))
        note(f'{language}: no interface text is left in another language', not problems,
             examples=[dict(where=p['where'], text=p[p['field']][:80], problem=p['problem']) for p in problems[:12]])
        note(f'{language}: no text is wider than its widget', not too_wide,
             examples=[dict(where=p['where'], widget=p['widget'], text=p['text'][:60], **p['too_wide']) for p in too_wide[:12]])

    def walk():
        nonlocal page
        from ..design.theme_manager import apply_theme
        from .. import i18n
        window.showNormal()
        window.resize(*spec.get('window', (1600, 900)))
        window.raise_()
        settle(1500)
        if not open_project(spec['project']):
            raise RuntimeError('the project did not open')
        page = studio()
        page.volume_slider.setValue(0)
        apply_theme(spec.get('theme', 'plum'), app)
        settle(2000)
        was = i18n.current_language()
        try:
            for index, language in enumerate(spec.get('languages') or LANGUAGES, 1):
                look(language, index)
        finally:
            i18n.save_language(was)

    def run_all():
        try:
            walk()
        except Exception:  # noqa: BLE001
            result['errors'].append(traceback.format_exc())
            try:
                window.grab().save(str(output / 'failure.png'))
            except Exception:  # noqa: BLE001
                pass
        if page is not None:
            try:
                page.undo_stack.setClean()
            except Exception:  # noqa: BLE001
                pass
        # Seeing every screen is what must pass; findings about text are listed, not hidden.
        result['passed'] = bool(result['steps']) and not result['errors'] and all(
            step['ok'] for step in result['steps'] if 'were shown and read' in step['name'])
        result['findings'] = sum(not step['ok'] for step in result['steps'])
        write()
        window.close()
        QTimer.singleShot(500, app.quit)

    def shutdown():
        result['gui_shutdown'] = True
        write()

    app.aboutToQuit.connect(shutdown)
    QTimer.singleShot(3000, run_all)
