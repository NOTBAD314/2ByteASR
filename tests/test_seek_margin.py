"""An exact seek in a recording without an index shows the picture that was asked for (2026-12-26: 14 of 20 did not)."""
import json
import os
import random
import subprocess
import time

import pytest

from twobyteasr.playback import seek_margin

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FFMPEG = os.path.join(ROOT, 'tools', 'ffmpeg', 'bin', 'ffmpeg.exe')


def film(path, distance):
    subprocess.run([FFMPEG, '-v', 'error', '-f', 'lavfi', '-i', 'testsrc2=s=320x180:r=25:d=30', '-c:v', 'libx264', '-preset',
                    'ultrafast', '-g', str(distance), '-keyint_min', str(distance), '-sc_threshold', '0', '-y', str(path)],
                   check=True, timeout=60, creationflags=0x08000000)
    return str(path)


def test_the_margin_follows_the_distance_of_the_key_pictures(tmp_path):
    seek_margin._margin.cache_clear()
    assert seek_margin.option(film(tmp_path / 'short.ts', 50)) == {'hr-seek-demuxer-offset': '2.50'}
    assert seek_margin.option(film(tmp_path / 'long.ts', 100)) == {'hr-seek-demuxer-offset': '4.50'}
    assert seek_margin.option(film(tmp_path / 'one.ts', 1000)) == {'hr-seek-demuxer-offset': '12.00'}
    assert seek_margin.option(film(tmp_path / 'indexed.mp4', 100)) == {}
    assert seek_margin.option(str(tmp_path / 'gone.ts')) == {}
    (tmp_path / 'broken.ts').write_bytes(b'nothing')
    assert seek_margin.option(str(tmp_path / 'broken.ts')) == {'hr-seek-demuxer-offset': '12.00'}


@pytest.mark.skipif(os.name != 'nt', reason='named pipes')
def test_a_seek_shows_the_picture_that_was_asked_for(tmp_path):
    from twobyteasr.playback.studio_mpv import find_mpv_executable
    player = find_mpv_executable()
    if not player:
        pytest.skip('no player')
    path, pipe = film(tmp_path / 'recording.ts', 100), rf'\\.\pipe\seek-margin-{os.getpid()}'
    process = subprocess.Popen([str(player), '--no-config', '--idle=yes', '--vo=null', '--ao=null', '--pause', '--hr-seek-demuxer-offset=0.35',
                                '--demuxer-lavf-probe-info=yes', '--demuxer-seekable-cache=no', '--input-ipc-server=' + pipe],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
    try:
        for _ in range(100):
            try:
                line = open(pipe, 'r+b', buffering=0)
                break
            except OSError:
                time.sleep(.1)

        def ask(*command, until='request_id'):
            line.write((json.dumps({'command': command, 'request_id': 7}) + '\n').encode())
            while True:
                answer = json.loads(line.readline())
                if until in answer and answer[until] in (7, 'playback-restart'):
                    return answer.get('data')
        ask('loadfile', path, 'replace', -1, seek_margin.option(path), until='event')
        origin, places = ask('get_property', 'time-pos'), random.Random(3)
        for _ in range(12):
            wanted = places.uniform(2, 28)
            ask('seek', wanted, 'absolute+exact', until='event')
            assert abs(ask('get_property', 'time-pos') - wanted) < .05 + origin, wanted
        line.write(b'{"command":["quit"]}\n')
        process.wait(10)
    finally:
        process.kill()
