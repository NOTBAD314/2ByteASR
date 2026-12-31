"""An export says what it is really doing, and writes it down when it stands still (2026-12-23)."""
import json
import os
import threading
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

from twobyteasr.exports import export_steps
from twobyteasr.exports.export_steps import ExportSteps, describe_step, enter_step, export_steps as active
from twobyteasr.exports.export_watch import ExportWatch, waiting_for


class Clock:
    now = 100.

    def __call__(self):
        return self.now


def test_steps_follow_the_work_and_keep_their_times():
    clock, said, logged = Clock(), [], []
    steps = ExportSteps(said.append, log=lambda *row: logged.append(row), clock=clock)
    with active(steps):
        enter_step('capture')
        clock.now += 2
        enter_step('media', done=30, total=60, media='film.mp4')
        assert said[-1]['step'] == 'media' and said[-1]['percent'] == '50.000'
        assert '00:30 / 01:00' in describe_step(said[-1])
        clock.now += 5
        # The renderer only knows its stages: before a picture is encoded this is not "encoding".
        shown = steps.observe({'stage': 'encode', 'message': '正在编码视频…'})
        assert shown['step'] == 'launch' and shown['step'] in export_steps.BEFORE_ENCODING
        export_steps.encoder_started()
        assert steps.observe({'stage': 'encode', 'frame': '0', 'out_time_us': '0'})['step'] == 'first_frame'
        assert steps.observe({'stage': 'encode', 'frame': '12', 'out_time_us': '400000'})['step'] == 'encode'
        # A piece prepared while others encode does not take the page back.
        assert steps.observe({'stage': 'prepare_subtitles', 'message': 'x'})['step'] == 'encode'
        clock.now += 60
        assert steps.observe({'stage': 'mux'})['step'] == 'mux'
    assert logged[:2] == [('capture', 2.), ('media', 5.)]
    assert dict(logged)['encode'] == 60.
    enter_step('capture')                       # no export around it: nothing happens


def test_the_same_encoder_report_again_is_no_sign_of_life():
    clock = Clock()
    steps = ExportSteps(clock=clock)
    report = {'stage': 'encode', 'frame': '12', 'out_time_us': '400000'}
    steps.observe(report)
    clock.now += 20
    steps.observe(dict(report))
    assert steps.state()['beat_age_s'] == 20
    steps.observe(dict(report, frame='13'))
    assert steps.state()['beat_age_s'] == 0


def test_a_silent_export_is_written_down_with_what_it_waits_for(tmp_path):
    steps, release, records = ExportSteps(), threading.Event(), []

    def work():
        steps.enter('media', media='film.mp4', done=3, total=60)
        release.wait(20)

    worker = threading.Thread(target=work, name='studio-export', daemon=True)
    worker.start()
    (tmp_path / '.out.abc.partial.mp4').write_bytes(b'12345')
    watch = ExportWatch(steps, worker, tmp_path / 'out.mp4', quiet=.2, note=records.append).start()
    until = time.monotonic() + 15
    while not records and time.monotonic() < until:
        time.sleep(.05)
    release.set(); watch.close(); worker.join(5)
    record = records[0]
    first = record['threads'][0]
    assert record['step'] == 'media' and record['done'] == 3 and record['source_path'] == 'film.mp4'
    assert first['worker'] and first['waiting_for'] == 'event' and any(row.endswith(' work') for row in first['stack'])
    assert record['output']['partial']['bytes'] == 5
    assert {'cpu_percent', 'children', 'graphics', 'rss'} <= set(record)
    assert waiting_for(['x.py:3 decode']) == ''
    json.dumps(record)


def test_a_working_export_is_left_alone(tmp_path):
    steps, records = ExportSteps(), []
    watch = ExportWatch(steps, threading.current_thread(), tmp_path / 'out.mp4', quiet=.4, note=records.append).start()
    for number in range(20):
        steps.enter('styles', done=number, total=20)
        time.sleep(.05)
    watch.close()
    assert records == [] and watch.records == 0
