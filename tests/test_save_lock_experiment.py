"""實驗：兩個程序同時保存同一個工程時的跨程序鎖（``TWOBYTEASR_EXPERIMENT_SAVE_LOCK=1``，預設關閉）。

打開時：沒有人的稿子會不聲不響被蓋掉；拿不到鎖就不寫，原檔一個位元組都不動，並提示另存。關著時：和沒有這個實驗完全一樣。
"""
import errno
import json
import os
import signal as system_signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests import save_lock_child as lab

ROOT = Path(__file__).resolve().parents[1]
SWITCH = 'TWOBYTEASR_EXPERIMENT_SAVE_LOCK'


@pytest.fixture(params=['on'])
def switch(request, monkeypatch):
    monkeypatch.setenv(SWITCH, '1') if request.param == 'on' else monkeypatch.delenv(SWITCH, raising=False)
    return request.param


@pytest.fixture
def path(tmp_path):
    return lab.make_project(tmp_path / 'main.2byteproj')


def child(*args):
    return subprocess.Popen([sys.executable, '-m', 'tests.save_lock_child', *map(str, args)], cwd=ROOT, text=True,
                            encoding='utf-8', stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            env=dict(os.environ, PYTHONIOENCODING='utf-8'))


def result(process):
    out, err = process.communicate(timeout=60)
    assert process.returncode == 0, err[-2000:]
    return json.loads(out.strip().splitlines()[-1])


def first_line(path):
    from twobyteasr.projects.studio_project import load_project
    return load_project(path).cues[0].text


def left_over(path):
    return sorted(item.name for item in path.parent.iterdir() if 'saving' in item.name)


def two_windows(path):
    """兩個程序都打開同一版；甲開始存，停在「比對完、換檔前」。"""
    first, second = child('save', path, 'A', '甲寫的', 'pause'), child('save', path, 'B', '乙寫的')
    lab.wait_for(path, 'A-open')
    lab.wait_for(path, 'B-open')
    lab.signal(path, 'A-start')
    lab.wait_for(path, 'A-inside')
    return first, second


@pytest.mark.parametrize('switch', ['off', 'on'], indirect=True)
def test_a_second_program_cannot_slip_in_right_before_the_file_is_replaced(path, switch):
    first, second = two_windows(path)
    lab.signal(path, 'B-start')
    if switch == 'off':                 # 現在的行為：乙存成功，接著被甲蓋掉，兩邊都以為自己存好了
        assert result(second)['error'] == ''
        assert first_line(path) == '乙寫的'
        lab.signal(path, 'A-go')
        assert result(first)['error'] == '' and first_line(path) == '甲寫的'
        return
    time.sleep(1.5)
    assert second.poll() is None        # 乙在等
    lab.signal(path, 'A-go')
    assert result(first)['error'] == ''
    assert result(second)['error'].startswith('SaveConflictError')      # 乙知道檔案變了，照原有流程提示
    assert first_line(path) == '甲寫的' and left_over(path) == []


def test_a_program_that_died_while_saving_does_not_block_the_other(path, switch):
    first, second = two_windows(path)
    lab.signal(path, 'B-start')
    time.sleep(.5)
    os.kill(first.pid, getattr(system_signal, 'SIGKILL', system_signal.SIGTERM))
    first.communicate()
    answer = result(second)
    assert answer['error'] == '' and answer['seconds'] < 5
    assert first_line(path) == '乙寫的' and left_over(path) == []


def test_a_save_that_cannot_wait_any_longer_keeps_the_original_and_a_copy_can_be_saved(path, switch, monkeypatch):
    from twobyteasr.projects import save_lock
    from twobyteasr.projects.project_disk import writing
    from twobyteasr.projects.studio_project import load_project, save_project
    monkeypatch.setattr(save_lock, 'SECONDS', .6)
    before, project = path.read_bytes(), load_project(path)
    first, second = two_windows(path)
    project.cues[0].text = '丙寫的'
    with pytest.raises(save_lock.SaveLockUnavailable, match='另一个程序正在保存.*另存副本'):
        with writing(path, project._studio_disk_version):
            save_project(project, path)
    assert path.read_bytes() == before
    copy = path.with_name('副本.2byteproj')
    with writing(copy, None, exclusive=True):
        save_project(project, copy)
    assert first_line(copy) == '丙寫的' and path.read_bytes() == before
    second.kill()
    second.communicate()
    lab.signal(path, 'A-go')
    assert result(first)['error'] == '' and first_line(path) == '甲寫的'


def test_many_saves_from_several_programs_lose_nothing(path, switch):
    """四個程序各存 15 次；鎖檔每次存完都刪掉再重建，也不會有兩個人同時以為自己拿到鎖。"""
    names = 'ABCD'
    programs = [child('many', path, name, 15) for name in names]
    for name in names:
        lab.wait_for(path, name + '-open')
    for name in names:
        lab.signal(path, name + '-start')
    for program in programs:
        result(program)
    assert sorted(first_line(path).split()[1:]) == sorted(f'{name}{index}' for name in names for index in range(15))
    assert left_over(path) == []


# ---------------------------------------------------------------- 拿不到鎖

def no_locks_here(monkeypatch):
    """這種磁碟不支援鎖。"""
    from twobyteasr.projects import save_lock

    def refuse(_handle):
        raise OSError(errno.ENOLCK, 'No locks available')
    monkeypatch.setattr(save_lock, '_lock', refuse)


def blocked_name(path):
    """鎖檔的位置被別的東西佔住，建不出來。"""
    from twobyteasr.projects.save_lock import lock_path
    lock_path(path).mkdir()


