"""Storage management, draft A (2026-12-10).

User (2026-12-10): the storage window was hard to use; a beginner could not tell what to do.
Of three drafts they chose A: one usage bar with one cleanup button, only the installed things
listed (largest first) with one button each, 校验文件 and 打开文件夹 in a 「⋯」 menu. These
tests drive the real dialog on fixture folders: a lock with six models, an isolated model
root and runtime root, download and old-version leftovers. Nothing outside tmp_path is
touched; the deletions below are of fixture files only.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget  # noqa: E402

from twobyteasr.runtime_paths import MODEL_ROOT_ENV, RUNTIME_ROOT_ENV, reset_runtime_paths  # noqa: E402

KEYS = {"m_a": ("Model-A", "primary"), "m_b": ("Model-B", "timeline"), "m_c": ("Model-C", "review"),
        "m_d": ("Model-D", "primary"), "m_e": ("Model-E", "primary"), "m_f": ("Model-F", "primary")}


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def env(tmp_path, monkeypatch):
    install = tmp_path / "install"
    install.mkdir()
    lock = {"models": {key: {"path": f"models/{folder}", "required_files": ["weights.bin"],
                             "download_bytes": 1000, "revision": "r1"} for key, (folder, _role) in KEYS.items()}}
    (install / "dependencies.lock.json").write_text(json.dumps(lock), "utf-8")
    models = tmp_path / "models"
    models.mkdir()
    runtimes = tmp_path / "runtimes"
    runtimes.mkdir()
    monkeypatch.setenv(MODEL_ROOT_ENV, str(models))
    monkeypatch.setenv(RUNTIME_ROOT_ENV, str(runtimes))
    monkeypatch.setenv("TWOBYTEASR_MFA_PREFIX", str(tmp_path / "no-mfa"))   # no aligner row
    reset_runtime_paths()
    from twobyteasr.local_models import model_runtime_cleanup
    monkeypatch.setattr(model_runtime_cleanup, "_running_paths", lambda: [])
    cards = [SimpleNamespace(key=key, download_key=key, name=f"{folder} 模型", role=role, languages=())
             for key, (folder, role) in KEYS.items()]
    yield SimpleNamespace(install=install, models=models, runtimes=runtimes, cards=cards, tmp=tmp_path)
    reset_runtime_paths()


def _write(path: Path, size: int, fill: bytes = b"w") -> Path:
    path.write_bytes(fill * size)
    return path


def _install(env, key, size):
    folder = env.models / KEYS[key][0]
    folder.mkdir(parents=True, exist_ok=True)
    _write(folder / "weights.bin", size)
    return folder


def _download_residue(env, key="m_a", size=3000, state="published", age_days=0.0):
    from twobyteasr.local_models.model_download_cache import write_transaction
    stage = env.models / ".downloads" / key / "hf" / "fixture"
    stage.mkdir(parents=True)
    _write(stage / "weights.bin", size, b"d")
    write_transaction(stage, model_key=key, destination=env.models / KEYS[key][0], files=["weights.bin"], state=state)
    if age_days:
        marker = stage / ".2byteasr-download-transaction.json"
        payload = json.loads(marker.read_text("utf-8"))
        payload["updated_at"] = time.time() - age_days * 86400
        marker.write_text(json.dumps(payload), "utf-8")
    return stage / "weights.bin"


def _old_version(env, key="m_b", size=2000):
    folder = env.install / ".bin" / KEYS[key][0]
    folder.mkdir(parents=True)
    _write(folder / "weights.bin", size, b"o")
    (folder / "notes.txt").write_text("not on the lock: kept", "utf-8")
    return folder


def _wait(app, condition, seconds=20):
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.02)
    assert condition()


def _dialog(app, env, current=(), uninstall=None, parent=None, wait=True):
    from twobyteasr.local_models.model_storage import ModelStorageDialog
    calls = []
    dialog = ModelStorageDialog(env.install, env.cards, lambda: set(current), lambda *a: None,
                                uninstall or calls.append, parent=parent)
    dialog.uninstall_calls = calls
    if wait:
        _wait(app, lambda: dialog._scanner is None and dialog._leftovers is not None)
    return dialog


def _close(app, dialog):
    """Only once nothing runs in the background: a scan left running would read the next test's
    settings (they are process-wide) or keep this test's folders."""
    from twobyteasr.local_models import model_storage
    _wait(app, lambda: dialog._scanner is None and dialog._action_worker is None)
    for thread in list(model_storage._LIVE_SCANS):
        assert thread.wait(10000)
    dialog.close()
    dialog.deleteLater()
    app.processEvents()


def _visible_texts(dialog):
    return [label.text() for label in dialog.findChildren(QLabel) if label.isVisibleTo(dialog)]


# ---------------------------------------------------------------- the list

def test_only_installed_things_are_listed_largest_first(app, env):
    _install(env, "m_a", 5000)
    _install(env, "m_b", 9000)
    _install(env, "m_c", 7000)
    _install(env, "m_d", 7000)
    dialog = _dialog(app, env, current={"m_d"})
    try:
        rows = dialog.listed_rows()
        # m_c and m_d are the same size: the one in use goes first (only as a tie-break).
        assert [row.key for row in rows] == ["m_b", "m_d", "m_c", "m_a"]
        assert [row.name_label.text() for row in rows][0] == "Model-B 模型"
        assert [row.tag.text() for row in rows] == ["没在用", "正在使用", "没在用", "没在用"]
        assert [row.line_label.text() for row in rows] == ["字幕时间轴", "主力转写", "文字复核", "主力转写"]
        assert dialog.list_heading.text() == "已安装（4）· 按大小排"
        assert "Model-E 模型" not in _visible_texts(dialog) and "Model-F 模型" not in _visible_texts(dialog)
        shown = [b.text() for b in dialog.findChildren(QPushButton) if b.isVisibleTo(dialog)]
        assert not {"全部", "已安装", "未安装", "下载", "扫描残留文件", "永久清理历史模型残留",
                    "清理不再使用的模型运行环境"} & set(shown)
        # The share bar: the largest row is full, the others in proportion.
        assert rows[0].bar.fraction() == pytest.approx(1.0)
        assert rows[-1].bar.fraction() == pytest.approx(5000 / 9000)
    finally:
        _close(app, dialog)


