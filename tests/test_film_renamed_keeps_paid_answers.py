"""A film that was renamed or moved keeps what was paid for it.

2026-12-25. The cache folder was named after the path and the time of change as well as the content, and the file name
stands in the requests: after a rename every piece, every proofreading batch and every paid search was sent again.
Only the sending is replaced here; the prompts, the keys and the folders are the program's own.
"""
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
from types import SimpleNamespace

import numpy as np
import pytest

import subtitle_core  # noqa: F401
from tests.test_stage9_cache_and_budget import context  # noqa: F401
from tests.test_terminology_polish_budget import cue
from twobyteasr.recognition import asr, cache, film_cache
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.subtitle_rules import polishing


@pytest.fixture
def root(tmp_path, monkeypatch):
    folder = tmp_path / 'cache'
    folder.mkdir()
    monkeypatch.setattr(cache, 'CACHE_ROOT', str(folder))
    return folder


@pytest.fixture
def film(tmp_path):
    path = tmp_path / 'films' / 'OBS 2026-12-24 直播.mp4'
    path.parent.mkdir()
    path.write_bytes(b'picture and sound' * 4000)
    return path


def opened(path):
    return cache.media_cache_context(str(path))


def result(context, name='primary_api.json'):
    (Path(context['cache_dir']) / name).write_text(json.dumps(dict(identity=context['identity'])), 'utf-8')


# ---- the folder ---------------------------------------------------------------------------------

def test_renamed_moved_touched_and_copied_films_go_on_in_their_folder(root, film, capsys):
    first = opened(film)
    result(first)
    renamed = film.rename(film.with_name('抽卡.mp4'))
    second = opened(renamed)
    assert second['cache_dir'] == first['cache_dir'] and second['identity'] == first['identity']
    assert second['film']['name'] == '抽卡' and second['film']['earlier_names'] == ('OBS 2026-12-24 直播',)
    assert second['film']['identity']['path'].endswith('抽卡.mp4')
    assert '不重新付' in capsys.readouterr().out
    (film.parent / '整理好').mkdir()
    moved = Path(shutil.move(renamed, film.parent / '整理好' / renamed.name))
    assert opened(moved)['cache_dir'] == first['cache_dir']
    os.utime(moved, (1_700_000_000, 1_700_000_000))
    assert opened(moved)['cache_dir'] == first['cache_dir']
    copied = shutil.copyfile(moved, film.with_name('另一份.mp4'))
    assert opened(copied)['cache_dir'] == first['cache_dir']
    assert opened(copied)['film']['earlier_names'] == ('OBS 2026-12-24 直播', '抽卡')
    capsys.readouterr()
    opened(copied)
    assert '不重新付' not in capsys.readouterr().out, 'said once, when the folder is found'


def test_another_content_or_another_track_never_shares_a_folder(root, film):
    first = opened(film)
    result(first)
    other = film.with_name('抽卡.mp4')
    other.write_bytes(film.read_bytes()[:-1] + b'!')
    assert opened(other)['cache_dir'] != first['cache_dir']
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    copied = shutil.copyfile(film, film.with_name('第二轨.mp4'))
    track = media_identity_for_task(copied, selection=dict(ordinal=1, stream_index=2))
    assert film_cache.open_folder(root, track, '第二轨')['cache_dir'] != first['cache_dir']


def test_a_film_with_its_own_results_keeps_its_folder(root, film):
    """An unfinished task is bound to the folder it began in."""
    result(opened(film))
    copied = shutil.copyfile(film, film.with_name('抽卡.mp4'))
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    own = root / film_cache.folder_name(media_identity_for_task(copied))
    (own / 'speaker-evidence').mkdir(parents=True)
    (own / 'speaker-evidence' / 'request-ranges.json').write_text('[]', 'utf-8')
    context = opened(copied)
    assert context['cache_dir'] == str(own) and context['film']['earlier_names'] == ()


