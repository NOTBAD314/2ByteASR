"""Opt-in headed smoke test for the bundled Windows mpv. Run via unified_sandbox.py.

Only the incident log is simulated. The three loads, decoder readbacks, process
and video output are real. Use an unchanged H.264 source with D3D11VA available.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time


_INCIDENT = (
    b'[ 484.608][e][ffmpeg/video] h264: Failed to begin frame: 0x8000000a\n'
    b'[ 484.608][e][ffmpeg/video] h264: hardware accelerator failed to decode picture\n'
)


def digest(path):
    sha = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            sha.update(block)
    return sha.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--media', required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[3]
    home = Path(os.environ.get('TWOBYTE_UNIFIED_HOME', '.')).resolve()
    if sys.platform != 'win32' or not home.is_relative_to((root / 'tmp/rust7/runs').resolve()):
        raise SystemExit('Use the Windows unified_sandbox.py launcher')
    if os.environ.get('TWOBYTEASR_DIAGNOSTIC_HWDEC') or os.environ.get('QT_QPA_PLATFORM') in {'offscreen', 'minimal'}:
        raise SystemExit('Requires automatic hardware selection and a real Windows desktop')
    media = args.media.resolve(strict=True)
    before = digest(media)
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.playback.studio_mpv import MpvController

    app = QApplication.instance() or QApplication([])
    window = QWidget()
    window.resize(800, 450)
    window.setWindowTitle('mpv 自动解码回退验证')
    player = MpvController(root / 'tools/mpv/mpv.exe')
    receipt = {'source_sha256': before, 'injected': 'decoder incident log only', 'loads': [], 'passed': False}

    def wait_for(predicate, seconds=8):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            if predicate():
                return
            time.sleep(.01)
        raise TimeoutError('Timed out waiting for native media readiness')

    def readback():
        return {name: player.get_property(name) for name in
                ('hwdec-current', 'hwdec', 'current-vo', 'width', 'height', 'pause', 'time-pos')}

    try:
        window.show()
        wait_for(lambda: window.windowHandle() and window.windowHandle().isExposed())
        player.start(int(window.winId()), log_path=str(home / 'native.log'))
        pid = player._process.pid
        guard = player._decode_guard
        if guard is None:
            raise RuntimeError('Automatic D3D11 route unavailable. No driver settings changed.')
        for generation, expected in enumerate(('d3d11va', 'no', 'd3d11va'), 1):
            target = generation * .5
            assert player.post_load_at(media, target, generation=generation, paused=True)
            wait_for(lambda: player.running and player._subtitle_media_ready
                     and player.applied_seek_state().get('generation') == generation
                     and player.observed_property('video-frame-info')
                     and not player.observed_property('seeking', True)
                     and abs(float(player.observed_property('time-pos') or 0.) - target) < .1)
            # Never block the GUI in synchronous property queries.
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=1) as worker:
                future = worker.submit(readback)
                wait_for(future.done)
                row = future.result()
            row.update(pid=player._process.pid, generation=generation, software_rebinds=guard.count)
            receipt['loads'].append(row)
            assert row['pid'] == pid and row['hwdec-current'] == expected, row
            assert row['pause'] and abs(row['time-pos'] - target) < .1
            assert row['software_rebinds'] == int(generation > 1)
            if generation == 1:
                # Preserve the actual native log. Only the guard reads the fixture.
                fixture = home / 'test-only-mpv.log'
                native = Path(player._log_path)
                wait_for(lambda: native.exists() and b'Using hardware decoding (d3d11va).' in native.read_bytes())
                fixture.write_bytes(native.read_bytes() + b'\n' + _INCIDENT)
                guard.path = fixture
                assert player.observed_property('hwdec-current') == expected and player._process.pid == pid
            elif generation == 2:
                assert row['hwdec'] in ('no', ['no']), row
            first = receipt['loads'][0]
            assert all(row[key] == first[key] for key in ('current-vo', 'width', 'height'))
        receipt['passed'] = True
    finally:
        player.close()
        window.close()
        receipt['source_unchanged'] = digest(media) == before
        receipt['passed'] &= receipt['source_unchanged']
        output = home / 'decode-rebind.json'
        output.write_text(json.dumps(receipt, indent=2), encoding='utf8')
        print(output, json.dumps(receipt))
    if not receipt['passed']:
        raise RuntimeError('Decode rebind validation failed')


if __name__ == '__main__':
    main()
