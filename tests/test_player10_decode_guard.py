"""Decode fallback from private log evidence with a real actor and simulated mpv."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from twobyteasr.playback import mpv_graphics, mpv_motion, studio_mpv as mpv
from twobyteasr.playback.mpv_decode_guard import DecodeGuard, failed_frame_offset


LOAD = b'[ 482.833][d][cplayer] Run command: loadfile, flags=64, args=[url="private.mp4"]\n'
ACTIVE = b'[ 483.003][i][vd] Using hardware decoding (d3d11va).\n'
BEGIN = b'[ 484.608][e][ffmpeg/video] h264: Failed to begin frame: 0x8000000a\n'
FAILED = b'[ 484.608][e][ffmpeg/video] h264: hardware accelerator failed to decode picture\n'
INCIDENT = LOAD + ACTIVE + BEGIN + FAILED


def test_long_shader_preamble_keeps_recent_error_bound_to_the_right_load(tmp_path):
    path=tmp_path/'cold.log'
    guard=DecodeGuard(path)
    cmd=['loadfile','new.mp4','replace']
    path.write_bytes(LOAD+ACTIVE+b'x'*110000+b'\n'+BEGIN+FAILED)
    assert guard.prepare(cmd)[0][-1]=={'hwdec':'no'}
    path.write_bytes(LOAD+ACTIVE+b'x'*110000+b'\n'+LOAD+BEGIN+FAILED)
    assert guard.prepare(cmd)==(cmd,None)


@pytest.mark.parametrize('log', [
    b'', LOAD + ACTIVE + BEGIN, LOAD + ACTIVE + FAILED, BEGIN + FAILED,
    INCIDENT + LOAD, INCIDENT.replace(b'd3d11va', b'cuda'),
    INCIDENT.replace(b'0x8000000a', b'0x12345678'), INCIDENT[:-1],
    LOAD + ACTIVE + BEGIN + FAILED.replace(b'h264', b'hevc'),
    LOAD + ACTIVE + b'[ 483.300][i][vd] Using software decoding.\n' + BEGIN + FAILED,
])
def test_partial_stale_or_other_decoder_does_not_change_route(log):
    assert failed_frame_offset(log) is None


def test_file_local_override_and_bounded_log(tmp_path):
    path = tmp_path / 'fixture.log'
    guard = DecodeGuard(path)
    command = ['loadfile', 'clip.mp4', 'replace']
    assert guard.prepare(command) == (command, None)
    path.write_bytes(INCIDENT + b'x' * 65536)
    assert guard.prepare(command) == (command, None)
    path.write_bytes(INCIDENT.replace(b'\n', b'\r\n'))
    explicit = command + [-1, {'hwdec': 'd3d11va-copy'}]
    assert guard.prepare(explicit) == (explicit, None)
    changed, marker = guard.prepare(command)
    assert changed == command + [-1, {'hwdec': 'no'}]
    assert marker is not None
    assert guard.prepare(command) == (changed, marker)  # rejected load did not consume proof
    guard.accepted(marker, 1)
    assert guard.prepare(command) == (command, None)


class Pipe:
    def __init__(self):
        self.commands = []
        self.inbox = b''

    def write(self, data):
        request = json.loads(data)
        self.commands.append(request['command'])
        self.inbox = json.dumps(dict(request_id=request['request_id'], error='success')).encode() + b'\n'

    def read_ready(self, timeout):
        result, self.inbox = self.inbox, b''
        return result

    def close(self):
        pass


@pytest.mark.skipif(mpv.sys.platform != 'win32', reason='Windows-only automatic D3D11VA')
@pytest.mark.parametrize('level,override,expected', [
    (0, '', True), (0, 'no', False), (0, 'auto-safe', False), (1, '', False), (2, '', False),
])
def test_actor_loadfile_after_confirmed_decode_failure(tmp_path, monkeypatch, level, override, expected):
    exe = tmp_path / 'mpv.exe'
    exe.touch()
    monkeypatch.setattr(mpv_graphics, 'adapter', lambda: ('test', 'test'))
    monkeypatch.setattr(mpv_graphics, 'remembered', lambda pair: level)
    monkeypatch.setattr(mpv_motion, 'script_path', lambda: None)
    monkeypatch.setenv('TWOBYTEASR_DIAGNOSTIC_HWDEC', override)
    monkeypatch.setattr(mpv._MpvCommandActor, '_heartbeat', lambda actor: None)
    monkeypatch.setattr(mpv, 'popen_hidden_subprocess', lambda *a, **kw: SimpleNamespace(poll=lambda: None))
    player = mpv.MpvController(exe)
    player.start(1, log_path=str(tmp_path / 'native.log'))
    actor = player._actor
    pipe = actor._pipe = Pipe()
    try:
        assert player.post_load_at(tmp_path / 'source.mp4', 2., generation=1)
        actor.call(lambda: None, 1)
        Path(player._log_path).write_bytes(INCIDENT)
        player._subtitle_media_ready = True
        assert player.post_seek(4., generation=2)
        actor.call(lambda: None, 1)
        assert [row[0] for row in pipe.commands] == ['loadfile', 'seek']
        assert player.post_load_at(tmp_path / 'timeline.edl', 2.05, generation=3, paused=True)
        actor.call(lambda: None, 1)
        options = pipe.commands[-1][-1]
        assert options['start'] == '2.050000' and options['vd-queue-enable'] == 'yes'
        assert options['pause'] == 'yes'
        assert options.get('hwdec') == ('no' if expected else None)
        assert player.actor_status()['software_rebinds'] == int(expected)
        assert player.post_load(tmp_path / 'source.mp4')
        actor.call(lambda: None, 1)
        assert 'hwdec' not in pipe.commands[-1][-1]
        assert player.graphics_level == level and player._actor is actor
        assert not [cmd for cmd in pipe.commands if cmd[:2] == ['set_property', 'hwdec']]
    finally:
        actor.close()
        player._process = None