def test_only_the_decoded_sound_is_no_result(root, film):
    first = opened(film)
    result(first)
    copied = shutil.copyfile(film, film.with_name('抽卡.mp4'))
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    own = root / film_cache.folder_name(media_identity_for_task(copied))
    own.mkdir()
    (own / 'audio_16k.npy').write_bytes(b'sound')
    assert opened(copied)['cache_dir'] == first['cache_dir']


@pytest.mark.parametrize('proof', ['audio_meta.json', 'polished.json', 'api_batches/polished/one.json'])
def test_folders_from_before_this_version_are_found(root, film, proof):
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    identity = media_identity_for_task(film)
    old = root / film_cache.folder_name(identity)
    (old / proof).parent.mkdir(parents=True)
    (old / proof).write_text(json.dumps(dict(identity=identity)), 'utf-8')
    (old / 'speaker-evidence').mkdir()
    (old / 'speaker-evidence' / 'chunk0-original.json').write_text('{}', 'utf-8')
    context = opened(film.rename(film.with_name('抽卡.mp4')))
    assert context['cache_dir'] == str(old) and context['identity'] == identity


def test_a_folder_that_proves_no_film_is_left_alone(root, film):
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    identity = media_identity_for_task(film)
    wrong = root / ('0' * 24)
    wrong.mkdir()
    for name in ('audio_meta.json', 'polished.json'):
        (wrong / name).write_text(json.dumps(dict(identity=identity)), 'utf-8')
    damaged = root / ('1' * 24)
    damaged.mkdir()
    (damaged / 'film.json').write_bytes(b'\0' * 40)
    (damaged / 'polished.json').write_text('[1, 2', 'utf-8')
    before = sorted(str(p.relative_to(wrong)) for p in wrong.rglob('*'))
    context = opened(film)
    assert context['cache_dir'] == str(root / film_cache.folder_name(identity))
    assert sorted(str(p.relative_to(wrong)) for p in wrong.rglob('*')) == before


def test_the_fullest_folder_wins_and_a_vanished_one_is_forgotten(root, film):
    from twobyteasr.recognition.recognition_result import media_identity_for_task
    folders = []
    for number, name in enumerate(('甲.mp4', '乙.mp4')):
        copied = shutil.copyfile(film, film.with_name(name))
        identity = media_identity_for_task(copied)
        folder = root / film_cache.folder_name(identity)
        folder.mkdir()
        for index in range(1 + 4 * (1 - number)):
            (folder / f'stage{index}.json').write_text(json.dumps(dict(identity=identity)), 'utf-8')
        folders.append(folder)
    context = opened(film)
    assert context['cache_dir'] == str(folders[0])
    shutil.rmtree(folders[0])
    assert opened(film)['cache_dir'] == str(folders[1])
    shutil.rmtree(folders[1])
    context = opened(film)
    assert context['identity']['path'].endswith('直播.mp4') and context['film']['earlier_names'] == ()


def test_a_note_that_cannot_be_written_stops_nothing(root, film, monkeypatch):
    result(opened(film))
    renamed = film.rename(film.with_name('抽卡.mp4'))
    def full(*_):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr('twobyteasr.storage.atomic_files.write_text_atomic', full)
    assert opened(renamed)['film']['earlier_names'] == ('OBS 2026-12-24 直播',)


# ---- the cloud recognizer -----------------------------------------------------------------------

SERVICES = [
    dict(provider='siliconflow', protocol='openai_transcription', model='some/asr'),
    dict(provider='openrouter_word', protocol='openrouter_verbose_json', model='microsoft/mai-transcribe-2.5'),
]
PIECES = [dict(start=i, end=i + 1, audio=(np.full(16000, i / 10., dtype=np.float32), 16000)) for i in range(6)]


