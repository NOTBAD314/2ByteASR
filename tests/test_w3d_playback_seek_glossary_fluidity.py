"""Short synthetic event-path budgets; physical presentation requires the headed probe."""
import math
from time import perf_counter
from types import SimpleNamespace

from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def percentile95(values):
    return sorted(values)[math.ceil(.95 * len(values)) - 1]


def test_filmstrip_yields_until_last_interaction_has_been_idle(tmp_path):
    from twobyteasr.studio.video_filmstrip import FilmstripCache, FilmstripView

    application = QApplication.instance() or QApplication([])
    cache = FilmstripCache(cache_root=tmp_path)
    notifications = []
    cache.updated.connect(notifications.append)
    try:
        cache.set_paused(True)
        cache.set_view([FilmstripView('flight.mp4', (0, 1000), owner='V1')])
        cell = next(iter(cache.wanted))
        before = cache.generation
        cache.set_playing(True)
        cache.set_interacting(True)
        cache.set_view([FilmstripView('landing.mp4', (2000,), owner='V1')])
        bitmap = QImage(32, 18, QImage.Format.Format_RGB32)
        for generation in (before, cache.generation):
            cache._accept(cell, bitmap, generation)
        cache.set_playing(False)
        QTest.qWait(280)
        assert cell not in cache.memory and notifications == [] and cache._suspended
        cache.set_interacting(False)
        QTest.qWait(130)
        cache.set_playing(True)
        QTest.qWait(140)
        assert notifications == []
        cache.set_playing(False)
        deadline = perf_counter() + .75
        while not notifications and perf_counter() < deadline:
            application.processEvents()
            QTest.qWait(10)
        assert notifications == ['resume'] and cache.views[0].source == 'landing.mp4'
        assert not cache._suspended
    finally:
        cache.close()
        application.processEvents()


def test_seek_dispatch_precedes_caption_work(monkeypatch):
    from tests.test_caption_seek_preparation import fixture
    from twobyteasr.studio.caption_seek_preparation import coordinate_caption_seek

    page, owner, *_ = fixture(monkeypatch)
    page._caption_seek_preparation = owner
    posts = []
    def unexpected(*args):
        raise AssertionError('pixel preparation blocked dispatch')
    monkeypatch.setattr(owner, '_capture', unexpected)
    monkeypatch.setattr(owner, '_prepare_caption', unexpected)
    page.video.controller.post_seek = lambda seconds: posts.append((seconds, perf_counter()))
    def seek(seconds, **kwargs):
        page.video.controller.post_seek(seconds)
        page.video._playback_clock.generation += 1
    page._seek_immediate = seek
    durations = []
    try:
        for target in range(1, 41):
            start = perf_counter()
            assert coordinate_caption_seek(page, target, True)
            assert posts[-1][0] == target
            durations.append(1000 * (posts[-1][1] - start))
        assert len(posts) == 40 and owner.pending['target'] == 40000
        print(f'seek_dispatch_p95_ms={percentile95(durations):.3f}')
        assert percentile95(durations) < 15
    finally:
        owner.cancel()


def test_native_seek_only_resumes_for_latest_caption_ack_and_clock(monkeypatch):
    from tests.test_caption_seek_preparation import fixture

    page, owner, _, _, decoder_ready, caption_ready, _ = fixture(monkeypatch)
    page.video.playback_intended = True
    publications = page.video._prepared_caption_publications
    try:
        for target in (1, 2):
            assert owner.request(target, True, transport_first=True)
        assert page.calls == [1., 2.]
        page._caption_scene.token = ('second', 2)
        publications.append(dict(applied=True, scene_token=('old',), sample_ms=42))
        decoder_ready[0] = caption_ready[0] = True
        owner.tick()
        assert owner.pending['target'] == 2000 and page.calls == [1., 2.]
        publications.append(dict(applied=True, scene_token=('second', 2), sample_ms=42))
        owner.tick()
        assert owner.pending is None and page.calls == [1., 2., ('paused', False)]
        assert owner.request(3, True, transport_first=True)
        page.video._playback_clock.generation += 1
        owner.tick()
        assert owner.pending is None and page.calls == [1., 2., ('paused', False), 3.]
    finally:
        owner.cancel()
        page.deleteLater()


