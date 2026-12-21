from threading import Event
from pathlib import Path
from time import monotonic
from types import SimpleNamespace
import json
import os

import pytest

from twobyteasr.glossary import silent_term_harvester as silent
from twobyteasr.glossary.ai_term_distiller import distill
from twobyteasr.glossary.glossary_learning import GlossaryLearningStore


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(silent, 'vocabulary', lambda ids: (('那维莱特', '芙宁娜'), set()))
    return GlossaryLearningStore(tmp_path / 'evidence.json')


def record(store, old='那维来特', new='那维莱特', project='film', **kwargs):
    return silent.capture(store, old, new, project_id=project, ids=('game',), origin='search_replace', **kwargs)


def harvest(store, project='film', **kwargs):
    return distill(store.load(strict=True)['candidates'], project, **kwargs)


def test_ordered_capture_is_nonblocking_and_project_scoped(store):
    started, release = Event(), Event()
    def slow_edit():
        started.set()
        assert release.wait(3)
        return record(store, token='first')
    pending = silent.enqueue(store.path, slow_edit)
    try:
        assert started.wait(1) and not pending.done()
        silent.enqueue(store.path, store.revert_evidence_tokens, ['first'])
        silent.enqueue(store.path, record, store, token='second', project='other')
    finally:
        release.set()
    assert not harvest(store).cards
    assert harvest(GlossaryLearningStore(store.path), 'other').cards[0].hits == 1


def test_cluster_batch_counts_context_ocr_and_noise(store):
    record(store, batch=({'a':'角色那维来特 / 那维来特', 'b':'那维来特来了'},
                         {'a':'角色那维莱特 / 那维莱特', 'b':'那维莱特来了'}), token='bulk')
    silent.capture(store, '那维莱忒', '那维莱特', project_id='film', ids=('game',), cue_id='c',
                   origin='visual_adopted', visual={'text':'角色：那维莱特','source':'OCR','time_ms':3210}, token='ocr')
    for old, new in [('怎麽说', '怎么说'), ('应 gai', '应该'), ('真好!', '真好！'), ('一只皮靴', '两双球鞋')]:
        record(store, old, new)
    card, = harvest(store).cards
    assert set(card.aliases) == {'那维来特', '那维莱忒'} and card.hits == 4 and card.high
    assert card.category == '角色名' and '角色那维莱特 / 那维莱特' in card.contexts
    assert 'OCR · 3.21s' in card.visuals[0] and card.phonetic > .8
    store.revert_evidence_tokens(['bulk'])
    assert harvest(store).cards[0].hits == 1


def test_ai_is_optional_bounded_grounded_and_fails_open_to_local(store):
    record(store, context='不应发出的原句/隐私', token='correction')
    endpoint = {'model':'fake', 'url':'offline', 'api_key':'test-only'}
    calls, cache = [], {}
    def sender(_endpoint, items):
        calls.append(items)
        return [{'id':items[0]['id'], 'term':'凭空造词', 'keep':True, 'category':'角色名', 'definition':'角色专名'},
                {'id':'invented', 'keep':True, 'category':'技能名'}]
    assert harvest(store, endpoint={}, sender=sender).mode == '本地提纯' and calls == []
    for _ in range(2):
        result = harvest(store, endpoint=endpoint, sender=sender, cache=cache)
        assert result.mode == 'AI＋本地提纯' and result.cards[0].term == '那维莱特'
        assert result.cards[0].definition == '角色专名'
    assert len(calls) == 1 and '隐私' not in str(calls) and 'test-only' not in str(calls)
    assert set(calls[0][0]) == {'id','term','aliases','count','phonetic','visual_support','category'}
    assert '本地' in harvest(store, endpoint=endpoint, sender=lambda *_: None).mode
    assert not harvest(store, endpoint=endpoint, sender=lambda _, items: [dict(items[0], keep=False)]).cards


def test_only_current_project_witness_can_be_confirmed_or_dismissed(store):
    record(store, token='one'); record(store, project='other', token='two')
    card, = harvest(store).cards
    with pytest.raises(ValueError, match='证据已变化'):
        store.accept(card.ids, 'game', project_id='other', expected=dict(card.expected), add_mapping=lambda *_: True)
    assert store.ignore(card.ids, project_id='film', expected=dict(card.expected)) == 1
    assert not harvest(store).cards and harvest(store).dismissed == 1 and harvest(store, 'other').cards
    assert store.revert_evidence_tokens(['two']) and not harvest(store, 'other').cards


