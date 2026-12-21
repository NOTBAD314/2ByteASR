"""The words waiting for a nod: which ones, what each answer writes (2026-12-21, draft 甲「一个框」).

Three kinds, in this order: words picked from corrected captions (every library), words of the shown
library that spoil normal speech, its reference words nobody confirmed. ``glossary_ask_page`` asks.
Answers are written one by one and quietly; the page is refreshed once, when the questions are left.
"""
from __future__ import annotations

from ..i18n import bind_text, tr
from .glossary_ask_page import CAPTION, ODD, REFERENCE, Question
from .glossary_hub import keep_words, kept_words
from .glossary_page_flow import COMMON_LIBRARY
from .glossary_write_feedback import glossary_write_errors


class SeveralEdits:
    """One undo for edits made one after another."""

    def __init__(self, edits):
        self.edits = list(edits)
        self.count = sum(edit.count for edit in self.edits)

    def undo(self, legacy) -> None:
        for edit in reversed(self.edits):
            edit.undo(legacy)


def caption_question(row: dict, key: str, library: str) -> Question:
    """A candidate from a corrected caption, with that caption as it was before."""
    word, heard = str(row.get('corrected_term') or ''), str(row.get('original_term') or '')
    lines = [str(text) for text in row.get('contexts') or ()]
    line = next((text for text in lines if word in text or heard and heard in text), '')
    if heard and heard not in line and word in line:
        line = line.replace(word, heard, 1)
    return Question(str(row['id']), CAPTION, word, heard, ' '.join(line.split()), key, library, data=row)


def _reference(row: dict) -> dict:
    reference = row.get('reference') or {}
    return dict(reference, name=reference.get('name') or row.get('source', ''))


