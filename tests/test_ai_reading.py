"""「让 AI 看一遍」: nothing leaves before somebody agreed, and never more than was agreed to.

No test asks a real service. The answers are the prewritten ones of ``fixtures/long_video/held_out/replies.json``, given
by a provider in this file or by a server on this computer that is reached through the program's own network code.
"""
from dataclasses import replace
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
from time import monotonic

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtCore import QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel

from tests.understanding_samples import FOLDER, stream
from twobyteasr.media.understanding import llm, strategies
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.providers import llm_config, usage_ledger
from twobyteasr.studio import ai_reading, ai_reading_consent, rough_cut_guard as guard
from twobyteasr.studio.ai_rough_cut import (
    REASON_FILLER, active_cut_cue_ids, get_rough_cut_marks, merge_suggested_marks, plan_project_rough_cut,
)
from twobyteasr.studio.rough_cut_ui import RoughCutControlBar
from twobyteasr.studio.studio_autocut import rough_cut_apply_command
from twobyteasr.timeline.studio_edit_sequence import VideoSegment, ensure_edit_sequence, source_cue_id_of

NAME = 'c-creature'
GOAL, END = '这个我必须带走，今天播到天亮也行', '不蹲了，哪天路过撞见再说吧'         # one goal, 26 minutes apart; the rules see neither
REPLIES = llm.FixedReplies(FOLDER / 'held_out' / 'replies.json').replies
PARTS = 6


def fixed_reply(user):
    """The prewritten reply to these words, or None."""
    for stage in [*(f'window-{number}' for number in range(1, 40)), 'goals']:
        request = llm.Request(stage, strategies._RULES, user, strategies.LINKS if stage == 'goals' else strategies.WINDOW)
        if request.key in REPLIES:
            return REPLIES[request.key]


def settings_for(service, **profile):
    flat = {f'polish_{key}': value for key, value in profile.items()}
    return {'models': {llm_config.ACTIVE_SERVICE_KEY: service, 'polish_provider': service, **flat, 'provider_profiles': {service: profile}}}


def loopback(port=9):
    return settings_for('custom', base_url=f'http://127.0.0.1:{port}/v1', model='offline-fixture')


DEEPSEEK = settings_for('deepseek', base_url='https://api.deepseek.com/v1', model='deepseek-v4-flash', api_key='not-a-key')


def project_of(name=NAME, *, lanes=True):
    """``lanes=False``: as older projects are, with a sequence and no tracks."""
    source = stream(name).source
    project = SubtitleProject(media=StudioMedia(path=f'{source.title}.mp4', duration_ms=source.duration_ms),
                              cues=[StudioCue(cue.id, cue.start_ms, cue.end_ms, cue.text, cue.speaker) for cue in source.cues])
    if lanes:
        project.validate()
    return project


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    path = tmp_path / 'readings.sqlite3'
    monkeypatch.setattr(ai_reading, 'store_path', lambda: path)
    return path


def quote_for(project, settings):
    captions = guard.Captions(project)
    return ai_reading.quote(captions.source(project), captions.key, ai_reading.service_of(settings))


# ---------------------------------------------------------------- who is asked

@pytest.mark.parametrize('settings, kind, host, thinks', [
    (DEEPSEEK, 'api', 'api.deepseek.com', False),
    (loopback(), 'local', '127.0.0.1', False),
    (settings_for('claude', api_key='not-a-key'), 'api', 'api.anthropic.com', True),
    (settings_for('grok_account'), 'account', '', True),
])
def test_the_service_is_the_one_the_provider_would_ask(settings, kind, host, thinks):
    service = ai_reading.service_of(settings)
    assert (service.kind, service.host, service.thinks) == (kind, host, thinks)
    assert service.label and 'not-a-key' not in repr(service)


def test_without_a_key_it_says_so():
    with pytest.raises(ai_reading.NoService, match='未配置文字 AI 密钥'):
        ai_reading.service_of(settings_for('deepseek', base_url='https://api.deepseek.com/v1', model='deepseek-v4-flash'))


