"""故障恢復的狀態機：用假服務和臨時工程隨機組合操作，拿簡單的參考模型逐步比對真正的程式。

兩台機器，各有一個參考模型：

* ``TranslationLab``：「只重試沒成功的」翻譯。操作有：重試（可指定哪幾句答錯、第幾個回覆後取消、第幾次存檔失敗、
  回覆途中另存）、人工改譯文、人工清空、鎖定與解鎖、另存、切到同 ID 的另一份、關閉重開。
* ``CloudLab``：雲端整段識別（MOSS、錄音文件識別、分片）。操作有：開始識別（可指定每一段被拒、斷線或失敗，
  第幾個回覆後取消，回覆後哪一種紀錄寫不進去）和「確認重新提交」。

模型只記三件事：每一句現在是誰的、哪些已經付過錢、哪些要使用者確認才能再送。每一步之後都比對：

* ``owner``     人工寫的和人工清空的從不改變；AI 的譯文一定是那一句自己的。
* ``paid``      已收到答案的句子、已受理的錄音，不會再送一次；人工的句子不送。
* ``uncertain`` 受理與否不明的錄音，沒有確認就不送。
* ``lost``      答案已經收到，只是紀錄寫不進去時，這一次仍要交出結果。
* ``disk``      說「已儲存」的內容，重開後要在。
* ``stuck``     故障都排除後，一定能做完。

``python -m tests.recovery_lab --seeds 200`` 會列出違反的次數和縮到最短的操作序列；在另一份原始碼（例如修補前）執行同一行，
就是兩邊的差分。要接到別的版本，只需改 ``TranslationLab.retry``、``CloudLab.run`` 這兩個呼叫產品的地方。
"""
from __future__ import annotations

import contextlib
import json
import random
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

LINES, RANGE = 9, 3
APP, PAGES = None, []
REPORT = {'job_id': 'job-1', 'events': [{'event': 'subtitle_translation_failed'}]}


class Violation(AssertionError):
    """``kind`` 是上面六條之一。"""
    def __init__(self, kind, text):
        super().__init__(f'{kind}: {text}')
        self.kind = kind


# ---------------------------------------------------------------- 翻譯

class Translator:
    """假文字服務：每句固定一個答案；記下每次請求真正要翻的句子。"""
    model, provider_id = 'fake-model', 'fake'

    def __init__(self, bad=(), after=None):
        self.bad, self.after, self.sent, self.calls = set(bad), after, [], 0

    def public_identity(self):
        return {'provider': 'fake'}

    def execution_settings(self):
        return {}

    def complete(self, messages, **_):
        rows = [row for row in json.loads(messages[-1]['content'])['lines'] if row['translate']]
        self.sent.extend(row['id'] for row in rows)
        self.calls += 1
        if self.after is not None:
            self.after(self.calls)
        return json.dumps({'translations': [{'id': row['id'], 'translation': '' if row['id'] in self.bad else answer(row['id'])}
                                            for row in rows]}, ensure_ascii=False)


WORDS = 'alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima'.split()


def answer(cue_id):
    return '譯文' + '甲乙丙丁戊己庚辛壬癸子丑'[int(cue_id[1:])]


def make_project(folder, name='main', lines=LINES):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    project = SubtitleProject(StudioMedia('source.mp4', duration_ms=600_000), cues=[
        StudioCue(f'c{index}', index * 2000, index * 2000 + 1800, f'please call {WORDS[index]} now') for index in range(lines)],
        generation_metadata={'job_id': 'job-1', 'language': {'code': 'en'}})
    project.validate()
    path = save_project(project, Path(folder) / f'{name}.2byteproj')
    return project, path


@contextlib.contextmanager
def translation_product():
    """真的重試視窗、真的背景執行緒和真的工程檔；只把每段字幕縮成三句，並從空的譯文快取開始。"""
    from PySide6.QtWidgets import QApplication
    from twobyteasr.recognition import processing_recovery
    from twobyteasr.subtitle_rules import recognition_translation
    global APP
    APP = QApplication.instance() or APP or QApplication([])
    recognition_translation.cache_path().unlink(missing_ok=True)
    with mock.patch.object(processing_recovery, 'WHOLE_STAGE_CUES', RANGE):
        yield
    close_windows()