@pytest.fixture
def service(monkeypatch):
    asked = []
    def answer(audio, prompt, *, endpoint, **_):
        index = endpoint['language_request_index']
        if index in answer.broken:
            raise asr.CancelledError('stopped here')
        asked.append((index, prompt))
        return dict(text=f'第{index}句', segments=[dict(start=0., end=.9, text=f'第{index}句')], words=[])
    answer.broken = set()
    monkeypatch.setattr(asr, 'call_qwen_asr_api', answer)
    monkeypatch.setattr(asr, 'CLOUD_BATCH_WORKERS', 1)
    return SimpleNamespace(asked=asked, answer=answer)


def recognise(path, endpoint, language='zh'):
    with activate_runtime_context(RuntimeContext(requested_language=language)):
        rows = asr._transcribe_qwen_api(str(path), PIECES, _endpoint=dict(
            endpoint, url='https://example.invalid/v1/audio/transcriptions', api_key='not-a-key'))
    return [row['text'] for row in rows]


@pytest.mark.parametrize('endpoint', SERVICES, ids=['short pieces', 'MAI'])
def test_paid_pieces_are_not_sent_again_under_another_name(root, film, service, endpoint):
    text = recognise(film, endpoint)
    assert len(service.asked) == 6 and '《OBS 2026-12-24 直播》' in service.asked[0][1]
    service.asked.clear()
    path = film
    for name in ('抽卡.mp4', '抽卡 第二次改名.mp4'):
        path = path.rename(path.with_name(name))
        assert recognise(path, endpoint) == text and not service.asked, name
    # Another model, another account's service or another language is another question.
    recognise(path, dict(endpoint, model='another/asr'))
    assert service.asked


def test_an_interrupted_film_sends_only_the_rest_after_a_rename(root, film, service):
    service.answer.broken = {4, 5}
    with pytest.raises(asr.CancelledError):
        recognise(film, SERVICES[0])
    done = {index for index, _ in service.asked}
    assert done == {0, 1, 2, 3}
    service.asked.clear()
    service.answer.broken = set()
    renamed = film.rename(film.with_name('抽卡.mp4'))
    assert len(recognise(renamed, SERVICES[0])) == 6
    assert {index for index, _ in service.asked} == {4, 5}
    assert all('《抽卡》' in prompt for _, prompt in service.asked), 'new questions carry the present name'
    service.asked.clear()
    recognise(renamed.rename(film.with_name('第三个名字.mp4')), SERVICES[0])
    assert not service.asked, 'answers asked under two different names are both found'


def test_the_old_name_in_a_repeated_prompt_is_still_left_out(root, film, monkeypatch):
    """The recognizer sometimes writes its prompt down; the saved answer holds the name of that time."""
    from twobyteasr.providers import asr_api_process
    result(opened(film))
    prompt = asr.build_qwen_asr_context(str(film))
    renamed = film.rename(film.with_name('抽卡.mp4'))
    opened(renamed)
    monkeypatch.setattr(asr, '_run_isolated_asr_worker', lambda *a, **k: dict(results=[
        dict(start=0., end=1., text=prompt), dict(start=1., end=2., text='真的说过的话')]))
    monkeypatch.setattr('twobyteasr.providers.llm_config.validate_qwen_asr_endpoint', lambda endpoint: None)
    context = RuntimeContext(requested_language='zh', asr_settings_snapshot=dict(models={}, switches={}),
                             asr_endpoint_snapshot=dict(SERVICES[0], url='https://example.invalid/v1', api_key='x'))
    with activate_runtime_context(context):
        rows = asr_api_process.transcribe(str(renamed), PIECES[:2])
    assert [row['text'] for row in rows] == ['真的说过的话']


# ---- AI proofreading ----------------------------------------------------------------------------

class Stopped(BaseException):
    """The program ends in the middle of a request."""


@pytest.fixture
def editor(monkeypatch):
    calls, broken = [], set()
    def complete(messages, **_):
        body = json.loads(messages[1]['content'])
        ids = [item['id'] for item in body['cues']]
        if broken & set(ids):
            raise Stopped
        calls.append((ids, messages[1]['content']))
        return json.dumps(dict(checked_ids=ids, cues=[]))
    monkeypatch.setattr('twobyteasr.providers.ai_providers.provider_for_stage',
                        lambda *a, **k: SimpleNamespace(complete=complete))
    return SimpleNamespace(calls=calls, broken=broken)