def test_later_changes_of_the_settings_do_not_change_what_was_agreed_to():
    settings = json.loads(json.dumps(DEEPSEEK))
    service = ai_reading.service_of(settings)
    settings['models']['provider_profiles']['deepseek']['base_url'] = 'https://elsewhere.example/v1'
    assert llm_config.endpoint_from_settings(service.settings, 'polish')['base_url'] == 'https://api.deepseek.com/v1'


def test_it_needs_no_qt():
    code = 'import sys, twobyteasr.studio.ai_reading; sys.exit(any(name.startswith("PySide6") for name in sys.modules))'
    assert subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).parents[1]).returncode == 0


# ---------------------------------------------------------------- what it would take

def test_a_quote_sends_nothing_and_counts_everything(monkeypatch):
    monkeypatch.setattr(ai_reading, 'provider_of', lambda _service: pytest.fail('报价不能问模型'))
    project = project_of()
    quote = quote_for(project, DEEPSEEK)
    assert (quote.parts, quote.captions, quote.asked_before, quote.ready) == (PARTS, len(project.cues), 0, None)
    assert (quote.likely_requests, quote.most_requests) == (PARTS + 1, PARTS + 1 + ai_reading.SPARE_REQUESTS)
    assert sum(request.tokens for request in quote.requests) < quote.likely_tokens < quote.most_tokens
    assert Decimal(0) < quote.price.likely < quote.price.most < 1 and quote.price.checked == usage_ledger.VERIFIED


@pytest.mark.parametrize('settings, known', [(DEEPSEEK, True), (settings_for('openai', api_key='not-a-key'), False), (loopback(), False)])
def test_a_price_is_only_given_when_somebody_checked_it(settings, known):
    assert (quote_for(project_of(), settings).price is not None) is known


def test_the_highest_price_holds_while_a_reading_runs_into_the_dear_hours(monkeypatch):
    asked = []

    def tariff(_address, _model, at):
        asked.append(at)
        rate = '1' if len(asked) == 1 else '3'
        return dict(known=True, currency='USD', verified_at='2026-10-20', rates_high=[rate] * 3)
    monkeypatch.setattr(usage_ledger, 'price_snapshot', tariff)
    quote = quote_for(project_of(), DEEPSEEK)
    assert quote.price.most == Decimal(quote.most_tokens) * 3 / 1_000_000
    assert quote.price.likely == Decimal(quote.likely_tokens) / 1_000_000


def test_a_limit_is_never_shown_smaller_than_it_is():
    assert ai_reading.money(Decimal('0.0301'), 'USD') == 'US$0.04' and ai_reading.money(Decimal('0.0001'), 'USD') == 'US$0.01'


def test_a_model_that_always_thinks_gets_room_and_no_guess():
    quote = quote_for(project_of(), settings_for('claude', api_key='not-a-key'))
    assert quote.likely_tokens is None and quote.price is None
    assert quote.most_tokens > (PARTS + 1) * ai_reading.THINKING_LIMIT
    assert any('不好估' in line for _name, lines in ai_reading_consent.terms(quote) for line in lines)


# ---------------------------------------------------------------- the requests that leave, through the program's own network code