def test_new_homophone_without_seed_needs_repetition_and_credits_only_confirming_film(store, monkeypatch):
    monkeypatch.setattr(silent, 'vocabulary', lambda ids: ((), set()))
    def edit(text, cue, project='film'):
        return silent.capture(store, text.replace('雅', '鸦'), text, project_id=project, ids=('game',),
                              cue_id=cue, token=cue, origin='user_manual')
    assert edit('星见雅很强', 'first') and not harvest(store).cards
    edit('星见雅也很强', 'second')
    card, = harvest(store).cards
    assert (card.term, card.aliases, card.hits, card.high) == ('星见雅', ('星见鸦',), 2, True)
    edit('星见雅很强', 'third', 'other')
    assert store.accept(card.ids, 'game', expected=dict(card.expected), project_id='film', add_mapping=lambda *a, **kw: True) == 1
    assert harvest(store).accepted_terms == ('星见雅',) and not harvest(store, 'other').accepted_terms


@pytest.mark.parametrize(('protocol', 'wire_mode'), [('openai_compatible_chat', 'chat.completions'), ('responses', 'responses')])
def test_keyed_distill_uses_configured_protocol_without_network(store, monkeypatch, protocol, wire_mode):
    from twobyteasr.providers import llm_adapter
    record(store, token='one')
    calls = []
    def wire(messages, **kwargs):
        calls.append(kwargs)
        item, = json.loads(messages[1]['content'])
        return json.dumps({'items': [dict(id=item['id'], keep=True, category='角色名', definition='已核对角色名')]})
    monkeypatch.setattr(llm_adapter, 'audited_bounded_request', wire)
    result = harvest(store, endpoint={'provider': 'custom', 'model': 'test', 'url': 'offline', 'api_key': 'test-only', 'protocol': protocol})
    assert result.mode == 'AI＋本地提纯' and result.cards[0].definition == '已核对角色名'
    call, = calls
    assert (call['request_mode'], call['stage'], call['timeout']) == (wire_mode, 'glossary_distill', 18)
    assert call['_total_deadline'] <= monotonic() + 18 and call['max_tokens'] == 1200


@pytest.fixture
def formal(tmp_path, monkeypatch):
    import subtitle_core as legacy
    from tests.test_glossary_autosave import _library
    path = tmp_path / 'formal.json'
    monkeypatch.setattr(legacy, 'LEARNED_TERMS_PATH', str(path))
    game = _library('原神', '那维莱特')
    other = _library('绝区零', '星见雅')
    return path, game, other


def _accept(store, card, destination, category='角色名'):
    """The harvest window's / scheme card's 「收下」 as they call it: the card as found."""
    from twobyteasr.glossary.glossary_harvest_ui import accept_cards
    return accept_cards(store, 'film', [(card, destination, category, card.aliases, card.term)])


def test_atomic_harvest_existing_alias_category_and_stale_selection(formal, store, monkeypatch):
    import subtitle_core as legacy
    from tests.test_glossary_autosave import _rows
    path, game, other = formal
    prior, writes = path.read_bytes(), []
    atomic = legacy.atomic_write_json
    def observe(pathname, payload):
        writes.append(pathname)
        return atomic(pathname, payload)
    monkeypatch.setattr(legacy, 'atomic_write_json', observe)
    for alias in ('那维来特', '那维莱忒'):
        silent.capture(store, alias, '那维莱特', project_id='film', ids=(game,), origin='search_replace')
    card, = harvest(store).cards
    assert path.read_bytes() == prior and len(card.ids) == 2
    message = _accept(store, card, game)
    assert message.startswith('已收进「') and '」2 个' in message and '未收下' not in message
    assert writes == [str(path)] and harvest(store).accepted == 1
    assert '本片收下：那维莱特' in harvest(store).summary
    assert all(row['accepted_definition'] == card.definition for row in store.load()['candidates'])
    mappings = _rows(game)
    assert all((alias, '那维莱特') in mappings for alias in card.aliases)
    assert _rows(other) == {('星见雅', '星见雅')}
    def find_mappings(data):
        if isinstance(data, dict):
            if 'from' in data and 'to' in data:
                yield data
            for value in data.values():
                yield from find_mappings(value)
        elif isinstance(data, list):
            for value in data:
                yield from find_mappings(value)
    assert {row['category'] for row in find_mappings(json.loads(path.read_bytes()))
            if row['from'] in card.aliases} == {'角色名'}
    silent.capture(store, '福宁娜', '芙宁娜', project_id='film', ids=(game,), origin='search_replace')
    stale, = harvest(store).cards
    store.edit_candidate(stale.ids[0], '福宁那', '芙宁娜', other)
    before = path.read_bytes()
    with pytest.raises(ValueError, match='证据已变化'):
        _accept(store, stale, game)
    with pytest.raises(ValueError, match='证据已变化'):
        store.ignore(stale.ids, project_id='film', expected=dict(stale.expected))
    assert path.read_bytes() == before


