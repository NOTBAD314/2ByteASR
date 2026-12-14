"""Delayed Chinese warmup must belong to a live source-text project."""
from types import SimpleNamespace
import pytest
from twobyteasr.studio.studio_readiness import StudioReadiness


@pytest.mark.parametrize('text,expected', [("Let's move over there.", False), ('先往這邊走', True)])
def test_only_source_chinese_needs_dictionary(text, expected, monkeypatch):
    calls = []
    monkeypatch.setattr('twobyteasr.subtitle_rules.stutter_cleanup.warm_text_analysis', lambda: calls.append(1))
    project = SimpleNamespace(cues=[SimpleNamespace(text=text)],
                              generation_metadata={'translations': {'c0': '中文譯文'}})
    state = SimpleNamespace(generation=2, ready=True, page=SimpleNamespace(project=project))
    StudioReadiness._warm_text_analysis(state, 2)
    assert bool(calls) == expected


@pytest.mark.parametrize('epoch,ready,closing', [(1, True, False), (2, False, False), (2, True, True)])
def test_stale_or_closed_opening_cannot_start_dictionary(epoch, ready, closing, monkeypatch):
    monkeypatch.setattr('twobyteasr.subtitle_rules.stutter_cleanup.warm_text_analysis',
                        lambda: pytest.fail('stale callback started work'))
    state = SimpleNamespace(generation=2, ready=ready, page=SimpleNamespace(
        project=SimpleNamespace(cues=[SimpleNamespace(text='中文')]), _close_requested=closing))
    StudioReadiness._warm_text_analysis(state, epoch)


def test_dictionary_warmup_waits_for_playback_and_input_then_checks_open_epoch(monkeypatch):
    from twobyteasr.studio import studio_readiness

    scheduled = []
    warmed = []
    input_busy = [False]
    monkeypatch.setattr(studio_readiness.QTimer, 'singleShot',
                        lambda _delay, _owner, callback: scheduled.append(callback))
    monkeypatch.setattr('twobyteasr.playback.playback_gc_budget.input_collection_deferred',
                        lambda: input_busy[0])
    monkeypatch.setattr('twobyteasr.subtitle_rules.stutter_cleanup.warm_text_analysis',
                        lambda: warmed.append(True))
    page = SimpleNamespace(project=SimpleNamespace(cues=[SimpleNamespace(text='中文')]),
                           video=SimpleNamespace(playback_intended=True))
    state = SimpleNamespace(generation=2, ready=True, page=page)
    state._warm_text_analysis = lambda epoch: StudioReadiness._warm_text_analysis(state, epoch)

    state._warm_text_analysis(2)
    assert len(scheduled) == 1 and not warmed
    page.video.playback_intended = False
    input_busy[0] = True
    scheduled.pop()()
    assert len(scheduled) == 1 and not warmed

    input_busy[0] = False
    # Even with no collection hold, a recent selection needs the GUI.
    page._last_editor_input = studio_readiness.time.perf_counter()
    scheduled.pop()()
    assert len(scheduled) == 1 and not warmed
    page._last_editor_input -= 2
    page._timeline_scrub_active = True
    scheduled.pop()()
    assert len(scheduled) == 1 and not warmed
    page._timeline_scrub_active = False
    page.timeline = SimpleNamespace(_last_view_input=studio_readiness.time.perf_counter())
    scheduled.pop()()
    assert len(scheduled) == 1 and not warmed
    page.timeline._last_view_input -= 2
    page.cue_table = SimpleNamespace(_last_scroll_at=studio_readiness.time.perf_counter())
    scheduled.pop()()
    assert len(scheduled) == 1 and not warmed
    page.cue_table._last_scroll_at -= 2
    monkeypatch.setattr('twobyteasr.design.transitions.recent_transition', lambda _seconds: True)
    scheduled.pop()()
    assert len(scheduled) == 1 and not warmed
    monkeypatch.setattr('twobyteasr.design.transitions.recent_transition', lambda _seconds: False)
    state.generation = 3
    scheduled.pop()()
    assert not scheduled and not warmed
    state._warm_text_analysis(3)
    assert warmed == [True]


def test_first_scan_defers_the_dictionary_only_once_per_open(monkeypatch):
    from twobyteasr.studio import studio_readiness
    later, warmed = [], []
    monkeypatch.setattr(studio_readiness.QTimer, 'singleShot', lambda ms, owner, fn: later.append(fn))
    monkeypatch.setattr('twobyteasr.playback.playback_gc_budget.input_collection_deferred', lambda: False)
    monkeypatch.setattr('twobyteasr.subtitle_rules.stutter_cleanup.warm_text_analysis', lambda: warmed.append(True))
    page = SimpleNamespace(project=SimpleNamespace(cues=[SimpleNamespace(text="中文")]),
                           _qc_worker=SimpleNamespace(submitted=1, completed=0))
    gate = SimpleNamespace(generation=1, ready=True, page=page)
    gate._warm_text_analysis = lambda epoch: StudioReadiness._warm_text_analysis(gate, epoch)
    gate._warm_text_analysis(1)
    assert len(later) == 1 and not warmed
    later.pop()()
    assert not later and warmed == [True]
