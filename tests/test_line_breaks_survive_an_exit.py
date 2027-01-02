"""AI 斷句做到一半程序就沒了：已經回答的批次不丟，重新打開後由人再按一次，只補沒答完的；人工改過的字不被蓋掉。

服務是假的，資料是合成的；被強制結束的程序、工作台頁面、重試視窗和工程檔都是真的。
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests import line_break_child as lab

ROOT = Path(__file__).resolve().parents[1]
KILLED = -9 if os.name != 'nt' else 15


def child(entry, folder, name, dies_at=0, *flags, data=None):
    env = dict(os.environ, PYTHONIOENCODING='utf-8', **({'TWOBYTEASR_TEST_ROOT': str(data)} if data else {}))
    return subprocess.Popen([sys.executable, '-m', 'tests.line_break_child', entry, str(folder), name, str(dies_at), *flags],
                            cwd=ROOT, text=True, encoding='utf-8', stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env)


def killed(process):
    out, err = process.communicate(timeout=180)
    assert process.returncode == KILLED, err[-2000:]
    last = (out.strip().splitlines() or [''])[-1]
    return json.loads(last) if last.startswith('{') else None


def finished(process):
    out, err = process.communicate(timeout=180)
    assert process.returncode == 0 and out.strip(), err[-2000:]
    return json.loads(out.strip().splitlines()[-1])


def asked(folder, run):
    """``run`` 每次送出的句子（文字）。"""
    rows = [json.loads(line) for line in (Path(folder) / 'asked.jsonl').read_text(encoding='utf-8').splitlines()]
    return [row['texts'] for row in rows if row['run'] == run]


def every_text(folder):
    from twobyteasr.projects.studio_project import load_project
    return sorted(cue.text for cue in load_project(Path(folder) / 'main.2byteproj').cues)


# ---------------------------------------------------------------- 程序被強制結束

def interrupted_and_whole(folder, entry, *flags):
    """同一份資料做兩次：一次不受打擾；一次在第三批的回覆送達時被殺，再由另一個程序做完。"""
    whole = folder / 'whole'
    whole.mkdir()
    for place in (folder, whole):
        lab.make_project(place, translated=entry == 'translation')
    undisturbed = child(entry, whole, 'whole', data=folder / 'other-data')
    killed(child(entry, folder, 'first', 3))
    second = finished(child(entry, folder, 'second', 0, *flags))
    return second, finished(undisturbed), sorted(sum(asked(whole, 'whole'), []))


@pytest.mark.parametrize('entry', ['page', 'retry', 'repair', 'link', 'mcp', 'translation',
                                   'film-zh', 'film-en', 'film-fr', 'film-ko'])
def test_after_a_crash_only_the_unanswered_captions_are_asked_for(tmp_path, entry):
    """第三批的回覆送達時程序被殺。重開後再按一次：前兩批不重問，結果和一次做完的完全一樣。
    ``film-zh``（辨識流程的中文斷句）本來就這樣；其他九個入口以前都是整份重問。"""
    second, undisturbed, everything = interrupted_and_whole(tmp_path, entry)
    first, later = asked(tmp_path, 'first'), sum(asked(tmp_path, 'second'), [])
    answered = sum(first[:2], [])
    assert len(first) == 3 and answered
    assert not set(answered) & set(later)
    assert sorted(answered + later) == everything
    assert second['rows'] == undisturbed['rows']


@pytest.mark.parametrize('language', ['zh', 'en'])
def test_batches_that_end_where_the_speaker_pauses_are_kept_too(tmp_path, language):
    """一口氣說好幾句時，一批會提早在停頓處結束（批次大小不一）；重跑時切在同樣的地方，答過的批次照樣不再問。"""
    whole = tmp_path / 'whole'
    whole.mkdir()
    undisturbed = child(f'film-{language}', whole, 'whole', 0, 'nonstop', data=tmp_path / 'other-data')
    killed(child(f'film-{language}', tmp_path, 'first', 3, 'nonstop'))
    second, undisturbed = finished(child(f'film-{language}', tmp_path, 'second', 0, 'nonstop')), finished(undisturbed)
    batches, again = asked(whole, 'whole'), asked(tmp_path, 'second')
    assert language != 'zh' or {len(batch) for batch in batches} != {40, 20}      # 真的挪過邊界
    assert len(again) == 1 and again[0] in batches
    assert second['rows'] == undisturbed['rows']


def test_a_new_recognition_that_was_asked_to_forget_its_answers_does(tmp_path):
    """人選了「不用上次的斷句結果」：全部重問。"""
    _second, _whole, everything = interrupted_and_whole(tmp_path, 'film-fr', 'fresh')
    assert sorted(sum(asked(tmp_path, 'second'), [])) == everything


@pytest.mark.parametrize('language', ['en', 'fr', 'ko'])
def test_a_film_with_one_unusable_answer_asks_for_that_batch_again_only(tmp_path, language):
    lab.make_project(tmp_path)
    finished(child(f'film-{language}', tmp_path, 'first', 0, 'wrong:50'))
    finished(child(f'film-{language}', tmp_path, 'second'))
    batches = asked(tmp_path, 'first')
    assert asked(tmp_path, 'second') == [batches[1]]        # 第 41 到 80 句那一批
    finished(child(f'film-{language}', tmp_path, 'third'))
    assert asked(tmp_path, 'third') == []


def test_two_crashes_in_a_row_still_cost_nothing_twice(tmp_path):
    lab.make_project(tmp_path)
    everything = every_text(tmp_path)
    killed(child('retry', tmp_path, 'first', 2))
    killed(child('retry', tmp_path, 'second', 3))
    finished(child('retry', tmp_path, 'third'))
    answered = asked(tmp_path, 'first')[:1] + asked(tmp_path, 'second')[:2] + asked(tmp_path, 'third')
    assert sorted(sum(answered, [])) == everything


def test_what_a_person_wrote_after_the_crash_is_kept_and_asked_for_anew(tmp_path):
    """重開後先改一句已經斷好的、一句還沒斷的：這兩句用新的字重問，其他已答的不重問，字一個都不變回去。"""
    lab.make_project(tmp_path)
    killed(child('page', tmp_path, 'first', 3))
    second = finished(child('page', tmp_path, 'second', 0, 'edit:c10:北京的雨下得很大', 'edit:c85:北京的风也不小'))
    later = sum(asked(tmp_path, 'second'), [])
    assert '北京的雨下得很大' in later and '北京的风也不小' in later
    assert len(later) == 21 and not set(sum(asked(tmp_path, 'first')[:2], [])) & set(later)
    texts = [row[0] for row in second['rows']]
    assert '北京的雨下得很大' in texts and '北京的风也不小' in texts


def test_what_a_person_typed_while_the_answers_were_coming_in_is_kept(tmp_path):
    """第三批還在等回覆，人改了一句已答的、一句還沒答的，自動保存之後程序被殺。重開後兩句都是人寫的字，再斷一次也不變。"""
    lab.make_project(tmp_path)
    killed(child('page', tmp_path, 'first', 0, 'type:c10:北京的雨下得很大', 'type:c85:北京的风也不小'))
    before = every_text(tmp_path)
    second = finished(child('page', tmp_path, 'second'))
    later = sum(asked(tmp_path, 'second'), [])
    assert '北京的雨下得很大' not in before
    assert '北京的雨下得很大' in later and '北京的风也不小' in later and len(later) == 21
    texts = [row[0] for row in second['rows']]
    assert '北京的雨下得很大' in texts and '北京的风也不小' in texts


def test_a_crash_after_the_breaks_were_applied_but_not_saved_costs_nothing(tmp_path):
    lab.make_project(tmp_path)
    before = every_text(tmp_path)
    done = killed(child('page', tmp_path, 'first', 0, 'die-unsaved'))
    assert every_text(tmp_path) == before and len(done['rows']) > lab.LINES
    again = finished(child('page', tmp_path, 'second'))
    assert asked(tmp_path, 'second') == [] and again['rows'] == done['rows']


def test_answers_that_only_wait_for_word_times_survive_a_crash_too(tmp_path):
    """字幕沒有字的時間時，AI 的斷點要等本機量完才用得上。量到一半被殺：重開後只重量，不重問。"""
    whole = tmp_path / 'whole'
    whole.mkdir()
    lab.make_project(tmp_path, words=False)
    lab.make_project(whole, words=False)
    undisturbed = child('page', whole, 'whole', data=tmp_path / 'other-data')
    killed(child('page', tmp_path, 'first', 0, 'die-measuring'))
    assert set(sum(asked(tmp_path, 'first'), [])) == set(every_text(tmp_path))
    second, whole = finished(child('page', tmp_path, 'second')), finished(undisturbed)
    assert asked(tmp_path, 'second') == []
    assert second['rows'] == whole['rows'] and len(second['rows']) == lab.LINES + 70
