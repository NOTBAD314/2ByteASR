"""R11: 1.2.0 named a second move ``push``; the first one (one little push when she does something for you) is gone.

The later entry loops until somebody calls ``stop_move('push')``. The errands do; the chat, which uses the same name for
its own short push, never does, so she keeps leaning on the button until some other move begins.
"""
import importlib
import inspect

import pytest


def test_the_push_of_the_chat_ends_by_itself_or_is_stopped():
    try:
        moves = importlib.import_module("twobyteasr.design.bunny_moves").MOVES
        chat = inspect.getsource(importlib.import_module("twobyteasr.app.bunny_chat"))
    except ImportError:
        pytest.skip("HRM: 此版沒有兔白對話")
    if ".play('push'" not in chat:
        pytest.skip("HRM: 此版的對話沒有這個動作")
    stopped = "stop_move('push')" in chat or "'push'" in inspect.getsource(importlib.import_module("twobyteasr.app.bunny_chat").BunnyChat._stop_waiting_moves)
    assert not moves["push"].loop or stopped, moves["push"].title
