"""Real-window check for milestone 6, AI dubbing (2026-12-09).

On a private Windows desktop, with a real Studio page and a generated 12-second video (a steady
300 Hz tone as the original sound, two speakers, three translated captions): the mix button's menu
offers 「AI 配音…」; the dialog lists the speakers and the translations; with 「保留原伴奏」 and no
separation runtime it says so and changes nothing; with a local fake CosyVoice server (built-in
voice for one speaker, zero-shot clone from the original for the other) and 「原声压低」 the button
adds a dub track and a ducked bed in one undo step with the original muted; long lines are sped up
gently and cut before the next line, never overlapping it; the Studio's own audio graph (what
playback and export mix) has the dub and not the original at a dubbed line, and its rendered mix
carries the dub over the turned-down original; 「导出混音音频」 writes a 12-second WAV; playback runs;
undo restores the original. No network beyond 127.0.0.1, no speech model. Screenshots and a JSON
of the checks are saved.

    python -X utf8 scripts/verify_dubbing_headed.py --output <dir>
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL_HZ, BUILT_IN_HZ, CLONE_HZ = 300, 700, 1100
CUES = [('a1', 'S1', 1000, 3000, '你好', 'Hello there, welcome to the show'),
        ('b1', 'S2', 3500, 6000, '早上好', 'Good morning'),
        ('a2', 'S1', 6500, 9000, '再见', 'Goodbye everyone, see you next time, take care'),
        ('b2', 'S2', 9200, 11500, '谢谢大家', '')]


def make_video(out: Path) -> Path:
    from twobyteasr.media.vocal_studio_bridge import media_tool
    video = out / 'dub-source.mp4'
    subprocess.run([media_tool('ffmpeg'), '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
                    'color=c=0x334455:s=640x360:d=12:r=25', '-f', 'lavfi', '-i', f'sine=frequency={ORIGINAL_HZ}:duration=12',
                    '-shortest', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k', '-y', str(video)],
                   check=True, timeout=120)
    return video


def fake_cosyvoice():
    """A CosyVoice-shaped FastAPI stand-in: raw 16-bit PCM at 22050 Hz, 0.3 s + 0.08 s per character."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import numpy as np
    seen = []

    def pcm(text, frequency):
        seconds = .3 + .08 * len(text)
        t = np.arange(int(seconds * 22050)) / 22050
        return (np.sin(2 * math.pi * frequency * t) * .5 * 32767).astype('<i2').tobytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
            if self.path == '/inference_sft':
                fields = {key: values[0] for key, values in parse_qs(body.decode('utf-8')).items()}
                seen.append(('sft', fields.get('spk_id'), fields.get('tts_text'), None))
                reply = pcm(fields.get('tts_text', ''), BUILT_IN_HZ)
            else:
                text = body.split(b'name="tts_text"\r\n\r\n', 1)[1].split(b'\r\n', 1)[0].decode('utf-8')
                prompt = body.split(b'name="prompt_text"\r\n\r\n', 1)[1].split(b'\r\n', 1)[0].decode('utf-8')
                has_clip = b'name="prompt_wav"' in body and b'RIFF' in body
                seen.append(('zero_shot', prompt, text, has_clip))
                reply = pcm(text, CLONE_HZ)
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Length', str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f'http://127.0.0.1:{server.server_address[1]}', seen


def band(samples, rate, frequency):
    import numpy as np
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    freqs = np.fft.rfftfreq(len(samples), 1 / rate)
    return float(spectrum[(freqs > frequency - 15) & (freqs < frequency + 15)].max())


