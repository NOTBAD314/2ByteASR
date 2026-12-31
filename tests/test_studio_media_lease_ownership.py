"""Navigation and closing only release leases proved unused by their own player."""
import threading

from twobyteasr.studio.canvas_media_binding import CanvasMediaBindingMixin


class Canvas(CanvasMediaBindingMixin):
    def __init__(self, controller):
        self.controller = controller
        self._media_cache_leases = {}


class Held:
    def __init__(self, fail=False):
        self.done = threading.Event()
        self.exits = []
        self.fail = fail

    def __exit__(self, *_):
        self.exits.append(threading.get_ident())
        self.done.set()
        if self.fail:
            raise OSError("storage close error")


class Player:
    running = True

    def __init__(self):
        self.asked = threading.Event()
        self.arrive = threading.Event()
        self.result = True
        self.askers = []
        self.visible = {}

    def observed_properties(self):
        # post_clear_media invalidates the previous binding's observation.
        return self.visible

    def get_property(self, name):
        assert name == "idle-active"
        self.askers.append(threading.get_ident())
        self.asked.set()
        self.arrive.wait(2)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def test_fresh_idle_ack_releases_old_batch_and_never_a_reopened_path():
    player = Player()
    canvas = Canvas(player)
    first, reopened = Held(), Held()
    canvas._media_cache_leases["same"] = first
    try:
        canvas._release_media_caches_after_idle()
        assert player.asked.wait(1), "no owner requests an idle ACK after observations are invalidated"
        assert not first.done.is_set()
        canvas._media_cache_leases["same"] = reopened
        player.arrive.set()
        assert first.done.wait(1)
        assert len(first.exits) == 1 and threading.get_ident() not in first.exits + player.askers
        assert canvas._media_cache_leases["same"] is reopened
        assert not reopened.done.is_set()
    finally:
        player.running = False
        player.arrive.set()
        canvas._release_media_caches_after_idle()
        first.done.wait(1)
        reopened.done.wait(1)


def test_late_ack_does_not_cover_a_newer_batch_or_another_player():
    player = Player()
    old, new, other = Held(), Held(), Held()
    canvas = Canvas(player)
    second = Player()
    try:
        canvas._media_cache_leases["one"] = old
        canvas._release_media_caches_after_idle()
        assert player.asked.wait(1)
        canvas._media_cache_leases["two"] = new
        canvas._release_media_caches_after_idle()
        canvas.controller = second
        canvas._media_cache_leases["one"] = other
        canvas._release_media_caches_after_idle()
        assert second.asked.wait(1)
        second.arrive.set()
        assert other.done.wait(1)
        assert not old.done.is_set() and not new.done.is_set()
        # Only the outstanding read may use the old positive answer.
        player.visible = {"idle-active": False}
        player.arrive.set()
        assert old.done.wait(1)
        assert not new.done.wait(.12)
        player.running = False
        assert new.done.wait(1)
        assert len(set(player.askers)) == 1
    finally:
        for p in (player, second):
            p.running = False
            p.arrive.set()
        old.done.wait(1)


def test_failed_idle_probe_keeps_the_whole_batch_until_process_exit():
    player = Player()
    player.result = RuntimeError("player stop unconfirmed")
    player.arrive.set()
    canvas = Canvas(player)
    first, last = Held(fail=True), Held()
    canvas._media_cache_leases.update(first=first, last=last)
    try:
        canvas._release_media_caches_after_idle()
        assert player.asked.wait(1)
        assert not first.done.wait(.12) and not last.done.is_set()
        player.running = False
        assert last.done.wait(1)
        assert len(first.exits) == len(last.exits) == 1
    finally:
        player.running = False
        last.done.wait(1)


def test_close_supersedes_idle_ack_and_waits_for_process_death():
    canvas = Canvas(Player())
    player = canvas.controller
    before, at_close = Held(), Held()
    try:
        canvas._media_cache_leases["before"] = before
        canvas._release_media_caches_after_idle()
        assert player.asked.wait(1)
        canvas._media_cache_leases["closing"] = at_close
        canvas._retire_media_cache_leases(player, closing=True)
        player.arrive.set()
        assert not before.done.wait(.12) and not at_close.done.is_set()
        player.running = False
        assert before.done.wait(1) and at_close.done.wait(1)
        assert len(before.exits) == len(at_close.exits) == 1
    finally:
        player.running = False
        player.arrive.set()


def test_timeout_keeps_ownership_separate_from_same_path_and_retries_on_final_close(monkeypatch):
    from twobyteasr.studio.media_lease_retirement import MediaLeaseRetirement

    monkeypatch.setattr(MediaLeaseRetirement, "TIMEOUT", .08)
    player = Player()
    player.result = False
    player.arrive.set()
    canvas = Canvas(player)
    first, second = Held(), Held()
    try:
        canvas._media_cache_leases["same"] = first
        canvas._release_media_caches_after_idle()
        assert player.asked.wait(1)
        canvas._media_cache_leases["same"] = second
        assert not first.done.wait(.25)
        assert canvas._media_cache_leases["same"] is second
        assert not second.done.is_set()
        player.running = False
        canvas._retire_media_cache_leases(player, closing=True)
        assert first.done.wait(1) and second.done.wait(1)
        assert len(first.exits) == len(second.exits) == 1
    finally:
        player.running = False


def test_no_lease_no_wait_and_observed_idle_uses_no_extra_call():
    player = Player()
    canvas = Canvas(player)
    canvas._release_media_caches_after_idle()
    assert not canvas._retiring_media_leases._players
    player.visible = {"idle-active": True}
    first = Held()
    canvas._media_cache_leases["one"] = first
    canvas._release_media_caches_after_idle()
    assert first.done.wait(1)
    assert not player.askers