def test_proofread_batches_are_not_sent_again_under_another_name(context, root, film, editor, monkeypatch):  # noqa: F811
    monkeypatch.setattr(polishing, 'correction_batches', lambda rows, snapshot: [[row] for row in rows])
    rows = lambda: [cue(i, f'第{i}段普通解说') for i in range(1, 5)]
    editor.broken.update({3, 4})
    with pytest.raises(Stopped):
        polishing.polish_subtitles(rows(), film.stem, opened(film), max_workers=1)
    done = sorted(ids[0] for ids, _ in editor.calls)
    assert done == [1, 2] and film.stem in editor.calls[0][1]
    editor.calls.clear()
    editor.broken.clear()
    renamed = film.rename(film.with_name('抽卡.mp4'))
    polished = polishing.polish_subtitles(rows(), renamed.stem, opened(renamed), max_workers=1)
    assert sorted(ids[0] for ids, _ in editor.calls) == [3, 4] and len(polished) == 4
    assert all('抽卡' in text and film.stem not in text for _, text in editor.calls)


@pytest.mark.parametrize('length', [60, 320], ids=['one request a line', 'several requests a line'])
def test_finished_parts_of_a_split_batch_are_found_too(context, root, film, editor, monkeypatch, length):  # noqa: F811
    rows = [cue(i, f'这段中文测验 {i}' + str(i) * length) for i in (101, 102, 103)]
    def ask(rows, path, **more):
        background = f'游戏解说; 素材标题：{path.stem}。已确认且语境适用的别名按词库规范名称'
        return polishing.call_correction_api(rows, [], '前文', '后文', path.stem, background, [], [], [], **more)
    # So little room that every line needs a request of its own.
    from twobyteasr.providers.provider_input_budget import POLICIES, prepare_input
    _, report = prepare_input(ask(rows[:1], film, _messages_only=True), max_tokens=4096, operation='polish')
    monkeypatch.setitem(POLICIES, 'polish', replace(POLICIES['polish'], input_tokens=report['input_token_estimate'] + 80))
    def call(path):
        return ask(rows, path, _cache_context=opened(path), batch_index=1, batch_total=1)
    editor.broken.add(103)
    with pytest.raises(Stopped):
        call(film)
    assert {ids[0] for ids, _ in editor.calls} == {101, 102} and all(len(ids) == 1 for ids, _ in editor.calls)
    editor.calls.clear()
    editor.broken.clear()
    assert call(film.rename(film.with_name('抽卡.mp4'))).succeeded == {101, 102, 103}
    assert {ids[0] for ids, _ in editor.calls} == {103}


# ---- the same film once more ---------------------------------------------------------------------

def compared(rows, moment):
    """Every run compares the recognizers again and notes when."""
    from twobyteasr.subtitle_rules.correction_safety import apply_reference_consensus_corrections
    rows = apply_reference_consensus_corrections(rows)
    for row in rows:
        assert row.caption_arbitration['timestamp']
        row.caption_arbitration['timestamp'] = f'2026-12-25T08:00:0{moment}.000001+00:00'
    return rows


def test_another_run_of_the_same_film_asks_the_ai_nothing(context, root, film, editor):  # noqa: F811
    folder = opened(film)
    for moment in (1, 2):
        rows = compared([cue(i, f'第{i}段普通解说') for i in range(1, 5)], moment)
        answered = polishing.polish_subtitles(rows, film.stem, folder)
        assert len(editor.calls) == 1, 'the moment of the comparison is no part of the question'
        assert [row.text for row in answered] == [f'第{i}段普通解说' for i in range(1, 5)]
    changed = compared([cue(i, f'第{i}段另外的解说') for i in range(1, 5)], 3)
    polishing.polish_subtitles(changed, film.stem, folder)
    assert len(editor.calls) == 2, 'other words are another question'


