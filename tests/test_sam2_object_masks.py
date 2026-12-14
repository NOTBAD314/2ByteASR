"""2026-12-04 (user): 「AI 对象蒙版」 uses SAM 2.1 when the user has downloaded it.

The model itself is not part of the tests: a stand-in worker speaks the same pipe protocol, so
these cover the app side -- where the files are looked for, the process hand-off, the fall back
to the older methods, and the rule that the download is offered only after the user selects.
"""
import os
import sys
import textwrap

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from twobyteasr.media import sam2_engine, smart_object_mask as som

STAND_IN = textwrap.dedent(r'''
    import json, sys
    out, source = sys.stdout.buffer, sys.stdin.buffer
    def reply(header, payload=b''):
        out.write(json.dumps(dict(header, bytes=len(payload))).encode() + bytes([10]) + payload); out.flush()
    if '--refuse' in sys.argv:
        reply({'ok': False, 'error': 'no-gpu'}); raise SystemExit(2)
    reply({'ok': True, 'device': 'stand-in'})
    steps = 0
    while True:
        line = source.readline()
        if not line: break
        message = json.loads(line); payload = source.read(message.get('bytes', 0))
        width, height = message.get('width', 0), message.get('height', 0)
        if message['op'] == 'quit': break
        if message['op'] == 'segment' and message.get('candidates') and len(message['points']) == 1 and not message['box']:
            x, y = map(int, message['points'][0][:2])
            def square(half):
                mask = bytearray(width * height)
                for row in range(max(0, y - half), min(height, y + half)):
                    mask[row * width + max(0, x - half):row * width + min(width, x + half)] = bytes([255]) * (min(width, x + half) - max(0, x - half))
                return bytes(mask)
            reply({'ok': True, 'candidates': [.9, .8, .5, .3]}, bytes([255]) * (width * height) + square(3) + square(10) + square(20))
        elif message['op'] == 'segment':
            mask = bytearray(width * height)
            left, top, right, bottom = map(int, message['box'] or (0, 0, width, height))
            for row in range(top, bottom): mask[row * width + left:row * width + right] = bytes([255]) * (right - left)
            reply({'ok': True}, bytes(mask))
        elif message['op'] == 'seed':
            held, steps = payload[width * height * 3:], 0; reply({'ok': True})
        elif message['op'] == 'next':
            steps += 1
            if '--lose-at' in sys.argv and steps >= int(sys.argv[sys.argv.index('--lose-at') + 1]):
                reply({'ok': True, 'present': False}, bytes(width * height))
            else:
                reply({'ok': True, 'present': True}, held)
        elif message['op'] == 'end': reply({'ok': True})
        else: reply({'ok': False, 'error': 'unknown'})
''')


@pytest.fixture
def stand_in(tmp_path, monkeypatch):
    script = tmp_path / 'stand_in_worker.py'
    script.write_text(STAND_IN, encoding='utf-8')
    engines = []

    def make(*extra):
        engine = sam2_engine.Engine([sys.executable, '-B', str(script), *extra])
        engines.append(engine)
        monkeypatch.setattr(sam2_engine, 'shared', lambda: engine)
        from contextlib import nullcontext
        monkeypatch.setattr(sam2_engine, 'lease', lambda **_: nullcontext())
        return engine
    yield make
    for engine in engines:
        engine.close()
    monkeypatch.setattr(sam2_engine, '_refused', '')


def test_one_click_on_a_puppet_picture_takes_the_largest_answer_rated_well_that_is_not_the_whole(stand_in):
    """SAM's own pick for one click is often a bit of a part (a highlight on a hand): the AI split asks for all its answers."""
    from twobyteasr.puppet import ai_layers
    engine = stand_in()
    rgb = np.zeros((60, 80, 3), np.uint8)
    answers = engine.segment(rgb, [(40, 30, True)], candidates=True)
    assert [score for _mask, score in answers] == [.9, .8, .5, .3] and answers[2][0].shape == (60, 80)
    single = engine.segment(rgb, [(40, 30, True)], (0, 0, 10, 10), candidates=True)
    assert len(single) == 1 and single[0][1] is None and int((single[0][0] > 127).sum()) == 100, 'no choice: the one answer'
    assert engine.segment(rgb, [(40, 30, True)]).shape == (60, 80), 'without candidates the reply is as before'
    rgba = np.zeros((60, 80, 4), np.uint8)
    rgba[..., :3], rgba[..., 3] = 200, 255
    mask = ai_layers.piece_mask(rgba, {'name': '手', 'points': [[40, 30, 1]]})
    assert int((mask > 127).sum()) == 400, 'the 20 x 20 answer: rated .5 of .9, the 40 x 40 one only .3'
    two = ai_layers.piece_mask(rgba, {'name': '手', 'points': [[40, 30, 1], [41, 31, 1]]})
    assert int((two > 127).sum()) == 60*80, "a second click is the model's own answer, as before"
    auto = ai_layers.piece_mask(rgba, {'name': '嘴', 'points': [[40, 30, 1]], 'auto': True})
    assert int((auto > 127).sum()) == 60*80, "a piece the window proposes is the model's own answer: a mouth is no largest answer"


