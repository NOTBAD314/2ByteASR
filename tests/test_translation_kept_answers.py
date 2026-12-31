"""When an answer kept from an earlier run may be used, and when its file may go."""
import json
import threading

import pytest

from tests import translation_layers as walk
from tests.test_translation_paid_answers import (ALL, asked, files, loaded, refuse_once, resumed, service, shown,  # noqa: F401
                                                 translate, waiting)
from tests.translation_layers import LINES, SAID
from tests.studio_layers import planted


def new_job(project, **options):
    from twobyteasr.subtitle_rules.translation_jobs import TranslationJob
    return TranslationJob(project.project_id, project=project, **options)


def stopped_run(project, service, landed=True, **options):
    """A run stopped while its request was out; the answer came in after the run had ended."""
    job, stop, seen = new_job(project), threading.Event(), len(service.requests)
    service.gate.clear()
    run = threading.Thread(target=lambda: translate(project, job=job, cancel_check=stop.is_set, max_items=8, cache={}, **options))
    run.start()
    assert service.wait(seen + 1)
    stop.set()
    run.join(10)
    assert not run.is_alive() and job.out
    job.finish()
    if landed:
        land(service, job)
    return job


def opened_twice(folder):
    """One project file, opened two times."""
    from twobyteasr.projects.studio_project import load_project
    path = walk.film(folder)
    return load_project(path), load_project(path)


def land(service, job):
    service.gate.set()
    assert walk.pump(10, lambda: not job.out)


def words(result):
    return {key: item.text for key, item in result.translations.items()}


@pytest.mark.parametrize('change', ['nothing', 'target', 'style', 'context', 'model'])
def test_an_answer_that_landed_after_the_stop_belongs_to_the_wishes_it_was_asked_with(tmp_path, service, change):
    from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.local_models import local_translation
    from twobyteasr.subtitle_rules import subtitle_translation
    project = loaded(tmp_path)
    stopped_run(project, service)
    provider = local_translation.translation_provider(GLOBAL_PROVIDER_REGISTRY.settings())
    if change == 'model':
        provider.model = 'another-model'
    service.requests.clear()
    result = subtitle_translation.translate(
        project, None, provider, target='zh-Hant' if change == 'target' else 'zh-Hans', job=new_job(project), cache={},
        style_prompt='像朋友聊天' if change == 'style' else '', game_context='Another game' if change == 'context' else '')
    assert asked(service) == (set() if change == 'nothing' else set(LINES))
    assert change == 'target' or words(result) == ALL


def test_asking_for_other_words_after_a_stop_asks_every_time_but_the_first(tmp_path, monkeypatch, service):
    """The answer nobody saw is given once; the captions beside it keep waiting in the file."""
    walk.needs_writer()
    from twobyteasr.studio.translation_actions import retranslate_cue
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        stopped_run(page.project, service)
        assert service.paid == 8
        said = []
        for turn, text in enumerate(('还要更多箭', '箭快用完了', '箭不够了')):
            service.table = {**SAID, LINES['c4']: text}
            assert retranslate_cue(page, 'c4', sync=True) is True
            said.append(shown(page)['c4'])
            assert service.paid == 8 + turn
            walk.save(page, f'turn {turn}')
        assert said == [ALL['c4'], '箭快用完了', '箭不够了']
        page.undo_stack.undo()
        service.table = {**SAID, LINES['c4']: '再给我点箭'}
        assert retranslate_cue(page, 'c4', sync=True) is True and shown(page)['c4'] == '再给我点箭'
        walk.translated(page, 'pending')
        assert shown(page) == {**ALL, 'c4': '再给我点箭'} and service.paid == 11     # the other seven came from the file
        walk.closed(page)
        walk.save(page, 'all of it')
    assert files() == []