def _child(out: Path) -> int:
    sys.path.insert(0, str(ROOT))
    os.environ['TWOBYTEASR_TEST_ROOT'] = str(out / 'data')
    (out / 'data' / 'tmp').mkdir(parents=True, exist_ok=True)
    from twobyteasr.test_isolation import install
    install()
    import faulthandler
    crash_log = open(out / 'faulthandler.log', 'w', encoding='utf-8')
    faulthandler.enable(crash_log)
    import numpy as np
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication.instance() or QApplication([])
    from twobyteasr.design.theme_manager import apply_theme, theme_key
    apply_theme(theme_key(), app)
    checks = []

    def check(name, ok, **detail):
        checks.append(dict(name=name, passed=bool(ok), **detail))

    def wait(ms):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end:
            app.processEvents()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            time.sleep(0.01)

    def wait_for(predicate, ms=60000):
        end = time.monotonic() + ms / 1000
        while time.monotonic() < end and not predicate():
            app.processEvents()
            time.sleep(0.02)
        return predicate()

    def top(name):
        return next((w for w in QApplication.topLevelWidgets() if w.objectName() == name and w.isVisible()), None)

    page = server = None
    try:
        from twobyteasr.media import dubbing
        from twobyteasr.media.vocal_separation_service import render_lane
        from twobyteasr.media.vocal_studio_bridge import JobControl
        from twobyteasr.playback.audio_graph import capture_audio_graph, preview_audio_layers
        from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject, save_project
        from twobyteasr.studio.studio_ui import SubtitleStudioPage
        from twobyteasr.studio import dubbing_ui as ui
        server, base, seen = fake_cosyvoice()
        video = make_video(out)
        project = SubtitleProject(media=StudioMedia(path=str(video), duration_ms=12_000, width=640, height=360),
                                  cues=[StudioCue(cue, start, end, text, speaker_id=speaker) for cue, speaker, start, end, text, _ in CUES],
                                  speakers=[StudioSpeaker('S1', 'Alice'), StudioSpeaker('S2', 'Bob')])
        project.generation_metadata['translations'] = {cue: english for cue, *_rest, english in CUES if english}
        project.validate()
        path = save_project(project, out / 'm6-dub.2byteproj')
        page = SubtitleStudioPage()
        page._generate_waveform = lambda *_a, **_k: None
        page.resize(1500, 900)
        page.open_project(path)
        page.show()
        wait(2500)
        project = page.project
        original_lane = dubbing.original_lane(project)

        def play_time():
            """Seconds from pressing play at 1.0 s until the playhead passes 2.5 s (None: it never did)."""
            page._seek(1.0)
            wait(800)
            started = time.monotonic()
            page._toggle_playback()
            reached = wait_for(lambda: page.timeline.playhead_ms >= 2500, 10000)
            elapsed = time.monotonic() - started
            page._toggle_playback()
            wait(400)
            return round(elapsed, 2) if reached else None
        plain_play = play_time()

        # 1. the mix button's menu opens the dubbing window
        button = page.findChild(QWidget, 'projectLoudnessButton')
        actions = [action for action in button.menu().actions() if action.text().startswith('AI 配音')] if button else []
        check('mix menu offers AI dubbing', len(actions) == 1, actions=[a.text() for a in button.menu().actions()] if button else None)
        actions[0].trigger()
        wait(800)
        dialog = top('dubbingDialog')
        check('the menu opens the dubbing window', dialog is not None)
        rows = [(dialog.table.item(row, ui.NAME).text(), dialog.table.item(row, ui.LINES).text()) for row in range(dialog.table.rowCount())]
        check('speakers and their line counts are listed', rows == [('Alice', '2'), ('Bob', '2')], rows=rows)
        check('translations are offered and chosen', dialog.use_translation.isChecked() and '3 句有译文' in dialog.use_translation.text(),
              text=dialog.use_translation.text())
        dialog.grab().save(str(out / '01-dubbing-window.png'))

        # 2. keeping the accompaniment needs the separation runtime: said plainly, nothing changes
        dialog.engine.setCurrentIndex(dialog.engine.findData('cosyvoice'))
        dialog.base.setText(base)
        dialog.table.item(0, ui.VOICE).setText('中文女')
        dialog.table.item(1, ui.CLONE).setCheckState(Qt.CheckState.Checked)
        dialog.bed.setCurrentIndex(dialog.bed.findData('accompaniment'))
        tracks_before = [(track.id, track.muted) for track in project.audio_tracks]
        undo_before = page.undo_stack.count()
        QTest.mouseClick(dialog.generate, Qt.MouseButton.LeftButton)
        wait(500)
        ready, _reason = dubbing.accompaniment_ready()
        check('without separation the accompaniment choice explains itself', ready or (
              '人声分离' in dialog.status.text() and dialog.job is None and not seen
              and page.undo_stack.count() == undo_before), status=dialog.status.text(), runtime_ready=ready)

        # 3. dub with the original turned down
        dialog.bed.setCurrentIndex(dialog.bed.findData('duck'))
        QTest.mouseClick(dialog.generate, Qt.MouseButton.LeftButton)
        finished = wait_for(lambda: dialog.job is None and page.undo_stack.count() > undo_before, 120000)
        wait(300)
        check('the dub finishes and adds tracks in one undo step', finished and page.undo_stack.count() == undo_before + 1,
              status=dialog.status.text())
        names = [track.name for track in project.audio_tracks]
        check('dub and ducked bed tracks are added, the original muted',
              names[-2:] == ['AI 配音 · 配音', 'AI 配音 · 伴奏'] and all(t.muted for t in project.audio_tracks[:-2]), names=names)
        sft = [row for row in seen if row[0] == 'sft']
        zero = [row for row in seen if row[0] == 'zero_shot']
        check('built-in voice for Alice, zero-shot from her own words for Bob',
              [row[1:3] for row in sft] == [('中文女', CUES[0][5]), ('中文女', CUES[2][5])]
              and [row[1:] for row in zero] == [('早上好', 'Good morning', True), ('早上好', '谢谢大家', True)], seen=seen)
        result = dialog.result
        placed = sorted(result.placed, key=lambda item: item.line.start_ms)
        plans = [(item.line.cue_id, item.plan.rate, item.plan.keep_ms, item.plan.trimmed) for item in placed]
        gaps_ok = all(a.line.start_ms + a.plan.keep_ms <= b.line.start_ms - dubbing.GAP_MS + 1 for a, b in zip(placed, placed[1:]))
        check('long lines are sped up gently and cut before the next one, never overlapping',
              plans[0][1] == 1.25 and not plans[0][3] and plans[2][1] == 1.25 and plans[2][3]
              and max(p[1] for p in plans) <= 1.25 and gaps_ok, plans=plans)
        check('the status sums it up', '4 句' in dialog.status.text() and '温和加速' in dialog.status.text()
              and '截短' in dialog.status.text(), status=dialog.status.text())

        rate = 24000
        import wave
        with wave.open(str(result.dub), 'rb') as reader:
            dub = np.frombuffer(reader.readframes(reader.getnframes()), dtype='<i2').astype(np.float32) / 32767
        level = lambda data, r, a, b: float(np.abs(data[int(a * r / 1000):int(b * r / 1000)]).mean())  # noqa: E731
        silent = [level(dub, rate, a, b) for a, b in ((0, 950), (3300, 3450), (9130, 9190))]
        voiced = [level(dub, rate, a + 50, a + 400) for a in (1000, 3500, 6500, 9200)]
        check('the dub stem is silent between lines and voiced on them', max(silent) < 1e-3 and min(voiced) > .2,
              silent=silent, voiced=voiced)

        # 4. what the Studio plays and exports
        graph = capture_audio_graph(project)
        at_line = {Path(layer['source_path']).name for layer in preview_audio_layers(graph, 1500)}
        check("the Studio's preview graph plays the dub, not the original, at a line",
              'dub.wav' in at_line and 'bed-ducked.wav' in at_line and video.name not in at_line, layers=sorted(at_line))
        work = out / 'master'
        work.mkdir(exist_ok=True)
        master, _ = render_lane(graph['segments'], 0, 12_000, work, JobControl())
        samples, master_rate = dubbing.decode(master), dubbing.STEM_RATE        # 24-bit RF64: FFmpeg decodes it
        before = samples[int(.2 * master_rate):int(.8 * master_rate)]
        during = samples[int(1.2 * master_rate):int(1.8 * master_rate)]
        drop = band(during, master_rate, ORIGINAL_HZ) / max(1e-9, band(before, master_rate, ORIGINAL_HZ))
        check('the rendered project mix has the dub over the turned-down original',
              band(during, master_rate, BUILT_IN_HZ) > 5 * band(during, master_rate, ORIGINAL_HZ) and .1 < drop < .3,
              original_drop=round(drop, 3), rate=master_rate)

        # 5. export the mix, play, undo
        target = out / 'dub-mix.wav'
        ui.QFileDialog.getSaveFileName = staticmethod(lambda *a, **k: (str(target), ''))
        QTest.mouseClick(dialog.export, Qt.MouseButton.LeftButton)
        wait_for(lambda: dialog.job is None and target.exists(), 60000)
        wait(300)
        with wave.open(str(target), 'rb') as reader:
            length = reader.getnframes() / reader.getframerate()
        check('the mix exports as a 12-second WAV', abs(length - 12) < .1 and str(target) in dialog.status.text(),
              seconds=round(length, 3), status=dialog.status.text())
        dialog.grab().save(str(out / '02-dubbing-done.png'))
        dub_play = play_time()
        check('playback runs over the dub tracks', dub_play is not None and dub_play < 6,
              seconds_with_dub=dub_play, seconds_before=plain_play)
        page.grab().save(str(out / '03-studio-with-dub-tracks.png'))
        page.undo_stack.undo()
        wait(500)
        check('undo restores the original sound', [(t.id, t.muted) for t in project.audio_tracks] == tracks_before
              and dubbing.original_lane(project) == original_lane)
        from twobyteasr.projects.studio_project import studio_settings_path
        settings_text = studio_settings_path().read_text('utf-8')
        saved = json.loads(settings_text)
        check('choices are remembered without any key', saved.get('dubbing', {}).get('engine', {}).get('engine') == 'cosyvoice'
              and saved['dubbing']['bed'] == 'duck' and 'api_key' not in settings_text,
              dubbing=saved.get('dubbing'), file=str(studio_settings_path()))
        dialog.close()
        wait(300)
    except Exception as exc:  # noqa: BLE001
        import traceback
        check('no exception', False, error=repr(exc), trace=traceback.format_exc())
    finally:
        if page is not None:
            try:
                page.close_page()
            except Exception:
                pass
        if server is not None:
            server.shutdown()
        wait(300)
    passed = all(row['passed'] for row in checks)
    (out / 'result.json').write_text(json.dumps(dict(passed=passed, checks=checks), ensure_ascii=False, indent=2), 'utf-8')
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--child', action='store_true')
    args = parser.parse_args()
    out = args.output.resolve()
    if args.child:
        return _child(out)
    out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(ROOT / 'scripts'))
    from isolated_windows_desktop import run_on_desktop
    env = os.environ.copy()
    env.update(QT_QPA_PLATFORM='windows', PYTHONUTF8='1')
    code = run_on_desktop([sys.executable, '-X', 'utf8', str(Path(__file__).resolve()), '--child', '--output', str(out)],
                          cwd=ROOT, env=env, output=out / 'process', timeout=420)
    result = out / 'result.json'
    print(result.read_text('utf-8') if result.exists() else f'no result, exit code {code}')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