def test_a_model_in_use_cannot_be_uninstalled_here(app, env, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    _install(env, "m_a", 5000)
    _install(env, "m_b", 4000)
    told = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: told.append(str(a[2])))
    dialog = _dialog(app, env, current={"m_a"})
    try:
        in_use, idle = dialog.listed_rows()
        assert (in_use.key, in_use.action.text(), in_use.action.isEnabled()) == ("m_a", "使用中", False)
        assert "模型工坊" in in_use.action.toolTip()
        dialog._uninstall(in_use.item)            # even when reached by code: refused, nothing asked of the workshop
        assert dialog.uninstall_calls == [] and told and "另一个模型" in told[-1]
        assert (idle.action.text(), idle.action.isEnabled()) == ("卸载", True)
        idle.action.click()
        assert dialog.uninstall_calls == ["m_b"]
    finally:
        _close(app, dialog)


def test_more_menu_verifies_and_opens_the_folder(app, env, monkeypatch):
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QMessageBox
    from twobyteasr.local_models import model_storage
    folder = _install(env, "m_a", 5000)
    verified, opened, told = [], [], []
    real_verify = model_storage.verify_model_files
    monkeypatch.setattr(model_storage, "verify_model_files",
                        lambda root, key, **opts: verified.append((Path(root), key)) or real_verify(root, key, **opts))
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: told.append(str(a[2])))
    dialog = _dialog(app, env)
    try:
        row, = dialog.listed_rows()
        assert [action.text() for action in row.menu.actions()] == ["校验文件", "打开文件夹"]
        dialog.show()
        app.processEvents()
        # Real window: opened at 「⋯」's left edge, the menu ran past the window's right side.
        row.more.click()
        _wait(app, row.menu.isVisible)
        corner = row.more.mapToGlobal(row.more.rect().bottomRight())
        assert (row.menu.geometry().right(), row.menu.geometry().top()) == (corner.x(), corner.y() + 1)
        # Real window, 2026-12-10: the corners outside the menu's rounded border were filled square.
        from PySide6.QtCore import Qt
        card = row.menu.grab().toImage()
        assert row.menu.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        assert card.pixelColor(0, 0).alpha() == 0 and card.pixelColor(card.width() // 2, card.height() // 2).alpha() == 255
        row.menu.close()
        row.menu.actions()[0].trigger()
        _wait(app, lambda: dialog._action_worker is None and told and dialog._scanner is None)
        assert verified == [(env.install.resolve(), "m_a")] and "通过" in told[-1]
        row, = dialog.listed_rows()
        row.menu.actions()[1].trigger()
        assert [Path(path) for path in opened] == [folder.resolve()]
    finally:
        _close(app, dialog)


def test_nothing_installed_says_where_to_get_a_model(app, env):
    dialog = _dialog(app, env)
    try:
        assert dialog.listed_rows() == []
        assert dialog.empty_label.isVisibleTo(dialog)
        assert dialog.empty_label.text() == "还没有装任何模型。到模型工坊挑一个下载。"
    finally:
        _close(app, dialog)


def test_the_workshop_link_closes_the_window(app, env):
    dialog = _dialog(app, env)
    try:
        dialog.show()
        app.processEvents()
        assert dialog.store_link.text() == "去模型工坊下载更多 ›"
        dialog.store_link.click()
        app.processEvents()
        assert not dialog.isVisible()
    finally:
        _close(app, dialog)


# ---------------------------------------------------------------- numbers

def test_usage_numbers_add_up_and_nothing_is_counted_twice(app, env):
    from twobyteasr.local_models.storage_leftovers import size_text
    _install(env, "m_a", 5000)
    _install(env, "m_b", 4000)
    shared = env.install / ".venv-main"                 # both models' runtime, a small fixture folder
    shared.mkdir()
    _write(shared / "runtime.bin", 6000, b"r")
    _download_residue(env, size=3000)
    _old_version(env, size=2000)
    dialog = _dialog(app, env)
    try:
        usage = dialog.usage
        assert (usage.models, usage.runtimes, usage.leftovers) == (9000, 6000, 5000)
        assert usage.total == 20000 and not usage.incomplete
        assert dialog.usage_bar.values() == [9000, 6000, 5000]
        assert dialog.used_label.text() == size_text(20000)
        assert [dialog.legend_labels[key].text() for key in ("models", "runtimes", "leftovers")] == [
            "模型 " + size_text(9000), "运行环境 " + size_text(6000), "用不到的旧文件 " + size_text(5000)]
        # The button's "可腾出" is the bar's third part: the same scan results.
        assert dialog.cleanup_button.text() == "清理用不到的文件 · 可腾出 " + size_text(5000)
    finally:
        _close(app, dialog)


def test_storage_usage_rules(tmp_path):
    from twobyteasr.local_models.model_storage import StorageEntry, storage_usage
    from twobyteasr.local_models.model_removal import RemovalPlan
    from twobyteasr.local_models.storage_leftovers import Leftovers
    venv = Path("C:/app/.venv-main")

    def entry(key, size, *, installed=True, error="", env=venv, env_bytes=600, path=None):
        return StorageEntry(key, key, key, "primary", (), path or Path(f"C:/models/{key}"), installed, 0, size,
                            ".venv-main", env, env_bytes, False, "", error)

    entries = [entry("a", 100), entry("b", 200), entry("c", 999, installed=False, env_bytes=0)]
    usage = storage_usage(entries, None, [], None)
    assert (usage.models, usage.runtimes, usage.leftovers, usage.total) == (300, 600, None, 900)
    mfa = SimpleNamespace(root=Path("C:/rt/mfa"), total_bytes=7000)
    entries.append(entry("mfa", 50, env=Path("C:/rt/mfa"), env_bytes=5000))
    current = SimpleNamespace(root=Path("C:/rt/main/aaaa"), removal=RemovalPlan("main", Path("C:/rt/main/aaaa"), (), 900, 900),
                              protected_reason="当前角色已登记使用的共享运行环境")
    old = SimpleNamespace(root=Path("C:/rt/main/bbbb"), removal=RemovalPlan("main", Path("C:/rt/main/bbbb"), (), 400, 400),
                          protected_reason="")
    leftovers = {"downloads": Leftovers("downloads", size_bytes=30), "history": Leftovers("history", size_bytes=20),
                 "runtimes": Leftovers("runtimes", items=(old,), size_bytes=400, kept=(current,))}
    components = [SimpleNamespace(size_bytes=10)]
    usage = storage_usage(entries, mfa, components, leftovers)
    # models: a + b + mfa model + the component; runtimes: .venv-main once, MFA with its tool, the current
    # managed runtime; the old runtime only as a leftover.
    assert (usage.models, usage.runtimes, usage.leftovers) == (360, 600 + 7000 + 900, 450)
    assert usage.total == usage.models + usage.runtimes + usage.leftovers
    # Not installed and not measured: it counts (as unfinished) only when something is on disk.
    entries.append(entry("d", 0, installed=False, error="目录不可访问，统计未完成", path=tmp_path / "nothing-here"))
    assert not storage_usage(entries, mfa, components, leftovers).incomplete
    (tmp_path / "half").mkdir()
    entries.append(entry("e", 0, installed=False, error="目录不可访问，统计未完成", path=tmp_path / "half"))
    assert storage_usage(entries, mfa, components, leftovers).incomplete
    # One kind of old files not looked at to the end, or the list itself not read: unfinished too.
    entries.pop()
    for kind in ("downloads", "history", "runtimes"):
        failed = dict(leftovers, **{kind: Leftovers(kind, error="读不了")})
        assert storage_usage(entries, mfa, components, failed).incomplete, kind
    assert storage_usage(entries, mfa, components, leftovers, failed=True).incomplete


def test_an_unmeasured_model_says_the_count_is_incomplete(app, env, monkeypatch):
    from twobyteasr.local_models import model_storage
    from twobyteasr.local_models.storage_leftovers import size_text
    _install(env, "m_a", 5000)
    broken = _install(env, "m_b", 4000)
    real = model_storage.directory_size

    def size(path, **kwargs):
        if Path(path).resolve() == broken.resolve():
            raise PermissionError("denied")
        return real(path, **kwargs)
    monkeypatch.setattr(model_storage, "directory_size", size)
    dialog = _dialog(app, env)
    try:
        assert dialog.used_label.text() == f"统计未完成（已知 {size_text(5000)}）"
        row = next(row for row in dialog.listed_rows() if row.key == "m_b")
        assert row.size_label.text() == "统计未完成"
        assert dialog.listed_rows()[-1].key == "m_b"           # an unknown size sorts last
    finally:
        _close(app, dialog)


# ---------------------------------------------------------------- the one cleanup button

def test_cleanup_button_says_it_is_looking_then_what_it_found(app, env, monkeypatch):
    import threading
    from twobyteasr.local_models import storage_leftovers
    release = threading.Event()
    real_scan = storage_leftovers.scan_all

    def slow_scan(root, **kwargs):
        release.wait(10)
        return real_scan(root, **kwargs)
    monkeypatch.setattr(storage_leftovers, "scan_all", slow_scan)
    _install(env, "m_a", 5000)
    dialog = _dialog(app, env, wait=False)
    try:
        _wait(app, lambda: dialog._scanner is None)
        button = dialog.cleanup_button
        assert (button.text(), button.isEnabled()) == ("正在看有没有用不到的旧文件…", False)
        assert dialog.legend_labels["leftovers"].text() == "用不到的旧文件 · 正在统计"
        release.set()
        _wait(app, lambda: dialog._leftovers is not None)
        assert (button.text(), button.isEnabled()) == ("没有用不到的旧文件", False)
    finally:
        release.set()
        _close(app, dialog)


def test_leftover_scans_offer_only_what_their_cleanup_would_delete(env):
    from twobyteasr.local_models.storage_leftovers import scan_downloads
    published = _download_residue(env, key="m_a", size=100, state="published")
    stale = _download_residue(env, key="m_b", size=200, state="paused", age_days=20)
    _download_residue(env, key="m_c", size=400, state="paused", age_days=2)   # may still be resumed: not offered
    found = scan_downloads(env.models / ".downloads", resume_days=14)
    assert sorted(path for item in found.items for path in item.paths) == sorted([published, stale])
    assert found.size_bytes == 300 and found.offered


def test_checklist_ticks_what_has_something_and_shows_the_files(app, env):
    from twobyteasr.local_models.storage_cleanup_dialog import CleanupChecklist
    from twobyteasr.local_models.storage_leftovers import scan_all, size_text
    residue = _download_residue(env, size=3000)
    old = _old_version(env, size=2000)
    found = scan_all(env.install)
    checklist = CleanupChecklist(None, [found[key] for key in ("downloads", "history", "runtimes")])
    try:
        checklist.dialog.show()
        app.processEvents()
        checks = checklist.checks
        assert [checks[key].text() for key in ("downloads", "history", "runtimes")] == [
            "没下完、已经过期的下载", "换掉的旧版本模型", "不再用到的运行环境"]
        assert [(checks[k].isChecked(), checks[k].isEnabled()) for k in ("downloads", "history", "runtimes")] == [
            (True, True), (True, True), (False, False)]
        assert [checklist.size_labels[k].text() for k in ("downloads", "history")] == [size_text(3000), size_text(2000)]
        assert checklist.heading.text() == "可以腾出 " + size_text(5000)
        assert all(checklist.notes[key].text() for key in checks)
        assert "不进回收站" in checklist.warning.text()
        assert (checklist.confirm_button.title.text(), checklist.cancel_button.title.text()) == ("清掉这些文件", "取消")
        assert checklist.cancel_button.isDefault()
        lists = checklist.lists
        assert not lists["downloads"].isVisible()
        checklist.list_buttons["downloads"].click()
        app.processEvents()
        assert lists["downloads"].isVisible() and str(residue) in lists["downloads"].toPlainText()
        checklist.list_buttons["history"].click()
        assert str(old / "weights.bin") in lists["history"].toPlainText()
        assert str(old / "notes.txt") not in lists["history"].toPlainText().replace("留下", "")
        checks["history"].setChecked(False)
        assert checklist.heading.text() == "可以腾出 " + size_text(3000)
        checks["downloads"].setChecked(False)
        assert not checklist.confirm_button.isEnabled()
        checks["downloads"].setChecked(True)
        checklist.cancel_button.click()
        assert checklist.result is None and residue.exists() and (old / "weights.bin").exists()
    finally:
        checklist.dialog.deleteLater()
        app.processEvents()


def test_checklist_confirm_returns_the_ticked_kinds(app, env):
    from twobyteasr.local_models.storage_cleanup_dialog import CleanupChecklist
    from twobyteasr.local_models.storage_leftovers import scan_all
    _download_residue(env, size=3000)
    _old_version(env, size=2000)
    found = scan_all(env.install)
    checklist = CleanupChecklist(None, [found[key] for key in ("downloads", "history", "runtimes")])
    try:
        checklist.checks["downloads"].setChecked(False)
        checklist.confirm_button.click()
        assert checklist.result == ["history"]
    finally:
        checklist.dialog.deleteLater()
        app.processEvents()


def _spy_removals(monkeypatch):
    from twobyteasr.local_models import model_download_cache, model_removal, model_runtime_cleanup
    order = []
    for module, name, label in ((model_download_cache, "cleanup_download_transaction", "downloads"),
                                (model_removal, "execute_removal", "history"),
                                (model_runtime_cleanup, "remove_unused_model_runtime", "runtimes")):
        real = getattr(module, name)

        def spy(*args, _real=real, _label=label, **kwargs):
            order.append(_label)
            return _real(*args, **kwargs)
        monkeypatch.setattr(module, name, spy)
    return order


def test_confirm_runs_each_ticked_cleanup_once_in_order_then_refreshes(app, env, monkeypatch):
    from twobyteasr.local_models import storage_cleanup_dialog
    from twobyteasr.local_models.storage_leftovers import size_text
    _install(env, "m_a", 5000)
    residue = _download_residue(env, size=3000)
    old = _old_version(env, size=2000)
    order = _spy_removals(monkeypatch)
    offered, summaries = [], []
    monkeypatch.setattr(storage_cleanup_dialog, "ask_cleanup",
                        lambda parent, leftovers: offered.append([item.kind for item in leftovers]) or ["downloads", "history"])
    monkeypatch.setattr(storage_cleanup_dialog, "show_cleanup_summary",
                        lambda parent, outcomes, error="": summaries.append((outcomes, error)))
    dialog = _dialog(app, env)
    try:
        assert dialog.cleanup_button.isEnabled()
        dialog.cleanup_button.click()
        _wait(app, lambda: summaries and dialog._action_worker is None)
        assert offered == [["downloads", "history", "runtimes"]]
        assert order == ["downloads", "history"]               # one transaction, one old-version folder
        assert not residue.exists() and not (old / "weights.bin").exists()
        assert (old / "notes.txt").exists()                    # not on the lock: kept
        outcomes, error = summaries[0]
        assert not error and [item.kind for item in outcomes] == ["downloads", "history"]
        assert [(item.removed, item.freed_bytes) for item in outcomes] == [(1, 3000), (1, 2000)]
        assert outcomes[1].retained == [str(old / "notes.txt")]
        # Refreshed: scanned again and nothing is left to offer.
        _wait(app, lambda: dialog._scanner is None and dialog._leftovers is not None)
        assert dialog.cleanup_button.text() == "没有用不到的旧文件"
        assert dialog.usage.leftovers == 0 and dialog.used_label.text() == size_text(5000)
    finally:
        _close(app, dialog)


def test_cancelling_the_checklist_deletes_nothing(app, env, monkeypatch):
    from twobyteasr.local_models import storage_cleanup_dialog
    residue = _download_residue(env, size=3000)
    old = _old_version(env, size=2000)
    order = _spy_removals(monkeypatch)
    monkeypatch.setattr(storage_cleanup_dialog, "ask_cleanup", lambda parent, leftovers: None)
    dialog = _dialog(app, env)
    try:
        dialog.cleanup_button.click()
        for _ in range(20):
            app.processEvents()
        assert order == [] and dialog._action_worker is None
        assert residue.exists() and (old / "weights.bin").exists()
    finally:
        _close(app, dialog)


def test_while_a_task_runs_the_button_explains_instead_of_opening(app, env, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from twobyteasr.local_models import storage_cleanup_dialog
    _download_residue(env, size=3000)
    told, asked = [], []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: told.append((str(a[1]), str(a[2]))))
    monkeypatch.setattr(storage_cleanup_dialog, "ask_cleanup", lambda parent, leftovers: asked.append(1))
    owner = QWidget()
    owner._run_in_progress = True
    dialog = _dialog(app, env, parent=owner)
    try:
        dialog.cleanup_button.click()
        assert asked == [] and told == [("任务正在运行", "请等待模型推理、下载、安装或修复结束。")]
    finally:
        _close(app, dialog)
        owner.deleteLater()


def test_cleanup_summary_says_what_went_and_what_stayed(app):
    from twobyteasr.local_models.storage_cleanup_dialog import CleanupSummary
    from twobyteasr.local_models.storage_leftovers import Outcome, size_text
    outcomes = [Outcome("downloads", removed=2, freed_bytes=3000),
                Outcome("history", removed=1, freed_bytes=2000, retained=["C:/x/.bin/Model-B/notes.txt"]),
                Outcome("runtimes", failures={"C:/rt/main/bbbb": "固定uv工具不可用，不能验证替代运行环境"})]
    summary = CleanupSummary(None, outcomes)
    try:
        texts = [label.text() for label in summary.dialog.findChildren(QLabel)]
        assert summary.heading.text() == "清理完了，有些文件留下了"
        assert "没下完、已经过期的下载：删掉 2 个文件，腾出 " + size_text(3000) in texts
        assert any("1 个不认识或共用的文件没有动" in text for text in texts)
        assert any("1 处没删掉" in text for text in texts)
        assert "固定uv工具不可用" in summary.details.toPlainText() and "notes.txt" in summary.details.toPlainText()
    finally:
        summary.dialog.deleteLater()
        app.processEvents()


# ---------------------------------------------------------------- the minimum size

def test_at_the_minimum_size_nothing_overlaps_and_long_names_elide(app, env):
    for key, size in zip(KEYS, (9000, 8000, 7000, 6000, 5000, 4000)):
        _install(env, key, size)
    env.cards[0].name = "一个名字特别特别长的语音识别模型 Extra-Large-Diarization-v3.5-preview-build"
    _download_residue(env, size=3000)
    dialog = _dialog(app, env, current={"m_a"})
    try:
        dialog.resize(dialog.minimumSize())
        dialog.show()
        for _ in range(10):
            app.processEvents()
        content = dialog.content_frame()
        assert (content.width(), content.height()) == (840, 600)

        def box(widget):
            top_left = widget.mapTo(content, widget.rect().topLeft())
            return top_left.x(), top_left.y(), top_left.x() + widget.width(), top_left.y() + widget.height()

        def left_of(first, second):
            assert box(first)[2] <= box(second)[0], (first.objectName(), box(first), second.objectName(), box(second))

        def inside(widget):
            x0, y0, x1, y1 = box(widget)
            assert 0 <= x0 and x1 <= content.width() and 0 <= y0 and y1 <= content.height(), (widget.objectName(), box(widget))

        for row in dialog.listed_rows():
            if not row.isVisibleTo(dialog) or row.visibleRegion().isEmpty():
                continue
            left_of(row.icon, row.name_label)
            left_of(row.name_label, row.tag)
            left_of(row.tag, row.bar)
            left_of(row.line_label, row.bar)
            left_of(row.bar, row.size_label)
            left_of(row.size_label, row.action)
            left_of(row.action, row.more)
            assert box(row.more)[2] <= box(row)[2]
        long_row = next(row for row in dialog.listed_rows() if row.key == "m_a")
        assert QLabel.text(long_row.name_label) != long_row.name_label.text()      # painted text is cut
        for widget in (dialog.used_label, dialog.used_text, dialog.cleanup_button, dialog.store_link,
                       dialog.model_root_label, dialog.change_root_button, dialog.scan_root_button):
            inside(widget)
        left_of(dialog.free_label, dialog.cleanup_button)
        left_of(dialog.list_heading, dialog.store_link)
        left_of(dialog.model_root_label, dialog.change_root_button)
        left_of(dialog.change_root_button, dialog.scan_root_button)
        assert dialog.cleanup_button.width() >= dialog.cleanup_button.sizeHint().width()   # its words are not cut
    finally:
        _close(app, dialog)


def test_tags_are_real_pills(app, env):
    import re
    from twobyteasr.local_models.model_storage import TAG_HEIGHT, build_storage_qss
    _install(env, "m_a", 5000)
    _install(env, "m_b", 4000)
    dialog = _dialog(app, env, current={"m_a"})
    try:
        dialog.show()
        app.processEvents()
        rule = re.search(r"QLabel#storageTag \{[^}]*\}", build_storage_qss()).group(0)
        # Qt ignores a radius above half the height: the pill has a fixed height and radius = half of it.
        assert f"border-radius: {TAG_HEIGHT // 2}px" in rule and TAG_HEIGHT % 2 == 0
        for row in dialog.listed_rows():
            assert row.tag.height() == row.tag.minimumHeight() == row.tag.maximumHeight() == TAG_HEIGHT
    finally:
        _close(app, dialog)


def test_buttons_keep_their_heights_under_the_app_theme(app, env):
    """Real window, 2026-12-10: the theme gives every QPushButton a style sheet min-height, and a
    style sheet height wins over setFixedHeight; the cleanup button came out 33 px instead of 44
    and 「换个位置」 18 px with square corners (its radius was more than half its height)."""
    from twobyteasr.local_models.model_storage import BUTTON_HEIGHT, CLEANUP_HEIGHT
    _install(env, "m_a", 5000)
    _install(env, "m_b", 4000)
    _download_residue(env, size=3000)
    previous = app.styleSheet()
    app.setStyleSheet("QPushButton { min-height: 28px; padding: 4px 10px; }")   # as the app's theme does
    dialog = _dialog(app, env, current={"m_a"})
    try:
        dialog.show()
        for _ in range(10):
            app.processEvents()
        assert dialog.cleanup_button.height() == CLEANUP_HEIGHT
        heights = {"change": dialog.change_root_button.height(), "scan": dialog.scan_root_button.height()}
        for row in dialog.listed_rows():
            heights[f"{row.key} action"] = row.action.height()
            heights[f"{row.key} more"] = row.more.height()
        assert set(heights.values()) == {BUTTON_HEIGHT}, heights
    finally:
        _close(app, dialog)
        app.setStyleSheet(previous)


# ---------------------------------------------------------------- review round 1 (2026-12-10)

def test_a_failed_scan_says_unfinished_and_the_window_still_works(app, env, monkeypatch):
    """Review 2026-12-10: the scan of the installed things had no error handling. On an error the
    window stayed on 「正在看…」, and refresh() or closing raised 'Internal C++ object already deleted'."""
    from twobyteasr.local_models import model_storage
    from twobyteasr.local_models.storage_leftovers import size_text
    _install(env, "m_a", 5000)
    real = model_storage.scan_storage
    calls = []

    def failing_once(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise OSError("磁盘读不了")
        return real(*args, **kwargs)
    monkeypatch.setattr(model_storage, "scan_storage", failing_once)
    dialog = _dialog(app, env, wait=False)
    try:
        _wait(app, lambda: dialog._scanner is None and dialog._leftovers is not None, seconds=10)
        assert not dialog.loading_label.isVisibleTo(dialog)
        assert dialog.used_label.text().startswith("统计未完成")
        assert "磁盘读不了" in dialog.used_label.toolTip()
        assert dialog.list_heading.text() == "已安装 · 统计未完成"
        assert dialog.empty_label.isVisibleTo(dialog) and "统计未完成" in dialog.empty_label.text()
        dialog.refresh()                                   # works again
        _wait(app, lambda: dialog._scanner is None and dialog._leftovers is not None, seconds=10)
        assert [row.key for row in dialog.listed_rows()] == ["m_a"]
        assert dialog.used_label.text() == size_text(5000) and dialog.used_label.toolTip() == ""
        dialog.show()
        app.processEvents()
        dialog.reject()                                    # and closes
        assert not dialog.isVisible()
    finally:
        _close(app, dialog)


@pytest.mark.parametrize("kind", ["downloads", "history", "runtimes"])
def test_a_kind_of_old_files_not_checked_never_reads_as_complete(app, env, monkeypatch, kind):
    """Review 2026-12-10: when one leftover scan failed, the big number looked complete and the
    button said 「没有用不到的旧文件」. A failed runtime scan also drops the kept runtimes out of 运行环境."""
    from twobyteasr.local_models import storage_leftovers
    from twobyteasr.local_models.storage_leftovers import size_text
    _install(env, "m_a", 5000)

    def broken(*args, **kwargs):
        raise OSError("读不了")
    monkeypatch.setattr(storage_leftovers, f"scan_{kind}", broken)
    dialog = _dialog(app, env)
    try:
        button = dialog.cleanup_button
        assert dialog.usage.incomplete
        assert dialog.used_label.text() == f"统计未完成（已知 {size_text(5000)}）"
        assert "读不了" in dialog.used_label.toolTip()
        assert dialog.legend_labels["leftovers"].text().endswith("有一项没查完")
        assert (button.text(), button.isEnabled()) == ("有一项没查完", False)
        assert "读不了" in button.toolTip()
    finally:
        _close(app, dialog)


def test_what_was_found_is_still_offered_when_another_kind_was_not_checked(app, env, monkeypatch):
    from twobyteasr.local_models import storage_leftovers
    from twobyteasr.local_models.storage_leftovers import size_text
    _download_residue(env, size=3000)

    def broken(*args, **kwargs):
        raise OSError("读不了")
    monkeypatch.setattr(storage_leftovers, "scan_history", broken)
    dialog = _dialog(app, env)
    try:
        assert dialog.cleanup_button.text() == "清理用不到的文件 · 可腾出 " + size_text(3000)
        assert dialog.cleanup_button.isEnabled() and dialog.usage.incomplete
        assert dialog.legend_labels["leftovers"].text() == f"用不到的旧文件 {size_text(3000)} · 有一项没查完"
    finally:
        _close(app, dialog)


def test_closing_during_a_cleanup_still_shows_what_happened(app, env, monkeypatch):
    """Review 2026-12-10: closing the window while the files were being deleted dropped the summary,
    so failures never reached the user."""
    import threading
    from twobyteasr.local_models import storage_cleanup_dialog, storage_leftovers
    residue = _download_residue(env, size=3000)
    release = threading.Event()
    real = storage_leftovers.remove_ticked

    def slow(*args, **kwargs):
        release.wait(10)
        return real(*args, **kwargs)
    monkeypatch.setattr(storage_leftovers, "remove_ticked", slow)
    monkeypatch.setattr(storage_cleanup_dialog, "ask_cleanup", lambda parent, leftovers: ["downloads"])
    summaries = []
    monkeypatch.setattr(storage_cleanup_dialog, "show_cleanup_summary",
                        lambda parent, outcomes, error="": summaries.append((parent, outcomes, error)))
    owner = QWidget()
    dialog = _dialog(app, env, parent=owner)
    try:
        dialog.show()
        app.processEvents()
        dialog.cleanup_button.click()
        assert dialog._action_worker is not None
        dialog.reject()                                    # closed while the files are being deleted
        assert not dialog.isVisible()
        release.set()
        _wait(app, lambda: summaries and dialog._action_worker is None)
        parent, outcomes, error = summaries[0]
        assert parent is owner and not error and outcomes[0].removed == 1 and not residue.exists()
    finally:
        release.set()
        _close(app, dialog)
        owner.deleteLater()


def test_a_refresh_during_a_scan_forgets_the_old_files_found(app, env, monkeypatch):
    """Review 2026-12-10: refresh() came back early while a scan ran and kept what an earlier round
    had found (the state is set by hand here)."""
    import threading
    from twobyteasr.local_models import model_storage
    _download_residue(env, size=3000)
    dialog = _dialog(app, env)
    release = threading.Event()
    real = model_storage.scan_storage
    monkeypatch.setattr(model_storage, "scan_storage", lambda *a, **k: release.wait(10) and real(*a, **k))
    try:
        found = dialog._leftovers
        dialog.refresh()                                   # a scan runs now
        dialog._leftovers = found                          # what an earlier round had found
        dialog.refresh()                                   # comes back early: the scan still runs
        assert dialog._leftovers is None and not dialog.cleanup_button.isEnabled()
        assert dialog.cleanup_button.text() == "正在看有没有用不到的旧文件…"
    finally:
        release.set()
        _wait(app, lambda: dialog._scanner is None and dialog._leftovers is not None)
        _close(app, dialog)


def test_a_result_from_an_older_scan_is_dropped(app, env, monkeypatch):
    import threading
    from twobyteasr.local_models import model_storage
    _install(env, "m_a", 5000)
    dialog = _dialog(app, env)
    release = threading.Event()
    real = model_storage.scan_storage
    monkeypatch.setattr(model_storage, "scan_storage", lambda *a, **k: release.wait(10) and real(*a, **k))
    try:
        dialog.refresh()
        running = dialog._scanner
        dialog._scan_completed(running.token - 1, model_storage.ScanFailed("old"))
        assert dialog._scanner is running and dialog._scan_error == ""
        dialog._leftovers_found(dialog._scan_token - 1, {})
        assert dialog._leftovers is None
    finally:
        release.set()
        _wait(app, lambda: dialog._scanner is None and dialog._leftovers is not None)
        _close(app, dialog)


def test_a_refresh_stops_the_old_files_scan_it_no_longer_waits_for(app, env, monkeypatch):
    """Review round 2 (2026-12-10): refresh() dropped an older look for old files but let it read on."""
    import threading
    from twobyteasr.local_models import storage_leftovers
    dialog = _dialog(app, env)
    release = threading.Event()
    real = storage_leftovers.scan_history
    monkeypatch.setattr(storage_leftovers, "scan_history", lambda *a, **k: (release.wait(10), real(*a, **k))[1])
    try:
        dialog.refresh()
        _wait(app, lambda: dialog._scanner is None and dialog._leftover_scan is not None)
        old = dialog._leftover_scan
        assert old.isRunning() and not old.stop.is_set()
        dialog.refresh()
        assert old.stop.is_set() and dialog._leftover_scan is not old
    finally:
        release.set()
        _wait(app, lambda: dialog._scanner is None and dialog._leftovers is not None)
        _close(app, dialog)


def test_cleanup_summary_says_shared_files_free_less(app):
    from twobyteasr.local_models.storage_cleanup_dialog import CleanupSummary
    from twobyteasr.local_models.storage_leftovers import Outcome
    summary = CleanupSummary(None, [Outcome("history", removed=1, freed_bytes=2000)])
    try:
        assert summary.caveat is not None and "共用" in summary.caveat.text()
        texts = " ".join(label.text() for label in summary.dialog.findChildren(QLabel))
        assert "硬链接" not in texts and "逻辑" not in texts
    finally:
        summary.dialog.deleteLater()
        app.processEvents()


def test_a_half_installed_model_that_cannot_be_measured_offers_no_uninstall(app, env, monkeypatch):
    """Review 2026-12-10: a model that is not installed but could not be measured was listed with an
    enabled 卸载."""
    from twobyteasr.local_models import model_storage
    _install(env, "m_a", 5000)
    half = env.models / KEYS["m_c"][0]
    half.mkdir()
    _write(half / "partial.bin", 100)                     # no weights.bin: not installed
    real = model_storage.directory_size

    def size(path, **kwargs):
        if Path(path).resolve() == half.resolve():
            raise PermissionError("denied")
        return real(path, **kwargs)
    monkeypatch.setattr(model_storage, "directory_size", size)
    dialog = _dialog(app, env)
    try:
        assert [row.key for row in dialog.listed_rows()] == ["m_a", "m_c"]     # nothing else is listed
        row = dialog.listed_rows()[1]
        assert row.size_label.text() == "统计未完成"
        assert not row.action.isEnabled() and "不能卸载" in row.action.toolTip()
        row.action.click()
        assert dialog.uninstall_calls == []
    finally:
        _close(app, dialog)


def test_the_download_list_says_the_cleanup_looks_again(env):
    from twobyteasr.local_models.storage_leftovers import preview_lines, scan_all
    _download_residue(env, size=3000)
    lines = preview_lines(scan_all(env.install)["downloads"])
    assert "以那时实际找到的为准" in lines[0]


def test_a_task_that_starts_during_the_download_cleanup_leaves_the_downloads_alone(env):
    """Review 2026-12-10: the download cleanup checked for a running model task once, before it began;
    the other two kinds check again before each file (a task may start meanwhile)."""
    from twobyteasr.local_models import storage_leftovers
    residue = _download_residue(env, size=3000)
    found = storage_leftovers.scan_all(env.install)["downloads"]
    with pytest.raises(BlockingIOError, match="请等待模型推理、下载、安装或修复结束。"):
        storage_leftovers.remove(found, install_root=env.install, busy=lambda: True)
    checks = []

    def busy():
        checks.append(1)
        return len(checks) > 1                  # free when the cleanup starts, a task has started since
    result, = storage_leftovers.remove(found, install_root=env.install, busy=busy)
    assert residue.exists() and result["removed"] == [] and result["skipped"]
    result, = storage_leftovers.remove(found, install_root=env.install, busy=lambda: False)
    assert not residue.exists() and result["removed"] == [str(residue)]


def test_strings_of_this_window_have_english_and_japanese():
    from twobyteasr.i18n import translate
    for text in ("请等待模型推理、下载、安装或修复结束。", "目录不可访问，统计未完成",
                 "校验通过", "校验失败", "有一项没查完", "没有查完", "…还有 {count} 个文件"):
        assert translate(text, "en") != text and translate(text, "ja") != text, text


def test_a_stopped_leftover_scan_ends_early_and_says_so(env, monkeypatch):
    from twobyteasr.local_models import storage_leftovers
    called = []
    monkeypatch.setattr(storage_leftovers, "scan_history", lambda *a, **k: called.append(1))
    found = storage_leftovers.scan_all(env.install, stop=lambda: True)
    assert called == [] and all(found[kind].error for kind in storage_leftovers.KINDS)


EXIT_PROBE = '''
import os, sys, time
from pathlib import Path
from PySide6.QtWidgets import QApplication
app = QApplication([])
from twobyteasr.local_models import model_storage, storage_leftovers
storage_leftovers.scan_history = lambda *a, **k: time.sleep(8)    # one step that cannot be cut short
model_storage.SCAN_EXIT_WAIT_MS = 300
thread = model_storage._LeftoverScanThread(Path(sys.argv[1]), 1)
model_storage._LIVE_SCANS.add(thread)
thread.start()
time.sleep(.5)
print("leaving", flush=True)
'''


def test_a_scan_still_reading_at_exit_does_not_crash_the_program(env):
    """Review 2026-12-10: a leftover scan longer than the 5 s wait was still running at teardown, and
    Qt ends the program with an error when a running QThread is destroyed."""
    import subprocess
    import sys
    script = env.tmp / "exit_probe.py"
    script.write_text(EXIT_PROBE, "utf-8")
    tree = Path(__file__).resolve().parents[1]
    child_env = dict(os.environ, PYTHONPATH=str(tree), QT_QPA_PLATFORM="offscreen")
    started = time.monotonic()
    done = subprocess.run([sys.executable, "-X", "utf8", str(script), str(env.install)], cwd=tree, env=child_env,
                          capture_output=True, text=True, timeout=60)
    assert (done.returncode, done.stdout.strip()) == (0, "leaving"), done.stderr[-2000:]
    assert time.monotonic() - started < 7


QUIT_PROBE = '''
import sys, time
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget
app = QApplication([])
from twobyteasr.local_models.model_storage import ModelStorageDialog
owner = QWidget()
dialog = ModelStorageDialog(Path(sys.argv[1]), [], set, lambda *a: None, lambda key: None, parent=owner)
shown = []
dialog._run_action(lambda: time.sleep(2) or "deleted", shown.append)    # a deletion that takes a while
worker = dialog._action_worker
dialog.reject()                                   # closed meanwhile: the window only hides
QTimer.singleShot(200, app.quit)                  # then the program is closed
app.exec()
print("finished" if worker.isFinished() else "running", len(shown), flush=True)
'''


def test_quitting_during_a_storage_action_waits_for_it_instead_of_aborting(env):
    """Review 2026-12-10: the deletion runs on a QThread that is the storage window's child. Closing the
    window only hides it, and nothing waited for the thread when the program was closed: Qt destroyed it
    while it ran and aborted the whole program (exit 0xC0000409), cutting the deletion off midway."""
    import subprocess
    import sys
    script = env.tmp / "quit_probe.py"
    script.write_text(QUIT_PROBE, "utf-8")
    tree = Path(__file__).resolve().parents[1]
    child_env = dict(os.environ, PYTHONPATH=str(tree), QT_QPA_PLATFORM="offscreen")
    done = subprocess.run([sys.executable, "-X", "utf8", str(script), str(env.install)], cwd=tree, env=child_env,
                          capture_output=True, text=True, timeout=60)
    # Ended normally, after the action; its result is not shown once the program is ending.
    assert (done.returncode, done.stdout.strip()) == (0, "finished 0"), done.stderr[-2000:]


# ---------------------------------------------------------------- the uninstall question and result (2026-12-10)

def _press_the_list_then_enter(app, window, list_button, tiles) -> dict:
    """Opens the real window, clicks 「看清单」 with the mouse, presses Enter. What the default was then,
    and whether Enter closed the window (else it is closed after 1.5 s)."""
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    seen = {}

    def press():
        window.activateWindow()                       # a click moves focus only in the active window
        QTest.qWaitForWindowActive(window, 2000)
        QTest.mouseClick(list_button, Qt.MouseButton.LeftButton)
        seen["focus_on_list"] = app.focusWidget() is list_button
        seen["default"] = [value for value, tile in tiles.items() if tile.isDefault()]
        QTest.keyClick(app.focusWidget() or window, Qt.Key.Key_Return)
        seen["closed_by_enter"] = not window.isVisible()
        if window.isVisible():
            QTimer.singleShot(1500, window.reject)
    QTimer.singleShot(0, press)
    return seen


@pytest.mark.parametrize("language", ["zh", "zh-Hant", "en", "ja"])
def test_opening_the_list_leaves_cancel_the_default(app, env, tmp_path, monkeypatch, language):
    """Real window, review round 2 (2026-12-10): clicking 「看清单」 made it the default button (Qt's
    auto-default on focus), so 取消 lost its frame and Enter toggled the list instead of cancelling."""
    from twobyteasr import i18n
    from twobyteasr.local_models import removal_prompts
    monkeypatch.setattr(i18n, "_CURRENT_LANGUAGE_CACHE", language)
    from twobyteasr.local_models.model_removal import RemovalPlan
    from twobyteasr.local_models.storage_cleanup_dialog import CleanupChecklist
    from twobyteasr.local_models.storage_leftovers import scan_all
    root = tmp_path / "Model-A"
    prompt = removal_prompts.RemovalPrompt(None, removal_prompts.model_question(
        "Model-A", RemovalPlan("m_a", root, (root / "weights.bin",), 3000, 3000, installed_bytes=3000)))
    try:
        seen = _press_the_list_then_enter(app, prompt.dialog, prompt.list_button, prompt.tiles)
        assert prompt.exec() == "cancel"
        assert seen == dict(focus_on_list=True, default=["cancel"], closed_by_enter=True)
        assert not prompt.listing.isHidden()                 # opened by the click, not closed again by Enter
    finally:
        prompt.dialog.deleteLater()
        app.processEvents()
    _download_residue(env, size=3000)
    found = scan_all(env.install)
    checklist = CleanupChecklist(None, [found[key] for key in ("downloads", "history", "runtimes")])
    try:
        tiles = {"confirm": checklist.confirm_button, "cancel": checklist.cancel_button}
        seen = _press_the_list_then_enter(app, checklist.dialog, checklist.list_buttons["downloads"], tiles)
        checklist.dialog.exec()
        assert seen == dict(focus_on_list=True, default=["cancel"], closed_by_enter=True)
        assert checklist.result is None and not checklist.lists["downloads"].isHidden()   # nothing chosen
    finally:
        checklist.dialog.deleteLater()
        app.processEvents()


def test_the_uninstall_question_and_result_are_plain_and_keep_every_fact(app, tmp_path):
    """User 2026-12-10: the old system box said 「模型文件总逻辑大小」「硬链接的实际空间由其他引用决定」.
    The candy question says it in plain words; every fact of the old box is behind 「看清单」."""
    from PySide6.QtCore import QTimer
    from twobyteasr.local_models import removal_prompts
    from twobyteasr.local_models.model_removal import RemovalPlan, RemovalResult
    from twobyteasr.local_models.storage_leftovers import size_text
    root = tmp_path / "Model-A"
    plan = RemovalPlan("m_a", root, (root / "weights.bin", root / "sub" / "config.json"), 3000, 2000,
                       retained=(root / "notes.txt",), installed_bytes=3500)
    prompt = removal_prompts.RemovalPrompt(None, removal_prompts.model_question("Model-A 模型", plan))
    try:
        assert prompt.heading.text() == "卸载 Model-A 模型？"
        first = prompt.sentences[0].text()
        assert "2 个文件" in first and size_text(3000) in first and size_text(2000) in first and "共用" in first
        assert "1 个" in first                                         # the file that stays
        assert any("不进回收站" in label.text() and "不留备份" in label.text() and "模型工坊重新下载" in label.text()
                   for label in prompt.sentences)
        assert [tile.title.text() for tile in prompt.tiles.values()] == ["卸载", "取消"]
        assert prompt.tiles["confirm"].property("tone") == "drop" and prompt.tiles["cancel"].isDefault()
        assert prompt.listing.isHidden()
        prompt.list_button.click()
        listing = prompt.listing.toPlainText()
        assert not prompt.listing.isHidden() and str(root) in listing
        assert "weights.bin" in listing and str(Path("sub") / "config.json") in listing and "notes.txt" in listing
        assert size_text(3500) in listing                              # the folder's whole size, as the old box said
        assert "逻辑" not in prompt.text() and "硬链接" not in prompt.text()
        QTimer.singleShot(0, prompt.dialog.reject)                     # Esc / ✕: nothing is chosen
        assert prompt.exec() == "cancel"
    finally:
        prompt.dialog.deleteLater()
    result = RemovalResult(removed=["a", "b"], failures={str(root / "weights.bin"): "正在使用"}, logical_bytes=3000,
                           exclusive_bytes=3000, disk_free_delta=2900)
    notice = removal_prompts.RemovalPrompt(None, removal_prompts.model_result("Model-A 模型", result))
    try:
        assert notice.heading.text() == "Model-A 模型 没有全部删掉"
        assert list(notice.tiles) == ["ok", "retry"] and notice.tiles["ok"].isDefault()
        assert "正在使用" in notice.text() and "+" + size_text(2900) in notice.text()
    finally:
        notice.dialog.deleteLater()
        app.processEvents()