class Server:
    """A chat service on this computer. ``answer(body, number)`` gives (status, payload)."""

    def __init__(self):
        self.bodies, self.usage = [], {'prompt_tokens': 3000, 'completion_tokens': 700}
        self.answer = self.fixed
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                server.bodies.append(body)
                status, payload = server.answer(body, len(server.bodies))
                data = json.dumps(payload, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.settings = loopback(self.http.server_port)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def fixed(self, body, _number):
        reply = fixed_reply(body['messages'][-1]['content']) or {'chapters': [], 'steps': []}
        return 200, {'choices': [{'index': 0, 'finish_reason': 'stop', 'message': {'role': 'assistant', 'content': json.dumps(reply, ensure_ascii=False)}}],
                     'usage': dict(self.usage, total_tokens=self.usage['prompt_tokens'] + self.usage['completion_tokens'])}


@pytest.fixture
def server():
    server = Server()
    yield server
    server.http.shutdown()
    server.http.server_close()


def test_a_reading_sends_what_was_shown_and_keeps_what_was_paid_for(server, store):
    project = project_of()
    quote = quote_for(project, server.settings)
    assert not server.bodies
    numbers = []
    reading = ai_reading.read(quote, report=numbers.append)
    assert len(server.bodies) == reading.spent.requests == quote.likely_requests and numbers == list(range(1, PARTS + 2))
    assert [body['messages'] for body in server.bodies[:PARTS]] == [request.messages() for request in quote.requests]
    assert {body['max_tokens'] for body in server.bodies} == {llm.REPLY_LIMIT}
    assert reading.spent.tokens == 3700 * (PARTS + 1) <= quote.most_tokens and reading.spent.cost is None
    assert reading.whole and not reading.stopped and '月白色' in ' '.join(arc.goal for arc in reading.result.arcs)

    again = quote_for(project, server.settings)
    assert again.ready.result.arcs == reading.result.arcs and not again.requests
    kept = ai_reading.load(project.project_id)
    assert (kept.result, kept.label, kept.whole) == (again.ready.result, reading.label, True)
    assert len(server.bodies) == PARTS + 1, '看过的不再发送'


def test_only_the_changed_part_is_paid_for_again(server):
    project = project_of()
    ai_reading.read(quote_for(project, server.settings))
    project.cues[-1].text = '今天先到这里，明天见'
    quote = quote_for(project, server.settings)
    assert len(quote.requests) == 1 and quote.asked_before == PARTS - 1 and quote.captions < len(project.cues)
    sent = next(lines for name, lines in ai_reading_consent.terms(quote) if name == '会发送')
    assert str(quote.captions) in sent[0] and str(PARTS - 1) in sent[0]
    before = len(server.bodies)
    ai_reading.read(quote)
    assert len(server.bodies) - before <= quote.likely_requests == 2


def test_requests_the_program_repeats_by_itself_count_and_are_capped(server):
    """A service that does not know a field is asked again without it. That request is paid for like any other."""
    def picky(body, number):
        if 'response_format' in body or 'stream_options' in body:
            return 400, {'error': {'message': 'Unknown parameter: response_format, stream_options'}}
        return server.fixed(body, number)
    server.answer = picky
    quote = quote_for(project_of(), server.settings)
    reading = ai_reading.read(quote)
    assert quote.likely_requests < len(server.bodies) == reading.spent.requests <= quote.most_requests
    assert reading.whole, '报价里留了重送的份，不会因此看不完'


def test_a_repeated_request_over_the_limit_does_not_leave(server):
    server.answer = lambda _body, _number: (400, {'error': {'message': 'Unknown parameter: response_format'}})
    provider = ai_reading.provider_of(ai_reading.service_of(server.settings))
    with usage_ledger.watched(1) as sent, pytest.raises(RuntimeError, match='上限'):
        provider.structured_complete([{'role': 'user', 'content': '你好'}], strategies.LINKS, operation_kind='polish')
    assert len(server.bodies) == len(sent) == 1


def test_a_reading_ends_with_the_last_agreed_request(server):
    server.answer = lambda body, number: (400, {'error': {'message': 'Unknown parameter: response_format'}}) if number == 1 else server.fixed(body, number)
    quote = replace(quote_for(project_of(), server.settings), most_requests=PARTS + 1)      # no spare one for the repeated request
    reading = ai_reading.read(quote)
    assert len(server.bodies) == PARTS + 1 == reading.spent.requests
    assert '上限' in reading.stopped and reading.unread == 0 and not reading.joined and not reading.whole


def test_the_last_agreed_request_is_not_repeated(server):
    server.answer = lambda body, number: (400, {'error': {'message': 'Unknown parameter: response_format'}}) if number == PARTS + 1 else server.fixed(body, number)
    ai_reading.read(replace(quote_for(project_of(), server.settings), most_requests=PARTS + 1))
    assert len(server.bodies) == PARTS + 1


def test_it_stops_when_the_service_counts_more_than_was_agreed_to(server):
    quote = quote_for(project_of(), server.settings)
    server.usage = {'prompt_tokens': quote.most_tokens // 2, 'completion_tokens': 100}
    reading = ai_reading.read(quote)
    assert len(server.bodies) == 1 and '上限' in reading.stopped
    assert reading.spent.tokens <= quote.most_tokens and reading.unread == PARTS - 1 and not reading.whole


def test_a_refused_key_costs_one_request(server, store):
    server.answer = lambda _body, _number: (401, {'error': {'message': 'invalid api key'}})
    project = project_of()
    reading = ai_reading.read(quote_for(project, server.settings))
    assert len(server.bodies) == 1 and reading.unread == reading.parts and reading.stopped
    assert ai_reading.load(project.project_id) is None, '没有看成的不当成 AI 看过'


def test_stopping_sends_no_more_and_keeps_the_answers(server):
    project = project_of()
    reading = ai_reading.read(quote_for(project, server.settings), cancelled=lambda: len(server.bodies) >= 3)
    assert len(server.bodies) == 3 and reading.unread
    quote = quote_for(project, server.settings)
    assert quote.asked_before >= 2 and ai_reading.load(project.project_id) is None


def test_an_answer_is_stored_at_once_in_case_the_program_ends(server):
    project = project_of()
    stored = []
    ai_reading.read(quote_for(project, server.settings), report=lambda number: stored.append(quote_for(project, server.settings).asked_before) if number == 3 else None)
    assert stored == [2]


def test_the_cost_is_the_one_of_the_requests_that_left(server, monkeypatch):
    monkeypatch.setattr(usage_ledger, 'price_snapshot', lambda *_: dict(known=True, currency='USD', verified_at='2026-10-20', rates_low=['1'] * 3, rates_high=['2'] * 3))
    server.usage['prompt_tokens_details'] = {'cached_tokens': 0}
    reading = ai_reading.read(quote_for(project_of(), server.settings))
    assert reading.spent.cost == Decimal(reading.spent.tokens) * 2 / 1_000_000 and reading.spent.currency == 'USD'


def test_the_watch_reaches_the_thread_of_the_responses_transport(server):
    from twobyteasr.providers import llm_adapter
    answer = {'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': 'ok'}]}]}

    server.answer = lambda _body, _number: (200, answer)
    url = server.settings['models']['polish_base_url'] + '/responses'
    with usage_ledger.watched(1) as sent:
        llm_adapter.post_responses([{'role': 'user', 'content': 'x'}], model='m', api_key='', url=url, max_tokens=9, timeout=5, provider='custom')
        with pytest.raises(usage_ledger.RequestLimit):
            llm_adapter.post_responses([{'role': 'user', 'content': 'x'}], model='m', api_key='', url=url, max_tokens=9, timeout=5, provider='custom')
    assert len(sent) == len(server.bodies) == 1