class NodFlow:
    """A mixin of ``TermLibraryDialog``."""

    # ---- which words wait
    def _odd_words(self):
        """Words of this library that spoil normal speech and were not kept on purpose."""
        try:
            found = self.suspicious_library_terms()
        except (OSError, ValueError):
            return []
        kept = kept_words(self._library_key(), legacy=self.legacy) if found else ()
        return [(record, reasons) for record, reasons in found if record.canonical not in kept]

    def _count_odd_words(self) -> None:
        self._odd_waiting = len(self._odd_words()) if self.state.get('game') else 0
        self._refresh_nod_strip()

    def _reference_rows(self) -> list[dict]:
        if not self.state.get('game'):
            return []
        if self._card_index is not None:
            return list(self._card_index.query(status='reference'))
        return [row for row in self._unified_term_rows() if row.get('status') == 'reference']

    def waiting_questions(self) -> list[Question]:
        panel, game = self.learning_panel, str(self.state.get('game') or '')
        key = self._library_key() if game else ''
        questions = []
        for row in panel.entries.values():
            to = str(row.get('glossary_id') or '')
            questions.append(caption_question(row, to or key, panel.names.get(to, to) if to else game or COMMON_LIBRARY))
        for record, reasons in self._odd_words() if game else ():
            questions.append(Question(f'odd:{record.canonical}', ODD, record.canonical, library_id=key, library=game,
                                      reason='；'.join(reasons), data=(record.library_id, record.canonical)))
        questions += [Question(f"reference:{row['target']}", REFERENCE, str(row['target']), library_id=key,
                               library=game, data=row) for row in self._reference_rows()]
        return questions

    def _refresh_nod_strip(self, *_args) -> None:
        """How many words wait. Away while the box holds words: they come first."""
        captions = len(self.learning_panel.entries)
        odd = references = 0
        if self.state.get('game'):
            odd = self.__dict__.get('_odd_waiting', 0)
            references = (getattr(self, '_card_stats', None) or {}).get('reference', 0)
            references = references if isinstance(references, int) else 0
        waiting, typing = captions + odd + references, self.word_box.has_text()
        self.nod_badge.setValue(waiting)
        bind_text(self.nod_note, '从你改过的字幕里挑出来的，点「要」才会记住' if captions else
                  '词库自带的参考词，点「要」才会照它来改' if references else '太短或太常见，可能把正常的话也改掉')
        self.nod_strip.setVisible(bool(waiting) and not typing)
        self.share_nudge.setVisible(bool(self.__dict__.get('_share_wanted')) and not waiting and not typing)

    # ---- asking
    def _start_asking(self) -> bool:
        questions = self.waiting_questions()
        if not questions:
            self._count_odd_words()
            return False
        self._asked = {'yes': 0, 'no': 0, 'changed': False, 'edits': []}
        self.ask_page.ask(questions)
        return True

    @glossary_write_errors
    def _answer_question(self, question: Question, answer: str) -> None:
        if answer != 'later':
            self._write_answer(question, answer == 'yes')
            self._asked[answer] += 1
            self._asked['changed'] = True
        self._next_question()

    def _next_question(self) -> None:
        self.ask_page.go_on()
        if self.ask_page.question is None:
            self._asked_everything()

    def _write_answer(self, question: Question, yes: bool) -> None:
        if question.kind == CAPTION:
            if yes:
                self._accept_captions([question])
            else:
                self.learning_panel.store.ignore([question.key])
        elif question.kind == ODD:
            if yes:
                keep_words(question.library_id, [question.word], legacy=self.legacy)
            else:
                from .term_batch import delete_terms
                self._asked['edits'].append(delete_terms(self.legacy, [question.data]))
        elif yes:
            self.legacy.confirm_reference_terms(question.library_id, [_reference(question.data)])
        else:
            self.legacy.set_reference_terms_hidden(question.library, [question.word], True)

    def _accept_captions(self, questions) -> None:
        store = self.learning_panel.store
        for question in questions:
            if not question.data.get('glossary_id'):        # nobody said where it goes: the shown library
                store.edit_candidate(question.key, question.heard or question.word, question.word,
                                     question.library_id or self._make_library(COMMON_LIBRARY))
        self.learning_panel.accept([question.key for question in questions])

    @glossary_write_errors
    def _want_all_the_rest(self, questions) -> None:
        """「剩下的全都要」, one write per kind."""
        captions, odd, references = ([one for one in questions if one.kind == kind] for kind in (CAPTION, ODD, REFERENCE))
        if captions:
            self._accept_captions(captions)
        if odd:
            keep_words(odd[0].library_id, [one.word for one in odd], legacy=self.legacy)
        if references:
            self.legacy.confirm_reference_terms(references[0].library_id, [_reference(one.data) for one in references])
        self._asked['yes'] += len(questions)
        self._asked['changed'] = True
        self._asked_everything()

    def _asked_everything(self) -> None:
        asked = dict(self._asked)
        self.show_page('mine')
        if not asked['yes'] and not asked['no']:
            return
        text = str(tr('看完了：记住 {yes} 个，不要 {no} 个', yes=asked['yes'], no=asked['no']))
        if asked['edits']:
            self._offer_term_undo(SeveralEdits(asked['edits']), text)
        else:
            self._show_toast(text, 2600)

    def _settle_answers(self) -> None:
        """The questions were left: what was answered shows in the cards and the numbers."""
        if self._asked['changed']:
            self._asked['changed'] = False
            self._notify_library_changed()
            self.refresh_current_game()
        self.learning_panel.refresh()

    def _edit_question(self, question: Question) -> None:
        """「改一改」: the word, how it was heard or its library; then the changed one is asked."""
        def edited():
            row = self.learning_panel.entries.get(question.key)
            if self.ask_page.question is not question:
                return
            if row is None:                      # it was taken in the edit window
                self._asked['yes'] += 1
                self._asked['changed'] = True
                self._next_question()
                return
            to = str(row.get('glossary_id') or '')
            self.ask_page.questions[self.ask_page.at] = caption_question(
                row, to, self.learning_panel.names.get(to, question.library))
            self.ask_page.show_question()
        self.learning_panel.edit_entry(question.key, edited)


__all__ = ['NodFlow', 'SeveralEdits', 'caption_question']
