from twobyteasr.app import bunny_events, onboarding


def test_existing_resident_setting_kept(monkeypatch):
    state = {bunny_events.KEY: {'resident': False}}
    monkeypatch.setattr(onboarding, 'load_state', lambda: state.copy())
    monkeypatch.setattr(onboarding, 'save_state', state.update)
    prefs = bunny_events.load()
    assert not prefs['resident']
    assert prefs['hide_in_studio'] and prefs['animate']
    bunny_events.save({'hide_in_studio': False, 'animate': False})
    prefs = bunny_events.load()
    assert not any(prefs[key] for key in ('resident', 'hide_in_studio', 'animate'))


def test_project_load_editor_hub_and_quiet_day(monkeypatch):
    from types import SimpleNamespace
    home = object()
    current = home
    hub = object()
    layer = hub
    loading = SimpleNamespace(state='ready', path='project')
    studio = SimpleNamespace(workspace_layers=SimpleNamespace(currentWidget=lambda: layer), studio_empty=hub)
    window = SimpleNamespace(_studio_page_instance=studio, _studio_loading_session=loading,
                             pages=SimpleNamespace(currentWidget=lambda: current))
    values = dict(bunny_events.DEFAULTS)
    assert bunny_events.auto_visible(window, values)
    loading.state = 'preparing'
    assert not bunny_events.auto_visible(window, values)
    loading.path = ''
    assert bunny_events.auto_visible(window, values)
    current = studio
    loading.state = 'ready'
    assert bunny_events.auto_visible(window, values)
    layer = object()
    assert not bunny_events.auto_visible(window, values)
    values.update(hide_in_studio=False)
    assert bunny_events.auto_visible(window, values)
    values.update(quiet_day=bunny_events.today())
    assert not bunny_events.auto_visible(window, values)
    current = home
    assert not bunny_events.auto_visible(window, values)


def test_loading_perch_respects_policy(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.studio.studio_loading import StudioLoadingView
    values = dict(bunny_events.DEFAULTS)
    monkeypatch.setattr(bunny_events, 'load', lambda: values)
    states = {}
    view = SimpleNamespace(library_mode=False, live_bunny=False,
                           perch=SimpleNamespace(available=True, setVisible=lambda x: states.update(project=x)),
                           library_bunny=SimpleNamespace(available=True, setVisible=lambda x: states.update(hub=x)))
    StudioLoadingView._show_perch(view)
    assert not states['project']
    values.update(hide_in_studio=False)
    StudioLoadingView._show_perch(view)
    assert states['project']
    view.live_bunny = True
    StudioLoadingView._show_perch(view)
    assert not states['project']
    view.live_bunny = False
    view.library_mode = True
    StudioLoadingView._show_perch(view)
    assert states['hub']
    values.update(resident=False)
    StudioLoadingView._show_perch(view)
    assert not states['hub']


def test_suspended_chat_neither_speaks_nor_receives_hints():
    from types import SimpleNamespace as NS
    from twobyteasr.app import bunny_chat, bunny_resident
    said = []
    chat = NS(_owner_suspended=True, collapsed=True, puck=object(), fold_reason='start',
              voice=NS(say=lambda *a: said.append(a)), mascot=None)
    host = NS(window_=NS(_bunny_chat=chat))
    bunny_chat.BunnyChat._spoke(chat, '哈')
    assert not said
    chat.busy = False
    chat._awake = lambda: said.append('awake')
    chat.reveal_all = lambda: None
    chat.say = lambda *a: said.append('cheered')
    bunny_chat.BunnyChat.task_finished(chat, 1)
    assert not said
    assert bunny_resident.BunnyResident._folded_chat(host) is None
    chat._owner_suspended = False
    bunny_chat.BunnyChat._spoke(chat, '哈')
    assert len(said)==1
    assert bunny_resident.BunnyResident._folded_chat(host) is chat


def test_folded_carrier_survives_switch_during_startup(monkeypatch):
    from types import SimpleNamespace as NS
    from twobyteasr.app import bunny_chat
    from twobyteasr.design import frame_clock
    monkeypatch.setattr(frame_clock, 'hold_motion', lambda *a: None)
    calls = []
    for suspended in (True, False):
        puck = NS(docked=False, carrier=NS(isVisible=lambda: False), resume=lambda: calls.append('resume'))
        chat = NS(collapsed=True, _owner_suspended=suspended, puck=puck, _initial_mode_steps=None,
                  _sync_owner_visibility=lambda: None)
        host = NS(_bunny_chat_pending=chat)
        bunny_chat._publish_resident(host, chat, True)
        assert len(calls) == int(not suspended)


def test_enabling_residence_while_in_studio_installs_hidden_resident(monkeypatch):
    from types import SimpleNamespace as NS
    from twobyteasr.app import bunny_resident
    calls = []
    window = NS(_studio_loading_session=NS(state='preparing', path='sample'))
    monkeypatch.setattr(bunny_events, 'load', lambda: dict(bunny_events.DEFAULTS))
    monkeypatch.setattr(bunny_resident, 'auto_start_allowed', lambda: True)
    monkeypatch.setattr(bunny_resident, 'install', lambda *a, **kw: NS(sync=lambda: calls.append('synced')))
    bunny_resident.refresh_visibility(window)
    assert calls == ['synced']


def test_suppressed_undock_does_not_show_carrier():
    from types import SimpleNamespace as NS
    from PySide6.QtCore import QPointF
    from twobyteasr.app.bunny_puck import BunnyPuck
    shown = []
    nothing = lambda *a: None
    puck = NS(docked=True, chat=NS(_resident_suppressed=True, nest=NS(left=nothing)),
              home_timer=NS(stop=nothing), home_point=QPointF,
              mascot=NS(set_roomy=nothing, scale=1, life=None, room=QPointF()),
              phys=NS(pose=NS()), _sync_body=nothing,
              carrier=NS(cover=nothing, hold=nothing, show=lambda: shown.append(True), raise_=nothing))
    steps = BunnyPuck.undock_steps(puck)
    for _ in range(3):
        next(steps)
    assert not shown
