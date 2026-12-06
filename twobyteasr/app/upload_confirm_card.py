"""In-window card that asks before a run sends audio to a cloud service.

2026-12-04 (user: the Windows message box with six lines of text was alarming; draft A of three,
「行程小票」): 兔白 lists the run as three stops (transcribe, word times, text AI), each tagged with
what leaves the computer, then the price and what happens when it fails. The facts come from
``recognition_choices.run_disclosure``; the full sentence form stays in the run log.
"""
from __future__ import annotations

import re

from PySide6.QtCore import QEventLoop, Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)

from ..i18n import tr

_RATE = re.compile(r'([$¥￥])\s*(\d+(?:\.\d+)?)\s*/\s*小时|(\d+(?:\.\d+)?)\s*元\s*/\s*小时')


def hourly_rate(cost_lines):
    """(currency sign, amount per hour of audio) read from the first cost sentence, or None."""
    for line in cost_lines or ():
        if line.startswith('文字复核'):
            continue
        match = _RATE.search(line)
        if match:
            if match.group(1):
                return ('$' if match.group(1) == '$' else '¥'), float(match.group(2))
            return '¥', float(match.group(3))
    return None


def _split(text):
    """「标题（说明）」 → (标题, 说明)."""
    text = str(text or '').strip()
    if text.endswith('）') and '（' in text:
        head, _, tail = text.rpartition('（')
        if head.strip():
            return head.strip(), tail[:-1].strip()
    return text, ''


def stops(info):
    """The run as rows: dict(role, step, title, detail, tag, kind, tip); kind is up / text / local / cloud."""
    uploads = list(info.get('uploads') or ())
    audio = [line for line in uploads if line.startswith('音频')]
    text = [line for line in uploads if line.startswith('字幕文字')]
    engine = str(info.get('engine') or '')
    service, _, model = engine.partition(' · ')
    rows = []
    if audio:
        target = audio[0].partition('→')[2].strip() or service
        detail = [tr('经 {service}', service=target), *audio[1:]]
        rows.append(dict(role='primary', step=tr('① 听写'), title=model or service, detail='\n'.join(detail),
                         tag=tr('上传音频'), kind='up'))
    else:
        rows.append(dict(role='primary', step=tr('① 听写'), title=engine, detail=tr('在这台电脑上识别'),
                         tag=tr('留在本机'), kind='local'))
    rows[0]['tip'] = tr('说话人：{speakers}', speakers=info.get('speakers') or tr('取决于模型'))
    title, detail = _split(info.get('timestamps'))
    cloud_times = title.startswith('云端')
    rows.append(dict(role='timeline', step=tr('② 对时间'), title=title, detail=detail,
                     tag=tr('云端返回') if cloud_times else tr('留在本机'),
                     kind='cloud' if cloud_times else 'local', tip=str(info.get('timestamps') or '')))
    if text:
        _, roles = _split(text[0])
        rows.append(dict(role='text', step=tr('③ 校对断句'), title=tr('文字 AI 服务'), detail=roles,
                         tag=tr('只上传文字'), kind='text', tip=text[0]))
    return rows


