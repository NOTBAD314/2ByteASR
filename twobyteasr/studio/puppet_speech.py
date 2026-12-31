"""「跟着说话」 on the 「木偶」 card: the puppet opens its mouth, nods and sways with the subtitles of one speaker.

``toggle(page)`` switches it on, with the settings it was last made with on this clip or the usual ones, or off;
``spoken(session)`` is what the record says of it. ``section(card)`` makes the widget with everything that can be chosen,
for a puppet of one picture; whoever has the card puts it somewhere and may call its ``refresh()``, which is cheap. It
also looks after the session's ``changed`` and the undo stack itself. A character has one line of it on her card
(``SpeechLine``), which goes by the same functions.

What is chosen here is written only with 「生成」. The subtitles are read on the GUI thread (``speech_motion.snapshot``),
how loud it is and the keys are worked out on a thread that holds neither the page nor the project, and a timer fetches
the result: one undo step 「木偶跟着说话」. The session's ``changed`` is emitted when that begins and when it is over. Cancelled, the page closed or another project opened in it: nothing is written.
The clip moved, trimmed or given another puppet meanwhile: nothing is written, and the page says so. Other changes of
the record meanwhile stay: only the speech's channels are written, into the record as it is then.
"""
from __future__ import annotations

import logging
import threading
from contextlib import nullcontext
from types import SimpleNamespace

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget, QWidgetAction

from ..design.soft_widgets import soft_label
from ..i18n import bind_text, current_language, tr, user_text
from ..playback.puppet_layer import KEY
from ..timeline.ai_review import Locked
from . import puppet_card_widgets as pw, puppet_stage_widgets as sw
from .shape_card_widgets import Toggle

_log = logging.getLogger(__name__)

_RUNNING = '_puppet_speaking'
_LAST = '_puppet_speech_last'       # on the page: {clip id: (speaker, settings)} it was last made with
_LOOK_MS = 30
SWITCHES = {'mouth': '嘴', 'head': '头', 'body': '身体'}
LEVELS = {'小': .35, '中': .6, '大': .9}
ABOUT = '按字幕和音量估算，不是精确对口型。'
NO_MOUTH = '这个木偶没有单独的嘴，说话时会整体轻轻跳动。'
STALE = '字幕或片段改动过，重新生成一次才对得上。'
NOBODY = '「{name}」在这段时间里没有字幕。换一个说话人，或先识别语音。'
NOTHING_SAID = '这段时间里没有字幕。先识别语音或写好字幕，再回来生成。'
CLIP_CHANGED = '片段在这期间改动过，请再生成一次'


class Word(pw.Text):
    """A word in the card's own face, as wide as it is."""

    def __init__(self, words, size=12):
        self.points = size
        super().__init__(words, 'sec' if size > 12 else 'head')

    def _font(self):
        return pw.ui_font(self.points, True)


# ---------------------------------------------------------------- what is chosen, on and off
def spoken(session) -> dict | None:
    """What the chosen clip's record says of its speech (``speech_motion.with_speech``); None when it does not speak."""
    found = (session.record() or {}).get('speech')
    return found if isinstance(found, dict) else None


def busy(page) -> bool:
    """Whether the keys are being made right now."""
    return bool(getattr(page, _RUNNING, False))


def chosen(session) -> tuple[str, dict]:
    """(speaker, settings) the next making goes by: those of the speech that is there, else the ones this clip had last,
    else the usual ones."""
    from ..puppet import speech_motion
    speech, clip = spoken(session), session.clip()
    if speech is not None:
        speaker, settings = speech.get('speaker'), speech.get('settings')
    else:
        speaker, settings = getattr(session.page, _LAST, {}).get(clip.id if clip is not None else None, (None, None))
    return (speaker if isinstance(speaker, str) else speech_motion.EVERYBODY,
            {**speech_motion.DEFAULTS, **(settings if isinstance(settings, dict) else {})})


def remember(session, speaker: str, settings: dict) -> None:
    """The clip speaks like this when it is switched on next."""
    clip = session.clip()
    if clip is not None:
        session.page.__dict__.setdefault(_LAST, {})[clip.id] = speaker, dict(settings)


