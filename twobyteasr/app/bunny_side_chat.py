"""How ``BunnyChat`` lives in the column at the side of the window (2026-12-21, user: 「用靠邊長聊吧」, frame 甲).

``SideChat`` is the part of ``BunnyChat`` that only the column needs: where it stands, the composer's buttons, the
start page, pictures in an answer, asking about a passage, earlier conversations. The talking itself is unchanged.
"""
from __future__ import annotations

import json

from PySide6.QtCore import QEasingCurve, QMimeData, QPoint, QPointF, QRect, QSize, Qt, QTimer, QUrl, QVariantAnimation
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QPushButton, QWidget

from ..design.chat_colours import chat_colours
from ..i18n import tr
from . import bunny_draw_data, bunny_persona
from .bunny_nest import HEAD_HEIGHT
from .bunny_side import LEAST_WIDTH, OVER, FRAME_WIDTH
from .bunny_side_parts import ChatButton, Detail, FlatButton, side_sheet, words_of
from .bunny_sketch import Sketch
from .ui_zoom import px, zoom_factor

WIDTH_KEY = 'bunny_side_width'
EDGE, TOP, LEAST_HEIGHT = 14, 110, 560               # the column's distance to the window's edge and top
KEPT_DRAWINGS = 8                                    # drawings kept with a chat; older ones leave
QUOTE_CHARS = 400


def _built_studio(window):
    # Reading Home's current context must not register the tool catalogue.
    built = getattr(window, 'built_page', None)
    return built('studio') if built is not None else None


