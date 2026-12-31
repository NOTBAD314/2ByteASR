"""Step ① of the 章节向导: 分章 (2026-12-10, user chose draft 2).

Left: where the chapters come from (AI 读字幕分章 by default, 本机分析 without AI, the timeline markers, the
main track's cuts, cut evenly, by hand), 兔白's line saying what happened, and the 「分章稿」
(``chapter_manuscript``). Right: the picture at the playhead with the bar, the chapters over the whole
film (drag a boundary), the numbers, the too-short / too-long notes, and what to do without captions.

AI 分章 runs ``chapter_plan_ai.plan_chapters`` on a thread with the text AI of 「字幕校对 / 润色」;
nothing is sent before 「开始 AI 分章」 is clicked. Without captions or without a key the line says so
and offers the other ways (and the button to the AI settings).

本机分析 (2026-12-26) reads the captions on this computer (``chapter_content``; about a second for eight hours)
and also lists the film's key moments on the right (``chapter_wizard_moments``) to jump to.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from ..i18n import bind_text, tr
from ..playback import chapter_progress_bar as bar
from . import chapter_content as content
from . import chapter_plan_ai as plan
from .background_job import BackgroundJob
from .chapter_wizard import FramePreview, error_text, open_ai_settings, small_button, text_ai_missing

SOURCES = (('ai', '✨ AI 读字幕分章'), ('content', '本机分析'), ('markers', '时间轴标记'), ('cuts', '主轨切点'), ('even', '均分'),
           ('manual', '手动'))
NOTES_SHOWN = 3


def _provider(settings):
    from ..providers.ai_providers import provider_for_stage
    return provider_for_stage(settings, 'polish')


class SplitStep(QWidget):
    def __init__(self, wizard):
        super().__init__()
        from ..design.bunny_mascot import bunny_face_pixmap
        from .chapter_bar_ui import ChapterStrip
        from .chapter_manuscript import ManuscriptView
        from .chapter_wizard_moments import MomentList
        self.wizard, self.controller = wizard, wizard.controller
        self.make_provider = _provider          # tests and the real-window check put a fake model here
        self.mode = 'ai' if wizard.cues else 'markers'
        self.outcome = ''                       # how the last AI run ended: '' (none, or cancelled) / done / failed
        self.message = ''
        self.result = None
        self._missing = False                   # no text-AI key (read once per refresh)
        self.kept: set[str] = set()             # chapters whose note was answered 「保留」
        self._job = None                        # the AI run (BackgroundJob) while it runs
        self.progress = (0, 0)                  # (chunk, chunks) of the AI run
        self.content = None                     # what 本机分析 found in the wizard's captions (they do not change)
        self._content_job = None
        row = QHBoxLayout(self)
        row.setContentsMargins(20, 16, 20, 16)
        row.setSpacing(18)

        left = QVBoxLayout()
        left.setSpacing(10)
        top = self.top_line = QHBoxLayout()     # the options go under the tabs in a narrow window (``_fit_top``)
        top.setSpacing(10)
        sources = self.sources = QFrame()
        sources.setObjectName('cwSources')
        line = QHBoxLayout(sources)
        line.setContentsMargins(4, 4, 4, 4)
        line.setSpacing(2)
        self.source_group = QButtonGroup(self)
        self.source_buttons = {}
        for key, label in SOURCES:
            button = QPushButton()
            button.setObjectName('cwSource')
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setProperty('source', key)
            bind_text(button, label)
            button.clicked.connect(lambda _c=False, name=key: self.choose(name))
            self.source_group.addButton(button)
            line.addWidget(button)
            self.source_buttons[key] = button
        top.addWidget(sources, 0, Qt.AlignmentFlag.AlignLeft)
        self.options = QWidget()
        options = QHBoxLayout(self.options)
        options.setContentsMargins(0, 0, 0, 0)
        options.setSpacing(10)
        top.addWidget(self.options, 0, Qt.AlignmentFlag.AlignRight)
        caption = QLabel()
        caption.setObjectName('cwMuted')
        bind_text(caption, '章节数')
        options.addWidget(caption)
        self.target = QComboBox()
        self.target.setObjectName('chapter_wizard_target')
        options.addWidget(self.target)
        self.level = QComboBox()
        self.level.setObjectName('chapter_wizard_content_level')
        self.level.activated.connect(lambda _index: self.make_content())
        options.addWidget(self.level)
        caption = QLabel()
        caption.setObjectName('cwMuted')
        bind_text(caption, '标题')
        options.addWidget(caption)
        self.style = QComboBox()
        self.style.setObjectName('chapter_wizard_title_style')
        for key, label, _limit in plan.STYLES:
            self.style.addItem(tr(label), key)
        options.addWidget(self.style)
        left.addLayout(top)

        bunny = QFrame()
        bunny.setObjectName('cwBunny')
        line = QHBoxLayout(bunny)
        line.setContentsMargins(10, 8, 10, 8)
        line.setSpacing(10)
        face = QLabel()
        ratio = self.devicePixelRatioF() if hasattr(self, 'devicePixelRatioF') else 1.
        face.setPixmap(bunny_face_pixmap(30, ratio))
        face.setFixedSize(32, 32)
        line.addWidget(face)
        self.status = QLabel()
        self.status.setObjectName('cwBunnyText')
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        line.addWidget(self.status, 1)
        self.extra = QLineEdit()
        self.extra.setObjectName('cwInput')
        self.extra.setMaxLength(200)
        self.extra.setPlaceholderText(tr('补一句要求再分，例如：开头单独一章、按装机步骤分'))
        self.extra.setMinimumWidth(260)
        self.extra.returnPressed.connect(self.run_ai)
        line.addWidget(self.extra)
        self.count = QSpinBox()
        self.count.setObjectName('chapter_wizard_even_count')
        self.count.setRange(2, 40)
        self.count.setPrefix(tr('分成') + ' ')
        self.count.setSuffix(' ' + tr('章'))
        line.addWidget(self.count)
        self.action = small_button('开始 AI 分章', self.act, 'cwAccent')
        self.action.setObjectName('chapter_wizard_action')
        line.addWidget(self.action)
        self.adopt_button = small_button('采用', lambda: self.wizard.adopt_pending(0), 'cwAccent')
        self.adopt_button.setObjectName('chapter_wizard_adopt')
        line.addWidget(self.adopt_button)
        self.drop_button = small_button('不用', self.drop)
        self.drop_button.setObjectName('chapter_wizard_drop')
        line.addWidget(self.drop_button)
        left.addWidget(bunny)

        self.manuscript = ManuscriptView()
        self.manuscript.split.connect(lambda ms: self.wizard.edit_chapters(
            lambda rows: plan.split_at(rows, ms, self.controller.duration_ms()), '分章'))
        self.manuscript.unsplit.connect(lambda index: self.wizard.edit_chapters(
            lambda rows: plan.join_previous(rows, index), '取消分章'))
        self.manuscript.join.connect(lambda index, into: self.wizard.edit_chapters(
            lambda rows: plan.join(rows, index, into), '并入相邻章'))
        self.manuscript.retitled.connect(self._retitled)
        self.manuscript.seek.connect(self.wizard.seek)
        left.addWidget(self.manuscript, 1)
        row.addLayout(left, 3)

        right = QVBoxLayout()
        right.setSpacing(8)
        self.preview = FramePreview(wizard, 0)
        right.addWidget(self.preview)
        self.where = QLabel()
        self.where.setObjectName('cwMuted')
        self.where.setWordWrap(True)
        right.addWidget(self.where)
        heading = QHBoxLayout()
        title = QLabel()
        title.setObjectName('cwHeading')
        bind_text(title, '全片')
        heading.addWidget(title)
        hint = QLabel()
        hint.setObjectName('cwMuted')
        bind_text(hint, '拖两段之间的分界也行；双击跳到那一章')
        heading.addWidget(hint, 1)
        hint.setWordWrap(True)
        from PySide6.QtWidgets import QMenu
        self.story_menu = QPushButton(tr("故事线"))
        self.story_menu.setObjectName("cwSmall")
        menu = QMenu(self.story_menu)
        self.story_preview = menu.addAction(tr("按故事线预览分章"))
        self.story_copy = menu.addAction(tr("复制 B站简介时间戳"))
        self.story_preview.triggered.connect(self._story_preview)
        self.story_copy.triggered.connect(self._story_copy)
        self.story_menu.setMenu(menu)
        heading.addWidget(self.story_menu)
        right.addLayout(heading)
        self.strip = ChapterStrip()
        self.strip.dragged.connect(self._strip_dragged)
        self.strip.released.connect(self._strip_released)
        self.strip.picked.connect(lambda index: self._scroll_to(index))
        self.strip.jump.connect(self.wizard.seek)
        right.addWidget(self.strip)
        ticks = QHBoxLayout()
        self.ticks = []
        for index in range(5):
            label = QLabel()
            label.setObjectName('cwMuted')
            self.ticks.append(label)
            ticks.addWidget(label)
            if index < 4:
                ticks.addStretch(1)
        right.addLayout(ticks)
        lower = QVBoxLayout()                   # scrolls in a short window: the picture stays above it
        lower.setContentsMargins(0, 0, 0, 0)
        lower.setSpacing(8)
        self.moments = MomentList()
        self.moments.seek.connect(self.wizard.seek)
        lower.addWidget(self.moments, 1)
        numbers = QFrame()
        numbers.setObjectName('cwCard')
        grid = QHBoxLayout(numbers)
        grid.setContentsMargins(12, 10, 12, 10)
        self.numbers = []
        for _index in range(3):
            column = QVBoxLayout()
            column.setSpacing(0)
            value, caption = QLabel(), QLabel()
            value.setObjectName('cwNumber')
            caption.setObjectName('cwMuted')
            for label in (value, caption):
                label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                column.addWidget(label)
            grid.addLayout(column, 1)
            self.numbers.append((value, caption))
        lower.addWidget(numbers)
        self.notes_box = QVBoxLayout()
        self.notes_box.setSpacing(6)
        lower.addLayout(self.notes_box)
        self.no_captions = QLabel()
        self.no_captions.setObjectName('cwMuted')
        self.no_captions.setWordWrap(True)
        bind_text(self.no_captions, '没有字幕？用上面的「时间轴标记」（在时间轴上按 M 打的点）或「主轨切点」，或者「均分」；'
                                    '也可以「手动」：播放头放到位置，点「在播放头分章」。')
        lower.addWidget(self.no_captions)
        lower.addStretch(0)
        below = QWidget()
        below.setLayout(lower)
        scroll = QScrollArea()
        scroll.setObjectName('cwScroll')
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(below)
        right.addWidget(scroll, 1)
        holder = QWidget()
        holder.setLayout(right)
        holder.setMinimumWidth(420)
        row.addWidget(holder, 2)
        self._fill_target()
        self.source_buttons[self.mode].setChecked(True)

    # ---- options
    def _fit_top(self):
        wide = self.sources.sizeHint().width() + self.top_line.spacing() + self.options.sizeHint().width()
        direction = QHBoxLayout.Direction.LeftToRight if wide <= self.manuscript.width() else QHBoxLayout.Direction.TopToBottom
        if self.top_line.direction() != direction:
            self.top_line.setDirection(direction)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_top()

    def _fill_target(self):
        low, high = plan.auto_range(self.controller.duration_ms())
        self.target.clear()
        for key, label in plan.TARGETS:
            self.target.addItem(tr('自动（{low}–{high}）', low=low, high=high) if key == 'auto' else tr(label), key)
        self.count.setValue(max(2, (low + high) // 2))

    def _story_preview(self):
        from .highlight_story import timeline_chapters, fingerprint
        wizard = self.wizard
        try:
            if self._job is not None or wizard.pending_chapters is not None:
                raise ValueError("请先完成或放弃已有预览")
            if self.controller.stored()["chapters"]:
                raise ValueError("已保留现有章节和手动标题。请在成片设置中编辑独立片单。")
            rows = timeline_chapters(wizard.project)
            wizard.story_fingerprint = fingerprint(wizard.project)
            wizard.set_pending_chapters(rows, "故事线分章", source="story")
            self.status.setText(tr("按成片时间预览故事线章节，采用后才写入工程。"))
        except ValueError as exc:
            self.status.setText(str(exc))

    def _story_copy(self):
        from PySide6.QtWidgets import QApplication
        from ..exports.story_chapters import plain_text
        if not self.wizard.story_is_current():
            self.status.setText(tr("剪辑已变化，请重新生成分章稿。"))
            return
        text = plain_text(self.wizard.chapters())
        if not text:
            self.status.setText(tr("请先分章。"))
            return
        QApplication.clipboard().setText(text)
        self.status.setText(tr("已复制 B站简介纯文字时间戳，未验证平台自动识别。"))

    def _markers(self):
        from ..timeline.studio_edit_sequence import sequence_of
        return bar.from_markers(sequence_of(self.wizard.project).markers, self.controller.duration_ms())

    def _cuts(self):
        duration = self.controller.duration_ms()
        cuts = [time for time in bar.main_track_cuts(self.wizard.project) if 0 < time < duration]
        return cuts, (bar.from_cuts(cuts, duration) if cuts else [])

    # ---- the sources
    def choose(self, mode):
        """A source tab: the local ones make their chapters at once (a preview); AI waits for its button."""
        self.mode = mode
        self.source_buttons[mode].setChecked(True)
        self.message = ''
        if mode == 'markers':
            rows = self._markers()
            if rows:
                self.wizard.set_pending_chapters(plan.renumber(rows), '从时间轴标记生成章节', source='markers')
                self.message = tr('从时间轴标记得到 {count} 章，标记名作标题。在稿子里看看，「采用」才写进工程。',
                                  count=len(rows))
            else:
                self.message = tr('时间轴上还没有标记：在时间轴上把播放头放好按 M 加标记，再回来点这里。')
        elif mode == 'cuts':
            cuts, rows = self._cuts()
            if len(rows) >= 2:
                self.wizard.set_pending_chapters(rows, '按主轨切点生成章节', source='cuts')
                self.message = tr('主轨有 {cuts} 处切点，得到 {count} 章。「采用」才写进工程。', cuts=len(cuts), count=len(rows))
            else:
                self.message = tr('主轨只有一段，没有切点可用。')
        elif mode == 'even':
            self.make_even()
            return
        elif mode == 'content':
            self.make_content()
            return
        self.refresh()

    def make_even(self):
        rows = plan.even_chapters(self.controller.duration_ms(), self.count.value(), self.wizard.cues)
        if not rows:
            self.message = tr('片子是空的，没法分。')
        else:
            self.wizard.set_pending_chapters(rows, '均分章节', source='even')
            self.message = (tr('均分成 {count} 章，每个分界挪到最近的句子开头。「采用」才写进工程。', count=len(rows))
                            if self.wizard.cues else tr('均分成 {count} 章。「采用」才写进工程。', count=len(rows)))
        self.refresh()

    # ---- 本机分析
    def make_content(self):
        """The chapters of the chosen level as a preview; the first time the captions are read for it."""
        if self.content is None:
            self._read_content()
        else:
            rows = content.chapters_of(self.content, self.level.currentData(), self.controller.duration_ms())
            if len(rows) < 2:
                self.wizard.set_pending_chapters(None, '')
                self.message = tr('没有找到能分章的地方。换「细分」，或者用别的办法分。')
            else:
                self.wizard.set_pending_chapters(rows, '按内容分章', source='content')
                self.message = self._content_line(len(rows))
        self.refresh()

    def _content_line(self, count):
        if not content.in_chinese(self.content):
            return tr('字幕多数不是中文：只按停顿和用词分成 {count} 章，标题要自己写。「采用」才写进工程。', count=count)
        text = tr('读了 {lines} 句字幕，分成 {count} 章，找到 {moments} 个重点。这是按规则判断的，先在稿子里核对，「采用」才写进工程。',
                  lines=len(self.content.cues), count=count, moments=len(self.moments.rows))
        if content.poorly_read(self.content):
            text += ' ' + tr('多数句子规则看不懂，重点会有遗漏。')
        elif content.without_names(self.content):
            text += ' ' + tr('这个工程没有选词库，认不出角色和装备的名字，标题会笼统一些。')
        return text

    def _read_content(self):
        if self._content_job is not None or not self.wizard.cues:
            return
        try:
            source = content.source_of(self.wizard.project, self.wizard.cues)
        except Exception as exc:  # noqa: BLE001 - said in the window; the other sources still work
            self.message = tr('没有分析成：{error}', error=error_text(exc))
            return
        self._content_job = BackgroundJob(self, lambda _cancelled, _report: content.analyze(source), self._content_read,
                                  name='chapter-wizard-content')

    def _content_read(self, kind, value):
        self._content_job = None
        if kind == 'cancelled':
            return                              # the wizard is closing
        if kind == 'failed':
            self.message = tr('没有分析成：{error}', error=error_text(value))
        else:
            self.content = value
            self.moments.set_moments(content.moments(value) if content.in_chinese(value) else ())
            self._fill_level()
            if self.mode == 'content':          # another source clicked meanwhile keeps its preview
                self.make_content()
                return
        self.refresh()

    def _fill_level(self):
        duration = self.controller.duration_ms()
        self.level.clear()
        for key, label in content.LEVELS:
            self.level.addItem(tr('{name}（{count} 章）', name=tr(label), count=len(content.chapters_of(self.content, key, duration))), key)
        self.level.setCurrentIndex(self.level.findData(content.first_level(self.content)))

    def act(self):
        if self.mode == 'ai':
            if self._job is None and text_ai_missing():
                open_ai_settings(self.wizard.page, self.refresh)
            else:
                self.run_ai()
        elif self.mode in ('content', 'markers', 'cuts'):
            self.choose(self.mode)
        elif self.mode == 'even':
            self.make_even()
        else:
            head = self.controller.playhead_ms()
            before = len(self.wizard.chapters())
            self.wizard.edit_chapters(lambda rows: plan.split_at(rows, head, self.controller.duration_ms()), '在播放头分章')
            if len(self.wizard.chapters()) == before:
                self.message = tr('播放头离片头片尾或分界太近，挪开一点再分。')
                self.refresh()

    def drop(self):
        self.wizard.set_pending_chapters(None, '')
        self.message = tr('没有用这组章节。')
        self.refresh()

    # ---- AI 分章
    def run_ai(self):
        if self._job is not None:
            self._job.cancel()
            return
        if not self.wizard.cues:
            self.refresh()
            return
        from ..caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
        settings = GLOBAL_PROVIDER_REGISTRY.settings()
        if text_ai_missing():
            self.refresh()
            return
        cues, duration = list(self.wizard.cues), self.controller.duration_ms()
        target, style, extra = self.target.currentData(), self.style.currentData(), self.extra.text().strip()
        names = dict(self.wizard.speakers)
        make = self.make_provider

        def work(cancelled, report):
            return plan.plan_chapters(cues, make(settings), duration_ms=duration, target=target, style=style,
                                      extra=extra, speaker_name=lambda sid: names.get(sid, sid),
                                      progress=lambda index, count: report((index, count)), cancel_check=cancelled)

        self.progress = (0, 0)
        self._job = BackgroundJob(self, work, self._finished, on_progress=self._progressed, name='chapter-wizard-ai-plan')
        self.refresh()

    def _progressed(self, value):
        self.progress = value
        self.refresh()

    def _finished(self, kind, value):
        self._job = None
        if kind == 'cancelled':
            self.outcome, self.message = '', tr('已取消。')
        elif kind == 'failed':
            if isinstance(value, plan.PlanError):
                from ..media.link_download import redact
                self.message = tr(value.template, **{key: redact(str(item))[:200] for key, item in value.values.items()})
            else:
                self.message = tr('AI 没有分成：{error}', error=error_text(value))
            self.outcome = 'failed'
        else:
            self.result, self.outcome = value, 'done'
            self.kept.clear()
            self.wizard.set_pending_chapters(value.chapters, 'AI 分章', ai_titles={row['id'] for row in value.chapters},
                                             source='ai')
            return
        self.refresh()

    def closing(self):
        for job in (self._job, self._content_job):
            if job is not None:
                job.cancel()

    # ---- edits from the right column
    def _strip_dragged(self, rows):
        if self.wizard.pending_chapters is not None:
            self.wizard.drag_pending(chapters=rows)
        else:
            self.controller.preview(dict(self.controller.stored(), chapters=rows))

    def _strip_released(self, rows):
        starts = [int(cue.start_ms) for cue in self.wizard.cues]
        if starts:                                      # a boundary lands on a sentence start, as in the manuscript
            window = max(1500, self.controller.duration_ms() // 200)
            for index in range(len(rows) - 1):
                ms = plan.snap(rows[index]['end_ms'], starts, window)
                if rows[index]['start_ms'] + plan.MIN_CHAPTER_MS <= ms <= rows[index + 1]['end_ms'] - plan.MIN_CHAPTER_MS:
                    rows[index]['end_ms'] = rows[index + 1]['start_ms'] = ms
        self.wizard.edit_chapters(lambda _rows: rows, '拖动章节边界')

    def _retitled(self, index, text):
        rows = self.wizard.chapters()
        if 0 <= index < len(rows):
            self.wizard.ai_titles.discard(rows[index]['id'])
            self.wizard.pending_ai_titles.discard(rows[index]['id'])
        self.wizard.edit_chapters(lambda rows: plan.retitle(rows, index, text), '改章节标题')

    def _scroll_to(self, index):
        self.manuscript.scroll_to_chapter(index)
        rows = self.wizard.chapters()
        if 0 <= index < len(rows):
            self.wizard.seek(rows[index]['start_ms'])

    def _note_answer(self, note, join):
        rows = self.wizard.chapters()
        if join:
            self.wizard.edit_chapters(lambda rows: plan.join(rows, note.index, note.into), '并入相邻章')
        elif 0 <= note.index < len(rows):
            self.kept.add(rows[note.index]['id'])
            self.refresh()

    # ---- showing
    def entered(self):
        pass

    def info(self) -> str:
        if self.wizard.pending_chapters is not None:
            return tr('预览中：{what}，{count} 章，还没写进工程。', what=tr(self.wizard.pending_label),
                      count=len(self.wizard.pending_chapters))
        return tr('改分界、改标题马上写进工程，每一步都能撤销；整套生成的章节先预览，点「采用」才写入。')

    def _line(self) -> str:
        wizard = self.wizard
        if self.mode == 'content' and self._content_job is not None:
            return tr('正在这台电脑上读字幕…')
        if self.mode != 'ai':
            if self.message:
                return self.message
            return {'content': tr('在这台电脑上按规则读字幕，分章并列出重点；不用 AI，不联网。'),
                    'markers': tr('每个时间轴标记开始一章，标记名作标题。'),
                    'cuts': tr('主轨每一段剪辑作一章。'),
                    'even': tr('把全片分成几章一样长的。'),
                    'manual': tr('在稿子里两句之间点一下就分出一章；没有字幕时把播放头放到位置，点「在播放头分章」。')}[self.mode]
        if not wizard.cues:
            return tr('这个工程没有字幕，AI 没法读。用时间轴标记、主轨切点或均分来分章。')
        if self._job is not None:
            index, count = self.progress
            return (tr('AI 正在读字幕：第 {index}/{count} 段…', index=min(index + 1, count), count=count) if count
                    else tr('AI 正在读字幕…'))
        # The previewed chapters are the last AI run's (not a source clicked since, not an earlier run's).
        if self.outcome == 'done' and wizard.pending_source == 'ai' and wizard.pending_chapters is not None:
            text = tr('读了 {lines} 句字幕，分成 {count} 章，用时 {seconds} 秒。标题和分界都能直接改，「采用」才写进工程。',
                      lines=self.result.lines, count=len(wizard.pending_chapters), seconds=round(self.result.seconds))
            if self.result.problems:
                text += ' ' + tr('有 {count} 段没读成：{first}', count=len(self.result.problems),
                                 first=self.result.problems[0][:80])
            return text
        if self._missing:
            return tr('还没有设置文字 AI 的 API Key：在「设置 → AI 服务」里填写（字幕校对 / 润色用的那个），填好回来再点。'
                      '不用 AI 也行：本机分析、时间轴标记、主轨切点、均分、手动。')
        if self.message:
            return self.message
        return tr('AI 读全片 {count} 句字幕，按话题分章，起标题和一句话摘要；结果先在稿子里预览。', count=len(wizard.cues))

    def refresh(self):
        wizard, controller = self.wizard, self.controller
        rows = wizard.chapters()
        duration = controller.duration_ms()
        pending = wizard.pending_chapters is not None
        self._missing = bool(wizard.cues) and self.mode == 'ai' and text_ai_missing()
        from ..timeline.studio_edit_sequence import sequence_of
        markers = [marker for marker in sequence_of(wizard.project).markers if 0 <= int(marker.time_ms) < duration]
        cuts, _cut_rows = self._cuts()
        bind_text(self.source_buttons['markers'], '时间轴标记 {count} 个', count=len(markers))
        bind_text(self.source_buttons['cuts'], '主轨切点 {count} 处', count=len(cuts))
        for key in ('ai', 'content'):
            self.source_buttons[key].setEnabled(bool(wizard.cues))
        self.status.setText(self._line())
        ai = self.mode == 'ai'
        self.extra.setVisible(ai and bool(wizard.cues) and self._job is None)
        self.count.setVisible(self.mode == 'even')
        found = self.mode == 'content' and self.content is not None
        self.target.setVisible(not found)
        self.level.setVisible(found)
        self.target.setEnabled(ai)
        self.style.setEnabled(ai)
        if ai:
            self.action.setEnabled(True)
            if not wizard.cues:
                self.action.setVisible(False)
            else:
                self.action.setVisible(True)
                if self._job is not None:
                    bind_text(self.action, '取消')
                elif self._missing:
                    bind_text(self.action, '去设置')
                elif self.outcome or self.result is not None:
                    bind_text(self.action, '重新分章')
                else:
                    bind_text(self.action, '开始 AI 分章')
        else:
            self.action.setVisible(True)
            self.action.setEnabled(self.mode != 'content' or self._content_job is None)
            bind_text(self.action, {'content': '按内容分章', 'markers': '从标记生成', 'cuts': '按切点生成', 'even': '均分',
                                    'manual': '在播放头分章'}[self.mode])
        self.adopt_button.setVisible(pending)
        self.drop_button.setVisible(pending)
        ai_titles = wizard.pending_ai_titles if pending else wizard.ai_titles
        self.manuscript.set_data(wizard.cues, rows, playhead_ms=wizard.time_ms, ai_titles=ai_titles)
        current = plan.chapter_at(rows, wizard.time_ms)
        self.strip.set_state(rows, duration, wizard.time_ms, current)
        for index, label in enumerate(self.ticks):
            label.setText(plan.clock(duration * index / 4))
        if 0 <= current < len(rows):
            bind_text(self.where, '画面停在 {time}（第 {n} 章）；点稿子里任何一句，画面跳过去', time=plan.clock(wizard.time_ms),
                      n=current + 1)
        else:
            bind_text(self.where, '画面停在 {time}；点稿子里任何一句，画面跳过去', time=plan.clock(wizard.time_ms))
        stats = plan.numbers(rows)
        for (value, caption), (number, words) in zip(self.numbers, (
                (str(stats['count']), tr('章')), (plan.clock(stats['average_ms']), tr('平均每章')),
                (plan.clock(stats['shortest_ms']), tr('最短（{name}）', name=stats['shortest']) if rows else tr('最短')))):
            value.setText(number)
            caption.setText(words)
        self._fit_top()
        self._show_notes(rows)
        self.moments.setVisible(found and bool(self.moments.rows))
        self.moments.set_time(wizard.time_ms)
        self.no_captions.setVisible(not found)
        self.preview.update()

    def _show_notes(self, rows):
        while self.notes_box.count():
            item = self.notes_box.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        shown = [note for note in plan.notes(rows) if rows[note.index]['id'] not in self.kept][:NOTES_SHOWN]
        for note in shown:
            card = QFrame()
            card.setObjectName('cwWarn')
            column = QVBoxLayout(card)
            column.setContentsMargins(12, 8, 12, 8)
            column.setSpacing(6)
            text = QLabel(tr('提醒') + '　' + tr(note.template, **note.arguments))
            text.setObjectName('cwNote')
            text.setWordWrap(True)
            column.addWidget(text)
            buttons = QHBoxLayout()
            if note.kind == 'short':
                buttons.addWidget(small_button('并入', lambda _c=False, found=note: self._note_answer(found, True)))
            buttons.addWidget(small_button('保留', lambda _c=False, found=note: self._note_answer(found, False)))
            buttons.addStretch(1)
            column.addLayout(buttons)
            self.notes_box.addWidget(card)
