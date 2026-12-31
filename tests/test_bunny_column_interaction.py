"""Card appearance may be refreshed without restyling a whole unchanged Qt subtree."""
from types import SimpleNamespace
from unittest.mock import Mock

from twobyteasr.app import bunny_side as side
from twobyteasr.app import bunny_side_chat as column


def test_same_column_keeps_sheet_but_refits_labels(monkeypatch):
    view = Mock()
    view.rows_widgets.return_value = [Mock()]
    view.findChildren.return_value = []
    view.styleSheet.return_value = "dark"
    monkeypatch.setattr(side, "side_sheet", lambda: "dark")
    side.SideView.dress(view)
    view.setStyleSheet.assert_not_called()
    view.rows_widgets.return_value[0].dress.assert_called_once()
    view.refit.assert_called_once()
    view.update.assert_called_once()
    monkeypatch.setattr(side, "side_sheet", lambda: "light")
    side.SideView.dress(view)
    view.setStyleSheet.assert_called_once_with("light")
    assert view.sheet == "light"


def test_composer_checks_each_control_and_attachment_independently(monkeypatch):
    page = Mock()
    page.mode = "thread"
    page._colors = {}
    page.thread.sheet = "current"
    chip = Mock()
    page.attach_row.findChildren.return_value = [chip]
    fields = (page.bar, page.input, page.steps_label, page.suggest_row,
              page.quote_chip, page.attach_row, chip)
    for field in fields:
        field.styleSheet.return_value = "current"
    page.input.styleSheet.return_value = "old"
    monkeypatch.setattr(column, "chat_colours", lambda: SimpleNamespace(link="c", mark="m", ink="i"))
    monkeypatch.setattr(column, "zoom_factor", lambda: 1)
    monkeypatch.setattr(column, "px", lambda x: x)
    column.SideChat._dress_side(page)
    for field in fields:
        if field is page.input:
            field.setStyleSheet.assert_called_once_with("current")
        else:
            field.setStyleSheet.assert_not_called()
    page.thread.recolour.assert_called_once()
    page._hint_input.assert_called_once()
    page._sync_side_buttons.assert_called_once()
    page.thread.sheet = "new-scale"
    column.SideChat._dress_side(page)
    for field in fields:
        field.setStyleSheet.assert_called_with("new-scale")


def test_home_lookups_do_not_build_the_tool_registry(monkeypatch):
    import builtins
    from twobyteasr.app.bunny_chat import BunnyChat

    original = builtins.__import__

    def observe(name, *args, **kwargs):
        if name.split(".")[-1] == "bunny_tools":
            raise AssertionError("Opening the home card must not register action tools")
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", observe)
    ctx = SimpleNamespace(window_=SimpleNamespace(), ready=True, busy=False)
    assert column.SideChat._open_project(ctx) is None
    assert column.SideChat._project_title(ctx) == ""
    assert BunnyChat._project_key(ctx) == "home"
    page = SimpleNamespace(project=None)
    ctx.window_.built_page = lambda name: page if name == "studio" else None
    assert column.SideChat._open_project(ctx) is None
    ctx.busy = True
    BunnyChat.watch_tick(ctx)
    page.project = SimpleNamespace(project_id="alpha")
    assert column.SideChat._open_project(ctx) is page.project
    assert BunnyChat._project_key(ctx) == "alpha"
    page.session = SimpleNamespace(project_path="synthetic-beta.2byteproj")
    assert BunnyChat._project_key(ctx) == "synthetic-beta.2byteproj"
    page.project = None
    assert BunnyChat._project_key(ctx) == "home"


def test_touch_reply_keeps_undo_and_only_loads_tools_for_pending_edits(monkeypatch):
    import builtins
    from twobyteasr.app.bunny_chat import BunnyChat

    original = builtins.__import__
    tools = SimpleNamespace(pending_summary=Mock(return_value="summary"),
                            pending_details=Mock(return_value="details"))
    calls = []

    def observe(name, *args, **kwargs):
        if name.split(".")[-1] == "bunny_tools":
            calls.append(name)
            return tools
        return original(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", observe)
    page = SimpleNamespace(_show_pending=False, _pending_edits=[], _show_undo=True,
                           _last_undo=["synthetic"], undo_button=Mock(), do_button=Mock(),
                           window_=object(), width=lambda: 340)
    BunnyChat._apply_agent_buttons(page)
    page.undo_button.setVisible.assert_called_once_with(True)
    page._show_pending = True
    BunnyChat._apply_agent_buttons(page)
    assert not calls
    page._pending_edits = ["pending"]
    BunnyChat._apply_agent_buttons(page)
    assert len(calls) == 1
    tools.pending_summary.assert_called_once_with(page._pending_edits, page.window_)
    tools.pending_details.assert_called_once_with(page._pending_edits, page.window_)
    page.do_button.setToolTip.assert_called_once_with("details")
    page.do_button.show.assert_called_once()
