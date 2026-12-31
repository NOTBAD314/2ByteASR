"""接縫處剛跳到下一段就要求播放：播放器還沒回報「已離開片尾」，不能再跳回舊片尾，否則會播出已刪除的畫面。"""
import time

import pytest

from twobyteasr.playback.studio_mpv import MpvController, _MpvCommandActor

BACK = ["seek", pytest.approx(7.533, abs=.001), "absolute+exact"]


class _Player(_MpvCommandActor):
    def __init__(self, controller):
        super().__init__(controller)
        self.posts = []

    def start(self):
        pass

    def is_alive(self):
        return True

    def post(self, callback, **_kwargs):
        self.posts.append(callback)
        return True


@pytest.fixture
def play(tmp_path, monkeypatch):
    (tmp_path / "mpv.exe").write_bytes(b"mpv")
    controller = MpvController(tmp_path / "mpv.exe")
    actor = controller._actor = _Player(controller)
    sent = []
    monkeypatch.setattr(MpvController, "running", property(lambda self: True))
    monkeypatch.setattr(controller, "_post", lambda callback, **_kw: actor.posts.append(callback) or True)
    monkeypatch.setattr(controller, "_send", lambda command, timeout=2.0: sent.append(list(command)) or {})
    monkeypatch.setattr(controller, "_send_ticket", lambda command, _done: sent.append(list(command)) or {})
    for name, value in (("eof-reached", True), ("time-pos", 7.583)):
        actor._remember_property(name, value)

    def run():
        while actor.posts:
            actor.posts.pop(0)()
        done, sent[:] = list(sent), []
        return done
    return controller, actor, run


def says(actor, value):
    actor._handle_event({"event": "property-change", "name": "eof-reached", "data": value})


def test_the_seek_to_the_next_clip_stands(play):
    controller, _actor, run = play
    controller.post_seek(8.516)
    controller.post_set_paused(False)
    commands = run()
    assert ["seek", 8.516, "absolute+exact"] in commands and BACK not in commands
    assert commands[-1] == ["set_property", "pause", False]


def test_play_at_the_end_still_starts_again(play):
    controller, _actor, run = play
    controller.post_set_paused(False)
    assert BACK in run()


def test_a_seek_that_ends_at_an_end_again_starts_again(play):
    controller, actor, run = play
    controller.post_seek(8.516)
    run()
    says(actor, False)
    says(actor, True)
    controller.post_set_paused(False)
    assert BACK in run()


def test_a_player_that_never_answers_the_seek_starts_again_after_a_second(play, monkeypatch):
    controller, _actor, run = play
    controller.post_seek(8.516)
    run()
    later = time.monotonic() + 1.1
    monkeypatch.setattr("twobyteasr.playback.studio_mpv.time.monotonic", lambda: later)
    controller.post_set_paused(False)
    assert BACK in run()