def test_centered_cut_jump_follows_after_decoder_dispatch(tmp_path, monkeypatch):
    from tests.test_cut_jump_playback_20261127 import _close, _playing_page
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin

    page, cover = _playing_page(tmp_path, monkeypatch)
    events = []
    monkeypatch.setattr(page, '_playhead_centered', lambda: True)
    monkeypatch.setattr(StudioPlaybackFlowMixin, '_seek_immediate',
                        lambda _page, seconds, **kwargs: events.append(('seek', seconds, kwargs['cut_jump'])))
    monkeypatch.setattr(page.timeline, 'center_playhead',
                        lambda ms, *, force: events.append(('center', ms, force)))
    try:
        page._seek(40.0, cut_jump=True)
        assert events == [('seek', 40.0, True), ('center', 40000, True)] and not cover.calls
    finally:
        _close(page)


def test_5000_cues_double_speed_index_and_unchanged_active_set():
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
    from twobyteasr.projects.studio_runtime_state import state_for
    from twobyteasr.studio.studio_playback_flow import StudioPlaybackFlowMixin

    cues = [StudioCue(str(index), index * 240, index * 240 + 200, f'text {index}') for index in range(5000)]
    project = SubtitleProject(media=StudioMedia(''), cues=cues)
    changes = []
    timeline_changes = []
    session = SimpleNamespace(runtime=state_for(project), active_cue_id='', active_cue_ids=frozenset())
    page = SimpleNamespace(session=session, project=project, _cue_lookup={cue.id: cue for cue in cues},
        _follow_caption_editor=lambda *args, **kwargs: None, _playhead_target_rule=lambda: 'clock',
        cue_controller=SimpleNamespace(sync_playhead_target=lambda *args, **kwargs: None),
        _subtitle_track_visibility={}, cue_model=SimpleNamespace(set_active_cues=changes.append),
        timeline=SimpleNamespace(set_active_cues=timeline_changes.append))
    durations, expected_updates = [], []
    for section in (0, 2500, 4900):
        for frame in range(150):
            clock = section * 240 + round(frame * 2000 / 30)
            start = perf_counter()
            StudioPlaybackFlowMixin._update_active_cues(page, clock)
            durations.append((perf_counter() - start) * 1000)
            expected = frozenset([str(clock // 240)]) if clock % 240 < 200 else frozenset()
            assert expected == session.active_cue_ids
            if not expected_updates or expected_updates[-1] != expected:
                expected_updates.append(expected)
    assert changes == timeline_changes == expected_updates
    print(f'cue_projection_5000_p95_ms={percentile95(durations):.3f} updates={len(changes)}/{len(durations)}')
    assert percentile95(durations) < 1000 / 60


def test_adopt_500_via_button_one_undo(tmp_path):
    from tests.test_glossary_proofread import _page, _close, _issue, _save, _wait, _wait_saved
    from twobyteasr.projects.studio_project import load_project

    cues = [(f'cue{index}', 15 * index, 15 * index + 12, f'第{index}句古龙') for index in range(500)]
    path = _save(tmp_path, 'batch', cues)
    page = _page()
    try:
        page.open_task(str(path), load_project(path))
        assert _wait(page, 8) and len(page._rows) == 500
        for row in page._rows:
            row['issues'] = [_issue(row['base'], '古龙', '骨龙')]
        page._apply_filter()
        assert len(page.list.visible) == 500
        stack = page._live_stack()
        before = stack.index()
        start = perf_counter()
        page.select_all.click()
        elapsed = (perf_counter() - start) * 1000
        assert stack.index() == before + 1 and all('骨龙' in row['base'] for row in page._rows)
        page.undo_button.click()
        assert stack.index() == before and all('古龙' in row['base'] for row in page._rows)
        assert _wait_saved(page, 5)
        print(f'adopt_500_button_ms={elapsed:.2f} undo=1')
        assert elapsed < 80, f'500-cue button took {elapsed:.2f} ms'
    finally:
        _close(page)


def test_proofread_scroll_500_current_viewport_paint(tmp_path):
    from tests.test_glossary_proofread import APP, _close, _issue, _page, _save, _wait
    from twobyteasr.projects.studio_project import load_project

    cues = [(f'cue{index}', 100 * index, 100 * index + 90, f'第{index}句古龙') for index in range(500)]
    path = _save(tmp_path, 'scroll', cues)
    page = _page()
    try:
        page.resize(1280, 820)
        page.show()
        page.open_task(str(path), load_project(path))
        assert _wait(page, 8) and len(page._rows) == 500
        for row in page._rows:
            row['issues'] = [_issue(row['base'], '古龙', '骨龙')]
        page._apply_filter()
        APP.processEvents()
        view = page.list
        assert view.isVisible() and view.bar.maximum() > 1100
        initial = view.grab().toImage()
        durations = []
        for offset in range(32, 1100, 32):
            started = perf_counter()
            view.bar.setValue(offset)
            APP.processEvents()
            assert not view.grab().isNull()
            durations.append(1000 * (perf_counter() - started))
        assert view.grab().toImage() != initial
        print(f'proofread_scroll_p95_ms={percentile95(durations):.2f} max_ms={max(durations):.2f}')
        assert percentile95(durations) < 1000 / 60
    finally:
        _close(page)


def test_term_scroll_5000_current_viewport_paint():
    from PySide6.QtCore import QAbstractListModel, QModelIndex
    from twobyteasr.glossary.glossary_term_cards import TermCardView

    class Terms(QAbstractListModel):
        def rowCount(self, parent=QModelIndex()):
            return 0 if parent.isValid() else 5000

        def data(self, index, role):
            return None

        def data_for_row(self, row):
            return {'target': f'术语{row}', 'status': 'confirmed', 'heard': [f'候选{row}'], 'category': '角色'}

    application = QApplication.instance() or QApplication([])
    view = TermCardView()
    view.resize(960, 560)
    model = Terms(view)
    view.setModel(model)
    try:
        view.show()
        view.doItemsLayout()
        application.processEvents()
        scroll = view.verticalScrollBar()
        deadline = perf_counter() + 2
        while scroll.maximum() <= 1100 and perf_counter() < deadline:
            application.processEvents()
            QTest.qWait(5)
        assert scroll.maximum() > 1000
        initial = view.viewport().grab().toImage()
        durations = []
        for offset in range(32, 1100, 32):
            started = perf_counter()
            scroll.setValue(offset)
            application.processEvents()
            assert not view.viewport().grab().isNull()
            durations.append(1000 * (perf_counter() - started))
        assert view.viewport().grab().toImage() != initial
        print(f'term_scroll_p95_ms={percentile95(durations):.2f} max_ms={max(durations):.2f}')
        assert percentile95(durations) < 1000 / 60
    finally:
        view.close()


def test_resident_glossary_skips_reentry_but_external_changes_are_visible(tmp_path, monkeypatch):
    from tests.test_glossary_card_wall import page as make_page, legacy
    from twobyteasr.glossary.term_library_ui import TermLibraryPage

    fixture = make_page.__wrapped__(tmp_path, monkeypatch)
    dialog = next(fixture)
    shell = SimpleNamespace(_ensure_library=lambda: dialog)
    calls = []
    refresh = dialog._refresh_current_game

    def counted():
        calls.append(True)
        refresh()

    def enter():
        TermLibraryPage._select_initial(shell)
        QApplication.processEvents()

    try:
        monkeypatch.setattr(dialog, '_refresh_current_game', counted)
        enter()
        calls.clear()
        for _ in range(4):
            enter()
        print(f'resident_glossary_full_rebuilds={len(calls)}/4')
        assert not calls
        legacy.add_learned_mapping(dialog._library_key(), '外部写入', '外部正词', category='角色')
        enter()
        assert len(calls) == 1
        assert any(dialog._term_model.data_for_row(row).get('target') == '外部正词'
                   for row in range(dialog._term_model.rowCount()))
    finally:
        next(fixture, None)


def test_workshop_only_paints_current_registry_after_page_motion(monkeypatch):
    from tests.test_page_open_workshop import ROOT, _settings
    from twobyteasr.local_models import model_status_cache
    from twobyteasr.local_models.model_workshop import ModelWorkshopPage

    application = QApplication.instance() or QApplication([])
    page = ModelWorkshopPage(ROOT, _settings())
    pending, presented = [], []
    visible, authoritative = [True], [None]
    host = SimpleNamespace(_after_page_motion=lambda owner, callback: pending.append(callback))
    monkeypatch.setattr(page, 'window', lambda: host)
    monkeypatch.setattr(page, 'isVisible', lambda: visible[0])
    monkeypatch.setattr(page, '_present_registry', presented.append)
    monkeypatch.setattr(page, '_check_registry_in_background', lambda: None)
    monkeypatch.setattr(model_status_cache, 'registry_is_current', lambda root, value: value is authoritative[0])
    page._async_status = page._shown_once = True
    partial = SimpleNamespace(pending_keys=('part',))
    complete = SimpleNamespace(pending_keys=())
    try:
        authoritative[0] = partial
        page._registry_check_done(partial)
        assert page._registry_check_running
        authoritative[0] = complete
        page._registry_check_done(complete)
        assert not presented and not page._registry_check_running
        for callback in pending:
            callback()
        pending.clear()
        assert presented == [complete]
        for invalidated in (True, False):
            visible[0] = False
            authoritative[0] = partial
            page._registry_check_done(partial)
            assert not pending
            visible[0] = True
            page._check_after_entry_motion()
            if invalidated:
                authoritative[0] = complete
            pending.pop()()
            assert presented == ([complete] if invalidated else [complete, partial])
    finally:
        page.deleteLater()
        application.processEvents()


def test_carrier_only_reanchors_on_geometry_or_dpi_change(monkeypatch):
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app import floating_anchor
    from twobyteasr.app.bunny_puck import _Carrier

    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    carrier = _Carrier(owner, True)
    calls = []
    monkeypatch.setattr(floating_anchor, 'cover_window', lambda *args: calls.append(args))
    try:
        owner.show()
        carrier.show()
        app.processEvents()
        carrier.cover()
        calls.clear()
        for _ in range(100):
            carrier.cover()
        print(f'carrier_steady_native_reanchors={len(calls)}/100')
        assert not calls
        owner.resize(600, 410)
        app.processEvents()
        carrier.cover()
        assert len(calls) == 1
        app.sendEvent(carrier, QEvent(QEvent.Type.DevicePixelRatioChange))
        carrier.cover()
        assert len(calls) == 2
    finally:
        carrier.close()
        owner.close()


def test_overlay_damage_covers_old_and_new_sprite_not_whole_flight():
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QPixmap, QRegion
    from PySide6.QtWidgets import QWidget
    from twobyteasr.app.bunny_overlay import FxOverlay

    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.resize(900, 300)
    damage = []

    class Recorder(FxOverlay):
        def update(self, *args):
            damage.append(QRegion(*args) if args else QRegion(self.rect()))
            return super().update(*args)

    overlay = Recorder(parent)
    image = QPixmap(32, 12)
    image.fill(Qt.GlobalColor.white)
    try:
        parent.show()
        overlay.fly(image, QPointF(60, 140), QPointF(800, 140), 0, 1)
        app.processEvents()
        overlay.step(.03)
        region = damage[-1]
        point = overlay._flies[0].where(.03)[1].toPoint()
        assert region.contains(QPointF(60, 140).toPoint()) and region.contains(point)
        print(f'bunny_damage_rect_width_px={region.boundingRect().width()}')
        assert region.boundingRect().width() < 140
    finally:
        parent.close()
