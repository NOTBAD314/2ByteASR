"""Real-window walk: 「AI 拆层…」 with the real DWPose, LaMa and SAM 2.1 on the sample bunny.

  C:/Users/Tubai2/2ByteASR-dev/.venv-main/Scripts/python.exe -X utf8 scripts/verify_puppet_ai_headed.py --out Z:/2ByteASR/tmp/bunny-puppet/ai

Needs what the user downloads, already on this computer (nothing is downloaded here): the picture-text scan's runtime
(``--ocr``, the ``ocr`` folder of a runtimes folder: ONNX Runtime for DWPose and LaMa), the models (``--models``: a
folder with ``DWPose``, ``LaMa`` and ``SAM2``) and the model runtime's Python with CUDA (``--main``, for SAM 2.1). The
isolated app is given them as junctions in its own folders. The window, the private desktop, the isolated data and the
local core pack are those of scripts/verify_puppet_tools_headed.py; the user's desktop, mouse and keyboard are never
touched.

  0  DWPose, LaMa and SAM 2.1 read as installed.
  1  The window opens on the flattened bunny: DWPose ran and was not believed (a chibi), the outline's guess is used and
     the window says so.
  2  One click on her left hand: the piece covers the hand the PSD has (it used to be a bit of it).
  3  「拆成图层」: LaMa fills what the front pieces hid, the clip is a layered puppet in one undo step.

Prints ``PASS|FAIL <check>`` per check and ``INFO`` lines, saves ``walk-*.png`` into --out and exits 0 only when every check
passed. A picture still has to be looked at.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import verify_puppet_character_headed as character  # noqa: E402

tools, base = character.tools, character.base
DEV = Path(r'C:\Users\Tubai2\2ByteASR-dev\tmp\pose-ai')
WANTED = {'PUPPET_AI_OCR': ('--ocr', DEV / 'runtimes' / 'ocr'), 'PUPPET_AI_MODELS': ('--models', DEV / 'models'),
          'PUPPET_AI_MAIN': ('--main', '')}


def _given():
    """The three places from the command line into the environment, which the child inherits (it drops 2BYTEASR_*)."""
    for name, (flag, default) in WANTED.items():
        if flag in sys.argv:
            at = sys.argv.index(flag)
            os.environ[name] = sys.argv[at+1]
            del sys.argv[at:at+2]
        elif name not in os.environ and default:
            os.environ[name] = str(default)
    if 'PUPPET_AI_MAIN' not in os.environ:
        import json
        registry = Path(os.environ.get('LOCALAPPDATA', '')) / '2ByteASR' / 'runtimes' / 'registry.json'
        try:
            os.environ['PUPPET_AI_MAIN'] = json.loads(registry.read_text('utf-8'))['runtimes']['main']['python_executable']
        except (OSError, ValueError, KeyError):
            pass
    if '--child' in sys.argv:
        os.environ['TWOBYTEASR_MAIN_PYTHON'] = os.environ.get('PUPPET_AI_MAIN', '')
        os.environ['TWOBYTEASR_DEVELOPER_RUNTIMES'] = '1'         # a Python outside its runtime folder, as a source run may
        work = Path(sys.argv[sys.argv.index('--work')+1])
        os.environ['2BYTEASR_RUNTIME_ROOT'] = str(work / 'data' / 'runtimes')


_given()


def flattened(path):
    """The PSD as one picture, and each tagged part's visible pixels: {tag: (h, w) bool}."""
    import numpy as np
    from PIL import Image
    from twobyteasr.puppet import psd
    from twobyteasr.puppet.auto_rig import tags_of
    drawing = psd.read(path)
    layers = [layer for layer in tags_of(drawing.layers) if layer.visible and layer.rgba.size]
    canvas = Image.new('RGBA', drawing.canvas, (0, 0, 0, 0))
    masks = []
    for layer in layers:
        canvas.alpha_composite(Image.fromarray(layer.rgba, 'RGBA'), (layer.x, layer.y))
        mask = np.zeros((drawing.canvas[1], drawing.canvas[0]), bool)
        h, w = layer.rgba.shape[:2]
        region = mask[layer.y:layer.y+h, layer.x:layer.x+w]
        region |= layer.rgba[:region.shape[0], :region.shape[1], 3] > 60
        masks.append(mask)
    seen = {}
    for index, (layer, mask) in enumerate(zip(layers, masks)):
        above = np.zeros_like(mask)
        for other in masks[index+1:]:
            above |= other
        if layer.tag:
            seen[layer.tag] = seen.get(layer.tag, np.zeros_like(mask)) | (mask & ~above)
    return canvas, seen


def prepared(walk):
    """0"""
    import _winapi
    from twobyteasr.media import sam2_engine
    from twobyteasr.puppet import ai_pose
    from twobyteasr.recognition import lama_inpaint
    from twobyteasr.runtime_paths import get_runtime_paths, managed_runtime_root
    models, runtimes = Path(get_runtime_paths().model_root), Path(managed_runtime_root())
    links = {runtimes / 'ocr': Path(os.environ['PUPPET_AI_OCR'])}
    links.update({models / name: Path(os.environ['PUPPET_AI_MODELS']) / name for name in ('DWPose', 'LaMa', 'SAM2')})
    for link, target in links.items():
        link.parent.mkdir(parents=True, exist_ok=True)
        if not link.exists():
            _winapi.CreateJunction(str(target), str(link))
    states = dict(pose=ai_pose.status(), lama=lama_inpaint.status(), sam=sam2_engine.status())
    walk.check('0 DWPose, LaMa and SAM 2.1 read as installed', set(states.values()) == {'ready'},
               dict(states, models=str(models), runtimes=str(runtimes), main=os.environ.get('TWOBYTEASR_MAIN_PYTHON')))


