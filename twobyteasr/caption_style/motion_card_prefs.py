"""Favourite and customised cards on the 动效 pages: 字幕动效, 画面效果 and 过渡 (2026-12-09).

User (2026-12-09): a star on each card (lit when it is a favourite, shown on hover otherwise), a
「★ 收藏」 switch in the filter bar that works with the search, and a right-click 「自定义卡片…」 /
「恢复默认」: a name of one's own (the effect's id never changes; the search finds both names), the
picture the card plays on (the video's current picture, a picture file or a plain colour, for one
card or all of them) and, on a caption-motion card, the words it shows (default 「字幕动效」).

Both are the user's, not the project's: ``motion_favorites.json`` and ``motion_card_prefs.json`` in
the settings folder (``storage.settings.stable_settings_root``), so they hold in every project and
after a restart. A card is named by ``card_key``: ``caption/entry/jelly_in``, ``effect/vhs``,
``transition/spin_3d``.
"""
from __future__ import annotations

from pathlib import Path
import threading

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap

FAVOURITES_FILE = 'motion_favorites.json'
PREFS_FILE = 'motion_card_prefs.json'
DEFAULT_SAMPLE = '字幕动效'
EVERY_CARD = '*'
BACKGROUNDS = (('跟随视频画面', 'video'), ('本地图片', 'image'), ('纯色', 'color'))
IMAGE_FILTER = '图片 (*.png *.jpg *.jpeg *.webp *.bmp)'


def card_key(kind: str, *parts) -> str:
    """``card_key('caption', 'entry', 'jelly_in')``; ``card_key('effect', 'vhs')``."""
    return '/'.join([str(kind), *(str(part) for part in parts)])


