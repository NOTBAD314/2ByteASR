"""What the search engine adds to 万能秒搜: captions that only sound like what was typed, and answers to a sentence.

The palette lists at once what it finds by itself (``palette_match``). The engine is asked on a worker thread and its
answer goes below, a moment later; without the engine, or when it fails, the palette is what it always was.
"""
from __future__ import annotations

import logging
from threading import Event, Thread

from PySide6.QtCore import QObject, QTimer, Signal

from ..i18n import bind_text, current_language, tr
from .caption_search import SearchCancelled, Texts, glossary_terms, shared
from .palette_match import Hit, _simplified, fold
from .smart_search_job import LEVELS

log = logging.getLogger(__name__)

ROWS = 12
# The palette finds these itself, in the same captions.
OWN = frozenset(('exact', 'case', 'fold', 'pinyin', 'initials'))
PAUSE_MS = 60       # between the last letter and the question


def entries_of(lines):
    from .subtitle_text_targets import TextEntry, TextTarget
    return {identity: TextEntry(TextTarget(identity, 'original', '', ''), text, start, end, speaker or '')
            for identity, start, end, text, speaker in lines if text}


def answer_to(engine, texts, text, *, at_ms, key, terms, cancelled):
    """(how it was read, or '' for plain words; the engine's answer or None)."""
    reply = engine.ask(texts, text, at_ms=at_ms, key=key, limit=ROWS, terms=terms, cancelled=cancelled)
    read, answer = reply['understood'], reply['answer']
    find = read['query']['find']
    if read.get('rules') != ['words'] or find['kind'] != 'text' or find['text'].strip() != text.strip():
        return ' · '.join(read['explain']), answer
    levels = sorted(set(answer.get('levels', ())) - OWN)
    if not levels:
        return '', None
    return '', engine.find(texts, {'kind': 'text', 'text': find['text'], 'match': levels, 'across_captions': False},
                           limit=ROWS, terms=terms, cancelled=cancelled)


def hits_of(answer, jump, names, listed=()):
    """Rows of the palette for an answer; ``listed``: captions the palette shows already."""
    from .quick_command_palette import _clock
    from .studio_sound_events import KINDS
    hits = []
    for result in answer['results']:
        captions = result['captions']
        if any(caption['cue_id'] in listed for caption in captions):
            continue
        title, marked, levels = '', set(), []
        for caption in captions:
            title += ' → ' if title else ''
            for span in caption['spans']:
                marked.update(range(len(title) + span['chars'][0], len(title) + span['chars'][1]))
                levels.append(str(tr(LEVELS[span['level']])) if LEVELS.get(span['level']) else '')
            title += caption['text'].replace('\n', ' ')
        if not captions:
            title = ' / '.join(dict.fromkeys(str(tr(KINDS.get(sound['kind'], '其他声音'))) for sound in result.get('sounds', ())))
        start, identity = result['start_ms'], captions[0]['cue_id'] if captions else None
        speakers = dict.fromkeys(names.get(caption.get('speaker_id'), '') for caption in captions)
        hits.append(Hit('字幕', title, f'{start / 1000:.3f} s · {title}', lambda identity=identity, start=start: jump(identity, start),
                        note=' · '.join(part for part in (_clock(start), *speakers) if part), marked=frozenset(marked),
                        hint=' / '.join(dict.fromkeys(level for level in levels if level))))
    return hits


class CaptionAsker(QObject):
    answered = Signal(str, str, object)

    def __init__(self, page, palette, captions):
        super().__init__(palette)
        self.page, self.palette, self.captions, self.project = page, palette, captions, page.project
        self.cancel, self.texts, self.events = Event(), None, None
        self.names = {speaker.id: speaker.name for speaker in self.project.speakers}
        self.pause = QTimer(self, singleShot=True, interval=PAUSE_MS)
        self.pause.timeout.connect(self.ask)
        self.answered.connect(self.show_answer)
        palette.query.textChanged.connect(self.typed)
        palette.finished.connect(lambda _answer: self.stop())

    def stop(self):
        self.pause.stop()
        self.cancel.set()

    def typed(self, text):
        self.stop()
        if len(fold(text)) > 1:
            self.pause.start()

    def ask(self):
        from .studio_sound_events import read_events
        if self.page.project is not self.project:
            return
        self.captions.prepare()
        if self.events is None:
            self.events = tuple({'id': event.id, 'kind': event.kind, 'start_ms': event.start_ms, 'end_ms': event.end_ms,
                                 'confirmed': event.confirmed} for event in read_events(self.project))
        self.cancel = Event()
        Thread(target=self._work, name='quick-search-ask', daemon=True, args=(
            self.palette.query.text(), self.project.project_id, tuple(self.project.glossary_ids or ()), max(0, int(self.page.timeline.playhead_ms)),
            self.page.selected_cue_id or None, self.cancel)).start()

    def _work(self, text, project_id, glossary_ids, at_ms, key, cancel):
        try:
            if self.texts is None:      # the palette stands over the project; its captions stay as they were when it opened
                self.texts = Texts('palette', project_id, object(), entries_of(self.captions.lines), tuple(self.names.items()), self.events)
            texts = self.texts
            read, answer = answer_to(shared(), texts, text, at_ms=at_ms, key=key if key in texts.entries else None,
                                     terms=glossary_terms(glossary_ids), cancelled=cancel.is_set)
            if answer is not None and not cancel.is_set():
                self.answered.emit(text, read, answer)
        except SearchCancelled:
            pass
        except Exception as error:  # noqa: BLE001 - the palette is complete without this; it may also be closed by now
            log.info('quick search: %s', error)

    def show_answer(self, text, read, answer):
        if text != self.palette.query.text() or self.cancel.is_set():
            return
        listed = () if read else {hit.ident.partition(':')[2] for hit in self.palette.hits if hit.kind == '字幕'}
        hits = hits_of(answer, self._jump, self.names, listed)
        if not hits and (not read or self.palette.hits):
            return                          # a sentence with no answer still says how it was read, where nothing else is listed
        if not read:
            self.palette.heard(text, [(str(tr('字幕：听起来或写法相近')), str(tr('当前工程')), hits)])
            return
        if current_language() != 'zh-Hant':
            read = read.translate(_simplified())
        if answer['total'] > len(hits):
            read = f"{read} · {len(hits)}/{answer['total']}"
        self.palette.heard(text, [(str(tr('问一句话')), read, hits)])

    def _jump(self, identity, start):
        if self.page.project is self.project:
            self.page._seek(start / 1000)
            if identity:
                self.page.select_cue(identity)


def attach(page, palette, captions):
    """Lets ``palette`` ask the engine about ``captions``, when there is one."""
    from .caption_search import program
    if captions is not None and not palette.small and program() is not None:
        palette.asker = CaptionAsker(page, palette, captions)
        bind_text(palette.query, '搜命令、字幕、素材、效果…也能问「刚刚那个技能」', property='placeholderText')
