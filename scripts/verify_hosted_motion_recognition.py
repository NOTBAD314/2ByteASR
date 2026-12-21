"""Hosted Studio on a ten-second local video. A standalone Whisper adapter runs on
the actual timeline mix; no provider configuration, model downloads or remote calls.
Run with the main Python, --video <local clip> --offset <seconds>.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT.parent.parent
WHISPER = BASE / 'models/Whisper-large-v3-turbo'
PYTHON = BASE / '.venv-moss/Scripts/python.exe'


def decode(source, output):
    def offline(event, args):
        if event in ('socket.connect', 'socket.getaddrinfo'):
            raise PermissionError('Offline recognition only')
    sys.addaudithook(offline)
    import wave
    import numpy as np
    import torch
    from transformers import WhisperProcessor, WhisperForConditionalGeneration

    processor = WhisperProcessor.from_pretrained(WHISPER, local_files_only=True)
    model = WhisperForConditionalGeneration.from_pretrained(
        WHISPER, local_files_only=True, dtype=torch.float16).eval().cuda()
    deadline = time.monotonic()+40
    while not Path(source).is_file() and time.monotonic()<deadline:
        time.sleep(.05)
    with wave.open(Path(source).read_text(encoding='utf8'), 'rb') as file:
        assert file.getframerate() == 16000 and file.getnchannels() == 1
        audio = np.frombuffer(file.readframes(file.getnframes()), dtype=np.int16).astype(np.float32)/32768
    assert abs(len(audio)-160000) < 1600 and abs(audio).max() > .01
    batch = processor(audio, sampling_rate=16000, return_tensors='pt', return_attention_mask=True)
    with torch.inference_mode():
        ids = model.generate(batch.input_features.cuda().half(), attention_mask=batch.attention_mask.cuda(),
                             language='zh', task='transcribe', return_timestamps=True, num_beams=2)
    rows = processor.tokenizer.decode(ids[0].cpu().tolist(), skip_special_tokens=True, output_offsets=True)['offsets']
    Path(output).write_text(json.dumps(rows, ensure_ascii=False), encoding='utf8')


class LocalWhisper:
    PIPELINE_BUILD_ID = 'hosted-whisper'
    __file__ = __file__

    def set_cancellation_token(self, token):
        self.token = token

    def check_runtime(self, legacy):
        assert PYTHON.is_file() and (WHISPER / 'model.safetensors').is_file()

    def precompute_moss_batch_cache(self, media_paths, legacy):
        pass

    def process_media(self, media_path, file_index, file_total, legacy, runtime_context=None):
        from twobyteasr.projects.studio_project import create_studio_outputs
        start = time.monotonic()
        output = Path(os.environ['HOSTED_OUT']) / 'offsets.json'
        temp = output.parent / 'input.tmp'
        temp.write_text(str(media_path), encoding='utf8')
        temp.replace(output.parent / 'input.txt')
        assert self.worker.wait(timeout=40) == 0
        cues = []
        for index, item in enumerate(json.loads(output.read_text(encoding='utf8'))):
            a, b = item['timestamp']
            if a is not None and b is not None and 0 <= a < min(10, b) and item['text'].strip():
                cues.append(SimpleNamespace(cue_id=f'local-{index}', start=a, end=min(10, b),
                                            text=item['text'].strip(), speaker='S00'))
        assert cues
        result = create_studio_outputs(media_path, cues, txt_path='',
            target_project_path=runtime_context.studio_project_path, recognition_snapshot=runtime_context.recognition_snapshot,
            generation_metadata=dict(job_id=runtime_context.job_id, media_identity=runtime_context.media_identity))
        runtime_context.committed_result_ref = json.loads(result['result_ref_json'])
        return '', '', time.monotonic()-start


def test_hosted(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QScrollArea
    import subtitle_core
    from twobyteasr.app.ui import MainWindow
    from twobyteasr.design.theme_manager import apply_application_theme
    from twobyteasr.projects.studio_project import (StudioMedia, SubtitleProject, save_project, load_project,
                                                    register_recent_project, studio_settings_path)
    from twobyteasr.projects.persistence_queue import queue_for
    from twobyteasr.studio.tool_panel_pages import show_tool_panel
    from twobyteasr.timeline.studio_edit_sequence import sequence_of
    from twobyteasr.timeline.studio_media_pool import add_video_clip, create_video_track
    from twobyteasr.recognition.recognition_input import prepare_recognition_input
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    from twobyteasr.recognition.run_context import RuntimeContext
    from tests.test_transform_card_a3 import KEYS
    app = QApplication.instance() or QApplication([])
    assert app.platformName() == 'windows'
    apply_application_theme(app)
    out = Path(os.environ['HOSTED_OUT'])
    video = out/'input.mp4'
    project = SubtitleProject(StudioMedia(str(video), video.name, 10000, 'sample', width=640, height=360))
    project.validate()
    project.media_pool[0].video_metadata.update(has_video=True, width=640, height=360, fps=25)
    track = project.video_tracks[0]
    track.locked = sequence_of(project).video_track_locked = False
    clip = track.clips[0]
    clip.effects = {'video_keyframes': KEYS}
    second = create_video_track(project)
    other = add_video_clip(project, second.id, clip.asset_id, timeline_in_ms=0, source_out_ms=10000,
                           audio_enabled=False)
    path = tmp_path/'test.2byteproj'
    save_project(project, path)
    register_recent_project(path, source_media=str(video))
    win = MainWindow([], subtitle_core, LocalWhisper(), None)
    win.showMaximized()
    engine = LocalWhisper()
    engine.check_runtime(subtitle_core)
    with (out/'asr.log').open('wb') as log:
        engine.worker = subprocess.Popen([str(PYTHON), '-B', '-X', 'utf8', __file__, '--decode',
                                         str(out/'input.txt'), str(out/'offsets.json')],
                                        stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW)

    def wait(pred, seconds=8):
        deadline = time.monotonic()+seconds
        while not pred() and time.monotonic() < deadline:
            QTest.qWait(30)
        assert pred()

    def shot(name):
        QTest.qWait(80)
        assert win.windowHandle().isExposed()
        assert win.screen().grabWindow(int(win.winId())).scaledToWidth(1500).save(str(out/(name+'.png')))

    try:
        ready = []
        win.open_studio_project(str(path), mode='edit', source='hosted-validation', on_ready=lambda *_: ready.append(True))
        wait(lambda: ready and win.built_page('studio') and win.studio_page.project and win.studio_page.timeline.isVisible()
             and hasattr(win.studio_page, 'video_motion_list'), 23)
        page = win.studio_page
        page._video_clip_selected(track.id, clip.id)
        show_tool_panel(page, 'video')
        if hasattr(page.video_motion_card, 'set_expanded'):
            page.video_motion_card.set_expanded(True)
        listing = page.video_motion_list
        lane = listing.rows['position'].track
        scale = listing.rows['scale'].track
        QTest.qWait(550)
        listing.refresh(force=True)
        parent = lane.parentWidget()
        while parent and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent:
            parent.ensureWidgetVisible(lane, 0, 65)
        shot('before')
        assert lane.window() is win and lane.isVisible() and lane.width() > 40
        assert win.childAt(lane.mapTo(win, lane.rect().center())) is lane
        ruler = listing.ruler
        QTest.mouseClick(ruler, Qt.LeftButton, pos=QPoint(round(ruler.x_of(1800)), 8))
        QTest.qWait(450)  # settle the player's asynchronous frame acknowledgement
        stamp = page.timeline.playhead_ms
        assert abs(stamp-1800) < 120
        start = QPoint(round(lane.x_of(2000)), 1)
        QTest.mouseClick(lane, Qt.LeftButton, pos=start)
        assert page.timeline.playhead_ms == stamp

        def drag(a, b, label):
            QTest.mousePress(lane, Qt.LeftButton, pos=a)
            QTest.mouseMove(lane, b)
            shot(label)
            QTest.mouseRelease(lane, Qt.LeftButton, pos=b)

        drag(start, lane.mapFrom(listing, scale.mapTo(listing, QPoint(round(scale.x_of(4000)),
                                                                      scale.height()-1))), 'box')
        assert listing.gestures.selection == {('position', 3000), ('scale', 3000)}
        hit = QPoint(round(lane.x_of(3000)), round(lane.key_y(3000)))
        drag(hit, hit + QPoint(round(lane.x_of(4000)-lane.x_of(3000)), 0), 'move')
        moved = lane.times()[1]
        assert abs(moved-4000)<145 and moved == scale.times()[1] and page.timeline.playhead_ms == stamp
        page.undo_stack.undo()
        assert lane.times()[1] == 3000
        page.undo_stack.redo()
        assert lane.times()[1] == moved
        QTest.keyClick(lane, Qt.Key_C, Qt.ControlModifier)
        assert len(page._motion_key_clipboard) == 4
        page._video_clip_selected(second.id, other.id)
        page._seek(1.)
        QTest.qWait(400)
        listing.refresh(force=True)
        QTest.mouseClick(lane, Qt.LeftButton, pos=start)
        QTest.keyClick(lane, Qt.Key_V, Qt.ControlModifier)
        assert lane.times() == scale.times() == [1000]
        shot('paste')
        print('hosted motion', stamp, moved, lane.times(), flush=True)
        page.save()
        wait(lambda: not queue_for(page).busy and page.undo_stack.isClean())
        current = page.project
        assert not current.cues
        win._handle_studio_recognition_request('prepare', str(video), str(path), _save_ready=True)
        snapshot = win._studio_recognition_context['snapshot']
        assert snapshot['merge_in_studio']
        prepared = prepare_recognition_input(snapshot, out, str(BASE/'tools/ffmpeg/bin/ffmpeg.exe'))
        context = RuntimeContext()
        context.job_id = 'local-whisper'
        context.recognition_snapshot = snapshot
        context.media_identity = media_identity_for_task(prepared, context)
        context.media_identity['fingerprint'] = snapshot['fingerprint']
        context.studio_project_path = str(path.parent/'recognition-results'/context.job_id/'识别结果.2byteproj')
        with ThreadPoolExecutor(1) as executor:
            future = executor.submit(engine.process_media, prepared, 1, 1, subtitle_core, context)
            mode = page.canvas_background.mode
            mode.setCurrentIndex(mode.findData('blur'))
            mode.activated.emit(mode.currentIndex())
            assert not future.done() and current.studio_state['canvas_background']['mode'] == 'blur'
            wait(future.done, 75)
            future.result()
        win._finish_studio_recognition(context.studio_project_path, context.committed_result_ref)
        QTest.qWait(350)
        shot('merged')
        assert page.project is current and current.cues, page._recognition_status_sticky
        assert page.cue_table.isVisible() and page.cue_model.rowCount() == len(current.cues)
        assert current.studio_state['canvas_background']['mode'] == 'blur' and not page.undo_stack.isClean()
        page.undo_stack.undo()
        assert not current.cues and current.studio_state['canvas_background']['mode'] == 'blur'
        page.undo_stack.redo()
        page.save()
        wait(lambda: not queue_for(page).busy and page.undo_stack.isClean())
        reopened = load_project(path)
        assert [c.text for c in current.cues] == [c.text for c in reopened.cues]
        assert reopened.speakers == current.speakers and reopened.studio_state['canvas_background']['mode'] == 'blur'
        library = json.loads(studio_settings_path().read_text(encoding='utf8'))['recent_projects']
        assert [Path(r['path']).resolve() for r in library] == [path.resolve()]
        assert not Path(context.studio_project_path).exists()
        print('offline Whisper', len(current.cues), 'single project', page._recognition_status_sticky, flush=True)
    finally:
        if engine.worker.poll() is None:
            engine.worker.kill()
            engine.worker.wait(timeout=3)
        win.hide()
        if win.built_page('studio'):
            win.studio_page.close_page()


if __name__ == '__main__':
    if sys.argv[1:2] == ['--decode']:
        decode(*sys.argv[2:])
        sys.exit()
    import argparse
    import tempfile
    parser = argparse.ArgumentParser()
    parser.add_argument('--video', type=Path, required=True)
    parser.add_argument('--offset', type=float, default=0.)
    args = parser.parse_args()
    out = Path(tempfile.mkdtemp(prefix='hosted-', dir=ROOT/'tmp')).resolve()
    print('Output', out, flush=True)
    subprocess.run([str(BASE/'tools/ffmpeg/bin/ffmpeg.exe'), '-nostdin', '-v', 'error', '-ss', str(args.offset),
                    '-i', str(args.video), '-t', '10', '-vf', 'scale=640:360', '-r', '25', '-c:v', 'libx264',
                    '-preset', 'ultrafast', '-c:a', 'aac', '-ac', '1', str(out/'input.mp4')], timeout=20, check=True)
    env = dict(os.environ, QT_QPA_PLATFORM='windows', HOSTED_OUT=str(out), HF_HUB_OFFLINE='1',
               TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', CUDA_CACHE_DISABLE='1',
               TWOBYTEASR_TEST_ROOT=str(out/'user'), PYTHONDONTWRITEBYTECODE='1')
    proc = subprocess.Popen([sys.executable, '-B', '-m', 'pytest', '-p', 'no:cacheprovider', '-p', 'tests.conftest',
                             '--disable-warnings', '--tb=short', '-qs', __file__], cwd=ROOT, env=env)
    try:
        sys.exit(proc.wait(timeout=50))
    except subprocess.TimeoutExpired:
        subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], timeout=3)
        raise