@pytest.mark.parametrize('stage', ['polished', 'pause_marks'])
def test_a_finished_step_is_found_by_the_next_run(context, root, film, stage):  # noqa: F811
    folder, runs = opened(film), []
    def run(text, moment):
        rows = subtitle_core.serialize_segments(compared([cue(1, text)], moment))
        return cache.run_cached_stage(stage, folder, lambda: runs.append(moment) or [text],
                                      extra_signature=dict(segments=rows, prompt='v1'))
    assert run('普通解说', 1) == run('普通解说', 2) == ['普通解说'] and runs == [1]
    assert run('另外的解说', 3) == ['另外的解说'] and runs == [1, 3]


def test_a_task_begun_before_keeps_its_paid_batches(context, root, film, monkeypatch):  # noqa: F811
    """A resumed task brings its rows back with their moments; its batches were saved under keys that hold them."""
    folder, runs = opened(film), []
    rows = subtitle_core.serialize_segments(compared([cue(1, '普通解说')], 1))
    def ask():
        return cache.run_cached_api_batch('polished', folder, dict(batch=rows, media_title=film.stem),
                                          lambda: runs.append(1) or ['答案'])
    with pytest.MonkeyPatch.context() as before:
        before.setattr(cache, 'settled', lambda question: question)
        ask()
    assert ask() == ['答案'] and len(runs) == 1


# ---- what else reads the folder -----------------------------------------------------------------

def test_paid_word_choice_is_found_under_the_earlier_name(context, root, film, editor):  # noqa: F811
    from twobyteasr.glossary import deepseek_term_check
    from twobyteasr.providers.provider_input_budget import RetryBudget
    asked = []
    snapshot = context[1].provider_snapshot
    def pick(path):
        return deepseek_term_check.pick_terms(snapshot, [dict(term='锁暝', contexts=[dict(text='锁暝来了')])],
            f'游戏解说; 素材标题：{path.stem}。', budget=RetryBudget(1, total_seconds=5), cancelled=lambda: False,
            cache_context=opened(path))
    def complete(messages, **_):
        asked.append(messages)
        return json.dumps(dict(terms=[dict(term='锁暝', guess='鎖暝')]))
    editor_module = 'twobyteasr.providers.ai_providers.provider_for_stage'
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(editor_module, lambda *a, **k: SimpleNamespace(complete=complete))
        assert pick(film) == {'锁暝': '鎖暝'}
        assert pick(film.rename(film.with_name('抽卡.mp4'))) == {'锁暝': '鎖暝'}
    assert len(asked) == 1


def test_the_report_names_the_film_of_today(root, film):
    from twobyteasr.recognition import reporting
    result(opened(film))
    renamed = film.rename(film.with_name('抽卡.mp4'))
    reporting.begin_media_report(str(renamed), opened(renamed), {})
    try:
        assert reporting._active_report['media']['identity']['path'].endswith('抽卡.mp4')
    finally:
        reporting._active_report = None


def test_only_the_places_of_the_name_change():
    film = dict(film=dict(name='1', earlier_names=('旧名', '1')))
    asked = dict(media_title='1', batch=[dict(id=1, text='第 1 句 1')], span=(0, 1),
                 project_context='场景; 素材标题：1。已确认')
    assert film_cache.earlier_wordings(asked, film) == [dict(asked, media_title='旧名', project_context='场景; 素材标题：旧名。已确认')]
    assert film_cache.earlier_wordings('没有名字的提示', film) == []
    assert film_cache.earlier_wordings(asked, None) == film_cache.earlier_wordings(asked, {}) == []