def generate(session, speaker: str, settings: dict, write=nullcontext) -> bool:
    """Make the keys from the subtitles as they are now, on a thread, one at a time on a page. False when it did not
    begin; why not is said to the user. ``write``: as for ``puppet_import.import_file``."""
    from ..puppet import speech_motion
    from . import puppet_bake as bake
    page, clip, document = session.page, session.clip(), session.document()
    if clip is None or document is None or busy(page):
        return False
    refused = bake._refused(page.project, bake._located(page.project, clip.id)[0])
    if refused:
        session.say(refused, **bake._folder(refused))
        return False
    try:
        if not (settings['mouth'] or settings['head'] or settings['body']):
            raise speech_motion.SpeechError('nothing')
        heard = speech_motion.snapshot(page.project, clip, speaker)
    except speech_motion.SpeechError as error:
        session.say(str(error))
        return False
    remember(session, speaker, settings)
    _Speaking(session, clip, document, heard, dict(settings), write)
    return True


def wipe(session) -> bool:
    """Take the keys away again: one undo step."""
    from ..puppet import speech_motion
    clip = session.clip()
    if clip is None:
        return False
    if spoken(session) is not None:
        remember(session, *chosen(session))
    return session.edit(tr('清掉木偶的说话动作'), lambda document, record: (document, speech_motion.without_speech(record, clip)))


def toggle(page) -> bool:
    """「跟着说话」 of the chosen clip on, or off. On takes a moment: ``session.changed`` tells. False: nothing was done."""
    from . import puppet_session
    session = puppet_session.of(page)
    session.refresh()
    if busy(page):
        return False
    return wipe(session) if spoken(session) is not None else generate(session, *chosen(session))


def section(card) -> QWidget:
    """The section for a ``PuppetCard`` whose ``session`` is there already."""
    return SpeechSection(card)