def close_windows():
    from PySide6.QtCore import QCoreApplication, QEvent
    for window in list(PAGES):
        window.close()
        window.deleteLater()
    PAGES.clear()
    QCoreApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def make_studio(project, path):
    """重試視窗需要的那一小塊工作台：一個視窗、一個工程、一個復原堆疊。"""
    from PySide6.QtGui import QUndoStack
    from PySide6.QtWidgets import QWidget

    class Page(QWidget):
        def selected_cue_ids(self):
            return []

        def select_cue(self, _cue_id):
            pass

        def _changed(self, *_, **__):
            pass

        def _show_studio_hint(self, *_):
            pass

    page = Page()
    page.session = SimpleNamespace(project=project, undo_stack=QUndoStack(page), project_path=path)
    page.project_path = path
    PAGES.append(page)
    return page


def gui_caller():
    """回傳 ``call(work)``：在背景執行緒裡呼叫，由視窗執行緒做完才回來。"""
    import threading
    from PySide6.QtCore import QObject, Qt, Signal, Slot

    class Desk(QObject):
        wanted = Signal(object)

        def __init__(self):
            super().__init__()
            self.wanted.connect(self._do, Qt.ConnectionType.QueuedConnection)

        @Slot(object)
        def _do(self, job):
            work, done = job
            try:
                work()
            finally:
                done.set()

        def call(self, work):
            done = threading.Event()
            self.wanted.emit((work, done))
            assert done.wait(20), '視窗執行緒沒有回應'
    return Desk()


def retry_round(studio, translator, *, cancel=0, during=None, save_fails=(), report=REPORT, settings=None):
    """按一次「重試失敗項」，等它停下來再關掉視窗。

    ``cancel``：收到第幾個回覆時關掉視窗；``during``：每個回覆後由視窗執行緒呼叫；``save_fails``：第幾次存工程失敗；
    ``settings``：不用假的服務設定，用程式自己的。"""
    from PySide6.QtCore import QTimer
    from twobyteasr.app import stage_retry, stage_retry_ui
    from twobyteasr.local_models import local_translation
    from twobyteasr.projects import studio_project
    real_save, saves, desk = studio_project.save_project, [0], gui_caller()

    def save(*args, **kwargs):
        saves[0] += 1
        if saves[0] in save_fails:
            raise OSError(28, 'No space left on device')
        return real_save(*args, **kwargs)

    def after(calls):
        if during is not None:
            desk.call(lambda: during(calls))
        if calls == cancel:
            desk.call(lambda: studio._stage_retry_dialog.reject())

    def close_when_idle():
        dialog = getattr(studio, '_stage_retry_dialog', None)
        if dialog is not None and dialog.isVisible() and getattr(dialog, '_glossary_review_worker', None) is None:
            dialog.reject()

    translator.after = after
    watch = QTimer(interval=2)
    watch.timeout.connect(close_when_idle)
    watch.start()
    try:
        with mock.patch.object(stage_retry, '_settings', settings or (lambda *_: (None, {}, translator))), \
                mock.patch.object(local_translation, 'translation_provider', lambda _settings: translator), \
                mock.patch.object(studio_project, 'save_project', save):
            return stage_retry_ui.open_failed_stage_review(studio, report)
    finally:
        watch.stop()