def test_a_recovered_project_that_shows_the_answer_gets_other_words(tmp_path, service):
    project, again = opened_twice(tmp_path)
    job = new_job(project)
    translate(project, ids=['c4'], job=job)
    job.written(['c4'])
    job.finish()
    from twobyteasr.subtitle_rules.subtitle_translation import apply_translation_result
    result = translate(again, ids=['c4'], job=new_job(again))
    assert result.cache_hits == ['c4'] and service.paid == 1     # not shown there: it is used
    apply_translation_result(again, result)
    service.table = {**SAID, LINES['c4']: '箭快用完了'}
    assert words(translate(again, ids=['c4'], job=new_job(again))) == {'c4': '箭快用完了'} and service.paid == 2


def test_a_save_keeps_the_file_of_a_request_that_is_still_out(tmp_path, monkeypatch, service):
    """Stopped, started, stopped again, saved: what the page promised about the answer on its way holds."""
    walk.needs_writer()
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        first = stopped_run(page.project, service, landed=False)
        dialog = walk.window(page, 'all')
        dialog.start_button.click()
        walk.pump(.4)
        dialog._cancel_or_close()
        walk.settle(dialog, 5)
        walk.closed(page)
        assert page.cue_controller.set_text('c0', 'Good morning to all of you')
        walk.save(page, 'while it is out')
        assert first.path.exists()
        land(service, first)
        service.table = {**SAID, 'Good morning to all of you': '各位早上好'}
        walk.translated(page, 'pending')
        assert shown(page)['c7'] == ALL['c7'] and shown(page)['c0'] == '各位早上好'
        assert not {'c3', 'c4', 'c5', 'c6', 'c7'} & {key for ids in service.asked[1:] for key in ids}


def test_a_save_keeps_the_file_another_program_is_writing(tmp_path, service):
    """Its request has no answer yet and this program knows nothing of it."""
    from twobyteasr.subtitle_rules import translation_jobs
    project = loaded(tmp_path)
    other = stopped_run(project, service, landed=False)
    translation_jobs._live.clear()
    mine = new_job(project)
    mine.finish()
    translation_jobs.project_saved(project)
    assert other.path.exists()
    land(service, other)
    assert words(translate(project, job=new_job(project), cache={})) == ALL and service.paid == 8


def test_an_answer_that_lands_while_the_next_run_is_starting_is_seen(tmp_path, service):
    project = loaded(tmp_path)
    first = stopped_run(project, service, landed=False)
    job = new_job(project)                                       # what the window makes first
    land(service, first)
    assert words(translate(project, job=job, cache={})) == ALL and service.paid == 8


def test_an_edited_line_costs_its_own_sentence_of_an_unchecked_answer(tmp_path, service):
    project = loaded(tmp_path)
    stopped_run(project, service)
    project.cues[6].text = 'We never rest'
    service.table = {**SAID, 'We never rest': '我们从不休息'}
    service.requests.clear()
    result = translate(project, job=new_job(project), cache={})
    assert words(result) == {**ALL, 'c6': '我们从不休息'}
    assert 'c6' in asked(service) and asked(service) <= {'c5', 'c6', 'c7'}


def test_one_caption_does_not_wait_for_the_whole_run_beside_it(tmp_path, service):
    import time
    project = loaded(tmp_path)
    service.plan = ['hold:6']
    job, stop = new_job(project), threading.Event()
    run = threading.Thread(target=lambda: translate(project, job=job, cancel_check=stop.is_set, max_items=8, cache={}))
    run.start()
    assert service.wait(1)
    began = time.monotonic()
    assert words(translate(project, ids=['c4'], job=new_job(project))) == {'c4': ALL['c4']}
    assert time.monotonic() - began < 4
    run.join(20)


def test_closed_without_saving_and_opened_again_pays_once(tmp_path, service):
    from twobyteasr.subtitle_rules import translation_jobs
    project, again = opened_twice(tmp_path)
    job = new_job(project)
    translate(project, job=job)
    job.written(LINES)
    job.finish()
    assert sorted(translation_jobs.waiting(again, 'zh-Hans')) == sorted(LINES) and not translation_jobs.waiting(project, 'zh-Hans')
    translation_jobs.project_saved(again)                        # the file holds none of them
    assert job.path.exists()
    assert words(translate(again, job=new_job(again), cache={})) == ALL and service.paid == 8


