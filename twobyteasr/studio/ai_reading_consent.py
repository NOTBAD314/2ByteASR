"""The question before 「让 AI 看一遍」: what is sent, to whom, how much it may take, and one button that agrees.

It only shows an ``ai_reading.Quote``. Nothing is remembered: the next reading asks again. Enter and Esc do not agree.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget

from ..i18n import tr
from .ai_reading import Quote, money
from .chapter_plan_ai import clock


def _tokens(number) -> str:
    return f'{-(-number // 100) * 100:,}'


def terms(quote: Quote) -> list[tuple[str, list[str]]]:
    """(name, lines) of everything somebody agrees to."""
    service, source = quote.service, quote.source
    if not quote.captions:
        sent = [tr('各段找到的目标和相关的几句字幕，用来接起来。字幕上次都看过，不用再付')]
    elif quote.asked_before:
        sent = [tr('有变化的 {parts} 段，{n} 句字幕的文字；另外 {before} 段上次看过，不用再付',
                   parts=quote.parts - quote.asked_before, n=quote.captions, before=quote.asked_before)]
    else:
        sent = [tr('{n} 句字幕的文字（{start}–{end}）', n=quote.captions, start=clock(source.cues[0].start_ms), end=clock(source.cues[-1].end_ms))]
    names = quote.captions and any(cue.speaker for cue in source.cues)
    if source.title:
        sent.append(tr('说话人的名字和文件名「{name}」', name=source.title) if names else tr('文件名「{name}」', name=source.title))
    elif names:
        sent.append(tr('说话人的名字'))
    sent.append(tr('不发送画面、声音和视频文件'))

    to = ' · '.join(part for part in (tr(service.label), service.model) if part)
    rows = [(tr('会发送'), sent),
            (tr('发给'), [to, tr('用你登录的账号') if service.kind == 'account' else service.host]),
            (tr('次数'), [tr('大约 {n} 次请求，最多 {most} 次', n=quote.likely_requests, most=quote.most_requests)])]
    if service.kind != 'account':
        rows.append((tr('用量'), [tr('最多 {most} token。这个模型会先思考，用多少不好估', most=_tokens(quote.most_tokens)) if quote.likely_tokens is None else
                                  tr('大约 {n} token，最多 {most}', n=_tokens(quote.likely_tokens), most=_tokens(quote.most_tokens))]))
    price = quote.price
    if price is not None:
        most = money(price.most, price.currency)
        cost = [tr('最多 {most}', most=most) if price.likely is None else tr('大约 {n}，最多 {most}', n=money(price.likely, price.currency), most=most),
                tr('按 {day} 核对的官方价格算，以服务商的账单为准', day=price.checked)]
    elif service.kind == 'account':
        cost = [tr('计入这个账号的额度，兔白看不到会用掉多少')]
    elif service.kind == 'local':
        cost = [tr('这台电脑上的服务。它要是转接付费服务，仍会收费')]
    else:
        cost = [tr('估不出金额：兔白没有核对过这个模型的价格。以服务商的账单为准')]
    return [*rows, (tr('费用'), cost)]


class AiReadingConsent(QDialog):
    def __init__(self, quote: Quote, parent=None, *, untested=False):
        super().__init__(parent)
        self.quote = quote
        self.setObjectName('aiReadingConsent')
        self.setWindowTitle(tr('让 AI 看一遍字幕'))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        whole = QVBoxLayout(self)
        whole.setContentsMargins(20, 16, 20, 16)
        whole.setSpacing(12)
        self.scroll = QScrollArea()                     # on a small screen the terms scroll, the buttons stay
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content = QWidget()
        self.content.setObjectName('aiReadingContent')
        self.scroll.setWidget(self.content)
        whole.addWidget(self.scroll, 1)
        column = QVBoxLayout(self.content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(12)
        column.addWidget(self._line(tr('AI 会读完字幕，找出说过的目标和后来的结果，再提醒哪些先别剪。笑点和问答仍由本机规则看。不会改你的标记。'), 'aiReadingLead'))
        if untested:
            column.addWidget(self._line(tr('字幕多数不是中文。这种情况没有测试过，效果可能不好。'), 'aiReadingWarn'))
        self.table = QGridLayout()
        self.table.setHorizontalSpacing(14)
        self.table.setVerticalSpacing(8)
        self.table.setColumnStretch(1, 1)
        for at, (name, lines) in enumerate(terms(quote)):
            self.table.addWidget(self._line(name, 'aiReadingName'), at, 0, Qt.AlignmentFlag.AlignTop)
            self.table.addWidget(self._line('\n'.join(line for line in lines if line), 'aiReadingValue'), at, 1)
        column.addLayout(self.table)
        self.show_words = QPushButton(tr('看看会发送什么'))
        self.show_words.setObjectName('aiReadingLink')
        self.show_words.setAutoDefault(False)
        self.show_words.clicked.connect(self._show_words)
        column.addWidget(self.show_words, 0, Qt.AlignmentFlag.AlignLeft)
        self.words = QPlainTextEdit()
        self.words.setObjectName('aiReadingWords')
        self.words.setReadOnly(True)
        self.words.setMinimumHeight(180)
        self.words.hide()
        column.addWidget(self.words, 1)
        column.addWidget(self._line(tr('到了上限就停，中途也可以停止。已经发出的请求仍会收费；看过的部分会记在这台电脑上，不用再付。'), 'aiReadingLead'))
        foot = QHBoxLayout()
        foot.addStretch(1)
        self.cancel_button = QPushButton(tr('取消'))
        self.cancel_button.setObjectName('aiReadingSecondary')
        self.cancel_button.setDefault(True)             # Enter must not spend money
        self.cancel_button.clicked.connect(self.reject)
        foot.addWidget(self.cancel_button)
        self.agree_button = QPushButton(tr('同意并发送'))
        self.agree_button.setObjectName('aiReadingPrimary')
        self.agree_button.setAutoDefault(False)
        self.agree_button.clicked.connect(self.accept)
        foot.addWidget(self.agree_button)
        whole.addLayout(foot)
        from ..app import ui_zoom
        from ..design.studio_theme import build_studio_qss
        ui_zoom.set_sheet(self, build_studio_qss() + self._style(), emphasis=False)
        width = ui_zoom.px(480, self)
        self.setMinimumWidth(width)
        for child in self.findChildren(QWidget):
            child.ensurePolished()                      # with the fonts it will be shown in
        self.resize(width, self.height())
        self._fit()
        self.cancel_button.setFocus()

    def event(self, event):
        done = super().event(event)
        if event.type() in (QEvent.Type.Show, QEvent.Type.LayoutRequest) and hasattr(self, 'agree_button'):
            self._fit()
        return done

    def _fit(self):
        """As high as the wrapped lines need at this width: nothing somebody agrees to may be cut off."""
        whole, title = self.layout(), self.contentsMargins()        # ``design.dialog_dress`` keeps its title row in the margins
        sides = whole.contentsMargins() + title
        need = (self.content.layout().totalHeightForWidth(self.width() - sides.left() - sides.right())
                + whole.sizeHint().height() + title.top() + title.bottom() - self.scroll.sizeHint().height())
        room = self.screen().availableGeometry().height() - 48 if self.screen() is not None else need
        if self.height() != min(need, room):
            self.resize(self.width(), min(need, room))

    @staticmethod
    def _line(text, name):
        label = QLabel(text)
        label.setObjectName(name)
        label.setTextFormat(Qt.TextFormat.PlainText)        # a file name is shown as it is written
        label.setWordWrap(True)
        return label

    def _show_words(self):
        """Word for word what the first requests hold; the one that follows them is made from their replies."""
        if not self.words.toPlainText():
            self.words.setPlainText('\n\n\n'.join('\n\n'.join(message['content'] for message in request.messages()) for request in self.quote.requests))
        self.words.setVisible(not self.words.isVisible())
        self.show_words.setText(tr('收起') if self.words.isVisible() else tr('看看会发送什么'))
        self._fit()

    @staticmethod
    def _style():
        from ..design.theme_manager import theme_key
        from ..design.typography import TITLE_FONT_STACK
        from ..design.ui_theme import theme_definition
        t = theme_definition(theme_key())
        return f'''
QDialog#aiReadingConsent {{background:{t.panel};color:{t.text}}}
QDialog#aiReadingConsent QScrollArea, QWidget#aiReadingContent {{background:transparent;border:0}}
QDialog#aiReadingConsent QLabel {{background:transparent;border:0;font-size:13px;color:{t.text}}}
QDialog#aiReadingConsent QLabel#aiReadingLead {{color:{t.text_secondary}}}
QDialog#aiReadingConsent QLabel#aiReadingWarn {{color:{t.warning}}}
QDialog#aiReadingConsent QLabel#aiReadingName {{color:{t.text_secondary};font-family:{TITLE_FONT_STACK};font-weight:700}}
QDialog#aiReadingConsent QPlainTextEdit#aiReadingWords {{background:{t.surface_elevated};color:{t.text};border:1px solid {t.border};
  border-radius:8px;font-size:12px}}
QDialog#aiReadingConsent QPushButton#aiReadingLink {{background:transparent;color:{t.accent_text};border:0;padding:0;font-size:13px;text-align:left}}
QDialog#aiReadingConsent QPushButton#aiReadingPrimary {{background:{t.accent};color:{t.text_on_accent};border:0;border-radius:9px;
  padding:0 20px;min-height:36px;font-size:14px;font-weight:700}}
QDialog#aiReadingConsent QPushButton#aiReadingPrimary:hover {{background:{t.accent_hover}}}
QDialog#aiReadingConsent QPushButton#aiReadingSecondary {{background:{t.surface_elevated};color:{t.text};border:1px solid {t.border};
  border-radius:9px;padding:0 18px;min-height:36px;font-size:14px}}
QDialog#aiReadingConsent QPushButton#aiReadingPrimary:focus, QDialog#aiReadingConsent QPushButton#aiReadingSecondary:focus {{border:2px solid {t.text}}}
'''