def opened(walk):
    """1"""
    from twobyteasr.studio import puppet_decompose
    said = walk.info.setdefault('dialog_said', [])
    original = puppet_decompose.DecomposeDialog._say
    puppet_decompose.DecomposeDialog._say = lambda self, words, wrong=False: (said.append(str(words)), original(self, words, wrong))[1]
    clip = walk.clip()
    puppet_decompose.open_dialog(walk.page, clip.id)
    dialog = walk.dialog = getattr(walk.page, puppet_decompose.OPEN)
    walk.wait(lambda: dialog.rgba is not None and dialog.pieces and all(p.get('overlay') is not None for p in dialog.pieces), 120)
    walk.rest(.5)
    walk.shot_of(dialog, '01-opened', 'the window on the bunny, the pieces the outline proposes')
    walk.info['proposed'] = [piece['name'] for piece in dialog.pieces]
    walk.check('1 DWPose ran, was not believed on a chibi, and the window said so', any('认不出这个角色的关节' in words for words in said)
               and dialog.joints and max(point[2] for point in dialog.joints.values()) <= .5, dict(said=said, proposed=walk.info['proposed']))


def clicked(walk, truth):
    """2"""
    import numpy as np
    import cv2
    from PySide6.QtCore import QPointF
    dialog = walk.dialog
    dialog.add_piece('左手', 'hand_l')
    hand = truth['hand_l']
    deep = cv2.distanceTransform(np.pad(hand.astype(np.uint8), 1), cv2.DIST_L2, 5)[1:-1, 1:-1]
    y, x = np.unravel_index(int(deep.argmax()), deep.shape)
    area, canvas = dialog.canvas.area(), dialog.canvas
    share = area.width() / canvas.size_of[0]
    walk.click(canvas, QPointF(area.x() + x*share, area.y() + y*share))
    piece = dialog.chosen()
    walk.wait(lambda: piece.get('mask') is not None and piece.get('overlay') is not None, 60)
    walk.rest(.5)
    walk.shot_of(dialog, '02-hand', 'one click on her left hand')
    mask = piece.get('mask')
    found = 0. if mask is None else float(((mask > 127) & hand).sum()) / max(1., float(((mask > 127) | hand).sum()))
    walk.info['hand'] = dict(click=[int(x), int(y)], iou=round(found, 3), points=piece.get('points'))
    walk.check('2 one click covers the hand the PSD has', found >= .8, walk.info['hand'])


def made(walk):
    """3"""
    dialog, before = walk.dialog, walk.step()
    notes = walk.expect_notice('03-notice', 'the notice after the split')
    walk.press_button(dialog.go)
    from shiboken6 import isValid
    walk.wait(lambda: (not isValid(dialog) or not dialog.isVisible()) and walk.step() > before, 240)
    walk.rest(1)
    notes.pop('poll').stop()
    walk.info['notice'] = {key: notes.get(key) for key in ('heading', 'detail')}
    document = walk.document() if 'puppet' in (walk.clip().effects or {}) else {}
    walk.recompose()
    walk.shot('04-made', 'the bunny as a layered puppet')
    filled = [words for words in walk.info.get('dialog_said', []) if 'LaMa' in words]
    walk.check('3 split into layers in one undo step, LaMa filled the hidden parts',
               len(document.get('parts', [])) >= 3 and walk.step() == before + 1 and bool(filled),
               dict(parts=[part.get('name') for part in document.get('parts', [])], steps=walk.step() - before, filled=filled,
                    notice=walk.info['notice']))


def walk_through(walk, until):
    folder = walk.work / 'project'
    folder.mkdir()
    picture, truth = flattened(character.SAMPLES / 'bunny.psd')
    picture.save(folder / 'bunny.png')
    path = Path(base.build_project(folder, 'ai', film_s=6, pictures=[(str(folder / 'bunny.png'), 0, 5000, {}, {})]))
    if not walk.check('the project opens', walk.open(path, silent=True)):
        return
    walk.project_path, walk.shown_ms = path, 6000
    walk.page.activateWindow()
    steps = (prepared, opened, lambda walk: clicked(walk, truth), made)
    for number, step in enumerate(steps):
        if number > until:
            break
        began = time.monotonic()
        try:
            step(walk)
        except Exception:
            import traceback
            walk.check(f'{number} runs to its end', False, traceback.format_exc()[-1500:])
            walk.shot(f'9{number}-stopped', 'where the step stopped')
            break
        walk.info[f'step_{number}_s'] = round(time.monotonic()-began)


tools.__file__ = str(Path(__file__).resolve())
tools.__doc__ = __doc__
tools.walk_through = walk_through
tools.LAST = 3


if __name__ == '__main__':
    character.samples()
    raise SystemExit(tools.main())