def test_harvest_refuses_conflict_or_failed_atomic_write(formal, store, monkeypatch):
    import subtitle_core as legacy
    path, game, _ = formal
    legacy.add_learned_mapping(game, '那维来特', '星见雅', origin='手动')
    before = path.read_bytes()
    for alias, target in [('那维来特', '那维莱特'), ('福宁娜', '芙宁娜')]:
        silent.capture(store, alias, target, project_id='film', ids=(game,), origin='search_replace')
    cards = {card.term: card for card in harvest(store).cards}
    message = _accept(store, cards['那维莱特'], game)
    assert message.startswith('没有收下。') and '冲突' in message
    def fail(*args):
        raise OSError('disk full')
    monkeypatch.setattr(legacy, 'atomic_write_json', fail)
    message = _accept(store, cards['芙宁娜'], game)
    assert message.startswith('没有收下。') and 'disk full' in message
    assert path.read_bytes() == before and len(harvest(store).cards) == 2


def test_new_film_multiple_domains_unique_evidence_and_verified_cache(formal, tmp_path):
    import subtitle_core as legacy
    from twobyteasr.glossary.auto_domain_matcher import Domain, match_domains, _batch, _cached_ocr
    _, game, other = formal
    domains = (Domain(game, '原神', ('通用', '共享词条', '那维莱特')), Domain(other, '绝区零', ('共享词条', '星见雅')),
               Domain('ring', 'Elden Ring'), Domain('not', 'game'))
    assert not match_domains(domains, 'gameplay.mp4', '共享词条，通用', '角色')
    assert not match_domains(domains, 'elden ringmaster.mp4')
    assert [item.id for item in match_domains(domains, 'Elden Ring_4.mp4')] == ['ring']
    matches = match_domains(domains, '原神联动.mp4', '那维莱特', '星见雅')
    assert [item.id for item in matches] == [game, other] and '画面' in matches[1].reasons[0]
    same_title = (*domains, Domain('legacy-game', '原神', ('派蒙',)))
    assert not match_domains(same_title, '原神联动.mp4')
    assert [item.id for item in match_domains(same_title, '原神联动.mp4', '那维莱特')] == [game]
    media = tmp_path / '新片.wav'; media.write_bytes(b'fixture')
    media.with_suffix('.srt').write_text('1\n00:00:00,000 --> 00:00:01,000\n那维莱特来了', encoding='utf-8')
    media.with_suffix('.ocr.txt').write_text('星见雅', encoding='utf-8')
    assert set(_batch(legacy, (media,), domains[:2])) == {game, other}
    folder = tmp_path / 'index' / ('a' * 64); folder.mkdir(parents=True)
    stat = media.stat()
    identity = [3, os.path.normcase(str(media.resolve())), stat.st_size, stat.st_mtime_ns, 0, 0, 'zh', 1]
    manifest = {'identity': identity, 'frames':[{'lines':[{'text':'星见雅'}]}]}
    (folder / 'index.json').write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
    assert '星见雅' in _cached_ocr(folder.parent, (media,))[media]
    os.utime(media, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000_000))
    assert not _cached_ocr(folder.parent, (media,))


def wait_until(predicate, timeout=5):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    end = monotonic() + timeout
    while monotonic() < end:
        QApplication.processEvents()
        if predicate():
            return
        QTest.qWait(20)
    assert predicate()


def screenshot(widget, name):
    folder = os.environ.get('W2C_CAPTURE_DIR')
    if folder:
        assert widget.grab().save(str(Path(folder) / (name + '.png')))


def test_intake_rejects_late_result_after_manual_empty_or_new_batch(monkeypatch):
    from concurrent.futures import Future
    from PySide6.QtWidgets import QApplication, QWidget
    from twobyteasr.glossary import auto_domain_matcher as matcher
    app = QApplication.instance() or QApplication([])
    window = QWidget(); window.legacy = SimpleNamespace(RUNTIME_SETTINGS={'glossary':{'enabled_glossary_ids':[]}})
    window._refresh_glossary_chips = lambda **kwargs: None
    jobs = []
    def submit(*args):
        future = Future(); future.set_running_or_notify_cancel(); jobs.append(future); return future
    monkeypatch.setattr(matcher, '_pool', SimpleNamespace(submit=submit))
    select = matcher.IntakeMatcher(window)
    catalog = (('a', '原神', ''), ('b', '绝区零', ''))
    select.update(['原神1.mp4'], catalog)
    assert select.effective([]) == ['a']
    select.override(); jobs[0].set_result(('a','b')); select.poll()
    assert select.effective([]) == []
    select.update(['原神1.mp4','绝区零2.mp4'], catalog)
    assert select.effective([]) == [] and len(jobs) == 1
    select.update(['原神3.mp4'], catalog); select.update(['绝区零4.mp4'], catalog)
    jobs[1].set_result(('a',)); select.poll()
    assert select.effective([]) == ['b']
    jobs[2].set_result(('b','a')); select.poll()
    assert select.effective([]) == ['b','a'] and not matcher.saved_ids(window.legacy)
    window.close(); window.deleteLater(); app.processEvents()