class TranslationLab:
    OPS = ('retry', 'retry', 'retry', 'write', 'clear', 'lock', 'unlock', 'undo', 'save_as', 'switch', 'reopen')

    @classmethod
    def script(cls, rng, length=7):
        """一段隨機操作；每個操作都是可以單獨刪掉的一行。"""
        def line():
            return f'c{rng.randrange(LINES)}'
        rows = []
        for _ in range(length):
            name = rng.choice(cls.OPS)
            row = {'op': name}
            if name == 'retry':
                row['bad'] = sorted(rng.sample([f'c{i}' for i in range(LINES)], rng.choice((0, 0, 1, 1, 2, LINES))))
                fault = rng.choice(('', '', 'cancel', 'save', 'save_as'))
                if fault == 'cancel':
                    row['cancel'] = rng.randint(1, 4)
                elif fault == 'save':
                    row['save_fails'] = sorted(rng.sample(range(2, 7), rng.choice((1, 1, 2))))
                elif fault == 'save_as':
                    row['moves_at'] = rng.randint(1, 3)
            elif name in {'write', 'clear', 'lock'}:
                row['line'] = line()
            rows.append(row)
        return rows

    def __init__(self, folder):
        self.folder, self.copies = Path(folder), 0
        project, path = make_project(folder)
        self.studio = make_studio(project, path)
        self.answered, self.manual, self.before = set(), {path: {}}, []

    project = property(lambda self: self.studio.session.project)
    path = property(lambda self: self.studio.project_path)

    # -- 操作
    def run(self, script):
        for index, row in enumerate(script):
            values = {key: value for key, value in row.items() if key != 'op'}
            try:
                getattr(self, row['op'])(**values)
                self.check()
            except Violation as error:
                raise Violation(error.kind, f'第 {index + 1} 步 {row}：{error}') from None
        self.finish()

    def retry(self, bad=(), cancel=0, save_fails=(), moves_at=0):
        translator = Translator(bad)
        owned, steps = set(self.manual[self.path]), self.studio.session.undo_stack.index()
        moved = lambda calls: calls == moves_at and self.save_as()     # noqa: E731
        retry_round(self.studio, translator, cancel=cancel, save_fails=save_fails, during=moved if moves_at else None)
        self._steps(steps, self.manual[self.path])
        for cue_id in translator.sent:
            if cue_id in owned:
                raise Violation('paid', f'{cue_id} 是人工的，仍送出')
        # 同一次請求裡答錯的句子會自動再試一次，那不算重送；答對的只能送一次。
        good = [cue_id for cue_id in translator.sent if cue_id not in translator.bad]
        again = sorted({cue_id for cue_id in good if cue_id in self.answered or good.count(cue_id) > 1})
        if again:
            raise Violation('paid', f'{again} 已收到答案，又送一次')
        self.answered.update(good)
        return translator

    def _edit(self, line, text):
        from twobyteasr.projects.project_disk import save_candidate
        from twobyteasr.studio.studio_bilingual import set_manual_translation
        from twobyteasr.subtitle_rules.subtitle_translation import records_of
        steps, manual = self.studio.session.undo_stack.index(), dict(self.manual[self.path])
        set_manual_translation(self.studio, line, text)
        self._steps(steps, manual)
        if (records_of(self.project).get(line) or {}).get('origin') == 'manual':     # clearing a line that never had one records nothing
            self.manual[self.path][line] = text
        save_candidate(self.project, self.project, self.path)

    def _steps(self, index, manual):
        """這次操作放進復原堆疊的每一步，復原後應該回到 ``manual``。"""
        added = self.studio.session.undo_stack.index() - index
        self.before = self.before[:index] + [dict(manual)] * added

    def undo(self):
        """Ctrl+Z 一步再存檔。"""
        from twobyteasr.projects.project_disk import save_candidate
        stack = self.studio.session.undo_stack
        if stack.canUndo():
            stack.undo()
            self.manual[self.path] = dict(self.before.pop())
            save_candidate(self.project, self.project, self.path)

    def write(self, line):
        self._edit(line, f'人工{line}')

    def clear(self, line):
        self._edit(line, '')

    def lock(self, line):
        self._locks({line})

    def unlock(self):
        self._locks(set())

    def _locks(self, lines):
        from twobyteasr.projects.project_disk import save_candidate
        self.project.studio_state['locked_cue_ids'] = sorted(lines)
        save_candidate(self.project, self.project, self.path)

    def save_as(self):
        """另存：同一個工程 ID，之後的修改都進新檔。"""
        from twobyteasr.projects.studio_project import load_project, save_project
        self.copies += 1
        path = Path(save_project(self.project, self.folder / f'copy-{self.copies}.2byteproj'))
        self.manual[path] = dict(self.manual[self.path])
        self.project._studio_disk_version = load_project(path)._studio_disk_version
        self.studio.project_path = self.studio.session.project_path = path

    def switch(self):
        paths = list(self.manual)
        self._open(paths[(paths.index(self.path) + 1) % len(paths)])

    def reopen(self):
        self._open(self.path)

    def _open(self, path):
        from twobyteasr.projects.studio_project import load_project
        self.studio.session.project = load_project(path)
        self.studio.session.undo_stack.clear()
        self.before = []
        self.studio.project_path = self.studio.session.project_path = path

    # -- 比對
    def check(self):
        from twobyteasr.projects.studio_project import load_project
        from twobyteasr.subtitle_rules.subtitle_translation import records_of
        for path, manual in self.manual.items():
            project = self.project if path == self.path else load_project(path)
            records = records_of(project)
            for cue in project.cues:
                record = records.get(cue.id) or {}
                text = str(record.get('text') or '')
                if cue.id in manual:
                    if record.get('origin') != 'manual' or text != manual[cue.id]:
                        raise Violation('owner', f'{path.name} 的 {cue.id} 人工內容 {manual[cue.id]!r} 變成 {text!r}')
                elif text not in ('', answer(cue.id)):
                    raise Violation('owner', f'{path.name} 的 {cue.id} 拿到別句的譯文 {text!r}')
        saved = records_of(load_project(self.path))
        if {key: row.get('text') for key, row in saved.items()} != {
                key: row.get('text') for key, row in records_of(self.project).items()}:
            raise Violation('disk', '畫面上的譯文和檔案裡的不同')

    def finish(self):
        """故障都排除：解鎖、正常服務，每一份都要在三次重試內做完。"""
        from twobyteasr.recognition.processing_recovery import failure_summary
        from twobyteasr.subtitle_rules.subtitle_translation import records_of
        for path in list(self.manual):
            self._open(path)
            self.unlock()
            for _ in range(3):
                self.retry()
                self.check()
            records = records_of(self.project)
            left = [cue.id for cue in self.project.cues
                    if cue.id not in self.manual[path] and not (records.get(cue.id) or {}).get('text')]
            waiting = failure_summary(self.project, REPORT)['failed_tasks']
            if left and (waiting or len(left) < len(self.project.cues)) and self._started(path):
                raise Violation('stuck', f'{path.name} 還有 {left} 永遠翻不到，失敗任務 {waiting} 項')
            if waiting:
                raise Violation('stuck', f'{path.name} 每一句都有主人了，仍列著 {waiting} 項失敗')

    def _started(self, path):
        """使用者在任何重試之前就自己動手的工程，整段重試本來就不再提供（字幕列表會列為未翻譯）。"""
        from twobyteasr.recognition.processing_recovery import KEY
        return bool((self.project.generation_metadata.get(KEY) or {}).get('units'))