def test_another_tone_leaves_the_answers_of_the_first_one(tmp_path, service):
    from twobyteasr.subtitle_rules import translation_jobs
    from twobyteasr.subtitle_rules.subtitle_translation import apply_translation_result
    project = loaded(tmp_path)
    first = new_job(project)
    translate(project, job=first)                                # its write was refused
    first.finish()
    second = new_job(project)
    service.table = {text: said + '！' for text, said in SAID.items()}
    apply_translation_result(project, translate(project, job=second, style_prompt='像朋友聊天'))
    second.written(LINES)
    second.finish()
    assert service.paid == 16
    translation_jobs.project_saved(project)
    assert first.path.exists() and not second.path.exists()
    assert words(translate(project, job=new_job(project), cache={})) == ALL and service.paid == 16


def test_the_page_promises_only_what_it_can_know(tmp_path, monkeypatch, service):
    walk.needs_writer()
    from twobyteasr.subtitle_rules import translation_jobs
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        refuse_once(monkeypatch)
        dialog = walk.translated(page)
        assert '设置没变' in dialog.status.text() and '设置没变' in waiting(dialog)
        reads, real = [], translation_jobs.read
        monkeypatch.setattr(translation_jobs, 'read', lambda path: reads.append(path) or real(path))
        for _ in range(3):
            dialog._refresh_counts()
        assert reads == []                                       # counted once, not at every edit


def test_words_changed_and_changed_back_keep_their_older_answer(tmp_path, service):
    """The newer file answers other words of c0: it says nothing about the answer the older file holds."""
    from twobyteasr.subtitle_rules import translation_jobs
    project = loaded(tmp_path)
    first = new_job(project)
    translate(project, job=first, cache={})                      # its write was refused
    first.finish()
    project.cues[0].text = 'Good evening'
    service.table = {**SAID, 'Good evening': '晚上好'}
    second = new_job(project)
    translate(project, ids=['c0'], job=second, cache={})
    second.finish()
    project.cues[0].text = LINES['c0']
    translation_jobs.project_saved(project)
    paid = service.paid
    assert words(translate(project, job=new_job(project), cache={})) == ALL and service.paid == paid


def test_other_words_are_asked_for_when_the_answer_that_landed_says_the_same(tmp_path, service):
    from twobyteasr.subtitle_rules.subtitle_translation import apply_translation_result
    project = loaded(tmp_path)
    apply_translation_result(project, translate(project, cache={}))
    stopped_run(project, service, overwrite_manual=True, overwrite_legacy=True)
    paid = service.paid
    service.table = {**SAID, LINES['c4']: '箭快用完了'}
    result = translate(project, ids=['c4'], job=new_job(project), overwrite_manual=True, overwrite_legacy=True)
    assert words(result) == {'c4': '箭快用完了'} and service.paid == paid + 1


def test_one_caption_changed_by_the_run_beside_it_says_so(tmp_path, monkeypatch, service):
    """Its words did not change, and the message must not say they did."""
    walk.needs_writer()
    from twobyteasr.studio import translation_actions
    from twobyteasr.subtitle_rules import subtitle_translation
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        said, real = [], subtitle_translation.translate
        monkeypatch.setattr(translation_actions, '_set_status', lambda _page, text: said.append(str(text)))

        def beside(source, *args, **options):
            result = real(source, *args, **options)
            subtitle_translation.apply_translation_result(page.project, real(page.project, ['c4'], args[1], target='zh-Hans'))
            return result
        monkeypatch.setattr(subtitle_translation, 'translate', beside)
        service.table = {**SAID, LINES['c4']: '还要箭'}
        assert translation_actions.retranslate_cue(page, 'c4', sync=True) is False
        assert said[-1] == '这条译文刚刚改过，没有覆盖'
        assert subtitle_translation.records_of(page.project)['c4']['text'] == '还要箭'
        planted(page)


