"""Local consent, real analysis and candidate confirmation regression."""
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from twobyteasr.glossary.creator_memory import CreatorMemory, Choice, Outdated
from twobyteasr.projects.studio_project import (SubtitleProject, StudioMedia, StudioCue,
                                                 save_project, load_project)
from twobyteasr.studio import creator_review, highlight_workflow
from twobyteasr.studio.highlight_taste import project_choices, offer
from twobyteasr.studio.studio_edit_assembly import StudioEditAssemblyMixin
from twobyteasr.studio.studio_highlight_analyzer import analyze_highlights
from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
from twobyteasr.timeline.studio_edit_sequence import HighlightCandidate, sequence_of, store_sequence


def episode(path, name="held"):
    p = SubtitleProject(project_id=name, media=StudioMedia(path=str(path), duration_ms=60000),
                        cues=[StudioCue(str(i), 3000+i*2300, 5000+i*2300, text)
                              for i, text in enumerate(("我以為這裡是出口。", "結果門後是售票口。", "還得再買一張票。"))])
    p.validate()
    return p


def clips(p):
    result = []
    for i, (kind, title) in enumerate((("story", "探索地下室"), ("funny", "门后的售票员"),
                                       ("reaction", "第一次见到怪物"))):
        start = i * 15000 + 3000
        item = HighlightCandidate(kind, title, start, start + 6000, .8 - .01*i,
                                  source_path=p.media.path, source_duration_ms=60000,
                                  category=kind, context_in_ms=start-3000, context_out_ms=start+10000,
                                  key_moment_ms=start+2000, key_moment_ref="line",
                                  evidence=[dict(id="line", kind="subtitle", text="结果门后是售票口。",
                                                 start_ms=start+2000, end_ms=start+4000)])
        item.validate()
        result.append(item)
    return result


def remember(db, p, item, action):
    choice = offer(p, item, action, db.series_for(p))
    return db.record(choice, origin="manual_highlight", decision="remember")


def display(db, p, rows):
    shown, notes = project_choices(rows, db.highlight_choices(p))
    return [(c.id, c.clip_range) for c in shown], notes


def test_series_opposites_holdout_reopen_and_forget(tmp_path):
    held = episode(tmp_path/"held.mp4")
    rows = clips(held)
    seq = sequence_of(held)
    seq.clip_candidates = rows
    store_sequence(held, seq)
    path = save_project(held, tmp_path/"held.2byteproj")
    before = path.read_bytes()
    db = CreatorMemory(tmp_path/"profileA")
    raw, _ = display(db, held, rows)
    assert not db.path.exists()
    db.set_enabled(True)
    for series, accepted, rejected, lead, tail in (("迷宫", 1, 0, 4000, 3000), ("竞速", 0, 1, 500, 250)):
        train = episode(tmp_path/(series+".mp4"), series)
        db.bind_series(train, series)
        sample = clips(train)
        keys = [remember(db, train, sample[accepted], "accept"),
                remember(db, train, sample[rejected], "dislike")]
        cut = replace(sample[1], source_in_ms=20000-lead, source_out_ms=22000+tail, user_adjusted=True)
        keys.append(remember(db, train, cut, "trim"))
        assert all(keys)
        db.bind_series(held, series)
        opened = load_project(path)
        actual, notes = display(CreatorMemory(db.path.parent), opened, sequence_of(opened).clip_candidates)
        print(series, actual, notes)
        assert [x[0] for x in actual] == [rows[accepted].id, "reaction", rows[rejected].id]
        assert dict(actual)["funny"] == (20000-lead, 22000+tail)
        assert "铺垫" in notes["funny"] and "收尾" in notes["funny"]
        stranger = CreatorMemory(tmp_path/"profileB")
        stranger.set_enabled(True)
        stranger.bind_series(held, series)
        assert display(stranger, held, rows) == (raw, {})
        db.set_enabled(False)
        assert display(db, held, rows) == (raw, {})
        db.set_enabled(True)
        assert display(db, held, rows)[0] == actual
    for key in keys:
        assert db.forget(key)
    assert display(db, held, rows) == (raw, {})
    assert path.read_bytes() == before
    assert [(c.id, c.clip_range) for c in rows] == raw


