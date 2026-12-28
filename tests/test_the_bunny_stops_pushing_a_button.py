"""兔白在對話裡幫忙按一下按鈕：推一下就結束。跑腿時「用力推」才會一直推，推完自己放手。"""
import json

import pytest

from tests.test_bunny_chat import _ready, _until as wait, app, chat_env, no_saved_chats  # noqa: F401
from tests.test_bunny_errands import _button, _folded, page  # noqa: F401
from twobyteasr.app.bunny_sfx import MOVE_SOUNDS
from twobyteasr.design.bunny_moves import MOVES


@pytest.fixture
def mascot(app):  # noqa: F811
    from twobyteasr.design.bunny_mascot import BunnyMascot
    bunny = BunnyMascot(height=120)
    bunny.reduced_motion = False
    clock = {'now': 100.0}
    bunny.clock = lambda: clock['now']
    bunny.test_clock = clock
    return bunny


def later(mascot, seconds):
    mascot.test_clock['now'] += seconds
    return mascot._pose(mascot.test_clock['now'])


def test_a_push_in_the_chat_is_over_within_a_second(mascot):
    assert mascot.play('push')
    assert later(mascot, .3) is not None and mascot.current_move == 'push'
    assert later(mascot, .7) is None and mascot.current_move == ''


def test_pushing_with_all_her_might_goes_on_until_she_lets_go(mascot):
    assert mascot.play('heave')
    assert later(mascot, 5) is not None and mascot.current_move == 'heave'
    mascot.stop_move('heave')
    assert later(mascot, .1) is None


def test_the_two_do_not_look_the_same():
    assert vars(MOVES['push'].pose(.3, .2)) != vars(MOVES['heave'].pose(.3, .2))
    assert MOVE_SOUNDS['push'] == MOVE_SOUNDS['heave']


def test_doing_what_was_asked_she_pushes_once(app, chat_env, monkeypatch):  # noqa: F811
    """按下「幫我改」以後，沒有別的動作接著來，她也會自己停下。"""
    from PySide6.QtWidgets import QComboBox
    bunny_chat, window, _calls = chat_env
    _ready(monkeypatch, bunny_chat)
    combo = QComboBox(window)
    for label, value in (('自动识别语言', 'auto'), ('英语', 'en')):
        combo.addItem(label, value)
    combo.show()
    window.recognition_language = combo
    window._return_to_settings = lambda: None
    answer = json.dumps({'lines': ['要我帮你改成英语吗？'], 'do': {'action': 'set_spoken_language', 'value': 'en'}}, ensure_ascii=False)
    monkeypatch.setattr(bunny_chat.BunnyChatWorker, 'run', lambda worker: worker.answered.emit(answer))
    chat = bunny_chat.open_bunny_chat(window)
    if chat.mascot is None:
        pytest.skip('no mascot pictures in this build')
    chat.mascot.reduced_motion = False
    chat.input.setText('帮我把语言改成英语')
    chat.send()
    assert wait(app, lambda: not chat.busy)
    chat.reveal_all()
    played, play = [], chat.mascot.play
    monkeypatch.setattr(chat.mascot, 'play', lambda name, *a, **k: played.append(name) or play(name, *a, **k))
    chat.do_button.click()
    assert wait(app, lambda: combo.currentData() == 'en')
    assert 'push' in played
    chat.mascot.play('push')                # as if nothing she says next brought a move of its own
    assert wait(app, lambda: chat.mascot._pose(chat.mascot.clock()) is None or chat.mascot.current_move != 'push', seconds=3)


@pytest.mark.parametrize('errand', ['push', 'domino'])
def test_on_an_errand_she_pushes_hard_and_lets_go(app, page, errand):  # noqa: F811
    chat = _folded(page)
    errands, mascot = chat.errands, chat.mascot
    mascot.reduced_motion = False
    row = [_button(page, text, 'fa5s.cog', (500 + 90 * n, 340, 80, 34)) for n, text in enumerate(('一', '二', '三'))]
    target = page.home_task_settings_button if errand == 'push' else row
    assert errands.start(errand, target)
    assert wait(app, lambda: mascot.current_move == 'heave', seconds=8)
    assert wait(app, lambda: mascot.current_move != 'heave', seconds=8)
    assert wait(app, lambda: not errands.busy(), seconds=10)
    assert mascot.current_move not in ('push', 'heave')