def _clean_background(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    mode = value.get('mode')
    if mode == 'image' and isinstance(value.get('image'), str) and value['image']:
        return dict(mode='image', image=value['image'])
    if mode == 'color' and QColor.isValidColorName(str(value.get('color') or '')):
        return dict(mode='color', color=QColor(str(value['color'])).name())
    if mode == 'video':
        return dict(mode='video')
    return None


def _clean_entry(value) -> dict:
    if not isinstance(value, dict):
        return {}
    entry = {}
    alias = str(value.get('alias') or '').strip()[:40]
    if alias:
        entry['alias'] = alias
    text = str(value.get('sample_text') or '').strip()[:24]
    if text:
        entry['sample_text'] = text
    background = _clean_background(value.get('background'))
    if background is not None:
        entry['background'] = background
    return entry


def _rows_or_object(raw: bytes):
    """The favourites were once a bare list."""
    import json
    value = json.loads(raw.decode('utf-8-sig'))
    if not isinstance(value, (dict, list)):
        raise ValueError('not a list or an object')
    return value


class CardPrefs(QObject):
    """The favourites and the per-card choices, read once and written on every change."""

    changed = Signal(str)       # the card's key, or EVERY_CARD when a choice for all cards changed

    def __init__(self, folder=None):
        super().__init__()
        self._folder = Path(folder) if folder is not None else None
        self._lock = threading.Lock()
        self.favourites: set[str] = set()
        self.cards: dict[str, dict] = {}
        self._pictures: dict = {}
        self.load()

    # ---- files
    def folder(self) -> Path:
        if self._folder is None:
            from ..storage.settings import stable_settings_root
            self._folder = Path(stable_settings_root())
        return self._folder

    def _read(self, name):
        from ..storage import kept_copy
        try:
            return kept_copy.load(self.folder() / name, _rows_or_object)
        except (OSError, ValueError):
            return None

    def load(self):
        favourites = self._read(FAVOURITES_FILE)
        rows = favourites.get('favourites') if isinstance(favourites, dict) else favourites
        self.favourites = {str(key) for key in rows or () if isinstance(key, str) and key}
        cards = self._read(PREFS_FILE)
        cards = cards.get('cards') if isinstance(cards, dict) and isinstance(cards.get('cards'), dict) else {}
        self.cards = {str(key): entry for key, value in cards.items() if (entry := _clean_entry(value))}

    def _write(self, name, value):
        from ..storage import kept_copy
        try:
            kept_copy.write_json(self.folder() / name, value, _rows_or_object, indent=1)
        except OSError:
            pass                     # a read-only folder keeps the choice for this session only

    def _save_favourites(self):
        self._write(FAVOURITES_FILE, dict(version=1, favourites=sorted(self.favourites)))

    def _save_cards(self):
        self._write(PREFS_FILE, dict(version=1, cards=self.cards))

    # ---- favourites
    def is_favourite(self, key) -> bool:
        return key in self.favourites

    def set_favourite(self, key, on=True):
        if bool(on) == (key in self.favourites):
            return
        (self.favourites.add if on else self.favourites.discard)(key)
        self._save_favourites()
        self.changed.emit(key)

    def toggle_favourite(self, key) -> bool:
        self.set_favourite(key, key not in self.favourites)
        return key in self.favourites

    # ---- a card's own choices
    def own(self, key) -> dict:
        return dict(self.cards.get(key) or {})

    def alias(self, key) -> str:
        return (self.cards.get(key) or {}).get('alias', '')

    def shown_name(self, key, name) -> str:
        return self.alias(key) or name

    def sample_text(self, key) -> str:
        return (self.cards.get(key) or {}).get('sample_text') or DEFAULT_SAMPLE

    def background(self, key) -> dict:
        """The card's own background, else the one chosen for every card, else the video's picture."""
        for owner in (key, EVERY_CARD):
            found = (self.cards.get(owner) or {}).get('background')
            if found is not None:
                return found
        return dict(mode='video')

    def customised(self, key) -> bool:
        return bool(self.cards.get(key))

    def customise(self, key, *, alias=None, sample_text=None, background=None, everywhere=False):
        """Store what the dialog chose; ``everywhere`` puts the background on every card."""
        entry = self.own(key)
        if alias is not None:
            entry['alias'] = alias
        if sample_text is not None:
            entry['sample_text'] = sample_text
        if background is not None and not everywhere:
            entry['background'] = background
        changed_all = False
        if everywhere and background is not None:
            entry.pop('background', None)
            common = self.own(EVERY_CARD)
            common['background'] = background
            self._store(EVERY_CARD, common)
            changed_all = True
        self._store(key, entry)
        self._save_cards()
        self.changed.emit(EVERY_CARD if changed_all else key)

    def _store(self, key, entry):
        entry = _clean_entry(entry)
        if entry:
            self.cards[key] = entry
        else:
            self.cards.pop(key, None)

    def reset(self, key):
        """「恢复默认」: the card's own name, words and background go (its star stays)."""
        if self.cards.pop(key, None) is not None:
            self._save_cards()
            self.changed.emit(key)

    def reset_everywhere(self):
        if self.cards.pop(EVERY_CARD, None) is not None:
            self._save_cards()
            self.changed.emit(EVERY_CARD)

    # ---- search
    def matches(self, key, query) -> bool:
        """The user's own name for the card holds ``query`` (the catalog's search finds the rest)."""
        needle = str(query or '').strip().casefold()
        return bool(needle) and needle in self.alias(key).casefold()

    # ---- the picture a card plays on
    def background_token(self, key):
        """Changes whenever the picture does; None means the video's current picture."""
        background = self.background(key)
        if background['mode'] == 'image':
            try:
                stamp = Path(background['image']).stat().st_mtime
            except OSError:
                stamp = None
            return ('image', background['image'], stamp)
        if background['mode'] == 'color':
            return ('color', background['color'])
        return None

    def background_picture(self, key):
        """The card's own picture (a QImage), or None to play on the video's current picture."""
        token = self.background_token(key)
        if token is None:
            return None
        with self._lock:
            if token in self._pictures:
                return self._pictures[token]
        if token[0] == 'color':
            picture = QImage(32, 18, QImage.Format.Format_RGB32)
            picture.fill(QColor(token[1]))
        else:
            picture = QImage(token[1])
            if picture.isNull():
                return None                   # a missing file: the video's picture again
            if max(picture.width(), picture.height()) > 640:
                picture = picture.scaled(640, 640, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)
        with self._lock:
            if len(self._pictures) > 16:
                self._pictures.clear()
            self._pictures[token] = picture
        return picture


_PREFS: list[CardPrefs] = []


def prefs() -> CardPrefs:
    """The one ``CardPrefs`` of this process."""
    if not _PREFS:
        _PREFS.append(CardPrefs())
    return _PREFS[0]


def mirrored(picture: QImage) -> QImage:
    """The other side of a transition when a card plays on one picture of its own."""
    result = QImage(picture.size(), QImage.Format.Format_ARGB32_Premultiplied)
    painter = QPainter(result)
    painter.drawImage(0, 0, picture.flipped(Qt.Orientation.Horizontal) if hasattr(picture, 'flipped')
                      else picture.mirrored(True, False))
    painter.fillRect(result.rect(), QColor(0, 0, 0, 70))
    painter.end()
    return result


# ---- the right-click menu and its window

def add_menu_items(menu, key, name, *, caption=False, parent=None, after=None):
    """「收藏」, 「自定义卡片…」 and 「恢复默认」 for ``key`` on ``menu`` (a QMenu)."""
    from ..i18n import tr
    store = prefs()
    star = menu.addAction(tr('取消收藏') if store.is_favourite(key) else tr('★ 收藏'))
    star.triggered.connect(lambda: store.toggle_favourite(key))
    menu.addSeparator()
    custom = menu.addAction(tr('自定义卡片…'))
    custom.triggered.connect(lambda: customise_card(parent, key, name, caption=caption, after=after))
    reset = menu.addAction(tr('恢复默认'))
    reset.setEnabled(store.customised(key))
    reset.triggered.connect(lambda: store.reset(key))
    if store.own(EVERY_CARD):
        every = menu.addAction(tr('所有卡片恢复视频画面'))
        every.triggered.connect(store.reset_everywhere)
    return menu


def customise_card(parent, key, name, *, caption=False, after=None):
    """「自定义卡片…」: the window; True when it was saved."""
    from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
                                   QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)
    from ..design.soft_widgets import SegmentedControl
    from ..i18n import bind_text, tr
    from PySide6.QtWidgets import QComboBox
    store = prefs()
    own = store.own(key)
    background = dict(own.get('background') or store.background(key))
    dialog = QDialog(parent)
    dialog.setObjectName('cardCustomise')
    dialog.setWindowTitle(tr('自定义卡片'))
    column = QVBoxLayout(dialog)
    column.setContentsMargins(16, 14, 16, 12)
    column.setSpacing(10)
    title = QLabel()
    title.setObjectName('softCardTitle')
    bind_text(title, '「{name}」的卡片', name=name)
    column.addWidget(title)
    form = QFormLayout()
    form.setSpacing(8)
    alias = QLineEdit(own.get('alias', ''))
    alias.setObjectName('card_alias')
    alias.setPlaceholderText(name)
    alias.setMaxLength(40)
    form.addRow(tr('显示名称'), alias)
    sample = None
    if caption:
        sample = QLineEdit(own.get('sample_text', ''))
        sample.setObjectName('card_sample_text')
        sample.setPlaceholderText(tr(DEFAULT_SAMPLE))
        sample.setMaxLength(24)
        form.addRow(tr('示例文字'), sample)
    column.addLayout(form)
    mode = QComboBox()
    mode.setObjectName('card_background_mode')
    for label, value in BACKGROUNDS:
        mode.addItem(tr(label), value)
    mode.setCurrentIndex(max(0, mode.findData(background.get('mode', 'video'))))
    column.addWidget(QLabel(tr('预览背景')))
    column.addWidget(SegmentedControl(mode))
    chosen = dict(image=background.get('image', ''), color=background.get('color', '#2b2f3a'))
    row = QWidget()
    line = QHBoxLayout(row)
    line.setContentsMargins(0, 0, 0, 0)
    what = QLabel()
    what.setObjectName('softMeta')
    line.addWidget(what, 1)
    pick = QPushButton()
    pick.setObjectName('studioButton')
    line.addWidget(pick)
    column.addWidget(row)
    everywhere = QCheckBox(tr('所有卡片都用这个背景'))
    everywhere.setObjectName('card_background_everywhere')
    everywhere.setChecked(EVERY_CARD in store.cards and 'background' not in own)
    column.addWidget(everywhere)

    def show_choice():
        value = mode.currentData()
        row.setVisible(value != 'video')
        if value == 'image':
            bind_text(pick, '选择图片…')
            bind_text(what, '{name}' if chosen['image'] else '还没有选图片', name=Path(chosen['image']).name)
        elif value == 'color':
            bind_text(pick, '选择颜色…')
            what.setText(chosen['color'])
        swatch = QPixmap(14, 14)
        swatch.fill(Qt.GlobalColor.transparent)
        if value == 'color':
            painter = QPainter(swatch)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QColor(255, 255, 255, 120))
            painter.setBrush(QColor(chosen['color']))
            painter.drawRoundedRect(0.5, 0.5, 13, 13, 3, 3)
            painter.end()
        pick.setIcon(QIcon(swatch) if value == 'color' else QIcon())

    def choose():
        if mode.currentData() == 'image':
            start = str(Path(chosen['image']).parent) if chosen['image'] else ''
            path = QFileDialog.getOpenFileName(dialog, tr('选择背景图片'), start, tr(IMAGE_FILTER))[0]
            if path and not QImage(path).isNull():
                chosen['image'] = str(Path(path))
        else:
            from .studio_fill_editors import pick_colour
            colour = pick_colour(dialog, QColor(chosen['color']), tr('卡片背景'), tr('预览背景'))
            if colour is not None:
                chosen['color'] = colour.name()
        show_choice()

    pick.clicked.connect(choose)
    mode.currentIndexChanged.connect(lambda _index: show_choice())
    show_choice()
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Save).setText(tr('保存'))
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('取消'))
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    column.addWidget(buttons)
    try:
        from ..design.studio_theme import build_studio_qss
        dialog.setStyleSheet(build_studio_qss())
    except Exception:  # noqa: BLE001 - an unstyled window still works
        pass
    dialog.resize(380, dialog.sizeHint().height())
    if after is not None:
        after(dialog)                     # tests and the real-window check drive it from here
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return False
    value = mode.currentData()
    picked = dict(mode='video')
    if value == 'image' and chosen['image']:
        picked = dict(mode='image', image=chosen['image'])
    elif value == 'color':
        picked = dict(mode='color', color=chosen['color'])
    inherited = (store.cards.get(EVERY_CARD) or {}).get('background') or dict(mode='video')
    if not everywhere.isChecked() and 'background' not in own and picked == inherited:
        picked = None                     # still following every card's background
    store.customise(key, alias=alias.text().strip(), sample_text=sample.text().strip() if sample is not None else None,
                    background=picked, everywhere=everywhere.isChecked())
    return True