def test_no_exposure_or_cross_binding(tmp_path):
    db = CreatorMemory(tmp_path)
    p = episode("synthetic.mp4")
    db.set_enabled(True)
    item = offer(p, clips(p)[0], "accept", "")
    for origin in ("visible", "clicked", "model", "manual_cut", "user_edit"):
        assert not db.record(item, origin=origin, decision="remember")
    assert not db.record(item, origin="manual_highlight", decision="once")
    db.bind_series(p, "another")
    with pytest.raises(Outdated):
        db.record(item, origin="manual_highlight", decision="remember")
    assert not db.inventory()


def test_actual_analysis_and_reason(tmp_path):
    p = episode(tmp_path/"episode.mp4")
    result = analyze_highlights(p, mode="subtitles", runtime_settings={})
    candidate, = result["candidates"]
    assert candidate.key_moment_ms == 5300
    original = candidate.to_dict()
    db = CreatorMemory(tmp_path)
    db.set_enabled(True)
    remember(db, p, candidate, "short")
    ranked, notes = display(db, p, [clips(p)[0], candidate])
    print("actual analysis", candidate.id, original["category"], ranked, notes)
    assert dict(ranked)[candidate.id] == (2000, 9600)
    assert candidate.to_dict() == original


def test_clamps_and_protected_slots(tmp_path):
    p = episode(tmp_path/"hold.mp4")
    a, b, c = clips(p)
    rows = [a, replace(b, status="accepted"), replace(b, user_adjusted=True),
            replace(b, user_confirmed=True), replace(b, range_status="unconfirmed"),
            replace(b, origin="manual"), b, c]
    pref = offer(p, b, "accept", "")
    result, _ = project_choices(rows, [pref, replace(pref, target="trim:99999:99999")])
    assert result[0].clip_range == (15000, 28000)
    assert result[1:6] == rows[1:6] and result[6] == a
    assert project_choices([replace(b, key_moment_ref="gone")],
                           [replace(pref, target="long")])[0][0].clip_range == b.clip_range
    many = [replace(b, id=str(i)) for i in range(1000)]
    assert project_choices(many, [pref])[0] == many


class Page(QWidget, StudioEditAssemblyMixin):
    def _sequence_changed(self, *args, **kwargs):
        # Unified document subscribers suppress this callback on undo.
        pass

    def _refresh_danmaku_status(self):
        self.highlight_panel.set_project_status(self.project)


