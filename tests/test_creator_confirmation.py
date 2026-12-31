"""Exercise the existing library dialog, restart boundary and rollback, without providers."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt

from tests.test_studio_glossary_current_review import Page, actual_store, project
from twobyteasr.studio.studio_find_replace import GlossaryReviewDialog
from twobyteasr.studio.creator_review import storage
from twobyteasr.glossary.creator_memory import Choice


def test_saved_association_requires_a_second_opt_in(actual_store):
    app = QApplication.instance() or QApplication([])
    p = project("奥特曼守住")
    page = Page(p)
    dialog = GlossaryReviewDialog(page)
    dialog.show()
    dialog._do_preview()
    hit = next(dialog.preview.item(i) for i in range(dialog.preview.count())
               if dialog.preview.item(i).data(Qt.UserRole+1)["surface"] == "奥特曼")
    dialog.preview.setCurrentItem(hit)
    dialog.associate_button.click()
    form = dialog._association_dialog
    form.canonical_combo.setEditText("奥特慢")
    assert form.save_button.isEnabled()
    form.save_button.click()
    assert p.cues[0].text == "奥特曼守住"
    db = storage()
    assert not db.inventory()
    dialog.creator_button.click()
    m = dialog.creator_review
    if not m.active:
        m.toggle.click()
    assert m.pending.kind == "name" and m.pending.target == "奥特慢"
    m.cancel.click()
    assert not db.inventory()
    dialog.creator_button.click()
    m = dialog.creator_review
    m.remember.click()
    records = db.inventory()
    assert len(records) == 1 and records[0][1].target == "奥特慢"
    assert p.cues[0].text == "奥特曼守住" and page.session.undo_stack.count() == 0
    m.cancel.click()
    dialog.reject()
    page.close()
    assert db.forget(records[0][0])
    app.processEvents()


def test_offline_process_reopen_and_disable(tmp_path):
    from twobyteasr.runtime_paths import user_data_root
    db = storage()
    assert db.path.is_relative_to(user_data_root())
    db.set_enabled(True)
    item = Choice("name", "小林", "晓琳", "ep-5", "c2", "series", "重开", "晓琳")
    key = db.record(item, origin="user_edit", decision="remember")
    code = """
import sys
from twobyteasr.studio.creator_review import storage
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
p = SubtitleProject(media=StudioMedia('mock.mp4', duration_ms=5000), project_id='ep-6',
                    cues=[StudioCue('a', 0, 1000, '小林')])
db = storage()
assert str(db.path) == sys.argv[1]
batch = db.preview(p, glossary=(), series='重开')
print('restart',db.enabled, len(batch.rows), flush=True)
assert [int(db.enabled), len(batch.rows), len(db.inventory())] == list(map(int,sys.argv[2:]))
assert p.cues[0].text == '小林'
"""
    def check(*state):
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join((env.get("PYTHONPATH", ""), str(Path(__file__).resolve().parents[1])))
        subprocess.run([sys.executable, "-B", "-c", code, str(db.path), *map(str, state)],
                       env=env, cwd=tmp_path, check=True, timeout=24)
    check(1, 1, 1)
    db.set_enabled(False)
    check(0, 0, 1)
    db.forget(key)
    check(0, 0, 0)


def test_interrupted_forget_keeps_confirmed_record_and_scope(tmp_path):
    from twobyteasr.glossary.creator_memory import CreatorMemory
    db = CreatorMemory(tmp_path)
    db.set_enabled(True)
    p = project("小林来了")
    db.bind_series(p, "访谈")
    key = db.record(Choice("correction", "小林", "晓琳", p.project_id, "a"),
                    origin="user_edit", decision="remember")
    with sqlite3.connect(db.path) as conn:
        conn.execute("CREATE TRIGGER interrupt BEFORE UPDATE ON consent BEGIN SELECT RAISE(ABORT,'interrupted'); END")
    with pytest.raises(sqlite3.IntegrityError):
        db.forget(key)
    with pytest.raises(sqlite3.IntegrityError):
        db.bind_series(p, "错误范围")
    reopened = CreatorMemory(tmp_path)
    assert reopened.inventory()[0][0] == key and reopened.series_for(p) == "访谈"
