"""「AI 拆层…」: one picture of a character becomes a layered, rigged puppet (2026-12-12; laid out anew 2026-12-13).

``open_dialog(page, clip_id)`` is what the menu entry and the card's button do. The window shows the picture on the left
(``puppet_split_canvas``) with the pieces ``ai_layers.proposals`` guesses, each with its range and a label; a picture
without a clear edge is cut out of its ground first (``ai_layers.foreground``). The tools there say where a piece is or
is not; SAM 2.1 shows at once what it takes the piece for. On the right (``puppet_split_layers``) are the layers that
makes, split in memory a moment after each change (``puppet_split_layers.trial``), with the bones and what was painted
in. 「放进时间轴」 files those layers rigged (``puppet/auto_rig.py``); 「只绑骨，不拆层」 leaves the picture whole and gives
it bones (``puppet/ai_pose.py``).

One undo step puts the result in place of the clip's picture, with its place, size and effects as they are
(``puppet_make.make_command``). The clip of a puppet that was made from one picture keeps its still and gets the new
document; what its keys say about pins that are gone goes too.

Everything slow runs on the window's own thread (``_Worker``). Nothing of the project changes before the command, which is
dropped when the clip is another by then. Nothing is downloaded but on 下载: SAM 2.1 the way the object mask does it
(``sam2_setup.download``), DWPose on a button that says what it is, where it comes from and how large it is.
"""
from __future__ import annotations

import itertools
import logging
import queue
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton,
                               QVBoxLayout, QWidget)

from ..i18n import tr, user_text
from . import puppet_entry

OPEN = '_puppet_decompose'              # on the page: its window, while there is one
COLOURS = ('#FF7AA2', '#4FB3FF', '#FFB020', '#58C46B', '#B07CFF', '#FF6A4D', '#1FBFB0', '#E5C100', '#8AA0FF', '#D977C8')
_log = logging.getLogger(__name__)


def kinds() -> list[tuple[str, str]]:
    """(name, tag) of the pieces a character usually has, for 加一块 and 「这是」."""
    left, right = tr('左'), tr('右')
    return [(str(tr('脸')), 'face'), (str(tr('头发')), 'hair_front'), (str(tr('后发')), 'hair_back'),
            (str(tr('身体')), 'body'), (str(tr('裙子')), 'skirt'),
            *((str(tr(words, side=side)), f'{tag}_{end}') for words, tag in (
                ('{side}耳', 'ear'), ('{side}手臂', 'arm'), ('{side}手', 'hand'), ('{side}腿', 'leg'), ('{side}脚', 'foot'))
              for side, end in ((left, 'l'), (right, 'r'))),
            (str(tr('左眼')), 'eye_l'), (str(tr('右眼')), 'eye_r'), (str(tr('嘴')), 'mouth'), (str(tr('尾巴')), 'tail'),
            (str(tr('饰品')), 'accessory'), (str(tr('背景')), 'background')]


# ---------------------------------------------------------------- the ways in

def one_picture(document) -> bool:
    """Whether a puppet's document is one picture, as 「做成木偶」 makes it."""
    return len(document.get('parts') or ()) == 1


def add_menu(page, menu, track, clip, asset) -> None:
    """「AI 拆层…」 on the menu of a still picture, also of one that is a puppet already."""
    why, clip_id = puppet_entry.refusal(page.project, track, asset), clip.id
    if 'puppet' in clip.effects and not one_picture(_document(clip) or {}):
        return
    action = menu.addAction(tr('AI 拆层（{reason}）', reason=why) if why else tr('AI 拆层…'), lambda: open_dialog(page, clip_id))
    action.setEnabled(not why)


def section(card) -> QWidget:
    """The button of a ``PuppetCard``: there while the chosen puppet is one picture."""
    return _Section(card)


class _Section(QWidget):
    def __init__(self, card):
        super().__init__()
        self.setObjectName('videoPuppetDecompose')
        self.page, self.session = card.page, card.session
        from . import puppet_card_widgets as pw
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 8, 0, 0)
        self.button = pw.IconFlat(None, 'AI 拆层…', 'fa5s.layer-group')
        self.button.setObjectName('video_puppet_decompose')
        self.button.setToolTip(tr('把这张图拆成头发、脸、身体等图层并绑好骨骼，头就能转起来'))
        self.button.clicked.connect(self._open)
        line.addWidget(self.button)
        line.addStretch(1)
        self.session.changed.connect(self.refresh)
        self.refresh()

    def _open(self):
        clip = self.session.clip()
        if clip is not None:
            open_dialog(self.page, clip.id)

    def refresh(self):
        self.setVisible(self.session.editable() and one_picture(self.session.document() or {}))


def open_dialog(page, clip_id, *, auto_rig=False, layer_id=None) -> None:
    """Open the window for a clip, or bring the one that is open to the front."""
    there = getattr(page, OPEN, None)
    if there is not None:
        if there.clip_id == clip_id and there.layer_id == layer_id and not auto_rig:
            there.raise_()
            there.activateWindow()
            return
        if there.busy:
            page._show_studio_hint(tr('上一个木偶还没做好'))
            return
        there.close()
    if getattr(page, puppet_entry.RUNNING, False):
        page._show_studio_hint(tr('上一个木偶还没做好'))
        return
    found = puppet_entry.located(page.project, clip_id)
    if found is None or not puppet_entry._core_ready(page):
        return
    document = None
    if 'puppet' in found[1].effects:
        document = _document(found[1])
        if document is None:
            from .puppet_session import LOST
            from ..puppet import store
            page._show_studio_hint(tr(LOST, folder=store.PROJECT_FOLDER))
            return
        if layer_id is None and not auto_rig and not one_picture(document):
            page._show_studio_hint(tr('请在骨骼与图层页选择要拆分的图层'))
            return
        if layer_id is not None:
            from ..puppet import layer_split
            why = layer_split.refusal(document, layer_id, found[1].effects['puppet'])
            if why:
                page._show_studio_hint(why)
                return
    card = getattr(page, 'puppet_card', None)
    if card is not None and card.ready and card.rig_card.ready:
        card.rig_card.stop_solo()
    dialog = DecomposeDialog(page, *found, auto_rig=auto_rig, layer_id=layer_id, document=document)
    setattr(page, OPEN, dialog)
    dialog.show()


def _document(clip) -> dict | None:
    from ..puppet import store
    from ..puppet.clip_binding import binding
    record = binding(clip.effects)
    try:
        return None if record is None else store.get_document(record['doc'])
    except (store.PuppetStoreError, ValueError, OSError):
        return None


# ---------------------------------------------------------------- what the thread does

def picture(source, stopped=lambda: False):
    """The still picture as the app shows it, (h, w, 4) uint8 RGBA."""
    import numpy as np
    from ..media.animated_gif import GifFrames
    from .puppet_make import PictureUnreadable
    try:
        frames = GifFrames(source, cancelled=stopped)
        try:
            (width, height, pixels), *_rest = frames.frame_at(0)
        finally:
            frames.close()
    except InterruptedError:
        raise
    except Exception as exc:
        raise PictureUnreadable(str(exc)) from exc
    return np.frombuffer(pixels, np.uint8).reshape(height, width, 4)[..., [2, 1, 0, 3]].copy()


def found_joints(rgba, stopped=lambda: False):
    """(joints, a sentence when DWPose is there and did not help): DWPose's where it is sure, else those the outline
    gives (``ai_pose.trusted``)."""
    from ..puppet import ai_pose
    if ai_pose.installed():
        try:
            found = ai_pose.joints(rgba, stopped=stopped)
        except ai_pose.PoseUnavailable as exc:
            _log.warning('DWPose did not answer: %s', exc)
            return ai_pose.template_joints(rgba), str(tr('DWPose 这次没有跑成，已改用按轮廓估计的关节'))
        joints, seen = ai_pose.trusted(found, ai_pose.template_joints(rgba))
        if not seen:
            _log.info('DWPose saw no figure (best shoulder %.2f)', max((found.get(f'shoulder_{side}') or [0, 0, 0])[2]
                                                                        for side in ai_pose.SIDES))
            return joints, str(tr('DWPose 认不出这个角色的关节（Q 版、动物或没画身体时常这样），已改用按轮廓估计的关节'))
        return joints, ''
    return ai_pose.template_joints(rgba), ''