# -- a late answer is checked by the run that asked for it --------------------
def shape_once(service, change):
    """The next answer has its rows changed by ``change(rows)``, which may move, swap or drop them."""
    real, left = service.shaped, [1]

    def shaped(kind, value, ids, lines):
        if not left:
            return real(kind, value, ids, lines)
        left.clear()
        rows = [dict(id=key, source_head=lines[key][:6], translation=service.say(lines[key])) for key in ids]
        return json.dumps(dict(items=change(rows))), 'stop'
    service.shaped = shaped


def one_early(rows, heads=True):
    """Every line carries the text of the next one and the last is missing."""
    return [{'id': row['id'], **({'source_head': after['source_head']} if heads else {}), 'translation': after['translation']}
            for row, after in zip(rows, rows[1:])]


def swapped(rows):
    a, b = rows[5], rows[6]
    rows[5], rows[6] = dict(b, id=a['id']), dict(a, id=b['id'])
    return rows


@pytest.mark.parametrize('heads', [True, False])
@pytest.mark.parametrize('ids', [None, ['c4'], ['c0', 'c2', 'c4', 'c6'], ['c2', 'c5']])
def test_a_late_answer_one_line_off_reaches_no_caption(tmp_path, service, heads, ids):
    """Whose line a text belongs to shows only beside the whole request, however few captions are wanted later."""
    project = loaded(tmp_path)
    shape_once(service, lambda rows: one_early(rows, heads))
    stopped_run(project, service)
    service.requests.clear()
    result = translate(project, ids=ids, job=new_job(project), cache={})
    assert words(result) == {key: ALL[key] for key in ids or ALL}
    assert asked(service) == set(ids or ALL)


def test_two_swapped_lines_stay_out_when_one_was_edited_since(tmp_path, service):
    project = loaded(tmp_path)
    shape_once(service, swapped)
    stopped_run(project, service)
    project.cues[6].text = 'We never rest'
    service.table = {**SAID, 'We never rest': '我们从不休息'}
    assert words(translate(project, job=new_job(project), cache={})) == {**ALL, 'c6': '我们从不休息'}


def test_late_answers_are_remembered_like_any_other(tmp_path, service):
    """The second run has them from the file; a third one from the translation cache, when the file is gone."""
    project = loaded(tmp_path)
    stopped_run(project, service)
    cache, job = {}, new_job(project)
    assert words(translate(project, job=job, cache=cache)) == ALL
    job.written(LINES)
    job.finish()
    from twobyteasr.subtitle_rules.translation_jobs import project_saved
    project_saved(project)
    assert files() == [] and words(translate(project, job=new_job(project), cache=cache)) == ALL and service.paid == 8


def test_another_language_does_not_wait_for_the_stopped_one(tmp_path, service):
    project, done = loaded(tmp_path), []
    stopped_run(project, service, landed=False)
    from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.local_models import local_translation
    from twobyteasr.subtitle_rules.subtitle_translation import translate as run
    provider = local_translation.translation_provider(GLOBAL_PROVIDER_REGISTRY.settings())
    beside = threading.Thread(target=lambda: done.append(run(project, None, provider, target='zh-Hant', job=new_job(project), cache={}, max_items=8)))
    beside.start()
    assert service.wait(2, 5)
    service.gate.set()
    beside.join(20)
    assert done