# ---------------------------------------------------------------- 雲端識別

class Cancelled(RuntimeError):
    pass


class Reply:
    def __init__(self, data, code=200):
        self.data, self.status_code, self.headers = data, code, {}

    def json(self):
        return self.data


class Storage:
    kind = 'oss'

    def upload_audio(self, _payload, _suffix):
        return SimpleNamespace(key='owned/audio.wav')

    def create_download_url(self, _key, **_):
        return 'https://bucket.example.com/audio.wav'

    def verify_download_url(self, _url):
        pass

    def delete_object(self, _key, **_):
        pass


SECOND = 16000
PIECES = 4


def sound():
    """四段各一秒、內容各不相同的合成聲音（不是錄音）。"""
    return np.concatenate([np.full(SECOND, (index + 1) / 100, dtype=np.float32) for index in range(PIECES)])


def heard(index):
    return f'第{index + 1}段'


FILETRANS_URL = 'https://llm-abc.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/asr/transcription'
ENDPOINTS = {
    'mosi': dict(model='moss-transcribe-diarize-pro', provider='mosi_moss_pro', protocol='mosi_transcriptions',
                 url='https://api.mosi.cn/v1', api_key='synthetic', speaker_source='native'),
    'filetrans': dict(model='qwen3-asr-flash-filetrans', provider='qwen31_filetrans', protocol='dashscope_filetrans',
                      url=FILETRANS_URL, api_key='synthetic', speaker_source='native'),
    'chunks': dict(model='qwen3-asr-flash', provider='qwen', protocol='dashscope_flash',
                   url='https://example.com/api/v1/services', api_key='synthetic', speaker_source='single'),
}