def _on_canvas(document, texture):
    """The one picture of a puppet where its canvas has it: points, boxes and joints are places of the canvas."""
    import cv2
    import numpy as np
    high, wide = document['canvas']['height'], document['canvas']['width']
    x, y, width, height = (round(value) for value in document['parts'][0]['rect'])
    if (texture.shape[1], texture.shape[0]) != (width, height):
        texture = cv2.resize(texture, (max(1, width), max(1, height)), interpolation=cv2.INTER_LINEAR)
    if (x, y, width, height) == (0, 0, wide, high):
        return texture
    canvas = np.zeros((high, wide, 4), np.uint8)
    left, top, right, bottom = max(0, x), max(0, y), min(wide, x+width), min(high, y+height)
    canvas[top:bottom, left:right] = texture[top-y:bottom-y, left-x:right-x]
    return canvas


def _whole(rgba, name):
    """The picture in one piece as an ``Imported``, the document as 「做成木偶」 makes it."""
    import hashlib
    import io
    import uuid
    from PIL import Image
    from ..puppet import document, layers
    encoded = io.BytesIO()
    Image.fromarray(rgba).save(encoded, 'PNG', compress_level=1)
    made = document.new_document(puppet_id=uuid.uuid4().hex, name=name, width=rgba.shape[1], height=rgba.shape[0],
                                 texture_sha=hashlib.sha256(encoded.getvalue()).hexdigest())
    return layers.Imported(made, {made['textures'][0]['id']: encoded.getvalue()}, name, [])


def opaque(rgba) -> bool:
    """Whether the picture has no clear edge: a character drawn on a ground, or a frame of a video."""
    import numpy as np
    alpha = rgba[..., 3]
    return float(np.mean(np.concatenate([alpha[0], alpha[-1], alpha[:, 0], alpha[:, -1]]) >= 250)) > .9


def _first_look(source, document, stopped):
    """(the picture to split, its joints, the pieces to begin with, a sentence when something did not work, the picture as
    it was when it was cut out of its ground or None)."""
    from ..puppet import ai_layers, layers, store
    if isinstance(source, tuple):
        from .puppet_video import read_frame
        rgba = read_frame(source, stopped)
    elif document is None:
        rgba = picture(source, stopped)
    elif not one_picture(document):
        return None, None, [], '', None
    else:
        rgba = _on_canvas(document, layers.pixels(store.texture_path(document['textures'][0]['sha256']).read_bytes()))
    joints, note = found_joints(rgba, stopped)
    original = None
    if opaque(rgba) and ai_layers.model_state() == 'ready':
        try:
            subject = ai_layers.foreground(rgba, joints, stopped=stopped)
        except ai_layers.CannotDecompose:
            note = note or str(tr('没能自动抠出主体，先按整张图提议部位；可以用框选把角色框住'))
        else:
            original, rgba = rgba, subject
            joints, again = found_joints(rgba, stopped)
            note = note or again
    return rgba, joints, ai_layers.proposals(rgba, joints), note, original


def split(rgba, pieces, name, *, masks=None, puppet_id=None, progress=lambda share, words: None, stopped=lambda: False):
    """File the picture as a layered, rigged character: the ``puppet_import.Filed``."""
    from ..puppet import ai_layers, layers
    from . import puppet_import
    puppet_import._check_engine()
    cut = ai_layers.decompose(rgba, pieces, masks=masks, progress=lambda share, words: progress(.9*share, words),
                              stopped=stopped)
    progress(.9, tr('正在绑定骨骼'))
    made = layers.document_from(cut, name, (rgba.shape[1], rgba.shape[0]), puppet_id=puppet_id, source='ai', notes=cut.notes)
    return puppet_import.filed(made, stopped, rig=True)


def rigged_whole(rgba, name, joints, *, document=None, stopped=lambda: False):
    """File the picture in one piece with bones: the ``puppet_import.Filed``. ``document``: the one-picture puppet it
    is already, whose pins and sway stay."""
    from ..puppet import ai_pose, layers
    from . import puppet_import
    puppet_import._check_engine()
    if document is None:
        made = _whole(rgba, name)
    else:
        made = layers.Imported(document, layers.stored_textures(document), name, [])
    alphas = layers.alphas(made.document, made.textures)
    if not one_picture(made.document):
        from ..puppet import auto_rig
        rigged = auto_rig.with_sway(made.document, alphas) if made.document.get('bones') else auto_rig.rigged(made.document, alphas)
    else:
        rigged = made.document if made.document.get('bones') else ai_pose.pose_bones(made.document, joints, alphas)
        rigged = ai_pose.with_sway(rigged, joints, alphas)
    return puppet_import.filed(layers.with_document(made, rigged), stopped)


def changed_record(record, made, whole) -> dict:
    """The clip's record with the new document. Split into layers (``whole`` False) the picture has none of its old pins
    and chains, so only what moves all of it stays."""
    record = {**record, 'doc': made.rigged or made.document}
    if not whole:
        record = {key: value for key, value in record.items() if key in ('id', 'doc', 'fps', 'keys')}
        record['keys'] = {name: keys for name, keys in (record.get('keys') or {}).items() if name.startswith('root.')}
        if not record['keys']:
            del record['keys']
    return record


def command_for(project, track, clip, made, whole, *, split_layer=None):
    """The one undo step that puts the filed character in place of the clip's picture."""
    title = tr('自动绑骨') if whole else tr('AI 拆层')
    if 'puppet' in clip.effects:
        from .puppet_commands import set_puppet_command
        record = clip.effects['puppet']
        if split_layer is not None:
            from ..puppet import layer_split
            document, layer_id = split_layer
            record = layer_split.detached(record, document, layer_id)
        return set_puppet_command(project, track.id, clip.id, changed_record(record, made, whole), title)
    from .puppet_make import Made, make_command
    command = make_command(project, clip.id, Made(made.puppet_id, made.rigged or made.document, made.still, made.identity,
                                                  made.pad))
    command.setText(str(title))
    return command


class _Worker:
    """One thread that does what it is given, in turn. Answers wait in ``answers``: (key, result or exception)."""

    def __init__(self):
        self.jobs, self.answers, self.closed = queue.Queue(), queue.Queue(), threading.Event()
        threading.Thread(target=self._run, name='puppet-decompose', daemon=True).start()

    def ask(self, key, work):
        self.jobs.put((key, work))

    def close(self):
        self.closed.set()
        self.jobs.put(None)

    def _run(self):
        while (job := self.jobs.get()) is not None and not self.closed.is_set():
            key, work = job
            try:
                answer = work()
            except Exception as exc:    # noqa: BLE001 - the window says what it means
                answer = exc
            del work, job
            self.answers.put((key, answer))


# ---------------------------------------------------------------- the window