def reviewed(service, wording=lambda turn: '生硬', refused=()):
    """The service also answers the second and third step of a refined run. ``held``: from which request of a step on it
    waits for ``slow``."""
    service.steps, service.step_ids, service.held, service.slow, real = [], [], {}, threading.Event(), service.answer
    service.slow.set()

    def answer(body):
        for message in body.get('messages', ()):
            try:
                wish = json.loads(message['content']) if message['role'] == 'user' else {}
            except ValueError:
                wish = {}
            rows = wish.get('items') if isinstance(wish, dict) else None
            if rows and 'draft' in rows[0]:
                step = 'polish' if 'review' in rows[0] else 'reflect'
                service.step_ids.append([row['id'] for row in rows])
                service.steps.append(step)
                issue = wording(len(service.steps))
                if service.steps.count(step) >= service.held.get(step, 1000):
                    service.slow.wait(60)
                return 200, json.dumps(dict(items=[
                    dict(id=row['id'], translation=row['draft'] + '呀') if step == 'polish' else dict(id=row['id'], issues=[issue])
                    for row in rows if step == 'reflect' or row['id'] not in refused])), 'stop'
        return real(body)
    service.answer = answer


def refined_run(project, service, saved, stop_at='', count=1):
    """A refined run as the window makes it, ``saved`` being the translation cache on disk. ``stop_at``: stopped while the
    answer to the ``count``-th request of this step is out."""
    job, stop, cache, results = new_job(project), threading.Event(), dict(saved), []
    if stop_at:
        service.held[stop_at] = count
        service.slow.clear()

    def work():
        results.append(translate(project, job=job, cancel_check=stop.is_set, max_items=8, workers=1, cache=cache, mode='refined'))
        saved.update(cache)
        job.cached()
        job.finish()
    run = threading.Thread(target=work)
    run.start()
    if stop_at:
        assert walk.pump(20, lambda: service.steps.count(stop_at) >= count)
        walk.pump(.3)
        stop.set()
    run.join(5 if stop_at else 30)
    assert not run.is_alive()                                    # stopping frees the window at once
    return job, results[0]


def step_lands(service, *jobs):
    service.held.clear()
    service.slow.set()
    assert walk.pump(10, lambda: not any(job.steps for job in jobs))


POLISHED = {key: text + '呀' for key, text in ALL.items()}


@pytest.mark.parametrize('stop_at', ['reflect', 'polish'])
def test_a_refined_run_stopped_in_a_later_step_pays_for_each_step_once(tmp_path, service, stop_at):
    """The review never says the same twice, as a model does: asked again, the polish would be another request too."""
    from twobyteasr.subtitle_rules.translation_jobs import project_saved
    reviewed(service, wording=lambda turn: f'生硬{turn}')
    project, saved = loaded(tmp_path), {}
    job, _result = refined_run(project, service, saved, stop_at)
    assert job.steps
    step_lands(service, job)
    project_saved(project)
    again, result = refined_run(project, service, saved)
    assert words(result) == POLISHED and service.steps == ['reflect', 'polish'] and service.paid == 8
    again.written(LINES)
    project_saved(project)
    assert files() == []


def test_stopping_again_while_waiting_for_a_review_sends_nothing(tmp_path, service):
    reviewed(service)
    project, saved = loaded(tmp_path), {}
    first, _result = refined_run(project, service, saved, 'reflect')
    for _turn in range(3):
        refined_run(project, service, saved, 'reflect')
    assert service.steps == ['reflect']
    step_lands(service, first)
    assert words(refined_run(project, service, saved)[1]) == POLISHED and service.steps == ['reflect', 'polish']


def test_a_review_that_was_taken_is_safe_before_its_file_goes(tmp_path, service):
    from twobyteasr.subtitle_rules.translation_jobs import project_saved
    reviewed(service, wording=lambda turn: f'生硬{turn}')
    project, saved = loaded(tmp_path), {}
    first, _result = refined_run(project, service, saved, 'reflect')
    step_lands(service, first)
    second, _result = refined_run(project, service, saved, 'polish')
    second.written(LINES)
    project_saved(project)
    step_lands(service, second)
    project_saved(project)
    assert words(refined_run(project, service, saved)[1]) == POLISHED and service.steps == ['reflect', 'polish']