@pytest.fixture
def panel_page(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    db = CreatorMemory(tmp_path/"user")
    monkeypatch.setattr(creator_review, "storage", lambda: db)
    page = Page()
    page.project = episode(tmp_path/"panel.mp4")
    page.timeline = SimpleNamespace(update=lambda: None)
    page.undo_stack = QUndoStack(page)
    page.highlight_panel = HighlightAssistantPanel(page)
    sequence_of(page.project).clip_candidates = clips(page.project)
    page._refresh_danmaku_status()
    page.highlight_panel.add_to_bin_requested.connect(lambda uid: page._set_candidate_status(uid, "accepted"))
    page.highlight_panel.ignore_requested.connect(lambda uid: page._set_candidate_status(uid, "ignored"))
    yield page, db
    page.close()
    page.deleteLater()
    app.processEvents()


def test_confirmation_preview_and_undo(panel_page):
    page, db = panel_page
    panel = page.highlight_panel
    p = page.project
    def first():
        return panel.results.itemWidget(panel.results.item(0))
    panel.taste_button.click()
    review = panel.creator_review
    review.toggle.click()
    review.close()
    first().accept_button.click()
    assert not db.inventory()
    panel.taste_button.click()
    review = panel.creator_review
    review.remember.click()
    assert len(db.inventory()) == 1, review.status.text()
    review.undo_memory.click()
    assert not db.inventory()
    review.close()
    page.undo_stack.undo()
    panel.ignore_requested.emit("story")
    panel.taste_button.click()
    review = panel.creator_review
    assert not review.remember.isEnabled()
    review.reason.setCurrentIndex(review.reason.findData("dislike"))
    review.remember.click()
    assert db.inventory()[0][1].target == "dislike"
    review.close()
    page.undo_stack.undo()
    assert first().candidate_id == "funny"
    panel.original_order.click()
    assert first().candidate_id == "story"
    panel.original_order.click()
    assert highlight_workflow.apply_range(page, "funny", 16000, 25000)
    panel.taste_button.click()
    review = panel.creator_review
    review.remember.click()
    assert db.inventory()[-1][1].target == "trim:4000:3000", review.status.text()
    review.close()
    page.undo_stack.undo()
    assert first()._candidate.clip_range == (16000, 25000)
    page.video = SimpleNamespace(set_paused=lambda pause: None)
    page._sync_play_button = lambda pause: None
    page._seek = lambda seconds: setattr(page, "seek", seconds)
    highlight_workflow.preview(page, "funny", play=False)
    assert page.seek == 16 and page.timeline._highlight_preview_range == (16000, 25000)
    first().accept_button.click()
    assert sequence_of(p).clip_candidates[1].clip_range == (16000, 25000)
    assert not sequence_of(p).clip_candidates[1].user_confirmed
    page.undo_stack.undo()
    assert sequence_of(p).clip_candidates[1].clip_range == (18000, 24000)
    panel.taste_button.click()
    review = panel.creator_review
    for _ in range(2):
        review.manage.click()
        review.results.item(0).setCheckState(Qt.Checked)
        review.forget.click()
    assert not db.inventory() and first().candidate_id == "story"
    review.close()


def test_unreadable_and_changed_memory(panel_page):
    page, db = panel_page
    panel = page.highlight_panel
    db.set_enabled(True)
    key = remember(db, page.project, clips(page.project)[1], "accept")
    panel.refresh_taste()
    db.forget(key)
    page._set_candidate_status("funny", "accepted")
    assert page.undo_stack.count() == 0
    db.path.write_bytes(b"malformed fixture")
    panel.refresh_taste()
    assert panel.results.itemWidget(panel.results.item(0)).candidate_id == "story"
    assert "不可用" in panel.taste_button.text()


def test_real_opposite_evidence_shapes_and_trim(tmp_path):
    p = episode(tmp_path/"actual.mp4")
    p.cues += [StudioCue("b"+str(i), 35000+i*2300, 37000+i*2300, text)
               for i, text in enumerate(("没想到这里还有售票口。", "我還得再買一張票。", "店員問我要不要年票。"))]
    p.cues.append(StudioCue("outro", 55000, 56500, "好，继续往前走。"))
    p.validate()
    rows = analyze_highlights(p, mode="subtitles", runtime_settings={})["candidates"]
    from twobyteasr.studio.highlight_taste import topic
    print("paired local analysis", [(r.id, r.clip_range, topic(r), r.key_moment_ms) for r in rows])
    assert {topic(r) for r in rows} == {"direct", "dialogue"}
    raw = [r.to_dict() for r in rows]
    setup = next(r for r in rows if topic(r) == "dialogue")
    shortened = replace(setup, user_adjusted=True, source_in_ms=setup.key_moment_ms)
    assert offer(p, shortened, "trim", "", original=setup).source == "dialogue"
    for favored in rows:
        db = CreatorMemory(tmp_path/favored.id)
        db.set_enabled(True)
        remember(db, p, favored, "accept")
        assert display(db, p, rows)[0][0][0] == favored.id
    assert [r.to_dict() for r in rows] == raw


def test_switch_profile_discards_unsaved_choice(panel_page, tmp_path, monkeypatch):
    page, db = panel_page
    panel = page.highlight_panel
    db.set_enabled(True)
    panel.ignore_requested.emit("story")
    assert panel.pending_taste()
    stranger = CreatorMemory(tmp_path/"new-profile")
    stranger.set_enabled(True)
    monkeypatch.setattr(creator_review, "storage", lambda: stranger)
    panel.taste_button.click()
    assert not panel.creator_review.remember.isEnabled()
    assert not stranger.inventory()
    panel.creator_review.close()


def test_unrelated_cut_or_stale_editor_cannot_change_the_range(panel_page):
    page, db = panel_page
    p = page.project
    db.set_enabled(True)
    db.record(Choice("cut", "停顿", "remove", p.project_id, "manual"),
              origin="manual_cut", decision="remember")
    rows = sequence_of(p).clip_candidates
    assert project_choices(rows, db.highlight_choices(p)) == (rows, {})
    page.highlight_panel.refresh_taste()
    highlight_workflow.edit_range(page, "funny")
    editor = page._highlight_range_editor
    editor.range_fields[0].setText("00:00:15.000")
    remember(db, p, rows[1], "short")
    page.highlight_panel.refresh_taste()
    from PySide6.QtWidgets import QPushButton
    next(b for b in editor.findChildren(QPushButton) if b.objectName() == "studioPrimary").click()
    assert page.undo_stack.count() == 0
    editor.close()