class Cloud:
    """假識別服務，自己記帳：``billed[段]`` 是這一段被受理（或可能被受理）的次數。"""
    def __init__(self, engine):
        self.engine, self.billed, self.tasks = engine, {index: 0 for index in range(PIECES)}, {}
        self.plan, self.after, self.replies, self.refused = {}, None, 0, set()

    def _accept(self, index):
        import requests
        fault = self.plan.get(index, '')
        if fault == 'refused':
            self.refused.add(index)
        else:
            self.billed[index] += 1
        self.replies += 1
        if self.after is not None:
            self.after(self.replies)
        if fault == 'lost':
            raise requests.exceptions.ConnectionError('synthetic reset')
        task = f'task-{index}-{self.billed[index]}'
        self.tasks[task] = (index, 'FAILED' if fault == 'failed' else 'SUCCESS')
        return fault, task

    def post(self, url, **kwargs):
        if url.endswith('/cancel'):
            return Reply({}, 400)
        if self.engine == 'mosi':
            body = b''
            while block := kwargs['data'].read(65536):
                body += block
            start = body.index(b'RIFF') + 44
            level = np.frombuffer(body[start:start + 2], dtype='<i2')[0] / 32767
            fault, task = self._accept(round(level * 100) - 1)
            return Reply({'error': {'message': 'refused'}}, 400) if fault == 'refused' else Reply(
                {'task_id': task, 'status': 'PENDING'}, 202)
        fault, task = self._accept(0)
        return Reply({'message': 'refused'}, 400) if fault == 'refused' else Reply(
            {'output': {'task_id': task, 'task_status': 'PENDING'}})

    def get(self, url, **_):
        if self.engine == 'mosi':
            index, status = self.tasks[url.rsplit('/', 1)[-1]]
            if status == 'FAILED':
                return Reply({'status': 'FAILED', 'error': {'message': 'synthetic'}})
            return Reply({'id': url.rsplit('/', 1)[-1], 'status': 'SUCCESS', 'language': 'zh', 'segments': [
                {'speaker': 'S01', 'text': heard(index), 'start': .1, 'end': .9}]})
        if '/tasks/' in url:
            _, status = self.tasks[url.rsplit('/', 1)[-1]]
            if status == 'FAILED':
                return Reply({'output': {'task_status': 'FAILED', 'message': 'synthetic'}})
            return Reply({'output': {'task_status': 'SUCCEEDED', 'result': {
                'transcription_url': 'https://result.oss-cn-beijing.aliyuncs.com/x.json'}}})
        return Reply({'transcripts': [{'channel_id': 0, 'text': heard(0), 'sentences': [
            {'sentence_id': 0, 'begin_time': 100, 'end_time': 900, 'text': heard(0), 'words': []}]}]})

    def flash(self, audio, _endpoint, check=None):
        from twobyteasr.providers.qwen31_asr import ASRProtocolError
        index = round(float(audio[0]) * 100) - 1
        try:
            fault, _task = self._accept(index)
        except Exception:
            raise ASRProtocolError('synthetic reset', 'submission_uncertain') from None
        if fault in {'refused', 'failed'}:
            error = ASRProtocolError('refused', 'input_limit')
            error.definite_rejection = True
            if fault == 'failed':
                self.billed[index] -= 1
                self.refused.add(index)
            raise error
        return {'output': {'choices': [{'message': {'content': [{'text': heard(index)}]}}]}, 'text': heard(index)}


