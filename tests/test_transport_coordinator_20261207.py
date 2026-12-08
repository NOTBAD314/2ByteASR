"""One transport state for the page and its canvas."""
import os
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from twobyteasr.playback.transport_coordinator import Forwarded, SeekHold, TransportCoordinator, transport_of


def test_modes_follow_named_steps():
    t = TransportCoordinator()
    assert t.mode == 'source'
    assert t.refresh_after_edit(linear=False, domain='source') == 'mapped'
    assert not t.repair_domain('source')
    assert t.repair_domain('project') and t.mode == 'multitrack'
    assert t.refresh_after_edit(linear=False, domain='project') == 'multitrack'
    t.enter_primary(linear=False, switched=False)
    assert t.mode == 'mapped'
    t.enter_primary(linear=True, switched=False)        # the same clip keeps its mode
    assert t.mode == 'mapped'
    t.enter_primary(linear=True, switched=True)
    assert t.mode == 'source'
    t.enter_cut_preview()
    assert t.mode == 'cut_preview'


def test_a_cut_is_planned_and_taken_once():
    t = TransportCoordinator()
    token = (1, 2, 'clip')
    assert t.arm_cut(token) and not t.arm_cut(token)
    assert not t.take_cut((1, 3, 'clip'))
    assert t.take_cut(token) and not t.take_cut(token)
    t.arm_cut(token)
    t.cancel_cut()
    assert not t.take_cut(token)


def test_entering_a_gap_forgets_the_cut_and_prepares_the_exit_again():
    t = TransportCoordinator()
    t.arm_cut((1, 2, 'clip'))
    assert t.want_gap_exit(('plan', 4000)) and not t.want_gap_exit(('plan', 4000))
    t.enter_gap()
    assert t.mode == 'multitrack' and t.predicted_cut is None
    assert t.want_gap_exit(('plan', 4000))


def test_hold_ignores_the_resume_of_an_earlier_seek():
    now = [10.0]
    hold = SeekHold(clock=lambda: now[0])
    first = hold.begin()
    with hold.pausing():
        assert hold.entering
    assert not hold.entering
    second = hold.begin()
    assert not hold.current(first) and hold.current(second)
    now[0] = 10.25
    assert round(hold.end()) == 250
    assert not hold.current(second)


def test_phase():
    t = TransportCoordinator()
    canvas = SimpleNamespace(_paused=True, _clock_only=False, seek_hold=SeekHold())
    assert t.phase(canvas) == 'paused'
    canvas._paused = False
    assert t.phase(canvas) == 'playing'
    t.arm_cut((1,))
    assert t.phase(canvas) == 'cut_pending'
    canvas._clock_only = True
    assert t.phase(canvas) == 'gap'
    canvas.seek_hold.begin()
    canvas._paused = True                   # the hold's own pause
    assert t.phase(canvas) == 'seek_hold'


def test_old_names_are_the_same_state():
    class Page:
        _playback_mode = Forwarded('transport', 'mode', TransportCoordinator)
    page, other = Page(), Page()
    page._playback_mode = 'mapped'
    assert transport_of(page).mode == 'mapped' and other._playback_mode == 'source'
    transport_of(page).enter_gap()
    assert page._playback_mode == 'multitrack'


def test_only_the_coordinator_changes_the_mode():
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]/'twobyteasr'
    writers = [f'{path.name}:{number}' for path in (root/'studio').glob('*.py')
               for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1)
               if re.search(r"\._(playback_mode|seek_hold_active|seek_hold_entering|predicted_cut_jump|gap_exit_prepared)\s*=[^=]", line)]
    assert writers == []
