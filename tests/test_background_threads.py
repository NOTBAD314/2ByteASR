"""A thread of the program never runs Python with a lowered priority, and asking for the load holds nothing up."""
import re
from pathlib import Path

ROOT = Path(__file__).parents[1]/'twobyteasr'


def test_no_thread_is_given_a_lower_priority():
    # On a busy machine such a thread is not scheduled while it holds the interpreter lock: the window
    # stood still for up to 4.6 s without using the processor.
    lowered = re.compile(r'SetThreadPriority\(|QThread\.Priority\.(Low|Lowest|Idle)Priority')
    found = [f'{path.name}:{number}' for path in ROOT.rglob('*.py') if 'acceptance' not in path.parts
             for number, line in enumerate(path.read_text(encoding='utf8').splitlines(), 1) if lowered.search(line)]
    assert not found


def test_the_load_is_a_share_of_the_time_since_the_last_question(monkeypatch):
    from twobyteasr.system.cpu_load import CpuLoad
    load = CpuLoad()
    answers = iter([(100, 1000), (150, 1100), (150, 1100), (150, 1200), (250, 1300)])
    monkeypatch.setattr(load, '_times', lambda: next(answers))
    assert [load.percent() for _ in range(5)] == [0, 50, 0, 100, 0]
    real = CpuLoad()
    real.percent()
    assert 0 <= real.percent() <= 100