class CloudLab:
    ENGINES = ('mosi', 'filetrans', 'chunks')
    RECORDS = ('task.json', 'result.json', 'chunk-', 'last-poll.json')

    @classmethod
    def script(cls, rng, length=4):
        rows = []
        for _ in range(length):
            row = {'op': 'run', 'plan': {str(index): rng.choice(('refused', 'lost', 'failed'))
                                         for index in range(PIECES) if rng.random() < .25}}
            fault = rng.choice(('', '', 'cancel', 'full', 'writes'))
            if fault == 'cancel':
                row['cancel'] = rng.randint(1, 3)
            elif fault == 'full':
                row['full'] = True
            elif fault == 'writes':
                row['writes'] = rng.randint(1, 3)
            if rng.random() < .35:
                row['confirm'] = True
            rows.append(row)
        return rows

    def __init__(self, folder, engine='mosi'):
        self.folder, self.engine, self.cloud = Path(folder), engine, Cloud(engine)
        self.pieces = 1 if engine == 'filetrans' else PIECES
        self.state = {index: 'new' for index in range(self.pieces)}      # new / unknown / failed / done

    def product(self, *, confirm, check, sleep=lambda *_: None, progress=lambda *_: None):
        """呼叫產品的唯一入口。"""
        from twobyteasr.providers import cloud_asr_jobs, mosi_asr
        endpoint, options = dict(ENDPOINTS[self.engine]), dict(check=check, progress=progress, restart_terminal=confirm)
        if self.engine == 'chunks':
            return cloud_asr_jobs.transcribe_chunks(sound(), endpoint, self.folder, caller=self.cloud.flash, workers=1, **options)
        options.update(client=self.cloud, sleep=sleep)
        if self.engine == 'mosi':
            return mosi_asr.transcribe(sound(), endpoint, self.folder, parallel=1, **options)
        return cloud_asr_jobs.filetrans(sound()[:SECOND], endpoint, self.folder, Storage(), **options)

    def run(self, script):
        for index, row in enumerate(script):
            try:
                self.start(**{key: value for key, value in row.items() if key != 'op'})
            except Violation as error:
                raise Violation(error.kind, f'第 {index + 1} 步 {row}：{error}') from None
        for _ in range(2):       # 故障排除，使用者也確認過
            rows = self.start(confirm=True)
        if [row.get('text') for row in rows or ()] != [heard(index) for index in range(self.pieces)]:
            raise Violation('stuck', f'故障都排除了，仍拿不到全部結果：{rows}')

    def start(self, plan=None, cancel=0, full=False, writes=0, confirm=False):
        """按一次開始。``full``：第一個回覆之後磁碟就滿了，什麼都記不下來；
        ``writes``：記下回覆時失敗幾次（記「準備送出」的寫入不算：那時還沒付錢，停下來是對的）。"""
        from twobyteasr.providers import cloud_asr_jobs
        plan = {int(key): value for key, value in (plan or {}).items()}
        before, stop, answered = dict(self.cloud.billed), [False], [0]
        real_save, failing = cloud_asr_jobs.save, [LINES * 100 if full else writes]

        def check():
            if stop[0]:
                raise Cancelled('cancelled')

        def after(replies):
            answered[0] += 1
            stop[0] = stop[0] or answered[0] == cancel

        def save(path, payload):
            intent = str(path).endswith('.pending') or isinstance(payload, dict) and payload.get('status') in {'PREPARED', 'SUBMITTING'}
            if failing[0] and answered[0] and Path(path).name.startswith(self.RECORDS) and (full or not intent):
                failing[0] -= 1
                raise OSError(28, 'No space left on device')
            return real_save(path, payload)

        self.cloud.plan, self.cloud.after, self.cloud.refused = plan, after, set()
        rows = error = None
        with mock.patch.object(cloud_asr_jobs, 'save', save), \
                mock.patch('twobyteasr.glossary.glossary_skill.is_safe_web_url', lambda _url: (True, '')), \
                mock.patch('twobyteasr.providers.mosi_asr.plan_ranges', lambda samples, **_: [
                    (at, at + SECOND) for at in range(0, len(samples), SECOND)]), \
                mock.patch('twobyteasr.providers.cloud_asr_jobs.chunk_ranges', lambda samples, *_: [
                    (at, at + SECOND) for at in range(0, len(samples), SECOND)]):
            try:
                rows = self.product(confirm=confirm, check=check)
            except Exception as problem:  # noqa: BLE001 - every outcome is compared with the model below
                error = problem
        self.compare(before, plan, confirm, rows, error, cancelled=stop[0], full=bool(full or writes))
        return rows

    def compare(self, before, plan, confirm, rows, error, *, cancelled, full):
        for index, state in self.state.items():
            sent = self.cloud.billed[index] - before[index]
            if sent > 1:
                raise Violation('paid', f'第 {index + 1} 段一次開始就送了 {sent} 次')
            if sent and state == 'done':
                raise Violation('paid', f'第 {index + 1} 段已有結果，又送一次')
            if sent and state in {'unknown', 'failed'} and not confirm:
                raise Violation('uncertain', f'第 {index + 1} 段是 {state}，沒有確認就再送')
            if sent:
                fault = plan.get(index, '')
                self.state[index] = {'lost': 'unknown', 'failed': 'failed'}.get(fault, 'done')
            elif index in self.cloud.refused:
                if state in {'unknown', 'failed'} and not confirm:
                    raise Violation('uncertain', f'第 {index + 1} 段是 {state}，沒有確認就再送（這次被拒）')
                self.state[index] = 'new'        # 使用者確認過，服務也明說沒有受理：沒有任何不明的帳
        blocked = any(state != 'done' for state in self.state.values())
        if not blocked and not cancelled and rows is None:
            raise Violation('lost' if full else 'stuck', f'每一段都已收到答案，卻交不出結果：{type(error).__name__}: {error}')
        if full:
            # 紀錄沒寫進去的段落，下次開始時程式無從知道答案：只能算「不明」，要確認才能再送。
            root = next((self.folder / 'native-asr-v1').iterdir(), None)
            for index, state in self.state.items():
                if state == 'done' and not self._recorded(root, index):
                    self.state[index] = 'unknown'

    def _recorded(self, root, index):
        start, end = index * SECOND, (index + 1) * SECOND
        for folder in (self.folder / 'native-asr-v1').glob('*/'):
            if self.engine == 'chunks':
                if (folder / f'chunk-{start}-{end}.json').is_file():
                    return True
                continue
            for place in ([folder] if self.engine == 'filetrans' else folder.glob(f'request-*-{start}-{end}')):
                if (place / 'result.json').is_file():
                    return True
                try:
                    if json.loads((place / 'task.json').read_text('utf8')).get('task_id'):
                        return True
                except (OSError, ValueError):
                    pass
        return False


