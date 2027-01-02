"""AI 斷句被取消、關掉視窗或記錄檔壞掉之後再按一次（同一個程序、真的工作台頁面）；程序被強制結束的在 ``test_line_breaks_survive_an_exit.py``。

服務是假的，資料是合成的。
"""
import json

import pytest

from tests import line_break_child as lab


@pytest.fixture
def desk(tmp_path):
    """真的工作台頁面，和它的假服務。"""
    lab.make_project(tmp_path)
    service = lab.Service(tmp_path, 'here')
    with lab.product(service), lab.studio_page(tmp_path / 'main.2byteproj') as page:
        page.service = service
        yield page


def cancel_during(page, reply):
    def answered():
        if len(page.service.asked) == reply:
            page._refine_worker.requestInterruption()
    page.service.answered = answered


def texts(page):
    return [cue.text for cue in page.project.cues]


@pytest.mark.parametrize('restarted', [False, True])
def test_a_cancelled_run_changes_nothing_and_the_next_one_goes_on(desk, restarted):
    before = texts(desk)
    cancel_during(desk, 2)
    task = lab.break_all(desk)
    assert task.cancelled and texts(desk) == before and len(desk.service.asked) == 2
    paid = sum(desk.service.asked, [])
    if restarted:
        lab.restart()
    desk.service.asked.clear()
    desk.service.answered = lambda: None
    lab.break_all(desk)
    assert not set(paid) & set(sum(desk.service.asked, [])) and len(sum(desk.service.asked, [])) == 20
    assert ''.join(texts(desk)) == ''.join(before) and len(texts(desk)) > len(before)


def test_nothing_is_kept_from_the_notes_when_they_cannot_be_written(desk, monkeypatch):
    """磁碟滿了：斷句照樣做完；取消後在同一個程序裡再按，也不重問。"""
    from twobyteasr.subtitle_rules import line_break_answers

    def full(_handle):
        raise OSError(28, 'No space left on device')
    monkeypatch.setattr(line_break_answers.os, 'fsync', full)
    cancel_during(desk, 2)
    lab.break_all(desk)
    desk.service.answered = lambda: None
    lab.break_all(desk)
    assert sorted(sum(desk.service.asked, [])) == sorted(f'c{index}' for index in range(lab.LINES))


def test_asking_again_for_a_finished_caption_really_asks_again(desk):
    """已經有結果的句子，人要求重做就是要新的答案，不拿舊的充數；存檔重開之後也一樣。"""
    lab.break_all(desk)
    lab.save(desk)
    kept = next(cue.id for cue in desk.project.cues if cue.text.startswith('北京') and len(cue.text) > 6)
    for restarted in (False, True):
        if restarted:
            lab.restart()
        desk.service.asked.clear()
        lab.break_all(desk, whole_project=False, retry_ids=[kept])
        assert kept in sum(desk.service.asked, [])


def test_undoing_the_breaks_and_running_again_asks_again(desk):
    before = texts(desk)
    lab.break_all(desk)
    desk.undo_stack.undo()
    assert texts(desk) == before
    desk.service.asked.clear()
    lab.break_all(desk)
    assert len(sum(desk.service.asked, [])) == lab.LINES


def test_another_model_is_another_question(desk):
    cancel_during(desk, 2)
    lab.break_all(desk)
    desk.service.asked.clear()
    desk.service.answered, desk.service.model = lambda: None, 'm2'
    lab.break_all(desk)
    assert len(sum(desk.service.asked, [])) == lab.LINES


def test_a_caption_locked_or_edited_while_the_run_was_stopped_is_left_alone(desk):
    """取消之後，人把一句已答的鎖住、一句改寫：鎖住的不動，改寫的用新字重問，誰都不會變回舊字。"""
    from twobyteasr.timeline.studio_commands import SetCueFieldsCommand
    cancel_during(desk, 2)
    lab.break_all(desk)
    desk.undo_stack.push(SetCueFieldsCommand(desk.project, 'c11', {'text': '北京人自己写的'}, '改字幕'))
    desk.project.studio_state.setdefault('caption_timeline', {}).setdefault('instances', {}).setdefault('c12', {})['locked'] = True
    locked = next(cue.text for cue in desk.project.cues if cue.id == 'c12')
    desk.service.asked.clear()
    desk.service.answered = lambda: None
    lab.break_all(desk)
    now = {cue.id: cue.text for cue in desk.project.cues}
    assert now['c11'] == '北京人自己写的' and now['c12'] == locked
    again = sum(desk.service.asked, [])
    assert 'c11' in again and 'c12' not in again and len(again) == 21


@pytest.mark.parametrize('seed', [1, 2, 103])
def test_whatever_a_person_does_in_between(tmp_path, seed):
    """斷句、取消、改字、鎖住、撤銷、存檔、重開，隨機混著來：字不變，付過還沒用的不再問，做到底就全部斷好。"""
    done, wrong = lab.session(seed, tmp_path)
    assert not wrong, (done, wrong)


# ---------------------------------------------------------------- 記錄檔壞掉

def notes():
    from twobyteasr.runtime_paths import user_data_root
    return sorted((user_data_root() / 'cache' / 'text-ai').glob('line-breaks-*.jsonl'), key=lambda path: path.stat().st_mtime)[-1]


@pytest.mark.parametrize('damage', ['torn', 'nonsense', 'impossible', 'gone'])
def test_damaged_notes_are_asked_for_again_and_never_applied(desk, damage):
    """只寫到一半、亂碼、斷點不合法、整個不見：那幾句重問，結果仍然正確。"""
    before = texts(desk)
    cancel_during(desk, 2)
    lab.break_all(desk)
    lab.restart()
    path, lost = notes(), 0
    lines = [line for line in path.read_text(encoding='utf-8').splitlines() if line]
    assert len(lines) == 80 and not any(text[:4] in path.read_text(encoding='utf-8') for text in before)
    if damage == 'torn':
        path.write_text('\n'.join(lines)[:-20], encoding='utf-8')
        lost = 1
    elif damage == 'nonsense':
        path.write_bytes(b'\xff\xfe\x00[1,2,3]\n{"a":1}\nnull\n' + '\n'.join(lines).encode()[30:])
        lost = 1
    elif damage == 'impossible':
        broken = [json.loads(line) for line in lines]
        for entry, row in zip(broken, ({'action': 'split', 'split_after_chars': [99]}, {'action': 'erase'},
                                       {'action': 'split', 'split_after_chars': 'x'}, {})):
            entry[1] = row
        path.write_text('\n'.join(map(json.dumps, broken)), encoding='utf-8')
        lost = 4
    else:
        path.unlink()
        lost = 80
    desk.service.asked.clear()
    desk.service.answered = lambda: None
    lab.break_all(desk)
    assert len(sum(desk.service.asked, [])) == 20 + lost
    assert ''.join(texts(desk)) == ''.join(before)
    assert len(texts(desk)) == lab.LINES + 70


def test_a_note_after_a_torn_line_is_readable(desk):
    """上次寫到一半的那一行，不會連累下一次寫的。"""
    cancel_during(desk, 1)
    lab.break_all(desk)
    path = notes()
    path.write_bytes(path.read_bytes().rstrip()[:-15])
    lab.restart()
    desk.service.asked.clear()
    cancel_during(desk, 1)
    lab.break_all(desk)
    first = sum(desk.service.asked, [])
    lab.restart()
    desk.service.asked.clear()
    desk.service.answered = lambda: None
    lab.break_all(desk)
    assert not set(first) & set(sum(desk.service.asked, []))
    assert len(first) + len(sum(desk.service.asked, [])) == lab.LINES - 39