def test_one_click_keeps_what_is_joined_to_it_and_an_opaque_picture_is_judged_by_its_figure():
    """The user's full-body 兔白 on a light grey ground: a click on the face also took the hands, one on the coat the
    whole character."""
    from twobyteasr.puppet import ai_layers
    rgb = np.full((60, 80, 3), 240, np.uint8)
    rgb[10:50, 20:60] = 90
    figure = np.zeros((60, 80), np.uint8)
    figure[10:50, 20:60] = 255
    face = np.zeros_like(figure)
    face[12:20, 36:44] = 255
    face_and_hands = face.copy()
    face_and_hands[30:34, 21:25] = face_and_hands[30:34, 55:59] = 255
    assert np.array_equal(ai_layers.part_of([(figure, .9), (face_and_hands, .8)], rgb, (40, 15)), face)
    assert np.array_equal(ai_layers.part_of([(face_and_hands, .9)], rgb, (57, 31)), np.where(np.arange(80) >= 50, face_and_hands, 0)), \
        'a click on one hand: that hand'
    assert np.array_equal(ai_layers.part_of([(face, .9)], rgb, (5, 5)), face), 'a click outside: the bit nearest it'
    assert ai_layers.ground(rgb).tolist() == [240, 240, 240] and ai_layers.ground(np.random.default_rng(2).integers(0, 256, (60, 80, 3))) is None


def test_status_names_what_is_missing_and_never_claims_ready_without_the_weights(tmp_path, monkeypatch):
    model = tmp_path / 'models' / 'SAM2' / sam2_engine.MODEL_NAME
    script = tmp_path / 'worker.py'
    monkeypatch.setattr(sam2_engine, 'model_path', lambda: model)
    monkeypatch.setattr(sam2_engine, 'worker_script', lambda: script)
    monkeypatch.setattr(sam2_engine, 'runtime_python', lambda: '')
    monkeypatch.setattr(sam2_engine, '_refused', '')
    assert sam2_engine.status() == 'unsupported' and sam2_engine.shared() is None      # no worker in this install
    script.write_text('', encoding='utf-8')
    assert sam2_engine.status() == 'no-runtime'
    monkeypatch.setattr(sam2_engine, 'runtime_python', lambda: sys.executable)
    assert sam2_engine.status() == 'no-model'
    model.parent.mkdir(parents=True)
    model.write_bytes(b'half a download')
    assert sam2_engine.status() == 'no-model'                                          # wrong size is not the model
    monkeypatch.setattr(sam2_engine, 'MODEL_SIZE', model.stat().st_size)
    assert sam2_engine.status() == 'ready'
    sam2_engine.refuse('no-gpu')
    assert sam2_engine.status() == 'unsupported'


def test_a_box_goes_to_the_model_and_a_failed_model_falls_back_to_the_local_method(stand_in):
    engine = stand_in()
    image = np.zeros((90, 160, 3), np.uint8)
    image[20:70, 40:120] = (220, 60, 60)
    result = som.Segmenter().segment(image, [], (40, 20, 120, 70))
    assert result.backend == 'SAM 2.1' and engine.device == 'stand-in', result.diagnostic
    assert result.alpha.shape == (90, 160) and result.alpha[45, 80] > 127 and result.alpha[5, 5] == 0
    # A caller with its own stand-ins (the older tests) never reaches for the model.
    assert som.Segmenter(roots=()).segment(image, [], (40, 20, 120, 70)).backend == 'local'
    engine.close()
    refused = stand_in('--refuse')
    result = som.Segmenter().segment(image, [], (40, 20, 120, 70))
    assert result.backend == 'local' and 'no-gpu' in result.diagnostic and result.alpha[45, 80] > 127
    assert sam2_engine._refused == 'no-gpu' and refused.process is None                 # not asked again this run


