"""``test_save_lock_experiment.py`` 用的另一個程序。真的作業系統程序、真的工程檔，合成字幕。

``python -m tests.save_lock_child save <工程檔> <名字> <字> [pause]``  打開、等信號、改第一句、存檔；``pause``＝停在「比對完、換檔前」
``python -m tests.save_lock_child many <工程檔> <名字> <次數>``        反覆打開、加一句記號、存檔；衝突就重新打開再加
信號是工程檔旁 ``signals`` 資料夾裡的空檔案。最後一行印出結果（JSON）。
"""
import contextlib
import json
import os
import sys
import time
from pathlib import Path
from unittest import mock


def signal(path, name):
    folder = Path(path).parent / 'signals'
    folder.mkdir(exist_ok=True)
    (folder / name).touch()


def wait_for(path, name, seconds=60):
    end = time.monotonic() + seconds
    while not (Path(path).parent / 'signals' / name).exists():
        assert time.monotonic() < end, name
        time.sleep(.01)


def make_project(path, lines=3):
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject, save_project
    cues = [StudioCue(f'c{index}', index * 2000, index * 2000 + 1500, f'第{index + 1}句') for index in range(lines)]
    return Path(save_project(SubtitleProject(StudioMedia('film.mp4', duration_ms=lines * 2000), cues=cues), path))


def until(condition, seconds=40):
    from PySide6.QtTest import QTest
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, '等不到'
        QTest.qWait(5)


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
            page.close_page()


def stopping_before_the_swap(path, name):
    """第一次真的要換掉工程檔的那一刻：比對已經做完，停下來等信號。"""
    real, target, stopped = os.replace, os.path.realpath(path), []

    def replace(source, destination, **options):
        if os.path.realpath(destination) == target and not stopped:
            stopped.append(True)
            signal(path, name + '-inside')
            wait_for(path, name + '-go')
        return real(source, destination, **options)
    return mock.patch.object(os, 'replace', replace)


def save(path, name, text, *flags):
    from twobyteasr.projects.project_disk import SaveConflictError, writing
    from twobyteasr.projects.studio_project import load_project, save_project
    project = load_project(path)
    signal(path, name + '-open')
    wait_for(path, name + '-start')
    project.cues[0].text = text
    started = time.monotonic()
    try:
        with stopping_before_the_swap(path, name) if 'pause' in flags else mock.MagicMock():
            with writing(path, project._studio_disk_version) as ticket:
                save_project(project, path)
                ticket.receipt()
        error = ''
    except SaveConflictError as problem:
        error = f'{type(problem).__name__}: {problem}'
    return {'error': error, 'seconds': time.monotonic() - started}


def many(path, name, count):
    from twobyteasr.projects.project_disk import SaveConflictError, writing
    from twobyteasr.projects.studio_project import ProjectValidationError, load_project, save_project
    signal(path, name + '-open')
    wait_for(path, name + '-start')
    conflicts = 0
    for index in range(int(count)):
        while True:
            try:
                project = load_project(path)
            except ProjectValidationError as problem:       # 讀到一半別人存了檔：程式說「重新打開」，就重新打開
                if 'changed while reading' not in str(problem):
                    raise
                continue
            project.cues[0].text += f' {name}{index}'
            try:
                with writing(path, project._studio_disk_version):
                    save_project(project, path)
                break
            except SaveConflictError:
                conflicts += 1
    return {'conflicts': conflicts}


if __name__ == '__main__':
    from twobyteasr.test_isolation import install
    install()
    print(json.dumps({'save': save, 'many': many}[sys.argv[1]](*sys.argv[2:]), ensure_ascii=False), flush=True)