@pytest.fixture
def proofread(context, root, tmp_path, monkeypatch):
    """The proofreading step by itself, with rows that were just compared (as in every new run); only the sending is replaced."""
    from twobyteasr.glossary import knowledge_base
    ctx = context[1]
    monkeypatch.setattr(knowledge_base, 'root', lambda: tmp_path / 'knowledge')
    state = SimpleNamespace(asked=[], broken=None, runs=0, ctx=ctx)

    def complete(messages, **_options):
        state.asked.append(json.dumps(messages, ensure_ascii=False))
        if state.broken:
            raise state.broken
        return json.dumps(dict(checked_ids=[row['id'] for row in json.loads(messages[1]['content'])['cues']], cues=[]))
    monkeypatch.setattr('twobyteasr.providers.ai_providers.provider_for_stage', lambda *_a, **_k: SimpleNamespace(complete=complete))

    def run(film):
        state.asked.clear()
        state.runs += 1
        ctx.media_path, ctx.job_id = str(film), f'job-{state.runs}'
        rows = [cue(number, f'第{number}段普通解说') for number in range(1, 5)]
        for row in rows:
            row.caption_arbitration = dict(timestamp=f'2026-12-25T08:00:0{state.runs}+00:00', selected='moss')
        folder = cache.media_cache_context(str(film))
        cache.run_cached_stage('polished', folder, lambda: polishing.polish_subtitles(rows, Path(film).stem, folder),
            encoder=subtitle_core.serialize_segments, decoder=subtitle_core.deserialize_segments,
            extra_signature=dict(segments=subtitle_core.serialize_segments(rows)))
        return len(state.asked)
    state.run = run
    return state


def test_background_notes_that_begin_to_apply_reach_the_proofreader(proofread, tmp_path):
    from twobyteasr.glossary import knowledge_base
    film = tmp_path / 'films' / '录像 0001.mp4'
    film.parent.mkdir()
    film.write_bytes(b'picture and sound' * 4000)
    assert proofread.run(film) == 1
    assert proofread.run(film) == 0
    knowledge_base.create('streamer', '小云直播', summary='主播小云，阿白是她的猫。')
    assert proofread.run(film) == 0                                     # the notes are about another film
    (tmp_path / '小云直播').mkdir()
    film = film.rename(tmp_path / '小云直播' / film.name)
    assert proofread.run(film) == 1 and '阿白' in proofread.asked[0]      # moved into the folder they name
    assert proofread.run(film) == 0


def test_an_installed_dictionary_reaches_the_proofreader(proofread, tmp_path, monkeypatch):
    from twobyteasr.glossary import official_dictionary
    film = tmp_path / 'film.mp4'
    film.write_bytes(b'picture and sound' * 4000)
    assert proofread.run(film) == 1
    monkeypatch.setattr(official_dictionary, 'active',
                        lambda _games=(): [SimpleNamespace(info=SimpleNamespace(id='wuwa', revision='2'))])
    monkeypatch.setattr(official_dictionary, 'proofread_hints', lambda *_a, **_k: '\n官方名称「鎖暝」')
    assert proofread.run(film) == 1 and '鎖暝' in proofread.asked[0]
    assert proofread.run(film) == 0


def test_a_refused_key_is_not_remembered_as_the_answer(proofread, tmp_path):
    from twobyteasr.providers.llm_adapter import LLMRequestError
    film = tmp_path / 'film.mp4'
    film.write_bytes(b'picture and sound' * 4000)
    proofread.broken = LLMRequestError('the key was refused', category='authentication_required')
    assert proofread.run(film) >= 1
    proofread.broken = None
    assert proofread.run(film) == 1                                     # the key is in order again
    assert proofread.run(film) == 0