class DecomposeDialog(QDialog):
    """The picture on the left with the tools and the ranges (``puppet_split_canvas``), the layers it makes on the right
    (``puppet_split_layers``), split again by itself a moment after each change."""

    def __init__(self, page, track, clip, asset, *, auto_rig=False, layer_id=None, document=None):
        super().__init__(page)
        from ..app.rounded_dialog import RoundedDialogShell
        from ..design.studio_theme import apply_secondary_surface_theme
        from .puppet_make import _seen
        self.setObjectName('puppetDecomposeDialog')
        self.page, self.project, self.clip_id, self.before = page, page.project, clip.id, _seen(asset, clip)
        self.name = puppet_entry.picture_name(asset)
        from .puppet_video import source_at
        source = source_at(page, clip, asset)
        self.video = isinstance(source, tuple) and layer_id is None
        self.at_ms = max(clip.timeline_in_ms, min(int(page.timeline.playhead_ms), clip.timeline_out_ms - 1))
        self.document = document if not self.video else None
        if 'puppet' in clip.effects and document is None:
            raise ValueError('missing puppet document')
        self.auto_rig, self.layer_id = auto_rig, layer_id
        self.rgba = self.joints = self.original = None     # the picture split; as it was before it was cut out
        self.pieces, self.touched, self.picked = [], False, None
        self.busy, self.result = None, None         # (what is being done, its stop) / a filed character that waits
        self.found, self.stale, self.trying, self.layer = None, True, None, None    # the trial split and its card
        self.found_order = []                       # the pieces it was split from
        self.undone, self.redone = [], []
        self._numbers, self._tries, self._colours = itertools.count(1), itertools.count(1), itertools.cycle(COLOURS)
        worker = self.worker = _Worker()
        page.destroyed.connect(lambda *_: worker.close())
        self._build()
        screen = (page.screen() or QApplication.primaryScreen()).availableGeometry()
        self.shell = RoundedDialogShell(self, self.body, title=str(tr('AI 拆层')), chip=self.name[:24],
                                        size=(min(1240, round(screen.width()*.94)), min(800, round(screen.height()*.92))),
                                        margins=(22, 14, 16, 16))
        self.shell.header.layout().insertWidget(2, self.views, 0, Qt.AlignmentFlag.AlignVCenter)
        apply_secondary_surface_theme(self)
        self.timer = QTimer(self, interval=30)
        self.timer.timeout.connect(self._look)
        self.timer.start()
        self.again = QTimer(self, singleShot=True, interval=1200)
        self.again.timeout.connect(self._try)
        self._say(tr('正在看这张图…'))
        self._refresh()
        document, stopped = self.document, self.worker.closed.is_set
        if layer_id is not None:
            from ..puppet import layer_split
            self.worker.ask(('open', None), lambda: (layer_split.image(document, layer_id), None, [], '', None))
        else:
            self.worker.ask(('open', None), lambda: _first_look(source, document, stopped))

    # ---------------------------------------------------------------- built
    def _build(self):
        from PySide6.QtGui import QKeySequence, QShortcut
        from PySide6.QtWidgets import QFrame, QLineEdit, QScrollArea, QStackedWidget
        from ..design.presentation import button_role
        from ..design.soft_widgets import SegmentedControl
        from .puppet_split_canvas import SplitCanvas
        from .puppet_split_layers import BonesView, LayerGrid, Preview
        self.body = QWidget()
        column = QVBoxLayout(self.body)
        column.setContentsMargins(0, 2, 6, 0)
        column.setSpacing(8)
        combo = QComboBox()
        for words, key in ((tr('拆开前'), 'before'), (tr('对照'), 'both'), (tr('拆开后'), 'after')):
            combo.addItem(words, key)
        combo.setCurrentIndex(1)
        combo.currentIndexChanged.connect(lambda _index: self._viewed())
        self.view = combo
        self.views = SegmentedControl(combo)        # keeps its own object name: the theme draws the chosen one by it
        self.views.setFixedWidth(250)
        _segments(self.views)
        self.hint = QLabel()
        self.hint.setObjectName('puppetDecomposeHint')
        self.hint.setWordWrap(True)
        column.addWidget(self.hint)
        if self.layer_id is not None:
            from ..puppet import layer_split
            if layer_split.controls(self.document, self.layer_id)[0]:
                self._lost(column, tr('拆分会清除本层的图钉、摆动链和相关关键帧，可一步撤销。'))
        elif self.document is not None and (self.document.get('pins') or self.document.get('chains')):
            self._lost(column, tr('拆成图层后，这个木偶原来的图钉和摆动会去掉，可以撤销；「只绑骨，不拆层」会留着它们。'))

        middle = QHBoxLayout()
        middle.setSpacing(14)
        self.canvas = SplitCanvas(self)
        self.canvas.pointed.connect(self._pointed)
        self.canvas.framed.connect(self._framed)
        self.canvas.lassoed.connect(self.lasso)
        self.canvas.erased.connect(self._erased)
        self.canvas.moved.connect(self._pinned)
        self.canvas.picked.connect(self.choose)
        self.canvas.command.connect(self._command)
        self.canvas.tool_changed.connect(lambda _tool: self._hinted())
        middle.addWidget(self.canvas, 11)

        self.right = QWidget()
        self.right.setObjectName('puppetSplitRight')
        side = QVBoxLayout(self.right)
        side.setContentsMargins(0, 0, 0, 0)
        side.setSpacing(8)
        tabs = QComboBox()
        for words, key in ((tr('一张张'), 'cards'), (tr('骨骼'), 'bones'), (tr('补出来的部分'), 'filled')):
            tabs.addItem(words, key)
        tabs.currentIndexChanged.connect(lambda _index: self._tabbed())
        self.tab = tabs
        self.tabs = SegmentedControl(tabs)
        _segments(self.tabs)
        side.addWidget(self.tabs)
        self.stack = QStackedWidget()
        self.grid = LayerGrid()
        self.grid.picked.connect(self._card)
        scroll = QScrollArea()
        scroll.setObjectName('puppetSplitScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(self.grid)
        scroll.viewport().setAutoFillBackground(False)
        scroll.setStyleSheet('#puppetSplitScroll, #puppetSplitScroll > QWidget { background: transparent; }')
        self.stack.addWidget(scroll)
        self.bones = BonesView()
        self.stack.addWidget(self.bones)
        side.addWidget(self.stack, 1)

        self.detail = QFrame()
        self.detail.setObjectName('puppetSplitDetail')
        self.detail.setFrameShape(QFrame.Shape.StyledPanel)
        line = QHBoxLayout(self.detail)
        line.setContentsMargins(10, 10, 10, 10)
        line.setSpacing(12)
        self.preview = Preview()
        line.addWidget(self.preview, 0, Qt.AlignmentFlag.AlignTop)
        fields = QVBoxLayout()
        fields.setSpacing(6)
        named = QHBoxLayout()
        self.rename = QLineEdit()
        self.rename.setObjectName('puppetSplitName')
        self.rename.setPlaceholderText(str(tr('图层的名字')))
        self.rename.editingFinished.connect(self._renamed)
        named.addWidget(self.rename, 1)
        self.kind = QComboBox()
        self.kind.setObjectName('puppetDecomposeKind')
        self.kind.setToolTip(tr('这是什么部位：决定它画在前面还是后面、怎么绑骨'))
        self.kind.addItem(tr('别的东西'), '')
        for name, tag in kinds():
            self.kind.addItem(name, tag)
        # Already in the user's language. The language pass would look 左脚 up backwards among every language's words
        # and find 左腿 (Japanese for it is 左脚), so the box showed 左腿 for a foot.
        user_text(self.kind)
        self.kind.activated.connect(self._kind_chosen)
        named.addWidget(self.kind)
        fields.addLayout(named)
        self.facts = QLabel()
        self.facts.setObjectName('speakerMeta')
        self.facts.setWordWrap(True)
        fields.addWidget(self.facts, 1)
        buttons = QHBoxLayout()
        buttons.setSpacing(6)
        self.edit = QPushButton(tr('在左边改'))
        self.edit.setToolTip(tr('选中这一块，到左边的图上点选、框选或擦掉'))
        self.edit.clicked.connect(self._edit_here)
        self.merge = QPushButton(tr('和后一层合并'))
        self.merge.setToolTip(tr('和画在它后面的那一层合成一层'))
        self.merge.clicked.connect(self.merge_back)
        self.remove = QPushButton(tr('删掉'))
        self.remove.setToolTip(tr('不单独拆出这一块，它的地方归回身体或其余部分'))
        self.remove.clicked.connect(self._removed)
        for button in (self.edit, self.merge, self.remove):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        buttons.addStretch(1)
        fields.addLayout(buttons)
        line.addLayout(fields, 1)
        side.addWidget(self.detail)
        middle.addWidget(self.right, 9)
        column.addLayout(middle, 1)

        self.warn = QFrame()
        self.warn.setObjectName('puppetSplitWarn')
        self.warn.setStyleSheet('#puppetSplitWarn { background: rgba(245, 184, 61, 38); border: 1px solid rgba(245, 184, 61, 120);'
                                ' border-radius: 9px; }')
        row = QHBoxLayout(self.warn)
        row.setContentsMargins(12, 6, 8, 6)
        self.warned = QLabel()
        self.warned.setObjectName('puppetSplitWarned')
        self.warned.setWordWrap(True)
        row.addWidget(self.warned, 1)
        self.fix = QPushButton(tr('去改'))
        self.fix.setAutoDefault(False)
        self.fix.clicked.connect(self._fix_warned)
        row.addWidget(self.fix)
        self.warn.hide()
        column.addWidget(self.warn)

        self.offers = {}
        for key, work in (('sam', self._download_sam), ('pose', self._download_pose), ('lama', self._download_lama),
                          ('see', self._see)):
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            words, button = QLabel(), QPushButton(tr('下载'))
            words.setWordWrap(True)
            words.setObjectName('speakerMeta')
            button.setObjectName(f'puppetDecompose_{key}')
            button.setAutoDefault(False)
            button.clicked.connect(work)
            line.addWidget(words, 1)
            line.addWidget(button)
            row.hide()
            column.addWidget(row)
            self.offers[key] = row, words, button

        foot = QHBoxLayout()
        foot.setSpacing(8)
        told = QVBoxLayout()
        told.setSpacing(4)
        self.words = QLabel()
        self.words.setObjectName('puppetDecomposeWords')
        self.words.setWordWrap(True)
        self.bar = QProgressBar()
        self.bar.setObjectName('busyDialogBar')
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(6)
        self.bar.hide()
        told.addWidget(self.words)
        told.addWidget(self.bar)
        foot.addLayout(told, 1)
        self.cancel = button_role(QPushButton(tr('取消')), 'secondary')
        self.cancel.clicked.connect(self._cancelled)
        self.subject = button_role(QPushButton(tr('按连通区域拆开')), 'secondary')
        self.subject.setVisible(self.layer_id is not None)
        self.subject.clicked.connect(lambda: self._start(False, automatic=True))
        self.whole = button_role(QPushButton(tr('只绑骨，不拆层')), 'secondary')
        self.whole.setVisible(self.layer_id is None)
        self.whole.setObjectName('puppetDecomposeWhole')
        self.whole.setToolTip(tr('整张图不拆开，只找关节绑好骨骼和摆动链；原来的骨骼和图钉留着'))
        self.whole.clicked.connect(lambda: self._start(True))
        self.go = button_role(QPushButton(tr('拆开这一层') if self.layer_id else tr('放进时间轴')), 'primary')
        self.go.setObjectName('puppetDecomposeGo')
        self.go.setDefault(True)
        self.go.clicked.connect(lambda: self._start(False))
        for button in (self.cancel, self.subject, self.whole, self.go):
            foot.addWidget(button, 0, Qt.AlignmentFlag.AlignBottom)
        column.addLayout(foot)

        for keys, work in ((('V',), lambda: self.canvas.set_tool('point')), (('X',), lambda: self.canvas.set_tool('not')),
                           (('B',), lambda: self.canvas.set_tool('box')), (('L',), lambda: self.canvas.set_tool('lasso')),
                           (('E',), lambda: self.canvas.set_tool('erase')), (('Ctrl+Z',), self.undo),
                           (('Ctrl+Shift+Z', 'Ctrl+Y'), self.redo), (('Ctrl+0',), self.canvas.fit)):
            for key in keys:
                QShortcut(QKeySequence(key), self, work)
        self._hinted()

    def _lost(self, column, words):
        lost = QLabel(words)
        lost.setObjectName('puppetDecomposeLost')
        lost.setWordWrap(True)
        column.addWidget(lost)

    def _hinted(self):
        from .puppet_split_canvas import HINTS
        if self.layer_id is not None:
            first = tr('点选、框选或套索要拆出的部分，未选中的像素会留在原来那一层。')
        elif self.video:
            first = tr('取播放头处的画面，新建独立的木偶图层，原视频留着。')
        else:
            first = tr('左边告诉它每一块在哪里，右边马上看到拆开后的一张张图层。')
        self.hint.setText(f'{first} {tr(HINTS[self.canvas.tool])}')

    def _viewed(self):
        key = self.view.currentData()
        self.canvas.setVisible(key != 'after')
        self.right.setVisible(key != 'before')

    def _tabbed(self):
        key = self.tab.currentData()
        self.stack.setCurrentIndex(1 if key == 'bones' else 0)
        self.grid.set_mode('filled' if key == 'filled' else 'cards')

    # ---------------------------------------------------------------- shown
    def chosen(self) -> dict | None:
        return self.pieces[self.picked] if self.picked is not None and 0 <= self.picked < len(self.pieces) else None

    def can_point(self) -> bool:
        return self.busy is None and self.rgba is not None and self.chosen() is not None

    def _say(self, words, wrong=False):
        self.words.setText(str(words))
        self.words.setStyleSheet('color: #D64545;' if wrong else '')

    def choose(self, index):
        """Choose a piece, on the picture and among the layers."""
        self.picked = index if 0 <= index < len(self.pieces) else None
        layers = (self.found or {}).get('layers') or []
        self.layer = next((number for number, layer in enumerate(layers) if layer['piece'] == self.picked
                           and self.picked is not None), self.layer if self.picked is None else None)
        self._refresh()

    def _card(self, index):
        self.layer, self.picked = index, self.found['layers'][index]['piece']    # None: what nobody asked for
        self._refresh()

    def _refresh(self):
        free = self.busy is None and self.rgba is not None
        self.whole.setEnabled(free)
        self.subject.setEnabled(free)
        self.go.setEnabled(free and bool(self.pieces))
        self.canvas.tools.set_disabled({*(() if self.undone and free else ('undo',)), *(() if self.redone and free else ('redo',)),
                                        *(() if free else ('add',))})
        self.grid.set_chosen(self.layer)
        self._detail()
        self._warned()
        self._offers()
        self.canvas.update()

    def _detail(self):
        layers = (self.found or {}).get('layers') or []
        layer = layers[self.layer] if self.layer is not None and self.layer < len(layers) else None
        piece = self.chosen() if layer is None or layer['piece'] is not None else None
        seen = (self.found or {}).get('filled_by') == 'see-through'       # its layers are not pieces clicked on the left
        free = self.busy is None and self.rgba is not None
        self.detail.setEnabled(free and (layer is not None or piece is not None))
        self.preview.set_picture(None if layer is None else layer['big'])
        name = layer['name'] if layer is not None else piece['name'] if piece is not None else ''
        if not self.rename.hasFocus():
            self.rename.setText(name)
        self.kind.setEnabled(free and piece is not None)
        tag = piece['tag'] if piece is not None else layer['tag'] if seen and layer is not None else None
        self.kind.setCurrentIndex(max(0, self.kind.findData(tag)) if tag else 0)
        self.edit.setEnabled(free and piece is not None)
        self.remove.setEnabled(free and piece is not None)
        self.merge.setEnabled(free and layer is not None and self.layer > 0 and not self.stale)
        if layer is None:
            self.facts.setText(str(tr('拆好后，点右边的一张图层看它占多少、补了多少') if piece is None else
                                   tr('「{name}」还没拆出来：左边点一下它在哪里', name=piece['name'])))
            return
        behind = layers[self.layer-1]['name'] if self.layer > 0 else None
        ahead = layers[self.layer+1]['name'] if self.layer+1 < len(layers) else None
        place = (tr('画在「{ahead}」后面', ahead=ahead) if behind is None and ahead else
                 tr('画在「{behind}」前面', behind=behind) if ahead is None and behind else
                 tr('画在「{behind}」前面、「{ahead}」后面', behind=behind, ahead=ahead) if behind else '')
        from .puppet_split_layers import _percent
        facts = [tr('占角色 {p}%', p=_percent(layer['share'])), place,
                 tr('被挡住、补出来的 {p}%', p=round(100*layer['filled']))]
        if layer['piece'] is None and not seen:
            facts.append(tr('这一层是没点到的部分；要单独拆出其中一块，在左边点「加一块」'))
        self.facts.setText(' · '.join(str(fact) for fact in facts if fact))

    def _warned(self):
        layers, notes = (self.found or {}).get('layers') or [], (self.found or {}).get('notes') or []
        from .puppet_split_layers import LARGE, _percent
        large = next((number for number, layer in enumerate(layers) if layer['share'] > LARGE and layer['piece'] is not None), None)
        words = []
        if large is not None:
            words.append(tr('「{name}」占角色 {p}%，可能多拿了别的部分', name=layers[large]['name'], p=_percent(layers[large]['share'])))
        words.extend(notes)
        self.warn_layer = large
        self.warn.setVisible(bool(words) and self.found is not None)
        self.warned.setText('；'.join(str(word) for word in words))
        self.fix.setVisible(large is not None)

    def _fix_warned(self):
        if self.warn_layer is not None:
            self._card(self.warn_layer)
            self._edit_here()

    def _edit_here(self):
        if self.view.currentData() == 'after':
            self.view.setCurrentIndex(1)
        self.canvas.set_view('only')
        self.canvas.setFocus()

    def _offers(self):
        from ..local_models.storage_leftovers import size_text
        from ..puppet import ai_layers, ai_pose
        free = self.busy is None
        state, (row, words, button) = ai_layers.model_state(), self.offers['sam']
        row.setVisible(state != 'ready')
        if state != 'ready':
            words.setText(str(tr('拆图层要用 SAM 2.1（Meta，Apache-2.0，约 309 MB，只下载一次）：点一下就认出头发、脸和身体。不下载也能「只绑骨，不拆层」。')
                              if state == 'no-model' else ai_layers.ModelMissing(state)))
            button.setVisible(state == 'no-model')
            button.setEnabled(free and not getattr(self.page, '_sam2_setup_active', False))
        state, (row, words, button) = ai_pose.status(), self.offers['pose']
        row.setVisible(state == 'missing')
        if state == 'missing':
            words.setText(str(tr('关节是按轮廓估计的。下载 DWPose（Hugging Face 的 {repository}，{licence}，约 {size}）找得更准，只下载一次。',
                                 repository=ai_pose.REPOSITORY, licence=ai_pose.LICENSE,
                                 size=size_text(ai_pose.download_size()))))
            button.setText(str(tr('下载 DWPose（{size}）', size=size_text(ai_pose.download_size()))))
            button.setEnabled(free)
        from ..recognition import lama_inpaint
        state, (row, words, button) = lama_inpaint.status('manga'), self.offers['lama']
        row.setVisible(state in ('no-model', 'no-runtime') and self.layer_id is None)
        size = size_text(lama_inpaint.MANGA['size'])
        if state == 'no-model':
            words.setText(str(tr('被挡住的部分先按这一块自己的颜色平涂。再下载动漫版 LaMa（{licence}，约 {size}，只下载一次），'
                                 '接缝处的纹理接得更自然。', licence=lama_inpaint.MANGA['license'], size=size)))
            button.setText(str(tr('下载动漫版 LaMa（{size}）', size=size)))
            button.setEnabled(free)
        elif state == 'no-runtime':
            words.setText(str(tr('动漫版 LaMa 用画面文字识别组件（RapidOCR）来运行：先在工作台「画面文字」里下载它，'
                                 '再回来下载动漫版 LaMa（约 {size}）。', size=size)))
        button.setVisible(state == 'no-model')
        from ..puppet import see_through
        state, (row, words, button) = see_through.status(), self.offers['see']
        row.setVisible(state in ('no-model', 'ready') and self.layer_id is None)
        if state == 'no-model':
            size = size_text(see_through.download_size())
            if see_through.runtime_python():
                words.setText(str(tr('See-through（SIGGRAPH 2026）一次拆出最多 23 层，连被挡住的部分都画好。要下载它的代码和模型约 '
                                     '{size}（模型 {licence}，只下载一次），每张图在显卡上要几分钟。', size=size,
                                     licence=see_through.MODEL_LICENSE)))
            else:
                words.setText(str(tr('See-through（SIGGRAPH 2026）一次拆出最多 23 层，连被挡住的部分都画好。要下载它的运行环境'
                                     '（Python 和显卡版 torch）、代码和模型共约 {size}（模型 {licence}，只下载一次），'
                                     '每张图在显卡上要几分钟。', size=size, licence=see_through.MODEL_LICENSE)))
            button.setText(str(tr('下载 See-through（{size}）', size=size)))
        elif state == 'ready':
            words.setText(str(tr('See-through 一次拆出全部图层，连被挡住的部分都画好，在显卡上要几分钟；拆好后照常放进时间轴，'
                                 '改左边的点和框就改回点选拆层。')))
            button.setText(str(tr('用 See-through 拆')))
        button.setEnabled(free and self.rgba is not None and not (self.trying or {}).get('see'))

    # ---------------------------------------------------------------- the pieces, each change one step back
    def _remember(self):
        self.undone.append(([dict(piece) for piece in self.pieces], self.picked))
        del self.undone[:-60]
        self.redone.clear()
        self.touched = True

    def _restored(self, state):
        pieces, picked = state
        self.pieces = [dict(piece) for piece in pieces]
        for piece in self.pieces:
            if piece.get('mask') is None and (piece['points'] or piece['box']):
                self._ask(piece)
        self.choose(picked if picked is not None else -1)
        self._dirty()

    def undo(self):
        if self.undone and self.busy is None:
            self.redone.append(([dict(piece) for piece in self.pieces], self.picked))
            self._restored(self.undone.pop())

    def redo(self):
        if self.redone and self.busy is None:
            self.undone.append(([dict(piece) for piece in self.pieces], self.picked))
            self._restored(self.redone.pop())

    def _command(self, key):
        if key == 'undo':
            self.undo()
        elif key == 'redo':
            self.redo()
        elif key == 'add':
            self._add_menu()

    def _add_menu(self):
        from PySide6.QtCore import QPoint
        from ..design.studio_theme import create_studio_menu
        if self.busy is not None or self.rgba is None:
            return
        menu = create_studio_menu(self.canvas)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        there = {piece['tag'] for piece in self.pieces}
        for name, tag in kinds():
            if tag not in there or tag == 'accessory':
                user_text(menu.addAction(name, lambda name=name, tag=tag: self.add_piece(name, tag)))
        menu.addSeparator()
        menu.addAction(tr('别的东西'), lambda: self.add_piece(str(tr('图层 {n}', n=len(self.pieces)+1)), ''))
        pill = self.canvas.tools
        menu.popup(pill.mapToGlobal(QPoint(pill.width()-60, pill.height()+2)))

    def add_piece(self, name, tag):
        if self.busy is None:
            self._remember()
            self.pieces.append(dict(name=name, tag=tag, points=[], box=None, colour=next(self._colours)))
            self.choose(len(self.pieces)-1)
            self.canvas.set_tool('point')
            self._say(tr('到图上点一下「{name}」', name=name))

    def _removed(self):
        if self.can_point():
            self._remember()
            self.pieces.pop(self.picked)
            self.layer = None
            self.choose(min(self.picked, len(self.pieces)-1))
            self._dirty()

    def merge_back(self):
        """The chosen layer and the one behind it become one: the one behind takes the chosen one's place."""
        import numpy as np
        layers = (self.found or {}).get('layers') or []
        if self.busy is not None or self.stale or self.layer is None or not 0 < self.layer < len(layers):
            return
        front, back = layers[self.layer]['piece'], layers[self.layer-1]['piece']
        self._remember()
        if front is not None and back is not None:
            union = (self.pieces[back]['mask'] > 127) | (self.pieces[front]['mask'] > 127)
            self._hand_mask(self.pieces[back], union.astype(np.uint8)*255)
            self.pieces.pop(front)
            keep = back if back < front else back-1
        elif front is not None:                     # behind it is what nobody asked for: the chosen one goes back to that
            self.pieces.pop(front)
            keep = None
        else:                                       # it is what nobody asked for: the piece behind takes all of it
            taken = np.zeros(self.rgba.shape[:2], bool)
            for piece in self.pieces:
                if piece.get('mask') is not None:
                    taken |= piece['mask'] > 127
            rest = (self.rgba[..., 3] > 8) & ~taken
            self._hand_mask(self.pieces[back], ((self.pieces[back]['mask'] > 127) | rest).astype(np.uint8)*255)
            keep = back
        self.layer = None
        self.choose(-1 if keep is None else keep)
        self._dirty()

    def _hand_mask(self, piece, mask):
        """A mask made by hand: what SAM said about the piece's points no longer counts."""
        from .puppet_split_canvas import looks
        piece.pop('auto', None)
        piece.pop('failed', None)
        piece.update(mask=mask, points=[], box=None, number=next(self._numbers), **looks(mask, piece['colour']))

    def _kind_chosen(self, index):
        piece = self.chosen()
        if piece is not None and self.busy is None:
            self._remember()
            old = piece['tag']
            names = {tag: name for name, tag in kinds()}
            piece['tag'] = self.kind.itemData(index)
            if piece['tag'] and piece['name'] in (names.get(old), '') or piece['name'].startswith(str(tr('图层 {n}', n=''))):
                piece['name'] = names.get(piece['tag'], piece['name'])
            self._dirty()

    def _renamed(self):
        name = self.rename.text().strip()
        layers = (self.found or {}).get('layers') or []
        layer = layers[self.layer] if self.layer is not None and self.layer < len(layers) else None
        piece = self.chosen() if layer is None or layer['piece'] is not None else None
        old = layer['name'] if layer is not None else piece['name'] if piece is not None else None
        if not name or old is None or name == old:
            self._detail()
            return
        if piece is not None:
            self._remember()
            piece['name'] = name
        if layer is not None:                       # the layers made stay what they are, only named anew
            layer['name'] = name
            self.found['cut'][self.layer].name = name
            self.grid.update()
        self._refresh()

    def lasso(self, points):
        """What the drawn ring takes is added to the chosen piece."""
        import cv2
        import numpy as np
        if len(points) < 3 or not self.can_point():
            return
        piece = self.chosen()
        mask = np.zeros(self.rgba.shape[:2], np.uint8)
        cv2.fillPoly(mask, [np.rint(points).astype(np.int32)], 255)
        if piece.get('mask') is not None:
            mask = np.maximum(mask, piece['mask'])
        self._remember()
        self._hand_mask(piece, mask)
        self._dirty()

    def _erased(self, stroke, radius):
        import cv2
        import numpy as np
        piece = self.chosen()
        if not self.can_point() or piece.get('mask') is None or not stroke:
            return
        mask = piece['mask'].copy()
        line = np.rint(stroke).astype(np.int32)
        cv2.polylines(mask, [line], False, 0, thickness=max(1, round(2*radius)), lineType=cv2.LINE_8)
        for x, y in line[[0, -1]]:
            cv2.circle(mask, (int(x), int(y)), max(1, round(radius)), 0, -1)
        self._remember()
        self._hand_mask(piece, mask)
        self._dirty()

    def _pinned(self, index, x, y):
        """A label's dot was dropped somewhere: the piece is looked for there."""
        self.choose(index)
        piece = self.chosen()
        if piece is not None and self.can_point():
            self._remember()
            piece.update(points=[[round(x, 1), round(y, 1), 1]], box=None)
            self._changed(piece)

    def _pointed(self, x, y, inside):
        piece = self.chosen()
        if not inside and not piece['points'] and not piece['box']:
            self._say(tr('先用左键点一下「{name}」在哪里', name=piece['name']))
            return
        self._remember()
        piece['points'] = [*piece['points'], [round(x, 1), round(y, 1), int(inside)]]
        self._changed(piece)

    def _framed(self, box):
        piece = self.chosen()
        if piece is not None and self.busy is None:
            self._remember()
            piece.update(points=[], box=box)
            self._changed(piece)

    def _changed(self, piece):
        piece.pop('auto', None)
        self._ask(piece)
        self._dirty()

    def _ask(self, piece):
        """Have the piece's mask found; a later question about the same piece makes this one void."""
        from ..puppet import ai_layers
        from .puppet_split_canvas import looks
        piece.pop('failed', None)
        piece.update(mask=None, overlay=None, path=None, anchor=None, number=next(self._numbers))
        if ai_layers.model_state() != 'ready':
            self._offers()
            return
        number, rgba, closed, asked, colour = piece['number'], self.rgba, self.worker.closed, ai_layers.piece(piece), piece['colour']

        def stopped():
            return closed.is_set() or piece['number'] != number

        def work():
            if stopped():
                raise InterruptedError
            mask = ai_layers.piece_mask(rgba, asked, stopped=stopped)
            if stopped():
                raise InterruptedError
            return dict(mask=mask, **looks(mask, colour))
        self._say(tr('正在找「{name}」…第一次要先启动 SAM 2.1，约半分钟', name=piece['name'])
                  if not any(other.get('overlay') is not None for other in self.pieces) else
                  tr('正在找「{name}」', name=piece['name']))
        self.worker.ask(('mask', (piece, number)), work)

    # ---------------------------------------------------------------- split again by itself
    def _dirty(self):
        """The pieces changed: the layers shown are old until they are split again, a moment after the last change."""
        self.stale = True
        if self.trying is not None:
            self.trying['stop'].set()
            self.trying = None
        self.grid.set_stale(self.found is not None)
        self.bones.set_stale(self.found is not None)
        if self.busy is None:
            self.again.start()
            if self.found is not None:
                self._say(tr('左边改过了，停手一会儿就重新拆'))
        self._refresh()

    def _waiting(self) -> bool:
        """Whether a piece's mask is still being found."""
        return any(piece.get('mask') is None and not piece.get('failed') and (piece['points'] or piece['box'] or piece.get('auto'))
                   for piece in self.pieces)

    def _try(self):
        from ..puppet import ai_layers
        from .puppet_split_layers import trial
        if self.busy is not None or self.rgba is None or not self.stale or self.trying is not None or self._waiting():
            return
        order = ai_layers.in_order([piece for piece in self.pieces if piece.get('mask') is not None])
        if not order:
            self.found, self.layer = None, None
            self.grid.set_layers([])
            self.bones.set_trial(None)
            self._refresh()
            return
        stop, closed = threading.Event(), self.worker.closed
        state = self.trying = dict(stop=stop, number=next(self._tries), told=(0., str(tr('正在拆开图层'))), order=order)
        rgba, name, rig, masks = self.rgba, self.name, self.layer_id is None, [piece['mask'] for piece in order]

        def progress(share, words):
            state['told'] = share, str(words)
        # The flat paint first (a second or two); LaMa's seams after it, in the background (``_tried``).
        self.worker.ask(('trial', state), lambda: trial(rgba, order, masks, name, rig=rig, progress=progress,
                                                         stopped=lambda: stop.is_set() or closed.is_set(), seams=False))

    def _tried(self, state, answer):
        self.trying = None
        if isinstance(answer, Exception):
            self.stale = True
            self._say(_sentence(answer), wrong=True)
            self._refresh()
            return
        places = {id(piece): index for index, piece in enumerate(self.pieces)}
        if any(id(piece) not in places for piece in state['order']):
            return
        for layer in answer['layers']:
            layer['piece'] = None if layer['piece'] is None else places[id(state['order'][layer['piece']])]
        self.found, self.stale, self.found_order = answer, False, state['order']
        self.grid.set_layers(answer['layers'])
        self.grid.set_stale(False)
        self.bones.set_trial(answer)
        self.bones.set_stale(False)
        self.choose(self.picked if self.picked is not None else -1)
        painter = _painter_words(answer['filled_by'])
        if state.get('see'):
            if self.layer is None and answer['layers']:
                # its layers are not the pieces clicked on the left, so the piece chosen there has none and the panel
                # said it was not split yet: show See-through's layer of that name, else its first
                name = self.pieces[self.picked]['name'] if self.picked is not None else None
                self._card(next((index for index, layer in enumerate(answer['layers']) if layer['name'] == name), 0))
            self._say(tr('See-through 拆好 {n} 层，用了 {s} 秒；被挡住的部分是它画的', n=len(answer['layers']),
                         s=f"{answer['seconds']:.0f}"))
            self._offers()
            return
        if state.get('seams'):
            self._say(tr('接缝也接好了，用了 {s} 秒；被挡住的部分用{painter}补上', s=f"{answer['seconds']:.1f}",
                         painter=painter))
            return
        self._say(tr('拆好 {n} 层，用了 {s} 秒；被挡住的部分用{painter}补上', n=len(answer['layers']),
                     s=f"{answer['seconds']:.1f}", painter=painter))
        self._seams(state)

    def _seams(self, state):
        """With LaMa installed, the same layers again with their seams remade, shown when they come; what is shown is what
        goes in, so 放进时间轴 before then puts in the flat paint."""
        from ..recognition import lama_inpaint
        from .puppet_split_layers import trial
        model = lama_inpaint.puppet_model()
        if model is None or self.rgba is None or not state['order']:
            return
        stop, closed = threading.Event(), self.worker.closed
        words = str(tr('{model} 正在把接缝接得更自然，可以先看', model=tr('动漫版 LaMa') if model == 'manga' else 'LaMa'))
        again = self.trying = dict(stop=stop, number=state['number'], told=(None, words), order=state['order'], seams=True)
        rgba, name, rig, masks = self.rgba, self.name, self.layer_id is None, [piece['mask'] for piece in state['order']]

        def progress(share, _words):
            again['told'] = share, words
        self.worker.ask(('trial', again), lambda: trial(rgba, state['order'], masks, name, rig=rig, progress=progress,
                                                         stopped=lambda: stop.is_set() or closed.is_set()))

    # ---------------------------------------------------------------- the thread's answers
    def _look(self):
        if self.page.project is not self.project or getattr(self.page, '_close_requested', False):
            self.close()
            return
        while True:
            try:
                key, answer = self.worker.answers.get_nowait()
            except queue.Empty:
                break
            what, about = key
            if isinstance(answer, InterruptedError):
                pass
            elif what == 'open':
                self._opened(answer)
            elif what == 'mask':
                if any(piece is about[0] for piece in self.pieces) and about[0]['number'] == about[1]:
                    self._masked(about[0], answer)
            elif what == 'trial':
                if about is self.trying:
                    self._tried(about, answer)
            elif about is self.busy:                # else it was cancelled
                self._pose_there(answer) if what == 'pose' else self._lama_there(answer) if what == 'lama' else \
                    self._see_there(answer) if what == 'see' else self._made(answer)
        told = self.busy or self.trying
        self.bar.setVisible(told is not None)
        if told is not None:
            share, words = told['told']
            if words != self.words.text():
                self._say(words)
            self.bar.setRange(0, 0 if share is None else 100)
            if share is not None:
                self.bar.setValue(round(100*share))
        if self.result is not None and not self._held():
            result, self.result = self.result, None
            self._put(*result)

    def _opened(self, answer):
        if isinstance(answer, Exception):
            self._say(_sentence(answer), wrong=True)
            return
        self.rgba, self.joints, proposals, note, self.original = answer
        if self.rgba is None:
            self._start(True)
            return
        self.canvas.show_picture(self.rgba)
        if self.auto_rig:
            self.auto_rig = False
            self._start(True)
            return
        if self.layer_id:
            self.add_piece(str(tr('图层 {n}', n=1)), '')
            self.undone.clear()
            return
        if not self.touched:
            self.pieces = [dict(dict(points=[], box=None), **piece, colour=next(self._colours)) for piece in proposals]
        self.choose(0 if self.pieces else -1)
        self._say(note or (tr('先看看拆得对不对，点图可以改') if self.pieces else tr('点「加一块」，再到图上点它在哪里')))
        from ..puppet import ai_layers
        if ai_layers.model_state() == 'ready':
            for piece in self.pieces:
                self._ask(piece)

    def _masked(self, piece, answer):
        if isinstance(answer, Exception):
            piece.update(overlay=None, path=None, anchor=None, failed=True)
            self._say(_sentence(answer), wrong=True)
        else:
            piece.update(answer)
            if self.stale and not self._waiting():
                if self.found is None:
                    self._try()                     # the first split comes as soon as everything is found
                else:
                    self.again.start()
        self._refresh()

    # ---------------------------------------------------------------- downloads, only after a click
    def _download_sam(self):
        from shiboken6 import isValid
        from . import sam2_setup

        def done():
            if isValid(self):
                self._refresh()
                from ..puppet import ai_layers
                if ai_layers.model_state() == 'ready' and self.rgba is not None and self.busy is None:
                    for piece in self.pieces:
                        if piece['points'] or piece['box']:
                            self._ask(piece)
        sam2_setup.download(self.page, done)
        self._offers()

    def _download_pose(self):
        def work(progress, stopped):
            from ..puppet import ai_pose
            ai_pose.install(progress, stopped)
        self._busy('pose', work, tr('正在下载 DWPose'))

    def _download_lama(self):
        def work(progress, stopped):
            from ..local_models.storage_leftovers import size_text
            from ..recognition import lama_inpaint
            lama_inpaint.download(lambda done, total, host: progress(
                done/max(1, total), tr('正在下载动漫版 LaMa：{done} / {total}（{host}）', done=size_text(done),
                                       total=size_text(total), host=host)), stopped, kind='manga')
        self._busy('lama', work, tr('正在下载动漫版 LaMa'))

    def _see(self):
        """See-through: its download, or once it is there the whole character split by it (minutes on the card), shown
        like a split of the window's own; changing the pieces on the left splits them again the usual way."""
        from ..puppet import see_through
        from .puppet_split_layers import trial
        state = see_through.status()
        if self.busy is not None or self.rgba is None:
            return
        if state == 'no-model':
            self._busy('see', lambda progress, stopped: see_through.install(progress, stopped), tr('正在下载 See-through'))
            return
        if state != 'ready':
            return
        if self.trying is not None:
            self.trying['stop'].set()
        self.again.stop()
        stop, closed = threading.Event(), self.worker.closed
        told = self.trying = dict(stop=stop, number=next(self._tries), told=(0., str(tr('See-through 正在载入模型'))),
                                  order=[], see=True)
        rgba, name = self.rgba, self.name

        def progress(share, words):
            told['told'] = share, str(words)
        self.worker.ask(('trial', told), lambda: trial(
            rgba, [], [], name, progress=progress, stopped=lambda: stop.is_set() or closed.is_set(),
            made=lambda progress, stopped: see_through.split(rgba, progress, stopped)))
        self._refresh()

    def _see_there(self, answer):
        self._free()
        if isinstance(answer, Exception):
            self._say(_sentence(answer), wrong=True)
            return
        self._say(tr('See-through 已准备好：点「用 See-through 拆」'))
        self._offers()

    def _lama_there(self, answer):
        self._free()
        if isinstance(answer, Exception):
            self._say(_sentence(answer), wrong=True)
            return
        self._say(tr('动漫版 LaMa 已准备好'))
        self._offers()
        if self.found is not None and not self.stale and self.trying is None:
            self._seams(dict(number=next(self._tries), order=self.found_order))

    def _pose_there(self, answer):
        self._free()
        if isinstance(answer, Exception):
            self._say(_sentence(answer), wrong=True)
            return
        self._say(tr('DWPose 已准备好，正在重新找关节…'))
        rgba, touched, closed = self.rgba, self.touched, self.worker.closed.is_set

        def work():
            from ..puppet import ai_layers
            joints, note = found_joints(rgba, closed)
            return rgba, joints, ai_layers.proposals(rgba, joints) if not touched else [], note, self.original
        self.worker.ask(('open', None), work)

    # ---------------------------------------------------------------- the making
    def _busy(self, key, work, words):
        stop = threading.Event()
        if self.trying is not None:
            self.trying['stop'].set()
            self.trying = None
        self.again.stop()
        state = self.busy = dict(stop=stop, told=(None, str(words)), key=key)
        if key == 'made':
            setattr(self.page, puppet_entry.RUNNING, self.clip_id)
        closed = self.worker.closed

        def progress(share, words):
            state['told'] = share, str(words)
        self.worker.ask((key, state), lambda: work(progress, lambda: stop.is_set() or closed.is_set()))
        self.bar.show()
        self._refresh()

    def _free(self):
        if self.busy['key'] == 'made':
            setattr(self.page, puppet_entry.RUNNING, False)
        self.busy = None
        self.bar.hide()
        if self.stale:
            self.again.start()
        self._refresh()

    def _start(self, whole, *, automatic=False):
        from ..puppet import ai_layers
        if self.busy is not None or self.rgba is None and not (whole and self.document and not one_picture(self.document)):
            return
        if getattr(self.page, puppet_entry.RUNNING, False):
            self._say(tr('上一个木偶还没做好'), wrong=True)
            return
        layer_id = self.layer_id
        ready = None if whole or automatic or self.stale or self.found is None else self.found['cut']
        if not whole and ready is None and not (layer_id and automatic) and (automatic or any(item.get('mask') is None for item in self.pieces)) and ai_layers.model_state() != 'ready':
            self._say(ai_layers.ModelMissing(ai_layers.model_state()), wrong=True)
            return
        rgba, name, joints, document = self.rgba, self.name, self.joints, self.document
        puppet_id = document and document['id']
        order, kept = ai_layers.in_order(self.pieces), self.rgba if self.original is None else self.original

        def work(progress, stopped):
            from ..puppet import layers
            from . import puppet_import
            if whole:
                return rigged_whole(kept, name, joints, document=document, stopped=stopped), True
            pieces = [ai_layers.piece(piece) for piece in order]
            if layer_id is not None:
                from ..puppet import layer_split
                part = next(part for part in document['parts'] if part['id'] == layer_id)
                cut = ready if ready is not None else layer_split.islands(rgba, part['name']) if automatic else ai_layers.decompose(
                    rgba, pieces, masks=[piece.get('mask') for piece in order], progress=progress, stopped=stopped)
                made = layer_split.divided(document, layer_id, rgba, cut, stopped=stopped)
                return puppet_import.filed(made, stopped), True
            if ready is not None:                   # what the window shows is what goes in
                puppet_import._check_engine()
                progress(.5, tr('正在绑定骨骼'))
                made = layers.document_from(ready, name, (rgba.shape[1], rgba.shape[0]), puppet_id=puppet_id, source='ai',
                                            notes=ready.notes)
                return puppet_import.filed(made, stopped, rig=True), False
            # Those asked about before are found by now: one thread does it all in turn.
            return split(rgba, pieces, name, masks=[piece.get('mask') for piece in order], puppet_id=puppet_id,
                         progress=progress, stopped=stopped), False
        self._busy('made', work, tr('正在绑定骨骼') if whole or ready is not None else tr('正在分开图层'))

    def _made(self, answer):
        if isinstance(answer, Exception):
            self._free()
            self._say(_sentence(answer), wrong=True)
        else:
            self.result = answer

    def _held(self):
        """Whether the user is in the middle of a change: it reaches the clip when it is let go."""
        page = self.page
        return (QApplication.mouseButtons() != Qt.MouseButton.NoButton
                or self.clip_id in page._video_transform_preview_overrides or self.clip_id in page._video_effects_preview_overrides)

    def _put(self, made, whole):
        from ..timeline import picture_padding
        from .puppet_make import _seen
        self._free()
        page = self.page
        track, clip, asset = puppet_entry.located(self.project, self.clip_id) or (None, None, None)
        if clip is None or puppet_entry.refusal(self.project, track, asset) or _seen(asset, clip) != self.before:
            self._say(tr('片段在这期间改动过，请关掉这个窗口再做一次'), wrong=True)
            return
        try:
            if self.video:
                from dataclasses import replace
                from . import puppet_import
                # File and rig together in a single undo step. Place at the frame captured on opening.
                puppet_import._put(page, replace(made, document=made.rigged or made.document, rigged=None),
                                   self.name, at_ms=self.at_ms)
            else:
                command = command_for(self.project, track, clip, made, whole,
                                      split_layer=(self.document, self.layer_id) if self.layer_id else None)
                if self.layer_id:
                    command.setText(tr('拆分图层'))
        except picture_padding.CannotPad:
            self._say(tr('图片已经放大到接近上限，请先把它缩小一些'), wrong=True)
            return
        except Exception:
            _log.exception('a decomposed picture could not be put in the project')
            self._say(tr('出了意外的问题，详细情况已写进程序日志'), wrong=True)
            return
        if not self.video:
            page.undo_stack.push(command)
            placed = puppet_entry.located(self.project, clip.id)
            if placed and placed[0].id != track.id:
                page.timeline.refresh_media_graph()
                page._video_clip_selected(placed[0].id, clip.id)
        page._show_studio_hint(tr('已绑好骨骼') if whole and not self.layer_id else tr('已拆成图层'))
        notes = list(made.notes)
        self.close()
        if notes:
            puppet_entry.notice(page, tr('已拆成图层'), '\n'.join(notes))

    def _cancelled(self):
        if self.busy is None:
            self.close()
            return
        self.busy['stop'].set()
        self.result = None
        self._free()
        self._say(tr('已取消'))

    def done(self, result):
        """Closed, whichever way: the thread stops at its next look and nothing more comes of it."""
        if self.worker.closed.is_set():
            return
        if self.busy is not None:
            self.busy['stop'].set()
            self._free()
        if self.trying is not None:
            self.trying['stop'].set()
        self.again.stop()
        self.worker.close()
        self.timer.stop()
        if getattr(self.page, OPEN, None) is self:
            setattr(self.page, OPEN, None)
        super().done(result)
        self.deleteLater()


def _segments(control):
    """The chosen segment in the accent: the window's own button style would cover what the theme says (a widget's own
    style sheet comes first)."""
    from .shape_card_widgets import look
    c = look()
    control.setStyleSheet(
        f'QFrame#softSegmented QPushButton {{ background: transparent; border: 0; border-radius: 8px; min-height: 28px;'
        f' max-height: 28px; padding: 0 10px; font-weight: 600; color: {c.tx2}; }}'
        f' QFrame#softSegmented QPushButton:hover {{ color: {c.tx}; }}'
        f' QFrame#softSegmented QPushButton:checked {{ background: {c.g}; color: {c.on_g}; }}')


def _painter_words(filled_by):
    """What painted the hidden parts, in the words of the status line."""
    if filled_by == 'manga':
        return tr('颜色平涂加动漫版 LaMa 接缝')
    if filled_by == 'lama':
        return tr('颜色平涂加 LaMa 接缝')
    if filled_by == 'see-through':
        return 'See-through'
    return tr('颜色平涂')


def _lama() -> bool:
    from ..recognition import lama_inpaint
    return lama_inpaint.status() == 'ready'


def _sentence(exc) -> str:
    """What went wrong, for the user; what nobody foresaw goes to the log."""
    from ..puppet.ai_layers import CannotDecompose
    from ..puppet.ai_pose import PoseUnavailable
    from ..puppet.layers import CannotImport
    from .puppet_make import PictureUnreadable
    if isinstance(exc, (CannotDecompose, PoseUnavailable, CannotImport)):
        return str(exc)                             # already a translated sentence
    if isinstance(exc, PictureUnreadable):
        return str(tr('这张图片读不出来，文件可能移动过或已损坏'))
    if isinstance(exc, MemoryError):
        return str(tr('内存不够，请先在画图软件里把它缩小一些'))
    if isinstance(exc, OSError):
        _log.warning('a picture could not be decomposed: %s', exc)
        return str(tr('读写文件失败，请检查磁盘空间和文件权限'))
    _log.error('decomposing a picture failed', exc_info=exc)
    return str(tr('出了意外的问题，详细情况已写进程序日志'))