class _Speech(QWidget):
    """What the section and the line have in common: what is chosen, what there is to choose, and when to look again."""

    def __init__(self, session):
        super().__init__()
        self.session, self.page = session, session.page
        self.speaker, self.settings = '', {}
        self.people, self.parts = [], []
        self._clip_id = self._seen = self._speech = None

    def _look_after(self):
        """Called when the widget is made: from now on it follows the session and the subtitles."""
        # Subtitles change without a word from the session; looked at once typing and undoing rest.
        self._soon = QTimer(self, interval=250, singleShot=True)
        self._soon.timeout.connect(lambda: self.refresh(subtitles=True))
        stack_of_undo = self.page.undo_stack
        getattr(stack_of_undo, 'captionsIndexChanged', stack_of_undo.indexChanged).connect(self._subtitles_may_differ)
        self.session.changed.connect(self.refresh)
        self.refresh()

    def _subtitles_may_differ(self, *_):
        if self._clip_id is not None:
            self._soon.start()

    def _begin(self, speech):
        """The clip was chosen anew, the speech generated or undone: what is chosen starts from this."""
        from ..puppet import speech_motion
        made = speech.get('settings') if speech else None
        self.speaker = speech['speaker'] if speech and isinstance(speech.get('speaker'), str) else speech_motion.EVERYBODY
        self.settings = {**speech_motion.DEFAULTS, **(made if isinstance(made, dict) else {})}

    def _facts(self, subtitles) -> SimpleNamespace | None:
        """What there is to show; None when it is as it was, and without a clip (then ``_clip_id`` is None)."""
        session = self.session
        clip, document, record = session.clip(), session.document(), session.record()
        if clip is None or document is None:
            self._clip_id = self._seen = None
            self.setEnabled(False)
            return None
        self.setEnabled(True)
        if not subtitles and self._seen == self._state(clip, document, record):
            return None
        from ..puppet import speech_motion
        speech = spoken(session)
        if clip.id != self._clip_id or speech != self._speech:
            self._clip_id, self._speech = clip.id, speech
            self._begin(speech)
        self.people = speech_motion.speakers(self.page.project, clip)
        said = {person: count for person, _name, count in self.people}
        silent = not (said.get(self.speaker, 0) if self.speaker else sum(said.values()))
        moves, parts = speech_motion.moves(document), speech_motion.head_parts(document)
        whole = not any(moves.values())
        self.parts = parts if whole else []
        if self.settings['head_part'] not in [part for part, _name in parts]:
            # A name that says so is taken for the head; else the user says which.
            likely = whole and parts and ('头' in parts[0][1] or '頭' in parts[0][1] or 'head' in parts[0][1].lower())
            self.settings['head_part'] = parts[0][0] if likely else ''
        self._seen = self._state(clip, document, record)
        can = {name: bool(moves[name]) or whole and (name == 'body' or name == 'head' and bool(parts)) for name in SWITCHES}
        return SimpleNamespace(speech=speech, silent=silent, whole=whole, can=can, editable=session.editable(), busy=busy(self.page),
                               stale=speech is not None and speech_motion.changed(self.page.project, clip, record))

    def _state(self, clip, document, record):
        return (clip.id, document, record, _moments(clip), self.session.editable(), busy(self.page),
                current_language(), self.speaker, dict(self.settings))

    def _called(self, speaker) -> str:
        if not speaker:
            return tr('所有人')
        return next((name for person, name, _count in self.people if person == speaker), speaker)

    # ---------------------------------------------------------------- choosing
    def _choose(self, **values):
        self.settings.update(values)
        self.refresh()

    def _take(self, speaker):
        self.speaker = speaker
        self.refresh()

    def _menu(self, box, rows, chosen, take):
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(box)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._entries(menu, rows, chosen, take)
        return menu

    @staticmethod
    def _entries(menu, rows, chosen, take):
        for value, name in rows:
            action = menu.addAction(str(name).replace('&', '&&') if value else name, lambda value=value: take(value))
            if value:
                user_text(action)
            action.setCheckable(True)
            action.setChecked(value == chosen)

    def speaker_menu(self):
        rows = [(person, f'{name}（{count}）' if count else name) for person, name, count in self.people]
        return self._menu(self.who, [('', tr('所有人')), *rows], self.speaker, self._take)

    def _head_rows(self):
        return [('', tr('不点头')), *((part, name or tr('弯曲钉')) for part, name in self.parts)]

    @staticmethod
    def _open(box, menu):
        box.show_words(box.words, opened=True)
        menu.aboutToHide.connect(lambda: box.show_words(box.words, opened=False))
        menu.setMinimumWidth(box.width())
        menu.popup(box.mapToGlobal(box.rect().bottomLeft()))