def test_outside_a_watched_block_nothing_is_limited():
    with usage_ledger.watched(0) as sent, pytest.raises(usage_ledger.RequestLimit):
        usage_ledger.Attempt(endpoint='http://127.0.0.1:9', model='m').start()
    usage_ledger.Attempt(endpoint='http://127.0.0.1:9', model='m').start()
    assert sent == []


# ---------------------------------------------------------------- a reading and the captions as they are now

def ids(project, *texts):
    return [cue.id for cue in guard.Captions(project).cues if cue.text in texts]


@pytest.fixture
def paid(monkeypatch):
    """A provider with the prewritten replies in place of the real one."""
    class Provider:
        def __init__(self):
            self.asked, self.go = [], threading.Event()
            self.go.set()

        def structured_complete(self, messages, _schema, *, cancel_check=None, **_kwargs):
            self.asked.append(messages[-1]['content'])
            while not self.go.wait(.01):
                if cancel_check():
                    raise RuntimeError('AI 请求已取消。')
            return fixed_reply(messages[-1]['content']) or {'chapters': [], 'steps': []}
    provider = Provider()
    monkeypatch.setattr(ai_reading, 'provider_of', lambda _service: provider)
    return provider


def test_a_goal_the_rules_miss_is_reminded_of(paid):
    project = project_of()
    captions = guard.Captions(project)
    assert not {'goal', 'result'} & {row.kind for row in guard.reminders(guard.read(captions.source(project)), ids(project, GOAL, END))}
    reading = ai_reading.read(quote_for(project, DEEPSEEK))
    [row] = [row for row in reading.reminders(captions, ids(project, GOAL)) if row.kind == 'goal']
    [end] = [cue for cue in captions.cues if cue.text == END]
    assert row.lines == (GOAL,) and row.because_ms == end.start_ms