def test_a_review_in_the_middle_of_a_film_is_used_when_other_lines_are_open_too(tmp_path, service):
    """One line of the first review stayed open: the next run does not cut the film anew around it."""
    from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
    lines = {f'k{i:02d}': f'Sentence number {chr(97 + i % 26)}{chr(97 + i // 26)} is here.' for i in range(40)}
    service.table = {text: f'这里是句子{"甲乙丙丁戊己庚辛"[i % 8]}{"子丑寅卯辰"[i // 8]}' for i, text in enumerate(lines.values())}
    reviewed(service, refused={'k05'})
    project = SubtitleProject(media=StudioMedia('p.mkv', 'p.mkv', 60000, '', width=320, height=180), speakers=[StudioSpeaker('S00', 'A')],
                              cues=[StudioCue(key, i * 1200, i * 1200 + 1000, text, speaker_id='S00') for i, (key, text) in enumerate(lines.items())])
    project.generation_metadata['language'] = {'code': 'en'}
    saved = {}
    first, _result = refined_run(project, service, saved, 'reflect', count=2)
    step_lands(service, first)
    asked_before = [ids for step, ids in zip(service.steps, service.step_ids) if step == 'reflect']
    assert [len(ids) for ids in asked_before] == [20, 20]
    refined_run(project, service, saved)
    asked_again = [ids for step, ids in zip(service.steps, service.step_ids) if step == 'reflect'][2:]
    assert asked_again == [['k05']]


def test_a_refused_refined_run_is_not_paid_for_again_when_the_film_moved(tmp_path, service):
    reviewed(service)
    project = loaded(tmp_path)
    refined_run(project, service, {})                            # its write was refused, and its cache is lost
    for cue in project.cues:
        cue.start_ms += 500
        cue.end_ms += 500
    assert words(refined_run(project, service, {})[1]) == POLISHED and service.steps == ['reflect', 'polish'] and service.paid == 8


def test_a_recovered_refined_line_is_not_put_back_to_its_draft(tmp_path, service):
    """The recovered project shows the polished line: a wish for other words is not answered with its draft."""
    from twobyteasr.subtitle_rules.subtitle_translation import apply_translation_result
    reviewed(service)
    project, recovered = opened_twice(tmp_path)
    saved = {}
    job, _result = refined_run(project, service, saved)
    job.written(LINES)
    apply_translation_result(recovered, translate(recovered, cache=saved, mode='refined'))
    assert service.paid == 8
    service.table = {**SAID, LINES['c4']: '箭快用完了'}
    assert words(translate(recovered, ids=['c4'], job=new_job(recovered))) == {'c4': '箭快用完了'} and service.paid == 9


# -- when a file may go --------------------------------------------------------
def test_the_same_words_in_another_tone_end_nothing(tmp_path, service):
    from twobyteasr.subtitle_rules import translation_jobs
    from twobyteasr.subtitle_rules.subtitle_translation import apply_translation_result
    project = loaded(tmp_path)
    first = new_job(project)
    translate(project, job=first)                                # its write was refused
    first.finish()
    second = new_job(project)
    apply_translation_result(project, translate(project, job=second, style_prompt='像朋友聊天'))
    second.written(LINES)
    second.finish()
    translation_jobs.project_saved(project)
    assert first.path.exists() and not second.path.exists()
    assert words(translate(project, job=new_job(project), cache={})) == ALL and service.paid == 16


def test_a_copy_with_other_words_ends_nothing_of_the_first(tmp_path, service):
    from twobyteasr.subtitle_rules import translation_jobs
    project, copy = opened_twice(tmp_path)
    stopped_run(project, service)
    for cue in copy.cues[:7]:
        cue.text += ' again'
    job = new_job(copy)
    translate(copy, ids=['c0'], job=job)
    job.written(['c0'])
    job.finish()
    translation_jobs.project_saved(copy)
    service.requests.clear()
    assert words(translate(project, job=new_job(project), cache={})) == ALL and asked(service) == set()