class SpeechSection(_Speech):
    """All of it under each other: for a puppet of one picture."""

    def __init__(self, card):
        super().__init__(card.session)
        self.setObjectName('videoPuppetSpeech')
        stack = QVBoxLayout(self)
        stack.setContentsMargins(0, 12, 0, 0)
        stack.setSpacing(0)
        self.title = Word('跟着说话', 13)
        stack.addWidget(self.title)
        stack.addSpacing(4)

        def row(words, widget):
            holder = QWidget()
            inside = QHBoxLayout(holder)
            inside.setContentsMargins(0, 2, 0, 2)
            inside.setSpacing(10)
            inside.addWidget(pw.Label(words))
            inside.addWidget(widget, 1)
            holder.setFixedHeight(33)
            stack.addWidget(holder)
            return holder
        self.who = pw.SwayBox(None, '跟着谁的字幕', 27)
        self.who.setObjectName('video_puppet_speaker')
        self.who.clicked.connect(lambda: self._open(self.who, self.speaker_menu()))
        row('说话人', self.who)
        self.strength = pw.NumberLine(None, '幅度', pw.Scale(0, 100, unit='%'))
        self.strength.setObjectName('video_puppet_speech_strength')
        self.strength.let_go.connect(lambda: self._choose(strength=self.strength.value() / 100))
        stack.addWidget(self.strength)
        self.toggles, line = {}, QHBoxLayout()
        line.setContentsMargins(0, 4, 0, 4)
        line.setSpacing(7)
        for name, words in SWITCHES.items():
            toggle = self.toggles[name] = Toggle(scale=.8)
            toggle.setObjectName(f'video_puppet_speech_{name}')
            bind_text(toggle, words, property='accessibleName')
            toggle.clicked.connect(lambda on, name=name: self._choose(**{name: bool(on)}))
            line.addWidget(toggle)
            line.addWidget(Word(words))
            line.addSpacing(9)
        line.addStretch(1)
        stack.addLayout(line)
        self.head = pw.SwayBox(None, '点头时转动哪个部位', 27)
        self.head.setObjectName('video_puppet_speech_head_part')
        self.head.clicked.connect(lambda: self._open(self.head, self.head_menu()))
        self.head_row = row('头部', self.head)
        self.note = soft_label(ABOUT)
        self.note.setContentsMargins(0, 2, 0, 2)
        stack.addWidget(self.note)
        self.warning = soft_label(STALE)
        self.warning.setContentsMargins(0, 2, 0, 2)
        stack.addWidget(self.warning)
        buttons = QHBoxLayout()
        buttons.setContentsMargins(0, 5, 0, 0)
        buttons.setSpacing(8)
        self.make = pw.IconFlat(None, '生成', 'fa5s.comment-dots')
        self.make.setObjectName('video_puppet_speech_make')
        self.make.clicked.connect(self.generate)
        self.clear = pw.IconFlat(None, '清掉', None, '去掉生成的说话动作')
        self.clear.setObjectName('video_puppet_speech_clear')
        self.clear.clicked.connect(self.wipe)
        buttons.addWidget(self.make)
        buttons.addWidget(self.clear)
        stack.addLayout(buttons)
        self._look_after()

    # ---------------------------------------------------------------- showing
    def refresh(self, *, subtitles=False):
        """What the session says now. Costs nothing while only the playhead moves; ``subtitles``: read them again."""
        facts = self._facts(subtitles)
        if facts is None:
            return
        self.who.show_words(self._called(self.speaker))
        self.strength.show_value(self.settings['strength'] * 100)
        for name, toggle in self.toggles.items():
            toggle.setChecked(facts.can[name] and bool(self.settings[name]))
            toggle.setEnabled(facts.editable and facts.can[name])
        self.head_row.setVisible(facts.whole and bool(self.parts) and bool(self.settings['head']))
        self.head.show_words(dict(self.parts).get(self.settings['head_part']) or tr('不点头'))
        for widget in (self.who, self.strength, self.head):
            widget.setEnabled(facts.editable)
        bind_text(self.note, NO_MOUTH if facts.whole else ABOUT)
        if facts.silent and self.speaker:
            bind_text(self.warning, NOBODY, name=self._called(self.speaker))
        else:
            bind_text(self.warning, NOTHING_SAID if facts.silent else STALE)
        self.warning.setVisible(facts.silent or facts.stale)
        bind_text(self.make, '重新生成' if facts.speech is not None else '生成', property='words')
        self.make.setEnabled(facts.editable and not facts.busy and not facts.silent)
        self.clear.setEnabled(facts.editable and not facts.busy and facts.speech is not None)

    def head_menu(self):
        return self._menu(self.head, self._head_rows(), self.settings['head_part'], lambda part: self._choose(head_part=part))

    # ---------------------------------------------------------------- writing
    def generate(self):
        generate(self.session, self.speaker, self.settings)

    def wipe(self):
        wipe(self.session)