@pytest.fixture
def studio(tmp_path, monkeypatch, store, formal):
    from tests.test_studio_cue_controller import _app, _page, _finish
    from twobyteasr.design.theme_manager import apply_application_theme
    from tests.test_studio_learning_integration import _seed_text
    monkeypatch.setenv('2BYTEASR_USER_DATA_ROOT', str(tmp_path / 'local'))
    apply_application_theme(_app())
    page = _page(tmp_path, monkeypatch)
    page._learning_store = store
    page.project.glossary_ids = [formal[1]]
    _seed_text(page, 'a', '那维来特登场')
    _seed_text(page, 'b', '福宁娜登场')
    page.resize(1360, 800)
    page._set_hub_toolbar_mode(False)
    page.show()
    page.select_cue('a')
    try:
        yield page
    finally:
        if page._term_harvest.panel is not None:
            page._term_harvest.panel.close()
        visual = getattr(page, '_visual_context_panel', None)
        if visual is not None:
            visual.close()
        page.hide()
        _finish(page)


def test_real_studio_edits_badge_and_one_click_receipt(studio, store, formal):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget
    from tests.test_glossary_autosave import _rows
    from twobyteasr.studio.studio_find_replace import replace_all
    page, flow = studio, studio._term_harvest
    path, game, _ = formal
    before = path.read_bytes()
    for text in ('那维莱特', '那维莱特登场'):
        page.cue_text.setPlainText(text)
    page.select_cue('b')
    assert replace_all(page, needle='福宁娜', replacement='芙宁娜', scope='all')[0] == 1
    # 2026-12-20: the entry left the title bar for the subtitle list: a row above the list and a small
    # button beside the list's title (studio/term_strip.py).
    wait_until(lambda: flow.badge is not None and flow.badge.count == 2 and '2' in flow.badge.text())
    strip = page.term_entry.strip
    assert flow.badge is page.term_entry.chip and page._studio_command_layout.indexOf(flow.badge) < 0
    assert strip.isVisible() and '2' in strip.pill.text()
    assert flow.badge.isVisible() and flow.panel is None and QApplication.activeModalWidget() is None
    assert flow.badge.width() >= flow.badge.fontMetrics().horizontalAdvance(flow.badge.text()) + 16
    assert path.read_bytes() == before
    screenshot(page.cue_list_panel, 'studio-badge')
    QTest.mouseClick(flow.badge, Qt.MouseButton.LeftButton)
    panel = flow.panel
    # 2026-12-10: the product's own rounded window (studio/term_harvest_window.py), list left, detail right.
    wait_until(lambda: len(panel.rows) == 2)
    assert panel.isVisible() and not panel.isModal() and panel.findChild(QWidget, 'roundedDialogRoot') is not None
    screenshot(panel, 'studio-harvest')
    furina = next(row for row in panel.rows if row.card.term == '芙宁娜')
    for row in panel.rows:
        row.check.setChecked(row is furina)
    QTest.mouseClick(panel.skip_button, Qt.MouseButton.LeftButton)
    wait_until(lambda: len(panel.rows) == 1 and '略过 1 个' in panel.summary.text())
    assert path.read_bytes() == before
    row = panel.rows[0]
    row.check.setChecked(True)
    QTest.mouseClick(row, Qt.MouseButton.LeftButton)
    card = row.card
    assert panel.current is card and panel.state[tuple(card.ids)]['destination'] == game
    QTest.mouseClick(panel.category_buttons['梗词'], Qt.MouseButton.LeftButton)
    QTest.mouseClick(panel.accept_button, Qt.MouseButton.LeftButton)
    wait_until(lambda: '已收进「原神」1 个' in panel.notice.text() and '本片收下：那维莱特' in panel.bubble.toolTip())
    assert panel.pages.currentIndex() == 1 and '收下 1 个，略过 1 个' in panel.bubble.text()
    assert ('那维来特', '那维莱特') in _rows(game) and ('福宁娜','芙宁娜') not in _rows(game)
    assert [cue.text for cue in page.project.cues] == ['那维莱特登场','芙宁娜登场']
    accepted = next(row for row in store.load()['candidates'] if row['status'] == 'accepted')
    assert accepted['accepted_category'] == '梗词' and card.high