@pytest.mark.parametrize('sequence_only', [True, False])
def test_a_reading_survives_the_cuts_and_says_where_things_are_now(paid, sequence_only):
    project = project_of(lanes=not sequence_only)
    if sequence_only:                               # there every caption gets another id with the first cut
        sequence = ensure_edit_sequence(project)
        sequence.source_duration_ms = project.media.duration_ms
        sequence.segments = [VideoSegment('seg-1', project.media.path, 0, project.media.duration_ms, 0, project.media.duration_ms)]
    reading = ai_reading.read(quote_for(project, DEEPSEEK))
    first = project.cues[0].id
    before = {cue.text: cue.start_ms for cue in guard.Captions(project).cues}
    merge_suggested_marks(project, {first: REASON_FILLER})
    plan = plan_project_rough_cut(project)
    rough_cut_apply_command(project, plan.cut_ranges, cue_ids=plan.marked_cue_ids).redo()
    captions = guard.Captions(project)
    now = {cue.text: cue.start_ms for cue in captions.cues}
    assert all((cue.id != source_cue_id_of(cue.id)) is sequence_only for cue in captions.cues) and now[GOAL] < before[GOAL]
    assert reading.changed(captions) == 0 and reading.usable(captions)
    [row] = [row for row in reading.reminders(captions, ids(project, GOAL)) if row.kind == 'goal']
    assert (row.ms, row.because_ms) == (now[GOAL], now[END]) and set(row.cue_ids) <= {cue.id for cue in captions.cues}


def test_a_reading_made_after_a_cut_survives_the_next_one(paid):
    project = project_of(lanes=False)
    sequence = ensure_edit_sequence(project)
    sequence.source_duration_ms = project.media.duration_ms
    sequence.segments = [VideoSegment('seg-1', project.media.path, 0, project.media.duration_ms, 0, project.media.duration_ms)]

    def cut(at):
        merge_suggested_marks(project, {project.cues[at].id: REASON_FILLER})
        plan = plan_project_rough_cut(project)
        rough_cut_apply_command(project, plan.cut_ranges, cue_ids=plan.marked_cue_ids).redo()
        return {cue.id for cue in guard.Captions(project).cues}
    before = cut(0)
    reading = ai_reading.read(quote_for(project, DEEPSEEK))
    assert before - cut(100) and reading.changed(guard.Captions(project)) == 0


def test_a_caption_that_is_gone_is_not_named(paid):
    project = project_of()
    reading = ai_reading.read(quote_for(project, DEEPSEEK))
    project.cues = [cue for cue in project.cues if cue.text != END]
    captions = guard.Captions(project)
    rows = reading.reminders(captions, ids(project, GOAL))
    present = {cue.id for cue in captions.cues}
    assert all(set(row.cue_ids) <= present and END not in row.lines for row in rows)


