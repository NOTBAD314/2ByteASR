"""A paused multi-track studio renders in the background only when the user chose it (2026-12-11)."""
from PySide6.QtTest import QTest

from .test_w2b_effects_render_and_drag import app, sample, studio, wait_for  # noqa: F401  (fixtures)


def test_paused_studio_renders_by_itself_only_when_chosen(studio, monkeypatch):
    from twobyteasr.playback import render_cache_settings
    from twobyteasr.studio import studio_prerender
    page = studio
    assert len(page.project.video_tracks) > 1          # the automatic route would apply
    area = page._render_work_area
    started = []
    monkeypatch.setattr(studio_prerender, 'supervise', lambda request, *rest: started.append(request))
    try:
        render_cache_settings.configure({})
        assert not render_cache_settings.automatic() and render_cache_settings.options()[0]
        area.input_until = area.last_busy = 0
        for _ in range(12):
            area.poll(); QTest.qWait(40)
        assert not started and not area.running and area.action.isEnabled()

        # The setting turns the automatic route back on.
        render_cache_settings.configure({'render_cache_auto': True})
        area.input_until = area.last_busy = 0
        wait_for(lambda: (area.poll(), started)[1], 8)
        assert started[0]['automatic'] is True
    finally:
        render_cache_settings.configure({})
        area.running = False


def test_manual_render_still_runs_with_automatic_off(studio, monkeypatch):
    from twobyteasr.playback import render_cache_settings
    from twobyteasr.studio import studio_prerender
    area = studio._render_work_area
    started = []
    monkeypatch.setattr(studio_prerender, 'supervise', lambda request, *rest: started.append(request))
    try:
        render_cache_settings.configure({})
        area.input_until = 0
        area.request()
        wait_for(lambda: (area.poll(), started)[1], 8)
        assert started[0]['automatic'] is False
    finally:
        render_cache_settings.configure({})
        area.running = False
