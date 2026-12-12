"""Real-window check of storage management, draft A (2026-12-10).

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_storage_dialog_headed.py --out Z:/2ByteASR/tmp/puppet-animation/storage-a/shots

Opens 存储管理 from this source tree the way the model workshop does (``_show_storage_manager``:
the real workshop page is its parent and does the uninstalling), on a private Windows desktop
with its own data, model and settings folders under ``<--out>/../runs/<time>/``. Nothing there is
the user's: an install folder with its own dependencies.lock.json (six models of the real lock,
hashes left out), fake model files of a few MB each (MOSS and FireRedASR in use), a small
.venv-main, the puppet core pack built by scripts/build_puppet_pack.py and installed from that
local build, a finished download's leftovers, a download stopped 20 days ago and an old model
version in .bin with an unknown file beside it. The user's desktop, mouse and keyboard are never
touched: buttons are pressed with Qt's own events, pictures are taken with ``QWidget.grab()``.

The 「⋯」 menu is a see-through window since 2026-12-10 (its corners were filled square before). A
see-through window cannot be read back from the private desktop's screen (Windows gives black), so
it is taken with ``grab()``, which paints its own rounded card, and pasted where it opened; the
check also records what the screen capture gave.

Pictures: 1040×740 and 840×600, the 「⋯」 menu (03: pasted where it opened; 03b: alone, see-through
corners), the checklist and its 「看清单」, the summary, the window after the cleanup, the
uninstall question (08) and its 「看清单」 (08b), the window after uninstalling an idle model (09) and
the uninstall result (10). Prints ``PASS|FAIL <check>`` and exits 0 only when every check passed.
The whole run is limited to --timeout seconds (at most 300); a child still running then is ended
with its tree.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKOUT = ROOT.parents[1] if ROOT.parent.name == 'sources' else ROOT
CORE = 'puppet-core-pack'
LOCK_ENV = 'TWOBYTEASR_OPTIONAL_COMPONENTS_LOCK'
MB = 1 << 20
# key -> (size in MB of its first file, in use). MOSS and FireRedASR are the current primary and timeline models.
MODELS = {'moss': (12, True), 'qwen_asr': (10, False), 'firered_aed': (9, True), 'whisper_turbo': (4, False),
          'paraformer': (2.5, False), 'sensevoice': (1.5, False)}
SETTINGS = {'models': {'primary_asr_backend': 'moss', 'firered_asr_backend': 'local', 'qwen_asr_backend': 'off',
                       'speaker_source': 'single'}}


# ---------------------------------------------------------------- the fixture (all under the run folder)

def _fill(path: Path, size: int, byte: bytes = b'w') -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('wb') as stream:
        block = byte * min(size, MB)
        left = size
        while left > 0:
            stream.write(block[:left])
            left -= len(block)


def build_fixture(install: Path, models: Path) -> dict:
    from twobyteasr.local_models.model_download_cache import write_transaction
    real = json.loads((ROOT / 'dependencies.lock.json').read_text('utf-8-sig'))
    specs = {}
    for key in MODELS:
        spec = dict(real['models'][key])
        spec.pop('sha256', None)
        specs[key] = spec
    lock = dict(real, models=specs)
    install.mkdir(parents=True)
    (install / 'dependencies.lock.json').write_text(json.dumps(lock, ensure_ascii=False, indent=1), 'utf-8')
    manifest = {'models': {}}
    folders = {}
    for key, (megabytes, _current) in MODELS.items():
        folder = models / Path(specs[key]['path']).name
        for index, name in enumerate(specs[key]['required_files']):
            _fill(folder / name, int(megabytes * MB) if index == 0 else 4096)
        manifest['models'][key] = {'path': str(folder)}          # downloaded by the app, not linked
        folders[key] = folder
    (models / '.twobyteasr-models.json').write_text(json.dumps(manifest), 'utf-8')
    _fill(install / '.venv-main' / 'runtime.bin', 3 * MB, b'r')    # a small environment beside the program
    # A finished download's leftovers, and one stopped 20 days ago.
    finished = models / '.downloads' / 'whisper_turbo' / 'hf' / 'fixture'
    _fill(finished / 'model.safetensors.part', int(1.5 * MB), b'd')
    write_transaction(finished, model_key='whisper_turbo', destination=folders['whisper_turbo'],
                      files=['model.safetensors.part'], state='published')
    stale = models / '.downloads' / 'qwen_asr' / 'hf' / 'stale'
    _fill(stale / 'model-00001.safetensors', 1 * MB, b'd')
    write_transaction(stale, model_key='qwen_asr', destination=folders['qwen_asr'],
                      files=['model-00001.safetensors'], state='paused')
    marker = stale / '.2byteasr-download-transaction.json'
    payload = json.loads(marker.read_text('utf-8'))
    payload['updated_at'] = time.time() - 20 * 86400
    marker.write_text(json.dumps(payload), 'utf-8')
    # An old version of Paraformer in the former trash folder, with a file the app does not know.
    old = install / '.bin' / folders['paraformer'].name
    _fill(old / specs['paraformer']['required_files'][0], 2 * MB, b'o')
    (old / 'my-notes.txt').write_text('not on the lock: kept', 'utf-8')
    return dict(folders=folders, finished=finished / 'model.safetensors.part', stale=stale / 'model-00001.safetensors',
                old=old / specs['paraformer']['required_files'][0], unknown=old / 'my-notes.txt')


# ---------------------------------------------------------------- the child: one real window

def run_window(work: Path, out: Path) -> dict:
    from PySide6.QtCore import QPoint, Qt, QTimer
    from PySide6.QtGui import QPainter, QPalette
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QMessageBox, QPlainTextEdit, QPushButton
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.test_isolation import require_isolated_paths
    app = QApplication.instance() or QApplication(['verify-storage-dialog'])
    # The app's own faces, as its start does (思源黑体 Medium for text, Heavy for emphasis).
    from PySide6.QtGui import QFontDatabase
    from twobyteasr.design.typography import install_application_fonts
    for face in ('SourceHanSansSC-Medium.otf', 'SourceHanSansSC-Heavy.otf'):
        QFontDatabase.addApplicationFont(str(ROOT / 'assets' / 'fonts' / face))
    install_application_fonts(app)
    apply_application_theme(app, 'grape')
    result = dict(passed=False, checks=[], screenshots=[])

    steps = (work / 'steps.log').open('a', encoding='utf-8')

    def step(text):
        """Where the run is, written at once: a crash leaves no result.json, this says how far it got."""
        steps.write(f'{time.strftime("%H:%M:%S")} {text}\n')
        steps.flush()
        os.fsync(steps.fileno())

    def check(name, value, detail=None):
        step(f"{'PASS' if value else 'FAIL'} {name}")
        result['checks'].append(dict(name=name, passed=bool(value), detail=detail))

    def save(pixmap, name):
        target = out / f'{name}.png'
        if pixmap.save(str(target)):
            result['screenshots'].append(str(target))

    def shot(widget, name):
        save(widget.grab(), name)

    def wait(predicate, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            if predicate():
                return True
            QTest.qWait(15)
        return bool(predicate())

    printed = []
    try:
        require_isolated_paths('storage', emit=printed.append)
        check('data, model and settings folders are isolated', True, printed)
    except SystemExit as stop:
        check('data, model and settings folders are isolated', False, [str(stop), *printed])
        return result
    from twobyteasr.local_models import optional_components as oc
    from twobyteasr.runtime_paths import get_runtime_paths
    install = work / 'install'
    fixture = build_fixture(install, get_runtime_paths().model_root)
    oc.install(CORE)

    from twobyteasr.app.candy_chrome import CandyChrome
    from twobyteasr.local_models import model_storage
    from twobyteasr.local_models.model_workshop import MODELS as CARDS, ModelWorkshopPage
    from twobyteasr.local_models.storage_leftovers import size_text
    page = ModelWorkshopPage(install, json.loads(json.dumps(SETTINGS)))
    current = page._current_model_keys()
    dialog = model_storage.ModelStorageDialog(install, CARDS, page._current_model_keys,
                                              lambda key, name: page.download_combination([key], name),
                                              page._uninstall_model, page)
    dialog.resize(*CandyChrome.outer_size(1040, 740))
    dialog.show()

    def settled():
        return dialog._scanner is None and dialog._leftovers is not None and dialog._action_worker is None

    # -------- 1040 × 740
    loaded = wait(settled, 90)
    QTest.qWait(400)
    shot(dialog, '01-window-1040x740')
    rows = dialog.listed_rows()
    keys = [row.item.key if row.kind == 'model' else row.key for row in rows]
    check('only installed things are listed: the six models and the pack',
          loaded and sorted(keys) == sorted([*MODELS, CORE]), keys)
    sizes = [row.size for row in rows]
    check('largest first', sizes == sorted(sizes, reverse=True), sizes)
    in_use = {row.item.key: (row.tag.text(), row.action.text(), row.action.isEnabled()) for row in rows if row.kind == 'model'}
    expected = {key: (('正在使用', '使用中', False) if _card(CARDS, key).key in current else ('没在用', '卸载', True))
                for key in MODELS}
    check('models in use say 使用中 (off), the others 卸载', in_use == expected and
          all(in_use[key][1] == '使用中' for key, (_mb, used) in MODELS.items() if used), dict(shown=in_use, current=sorted(current)))
    usage = dialog.usage
    check('the three parts add up to the big number', usage.total == usage.models + usage.runtimes + (usage.leftovers or 0)
          and dialog.used_label.text() == size_text(usage.total) and dialog.usage_bar.values() == [usage.models, usage.runtimes, usage.leftovers],
          dict(models=usage.models, runtimes=usage.runtimes, leftovers=usage.leftovers, shown=dialog.used_label.text()))
    check('the cleanup button offers what the bar shows as old files',
          dialog.cleanup_button.isEnabled() and dialog.cleanup_button.text() == f'清理用不到的文件 · 可腾出 {size_text(usage.leftovers or 0)}',
          dialog.cleanup_button.text())

    # -------- 840 × 600
    dialog.resize(dialog.minimumSize())
    QTest.qWait(400)
    content = dialog.content_frame()
    shot(dialog, '02-window-840x600')

    def box(widget):
        corner = widget.mapTo(content, QPoint(0, 0))
        return corner.x(), corner.y(), corner.x() + widget.width(), corner.y() + widget.height()

    overlaps = []
    for row in dialog.listed_rows():
        if row.visibleRegion().isEmpty():
            continue
        chain = [row.icon, row.name_label, row.tag, row.bar, row.size_label, row.action, row.more]
        for first, second in zip(chain, chain[1:]):
            if box(first)[2] > box(second)[0]:
                overlaps.append((row.key, first.objectName(), second.objectName(), box(first), box(second)))
    for first, second in ((dialog.free_label, dialog.cleanup_button), (dialog.list_heading, dialog.store_link),
                          (dialog.model_root_label, dialog.change_root_button), (dialog.change_root_button, dialog.scan_root_button)):
        if box(first)[2] > box(second)[0]:
            overlaps.append((first.objectName(), second.objectName(), box(first), box(second)))
    outside = [widget.objectName() for widget in (dialog.cleanup_button, dialog.store_link, dialog.scan_root_button)
               if box(widget)[2] > content.width() or box(widget)[3] > content.height()]
    check('at 840×600 nothing overlaps or runs out of the window',
          (content.width(), content.height()) == (840, 600) and not overlaps and not outside
          and dialog.cleanup_button.width() >= dialog.cleanup_button.sizeHint().width(),
          dict(size=(content.width(), content.height()), overlaps=overlaps, outside=outside))
    dialog.resize(*CandyChrome.outer_size(1040, 740))
    QTest.qWait(300)

    # -------- the 「⋯」 menu
    idle = next(row for row in dialog.listed_rows() if row.kind == 'model' and not row.current)
    QTest.mouseClick(idle.more, Qt.MouseButton.LeftButton)
    opened = wait(lambda: idle.menu.isVisible(), 5)
    QTest.qWait(250)
    menu_look = {}
    if opened:
        card = idle.menu.grab()                    # its own rounded card, the corners see-through
        save(card, '03b-more-menu')
        picture = dialog.grab()
        painter = QPainter(picture)
        painter.drawPixmap(dialog.mapFromGlobal(idle.menu.pos()), card)
        painter.end()
        save(picture, '03-more-menu')
        image = card.toImage()
        middle = image.pixelColor(image.width() // 2, image.height() // 2)
        screen = app.primaryScreen().grabWindow(idle.menu.winId()).toImage()
        menu_look = dict(size=(image.width(), image.height()), middle=middle.name(), middle_alpha=middle.alpha(),
                         border=image.pixelColor(image.width() // 2, 0).name(), corner_alpha=image.pixelColor(0, 0).alpha(),
                         palette_window=idle.menu.palette().color(QPalette.ColorRole.Window).name(),
                         palette_text=idle.menu.palette().color(QPalette.ColorRole.WindowText).name(),
                         translucent=idle.menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground),
                         own_style_sheet=len(idle.menu.styleSheet()),
                         screen_capture_middle=screen.pixelColor(screen.width() // 2, screen.height() // 2).name()
                         if not screen.isNull() else None)
    check('「⋯」 opens 校验文件 and 打开文件夹', opened and [a.text() for a in idle.menu.actions()] == ['校验文件', '打开文件夹'],
          [a.text() for a in idle.menu.actions()])
    check('the menu is a rounded card: opaque inside, see-through corners', bool(menu_look) and menu_look['translucent']
          and menu_look['middle_alpha'] == 255 and menu_look['middle'] != '#000000' and menu_look['corner_alpha'] == 0, menu_look)
    menu_box = idle.menu.geometry()
    window_box = content.rect().translated(content.mapToGlobal(QPoint(0, 0)))
    check('the menu opens inside the window, under 「⋯」', window_box.contains(menu_box)
          and menu_box.right() == idle.more.mapToGlobal(idle.more.rect().bottomRight()).x(),
          dict(menu=menu_box.getRect(), window=window_box.getRect()))
    idle.menu.close()
    QTest.qWait(150)

    # -------- the checklist, 看清单, the summary
    notes = {'steps': []}

    def answer():
        modal = QApplication.activeModalWidget()
        if modal is None or modal.objectName() != 'storageCleanupPrompt' or notes.get('busy'):
            return
        notes['busy'] = True
        try:
            tiles = {b.title.text(): b for b in modal.findChildren(QPushButton) if hasattr(b, 'title') and b.isVisible()}
            texts = [label.text() for label in modal.findChildren(QLabel) if label.isVisible()]
            if '清掉这些文件' in tiles and 'checklist' not in notes:
                step('checklist shown')
                QTest.qWait(300)
                shot(modal, '04-checklist')
                checks = {box.text(): (box.isChecked(), box.isEnabled()) for box in modal.findChildren(QCheckBox)}
                notes['checklist'] = dict(texts=texts, checks=checks)
                lists = [b for b in modal.findChildren(QPushButton) if b.objectName() == 'cleanupListButton' and b.isVisible()]
                if lists:
                    QTest.mouseClick(lists[0], Qt.MouseButton.LeftButton)
                    QTest.qWait(300)
                    shot(modal, '05-checklist-list')
                    notes['list'] = '\n'.join(edit.toPlainText() for edit in modal.findChildren(QPlainTextEdit) if edit.isVisible())
                step('checklist: 清掉这些文件')
                QTest.mouseClick(tiles['清掉这些文件'], Qt.MouseButton.LeftButton)
            elif '知道了' in tiles and 'summary' not in notes:
                QTest.qWait(300)
                shot(modal, '06-summary')
                notes['summary'] = texts
                step('summary shown')
                QTest.mouseClick(tiles['知道了'], Qt.MouseButton.LeftButton)
        finally:
            notes['busy'] = False

    poll = QTimer()
    poll.setInterval(60)
    poll.timeout.connect(answer)
    poll.start()
    QTest.mouseClick(dialog.cleanup_button, Qt.MouseButton.LeftButton)       # blocks while the checklist is open
    cleaned = wait(lambda: 'summary' in notes and settled(), 90)
    poll.stop()
    QTest.qWait(400)
    shot(dialog, '07-after-cleanup')
    sheet = notes.get('checklist', {})
    check('the checklist ticks the two kinds that have something; the third is off',
          sheet.get('checks') == {'没下完、已经过期的下载': (True, True), '换掉的旧版本模型': (True, True),
                                  '不再用到的运行环境': (False, False)}, sheet.get('checks'))
    check('it says the deletion cannot be undone', any('不进回收站' in text for text in sheet.get('texts', [])), sheet.get('texts'))
    check('看清单 shows the exact files', str(fixture['finished']) in notes.get('list', '') and str(fixture['stale']) in notes.get('list', ''),
          notes.get('list', '')[:600])
    check('清掉这些文件 removes the leftovers and keeps the unknown file',
          cleaned and not fixture['finished'].exists() and not fixture['stale'].exists() and not fixture['old'].exists()
          and fixture['unknown'].exists(), dict(summary=notes.get('summary')))
    check('the window is looked at again: nothing is left to offer',
          dialog.cleanup_button.text() == '没有用不到的旧文件' and not dialog.cleanup_button.isEnabled()
          and dialog.usage.leftovers == 0, dialog.cleanup_button.text())

    # -------- uninstalling an idle model through the window
    target = min((row for row in dialog.listed_rows() if row.kind == 'model' and not row.current), key=lambda row: row.size)
    key, name = target.item.key, target.name_label.text()
    asked = {}

    def confirm():
        """The uninstall question and its result are candy windows (2026-12-10); any other modal is a
        refusal (a task running, a model in use) and fails the run below."""
        modal = QApplication.activeModalWidget()
        if modal is None or asked.get('busy'):
            return
        asked['busy'] = True
        try:
            if isinstance(modal, QMessageBox):
                asked.setdefault('notices', []).append(modal.text())
                step(f'notice: {modal.text()[:200]}')
                modal.accept()
                return
            if modal.objectName() != 'removalPrompt':
                return
            tiles = {b.title.text(): b for b in modal.findChildren(QPushButton) if hasattr(b, 'title') and b.isVisible()}
            texts = [label.text() for label in modal.findChildren(QLabel) if label.isVisible() and label.text()]
            if '卸载' in tiles and 'question' not in asked:
                QTest.qWait(300)
                shot(modal, '08-uninstall-question')
                asked['question'] = dict(texts=texts, tiles=list(tiles), tone=tiles['卸载'].property('tone'),
                                         default=[title for title, tile in tiles.items() if tile.isDefault()])
                lists = [b for b in modal.findChildren(QPushButton) if b.objectName() == 'cleanupListButton' and b.isVisible()]
                if lists:
                    QTest.mouseClick(lists[0], Qt.MouseButton.LeftButton)
                    QTest.qWait(300)
                    shot(modal, '08b-uninstall-question-list')
                    asked['list'] = '\n'.join(edit.toPlainText() for edit in modal.findChildren(QPlainTextEdit) if edit.isVisible())
                step('question: 卸载')
                QTest.mouseClick(tiles['卸载'], Qt.MouseButton.LeftButton)
            elif '知道了' in tiles and 'result' not in asked:
                QTest.qWait(300)
                shot(modal, '10-uninstall-result')
                asked['result'] = texts
                step('result: 知道了')
                QTest.mouseClick(tiles['知道了'], Qt.MouseButton.LeftButton)
        finally:
            asked['busy'] = False

    guard = QTimer()
    guard.setInterval(60)
    guard.timeout.connect(confirm)
    guard.start()
    step(f'uninstall {key}')
    QTest.mouseClick(target.action, Qt.MouseButton.LeftButton)
    step('uninstall clicked')
    gone = wait(lambda: not fixture['folders'][key].exists() and 'result' in asked and settled()
                and all(getattr(row.item, 'key', row.key) != key for row in dialog.listed_rows()), 90)
    guard.stop()
    QTest.qWait(400)
    shot(dialog, '09-after-uninstall')
    question = asked.get('question') or {}
    words = question.get('texts', [])
    check(f'卸载 on an idle model ({name}) asks first, then the files and its row are gone',
          gone and f'卸载 {name}？' in words and not asked.get('notices'),
          dict(question=question, notices=asked.get('notices'), exists=fixture['folders'][key].exists()))
    check('the question is plain: files and space, not to the recycle bin, what stays, re-download',
          any('会删掉' in text and '腾出' in text for text in words) and any('不进回收站' in text for text in words)
          and any('字幕工程' in text and '模型工坊重新下载' in text for text in words)
          and not any(word in ' '.join(words) for word in ('逻辑', '硬链接', '独占')), words)
    check('「卸载」 is the soft-red tile and 「取消」 the default',
          question.get('tiles') == ['卸载', '取消'] and question.get('tone') == 'drop' and question.get('default') == ['取消'],
          dict(tiles=question.get('tiles'), tone=question.get('tone'), default=question.get('default')))
    listing = asked.get('list', '')
    check('its 看清单 shows the folder and the exact files', str(fixture['folders'][key]) in listing
          and all(part in listing for part in _required(install, key)), listing[:800])
    result_words = asked.get('result', [])
    check('the result says in plain words what was removed', any(text.endswith('卸载好了') for text in result_words)
          and any('删掉了' in text and '腾出' in text for text in result_words), result_words)
    others = [folder for other, folder in fixture['folders'].items() if other != key]
    check('the other models are untouched', all(folder.is_dir() for folder in others), [str(f) for f in others if not f.is_dir()])
    result['passed'] = all(item['passed'] for item in result['checks'])
    try:
        dialog.close()
        page.close()
        app.processEvents()
    except Exception:
        pass
    return result


def _card(cards, download_key):
    return next(card for card in cards if card.download_key == download_key)


def _required(install: Path, key: str) -> list[str]:
    """The file names the fixture lock lists for one model."""
    lock = json.loads((install / 'dependencies.lock.json').read_text('utf-8'))
    return [Path(name).name for name in lock['models'][key]['required_files']]


def child(work: Path, out: Path) -> None:
    import faulthandler
    crash_log = (work / 'python-stack-on-crash.log').open('w', encoding='utf-8')
    faulthandler.enable(crash_log, all_threads=True)
    from twobyteasr.test_isolation import install
    install()
    try:
        result = run_window(work, out)
    except Exception as error:
        import traceback
        result = dict(passed=False, checks=[], error=f'{type(error).__name__}: {error}', traceback=traceback.format_exc())
    (work / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=1), 'utf-8')
    import ctypes
    from ctypes import wintypes
    code = 0 if result.get('passed') else 1
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel.TerminateProcess(kernel.GetCurrentProcess(), code)
    os._exit(code)


# ---------------------------------------------------------------- the parent: build the pack, run, report

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, required=True, help="folder for the PNGs, under the checkout's tmp/")
    parser.add_argument('--timeout', type=int, default=240, help='whole run, seconds (at most 300)')
    parser.add_argument('--keep', action='store_true', help='keep the run folder (fixture data) afterwards')
    parser.add_argument('--child', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--work', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    out = args.out.resolve()
    sys.path.insert(0, str(ROOT))
    if args.child:
        child(args.work.resolve(), out)
        return 1                                   # not reached
    if not out.is_relative_to(CHECKOUT / 'tmp'):
        raise SystemExit(f'--out must be under {CHECKOUT / "tmp"}')
    if os.name != 'nt':
        raise SystemExit('the private desktop needs Windows')
    deadline = time.monotonic() + max(30, min(300, args.timeout))
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob('[0-9][0-9]-*.png'):
        old.unlink()
    run = out.parent / 'runs' / time.strftime('%Y%m%d-%H%M%S')
    work = run / 'storage'
    (run / 'pack').mkdir(parents=True)
    work.mkdir()
    built = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'scripts' / 'build_puppet_pack.py'), '--out', str(run / 'pack')],
                           cwd=run, capture_output=True, text=True, encoding='utf-8', errors='replace',
                           timeout=min(60, deadline - time.monotonic()), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if built.returncode != 0:
        raise SystemExit('build_puppet_pack.py failed: ' + (built.stdout + built.stderr)[-2000:])
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = {key: value for key, value in os.environ.items()
           if key != LOCK_ENV and not key.upper().startswith(('2BYTEASR_', 'TWOBYTEASR_'))}
    env.update(QT_QPA_PLATFORM='windows', QT_SCALE_FACTOR='1', PYTHONUTF8='1',
               TWOBYTEASR_TEST_ROOT=str(work / 'data'), TWOBYTEASR_SKIP_FIRST_RUN_WIZARD='1',
               TWOBYTEASR_RUNTIME_REGISTRY_READ_ONLY='1', HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
               TWOBYTEASR_MFA_PREFIX=str(work / 'no-mfa'))
    env[LOCK_ENV] = str(run / 'pack' / 'optional_components.local.json')
    command = [sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--out', str(out), '--child', '--work', str(work)]
    lines = []
    try:
        code = run_on_desktop(command, cwd=ROOT, env=env, output=work / 'process', timeout=deadline - time.monotonic())
    except TimeoutError as stop:
        code = None
        lines.append(f'FAIL finished within the time limit ({stop})')
    found = work / 'result.json'
    crash = work / 'python-stack-on-crash.log'
    crashed = crash.read_text('utf-8', 'replace')[-3000:] if crash.is_file() else ''
    result = (json.loads(found.read_text('utf-8')) if found.is_file()
              else dict(passed=False, checks=[], error=f'no result (exit code {code})', traceback=crashed))
    for item in result['checks']:
        lines.append(f"{'PASS' if item['passed'] else 'FAIL'} {item['name']}")
        if not item['passed']:
            lines.append(f"     {json.dumps(item.get('detail'), ensure_ascii=False)[:1500]}")
    if result.get('error'):
        lines.append(f"FAIL {result['error']}")
        lines.append(result.get('traceback', '')[-3000:])
    for path in result.get('screenshots', []):
        lines.append(f'     picture: {path}')
    print('\n'.join(lines))
    passed = code == 0 and not any(line.startswith('FAIL') for line in lines)
    print(f'exit code {code}; data under {run}')
    if not args.keep:
        shutil.rmtree(run, ignore_errors=True)
        print(f'removed {run}')
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
