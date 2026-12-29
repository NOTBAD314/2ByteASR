"""``test_recovery_after_failures.py`` 用的另一個程序：真的作業系統程序，假的服務，合成資料。

``python -m tests.recovery_child cloud <引擎> <資料夾> <名字> [旗標…]``   識別同一段聲音
``python -m tests.recovery_child dialog <資料夾> <第幾個回覆時被強制結束>``  真的翻譯視窗
``python -m tests.recovery_child text <retry|dialog> <資料夾> <工程檔> <名字>``  重試或翻譯同一個工程
``python -m tests.recovery_child save <工程檔> <名字>``                    打開工程、改一筆、存檔
"""
import json
import os
import signal
import sys
import time
from pathlib import Path
from unittest import mock


def touch_and_wait(folder, name):
    """記下「我走到這裡了」，等測試放行。"""
    (folder / name).touch()
    end = time.monotonic() + 40
    while not (folder / 'go').exists():
        if time.monotonic() > end:
            raise SystemExit('測試沒有放行 ' + name)
        time.sleep(.01)


def cloud(engine, folder, name, *flags):
    from tests import recovery_lab as lab
    folder = Path(folder)

    class Service(lab.Cloud):
        def _accept(self, index):
            with open(folder / 'billed.log', 'a', encoding='utf-8') as log:
                log.write(f'{name}\n')
            if 'hold-answer' in flags:
                touch_and_wait(folder, f'{name}-sent')
            if 'die' in flags:
                os._exit(9)
            return super()._accept(index)

    class Storage(lab.Storage):
        def upload_audio(self, payload, suffix):
            if 'hold-upload' in flags:
                touch_and_wait(folder, f'{name}-uploading')
            return super().upload_audio(payload, suffix)

    machine = lab.CloudLab(folder / 'cache', engine)
    machine.cloud = Service(engine)
    (folder / f'{name}-started').touch()
    with mock.patch.object(lab, 'Storage', Storage), mock.patch.object(lab, 'PIECES', 1), \
            mock.patch('twobyteasr.glossary.glossary_skill.is_safe_web_url', lambda _url: (True, '')):
        try:
            rows = machine.product(confirm='confirm' in flags, check=lambda: None, sleep=lambda _s: time.sleep(.01),
                                   progress=lambda state, *_: (folder / f'{name}-{state}').touch())
            print(json.dumps({'text': [row['text'] for row in rows]}))
        except Exception as error:  # noqa: BLE001 - the test looks at the category
            print(json.dumps({'error': getattr(error, 'category', type(error).__name__)}))


def translate_all(project, path, service):
    """真的翻譯視窗，每批 3 句，翻完為止。"""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from tests import recovery_lab as lab
    from twobyteasr.caption_design import studio_ai
    from twobyteasr.local_models import local_translation
    from twobyteasr.providers import llm_config
    from twobyteasr.studio import studio_translation_dialog as window
    from twobyteasr.subtitle_rules import subtitle_translation
    app = QApplication([])
    page = lab.make_studio(project, path)
    page.project, page.undo_stack, page.session.generation = project, page.session.undo_stack, 1
    with mock.patch.object(studio_ai.GLOBAL_PROVIDER_REGISTRY, 'settings',
                           lambda: {'performance': {'parallel_cloud_batches': False}}), \
            mock.patch.object(llm_config, 'text_ai_key_missing', lambda *_: False), \
            mock.patch.object(local_translation, 'translation_provider', lambda *_, **__: service), \
            mock.patch.object(subtitle_translation, 'RECOMMENDED_BATCH_ITEMS', 3), \
            mock.patch('twobyteasr.studio.studio_bilingual.apply_display', lambda *_, **__: None):
        shown = window.SubtitleTranslationDialog(page)
        shown.show()
        shown._start()
        watch = QTimer(interval=10)
        watch.timeout.connect(lambda: shown._thread is None and app.quit())
        watch.start()
        app.exec()
        watch.stop()


def dialog(folder, dies_at):
    """翻譯視窗翻到第 ``dies_at`` 個回覆送達時，程序被強制結束（0＝正常做完）。"""
    from tests import recovery_lab as lab
    from twobyteasr.subtitle_rules.subtitle_translation import records_of
    folder, dies_at = Path(folder), int(dies_at)

    def after(calls):
        with open(folder / 'sent.json', 'w', encoding='utf-8') as log:
            json.dump(service.sent, log)
        if calls == dies_at:
            os.kill(os.getpid(), getattr(signal, 'SIGKILL', signal.SIGTERM))
            time.sleep(60)
    service = lab.Translator(after=after)
    project, path = lab.make_project(folder)
    translate_all(project, path, service)
    print(json.dumps({'sent': service.sent,
                      'saved': sorted(key for key, row in records_of(project).items() if row.get('text'))}))
    sys.stdout.flush()
    os._exit(0)      # nothing left to check; the window's own teardown is not what is tested


def text(way, folder, path, name):
    """兩個程序對同一個工程按「重試失敗項」或「翻譯」；第一個在收到第一個回覆時停住，等測試放行。"""
    from tests import recovery_lab as lab
    from twobyteasr.projects.studio_project import load_project
    folder = Path(folder)

    def after(calls):
        if calls == 1 and name == 'A':
            touch_and_wait(folder, 'A-sent')
    service = lab.Translator(after=after)
    (folder / f'{name}-started').touch()
    if way == 'dialog':
        translate_all(load_project(Path(path)), Path(path), service)
    else:
        real = lab.Translator.complete

        def complete(self, messages, **options):       # retry_round 會換掉 after，所以在這裡停
            reply = real(self, messages, **options)
            after(self.calls)
            return reply
        from twobyteasr.recognition import processing_recovery
        from PySide6.QtWidgets import QApplication
        app = QApplication([])
        with mock.patch.object(lab.Translator, 'complete', complete), \
                mock.patch.object(processing_recovery, 'WHOLE_STAGE_CUES', lab.RANGE):
            lab.retry_round(lab.make_studio(load_project(Path(path)), Path(path)), service)
        del app
    print(json.dumps({'sent': service.sent}))
    sys.stdout.flush()
    os._exit(0)


def save(path, name):
    from twobyteasr.projects.project_disk import save_candidate
    from twobyteasr.projects.studio_project import load_project
    project = load_project(Path(path))
    project.cues[1].text = name
    save_candidate(project, project, Path(path))


if __name__ == '__main__':
    from twobyteasr.test_isolation import install
    install()
    {'cloud': cloud, 'dialog': dialog, 'text': text, 'save': save}[sys.argv[1]](*sys.argv[2:])
