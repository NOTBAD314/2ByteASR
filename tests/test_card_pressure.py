"""What the card's readings mean, who is asked when a player is silent, and time that stands still."""
import json

from twobyteasr.playback import card_pressure, player_commands
from twobyteasr.playback.card_pressure import CardMonitor, Judge, UNKNOWN
from twobyteasr.playback.player_liveness import PlayerLiveness

GB = 1 << 30


def test_a_full_card_is_short_at_once_and_calm_only_after_a_while():
    judge = Judge()
    assert not judge.reading(4 * GB, 16 * GB, 40).short
    assert judge.reading(GB // 2, 16 * GB, 40).memory_short
    assert judge.reading(int(1.2 * GB), 16 * GB, 40).memory_short       # between the limits: no change
    answers = [judge.reading(4 * GB, 16 * GB, 40).short for _ in range(card_pressure.EASED_AFTER)]
    assert answers == [True] * (card_pressure.EASED_AFTER - 1) + [False]


def test_a_loaded_card_is_short_although_it_has_room():
    judge = Judge()
    card = judge.reading(9 * GB, 16 * GB, 99)
    assert card.short and card.busy and not card.memory_short


def test_a_small_card_is_judged_by_its_own_size():
    # 900 MB free of 6 GB is ordinary there.
    assert not Judge().reading(900 << 20, 6 * GB, 10).short


def test_without_a_reader_nothing_is_known_and_nothing_is_retried():
    opened = []

    def reader():
        opened.append(1)
        raise OSError('no such library')
    monitor = CardMonitor(reader)
    assert monitor.current() == UNKNOWN and not UNKNOWN.known and not UNKNOWN.short
    while not opened or monitor._thread is not None:
        pass
    assert monitor.current() == UNKNOWN and opened == [1]


def test_a_calm_card_is_read_seldom_and_at_once_when_asked_to():
    import time
    read = []

    def reader():
        return lambda: read.append(time.perf_counter()) or (4 * GB, 16 * GB, 10)
    monitor = CardMonitor(reader)
    end = time.perf_counter() + .5
    while time.perf_counter() < end:
        monitor.current()
    assert len(read) == 1
    monitor.current(fresh=True)
    end = time.perf_counter() + 2
    while len(read) < 2 and time.perf_counter() < end:
        time.sleep(.005)
    assert len(read) == 2


class Pipe:
    def __init__(self, answers=True):
        self.answers, self.asked, self.out, self.closed = answers, [], b'', False

    def write(self, data):
        for line in data.splitlines():
            row = json.loads(line)
            self.asked.append(row['command'][0])
            if self.answers:
                self.out += json.dumps(dict(request_id=row['request_id'], error='success')).encode() + b'\n'

    def read_ready(self, timeout):
        assert timeout == 0
        out, self.out = self.out, b''
        return out

    def close(self):
        self.closed = True


def test_the_second_connection_answers_for_a_silent_core():
    pipe = Pipe()
    alive = PlayerLiveness(lambda: pipe)
    for step in range(100):
        assert alive.poll(step / 100)
    assert pipe.asked[0] == 'disable_event' and set(pipe.asked[1:]) == {'get_time_us'}
    assert len(pipe.asked) <= 6
    pipe.answers = False
    assert alive.poll(1.5)
    assert not alive.poll(3.)
    before = len(pipe.asked)
    alive.poll(9.)
    assert len(pipe.asked) == before              # one unanswered question at a time
    alive.close()
    assert pipe.closed and not alive.fresh(9.)


def test_a_process_nobody_can_reach_is_not_alive():
    tries = []

    def connect():
        tries.append(1)
        raise FileNotFoundError
    alive = PlayerLiveness(connect)
    assert not any(alive.poll(step / 100) for step in range(100))
    assert len(tries) <= 5


def test_a_commands_time_stands_still_while_the_player_is_busy(monkeypatch):
    now = [100.]
    monkeypatch.setattr(player_commands, 'monotonic', lambda: now[0])
    commands = player_commands.PlayerCommands('p')
    commands.bind(1, True)
    ticket = commands.issue('seek', 1)
    now[0] = 101.
    commands.clock.hold(.5)
    now[0] = 109.
    assert commands.clock.now() == 100.5 < ticket.deadline
    assert commands.clock.wall(ticket.deadline) == 110.5
    commands.clock.release()
    now[0] = 110.4
    assert commands.clock.now() < ticket.deadline
    now[0] = 110.6
    assert commands.clock.now() > ticket.deadline


def test_card_work_waits_for_a_short_card_but_not_for_ever(monkeypatch):
    from twobyteasr.system import resource_governor as module
    now = [10.]
    monkeypatch.setattr(module.time, 'monotonic', lambda: now[0])
    governor = module.ResourceGovernor()
    governor.set_card_short(True)
    assert governor.should_yield(module.ResourceKind.PROXY)
    assert not governor.should_yield(module.ResourceKind.WAVEFORM)
    now[0] += governor.CARD_YIELD_S + 1
    governor.set_card_short(True)
    assert not governor.should_yield(module.ResourceKind.PROXY)
    governor.set_card_short(False)
    governor.set_card_short(True)
    assert governor.should_yield(module.ResourceKind.PROXY)