class SideChat:
    """Mixed into ``BunnyChat``; everything here is used only while ``mode`` is 'thread'."""

    # ------------------------------------------------------------ the composer
    def _build_side(self, rows):
        """The composer's second face: what one can add on the left, sending on the right."""
        from .onboarding import load_state
        width = load_state().get(WIDTH_KEY)
        self._side_width = width if isinstance(width, int) and 200 < width < 4000 else 0
        self._side_from = None
        self._start_seen = None
        self._head_up = False                        # in her nest she has HEAD_HEIGHT (the column is open)
        self._quote = ''
        self._sketch_after = (None, '', '')          # the card, drawing or fragment that comes after her words
        self._side_seen = None
        self.quote_chip = QPushButton()
        self.quote_chip.setObjectName('bunnyQuote')
        self.quote_chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quote_chip.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.quote_chip.setToolTip(str(tr('下一句会带着这段一起问；点一下拿掉')))
        self.quote_chip.clicked.connect(lambda: self.set_quote(''))
        self.quote_chip.hide()
        rows.insertWidget(0, self.quote_chip, 0, Qt.AlignmentFlag.AlignLeft)
        self.side_tools = QWidget()
        tools = QHBoxLayout(self.side_tools)
        tools.setContentsMargins(0, 0, 0, 0)
        self.file_button = FlatButton(str(tr('加文件')), 'fa5s.paperclip')
        self.shot_button = FlatButton(str(tr('截图给她看')), 'fa5s.camera')
        self.deep_button = FlatButton(str(tr('深思')), 'fa5s.brain')
        self.deep_button.setCheckable(True)
        self.more_button = FlatButton('', 'fa5s.ellipsis-h')
        self.stop_button = FlatButton(str(tr('停下')), 'fa5s.stop')
        self.side_send = ChatButton('', role='accent', icon='fa5s.paper-plane', height=38, depth=4, radius=14, size=17, pad=0, width=54)
        for button, slot, tip in ((self.file_button, self._pick_files, '选图片、文字、字幕或 JSON 给她看'),
                                  (self.shot_button, self._show_her_the_window, '把 2ByteASR 现在的画面截给她看；只发给你设置的 AI'),
                                  (self.deep_button, self._toggle_deep, '先想再答，难题用；慢一点'),
                                  (self.more_button, self._more_menu, '更多：声音、思考深度、兔白做过什么、小对话框'),
                                  (self.stop_button, self._stop_question, '取消本轮任务'),
                                  (self.side_send, self.send, '发送（Enter）')):
            button.clicked.connect(slot)
            button.setToolTip(str(tr(tip)))
            button.setAccessibleName(button.text() or str(tr(tip)))
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            if button is self.stop_button:
                tools.addStretch(1)
                button.hide()
            tools.addWidget(button)
        rows.addWidget(self.side_tools)
        self.side_tools.hide()

    def _connect_side(self):
        """The page's own buttons, once the column exists."""
        from .bunny_start import StartCards
        thread = self.thread
        thread.new_button.clicked.connect(self.new_conversation)
        thread.past_button.clicked.connect(self._toggle_past)
        thread.large_button.clicked.connect(self._toggle_chat_size)
        thread.fold_button.clicked.connect(lambda: self.collapse('user'))
        thread.copy_button.clicked.connect(self._copy_from_page)
        thread.again_button.clicked.connect(lambda: self.ask_now(str(tr('换个说法再讲一次，更短、更好懂'))))
        thread.quote_button.clicked.connect(self._quote_answer)
        thread.quoted.connect(self.set_quote)
        thread.past_chosen.connect(self._open_past)
        thread.pillow.clicked.connect(self.nest.pillow_clicked)
        thread.past.log_asked.connect(self.show_log)
        thread.width_dragged.connect(self._drag_width)
        thread.width_done.connect(self._keep_width)
        thread.hold_steps(self.steps_label)
        self.start_cards = StartCards()
        self.start_cards.picked.connect(self._start_picked)
        thread.hold_start(self.start_cards)

    def _dress_side(self):
        """The composer and the page in the look the present mode needs."""
        column = self.mode == 'thread'
        self.icon_row.setVisible(not column)
        self.side_tools.setVisible(column)
        self.quote_chip.setVisible(column and bool(self._quote))
        layout = self.bar.layout()
        if column:
            colours = chat_colours()
            self._dressed = (colours, zoom_factor())
            self.thread.dress()
            self.sheet = self.thread.sheet
            before, self._colors = self._colors, dict(accent=colours.link, mark=colours.mark, mark_text=colours.ink)
            self.thread.recolour(before, self._colors)
            layout.setSpacing(px(4))                     # its margins come with the frame (SideView.arrange)
            tools = self.side_tools.layout()
            tools.setContentsMargins(0, 0, 0, 0)
            tools.setSpacing(px(2))
        else:
            from . import ui_zoom
            from .bunny_chat import chat_sheet
            from .tour_mascot import marker_colors
            self.sheet = chat_sheet(self.theme, self.family)
            self._colors = marker_colors(self.theme)
            ui_zoom.set_layout(layout, (8, 6, 8, 6), 4)
            self.suggest_row.layout().setDirection(QBoxLayout.Direction.TopToBottom)
            for button in (self.go_button, self.do_button, self.undo_button):
                button.setMaximumWidth(16777215)
        for widget in (self.bar, self.input, self.steps_label, self.suggest_row, self.quote_chip, self.attach_row):
            if widget.styleSheet() != self.sheet:
                widget.setStyleSheet(self.sheet)
        for chip in self.attach_row.findChildren(QPushButton):
            if chip.styleSheet() != self.sheet:
                chip.setStyleSheet(self.sheet)
        self._hint_input()
        self._sync_side_buttons()

    def apply_ui_zoom(self, _factor):
        """The zoom pass reached the chat (``ui_zoom.apply_to``)."""
        QTimer.singleShot(0, self, self._redress_side)

    def _redress_side(self):
        """The theme or the zoom changed while the column is there."""
        if self.mode == 'thread' and getattr(self, '_dressed', None) != (chat_colours(), zoom_factor()):
            self._dress_side()
            self.relayout()

    def _hint_input(self):
        if self._attachments:
            words = '附件准备好了，想问兔白什么？（直接按 Enter 也行）'
        elif self.mode == 'thread':
            words = '想问什么都行，Enter 发送'
        else:
            words = '问兔白点什么吧～（Enter 发送，Shift+Enter 换行）'
        self.input.setPlaceholderText(str(tr(words)))

    def _sync_side_buttons(self):
        busy = self.busy
        self.deep_button.setChecked(self.reasoning in ('high', 'max'))
        self.stop_button.setVisible(busy)
        room = self.thread.reading
        for button in (self.file_button, self.shot_button, self.deep_button, self.stop_button):
            button.set_bare(room < px(330) or (busy and room < px(470)))

    def _toggle_deep(self):
        self.set_reasoning('auto' if self.reasoning in ('high', 'max') else 'high')
        self._sync_side_buttons()

    def _pick_files(self):
        from PySide6.QtWidgets import QFileDialog
        paths, _kind = QFileDialog.getOpenFileNames(self.window_, str(tr('给兔白看的文件')), '', ';;'.join((
            str(tr('图片、文字和字幕')) + ' (*.png *.jpg *.jpeg *.webp *.bmp *.gif *.txt *.md *.srt *.ass *.vtt *.lrc *.json *.csv *.log)',
            str(tr('所有文件')) + ' (*)')))
        if paths:
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(path) for path in paths])
            if not self.attach_mime(mime):
                self.say(bunny_persona.BunnyReply(lines=[str(tr('这种文件兔白打不开，图片、文字、字幕和 JSON 才行。'))], mood='sorry'))

    def _show_her_the_window(self):
        from . import bunny_vision
        if not self.ready or not bunny_vision.support(self.settings)[0]:
            self.attach_picture(None)                # says what is missing
            return
        try:
            shot = bunny_vision.capture(self.window_)
        except RuntimeError:
            return
        self.attach_picture(None, capture=shot)

    def _more_menu(self):
        from ..design.studio_theme import create_studio_menu
        from .bunny_chat import REASONING_LABELS, REASONING_LEVELS
        menu = create_studio_menu(self)
        voice = menu.addAction(str(tr('兔白的声音')))
        voice.setCheckable(True)
        voice.setChecked(self.voice.enabled)
        voice.triggered.connect(self._toggle_voice)
        menu.addSeparator()
        for level in REASONING_LEVELS:
            action = menu.addAction(str(tr(REASONING_LABELS[level])))
            action.setCheckable(True)
            action.setChecked(level == self.reasoning)
            action.triggered.connect(lambda _checked=False, value=level: self.set_reasoning(value))
        menu.addSeparator()
        menu.addAction(str(tr('兔白做过什么'))).triggered.connect(self.show_log)
        menu.addAction(str(tr('换成小对话框'))).triggered.connect(lambda: self.set_mode('dialog'))
        menu.addAction(str(tr('关掉对话，兔白回到角落'))).triggered.connect(self.close_chat)
        self._more = menu
        menu.ensurePolished()
        menu.popup(self.more_button.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 4)))

    # ------------------------------------------------------------ where the column stands
    def _side_frame(self) -> QRect:
        """The frame in window coordinates."""
        width, height, edge = self.window_.width(), self.window_.height(), px(EDGE)
        top = px(TOP)
        if height - top - edge < px(LEAST_HEIGHT):
            top = max(px(OVER), height - edge - px(LEAST_HEIGHT))
        most = width - 2 * edge
        if not self._chat_maximized:
            least = min(px(LEAST_WIDTH), most)
            most = max(least, min(px(self._side_width or FRAME_WIDTH), round(width * (0.8 if self._side_width else 0.6))))
        return QRect(edge if self.flipped else width - edge - most, top, most, max(px(260), height - top - edge))

    def _side_home(self, size: QSize) -> QRect:
        frame = self._side_frame()
        return QRect(QPoint(frame.x() - px(EDGE), frame.y() - px(OVER)), size)

    @staticmethod
    def _side_margins() -> tuple:
        """The frame's place inside the chat: what is left of it and above it."""
        return px(EDGE), px(OVER)

    def _relayout_side(self):
        frame, (edge, over) = self._side_frame(), self._side_margins()
        total = QSize(frame.width() + 2 * edge, frame.height() + over + edge)
        self.thread.setGeometry(0, 0, total.width(), total.height())
        self.thread.flipped = self.flipped
        self.thread.arrange(QRect(edge, over, frame.width(), frame.height()))
        self._sync_side_buttons()                       # words or only pictures: by the width it has now
        mascot = self.mascot
        if mascot is not None:
            if self.mascot_docked and self._head_up and mascot.mascot_height != px(HEAD_HEIGHT):
                mascot.set_mascot_height(px(HEAD_HEIGHT))
            self.mascot_slot = self.nest.slot(edge, over)
            if self.mascot_docked:
                if mascot.parentWidget() is not self.thread:
                    mascot.setParent(self.thread)
                    mascot.show()
                mascot.move(self.mascot_slot)
                mascot.stackUnder(self.thread.page)         # in her nest: the page is her blanket
        self._side_seen = self._side_look()
        self.place(size=total)
        self.nest.keep_clear()

    def _side_look(self) -> tuple:
        """What the column's place and title depend on: looked at once a second (``watch_tick``)."""
        return self.window_.size().toTuple(), zoom_factor(), self._side_title()

    def _side_title(self) -> str:
        if not self.ready:
            return str(tr('还没接上文字 AI，先帮你找功能'))
        from .bunny_chat import current_page
        return str(tr('在看：{what}')).format(what=self._project_title() or tr(current_page(self.window_) or '首页'))

    def _project_title(self) -> str:
        page = _built_studio(self.window_)
        project = getattr(page, 'project', None)
        if project is None:
            return ''
        from ..projects.project_display_name import display_project_name
        try:
            return str(display_project_name(path=getattr(getattr(page, 'session', None), 'project_path', None), project=project))
        except (AttributeError, KeyError, TypeError, OSError):
            return ''

    def _watch_side(self):
        if self.mode != 'thread' or self.collapsed:
            return
        title = self._side_title()
        if title != self.thread.hint.text():
            self.thread.hint.setText(title)
        if self.isVisible() and self._side_seen != self._side_look():
            self.relayout()
        if self.thread.starting() and self._start_seen != self._start_look():
            self._refill_side()                      # looked through meanwhile: the questions know more now

    def rest_point(self) -> QPointF:
        """Where she stays when the column is folded away: the lower right corner, as always."""
        return QPointF(self._corner(self.mascot.docked_size()))

    def _drag_width(self, moved: int):
        if self._side_from is None:
            self._side_from = self._side_frame().width()
        wide = self._side_from + (moved if self.flipped else -moved)
        self._chat_maximized = False
        self._side_width = max(LEAST_WIDTH, round(wide / zoom_factor()))
        self.relayout()

    def _keep_width(self):
        if self._side_from is None:
            return
        self._side_from = None
        self._side_width = max(LEAST_WIDTH, round(self._side_frame().width() / zoom_factor()))
        from .onboarding import load_state, save_state
        save_state(dict(load_state(), **{WIDTH_KEY: self._side_width}))

    def _make_room(self, widget):
        """She points at something the column covers: the column goes to the other side, if that helps."""
        if self.mode != 'thread' or self.collapsed or self._chat_maximized or widget.window() is not self.window_:
            return
        rect = QRect(widget.mapTo(self.window_, QPoint(0, 0)), widget.size())
        here = self._side_frame()
        there = QRect(here)
        there.moveLeft(px(EDGE) if not self.flipped else self.window_.width() - px(EDGE) - here.width())

        def covered(frame):
            shared = frame.intersected(rect)
            return shared.width() * shared.height()
        if covered(here) * 4 > rect.width() * rect.height() and covered(there) < covered(here):
            self.set_flipped(not self.flipped)

    def _resize_bunny(self, height: int):
        """Out of the frame she has her usual size, over the page a bigger one; she changes while she moves."""
        puck, mascot = self.puck, self.mascot
        old = mascot.mascot_height
        if old == height:
            return
        puck.set_bunny_height(max(old, height))
        begin, end = (old / height, 1.0) if height > old else (1.0, height / old)
        running = getattr(self, '_growing', None)
        if running is not None:
            running.stop()
        move = self._growing = QVariantAnimation(self)
        move.setDuration(260)
        move.setEasingCurve(QEasingCurve.Type.InOutQuad)
        move.setStartValue(begin)
        move.setEndValue(end)

        def step(value):
            mascot.zoom = float(value)
            mascot.update()

        def done():
            mascot.zoom = 1.0
            if not puck.docked:
                puck.set_bunny_height(height)
        move.valueChanged.connect(step)
        move.finished.connect(done)
        from ..design.ui_motion import reduced_motion
        if reduced_motion() or not self.window_.isVisible():
            done()
            return
        step(begin)
        move.start()

    # ------------------------------------------------------------ the start page
    def _question_asked(self) -> bool:
        return any(who == 'user' for who, _text in self.transcript)

    def _show_start(self, on: bool):
        cards = self.start_cards
        if not on:
            cards.hide()
            return
        from .bunny_start import questions
        self._start_seen = self._start_look()
        cards.show_questions(questions(self._page_data(), self.settings))

    def _start_look(self) -> tuple:
        project = self._open_project()
        return id(project), id(getattr(project, '_qc_result', None))

    def _page_data(self) -> dict:
        return bunny_draw_data.project_data(self._open_project(), self._project_title())

    def _hello_lines(self) -> list:
        """What she opens with when a project is there: what it holds, and where to begin."""
        data = self._page_data()
        if not data['seconds']:
            return [str(tr('想问什么都行。')), str(tr('点一张图就能开始，也可以直接打字。'))]
        if not data['cue_count']:
            return [str(tr('这个工程还没有字幕。')), str(tr('要识别、要剪、要做花字，都可以问我。'))]
        if data['issues']:
            return [str(tr('{count} 条字幕里，有 {some} 处我拿不准。', count=data['cue_count'], some=len(data['issues']))),
                    str(tr('先看那几处，还是先聊点别的？'))]
        return [str(tr('这部片子有 {count} 条字幕。', count=data['cue_count'])), str(tr('想改哪里、想知道什么，直接问我。'))]

    def _open_project(self):
        return getattr(_built_studio(self.window_), 'project', None)

    def _start_picked(self, question):
        words = str(tr(question.words))
        if question.answer is None:
            self.ask_now(words)
            return
        if self.busy:
            return
        self._awake()
        self._sync_chat_context()
        self.reveal_all()
        reply, fragment = question.answer()
        self.transcript.append(('user', words))
        self._asked = True
        self._user_line(words)
        self._history += [{'role': 'user', 'content': words}, self._reply_turn(reply)]
        self._fragment_next = fragment
        self.say(reply)

    def _user_line(self, shown: str):
        """The user's words on the page; the first ones take the greeting's place."""
        from .bunny_chat import bubble_text
        if self.start_cards.isVisibleTo(self.thread) or not self.start_cards.isHidden():
            self._show_start(False)
            self.thread.clear()
        self.thread.acts.hide()
        self.thread.add_bubble('user', self._user_html(bubble_text(shown)))

    def _refill_side(self):
        """The whole conversation again (another project, another look)."""
        from .tour_mascot import marked_html
        thread = self.thread
        thread.past.hide()
        thread.clear()
        asked = self._question_asked()
        self._show_start(not asked)
        from .bunny_chat import NOTICE_START
        rows = list(self.transcript)
        if asked:                                    # what she said before the first question was her hello
            rows = rows[next(index for index, (who, _text) in enumerate(rows) if who == 'user'):]
        else:
            thread.new_answer('hello')
            rows = rows[-4:] or [('bunny', line) for line in self._hello_lines()]
        for who, text in rows:
            if who == 'user':
                self._user_line(text)
            elif who == 'detail':
                thread.add_card(self._new_card(text.split('\n')))
            elif who in ('card', 'draw'):
                self._put_back(who, text)
            else:
                rich = marked_html(text, self._colors, keep_words=True)
                thread.add_note(rich) if text.startswith(NOTICE_START) else thread.add_bubble('bunny', rich)

    def _sync_tail(self):
        """What can be done with her last answer: only once it is all there."""
        thread = self.thread
        done = (self.mode == 'thread' and not self.busy and not self._pending and not self.typer.running
                and self._question_asked() and self.transcript[-1][0] != 'user')
        thread.acts.setVisible(done)
        thread.again_button.setVisible(self.ready)
        if thread.starting():
            self.suggest_row.hide()                  # the pictures are the suggestions
        thread.arrange_tail()

    # ------------------------------------------------------------ pictures in an answer
    def _show_sketch(self):
        """The card or the drawing that belongs to the answer she has just finished."""
        (card, task, fragment), self._sketch_after = self._sketch_after, (None, '', '')
        if card is None and not task and not fragment:
            return
        data = self._page_data()
        if card is not None:
            checked = bunny_draw_data.card_from(card, data)
            if checked is None:
                return
            self.transcript.append(('card', bunny_draw_data.kept_card(checked, card)))
            self._new_sketch().show_card(checked, data)
        elif fragment:
            self.transcript.append(('draw', json.dumps({'task': '', 'html': fragment}, ensure_ascii=False)))
            self._new_sketch().show_fragment(fragment, data)
        elif self.ready:
            from . import bunny_draw_ai, bunny_permissions
            sketch, entry = self._new_sketch(), ('draw', json.dumps({'task': task, 'html': ''}, ensure_ascii=False))
            items = self.transcript
            items.append(entry)
            sketch.drawn.connect(lambda html: self._keep_drawing(items, entry, task, html))
            may_read = bool(bunny_permissions.load()['read_subtitles'])
            sketch.draw(self.settings, bunny_draw_ai.messages(
                task, question=self._question, said='\n'.join(words_of(line) for line in self.last_reply_html()),
                data=data, may_read=may_read, dark=not chat_colours().light,
                width=round((self.thread.reading - px(40)) / zoom_factor())), data)
        self._keep_few_drawings()

    def _keep_drawing(self, items, entry, task, html):
        """The finished drawing takes its place in the conversation it was asked in."""
        for index, item in enumerate(items):
            if item is entry:
                items[index] = ('draw', json.dumps({'task': task, 'html': html}, ensure_ascii=False))
                if items is self.transcript:
                    self._save_chat()
                return

    def _keep_few_drawings(self):
        places = [index for index, (who, _text) in enumerate(self.transcript) if who == 'draw']
        for index in reversed(places[:-KEPT_DRAWINGS]):
            self.transcript[index] = ('draw', json.dumps({'task': '', 'html': ''}))

    def _new_sketch(self) -> Sketch:
        sketch = Sketch()
        sketch.jumped.connect(self._jump_from_picture)
        sketch.asked.connect(self._ask_from_picture)
        sketch.grew.connect(self.thread.scroll_to_end)
        self.thread.add_card(sketch)
        return sketch

    def _put_back(self, who: str, text: str):
        """A picture of a saved conversation."""
        data = self._page_data()
        if who == 'card':
            card = bunny_draw_data.card_back(text, data)
            if card is not None:
                self._new_sketch().show_card(card, data)
            return
        try:
            html = str(json.loads(text).get('html') or '')
        except (ValueError, AttributeError):
            return
        if html:
            self._new_sketch().show_fragment(html, data)

    def _jump_from_picture(self, seconds: float):
        from .bunny_actions import _open_page
        from .bunny_chat import current_page
        from .bunny_tools import ToolError, _seek
        try:
            if current_page(self.window_) != '字幕工作台':
                _open_page(self.window_, 'studio')
            _seek(self.window_, {'time': f'{max(0.0, float(seconds)):.3f}'})
        except (ToolError, ValueError) as error:
            self.hint(str(error))

    def _ask_from_picture(self, words: str):
        """A button in a picture fills the question in; the user sends it."""
        self.input.setText(' '.join(str(words).split())[:300])
        self.input.setFocus()

    # ------------------------------------------------------------ asking about a passage
    def set_quote(self, words: str):
        self._quote = ' '.join(str(words).split())[:QUOTE_CHARS]
        shown = self._quote if len(self._quote) <= 24 else self._quote[:23] + '…'
        self.quote_chip.setText(f'「{shown}」　×')
        self.quote_chip.setVisible(bool(self._quote) and self.mode == 'thread')
        self.input.setFocus()
        self.relayout()

    def _with_quote(self, question: str) -> str:
        quote, self._quote = self._quote, ''
        if not quote:
            return question
        self.quote_chip.hide()
        return f'「{quote}」\n' + (question or str(tr('这一段再讲细一点')))

    def _quote_answer(self):
        """The selected words, or her answer's first sentence."""
        words = self.thread.selected_words()
        if not words:
            lines = [words_of(line) for line in self.last_reply_html()]
            words = lines[0] if lines else ''
        if words:
            self.set_quote(words)

    def _copy_from_page(self):
        words = self.thread.selected_words()
        if words:
            from PySide6.QtWidgets import QApplication
            QApplication.clipboard().setText(words)
        else:
            self._copy_full_reply()
        button = self.thread.copy_button
        button.setText(str(tr('复制好了')))
        button.updateGeometry()
        QTimer.singleShot(1400, button, lambda: (button.setText(str(tr('复制'))), button.updateGeometry()))

    # ------------------------------------------------------------ earlier conversations
    def _toggle_past(self):
        from . import bunny_memory, bunny_permissions
        past = self.thread.past
        if past.isVisibleTo(self.thread):
            past.hide()
            return
        values = bunny_permissions.load()
        chats = bunny_memory.past_chats(self._project_key()) if values['keep_chat'] and values['remember'] else []
        past.show_chats(chats)

    def _open_past(self, name: str):
        """An earlier conversation back on the page; the present one takes its place in the list."""
        from . import bunny_memory
        if self.busy:
            self._cancel_reply()
        self.typer.stop()
        self._clear_thinking()
        self._save_chat()
        key = self._project_key()
        try:
            bunny_memory.open_past_chat(key, name)
        except (OSError, ValueError):
            return
        self._asked = False
        self._restore_chat(key)
        self._sync_tail()


__all__ = ['EDGE', 'SideChat', 'WIDTH_KEY']