@pytest.mark.parametrize('source', ['本地 OCR', 'Nex-N2.6'])
def test_real_visual_only_explicit_adoption_contributes(studio, store, tmp_path, source):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage
    from PySide6.QtTest import QTest
    from twobyteasr.recognition import visual_context as vision
    from twobyteasr.studio.visual_context_ui import _Scope, open_visual_panel
    page = studio
    panel = open_visual_panel(page, 'nex')
    original = next(cue for cue in vision.snapshots(page.project) if '那维' in cue.text)
    thumb = tmp_path / 'shot.png'
    image = QImage(40, 40, QImage.Format.Format_RGB32); image.fill(Qt.GlobalColor.darkBlue)
    assert image.save(str(thumb))
    frame = vision.EvidenceFrame(vision.PictureSpan('shot', str(thumb), 0, 1200, 0, 1200), 400, 400, str(thumb))
    row = vision.VisualCorrectionSuggestion(original, '那维莱特登场', '角色：那维莱特', frame, .96, source)
    panel.evidence_scope = _Scope.read(page.project, 0, 1200)
    setattr(panel, 'local' if source == '本地 OCR' else 'cloud', (row,))
    panel._refresh(); panel.lists[1].setCurrentRow(0)
    assert panel.adopt.isEnabled() and not harvest(store, page.project.project_id).cards
    QTest.mouseClick(panel.adopt, Qt.MouseButton.LeftButton)
    assert '已采纳 1 条' in panel.status.text() and page.project.cues[0].text == row.replacement
    card, = harvest(store, page.project.project_id).cards
    assert source in card.visuals[0] and card.hits == 1
    page.undo_stack.undo()
    assert not harvest(store, page.project.project_id).cards and page.project.cues[0].text == row.original
    page.undo_stack.redo()
    assert harvest(store, page.project.project_id).cards[0].hits == 1


def test_real_home_drop_multi_domain_and_manual_empty(formal, tmp_path, monkeypatch):
    import wave
    from copy import deepcopy
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    import subtitle_core as legacy
    from twobyteasr.app import ui
    from twobyteasr.glossary.auto_domain_matcher import saved_ids
    from twobyteasr.design.theme_manager import apply_application_theme
    _, game, other = formal
    monkeypatch.setattr(legacy, 'RUNTIME_SETTINGS', deepcopy(legacy.RUNTIME_SETTINGS))
    legacy.RUNTIME_SETTINGS['glossary'].update(enabled_glossary_ids=[], enable_domain_terms=False)
    monkeypatch.setattr(ui, 'save_runtime_settings', lambda *_: None)
    media = tmp_path / '原神联动.wav'
    with wave.open(str(media), 'wb') as audio:
        audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed')); audio.writeframes(bytes(3200))
    legacy.add_learned_mapping(game, '雪夜裁判长', '雪夜裁判长', category='角色', origin='手动')
    media.with_suffix('.asr.txt').write_text('雪夜裁判长和星见雅登场', encoding='utf-8')
    app = QApplication.instance() or QApplication([])
    apply_application_theme(app)
    window = ui.MainWindow([], legacy, object(), None)
    try:
        window.resize(1400, 900); window.show(); window._ensure_recognition_page()
        window._import_dropped_media([str(media)])
        wait_until(lambda: bool(window.media_paths))
        assert {game, other} <= {row[0] for row in getattr(window, '_domain_catalog', ())}
        wait_until(lambda: window._domain_matcher.pending is None)
        assert set(window._enabled_glossary_ids()) == {game, other}, window._domain_matcher.recommended
        assert not saved_ids(legacy) and window._task_glossary_selection() == ((), False)
        window.terms.setChecked(True)
        assert set(window._task_glossary_selection()[0]) == {game, other}
        screenshot(window.content_profile_card, 'home-matched-libraries')
        for identity in (game, other):
            tile = next(tile for tile in window.home_content.tiles.tiles if tile.entry and tile.entry.identity == identity)
            assert tile.chosen
            QTest.mouseClick(tile, Qt.MouseButton.LeftButton)
        assert window._domain_matcher.manual and window._enabled_glossary_ids() == [] and not saved_ids(legacy)
        window._refresh_media_summary()
        assert not window._task_glossary_selection()[0]
    finally:
        window.close(); window.deleteLater(); app.processEvents()
