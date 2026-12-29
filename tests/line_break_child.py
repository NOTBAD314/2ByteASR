"""``test_line_breaks_survive_an_exit.py`` 用的另一個程序：真的作業系統程序和真的斷句流程，假的服務，合成資料。

``python -m tests.line_break_child <入口> <資料夾> <名字> <第幾個回覆時被強制結束，0＝不結束> [旗標…]``

入口：``page`` 真的工作台按「AI 斷句 全工程」；``retry`` 重試失敗項；``repair`` 交給兔白；``mcp`` 助理預覽；``translation`` 譯文斷句；
``link`` 網路字幕；``film-<語言>`` 辨識流程自己的斷句。
每次送出的句子先記到 ``<資料夾>/asked.jsonl`` 才回答，所以被強制結束也查得到付過什麼。
"""
import contextlib
import json
import os
import signal
import sys
import threading
import time
from pathlib import Path
from unittest import mock

PLACES = '北京 上海 广州 深圳 杭州 成都 武汉 西安 南京 重庆'.split()
PLANS = '我们改去爬山 大家先去吃饭 我想回家休息 他说不用着急 你们快点出发 她在车站等人 老师已经走了 朋友正在路上 司机还没回来 导游带我们走'.split()
LINES = 100


def make_project(folder, name='main', lines=LINES, words=True, translated=False):
    """每句兩小段，各有自己的字詞時間（``words=False``＝沒有）；句子之間隔開一秒以上，所以一句就是一個範圍。"""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    cues, evidence = [], {}
    for index in range(lines):
        first, second, start = PLACES[index % 10] + '今天很热', PLANS[index // 10 % 10], index * 6000
        cues.append(StudioCue(f'c{index}', start, start + 4000, first + second, evidence_refs=[f'e{index}']))
        evidence[f'e{index}'] = {'text': first + second, 'start_ms': start, 'end_ms': start + 4000, 'words': [] if not words else [{'text': first, 'start_ms': start, 'end_ms': start + 1800},
                                           {'text': second, 'start_ms': start + 2100, 'end_ms': start + 4000}]}
    ids = [cue.id for cue in cues]
    project = SubtitleProject(StudioMedia(str(Path(folder) / 'film.mp4'), duration_ms=lines * 6000), cues=cues,
                              asr_evidence=evidence, generation_metadata={
        'job_id': 'job-1', 'language': {'code': 'zh'},
        'segmentation_source_spans': {'cues': {key: {'parts': [{'source_id': 's'}]} for key in ids}},
        'grouping_pending': [{'batch_id': 'b', 'source_segment_ids': ['s']}]})
    if translated:
        from tests.recovery_lab import WORDS
        from twobyteasr.subtitle_rules.subtitle_translation import _empty_container, normalize_target, set_manual
        project.generation_metadata['translation_records'] = _empty_container(normalize_target('en'))
        for index, cue in enumerate(project.cues):
            set_manual(project, cue.id, f'Line {index + 1} waits for the {WORDS[index % 12]} bus', target='en')
    project.validate()
    if not words:                    # 工作台剪過、存過的工程都是這種：每句自己的時間，之後量到的字詞時間記在它身上
        from twobyteasr.timeline.studio_caption_timeline import ensure_independent_captions
        ensure_independent_captions(project)
    return Path(save_project(project, Path(folder) / f'{name}.2byteproj'))


class Service:
    """每第三句說不用斷，其他的從兩小段中間斷開。"""
    provider_id, model = 'stand-in', 'm1'

    def __init__(self, folder, name, dies_at=0, model='m1'):
        self.folder, self.name, self.dies_at, self.model, self.asked = Path(folder), name, dies_at, model, []
        self.questions = []

    def public_identity(self):
        return {'provider': self.provider_id, 'model': self.model}

    def execution_settings(self):
        return {}

    def complete(self, messages, **_options):
        cues = json.loads(messages[-1]['content'])['cues']
        self.asked.append([cue['cue_id'] for cue in cues])
        self.questions += [(cue['text'], cue['start_ms'], cue['end_ms'], cue.get('duration_ms')) for cue in cues]
        with open(self.folder / 'asked.jsonl', 'a', encoding='utf-8') as log:
            log.write(json.dumps({'run': self.name, 'texts': [cue['text'] for cue in cues]}, ensure_ascii=False) + '\n')
        if len(self.asked) == self.dies_at:
            os.kill(os.getpid(), getattr(signal, 'SIGKILL', signal.SIGTERM))
            time.sleep(60)
        self.answered()
        return json.dumps({'results': [self.answer(cue) for cue in cues]})

    def answered(self):
        pass

    def answer(self, cue):
        if len(cue['text']) < 8 or cue['text'][0] in '北深武' or cue['text'].isascii():      # 譯文沒有發聲時間，斷不開，只看要不要再問
            return {'cue_id': cue['cue_id'], 'action': 'keep'}
        return {'cue_id': cue['cue_id'], 'action': 'split', 'split_after_chars': [5]}


@contextlib.contextmanager
def product(service):
    """只換掉服務；其餘都是程式自己的。"""
    settings = {'models': {'group': {}, 'x': 1}}
    with mock.patch('twobyteasr.providers.ai_providers.provider_for_stage', lambda *_, **__: service), \
            mock.patch('twobyteasr.providers.llm_config.text_ai_key_missing', lambda *_: False), \
            mock.patch('twobyteasr.local_mcp.production_text._settings', lambda *_: settings):
        yield settings


@contextlib.contextmanager
def studio_page(path):
    """真的工作台頁面；只有影片和波形不載入。"""
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    page = SubtitleStudioPage()
    with mock.patch.object(page.video, 'load', lambda *_, **__: None), \
            mock.patch.object(page, '_generate_waveform', lambda *_, **__: None):
        page.open_project(path)
        page.test_app = app
        try:
            yield page
        finally:
            worker = getattr(page, '_refine_worker', None)
            if worker and worker.isRunning():
                worker.requestInterruption()
                worker.wait(5000)
            page.close_page()


def measured(project, cue_ids, **_options):
    """代替本機的字詞對齊模型：每句兩小段的時間，和 ``make_project`` 給的一樣。"""
    rows = {}
    for cue in project.cues:
        if cue.id in cue_ids:
            pieces = [(0, 6, cue.start_ms, cue.start_ms + 1800), (6, len(cue.text), cue.start_ms + 2100, cue.end_ms)]
            rows[cue.id] = {'text': cue.text, 'status': 'aligned', 'cue_range_ms': [cue.start_ms, cue.end_ms], 'words': [
                {'text': cue.text[a:b], 'char_start': a, 'char_end': b, 'start_ms': start, 'end_ms': end,
                 'evidence_ref': cue.evidence_refs[0]} for a, b, start, end in pieces]}
    return rows


def until(condition, seconds=120):       # 沒有字的時間時，本機檢查一百多句在 Windows 上要約 50 秒
    from PySide6.QtTest import QTest
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, '等不到'
        QTest.qWait(5)


def break_all(page, **options):
    """按「AI 斷句」並等它做完；回傳這次的任務。"""
    if not page.run_sentence_refine(**{'whole_project': True, **options}):
        return None                                  # 沒有要斷的（例如自動保存已經帶回上次的結果）
    task = page._refine_task
    until(lambda: task.ended is not None and page._refine_worker is None)
    return task


def save(page):
    ended = []
    page.save(on_finished=lambda _path, error: ended.append(error))
    until(lambda: ended)
    assert ended == [None], ended


def rows_of(project):
    return [[cue.text, cue.start_ms, cue.end_ms] for cue in project.cues]


def run(entry, folder, service, *flags):
    """在這個程序裡從 ``entry`` 斷句到底，回傳斷完的字幕。"""
    from twobyteasr.projects.studio_project import load_project
    folder = Path(folder)
    path = folder / 'main.2byteproj'
    if entry == 'page':
        def measure(*args, **options):
            if 'die-measuring' in flags:             # AI 都答完了，本機還在量字的時間
                os.kill(os.getpid(), getattr(signal, 'SIGKILL', signal.SIGTERM))
            return measured(*args, **options)
        with studio_page(path) as page, mock.patch('twobyteasr.studio.studio_realign.measure', measure):
            for flag in flags:
                if flag.startswith('edit:'):         # 開檔後、斷句前，人工先改一句
                    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
                    _, key, text = flag.split(':')
                    page.undo_stack.push(SetCueFieldsCommand(page.project, key, {'text': text}, '改字幕'))
            if any(flag.startswith('type:') for flag in flags):     # 第三批還在等回覆時，人改了字，自動保存後程序沒了
                service.answered = lambda: len(service.asked) == 3 and time.sleep(60)
                assert page.run_sentence_refine(whole_project=True)
                until(lambda: len(service.asked) == 3)
                from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
                for _, key, text in (flag.split(':') for flag in flags if flag.startswith('type:')):
                    page.undo_stack.push(SetCueFieldsCommand(page.project, key, {'text': text}, '改字幕'))
                assert page.flush_autosave()
                os.kill(os.getpid(), getattr(signal, 'SIGKILL', signal.SIGTERM))
            assert not service.asked                 # 打開工程不會自己送出，要人按了才問
            break_all(page)
            if 'die-unsaved' in flags:               # 斷句已經套用，還來不及存
                print(json.dumps({'rows': rows_of(page.project)}, ensure_ascii=False), flush=True)
                os.kill(os.getpid(), getattr(signal, 'SIGKILL', signal.SIGTERM))
            save(page)
            return rows_of(page.project)
    if entry == 'retry':
        import subtitle_core  # noqa: F401 - loaded before the polishing rules, as in the program
        from tests import recovery_lab as lab
        with lab.translation_product():
            page = lab.make_studio(load_project(path), path)
            keep = service.complete

            class Hooked:                            # retry_round 會自己設 after
                def __getattr__(self, name):
                    return getattr(service, name)
            hooked = Hooked()
            hooked.complete = keep
            lab.retry_round(page, hooked, report={}, settings=lambda *_: (None, {'models': {'group': {}}}, hooked))
            return rows_of(load_project(path))
    if entry == 'repair':
        from twobyteasr.app import completion_ai_repair as repair
        project = load_project(path)
        outcome = repair._default_refine(project.cues, project, lambda: False)
        return sorted([action.cue_id, action.action, list(action.split_after_chars)] for action in outcome.actions)
    if entry == 'translation':
        with studio_page(path) as page:
            from twobyteasr.studio.translation_sentence_refine import start
            start(page, whole_project=True)
            task = page._refine_task
            until(lambda: task.ended is not None and page._refine_worker is None)
            save(page)
            return sorted(page.project.generation_metadata['translations'].items())
    if entry == 'mcp':
        from tests.test_mcp_production_text import Service as Host
        host = Host()
        host.project = load_project(path)
        host.page.project = host.project
        with mock.patch('twobyteasr.local_mcp.production_text._locked', return_value=False):
            result = host.op_start_sentence_refine(host.project.project_id, 1)['result']
        return sorted([row['cue_id'], row['action'], list(row['split_after_chars'])] for row in result['actions'])
    if entry == 'link':                              # 中文網路字幕沒有字的時間，斷不開；這裡看的是要不要再問
        service.answer = lambda cue: {'cue_id': cue['cue_id'], 'action': 'keep'}
        from twobyteasr.media.link_ai import refine_downloaded
        from twobyteasr.media.link_subtitles import Caption, ParsedSubtitles
        project = load_project(path)
        words = [(0, 2, 0), (2, 6, 600), (6, 8, 2100), (8, None, 2700)]
        rows = [Caption(cue.start_ms, cue.end_ms, cue.text, window=index, anchors=[
            {'text': cue.text[a:b], 'char_start': a, 'char_end': b or len(cue.text), 'start_ms': cue.start_ms + after,
             'precision': 'segment_start'} for a, b, after in words]) for index, cue in enumerate(project.cues)]
        parsed, _receipt = refine_downloaded(ParsedSubtitles('vtt', rows), 'zh', {'models': {'x': 1}})
        return [[row.text, row.start_ms, row.end_ms] for row in parsed.captions]
    if entry.startswith('film-'):
        return film(entry[5:], folder, service, fresh='fresh' in flags, nonstop='nonstop' in flags,
                    wrong={flag[6:] for flag in flags if flag.startswith('wrong:')})
    raise SystemExit('不認得的入口：' + entry)


FILM = {'en': 'please call the {} office before you leave the house and then wait for the {} bus at the station near the old bridge',
        'fr': "il faut appeler le bureau {} avant de quitter la maison puis attendre le bus {} devant la gare du vieux pont",
        'zh': '先去北边的{}仓库找人帮忙然后再到南边的{}码头等船出发最后把东西送回家里放好',
        'ko': '집을 나가기 전에 {} 사무실에 전화하고 그 다음에 오래된 다리 옆에 있는 역 앞에서 {} 버스를 기다려 주세요 그리고 천천히 와요'}


def breaks_of(utterance, language):
    """合用的回答：每行盡量長，但不超過上限。"""
    through = utterance.get('characters_through_word') or utterance['units_through_word']
    limit, breaks = {'en': 36, 'fr': 40, 'ko': 24}[language], []
    while through[-1] - (through[breaks[-1]] if breaks else 0) > limit:
        start = through[breaks[-1]] if breaks else 0
        fits = [i for i in utterance['allowed_break_after'] if (not breaks or i > breaks[-1]) and through[i] - start <= limit]
        if not fits:
            break
        breaks.append(fits[-1])
    return breaks


def film(language, folder, service, *, fresh=False, wrong=(), nonstop=False):
    """辨識流程自己的 AI 斷句（還沒有工程檔之前那一步），一百句長句。``nonstop``：每七句才停一次，批次要在停頓處結束。"""
    import subtitle_core
    from tests.recovery_lab import WORDS
    from twobyteasr.providers.asr_provider_snapshot import resolve_provider_snapshot
    from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
    from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
    from twobyteasr.storage.settings import load_runtime_settings
    from twobyteasr.subtitle_rules.grouping import group_subtitles
    from twobyteasr.subtitle_rules.language_rules import language_scope
    rows, turn = [], threading.Lock()
    for index in range(LINES):
        names = '甲乙丙丁戊己庚辛壬癸子丑' if language == 'zh' else WORDS
        text = FILM[language].format(names[index % 12], names[index // 12])
        start, step = index * 10. + index // 7 * 2. if nonstop else index * 12., 10 / len(text.split())
        words = [WordUnit(start + step * i, start + step * (i + .9), word, .99) for i, word in enumerate(text.split())]
        rows.append(SpeechSegment(index + 1, start, start + 10, text, .99, words, speaker='S00'))

    def complete(messages, **_options):
        asked = json.loads(messages[-1]['content'])
        if language == 'zh':            # 一批是一整段連續文字，回答是換行的位置
            text, size = asked['source_text'], len(rows[0].text)
            texts = [text[at:at + size] for at in range(0, len(text), size)]
            reply = {'boundaries': [at + edge for at in range(0, len(text), size) for edge in (12, 22, 26, size)]}
        else:
            texts = [' '.join(row['words'].values()) for row in asked['utterances']]
            reply = {'breaks': {row['id']: [999] if row['id'].split('~')[0] in wrong else breaks_of(row, language)
                                for row in asked['utterances']}}
        with turn:
            service.asked.append(texts)
            number = len(service.asked)
            with open(folder / 'asked.jsonl', 'a', encoding='utf-8') as log:
                log.write(json.dumps({'run': service.name, 'texts': texts}) + '\n')
        if number == service.dies_at:
            end = time.monotonic() + 20  # 中文同時送好幾批：等先回來的兩批處理完
            while language == 'zh' and len(list((folder / 'cache').rglob('grouped/*.json'))) < 2 and time.monotonic() < end:
                time.sleep(.05)
            os.kill(os.getpid(), getattr(signal, 'SIGKILL', signal.SIGTERM))
        return json.dumps(reply)
    service.complete = complete
    context = RuntimeContext(task_language=language, enable_domain_terms=False, force_refresh_group_cache=fresh)
    snapshot = resolve_provider_snapshot(load_runtime_settings()[0], stage='group')
    with language_scope(language), activate_runtime_context(context, legacy=subtitle_core):
        measured = [{'text': word.text, 'start': word.start, 'end': word.end} for row in rows for word in row.words]
        cues = group_subtitles(rows, measured, use_ai=True, provider_snapshot=snapshot,
                               cache_context={'identity': {'film': 'one'}, 'cache_dir': str(folder / 'cache')})
    return [[cue.text, round(cue.start, 3), round(cue.end, 3)] for cue in cues]


def restart():
    """新的程序：記憶體裡什麼都沒有，只剩磁碟上的。"""
    try:
        from twobyteasr.subtitle_rules import line_break_answers
    except ImportError:                 # 還沒有這個修補的版本：本來就什麼都不記得
        return
    line_break_answers._here.clear()


def session(seed, folder, steps=9):
    """隨機操作一個真的工作台：斷句（到底或中途取消）、改字、鎖住、撤銷、存檔、重開。回傳違反了什麼。

    不變的規矩：人寫的字一個不差；已經收到、還沒用掉的回答不再問第二次；做到底之後每句都照回答斷好。"""
    import random
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    dice, wrong, done = random.Random(seed), [], []
    make_project(folder, lines=50)
    path, service = Path(folder) / 'main.2byteproj', Service(folder, 'here')
    paid = {}                           # 收到、還沒用掉的回答：句子 -> 第幾步收到

    def ask(page, stop):
        before = ''.join(cue.text for cue in page.project.cues)
        service.asked.clear()
        service.questions.clear()
        service.answered = lambda: len(service.asked) == stop and page._refine_worker.requestInterruption()
        task = break_all(page)
        twice = [question for question in service.questions if question in paid]
        if twice:
            wrong.append(f'第 {len(done)} 步：{len(twice)} 句已經付過、還沒用掉，又問了一次，例如 {twice[0][:3]}')
        if ''.join(cue.text for cue in page.project.cues) != before:
            wrong.append(f'第 {len(done)} 步：斷句改了字')
        if task is None or not task.cancelled:
            paid.clear()                # 用掉了；之後再問就是人要新的答案
            whole = [cue.text for cue in page.project.cues if len(cue.text) > 9 and cue.text[0] not in '北深武' and cue.id not in locked]
            if whole:
                wrong.append(f'第 {len(done)} 步：做完了還有 {len(whole)} 句沒斷，例如 {whole[0]}')
        else:
            paid.update((question, len(done)) for question in service.questions)

    locked = set()
    with product(service):
        while len(done) < steps:
            with studio_page(path) as page:
                while len(done) < steps:
                    step = dice.choice(['stop', 'stop', 'stop', 'whole', 'edit', 'edit', 'lock', 'undo', 'reopen', 'reopen'])
                    done.append(step)
                    text = ''.join(cue.text for cue in page.project.cues)
                    if step in ('stop', 'whole'):
                        ask(page, dice.choice([1, 2]) if step == 'stop' else 0)
                    elif step == 'edit':
                        cue = dice.choice(page.project.cues)
                        if cue.id not in locked:
                            page.undo_stack.push(SetCueFieldsCommand(page.project, cue.id, {'text': f'北京{seed}改{len(done)}'}, '改字幕'))
                    elif step == 'lock':
                        cue = dice.choice(page.project.cues)
                        locked.add(cue.id)
                        page.project.studio_state.setdefault('caption_timeline', {}).setdefault('instances', {}).setdefault(cue.id, {})['locked'] = True
                    elif step == 'undo' and page.undo_stack.canUndo():
                        page.undo_stack.undo()
                    elif step == 'reopen':
                        save(page)
                        break
            if done[-1] == 'reopen':
                restart()
                from twobyteasr.projects.studio_project import load_project
                if ''.join(cue.text for cue in load_project(path).cues) != text:
                    wrong.append(f'第 {len(done)} 步：重開之後字不一樣')
    return done, wrong


def leave():
    """馬上結束。Windows 上 os._exit 仍會卸載 DLL，Qt 的繫結在那時崩潰（0xC0000005），所以和應用一樣用 TerminateProcess。"""
    sys.stdout.flush()
    if sys.platform == 'win32':
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        kernel.TerminateProcess(ctypes.c_void_p(kernel.GetCurrentProcess()), 0)
    os._exit(0)


def main(entry, folder, name, dies_at, *flags):
    service = Service(folder, name, int(dies_at), next((flag[6:] for flag in flags if flag.startswith('model:')), 'm1'))
    with product(service):
        rows = run(entry, folder, service, *flags)
    print(json.dumps({'rows': rows, 'asked': sum(service.asked, [])}, ensure_ascii=False))
    sys.stdout.flush()
    leave()      # 視窗自己的收尾不是這裡要測的


if __name__ == '__main__':
    from twobyteasr.test_isolation import install
    install()
    main(*sys.argv[1:])
