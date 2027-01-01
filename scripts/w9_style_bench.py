"""W9: W2's Home interaction, on a private Windows desktop. One fresh process per run.

Example (from the worktree, using the main venv):
    python -B scripts/w9_style_bench.py --output ../opt-w9-evidence/style/home-A1
    python -B scripts/w9_style_bench.py --output ../opt-w9-evidence/style/home-B1 --native
Run the same script by absolute path from the original checkout for the baseline.
Add --extra 32 on both sides to include a hidden page of real push buttons.
Add --keys to exercise real Ctrl shortcuts and open AI settings after a switch.
Add --startup-fonts to follow the desktop's font order instead of W2's order.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from time import perf_counter
import traceback
import uuid

ROOT = Path.cwd().resolve()
sys.path.insert(0, str(ROOT))
from scripts.w2_ui_bench import capture, load, summary, wait


def controls(app, home):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import (
        QCheckBox, QComboBox, QFrame, QGridLayout, QGroupBox, QLabel, QLineEdit, QMenu, QPushButton,
        QScrollBar, QSlider, QTabBar, QVBoxLayout, QWidget,
    )
    from twobyteasr.design import theme_manager

    sample = QWidget()
    sample.resize(780, 540)
    layout = QVBoxLayout(sample)
    layout.setContentsMargins(24, 24, 24, 24)
    layout.setSpacing(16)
    tabs = QTabBar()
    for title in ('字幕', '轨道', '标记'):
        tabs.addTab(title)
    tabs.setCurrentIndex(1)
    layout.addWidget(tabs)
    box = QGroupBox('文字与时间轴')
    grid = QGridLayout(box)
    grid.setContentsMargins(20, 40, 20, 18)
    grid.setSpacing(14)
    grid.addWidget(QLabel('显示语言'), 0, 0)
    combo = QComboBox()
    combo.addItems(['简体中文', '繁體中文', 'English'])
    grid.addWidget(combo, 0, 1)
    field = QLineEdit('00:01:24.250')
    grid.addWidget(field, 0, 2)
    check = QCheckBox('显示波形')
    check.setChecked(True)
    grid.addWidget(check, 1, 0)
    toggle = QCheckBox('启用吸附')
    toggle.setObjectName('switch')
    toggle.setChecked(True)
    grid.addWidget(toggle, 1, 1)
    grid.addWidget(QCheckBox('循环播放'), 1, 2)
    grid.addWidget(QLabel('轨道高度'), 2, 0)
    slider = QSlider(Qt.Horizontal)
    slider.setValue(62)
    grid.addWidget(slider, 2, 1, 1, 2)
    bar = QScrollBar(Qt.Horizontal)
    bar.setPageStep(35)
    bar.setValue(23)
    grid.addWidget(bar, 3, 0, 1, 3)
    layout.addWidget(box)
    line = QFrame()
    line.setFrameShape(QFrame.HLine)
    layout.addWidget(line)
    card = QFrame()
    card.setObjectName('settingTile')
    actions = QGridLayout(card)
    actions.setContentsMargins(24, 18, 24, 18)
    actions.setSpacing(12)
    for i, (name, title) in enumerate((('primary', '保存更改'), ('outline', '取消'), ('studioButton', '已选中'),
                                       ('studioButton', '不可用'))):
        button = QPushButton(title)
        button.setObjectName(name)
        button.setEnabled(i != 3)
        if i == 2:
            button.setCheckable(True)
            button.setChecked(True)
        actions.addWidget(button, 0, i)
    layout.addWidget(card)
    menu = QMenu(sample)
    menu.addAction('上一句\t↑')
    active = menu.addAction('下一句\t↓')
    menu.addSeparator()
    menu.addAction('显示时间码').setCheckable(True)
    menu.actions()[-1].setChecked(True)
    menu.addAction('隐藏轨道').setEnabled(False)
    menu.addMenu('更多选项').addAction('选项')
    sample.move(80, 80)
    sample.show()
    shots = {}
    try:
        for key in ('warm', 'slate'):
            theme_manager.apply_theme(key, app)
            field.setFocus()
            field.selectAll()
            QTest.qWait(120)
            shots[key] = capture(sample, home, f'controls-{key}')
            menu.popup(sample.mapToGlobal(field.pos()) + field.rect().bottomLeft())
            menu.setActiveAction(active)
            QTest.qWait(90)
            shots['menu-' + key] = capture(menu, home, f'menu-{key}')
            menu.hide()
    finally:
        sample.close()
    return shots


def run(home, result, args):
    from scripts import unified_sandbox
    unified_sandbox.install(home)
    import subtitle_core
    from PySide6.QtCore import QSettings, Qt, qVersion
    from PySide6.QtGui import QPalette, QColor
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget, QPushButton
    from twobyteasr.app import ui, ui_zoom
    from twobyteasr.design import theme_manager, theme_scopes
    from twobyteasr.test_isolation import require_isolated_paths
    import psutil

    require_isolated_paths('W9-style')
    app = QApplication([])
    assert app.platformName() == 'windows'
    assert Path(QSettings('2ByteASR', '2ByteASR').fileName()).resolve().is_relative_to(home)
    if args.startup_fonts:
        from twobyteasr.design import icon_fonts, typography
        from twobyteasr.design.loading_font import loading_font
        icon_fonts.install()
        theme_manager.apply_theme('grape', app)
        ui._register_bundled_fonts()
        loading_font()
        typography.install_application_fonts(app)
        fonts = {'body': app.font(), **{k: app.font(k) for k in typography.CONTENT_WIDGET_CLASSES}}
        result['fonts'] = {k: dict(px=v.pixelSize(), pt=v.pointSizeF(), families=v.families()) for k, v in fonts.items()}
        if args.native:
            assert all(font.pixelSize() == 14 for font in fonts.values())
            assert fonts['body'].families()[0] == typography.UI_FONT_FAMILIES[0]
            assert fonts['QLineEdit'].families()[0] == typography.CONTENT_FONT_FAMILIES[0]
    else:
        ui._register_bundled_fonts()
        app.setFont(ui._app_font())
        theme_manager.apply_theme('grape', app)
    result.update(platform=app.platformName(), qt=qVersion(), load_before=load(), python=sys.version)
    window = ui.MainWindow([], subtitle_core, object(), None)
    try:
        if args.extra:
            page = QWidget(window)
            page.hide()
            for index in range(args.extra):
                QPushButton(f'设置项 {index + 1}', page)
        window._ui_zoom = ui_zoom.install(app, window)
        theme_scopes.refresh(window)
        window.setGeometry(40, 40, 1440, 900)
        window.show()
        window.raise_()
        window.activateWindow()
        QTest.qWait(600)
        assert bool(getattr(app, '_native_style', None)) == args.native
        widgets = window.findChildren(QWidget)
        result.update(widgets=len(widgets), visible=sum(w.isVisible() for w in widgets),
                      root_sheet_chars=len(window.styleSheet()), dpr=window.devicePixelRatioF(),
                      rss=psutil.Process().memory_info().rss, screens=dict(initial=capture(window, home, 'home')))
        if args.extra:
            assert result['widgets'] >= 1300
        if args.native:
            assert not window.styleSheet()
        if args.extra:
            result['initial_ink'] = page.palette().color(QPalette.ButtonText).name()
        result['geometry'] = {}
        result['settled'] = {}

        def geometry():
            return [
                [type(w).__name__, w.objectName(), *w.geometry().getRect(), w.font().pixelSize(), len(w.styleSheet())]
                for w in window.findChildren(QWidget) if w.isVisible()
            ]
        for kind, values in [('theme', ('warm', 'slate', 'grape')), ('zoom', (110, 120, 100))]:
            elapsed, gaps = [], []
            for value in values:
                start = perf_counter()
                if kind == 'theme':
                    theme_manager.request_theme(value, app)
                    wait(app, lambda: app._applied_theme_key == value and not app._theme_update_pending)
                    theme = theme_manager.theme_definition(value)
                    assert app.palette().color(QPalette.Window) == QColor(theme.app_background)
                else:
                    if args.keys:
                        QTest.keyClick(window, Qt.Key_Equal if value != 100 else Qt.Key_0, Qt.ControlModifier)
                    else:
                        window._ui_zoom.request(value)
                    wait(app, lambda: ui_zoom.zoom_percent() == value and window.property('_uiZoomApplied') == value)
                window.repaint()
                app.processEvents()
                elapsed.append((perf_counter()-start)*1000)
                assert window._theme_component_key[0] == app._applied_theme_key
                assert window._theme_component_key[2] == ui_zoom.zoom_percent()
                result['screens'][value] = capture(window, home, f'{kind}-{value}')
                result['geometry'][value] = geometry()
                until = perf_counter() + .55
                pauses = []
                while perf_counter() < until:
                    tick = perf_counter()
                    QTest.qWait(5)
                    pauses.append((perf_counter()-tick)*1000)
                gaps.append(max(pauses))
                after = geometry()
                result['settled'][value] = dict(
                    stable=after == result['geometry'][value],
                    sha256=capture(window, home, f'{kind}-{value}-settled'),
                    changed=[] if after == result['geometry'][value] else after,
                )
                print(kind, value, elapsed[-1], gaps[-1], flush=True)
            result[kind] = dict(ms=summary(elapsed), post_paint_gap_ms=summary(gaps))
        result['rss_after'] = psutil.Process().memory_info().rss
        result['load_after'] = load()
        if args.keys:
            QTest.keyClick(window, Qt.Key_Minus, Qt.ControlModifier)
            wait(app, lambda: ui_zoom.zoom_percent() == 90 and window.property('_uiZoomApplied') == 90, 10)
            QTest.qWait(300)
            result['screens']['minus'] = capture(window, home, 'zoom-minus')
            theme_manager.request_theme('slate', app)
            wait(app, lambda: app._applied_theme_key == 'slate' and not app._theme_update_pending, 10)
            QTest.qWait(300)
            result['screens']['slate90'] = capture(window, home, 'theme-zoom')
            assert window._theme_component_key[0] == 'slate' and window._theme_component_key[2] == 90
            start = perf_counter()
            dialog = window._prepare_ai_form_window()
            dialog.show()
            wait(app, lambda: dialog.isVisible() and window.ai_panel.isVisible())
            dialog.repaint()
            app.processEvents()
            result['ai_open_ms'] = (perf_counter() - start) * 1000
            result['screens']['ai_early'] = capture(dialog, home, 'borrowed-ai-first')
            QTest.qWait(450)
            result['screens']['ai'] = capture(dialog, home, 'borrowed-ai')
            assert dialog.property('_uiZoomApplied') == 90 and window.ai_panel.isVisible()
            dialog.reject()
            assert not dialog.isVisible()
            # The native close has to return activation before shortcuts work.
            window.raise_()
            window.activateWindow()
            window.setFocus()
            QTest.qWait(150)
            QTest.keyClick(window, Qt.Key_0, Qt.ControlModifier)
            wait(app, lambda: ui_zoom.zoom_percent() == 100, 10)
        if args.extra:
            # Charge deferred palette delivery to the real first Show. The
            # synthetic page has no layout, keep this out of the Home samples.
            theme_manager.request_theme('warm', app)
            wait(app, lambda: app._applied_theme_key == 'warm' and not app._theme_update_pending)
            page.setGeometry(window.contentsRect())
            page.raise_()
            app.processEvents()
            result['page_deferred'] = args.native and page in app.style().deferred
            result['hidden_ink'] = page.palette().color(QPalette.ButtonText).name()
            result['target_ink'] = app.palette().color(QPalette.ButtonText).name()
            assert result['target_ink'] != result['initial_ink']
            start = perf_counter()
            page.show()
            wait(app, page.isVisible)
            page.repaint()
            app.processEvents()
            result['page_reveal_ms'] = (perf_counter() - start) * 1000
            buttons = page.findChildren(QPushButton)
            assert len(buttons) == args.extra
            result['revealed_ink'] = page.palette().color(QPalette.ButtonText).name()
            if args.native:
                assert result['page_deferred'] and result['hidden_ink'] != result['revealed_ink']
                assert result['revealed_ink'] == result['target_ink']
                assert not page.testAttribute(Qt.WidgetAttribute.WA_SetPalette)
                assert all(b.palette().color(QPalette.ButtonText) == app.palette().color(QPalette.ButtonText)
                           for b in buttons)
            page.hide()
        window.hide()
        result['controls'] = controls(app, home)
    finally:
        window.close()
        QTest.qWait(250)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--extra', type=int, default=0)
    parser.add_argument('--native', action='store_true')
    parser.add_argument('--keys', action='store_true')
    parser.add_argument('--startup-fonts', action='store_true')
    parser.add_argument('--child', type=uuid.UUID)
    args = parser.parse_args()
    from scripts.unified_sandbox import BASE
    run_id = args.child or uuid.uuid4()
    home = BASE / 'opt-w9-style' / run_id.hex
    output = args.output.resolve()
    if ROOT.parent.name != 'tmp' or not output.is_relative_to(ROOT.parent.resolve()) or home.resolve() != home:
        raise ValueError('Use a new directory under checkout tmp')
    if not args.child:
        from scripts.isolated_windows_desktop import run_on_desktop
        output.mkdir(parents=True)
        home.mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(('TWOBYTE', '2BYTEASR_'))}
        env.update(TWOBYTEASR_TEST_ROOT=str(home), TWOBYTE_UNIFIED_HOME=str(home),
                   TWOBYTE_UNIFIED_STUDIO='1', TUBAI_JOURNAL_MODE='native',
                   TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1', TWOBYTEASR_DISABLE_UPDATE_CHECK='1',
                   LOCALAPPDATA=str(home / 'local'), QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1',
                   PYTHONPATH=str(ROOT), **{'2BYTEASR_USER_DATA_ROOT': str(home / 'local')})
        if args.native:
            env['TWOBYTEASR_NATIVE_STYLE'] = '1'
        command = [sys.executable, '-B', '-X', 'utf8', Path(__file__).resolve(), '--output', output,
                   '--extra', str(args.extra), '--child', run_id.hex]
        if args.native:
            command.append('--native')
        if args.keys:
            command.append('--keys')
        if args.startup_fonts:
            command.append('--startup-fonts')
        code = run_on_desktop(command, cwd=ROOT, env=env, output=output, timeout=120)
        for path in (*home.glob('*.png'), *home.glob('*.json'), *home.glob('*.log')):
            shutil.copy2(path, output / path.name)
        print('exit', code, 'output', output, flush=True)
        if code == 0 and (output / 'result.json').is_file():
            if home.resolve() == home and home.parent == BASE / 'opt-w9-style':
                shutil.rmtree(home)
        return code
    assert os.environ['TWOBYTEASR_TEST_ROOT'] == str(home)
    files = [Path(__file__).resolve(), ROOT / 'scripts/w2_ui_bench.py', ROOT / 'twobyteasr/app/ui_zoom.py',
             ROOT / 'twobyteasr/app/ui_recognition.py', ROOT / 'twobyteasr/design/plate_paint.py',
             ROOT / 'twobyteasr/design/typography.py',
             ROOT / 'twobyteasr/design/theme_manager.py', ROOT / 'twobyteasr/design/theme_scopes.py']
    if args.native:
        files.append(ROOT / 'twobyteasr/design/native_style.py')
    result = dict(root=str(ROOT), native=args.native, extra=args.extra, keys=args.keys,
                  sha256={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in files})
    try:
        run(home, result, args)
        result['ok'] = True
    except Exception:
        result['error'] = traceback.format_exc()
        raise
    finally:
        (home / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')


if __name__ == '__main__':
    raise SystemExit(main())