def cost_summary(info, duration_ms=None):
    """dict(big, unit, note, tip) for the price cell."""
    lines = list(info.get('cost') or ())
    tip = '\n'.join(lines)
    rate = hourly_rate(lines)
    if rate is None:
        first = lines[0] if lines else (tr('按所选服务商的规则计费') if info.get('paid') else tr('不产生云端费用'))
        return dict(big='', unit='', note=first, tip=tip)
    sign, amount = rate
    note = tr('以服务商账单为准')
    if duration_ms and duration_ms > 0:
        total = amount * duration_ms / 3_600_000
        seconds = round(duration_ms / 1000)
        length = (tr('{h} 小时 {m} 分', h=str(seconds // 3600), m=str(seconds % 3600 // 60)) if seconds >= 3600
                  else tr('{m} 分 {s} 秒', m=str(seconds // 60), s=f'{seconds % 60:02d}'))
        about = (tr('约不到 {amount}', amount=f'{sign}0.01') if total < 0.01
                 else tr('约 {amount}', amount=f'{sign}{total:.2f}'))
        note = tr('这段 {length}，{about}', length=length, about=about)
    return dict(big=f'{sign}{amount:.2f}', unit=tr('/ 小时音频'), note=note, tip=tip)


def _rgba(color, alpha):
    c = QColor(color)
    return f'rgba({c.red()},{c.green()},{c.blue()},{alpha})'


class UploadConfirmCard(QWidget):
    """Draft A. ``accepted`` and ``remember`` hold the answer once the host closes it."""

    def __init__(self, info, *, full_text='', duration_ms=None, close=None, models=None, parent=None):
        super().__init__(parent)
        self.setObjectName('uploadConfirmCard')
        self.accepted = False
        self.full_text = full_text
        self._close = close or (lambda: None)
        from .main_ui_helpers import _active_theme_definition
        from . import ui_zoom
        t = _active_theme_definition()
        px = ui_zoom.px
        kinds = dict(up=t.accent_text, text=t.warning, local=t.success, cloud=t.text_secondary)

        root = QVBoxLayout(self)
        root.setContentsMargins(px(22), px(18), px(22), px(18))
        root.setSpacing(px(12))

        head = QHBoxLayout()
        head.setSpacing(px(14))
        face = QLabel()
        face.setObjectName('uploadConfirmFace')
        try:
            from .main_ui_helpers import APP_ROOT
            picture = QPixmap(str(APP_ROOT / 'assets' / 'mascot' / 'bunny' / 'bunny_face.png'))
            if not picture.isNull():
                ratio = self.devicePixelRatioF() or 1.0
                picture = picture.scaledToHeight(round(px(76) * ratio), Qt.TransformationMode.SmoothTransformation)
                picture.setDevicePixelRatio(ratio)
                face.setPixmap(picture)
        except Exception:  # noqa: BLE001 - the card reads the same without her picture
            pass
        head.addWidget(face, 0, Qt.AlignmentFlag.AlignBottom)
        words = QVBoxLayout()
        words.setSpacing(px(3))
        title = QLabel(tr('出发前看一眼这趟行程'))
        title.setObjectName('uploadConfirmTitle')
        audio = any(line.startswith('音频') for line in info.get('uploads') or ())
        note = QLabel(tr('这次有声音要送去云端听写，确认后兔白就出发～') if audio
                      else tr('确认后兔白就出发～'))
        note.setObjectName('uploadConfirmNote')
        note.setWordWrap(True)
        note.setToolTip(full_text)
        words.addStretch(1)
        words.addWidget(title)
        words.addWidget(note)
        words.addStretch(1)
        head.addLayout(words, 1)
        shut = QPushButton('×')
        shut.setObjectName('uploadConfirmClose')
        shut.setFixedSize(px(30), px(30))
        shut.setCursor(Qt.CursorShape.PointingHandCursor)
        shut.setToolTip(tr('取消，不上传'))
        shut.clicked.connect(self._close)
        head.addWidget(shut, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(head)

        trip = QFrame()
        trip.setObjectName('uploadConfirmStops')
        trip_layout = QVBoxLayout(trip)
        trip_layout.setContentsMargins(0, px(4), 0, px(4))
        trip_layout.setSpacing(0)
        self.stop_rows = []
        for index, row in enumerate(stops(info)):
            line = QFrame()
            line.setObjectName('uploadConfirmStop')
            line.setProperty('first', index == 0)
            line.setToolTip(row.get('tip') or '')
            line_layout = QHBoxLayout(line)
            line_layout.setContentsMargins(px(14), px(10), px(14), px(10))
            line_layout.setSpacing(px(12))
            step = QLabel(row['step'])
            step.setObjectName('uploadConfirmStep')
            step.setFixedWidth(px(74))
            line_layout.addWidget(step)
            model = (models or {}).get(row['role'])
            line_layout.addWidget(self._tile(model, row['role'], kinds[row['kind']], px(32)))
            if model is not None and row['role'] == 'primary' and getattr(model, 'name', ''):
                # The catalogue's name for the model; its id stays in the line below.
                if row['title'] not in row['detail']:
                    row = dict(row, detail=(row['detail'] + ' · ' + row['title']).strip(' ·'))
                row = dict(row, title=str(model.name))
            text = QVBoxLayout()
            text.setSpacing(px(1))
            name = QLabel(row['title'])
            name.setObjectName('uploadConfirmStopTitle')
            name.setWordWrap(True)
            text.addWidget(name)
            if row['detail']:
                detail = QLabel(row['detail'])
                detail.setObjectName('uploadConfirmStopDetail')
                detail.setWordWrap(True)
                text.addWidget(detail)
            line_layout.addLayout(text, 1)
            tag = QLabel(row['tag'])
            tag.setObjectName('uploadConfirmTag')
            tag.setAlignment(Qt.AlignmentFlag.AlignCenter)
            colour = kinds[row['kind']]
            tag.setStyleSheet(ui_zoom.scale_qss(
                f'background:{_rgba(colour, 38)}; color:{colour}; border-radius:11px; padding:3px 10px;'
                ' font-size:12px; font-weight:600;'))
            line_layout.addWidget(tag, 0, Qt.AlignmentFlag.AlignVCenter)
            trip_layout.addWidget(line)
            self.stop_rows.append((row, tag))
        root.addWidget(trip)
        for extra in info.get('notes') or ():
            more = QLabel(extra)
            more.setObjectName('uploadConfirmNote')
            more.setWordWrap(True)
            root.addWidget(more)

        cells = QHBoxLayout()
        cells.setSpacing(px(10))
        money = QFrame()
        money.setObjectName('uploadConfirmCell')
        money_layout = QVBoxLayout(money)
        money_layout.setContentsMargins(px(14), px(11), px(14), px(11))
        money_layout.setSpacing(px(2))
        label = QLabel(tr('听写费用'))
        label.setObjectName('uploadConfirmCellLabel')
        money_layout.addWidget(label)
        cost = cost_summary(info, duration_ms)
        self.cost = cost
        if cost['big']:
            amount = QLabel(f'{cost["big"]}<span style="font-size:{px(12)}px; font-weight:600; color:{t.text_secondary}">'
                            f' {cost["unit"]}</span>')
            amount.setObjectName('uploadConfirmAmount')
            amount.setTextFormat(Qt.TextFormat.RichText)
            money_layout.addWidget(amount)
        cost_note = QLabel(cost['note'])
        cost_note.setObjectName('uploadConfirmCellNote' if cost['big'] else 'uploadConfirmStopTitle')
        cost_note.setWordWrap(True)
        money_layout.addWidget(cost_note)
        money_layout.addStretch(1)
        money.setToolTip(cost['tip'])
        cells.addWidget(money, 1)
        safe = QFrame()
        safe.setObjectName('uploadConfirmCell')
        safe_layout = QVBoxLayout(safe)
        safe_layout.setContentsMargins(px(14), px(11), px(14), px(11))
        safe_layout.setSpacing(px(2))
        promise = QLabel(tr('失败了不会乱花钱'))
        promise.setObjectName('uploadConfirmPromise')
        safe_layout.addWidget(promise)
        promise_note = QLabel(tr('不会自动换别的云服务或付费服务；本机失败也不会偷偷改用云端。'))
        promise_note.setObjectName('uploadConfirmCellNote')
        promise_note.setWordWrap(True)
        safe_layout.addWidget(promise_note)
        safe_layout.addStretch(1)
        cells.addWidget(safe, 1)
        root.addLayout(cells)

        foot = QHBoxLayout()
        foot.setSpacing(px(10))
        self.remember = QCheckBox(tr('同样的服务以后不再问'))
        self.remember.setObjectName('uploadConfirmRemember')
        self.remember.setChecked(True)
        self.remember.setToolTip(tr('同样的服务与设置以后不再询问；换了服务或模型会再问一次'))
        foot.addWidget(self.remember)
        foot.addStretch(1)
        self.cancel_button = QPushButton(tr('取消'))
        self.cancel_button.setObjectName('uploadConfirmCancel')
        self.cancel_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cancel_button.clicked.connect(self._close)
        foot.addWidget(self.cancel_button)
        self.start_button = QPushButton(tr('开始识别'))
        self.start_button.setObjectName('uploadConfirmStart')
        self.start_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.start_button.setDefault(True)
        self.start_button.clicked.connect(self._accept)
        foot.addWidget(self.start_button)
        root.addLayout(foot)

        on_accent = '#ffffff' if QColor(t.accent).lightness() < 170 else t.app_background
        # A tone between the card and its raised controls, in light and dark themes alike.
        card_fill, raised = QColor(t.surface), QColor(t.surface_elevated)
        block = QColor((card_fill.red() + raised.red()) // 2, (card_fill.green() + raised.green()) // 2,
                       (card_fill.blue() + raised.blue()) // 2).name()
        self.setStyleSheet(ui_zoom.scale_qss(f"""
QWidget#uploadConfirmCard {{ background:transparent; }}
QLabel#uploadConfirmFace {{ background:transparent; }}
QLabel#uploadConfirmTitle {{ color:{t.text}; font-size:18px; font-weight:700; background:transparent; }}
QLabel#uploadConfirmNote {{ color:{t.text_secondary}; font-size:13px; background:transparent; }}
QPushButton#uploadConfirmClose {{ background:{t.surface_elevated}; color:{t.text_muted}; border:0; border-radius:14px;
 font-size:18px; padding:0; min-width:0; }}
QPushButton#uploadConfirmClose:hover {{ color:{t.text}; }}
QFrame#uploadConfirmStops, QFrame#uploadConfirmCell {{ background:{block}; border:0; border-radius:14px; }}
QFrame#uploadConfirmStop {{ background:transparent; border:0; border-top:1px dashed {t.border_strong}; }}
QFrame#uploadConfirmStop[first="true"] {{ border-top:0; }}
QLabel#uploadConfirmStep {{ color:{t.text_muted}; font-size:12px; background:transparent; }}
QLabel#uploadConfirmStopTitle {{ color:{t.text}; font-size:14px; font-weight:600; background:transparent; }}
QLabel#uploadConfirmStopDetail, QLabel#uploadConfirmCellNote, QLabel#uploadConfirmCellLabel {{ color:{t.text_muted};
 font-size:12px; background:transparent; }}
QLabel#uploadConfirmAmount {{ color:{t.accent_text}; font-size:22px; font-weight:800; background:transparent; }}
QLabel#uploadConfirmPromise {{ color:{t.success}; font-size:13px; font-weight:700; background:transparent; }}
QCheckBox#uploadConfirmRemember {{ color:{t.text_secondary}; font-size:13px; background:transparent; }}
QPushButton#uploadConfirmCancel, QPushButton#uploadConfirmStart {{ border-radius:10px; padding:9px 22px; font-size:14px;
 font-weight:600; }}
QPushButton#uploadConfirmCancel {{ background:{t.surface_elevated}; color:{t.text}; border:1px solid {t.border_strong}; }}
QPushButton#uploadConfirmCancel:hover {{ border-color:{t.text_muted}; }}
QPushButton#uploadConfirmStart {{ background:{t.accent}; color:{on_accent}; border:1px solid {t.accent}; }}
QPushButton#uploadConfirmStart:hover {{ background:{t.accent_hover}; border-color:{t.accent_hover}; }}
QPushButton#uploadConfirmStart:pressed {{ background:{t.accent_pressed}; }}
"""))

    GLYPHS = dict(primary='fa5s.wave-square', timeline='fa5s.clock', text='fa5s.pen')

    def _tile(self, model, role, colour, size):
        """The model's logo tile as on the model cards, or the stop's glyph on its tag colour."""
        tile = QLabel()
        tile.setFixedSize(size, size)
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        try:
            if model is not None:
                from .ui_recognition import model_tile_pixmap
                tile.setPixmap(model_tile_pixmap(model, size, self.devicePixelRatioF() or 1.0))
                tile.setStyleSheet('background:transparent;')
                return tile
            import qtawesome as qta
            glyph = round(size * .5)
            tile.setPixmap(qta.icon(self.GLYPHS[role], color=colour).pixmap(glyph, glyph))
        except Exception:  # noqa: BLE001 - a row without its picture still reads
            pass
        tile.setStyleSheet(f'background:{_rgba(colour, 38)}; border-radius:{round(size * .26)}px;')
        return tile

    def _accept(self):
        self.accepted = True
        self._close()


def fit_height(host, card):
    """Give the host's card the height the shown, styled content needs, before its first frame."""
    frame = host.card
    for owner in (frame, host.body, card):
        if owner.layout() is not None:
            owner.layout().activate()
    layout = card.layout()
    need = layout.totalHeightForWidth(card.width()) if layout.hasHeightForWidth() else card.sizeHint().height()
    chrome = frame.height() - card.height()
    area = host.rect()
    height = max(200, min(area.height() - 24, need + chrome))
    frame.setGeometry(frame.x(), max(12, (area.height() - height) // 2), frame.width(), height)


def plan_models(settings):
    """The catalogue records of this run's transcription and word-time models (for their tiles)."""
    found = {}
    try:
        from ..local_models.model_workshop import model_for_backend
        models = (settings or {}).get('models', {})
        found['primary'] = model_for_backend('primary', str(models.get('primary_asr_backend') or ''),
                                             str(models.get('qwen_asr_api_provider') or ''))
        found['timeline'] = model_for_backend('timeline', str(models.get('firered_asr_backend') or ''))
    except Exception:  # noqa: BLE001 - the rows fall back to their glyphs
        pass
    return found


def confirm_upload(window, info, *, full_text='', duration_ms=None, settings=None):
    """Show the card in the window's modal host and wait for the answer: (start, remember).

    Returns None when the window has no modal host (the caller keeps its message box).
    """
    host = getattr(window, '_modal_host', None)
    if host is None:
        return None
    from . import ui_zoom
    loop = QEventLoop()
    models = plan_models(settings)
    card = UploadConfirmCard(info, full_text=full_text, duration_ms=duration_ms, close=host._request_close,
                             models=models)
    window._upload_confirm_card = card
    width = ui_zoom.px(580)
    host.show_content(card, size=(width, ui_zoom.px(470)), min_size=(420, 300), on_closed=loop.quit, bare=True,
                      animate_card=True)
    fit_height(host, card)
    card.start_button.setFocus()
    loop.exec()
    window._upload_confirm_card = None
    return bool(card.accepted), bool(card.remember.isChecked())