def test_tracking_follows_through_the_model_stops_where_it_loses_the_object_and_can_be_declined(stand_in):
    from .test_w2e_object_mask_and_tracking import Sequence, moving_scene
    from twobyteasr.timeline.object_masks import ObjectMask, Shape
    source = Sequence()
    seed = moving_scene(4)[1] * np.uint8(255)
    mask = ObjectMask.new(320, Shape.bitmap(seed))
    stand_in()
    result = som.propagate(source, 320, mask, 'both', 0, 800)
    assert result.backend == 'SAM 2.1' and not result.lost and not result.cancelled
    assert [key.ms for key in result.keys] == [index * 80 for index in (0, 1, 2, 3, 5, 6, 7, 8, 9)]
    # The stand-in hands the seed back for every frame: what is stored is the model's answer.
    for key in result.keys:
        assert not key.manual
        assert np.array_equal(ObjectMask.new(key.ms, key.shape).alpha(key.ms, seed.shape[::-1], styled=False) > 127, seed > 127)
    # The model no longer sees the object from the third frame on: nothing is invented, and (2026-12-08)
    # the mask is hidden from that frame instead of the run just ending on the last good outline.
    stand_in('--lose-at', '3')
    lost = som.propagate(source, 320, mask, 'forward', 0, 800)
    assert [key.ms for key in lost.keys] == [400, 480, 560] and lost.backend == 'SAM 2.1'
    assert lost.keys[-1].shape.data == '' and lost.final_ms == 560 and lost.absences == ((560, 720),)
    assert len(lost.stops) == 1 and '560 ms 离开画面' in lost.stops[0]
    # Cancelling works as before, and the older method is still there when asked for.
    seen = []
    stand_in()
    stopped = som.propagate(source, 320, mask, 'forward', 0, 800, cancel=lambda: len(seen) >= 2,
                            progress=lambda count, ms: seen.append(ms))
    assert stopped.cancelled and len(stopped.keys) == 2
    local = som.propagate(source, 320, mask, 'forward', 0, 800, use_sam2=False)
    assert local.backend == 'local' and len(local.keys) == 5


def test_the_download_is_offered_only_after_a_selection_and_only_when_the_weights_are_what_is_missing(monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.studio import sam2_setup
    app = QApplication.instance() or QApplication([])
    page = QWidget()
    row = sam2_setup.OfferRow(page, page)
    page.show()
    assert row.isHidden()                                   # nothing is said before the user selects
    for state in ('ready', 'no-runtime', 'unsupported'):
        monkeypatch.setattr(sam2_engine, 'status', lambda state=state: state)
        row.offer()
        assert row.isHidden()
    monkeypatch.setattr(sam2_engine, 'status', lambda: 'no-model')
    row.offer()
    assert not row.isHidden() and '309 MB' in row.words.text()
    started = []
    monkeypatch.setattr(sam2_setup, 'download', lambda target, done=None: started.append(target))
    row.get.click()
    assert started == [page]                                # downloading takes the user's click
    monkeypatch.setattr(sam2_engine, 'status', lambda: 'ready')
    row.offer()
    assert row.isHidden()                                   # declined: not asked again in this window
    page.deleteLater()


def test_the_weights_are_checked_against_the_pinned_size_and_hash_and_come_only_from_https(tmp_path, monkeypatch):
    import hashlib
    import importlib.util
    from pathlib import Path
    script = Path(sam2_engine.__file__).resolve().parents[2] / 'scripts' / 'prepare_sam2_model.py'
    spec = importlib.util.spec_from_file_location('prepare_sam2_model', script)
    preparer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(preparer)
    assert all(url.startswith('https://') and url.endswith(sam2_engine.MODEL_NAME) for url in sam2_engine.MODEL_URLS)
    assert len(sam2_engine.MODEL_SHA256) == 64 and sam2_engine.MODEL_SIZE > 300_000_000
    good = tmp_path / 'offline.pt'
    good.write_bytes(b'weights' * 100)
    monkeypatch.setattr(sam2_engine, 'MODEL_SIZE', good.stat().st_size)
    monkeypatch.setattr(sam2_engine, 'MODEL_SHA256', hashlib.sha256(good.read_bytes()).hexdigest())
    target = tmp_path / 'models' / 'SAM2' / sam2_engine.MODEL_NAME
    monkeypatch.setattr(sys, 'argv', ['prepare', '--target', str(target), '--offline-file', str(good)])
    assert preparer.main() == 0 and target.read_bytes() == good.read_bytes()
    assert not target.with_name(target.name + '.part').exists()
    bad = tmp_path / 'bad.pt'
    bad.write_bytes(b'x' * good.stat().st_size)
    other = tmp_path / 'other' / sam2_engine.MODEL_NAME
    monkeypatch.setattr(sys, 'argv', ['prepare', '--target', str(other), '--offline-file', str(bad)])
    assert preparer.main() == 2 and not other.exists()


def test_the_worker_and_the_model_code_ship_but_no_weights_do():
    from pathlib import Path
    root = Path(sam2_engine.__file__).resolve().parents[2]
    assert (root / 'scripts' / 'sam2_mask_worker.py').is_file()
    vendored = root / 'third_party' / 'sam2'
    assert (vendored / 'sam2' / 'sam2_video_predictor.py').is_file() and (vendored / 'LICENSE').is_file()
    assert (vendored / 'NOTICE.md').is_file()
    heavy = [path.name for path in vendored.rglob('*') if path.is_file() and path.stat().st_size > 1_000_000]
    assert heavy == []                                      # code only; the weights are the user's download