def test_a_line_added_after_a_half_written_one_counts(tmp_path, service):
    from twobyteasr.subtitle_rules import translation_jobs
    project = loaded(tmp_path)
    first = new_job(project)
    translate(project, job=first)
    first.finish()
    with open(first.path, 'ab') as stream:
        stream.write(b'{"t":"writ')                              # the program died here
    second = new_job(project)
    translate(project, ids=['c4'], job=second)
    second.written(['c4'])
    second.finish()
    translation_jobs.project_saved(project)
    assert sorted(translation_jobs.read(first.path)['answers']) == sorted(set(LINES) - {'c4'})


@pytest.mark.parametrize('trouble', ['held by another program', 'only zeros'])
def test_a_file_that_cannot_be_read_at_a_save_is_no_empty_file(tmp_path, monkeypatch, service, trouble):
    from pathlib import Path
    from twobyteasr.subtitle_rules import translation_jobs
    project = loaded(tmp_path)
    first = new_job(project)
    translate(project, job=first)                                # its write was refused
    first.finish()
    real = Path.read_bytes
    if trouble == 'only zeros':
        first.path.write_bytes(bytes(4096))
    else:
        def held(path):
            if path == first.path:
                raise PermissionError(32, 'in use')
            return real(path)
        monkeypatch.setattr(Path, 'read_bytes', held)
    translation_jobs.project_saved(project)
    assert first.path.exists()
    if trouble != 'only zeros':
        monkeypatch.setattr(Path, 'read_bytes', real)
        assert words(translate(project, job=new_job(project), cache={})) == ALL and service.paid == 8


def test_a_file_of_a_newer_program_is_left_alone(tmp_path, service):
    from twobyteasr.subtitle_rules import translation_jobs
    project = loaded(tmp_path)
    first = new_job(project)
    translate(project, job=first)
    first.finish()
    first.path.write_bytes(first.path.read_bytes().replace(b'"version":1', b'"version":2', 1))
    job = new_job(project)
    translate(project, job=job)
    job.written(LINES)
    job.finish()
    translation_jobs.project_saved(project)
    assert service.paid == 16 and files() == [first.path]


def test_a_suggestion_that_was_shown_is_no_answer_to_a_wish_for_other_words(tmp_path, service):
    project = loaded(tmp_path)
    job = new_job(project)
    translate(project, job=job)
    job.left({'c4': 'manual', 'c5': 'source_changed'})           # one was shown beside the person's own words
    job.finish()
    service.requests.clear()
    translate(project, ids=['c4', 'c5'], job=new_job(project))
    assert asked(service) == {'c4'}


def test_a_retranslation_that_was_never_saved_is_used_after_opening_again(tmp_path, service):
    from twobyteasr.subtitle_rules.subtitle_translation import apply_translation_result
    project, again = opened_twice(tmp_path)
    for one in (project, again):
        apply_translation_result(one, translate(one, cache={}))
    service.table = {**SAID, LINES['c4']: '箭快用完了'}
    job = new_job(project)
    translate(project, ids=['c4'], job=job)
    job.written(['c4'])
    job.finish()
    paid = service.paid
    assert words(translate(again, ids=['c4'], job=new_job(again))) == {'c4': '箭快用完了'} and service.paid == paid


def test_a_film_that_was_cut_does_not_pay_for_its_translation_again(tmp_path, service):
    """The times are part of the old key and never of the request. The words around a caption are part of both."""
    project, cache = loaded(tmp_path), {}
    translate(project, cache=cache)
    for cue in project.cues:
        cue.start_ms += 700
        cue.end_ms += 700
    assert words(translate(project, cache=cache)) == ALL and service.paid == 8
    project.cues[1].text = 'Tomorrow we open the gate'
    service.requests.clear()
    translate(project, cache=cache)
    assert {'c0', 'c1', 'c2'} <= asked(service) and 'c7' not in asked(service)


def test_a_translation_kept_before_is_still_found(tmp_path, service):
    """A cache written by the version before has only the timed key."""
    project, cache = loaded(tmp_path), {}
    translate(project, cache=cache)
    assert len(cache) == 16
    old = dict(list(cache.items())[::2])
    assert words(translate(project, cache=old)) == ALL and service.paid == 8
