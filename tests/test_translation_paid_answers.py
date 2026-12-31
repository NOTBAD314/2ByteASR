"""What was paid for is written, or waits on disk and is used the next time. It is never asked for twice and never put on other words."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from scripts.fixed_ai_service import FixedAIService
from tests import translation_layers as walk
from tests.translation_layers import LINES, SAID

ALL = {cue_id: SAID[words] for cue_id, words in LINES.items()}
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def service(monkeypatch):
    from twobyteasr.subtitle_rules import translation_jobs
    found = FixedAIService(SAID)
    walk.use(found, monkeypatch)
    for jobs in translation_jobs._live.values():
        for job in jobs:
            job.close()
    for path in translation_jobs.folder().glob('*.jsonl') if translation_jobs.folder().exists() else ():
        path.unlink()
    translation_jobs._live.clear()
    yield found
    found.close()


def asked(service):
    return {cue_id for ids in service.asked for cue_id in ids}


def files():
    from twobyteasr.subtitle_rules import translation_jobs
    return sorted(translation_jobs.folder().glob('*.jsonl')) if translation_jobs.folder().exists() else []


def shown(page):
    return {cue_id: row['translation'] for cue_id, row in walk.agree(page, 'shown').items()}


def waiting(dialog):
    return dialog.scope_buttons['pending'].detail.text().replace('\xa0', ' ')


def refuse_once(monkeypatch, label=None):
    """The writer says no to the next translation, as it does when the document moved on under the command."""
    from twobyteasr.studio import field_projection
    real, left = field_projection.proposal, [1]

    def proposal(project, command):
        if left[0] and type(command).__name__ == 'ApplyTranslationSnapshotCommand':
            left[0] -= 1
            raise ValueError('refused on purpose')
        return real(project, command)
    monkeypatch.setattr(field_projection, 'proposal', proposal)
    return left


def forget_this_run():
    """The next start of the program knows nothing of the runs of this one."""
    from twobyteasr.subtitle_rules import translation_jobs
    translation_jobs._live.clear()


def translate(project, provider=None, ids=None, **options):
    from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.local_models import local_translation
    from twobyteasr.subtitle_rules import subtitle_translation
    provider = provider or local_translation.translation_provider(GLOBAL_PROVIDER_REGISTRY.settings())
    return subtitle_translation.translate(project, ids, provider, target='zh-Hans', **options)


def loaded(folder):
    from twobyteasr.projects.studio_project import load_project
    return load_project(walk.film(folder))


def test_a_refused_run_is_told_and_written_without_paying_again(tmp_path, monkeypatch, service):
    walk.needs_writer()
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        left = refuse_once(monkeypatch)
        dialog = walk.translated(page)
        assert left == [0] and not any(shown(page).values())
        assert 'refused on purpose' in dialog.status.text() and '翻好的 8 条留在这台电脑上' in dialog.status.text()
        assert '8 条上次已翻好' in waiting(dialog)
        assert service.paid == 8 and page.undo_stack.count() == 0
        dialog.start_button.click()
        walk.settle(dialog)
        assert shown(page) == ALL and service.paid == 8, service.asked
        walk.closed(page)
        _said, path, _kind = walk.everywhere(page, 'written the second time', tmp_path)
        assert files() == []                # the project holds them now
    with walk.opened(path, monkeypatch) as page:
        assert shown(page) == ALL


def test_a_refused_single_caption_is_told_and_written_without_paying_again(tmp_path, monkeypatch, service):
    walk.needs_writer()
    from twobyteasr.studio.translation_actions import retranslate_cue
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        refuse_once(monkeypatch)
        assert retranslate_cue(page, 'c4', sync=True) is False
        assert 'refused on purpose' in page.save_state.text() and '不会重新付费' in page.save_state.text()
        assert not any(shown(page).values()) and page.undo_stack.count() == 0
        assert retranslate_cue(page, 'c4', sync=True) is True
        assert shown(page)['c4'] == ALL['c4'] and service.paid == 1
        # Asking once more is a wish for other words: that request is real.
        service.table = {**SAID, LINES['c4']: '箭还不够'}
        assert retranslate_cue(page, 'c4', sync=True) is True
        assert shown(page)['c4'] == '箭还不够' and service.paid == 2


def test_another_project_was_opened_while_the_answer_was_out(tmp_path, monkeypatch, service):
    walk.needs_writer()
    from PySide6.QtCore import QTimer
    first, other = walk.film(tmp_path, name='first'), walk.film(tmp_path, name='other')
    with walk.opened(first, monkeypatch) as page:
        service.gate.clear()
        dialog = walk.window(page, 'all')
        dialog.start_button.click()
        assert service.wait(1)
        page.project_controller.open_project(other, single_shot_fn=QTimer.singleShot, skip_dirty_guard=True)
        assert walk.pump(30, lambda: page.project is not None and page.project.media.display_name == 'other.mkv')
        service.gate.set()
        walk.settle(dialog)
        assert not any(shown(page).values()) and page.undo_stack.count() == 0
        assert '翻好的 8 条留在这台电脑上' in dialog.status.text()
        walk.closed(page)
    with walk.opened(first, monkeypatch) as page:
        dialog = walk.translated(page, 'pending')
        assert shown(page) == ALL and service.paid == 8, service.asked
        walk.closed(page)
        walk.save(page, 'first')
    assert files() == []


def test_the_workbench_was_closed_in_the_middle_of_a_run(tmp_path, monkeypatch, service):
    """Leaving ends the connections, so what is under way then is asked again; what came before is not."""
    walk.needs_writer()
    from twobyteasr.subtitle_rules import subtitle_translation, translation_jobs
    monkeypatch.setattr(subtitle_translation, 'RECOMMENDED_BATCH_ITEMS', 3)
    path = walk.film(tmp_path)
    service.plan = ['ok', 'ok', 'hold:4']
    with walk.opened(path, monkeypatch) as page:
        dialog = walk.window(page, 'all')
        dialog.start_button.click()
        assert walk.pump(20, lambda: files() and len(translation_jobs.read(files()[0])['answers']) >= 5)
        thread = dialog._thread
    thread.join(30)
    assert not thread.is_alive()
    arrived = set(translation_jobs.read(files()[0])['answers'])
    before = len(service.requests)
    with walk.opened(path, monkeypatch) as page:
        walk.translated(page, 'pending')
        assert shown(page) == ALL
        assert {key for row in service.requests[before:] for key in row['ids']} == set(LINES) - arrived


def test_what_a_cut_off_answer_did_say_waits_too(tmp_path, monkeypatch, service):
    """Cut off, then the service is down for a moment, then the write is refused: nothing is paid for again."""
    walk.needs_writer()
    service.plan = ['cut:3', 'status:503']
    path = walk.film(tmp_path)
    refuse_once(monkeypatch)
    with walk.opened(path, monkeypatch) as page:
        walk.translated(page)
        walk.closed(page)
        assert not any(shown(page).values())
    asked = service.asked
    assert not {'c0', 'c1', 'c2', 'c3'} & {key for ids in asked[1:] for key in ids}
    with walk.opened(path, monkeypatch) as page:
        walk.translated(page, 'pending')
        assert shown(page) == ALL and service.asked == asked


def test_stop_keeps_the_answer_on_its_way_and_starting_again_waits_for_it(tmp_path, monkeypatch, service):
    walk.needs_writer()
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        service.gate.clear()
        dialog = walk.window(page, 'all')
        dialog.start_button.click()
        assert service.wait(1)
        dialog._cancel_or_close()
        walk.settle(dialog, 5)
        assert '还在路上的 8 条' in dialog.status.text() and not any(shown(page).values())
        dialog.start_button.click()
        walk.pump(.5)
        assert service.paid == 8 and dialog._thread is not None
        service.gate.set()
        walk.settle(dialog)
        assert shown(page) == ALL and service.paid == 8, service.asked
        walk.closed(page)
        walk.save(page, 'stopped and started')
    assert files() == []


CHILD = '''
import json
import sys
sys.path.insert(0, sys.argv[1])
from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
from twobyteasr.storage.settings import load_runtime_settings
from twobyteasr.local_models import local_translation
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, StudioSpeaker, SubtitleProject
from twobyteasr.subtitle_rules.subtitle_translation import translate
from twobyteasr.subtitle_rules.translation_jobs import TranslationJob
GLOBAL_PROVIDER_REGISTRY.bind(load_runtime_settings()[0])
lines = json.loads(sys.argv[2])
project = SubtitleProject(media=StudioMedia('p.mkv', 'p.mkv', 10000, '', width=320, height=180), speakers=[StudioSpeaker('S00', 'A'), StudioSpeaker('S01', 'B')],
                          cues=[StudioCue(key, i * 1200, i * 1200 + 1000, text, speaker_id=f'S0{i % 2}') for i, (key, text) in enumerate(lines.items())])
project.project_id, project.generation_metadata['language'] = sys.argv[3], {'code': 'en'}
translate(project, None, local_translation.translation_provider(GLOBAL_PROVIDER_REGISTRY.settings()), target='zh-Hans',
          max_items=3, workers=1, job=TranslationJob(project.project_id), cache={}, entrypoint='studio')
'''


def test_the_program_is_killed_in_the_middle_of_a_run(tmp_path, monkeypatch, service):
    """Two answers are in, the third is out when the process dies. The next start asks for the rest only."""
    walk.needs_writer()
    from twobyteasr.projects.studio_project import load_project
    path = walk.film(tmp_path)
    service.plan = ['ok', 'ok', 'hold:60']
    child = subprocess.Popen([sys.executable, '-X', 'utf8', '-c', CHILD, str(ROOT), json.dumps(LINES), load_project(path).project_id],
                             env={**os.environ, 'PYTHONPATH': str(ROOT)},
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        assert service.wait(3, 60), child.stdout.read1().decode('utf-8', 'replace')
    finally:
        child.kill()
        child.wait(20)
    from twobyteasr.subtitle_rules import translation_jobs
    job = translation_jobs.read(files()[0])
    assert {key: row['state'] for key, row in job['captions'].items()} == {
        **dict.fromkeys(list(LINES)[:6], 'good'), 'c6': 'sent', 'c7': 'sent'}
    before = len(service.requests)
    with walk.opened(path, monkeypatch) as page:
        dialog = walk.window(page, 'pending')
        assert '6 条上次已翻好' in waiting(dialog)
        dialog.start_button.click()
        walk.settle(dialog)
        assert shown(page) == ALL
        assert [row['ids'] for row in service.requests[before:]] == [['c6', 'c7']]
        walk.closed(page)
        walk.everywhere(page, 'after the crash', tmp_path)
    assert files() == []


def left_behind(tmp_path, service, *, max_items=8, **options):
    """A run whose answers reached no project."""
    from twobyteasr.subtitle_rules.translation_jobs import TranslationJob
    project = loaded(tmp_path)
    job = TranslationJob(project.project_id)
    result = translate(project, job=job, max_items=max_items, **options)
    job.finish()
    return project, job, result


def resumed(project, **options):
    from twobyteasr.subtitle_rules.translation_jobs import TranslationJob
    job = TranslationJob(project.project_id)
    result = translate(project, job=job, max_items=8, **options)
    job.finish()
    return result


def test_only_the_same_words_get_an_earlier_answer(tmp_path, service):
    project, _job, _result = left_behind(tmp_path, service)
    project.cues[2].text = 'Watch the other side'
    del project.cues[5]
    service.requests.clear()
    result = resumed(project)
    assert asked(service) == {'c1', 'c2', 'c3'}         # c1 and c3 were translated beside the words that changed
    kept = {key: item.text for key, item in result.translations.items() if key != 'c2'}
    assert kept == {key: text for key, text in ALL.items() if key not in ('c2', 'c5')}


@pytest.mark.parametrize('change', ['target', 'style', 'context', 'model'])
def test_other_wishes_are_asked_for_again(tmp_path, monkeypatch, service, change):
    from twobyteasr.caption_design.studio_ai import GLOBAL_PROVIDER_REGISTRY
    from twobyteasr.local_models import local_translation
    from twobyteasr.subtitle_rules import subtitle_translation
    from twobyteasr.subtitle_rules.translation_jobs import TranslationJob
    project, _job, _result = left_behind(tmp_path, service)
    service.requests.clear()
    provider = local_translation.translation_provider(GLOBAL_PROVIDER_REGISTRY.settings())
    if change == 'model':
        provider.model = 'another-model'
    subtitle_translation.translate(project, None, provider, target='zh-Hant' if change == 'target' else 'zh-Hans', job=TranslationJob(project.project_id),
                                   style_prompt='像朋友聊天' if change == 'style' else '', game_context='Another game' if change == 'context' else '')
    assert asked(service) == set(LINES)


def test_of_two_runs_in_one_moment_the_later_one_counts(tmp_path):
    from twobyteasr.subtitle_rules.translation_jobs import TranslationJob
    for turn in range(12):
        job = TranslationJob('p', where=tmp_path)
        job.had({'c0': dict(text=f'answer {turn}', sha='s', key='k')})
        job.finish()
    last = TranslationJob('p', where=tmp_path)
    last.join_earlier({'c0': ('s', 'k')}, lambda: False)
    assert last.kept({'c0': ('s', 'k')})[0]['c0']['text'] == 'answer 11'


def test_a_changed_line_asks_again_for_its_own_sentence_only(tmp_path, service):
    project, _job, _result = left_behind(tmp_path, service)
    project.cues[3].text = 'She never said anything like that at all'
    service.table = {**SAID, project.cues[3].text: '她从来没说过那种话'}
    service.requests.clear()
    result = resumed(project)
    assert asked(service) == {'c2', 'c3', 'c4'}
    assert {key: item.text for key, item in result.translations.items()} == {**ALL, 'c3': '她从来没说过那种话'}


def test_an_answer_that_was_never_checked_is_checked_as_a_whole(tmp_path, service):
    """The power went between the arrival and the check: a sound answer is used, one that stands a line off is not."""
    from twobyteasr.subtitle_rules import translation_jobs
    for plan, paid in (('ok', 0), ('shift_heads', 8)):
        folder = tmp_path/plan
        folder.mkdir()
        service.plan = [plan]
        project, job, _result = left_behind(folder, service)
        lines = job.path.read_bytes().split(b'\n')
        cut = next(i for i, line in enumerate(lines) if b'"t":"back"' in line)
        job.path.write_bytes(b'\n'.join(lines[:cut + 1]) + b'\n{"t":"checked","n":1,"go')
        read = translation_jobs.read(job.path)
        assert read['damaged'] == 1 and set(read['answers']) == set() and set(row['state'] for row in read['captions'].values()) == {'back'}
        service.requests.clear()
        result = resumed(project)
        assert {key: item.text for key, item in result.translations.items()} == ALL
        assert len(asked(service)) == paid, plan


def test_the_file_says_what_became_of_each_caption_and_holds_no_secret(tmp_path, monkeypatch, service):
    from twobyteasr.subtitle_rules import translation_jobs
    service.table = {**SAID, LINES['c2']: 'Watch the left side'}
    service.plan = ['status:503', 'ok']
    _project, job, result = left_behind(tmp_path, service, max_items=4)
    job.written(['c0', 'c1'], 12)
    job.left({'c3': 'source_changed'})
    job.finish()
    states = {key: row['state'] for key, row in translation_jobs.read(job.path)['captions'].items()}
    assert states == {'c0': 'written', 'c1': 'written', 'c2': 'refused', 'c3': 'left', **dict.fromkeys(('c4', 'c5', 'c6', 'c7'), 'good')}
    raw = job.path.read_text('utf-8')
    for secret in (*service.environment().values(), service.url, 'api_key', 'Authorization', 'Bearer', *(words for key, words in LINES.items() if key != 'c2')):
        assert secret and str(secret) not in raw, secret
    kinds = [json.loads(line)['t'] for line in raw.splitlines()]
    assert kinds[0] == 'job' and 'failed' in kinds and result.failed.keys() == {'c2'}


def test_a_disk_that_cannot_be_written_is_told_and_stops_nothing(tmp_path, service):
    from twobyteasr.subtitle_rules.translation_jobs import TranslationJob
    blocked = tmp_path/'a file'
    blocked.write_text('not a folder')
    project = loaded(tmp_path)
    job = TranslationJob(project.project_id, where=blocked/'jobs')
    result = translate(project, job=job)
    assert {key: item.text for key, item in result.translations.items()} == ALL and job.error


def test_a_locked_track_keeps_its_answers_for_later(tmp_path, monkeypatch, service):
    walk.needs_writer()
    from twobyteasr.studio.unified_caption_lock import toggle
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        service.gate.clear()
        dialog = walk.window(page, 'all')
        dialog.start_button.click()
        assert service.wait(1)
        toggle(page.timeline, {'S01'}, locked=False)
        service.gate.set()
        walk.settle(dialog)
        half = {key: text if int(key[1]) % 2 == 0 else '' for key, text in ALL.items()}
        assert shown(page) == half
        walk.save(page, 'half')
        assert files()                      # four answers are still nowhere else
        toggle(page.timeline, {'S01'}, locked=True)
        dialog.start_button.click()
        walk.settle(dialog)
        assert shown(page) == ALL and service.paid == 8, service.asked
        walk.closed(page)
        walk.save(page, 'all')
    assert files() == []


def test_a_crash_after_writing_and_before_saving(tmp_path, monkeypatch, service):
    walk.needs_writer()
    path = walk.film(tmp_path)
    before = path.read_bytes()
    with walk.opened(path, monkeypatch) as page:
        walk.translated(page)
        assert shown(page) == ALL
        walk.closed(page)
    forget_this_run()
    from twobyteasr.subtitle_rules.recognition_translation import cache_path
    cache_path().unlink(missing_ok=True)
    again = path.with_name('again.2byteproj')           # no recovery point beside it
    again.write_bytes(before)
    with walk.opened(again, monkeypatch) as page:
        assert not any(shown(page).values())
        walk.translated(page, 'pending')
        assert shown(page) == ALL and service.paid == 8, service.asked
        walk.save(page, 'at last')
    assert files() == []


def test_undone_words_do_not_come_back_by_themselves(tmp_path, monkeypatch, service):
    """In one sitting an undone single translation is a choice: asking again asks the service."""
    walk.needs_writer()
    from twobyteasr.studio.translation_actions import retranslate_cue
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        assert retranslate_cue(page, 'c4', sync=True)
        page.undo_stack.undo()
        assert not any(shown(page).values())
        assert retranslate_cue(page, 'c4', sync=True)
        assert service.paid == 2


def test_the_sample_file_reads_as_the_contract_says():
    """For a second implementation: the same file, the same states (docs/architecture/translation-writes.md)."""
    from twobyteasr.subtitle_rules import translation_jobs as jobs
    folder = Path(__file__).with_name('data')/'translation_jobs'
    said, job = json.loads((folder/'expected.json').read_text(encoding='utf-8')), jobs.read(folder/'sample.jsonl')
    assert {key: row['state'] for key, row in job['captions'].items()} == said['captions']
    assert {key: row['text'] for key, row in job['answers'].items()} == said['answers']
    back = {str(n): row['ids'] for n, row in job['unchecked'].items() if row['payload'] is not None}
    assert back == said['came back, never checked']
    assert {str(n): row['ids'] for n, row in job['unchecked'].items() if row['payload'] is None} == said['still under way when the file ends']
    offers = {cue_id: [facts['sha'], facts['key']] for cue_id, facts in job['answers'].items()}
    offers.update({cue_id: [facts['sha'], facts['key']] for item in job['unchecked'].values() if item['payload'] for cue_id, facts in item['of'].items()})
    assert offers == said['offered to another opening of the project while words and rules are the same']
    for by, given in said['not offered to the opening that was given them'].items():
        assert sorted(key for key, who in job['given'].items() if who == by and key in offers) == given
    assert sorted(job['cached']) == said['in the saved translation cache']
    assert sorted(set(job['cache']) - job['cached']) == said['kept until the translation cache is saved']
    assert job['damaged'] == said['damaged lines']