class SpeechLine(_Speech):
    """One line of it, for a character: on or off, with whom, how strong, and again when the subtitles have changed. What is
    chosen while she speaks is made at once; the rest is behind 「…」."""

    def __init__(self, session):
        super().__init__(session)
        self.setObjectName('videoPuppetSpeech')
        self._again = False                                     # something was chosen that is not made yet
        self.setFixedHeight(33)
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 3, 0, 0)
        line.setSpacing(7)
        self.switch = Toggle(scale=.8)
        self.switch.setObjectName('video_puppet_speech_switch')
        bind_text(self.switch, '跟着说话', property='accessibleName')
        bind_text(self.switch, ABOUT, property='toolTip')
        self.switch.clicked.connect(self._switched)
        self.who = sw.FitBox('跟着谁的字幕', 27, 118)
        self.who.setObjectName('video_puppet_speaker')
        self.who.clicked.connect(lambda: self._open(self.who, self.speaker_menu()))
        self.strength = sw.FitBox('幅度', 27, 118)
        self.strength.setObjectName('video_puppet_speech_strength')
        self.strength.clicked.connect(lambda: self._open(self.strength, self.strength_menu()))
        self.make = sw.GlyphButton('fa5s.redo', '按现在的字幕重新生成', size=12, across=26)
        self.make.setObjectName('video_puppet_speech_make')
        self.make.clicked.connect(lambda: self._make())
        self.more = sw.GlyphButton('fa5s.ellipsis-h', '嘴、头、身体分别开关', size=12, across=26)
        self.more.setObjectName('video_puppet_speech_more')
        self.more.clicked.connect(lambda: self.more_menu().popup(self.more.mapToGlobal(self.more.rect().bottomLeft())))
        for widget in (self.switch, Word(tr('跟着说话{label}', label=''), 13), self.who, self.strength):     # a short word
            line.addWidget(widget)
        line.addStretch(1)
        line.addWidget(self.make)
        line.addWidget(self.more)
        self._look_after()

    def _begin(self, speech):
        if not self._again:
            self.speaker, self.settings = chosen(self.session)

    def refresh(self, *, subtitles=False):
        facts = self._facts(subtitles)
        if facts is not None:
            self.switch.setChecked(facts.speech is not None or facts.busy)
            self.switch.setEnabled(facts.editable and not facts.busy)
            self.who.show_words(self._called(self.speaker))
            level = round(self.settings['strength'], 2)
            name = next((name for name, value in LEVELS.items() if value == level), None)
            self.strength.show_words(tr('幅度 {level}', level=sw.said(name) if name else f'{round(level * 100)}%'))
            for widget in (self.who, self.strength, self.more):
                widget.setEnabled(facts.editable)
            self.make.setEnabled(facts.editable and not facts.busy and facts.speech is not None)
            self.make.set_dot(facts.stale)
            self.make.tell(STALE if facts.stale else '按现在的字幕重新生成')
        if self._again and self._clip_id is not None and not busy(self.page):
            self._make()

    def _switched(self, on):
        self._again = False
        if not (generate(self.session, self.speaker, self.settings) if on else wipe(self.session)):
            self._seen = None                                   # it stands as it stood
            self.refresh()

    def _make(self):
        """The speech with what is chosen; when nothing comes of it what is there is chosen again."""
        self._again = False
        if not generate(self.session, self.speaker, self.settings):
            self._clip_id = self._seen = None
            self.refresh()

    def _decide(self, **values):
        if 'speaker' in values:
            self.speaker = values.pop('speaker')
        self.settings.update(values)
        remember(self.session, self.speaker, self.settings)
        self._again = spoken(self.session) is not None or busy(self.page)
        self.refresh()

    _choose = _decide

    def _take(self, speaker):
        self._decide(speaker=speaker)

    def strength_menu(self):
        """Three steps, and the exact number on a slider below them."""
        menu = self._menu(self.strength, [(value, sw.said(name)) for name, value in LEVELS.items()], round(self.settings['strength'], 2),
                          lambda value: self._decide(strength=value))
        menu.addSeparator()
        exact = pw.NumberLine(None, '幅度', pw.Scale(0, 100, unit='%'))
        exact.setMinimumWidth(230)
        exact.layout().setContentsMargins(12, 0, 10, 0)
        exact.setFixedHeight(34)
        exact.show_value(self.settings['strength'] * 100)
        exact.let_go.connect(lambda: self._decide(strength=exact.value() / 100))
        action = QWidgetAction(menu)
        action.setDefaultWidget(exact)
        menu.addAction(action)
        menu.exact = exact
        return menu

    def more_menu(self):
        from ..design.studio_theme import create_studio_menu
        menu = create_studio_menu(self.more)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._seen = None
        facts = self._facts(True)
        for name, words in SWITCHES.items():
            action = menu.addAction(tr(words), lambda name=name: self._decide(**{name: not self.settings[name]}))
            action.setCheckable(True)
            action.setChecked(facts.can[name] and bool(self.settings[name]))
            action.setEnabled(facts.can[name])
        if self.parts and self.settings['head']:
            inner = create_studio_menu(menu)
            inner.setTitle(tr('点头时转动哪个部位'))
            self._entries(inner, self._head_rows(), self.settings['head_part'], lambda part: self._decide(head_part=part))
            menu.addMenu(inner)
        menu.addSeparator()
        menu.addAction(tr(NO_MOUTH if facts.whole else ABOUT)).setEnabled(False)
        return menu