# ---------------------------------------------------------------- 執行與縮減

def play(kind, script, folder):
    """在全新的資料夾執行一段操作；違反時回傳 ``Violation``，否則 None。"""
    folder = Path(folder)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    try:
        if kind == 'translation':
            with translation_product():
                TranslationLab(folder).run(script)
        else:
            CloudLab(folder, kind).run(script)
    except Violation as error:
        return error
    return None


def shrink(kind, script, folder, violation):
    """刪掉任何一步或任何一個故障後仍違反同一條，就刪掉；直到刪不動。"""
    def variants(rows):
        for index in range(len(rows)):
            yield rows[:index] + rows[index + 1:]
        for index, row in enumerate(rows):
            for key, value in row.items():
                if key in {'op', 'line'}:
                    continue
                smaller = [{name: item for name, item in row.items() if name != key}]
                if isinstance(value, (list, dict)) and len(value) > 1:
                    smaller += [dict(row, **{key: type(value)(part)}) for part in
                                ((list(value)[1:], list(value)[:1]) if isinstance(value, list)
                                 else (list(value.items())[1:], list(value.items())[:1]))]
                for item in smaller:
                    yield [*rows[:index], item, *rows[index + 1:]]
    changed = True
    while changed:
        changed = False
        for candidate in variants(script):
            found = play(kind, candidate, folder)
            if found is not None and found.kind == violation.kind:
                script, violation, changed = candidate, found, True
                break
    return script, violation


def script_for(kind, seed):
    return (TranslationLab if kind == 'translation' else CloudLab).script(random.Random(f'{kind}-{seed}'))


def main(argv=None):
    import argparse
    import tempfile
    from collections import Counter
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--seeds', type=int, default=60)
    parser.add_argument('--start', type=int, default=0)
    parser.add_argument('--kinds', default='translation,mosi,filetrans,chunks')
    parser.add_argument('--out')
    options = parser.parse_args(argv)
    found = {}
    with tempfile.TemporaryDirectory(prefix='recovery-lab-') as folder:
        for kind in options.kinds.split(','):
            counts, shortest = Counter(), {}
            for seed in range(options.start, options.start + options.seeds):
                script = script_for(kind, seed)
                violation = play(kind, script, folder)
                if violation is None:
                    continue
                counts[violation.kind] += 1
                if violation.kind not in shortest or len(script) < len(shortest[violation.kind][1]):
                    shortest[violation.kind] = (seed, script, violation)
            found[kind] = dict(seeds=options.seeds, violated=sum(counts.values()), kinds=dict(counts), shortest={})
            print(f'{kind}: {options.seeds} 段操作，{sum(counts.values())} 段違反 {dict(counts)}', flush=True)
            for name, (seed, script, violation) in shortest.items():
                small, violation = shrink(kind, script, folder, violation)
                found[kind]['shortest'][name] = dict(seed=seed, script=small, violation=str(violation))
                print(f'  {name}（種子 {seed}）縮到 {len(small)} 步：{json.dumps(small, ensure_ascii=False)}\n    {violation}', flush=True)
    if options.out:
        Path(options.out).write_text(json.dumps(found, ensure_ascii=False, indent=2), encoding='utf-8')
    return 1 if any(row['violated'] for row in found.values()) else 0


if __name__ == '__main__':
    from twobyteasr.test_isolation import install
    install()
    raise SystemExit(main())