def test_corrected_captions_are_counted_and_another_film_is_not_the_same(paid):
    project = project_of()
    reading = ai_reading.read(quote_for(project, DEEPSEEK))
    for cue in project.cues[:3]:
        cue.text += '啊'
    assert reading.changed(guard.Captions(project)) == 3 and reading.usable(guard.Captions(project))
    for cue in project.cues[:len(project.cues) // 3]:
        cue.text += '啊'
    assert not reading.usable(guard.Captions(project))


def test_a_reading_of_another_version_is_not_guessed_at(store):
    from twobyteasr.media.understanding.cache import Cache
    assert ai_reading.load('p') is None and not store.exists(), '只是看看有没有，不建立文件'
    with Cache(store) as cache:
        cache.put('reading', 'p', {'result': {'contract': 'something else'}, 'label': '', 'parts': 1, 'unread': 0, 'joined': True})
    assert ai_reading.load('p') is None


# ---------------------------------------------------------------- the question

@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def question(app):
    dialogs = []

    def make(settings=DEEPSEEK, **kwargs):
        dialog = ai_reading_consent.AiReadingConsent(quote_for(project_of(), settings), **kwargs)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        dialogs.append(dialog)
        dialog.open()
        QTest.qWait(20)
        return dialog
    yield make
    for dialog in dialogs:
        dialog.close()
        dialog.deleteLater()


def written(dialog):
    return '\n'.join(label.text() for label in dialog.findChildren(QLabel))


def test_everything_that_is_agreed_to_is_on_the_question(question):
    dialog = question()
    quote, words = dialog.quote, written(dialog)
    for part in (f'{quote.captions} 句', stream(NAME).source.title, '不发送画面、声音和视频文件', 'deepseek-v4-flash', 'api.deepseek.com', f'最多 {quote.most_requests} 次',
                 f'最多 {ai_reading.money(quote.price.most, "USD")}', '2026-10-20', '账单', '仍会收费'):
        assert part in words, part


@pytest.mark.parametrize('settings, says', [
    (settings_for('openai', api_key='not-a-key'), '估不出金额'), (loopback(), '这台电脑上的服务'), (settings_for('grok_account'), '额度')])
def test_an_unknown_price_is_called_unknown(question, settings, says):
    words = written(question(settings))
    assert says in words and '$' not in words


def test_no_line_is_cut_off(question, app):
    before = app.styleSheet()
    app.setStyleSheet('QLabel { font-size: 19px; }')
    try:
        dialog = question()
        for label in dialog.findChildren(QLabel):
            assert label.height() >= label.heightForWidth(label.width()), label.text()
        assert dialog.content.height() <= dialog.scroll.viewport().height() or dialog.scroll.verticalScrollBar().maximum() > 0
        app.setStyleSheet('QLabel { font-size: 12px; } QWidget#aiReadingContent QLabel { padding: 6px; }')      # while it is open
        QTest.qWait(50)
        assert dialog.content.layout().totalHeightForWidth(dialog.content.width()) <= max(dialog.content.height(), 1)
    finally:
        app.setStyleSheet(before)


def test_it_has_its_size_before_it_is_placed(question):
    dialog = ai_reading_consent.AiReadingConsent(quote_for(project_of(), DEEPSEEK))
    assert dialog.height() == question().height()
    dialog.deleteLater()


def test_the_title_row_of_windows_takes_nothing_from_the_terms(question):
    dialog = ai_reading_consent.AiReadingConsent(quote_for(project_of(), DEEPSEEK))
    before = dialog.height()
    dialog.setContentsMargins(12, 56, 12, 0)
    dialog.show()
    QTest.qWait(20)
    assert dialog.height() >= before + 56 and dialog.scroll.verticalScrollBar().maximum() == 0
    dialog.close()


def test_on_a_small_screen_the_terms_scroll_and_the_buttons_stay(question, monkeypatch):
    class Small:
        def availableGeometry(self):
            return QRect(0, 0, 800, 380)
    monkeypatch.setattr(ai_reading_consent.AiReadingConsent, 'screen', lambda _self: Small())
    dialog = question()
    assert dialog.height() < 380 and dialog.scroll.verticalScrollBar().maximum() > 0
    assert dialog.rect().contains(dialog.agree_button.geometry()) and dialog.rect().contains(dialog.cancel_button.geometry())


def test_the_words_shown_are_the_words_sent(question):
    dialog = question()
    dialog.show_words.click()
    shown = dialog.words.toPlainText()
    assert dialog.words.isVisible() and all(message['content'] in shown for request in dialog.quote.requests for message in request.messages())
    dialog.show_words.click()
    assert not dialog.words.isVisible()


@pytest.mark.parametrize('focus', ['cancel_button', 'show_words'])
@pytest.mark.parametrize('key', [Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Escape])
def test_no_key_agrees_by_accident(question, key, focus):
    dialog = question()
    getattr(dialog, focus).setFocus()
    answers = []
    dialog.accepted.connect(lambda: answers.append('yes'))
    dialog.rejected.connect(lambda: answers.append('no'))
    QTest.keyClick(getattr(dialog, focus), key)
    assert answers == ['no']


def test_every_sentence_is_translated():
    folder = Path(ai_reading.__file__).parents[1]
    texts = {text for name in ('ai_reading_consent', 'rough_cut_reminders')
             for text in re.findall(r"tr\('((?:[^'\\]|\\.)+)'", (folder / 'studio' / f'{name}.py').read_text(encoding='utf-8'))}
    assert len(texts) > 40
    for language in ('en', 'ja'):
        table = json.loads((folder / 'locales' / f'{language}.json').read_text(encoding='utf-8'))
        for text in texts:
            assert sorted(re.findall(r'{\w+}', table.get(text, ''))) == sorted(re.findall(r'{\w+}', text)) and table.get(text), (language, text)


# ---------------------------------------------------------------- in the panel

def wait(predicate, seconds=10):
    end = monotonic() + seconds
    while not predicate() and monotonic() < end:
        QTest.qWait(15)
    assert predicate()


@pytest.fixture
def panel(app, paid):
    bars = []

    def make(project=None, settings=DEEPSEEK, marks=(GOAL, END)):
        project = project or project_of()
        merge_suggested_marks(project, {cue_id: REASON_FILLER for cue_id in ids(project, *marks)})
        bar = RoughCutControlBar()
        bar.reminders.use_ai(lambda: settings)
        bar.resize(451, 700)
        bar.show()
        bar.set_project(project)
        bars.append(bar)
        wait(lambda: bar.reminders._result is not None and bar.reminders._job is None)
        return bar.reminders
    yield make
    paid.go.set()
    for bar in bars:
        box = bar.reminders
        wait(lambda box=box: box._job is None and box._ai is None)
        if box.consent is not None:
            box.consent.reject()
        bar.close()
        bar.deleteLater()


def ask(box):
    box.ask.click()
    wait(lambda: box.consent is not None)
    return box.consent


def finish(box):
    wait(lambda: box._ai is None)
    return [row.kind for row in box.rows]


def test_nothing_is_sent_before_or_after_a_no(panel, paid, store):
    box = panel()
    assert box.ask.isVisible() and box.ask.text() == '让 AI 看一遍…' and not store.exists()
    question = ask(box)
    assert '还没有发送' in box.status.text() and not box.ask.isEnabled() and not paid.asked
    question.cancel_button.click()
    QTest.qWait(150)
    assert not paid.asked and '没有花钱' in box.status.text() and box.ask.isEnabled() and box.consent is None


def test_a_yes_reads_and_only_reminds(panel, paid):
    box = panel()
    project = box._project
    marks = get_rough_cut_marks(project)
    assert not {'goal', 'result', 'story'} & {row.kind for row in box.rows}
    ask(box).agree_button.click()
    assert {'goal', 'result', 'story'} & set(finish(box)) and len(paid.asked) == PARTS + 1
    assert 'AI 看过字幕' in box.note.text() and f'{PARTS + 1} 次请求' in box.status.text() and not box.ask.isVisible()
    assert get_rough_cut_marks(project) == marks and ids(project, GOAL)[0] in active_cut_cue_ids(project)


def test_captions_changed_while_the_question_was_open_are_not_sent(panel, paid):
    box = panel()
    question = ask(box)
    box._project.cues[5].text = '我改了一句'
    question.agree_button.click()
    QTest.qWait(150)
    assert not paid.asked and '没有发送' in box.status.text() and box.ask.isEnabled()


def test_a_reading_can_be_stopped_and_goes_on_where_it_was(panel, paid):
    box = panel()
    paid.go.clear()
    ask(box).agree_button.click()
    wait(lambda: paid.asked and '第 1 段' in box.status.text())
    assert box.ask.text() == '停止' and box.ask.isEnabled()
    box.rest(True)
    assert box.ask.isEnabled() and not box.head.isEnabled(), '别的操作进行时也能停止付费'
    box.rest(False)
    box.ask.click()
    assert not box.ask.isEnabled()
    finish(box)
    assert len(paid.asked) == 1 and '已停止' in box.status.text() and '1 次请求' in box.status.text()
    assert 'AI 看过字幕' not in box.note.text() and box.ask.text() == '让 AI 看一遍…'


def test_a_reading_is_there_again_with_the_project_and_is_not_paid_twice(panel, paid):
    project = project_of()
    box = panel(project)
    ask(box).agree_button.click()
    kinds = finish(box)
    again = panel(project)
    assert [row.kind for row in again.rows] == kinds and 'AI 看过字幕' in again.note.text() and not again.ask.isVisible()
    assert len(paid.asked) == PARTS + 1


def test_a_corrected_caption_is_mentioned_and_can_be_read_again(panel, paid):
    box = panel()
    ask(box).agree_button.click()
    finish(box)
    box._project.cues[-1].text = '今天先到这里，明天见'
    box.refresh(box._project)
    assert '有 1 句是 AI 看过之后改的' in box.note.text() and box.ask.isVisible() and box.ask.text() == '让 AI 再看一遍…'
    wait(lambda: box._job is None and not box._again.isActive())
    paid.asked.clear()
    ask(box).agree_button.click()
    finish(box)
    assert 1 <= len(paid.asked) <= 2 and 'AI 看过之后' not in box.note.text()


def test_the_reminders_have_their_place_at_once(panel):
    box = panel()
    ask(box).agree_button.click()
    finish(box)
    box.refresh(box._project)                       # no event loop in between
    tops = [box.note.y() + box.note.height(), *(widget.mapTo(box, widget.rect().topLeft()).y() for widget in box.row_widgets)]
    assert len(tops) > 2 and tops == sorted(set(tops))


def test_answers_paid_for_before_are_used_without_a_question(panel, paid, store):
    ai_reading.read(quote_for(project_of(), DEEPSEEK))
    paid.asked.clear()
    box = panel()                                   # the same captions in a new project
    assert 'AI 看过字幕' not in box.note.text()
    box.ask.click()
    wait(lambda: box._ai is None)
    assert box.consent is None and not paid.asked and '没有再花钱' in box.status.text() and 'AI 看过字幕' in box.note.text()


def test_without_a_key_the_button_says_what_is_missing(panel, paid):
    box = panel(settings=settings_for('deepseek', base_url='https://api.deepseek.com/v1', model='deepseek-v4-flash'))
    box.ask.click()
    assert '密钥' in box.status.text() and box.consent is None and box._ai is None and not paid.asked


def test_a_failed_reading_leaves_the_rules_in_place(panel, paid, monkeypatch):
    def broken(*_args, **_kwargs):
        raise RuntimeError('服务暂时不可用')
    box = panel()
    before = box.rows
    monkeypatch.setattr(paid, 'structured_complete', broken)
    ask(box).agree_button.click()
    finish(box)
    assert box.rows == before and '没有看成' in box.status.text() and '服务暂时不可用' in box.status.text()
    assert 'AI 看过字幕' not in box.note.text() and box.ask.isEnabled()


def test_another_project_does_not_get_this_one_s_reading(panel, paid):
    box = panel()
    paid.go.clear()
    ask(box).agree_button.click()
    wait(lambda: paid.asked)
    other = project_of('c-story')
    merge_suggested_marks(other, {other.cues[3].id: REASON_FILLER})
    box.refresh(other)
    paid.go.set()
    wait(lambda: box._ai is None and box._job is None and not box._again.isActive())
    assert 'AI 看过字幕' not in box.note.text() and not box.status.isVisible() and len(paid.asked) == 1


def test_a_reading_that_ends_while_nobody_looks_is_there_afterwards(panel, paid):
    box = panel()
    project = box._project
    paid.go.clear()
    ask(box).agree_button.click()
    wait(lambda: paid.asked)
    box.refresh(None)
    assert box.isVisible() and box.ask.text() == '停止', '看不到标记时也要能停止'
    paid.go.set()
    wait(lambda: box._ai is None)
    box.refresh(project)
    assert 'AI 看过字幕' in box.note.text()


def test_a_panel_without_ai_has_no_button(app):
    bar = RoughCutControlBar()
    bar.show()
    project = project_of()
    merge_suggested_marks(project, {cue_id: REASON_FILLER for cue_id in ids(project, GOAL)})
    bar.set_project(project)
    wait(lambda: bar.reminders._result is not None and bar.reminders._job is None)
    assert bar.reminders.isVisible() and bar.reminders.ask.isHidden()
    bar.close()
    bar.deleteLater()


def test_the_studio_page_offers_it():
    text = (Path(ai_reading.__file__).parent / 'studio_workspace.py').read_text(encoding='utf-8')
    assert 'rc_bar.reminders.use_ai(' in text