def _moments(clip) -> tuple:
    return clip.timeline_in_ms, clip.timeline_out_ms, clip.source_in_ms, clip.source_out_ms, clip.playback_rate


def _work(document, heard, settings, stopped, outcome) -> None:
    """The thread. ``outcome`` gets 'keys', or 'failed'."""
    from ..puppet import speech_motion
    try:
        loud = speech_motion.loudness(heard, stopped.is_set)
        if not stopped.is_set():
            outcome['keys'] = speech_motion.speech_keys(heard.words, loud, document, {**settings, 'rate': heard.rate})
    except InterruptedError:
        pass
    except Exception:
        _log.exception('making a puppet speak failed')
        outcome['failed'] = True


class _Speaking(QObject):
    """One making: the thread, the progress window that shows itself when it takes long, and the undo step."""

    def __init__(self, session, clip, document, heard, settings, write=nullcontext):
        page = session.page
        super().__init__(page)
        from ..app.busy_dialog import BusyDialog
        self.session, self.page, self.project = session, page, page.project
        self.clip_id, self.heard, self.settings, self.write = clip.id, heard, settings, write
        self.before = self._stands(clip)
        setattr(page, _RUNNING, True)
        self.stopped, self.outcome = threading.Event(), {}
        stopped = self.stopped                              # not ``self``: the page's end is this object's too
        self.with_page = page.destroyed.connect(lambda *_: stopped.set())
        self.progress = BusyDialog(tr('正在让木偶跟着说话'), tr('取消'), 0, 0, page)
        self.progress.setWindowModality(Qt.WindowModality.NonModal)
        self.progress.setMinimumDuration(500)
        self.progress.canceled.connect(self._end)
        self.timer = QTimer(self, interval=_LOOK_MS)
        self.timer.timeout.connect(self._look)
        self.worker = threading.Thread(target=_work, name='puppet-speech', daemon=True,
                                       args=(document, heard, settings, self.stopped, self.outcome))
        self.worker.start()
        self.timer.start()
        session.changed.emit()                              # the buttons may not be pressed now

    @staticmethod
    def _stands(clip):
        """What the keys were made for: which puppet, and which of its moments are where."""
        return ((clip.effects or {}).get(KEY) or {}).get('doc'), _moments(clip)

    def _look(self):
        if self.page.project is not self.project or getattr(self.page, '_close_requested', False):
            self._end()
        elif not self.worker.is_alive():
            self._end()
            self._finish()

    def _end(self):
        self.stopped.set()
        self.timer.stop()
        QObject.disconnect(self.with_page)                  # the page lives on
        self.progress.close()
        self.progress.deleteLater()
        self.deleteLater()
        setattr(self.page, _RUNNING, False)
        if self.page.project is self.project:
            self.session.changed.emit()                     # the buttons may be pressed again

    def _finish(self):
        from ..puppet import speech_motion
        from ..puppet.clip_binding import binding
        from . import puppet_bake as bake
        from .puppet_commands import LOCKED, set_puppet_command
        if 'keys' not in self.outcome:
            self.session.say(bake.DEFECT)
            return
        track, clip = bake._located(self.project, self.clip_id)
        refused = CLIP_CHANGED if clip is None or self._stands(clip) != self.before else bake._refused(self.project, track)
        if refused:
            self.session.say(refused)
            return
        try:
            record = speech_motion.with_speech(binding(clip.effects), self.heard, self.outcome['keys'], self.settings)
        except speech_motion.SpeechError as error:
            self.session.say(str(error))
            return
        try:
            with self.write():
                self.page.undo_stack.push(set_puppet_command(self.project, track.id, clip.id, record, tr('木偶跟着说话')))
        except Locked:
            self.session.say(LOCKED)
            return
        self.page._sync_video_compositor(int(self.page.timeline.playhead_ms))
        self.session.refresh()