def test_punctuation_that_could_not_be_asked_for_is_asked_for_again():
    from twobyteasr.subtitle_rules.pause_marks import mark_pause_spaces
    rows = [cue(1, '我觉得这一把可能是因为我们前面赢得太顺利了所以大家都放松了')]
    snapshot = SimpleNamespace(timeout_policy=SimpleNamespace(total=30), thinking_protocol='none')
    def refuse(*_a, **_k):
        raise OSError('no network')
    failed = []
    assert [row.text for row in mark_pause_spaces(rows, snapshot, provider=SimpleNamespace(complete=refuse), failed=failed)] == [rows[0].text]
    assert failed
    failed = []
    answer = lambda messages, **_k: json.dumps(dict(lines=json.loads(messages[1]['content'])['lines']), ensure_ascii=False)
    mark_pause_spaces(rows, snapshot, provider=SimpleNamespace(complete=answer), failed=failed)
    assert not failed


def test_the_line_length_the_user_asks_for_makes_a_new_question(context):
    ctx = context[1]
    ctx.task_language = 'zh'
    before = {stage: cache.cache_stage_signature(stage) for stage in ('pause_marks', 'grouped_local')}
    ctx.asr_settings_snapshot = dict(ctx.asr_settings_snapshot or {}, grouping_prompts=dict(zh='每行最多9个字。'))
    for stage, signature in before.items():
        assert cache.cache_stage_signature(stage) != signature


def test_a_copied_film_is_decoded_again_when_only_its_sound_was_cleaned(root, tmp_path):
    import wave
    from twobyteasr.recognition.streaming_audio import RATE, StreamingAudio
    film = tmp_path / 'live.wav'
    with wave.open(str(film), 'wb') as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(RATE)
        sound.writeframes((np.sin(np.arange(RATE * 12) * .13) * 12000).astype('<i2').tobytes())

    def decode(path, meanwhile=lambda: None):
        found = cache.media_cache_context(str(path))
        meanwhile()
        producer = StreamingAudio(path, found, RATE * 12, single_seconds=1, max_seconds=4, search_seconds=.1)
        producer.start()
        try:
            return len(producer.complete_audio()), found['cache_dir']
        finally:
            producer.close()
    with activate_runtime_context(RuntimeContext()):
        first = decode(film)
        for name in ('audio_16k.npy', 'audio_meta.json'):           # what the storage page removes
            (Path(first[1]) / name).unlink()
        copy = tmp_path / 'another disk.wav'
        shutil.copyfile(film, copy)
        os.utime(copy, (1.7e9, 1.7e9))
        assert decode(copy) == first == (RATE * 12, first[1])
        for name in ('audio_16k.npy', 'audio_meta.json'):
            (Path(first[1]) / name).unlink()
        with pytest.raises(RuntimeError, match='源媒体已变化'):        # a file that changes meanwhile is still refused
            decode(copy, lambda: os.utime(copy, (1.6e9, 1.6e9)))


def test_a_folder_is_read_once_when_a_recognizer_opens_one_per_piece(tmp_path, monkeypatch):
    root = tmp_path / 'cache'
    for number in range(30):
        film_cache.open_folder(root, dict(path=f'piece-{number}', size=1, mtime_ns=1, sha256=f'{number:064x}'), f'piece-{number}')
    read, real = [], film_cache._owner
    monkeypatch.setattr(film_cache, '_owner', lambda folder: read.append(folder) or real(folder))
    for number in range(30, 40):
        film_cache.open_folder(root, dict(path=f'piece-{number}', size=1, mtime_ns=1, sha256=f'{number:064x}'), f'piece-{number}')
    assert len(read) <= 10


def test_a_folder_that_disappears_during_the_search_is_passed_over(tmp_path, monkeypatch):
    root = tmp_path / 'cache'
    old = dict(path='old', size=1, mtime_ns=1, sha256='a' * 64)
    folder = Path(film_cache.open_folder(root, old, 'old')['cache_dir'])
    (folder / 'polished.json').write_text('{}')
    real = film_cache._results
    def gone(where):
        count = real(where)
        if where == folder:
            shutil.rmtree(folder)
        return count
    monkeypatch.setattr(film_cache, '_results', gone)
    opened = film_cache.open_folder(root, dict(old, path='new'), 'new')
    assert Path(opened['cache_dir']).is_dir() and opened['identity']['path'] == 'new'
