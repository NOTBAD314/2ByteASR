"""Picture text with boxes, region and skipped subtitle band, 花字 track, trial overlay, LaMa layer (2026-12-09)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw

from twobyteasr.recognition import lama_inpaint as lama
from twobyteasr.recognition import onscreen_text as ot
from twobyteasr.recognition import visual_ocr as ocr
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def picture(path, size=(320, 180), background=(30, 90, 200), boxes=(), ink=(250, 250, 250)):
    image = Image.new('RGB', size, background)
    draw = ImageDraw.Draw(image)
    for x, y, w, h in boxes:
        draw.rectangle((x*size[0], y*size[1], (x+w)*size[0], (y+h)*size[1]), fill=ink)
    image.save(path)
    return path


def test_boxes_are_normalized_from_points_pixels_and_fractions():
    assert ocr._box([[32, 18], [96, 18], [96, 36], [32, 36]], 320, 180) == (.1, .1, .2, .1)
    assert ocr._box([32, 18, 64, 18], 320, 180) == (.1, .1, .2, .1)
    assert ocr._box((.9, .5, .3, .2)) == (.9, .5, .1, .2)          # clipped to the frame
    assert ocr._box(None) is None and ocr._box([]) is None and ocr._box([1, 2]) is None
    assert ocr._stored_line({'text': 'a', 'confidence': .9}).box is None      # an index from before boxes
    assert ocr._stored_line({'text': 'a', 'box': [.1, .2, .3, .4]}).box == (.1, .2, .3, .4)


def test_engines_read_new_rows_with_boxes_and_old_rows_without(monkeypatch):
    class Pipe:
        def write(self, _data):
            pass

        def flush(self):
            pass

    rapid = object.__new__(ocr.RapidOcr)
    rapid.process = SimpleNamespace(stdin=Pipe())
    reply = {'lines': [['标题', .98, [[10, 20], [110, 20], [110, 40], [10, 40]]], ['old', .7], [' ', .9, []]],
             'size': [200, 100]}
    rapid._read = lambda cancel, seconds: reply
    lines = rapid.recognize(Path('x.png'), None)
    assert [(line.text, line.box) for line in lines] == [('标题', (.05, .2, .5, .2)), ('old', None)]

    winrt = object.__new__(ocr.WinRTOcr)
    winrt.process = SimpleNamespace(stdin=Pipe())
    winrt._read = lambda cancel: {'lines': [{'t': 'BOSS', 'b': [50, 10, 100, 20]}, 'plain', {'t': 'boss'}], 'w': 200, 'h': 100}
    lines = winrt.recognize(Path('x.png'), None)
    assert [(line.text, line.box) for line in lines] == [('BOSS', (.25, .1, .5, .2)), ('plain', None)]


class Recorder:
    """An OCR stand-in: reports two lines at fixed places of whatever picture it is given."""
    name, cache_id, languages = 'stand-in', 'stand-in-1', ('中文',)

    def __init__(self, rows):
        self.rows, self.seen = rows, []

    def recognize(self, path, cancel):
        with Image.open(path) as image:
            self.seen.append((image.size, image.convert('RGB').getpixel((image.width//2, image.height-1))))
        return tuple(ocr.OcrLine(text, .9, box) for text, box in self.rows)

    def close(self):
        pass


def test_region_crop_and_skipped_band_map_back_to_the_whole_frame(tmp_path):
    frame = picture(tmp_path / 'f.png', size=(400, 200), background=(200, 200, 200))
    backend = Recorder([('花字', (.25, .1, .5, .2)), ('主字幕', (.1, .8, .8, .15))])
    lines = ocr.read_area(backend, frame, None, region=(.5, 0., .5, 1.), skip_bottom=.25, scratch=tmp_path)
    (size, bottom_pixel), = backend.seen
    assert size == (200, 200) and bottom_pixel == (0, 0, 0)          # the crop, with the band blacked out
    assert [(line.text, line.box) for line in lines] == [('花字', (.625, .1, .25, .2))]
    assert not list(tmp_path.glob('area-*'))                          # the crop file is gone
    whole = ocr.read_area(Recorder([('a', (.1, .1, .1, .1))]), frame, None)
    assert whole[0].box == (.1, .1, .1, .1)


def test_area_is_part_of_the_cache_identity_and_old_box_less_indexes_are_rescanned(tmp_path):
    source = tmp_path / 'video.mp4'
    source.write_bytes(b'not decoded')
    frames = [picture(tmp_path / f'{n}.jpg', boxes=[(.1, .1, .3, .1)], ink=(n*40, 0, 0)) for n in range(3)]

    def decoder(source, start, end, step, directory, cancel):
        for number, path in enumerate(frames):
            yield start + number*step, path

    backend = Recorder([('READY', (.1, .1, .3, .1))])
    whole = ocr.scan_identity(source, 0, 3000, 1000, backend)
    assert len(whole) == 8                                            # unchanged for a whole-picture scan
    limited = ocr.scan_identity(source, 0, 3000, 1000, backend, (.0, .0, 1., .5), .2)
    assert limited[:8] == whole and limited[8] == ['area', [0., 0., 1., .5], .2]
    cache = tmp_path / 'cache'
    result = ocr.scan_video(source, 0, 3000, cache=cache, step_ms=1000, backend=backend, decoder=decoder,
                            region=(.0, .0, 1., .5), skip_bottom=.2)
    assert result.frames and all(line.box for frame in result.frames for line in frame.lines)
    # An index written before boxes existed: same identity, lines without boxes.
    old_backend = Recorder([])
    old_backend.recognize = lambda path, cancel: (ocr.OcrLine('READY', .9),)
    ocr.scan_video(source, 0, 3000, cache=cache, step_ms=1000, backend=old_backend, decoder=decoder)
    assert ocr.load_cached(cache, whole) is not None and not ocr.has_boxes(ocr.load_cached(cache, whole))
    again = ocr.scan_video(source, 0, 3000, cache=cache, step_ms=1000, backend=backend, decoder=decoder,
                           require_boxes=True)
    assert not again.cached and ocr.has_boxes(again)


def frame(at, lines, thumbnail='', last=None):
    return SimpleNamespace(time_ms=at, last_ms=at if last is None else last, thumbnail=thumbnail,
                           lines=tuple(ocr.OcrLine(text, confidence, box) for text, confidence, box in lines))


def test_reads_join_into_items_with_a_steady_box_and_end():
    box = (.1, .1, .3, .1)
    frames = [frame(0, [('第一关', .9, box), ('HP 100', .3, (.7, .05, .2, .05))]),
              frame(1000, [('第一关', .95, (.105, .1, .3, .1)), ('BOSS 来了', .9, (.3, .5, .4, .1))]),
              frame(2000, [('第一闗', .8, (.1, .102, .3, .1))]),       # one letter read differently
              frame(5000, [('第一关', .9, box)])]                        # gone for three seconds: a new item
    items = ot.collect(frames, 1000)
    assert [(item.text, item.start_ms, item.end_ms, item.seen) for item in items] == [
        ('第一关', 0, 3000, 3), ('BOSS 来了', 1000, 2000, 1), ('第一关', 5000, 6000, 1)]
    assert items[0].box == (.1, .1, .3, .1)                           # median of the three reads
    assert [item.text for item in ot.active(items, 1500)] == ['第一关', 'BOSS 来了']


def test_two_engines_reading_the_same_place_give_one_line_without_cjk_gaps():
    lines = (ocr.OcrLine('LEVEL ONE', None, (.16, .1625, .227, .061)),
             ocr.OcrLine('LEVEL ONE 第 一 关', None, (.16, .157, .373, .075)),
             ocr.OcrLine('Main', None, (.5, .5, .1, .05)))
    assert [text for text, _c, _b in ot.frame_lines(lines)] == ['LEVEL ONE 第一关', 'Main']
    assert ot.tidy('第 一 关 BOSS 来 了') == '第一关 BOSS 来了'


def test_plate_is_the_median_background_around_the_words(tmp_path):
    path = picture(tmp_path / 'p.png', size=(400, 200), background=(10, 120, 40), boxes=[(.3, .4, .4, .2)])
    assert ot.plate_color(path, (.3, .4, .4, .2)) == '#0A7828'
    assert ot.ink_for('#0A7828') == '#FFFFFF' and ot.ink_for('#F0F0E0') == '#111111'


def make_project(tmp_path):
    project = SubtitleProject(StudioMedia(str(tmp_path / 'v.mp4'), width=1920, height=1080, duration_ms=20_000),
                              cues=[StudioCue('c1', 0, 2000, '主字幕')])
    project.validate()
    return project


def test_track_plan_positions_cues_with_a_plate_and_is_one_undo_step(tmp_path):
    from PySide6.QtGui import QUndoStack
    from twobyteasr.timeline.subtitle_import_command import ImportSubtitlesCommand
    project = make_project(tmp_path)
    thumb = picture(tmp_path / 't.png', size=(400, 225), background=(200, 30, 30), boxes=[(.25, .1, .5, .1)])
    items = [ot.OnscreenItem('第一关', 1000, 4000, (.25, .1, .5, .1), 1000, str(thumb)),
             ot.OnscreenItem('BOSS', 5000, 6000, (.6, .6, .2, .1), 5000, '')]
    plan = ot.plan_track(project, items)
    first, second = plan.cues
    assert first.transform['position_x'] == 960 and first.transform['position_y'] == 162
    assert first.transform['alignment'] == 5 and first.transform['position_locked']
    assert first.transform['onscreen_text']['plate_color'] == '#C81E1E'
    assert first.appearance_override == {'font_size': 86.4, 'shadow': 0, 'outline_width': 0, 'primary_color': '#FFFFFF'}
    assert 'plate_color' not in second.transform['onscreen_text']        # no picture: no plate
    assert ot.plan_track(project, items[:1], plate='none').cues[0].appearance_override == {'font_size': 86.4, 'shadow': 0}
    stack = QUndoStack()
    stack.push(ImportSubtitlesCommand(project, plan))
    track = plan.speakers[0].id
    assert [cue.text for cue in project.cues if cue.speaker_id == track] == ['第一关', 'BOSS']
    assert project.generation_metadata['subtitle_imports']['tracks'][track]['role'] == 'onscreen_text'
    again = SubtitleProject.from_dict(json.loads(json.dumps(project.to_dict())))
    restored = next(cue for cue in again.cues if cue.text == '第一关')
    assert restored.transform['onscreen_text']['plate_color'] == '#C81E1E'
    from twobyteasr.caption_style.style_resolution import resolve_cue_visual
    style = resolve_cue_visual(again, restored).style
    assert style.font_size == 86.4 and style.outline_width == 0 and style.primary_color.upper() == '#FFFFFF'
    # The plate is a rectangle of the original box drawn under the cue, whatever the cue now says.
    from twobyteasr.rendering.ass_compiler import compile_ass
    restored.text = '1'
    ass = compile_ass(again).splitlines()
    plate_at = next(n for n, line in enumerate(ass) if line.startswith('Dialogue:') and r'\p1' in line)
    assert r'\1c&H1E1EC8&' in ass[plate_at] and 'm 0 0 l ' in ass[plate_at]
    assert ass[plate_at].split(',')[1:3] == ['0:00:01.00', '0:00:04.00']
    text_at = next(n for n, line in enumerate(ass) if line.startswith('Dialogue:') and line.endswith('}1'))
    assert text_at > plate_at                                             # drawn on top of the plate
    assert sum(r'\p1' in line for line in ass) == 1                      # BOSS has no plate, 主字幕 neither
    stack.undo()
    assert [cue.id for cue in project.cues] == ['c1'] and all(s.id != track for s in project.speakers)
    second_plan = ot.plan_track(project, items)
    assert second_plan.speakers[0].name == '画面文字（花字）'
    stack.redo()
    assert ot.plan_track(project, items).speakers[0].name == '画面文字（花字）（2）'


def test_subtitle_band_follows_the_default_style(tmp_path):
    project = make_project(tmp_path)
    style = project.styles[0]
    style.alignment, style.margin_v, style.font_size, style.position_y = 2, 40, 60, None
    assert ot.subtitle_band(project) == round((40 + 150) / 1080, 3)
    style.alignment = 8
    assert ot.subtitle_band(project) == ot.DEFAULT_SKIP


def test_lama_status_names_what_is_missing(monkeypatch, tmp_path):
    worker, prepare = tmp_path / 'w.py', tmp_path / 'p.py'
    monkeypatch.setattr(lama, 'worker_script', lambda: worker)
    monkeypatch.setattr(lama, 'prepare_script', lambda: prepare)
    model = tmp_path / 'm' / lama.MODEL_NAME
    monkeypatch.setattr(lama, 'model_path', lambda kind='lama': model if kind == 'lama' else tmp_path / 'm' / 'other.onnx')
    monkeypatch.setattr(lama, 'runtime_python', lambda: '')
    assert lama.status() == 'unsupported'
    worker.write_text('', encoding='utf-8')
    prepare.write_text('', encoding='utf-8')
    if sys.platform != 'win32':
        return
    assert lama.status() == 'no-runtime'
    monkeypatch.setattr(lama, 'runtime_python', lambda: sys.executable)
    assert lama.status() == 'no-model'
    model.parent.mkdir()
    with open(model, 'wb') as file:
        file.truncate(lama.MODEL_SIZE)
    assert lama.status() == 'ready' and lama.status('manga') == 'no-model' and lama.puppet_model() == 'lama'
    for state in ('ready', 'no-runtime', 'no-model', 'unsupported'):
        assert lama.STATUS_TEXT[state]


FAKE_WORKER = r'''
import json, sys
from PIL import Image, ImageDraw
request = json.load(open(sys.argv[sys.argv.index('--request') + 1], encoding='utf-8'))
assert request['grow'] > 0 and request['feather'] > 0
for number, job in enumerate(request['jobs'], 1):
    image = Image.open(job['picture']).convert('RGB')
    draw = ImageDraw.Draw(image)
    for x, y, w, h in job['boxes']:
        draw.rectangle((x*image.width, y*image.height, (x+w)*image.width, (y+h)*image.height), fill=image.getpixel((0, 0)))
    image.save(job['output'])
    print(json.dumps({'done': number, 'of': len(request['jobs'])}), flush=True)
print(json.dumps({'ok': True, 'regions': len(request['jobs'])}))
'''


def test_erase_frame_runs_the_worker_with_a_request_and_reports_its_error(monkeypatch, tmp_path):
    script = tmp_path / 'fake_worker.py'
    script.write_text(FAKE_WORKER, encoding='utf-8')
    model = tmp_path / 'model.onnx'
    model.write_bytes(b'x')
    monkeypatch.setattr(lama, 'worker_script', lambda: script)
    monkeypatch.setattr(lama, 'runtime_python', lambda: sys.executable)
    monkeypatch.setattr(lama, '_environment', lambda: None)
    source = picture(tmp_path / 'in.png', boxes=[(.2, .2, .4, .2)])
    out = lama.erase_frame(source, [(.2, .2, .4, .2)], tmp_path / 'out.png', model=model)
    with Image.open(out) as image:
        assert image.getpixel((160, 54)) == (30, 90, 200)
    script.write_text('import json; print(json.dumps({"error": "RuntimeError: bad model"})); raise SystemExit(1)\n',
                      encoding='utf-8')
    with pytest.raises(lama.LamaUnavailable, match='bad model'):
        lama.erase_frame(source, [(.2, .2, .4, .2)], tmp_path / 'out2.png', model=model)
    with pytest.raises(lama.LamaUnavailable):
        lama.erase_frame(source, [(.2, .2, .4, .2)], tmp_path / 'out3.png', model=tmp_path / 'missing.onnx')
    script.write_text(FAKE_WORKER, encoding='utf-8')
    steps = []
    outs = lama.erase_frames([(source, [(.2, .2, .4, .2)], tmp_path / f'many-{n}.png') for n in range(3)], model=model,
                             progress=lambda done, of: steps.append((done, of)))
    assert [path.name for path in outs] == ['many-0.png', 'many-1.png', 'many-2.png'] and all(p.is_file() for p in outs)
    assert steps == [(1, 3), (2, 3), (3, 3)]                    # one process for all three pictures


def test_worker_squares_cover_nearby_boxes_together():
    import importlib.util
    spec = importlib.util.spec_from_file_location('lama_worker', ROOT / 'scripts' / 'lama_inpaint_worker.py')
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    squares = worker.regions([(.1, .1, .1, .05), (.21, .1, .1, .05), (.7, .8, .1, .05)], 1920, 1080, 512)
    assert len(squares) == 2
    for x0, y0, size, (left, top, right, bottom), line in squares:
        assert x0 <= left and y0 <= top and x0 + size >= right and y0 + size >= bottom
        assert 0 <= x0 <= 1920 - size and 0 <= y0 <= 1080 - size and size >= 256
        assert line == pytest.approx(.05*1080)
    # a line wider than the frame is tall: pieces side by side, each inside its square, together the whole line
    wide = worker.regions([(.03, .78, .95, .07)], 1280, 720, 512)
    assert len(wide) == 3
    for x0, y0, size, (left, top, right, bottom), line in wide:
        assert size <= 720 and x0 <= left and right <= x0 + size and y0 <= top and bottom <= y0 + size
    assert wide[0][3][0] == pytest.approx(.03*1280) and wide[-1][3][2] == pytest.approx(.98*1280)
    assert all(a[3][2] == pytest.approx(b[3][0]) for a, b in zip(wide, wide[1:]))


def test_video_patch_holds_the_hole_and_its_fade():
    box = (.25, .4, .5, .1)
    left, top, right, bottom = lama.patch_geometry(box, 1280, 720)
    line = .1*720
    reach = line*(lama.GROW + 2.5*lama.FEATHER)                 # hole margin + fade + the blur's tail
    assert top <= .4*720 - reach and bottom >= .5*720 + reach and left <= .25*1280 - reach


def test_prepare_script_refuses_a_file_that_is_not_the_published_model(tmp_path):
    bad = tmp_path / 'bad.onnx'
    bad.write_bytes(b'not the model')
    result = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'scripts' / 'prepare_lama_model.py'),
                             '--target', str(tmp_path / 'model' / lama.MODEL_NAME), '--offline-file', str(bad)],
                            capture_output=True, timeout=60)
    assert result.returncode == 2 and not (tmp_path / 'model' / lama.MODEL_NAME).exists()


def test_prepare_script_checks_the_anime_model_against_its_own_pin(tmp_path):
    lama_file = tmp_path / 'lama.onnx'
    lama_file.write_bytes(b'x' * 64)
    import importlib.util
    spec = importlib.util.spec_from_file_location('prepare_lama_model', ROOT / 'scripts' / 'prepare_lama_model.py')
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert lama.MODELS['manga']['sha256'] != lama.MODELS['lama']['sha256']
    assert lama.model_path('manga').name == 'lama-manga.onnx' and lama.model_path('manga').parent == lama.model_path().parent
    assert all(url.startswith('https://') and '/resolve/b55497aadbfcb9740e1ed16f008268d71b4f3f79/' in url
               for url in lama.MANGA['urls'])
    assert not script.verified(lama_file, 'manga')
    result = subprocess.run([sys.executable, '-X', 'utf8', str(ROOT / 'scripts' / 'prepare_lama_model.py'), '--model', 'manga',
                             '--target', str(tmp_path / 'model' / 'lama-manga.onnx'), '--offline-file', str(lama_file)],
                            capture_output=True, timeout=60)
    assert result.returncode == 2 and not (tmp_path / 'model' / 'lama-manga.onnx').exists()


def test_erase_video_lays_each_patch_over_its_time_only(tmp_path, monkeypatch):
    ffmpeg = lama._ffmpeg()
    source = tmp_path / 'src.mp4'
    subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=c=0x1E5AC8:s=320x180:r=10:d=3',
                    '-vf', 'drawbox=x=96:y=72:w=128:h=36:color=white:t=fill', '-pix_fmt', 'yuv420p', '-y', str(source)],
                   check=True, timeout=60)

    calls = []

    def erase(jobs, cancel=None, progress=None):
        calls.append([boxes for _frame, boxes, _output in jobs])
        for frame, boxes, output in jobs:
            with Image.open(frame) as image:
                image = image.convert('RGB')
                ImageDraw.Draw(image).rectangle((90, 66, 230, 114), fill=image.getpixel((5, 5)))
                image.save(output)
            if progress:
                progress(len(calls), len(jobs))
        return [Path(output) for *_, output in jobs]

    item = ot.OnscreenItem('LOGO', 0, 1500, (.3, .4, .4, .2), 0, '', source_ms=0)
    beside = ot.OnscreenItem('TAG', 1000, 2000, (.05, .05, .2, .1), 1000, '', source_ms=1000)
    later = ot.OnscreenItem('END', 2600, 2900, (.6, .7, .2, .1), 2600, '', source_ms=2600)
    shown = []
    output = lama.erase_video(source, [item, beside, later], tmp_path / 'out.mp4', erase=erase,
                              progress=lambda text, done, total: shown.append(text))
    # one call for every frame; the frame of the second item also loses the first, still on screen then
    assert calls == [[[item.box], [item.box, beside.box], [later.box]]]
    assert any('LaMa' in text for text in shown)

    def pixel(at):
        frame = tmp_path / f'check-{at}.png'
        subprocess.run([ffmpeg, '-hide_banner', '-loglevel', 'error', '-ss', str(at), '-i', str(output), '-frames:v', '1',
                        '-y', str(frame)], check=True, timeout=60)
        with Image.open(frame) as image:
            return image.convert('RGB').getpixel((160, 90))

    covered, later = pixel(.5), pixel(2.5)
    assert max(abs(a - b) for a, b in zip(covered, (30, 90, 200))) < 30      # the words are gone
    assert min(later) > 200                                                   # after the item, the box is back
    assert source.stat().st_size > 0 and not list(tmp_path.glob('*.part.mp4'))


class FakePage:
    def __init__(self, project, host):
        from PySide6.QtGui import QUndoStack
        from PySide6.QtWidgets import QWidget
        self.project = project
        self.project_path = ''
        self.video = host
        self.video_compositor = QWidget(host)
        self.video_compositor.setGeometry(0, 0, 640, 360)
        self.timeline = SimpleNamespace(playhead_ms=1500)
        self.undo_stack = QUndoStack()
        self.seeks = []

    def _seek(self, seconds):
        self.seeks.append(seconds)


def test_dialog_trial_overlay_and_track(qapp, tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QWidget
    from twobyteasr.studio import onscreen_text_ui as ui
    project = make_project(tmp_path)
    host = QWidget()
    host.resize(640, 360)
    host.show()
    page = FakePage(project, host)
    calls = []

    def scanner(project, start, end, cancel, progress, *, region, skip, step_ms, cache=None):
        calls.append((start, end, region, skip, step_ms))
        progress('读取中')
        return [ot.OnscreenItem('第一关', 1000, 4000, (.25, .1, .5, .1), 1000, ''),
                ot.OnscreenItem('BOSS', 2000, 3000, (.6, .6, .2, .1), 2000, '')]

    QSettings('2ByteASR', '2ByteASR').remove('onscreen_text')
    assert ui.area_for(page) == (None, 0.)                       # the evidence scan: unchanged until chosen
    dialog = ui.OnscreenTextDialog(page, scanner=scanner)
    dialog.show()
    assert dialog.skip.isChecked() and dialog.band.value() == round(ot.subtitle_band(project)*100)
    dialog.region = (.0, .0, 1., .6)
    dialog._area_changed()
    assert ui.area_for(page) == ((0., 0., 1., .6), round(dialog.band.value()/100, 4))
    dialog._trial()
    dialog.job.wait(5000)
    qapp.processEvents()
    assert calls[-1][:2] == (1500, min(20_000, 1500 + ot.TRIAL_MS)) and calls[-1][4] == ot.TRIAL_STEP_MS
    assert dialog.overlay is not None and dialog.overlay.isVisible()
    assert [item.text for item in dialog.overlay.shown()] == ['第一关', 'BOSS'][:1]
    page.timeline.playhead_ms = 2500
    assert [item.text for item in dialog.overlay.shown()] == ['第一关', 'BOSS']
    assert dialog.overlay.geometry() == page.video_compositor.geometry()
    assert dialog.results.count() == 2 and not project.speakers[1:]
    dialog.results.itemDoubleClicked.emit(dialog.results.item(1))
    assert page.seeks == [2.0]
    dialog.close_trial()
    assert dialog.overlay is None
    dialog.plate_segments.buttons[dialog.plate.findData('none')].click()
    dialog._generate()
    dialog.job.wait(5000)
    qapp.processEvents()
    track = dialog.last_track
    assert [cue.text for cue in project.cues if cue.speaker_id == track] == ['第一关', 'BOSS']
    assert page.undo_stack.count() == 1
    page.undo_stack.undo()
    assert all(cue.speaker_id != track for cue in project.cues)
    dialog.close()
    QSettings('2ByteASR', '2ByteASR').remove('onscreen_text')
    host.close()