@pytest.mark.parametrize('why', ['unsupported', 'blocked'])
@pytest.mark.parametrize('saver', ['window', 'retry', 'plain'])
def test_without_a_lock_nothing_is_written_and_the_original_stays(path, switch, monkeypatch, why, saver):
    from twobyteasr.projects.project_disk import save_candidate, writing
    from twobyteasr.projects.save_lock import SaveLockUnavailable
    from twobyteasr.projects.studio_project import load_project, save_project
    project = load_project(path)
    before = path.read_bytes()
    no_locks_here(monkeypatch) if why == 'unsupported' else blocked_name(path)
    project.cues[0].text = '人寫的'
    with pytest.raises(SaveLockUnavailable, match='无法确认.*另存副本'):
        if saver == 'window':
            with writing(path, project._studio_disk_version):
                save_project(project, path)
        elif saver == 'retry':
            save_candidate(project, project, path)
        else:
            save_project(project, path)
    assert path.read_bytes() == before
    copy = path.with_name('副本.2byteproj')          # 另存一定要走得通，不支援鎖的磁碟也一樣
    save_project(project, copy)
    assert first_line(copy) == '人寫的'


@pytest.mark.parametrize('why', ['unsupported', 'blocked'])
def test_the_repair_page_writes_nothing_without_a_lock_either(path, switch, monkeypatch, tmp_path, why):
    from twobyteasr.app import completion_ai_repair as repair
    from twobyteasr.projects.save_lock import SaveLockUnavailable
    from twobyteasr.projects.studio_project import load_project
    monkeypatch.setattr(repair, 'backup_root', lambda: tmp_path / 'backups')
    plan = repair.plan_repair(load_project(path), {}, path, settings={'models': {}})
    result, before = repair.run_repair(plan, set()), path.read_bytes()
    no_locks_here(monkeypatch) if why == 'unsupported' else blocked_name(path)
    with pytest.raises(SaveLockUnavailable, match='另存副本'):
        repair.commit_repair(plan, result)
    assert path.read_bytes() == before


def test_a_lock_file_that_is_taken_away_during_the_save_stops_it(path, switch):
    from twobyteasr.projects.project_disk import writing
    from twobyteasr.projects.save_lock import SaveLockUnavailable, lock_path
    from twobyteasr.projects.studio_project import load_project, save_project
    if os.name == 'nt':
        pytest.skip('Windows 不讓人刪掉開著的檔案')
    project, before = load_project(path), path.read_bytes()
    with pytest.raises(SaveLockUnavailable, match='锁文件被移走'):
        with writing(path, project._studio_disk_version):
            lock_path(path).unlink()
            save_project(project, path)
    assert path.read_bytes() == before
    save_project(project, path)                      # 下一次照常


def test_two_names_of_one_folder_meet_at_the_same_lock(path, switch, tmp_path):
    from twobyteasr.projects import save_lock
    other = tmp_path.parent / (tmp_path.name + '-other-name')
    try:
        other.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip('這台不能建連結')
    assert save_lock.lock_path(other / path.name) == save_lock.lock_path(path)


# ---------------------------------------------------------------- 真的工作台頁面

def test_the_window_offers_a_copy_when_the_lock_cannot_be_had(tmp_path, switch, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from twobyteasr.design.soft_message import SoftMessage
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    path = lab.make_project(tmp_path / 'main.2byteproj', lines=5)
    copy, shown = tmp_path / '副本.2byteproj', []
    with lab.studio_page(path) as page:
        before = path.read_bytes()
        no_locks_here(monkeypatch)
        page.undo_stack.push(SetCueFieldsCommand(page.project, 'c0', {'text': '人工改的稿'}, '改字幕'))
        ended = []
        page.save(on_finished=lambda _path, error: ended.append(error))
        lab.until(lambda: ended)
        assert '另存副本' in str(ended[0]) and path.read_bytes() == before
        assert '另存副本' in page.save_state.toolTip() and page.project.cues[0].text == '人工改的稿'
        real = SoftMessage.__init__

        def remember(box, parent, title, text, **options):
            shown.append((title, text))
            real(box, parent, title, text, **options)
        monkeypatch.setattr(SoftMessage, '__init__', remember)
        monkeypatch.setattr(SoftMessage, 'exec', lambda _box: 1)
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *_, **__: (str(copy), ''))
        ended.clear()
        page.save(on_finished=lambda _path, error: ended.append(error))
        lab.until(lambda: ended)
        assert ended == [None] and first_line(copy) == '人工改的稿' and path.read_bytes() == before
    assert shown and '另存副本' in shown[0][1] and '已更改' not in shown[0][0]


# ---------------------------------------------------------------- 關著

def test_switched_off_it_does_nothing_at_all(path, monkeypatch):
    from twobyteasr.projects import save_lock
    from twobyteasr.projects.project_disk import writing
    from twobyteasr.projects.studio_project import load_project, save_project
    monkeypatch.delenv(SWITCH, raising=False)
    touched = []
    monkeypatch.setattr(save_lock, '_take', lambda *_: touched.append(True))
    project = load_project(path)
    with writing(path, project._studio_disk_version):
        save_project(project, path)
    assert not touched and not save_lock._held and left_over(path) == []


def test_the_project_file_is_the_same_with_and_without_it(path, monkeypatch):
    from twobyteasr.projects.studio_project import load_project, save_project
    project, files = load_project(path), []
    for value in ('0', '1'):
        monkeypatch.setenv(SWITCH, value)
        save_project(project, path)
        files.append((json.loads(path.read_text(encoding='utf-8')), sorted(item.name for item in path.parent.iterdir())))
    for data, _names in files:
        data.pop('updated_at')
    assert files[0] == files[1]
