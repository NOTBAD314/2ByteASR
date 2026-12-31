"""The rows a running recognition sends: the same result as rewriting every caption, at the cost of its own rows."""
import copy
import os
import random
from dataclasses import asdict

import pytest

from twobyteasr.projects import unified_document as ud
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import history_drawer_ui as history, recognition_preview as preview
from twobyteasr.studio.field_projection import project_records
from twobyteasr.timeline.managed_caption_fields import managed_root

pytestmark = pytest.mark.skipif(not os.environ.get('TWOBYTE_DOCUMENT_EXE') or os.environ.get('TWOBYTE_UNIFIED_STUDIO') != '1',
                                reason='needs the Rust worker and the unified Studio')


class Page:
    timeline = None


@pytest.fixture
def document():
    held = []
    def make(count):
        project = SubtitleProject(media=StudioMedia(path='', display_name='x', duration_ms=10**8), cues=[
            StudioCue(id=f'c{i}', start_ms=i*1000, end_ms=i*1000+900, text=f'line {i}', speaker_id=f'S0{i % 2}') for i in range(count)])
        project.render_settings['_cue_domain'] = 'timeline'
        project.validate()
        own_loaded_project(project)
        bind_studio_reader(project)
        ud.bind(project)
        held.append(project)
        return project
    yield make
    for project in held:
        ud.release(project)


def rows_of(project):
    return [row.to_dict() for row in managed_root(project).tree]


def new_row(key, start):
    cue = StudioCue(id=key, start_ms=start, end_ms=start+500, text='new')
    cue.validate()
    return asdict(cue)


def batch(project, rng, number):
    """One batch over a project in both forms: ``(records by place, records of a full comparison)``."""
    fast, slow = preview._Rows(project), preview._Rows(project)
    assert fast.tree is not None
    slow.tree, slow.before = None, {row['id']: row for row in rows_of(project)}
    ids = list(slow.before)
    gone = rng.sample(ids, rng.randrange(0, 4)) if rng.random() < .5 else []
    changed = rng.sample(ids, rng.randrange(0, 4))
    for key in gone:
        fast.remove(key), slow.remove(key)
    for k in range(rng.randrange(1, 4)):
        start = rng.randrange(0, 40_000)
        new = new_row(f'n{number}-{k}', start)
        fast.written[new['id']], slow.written[new['id']] = copy.deepcopy(new), copy.deepcopy(new)
    for key in changed:
        fields = {'text': f'changed {number}'}
        if rng.random() < .6:
            fields['start_ms'] = rng.randrange(0, 40_000)
            fields['end_ms'] = fields['start_ms'] + rng.choice((1, 900))
        for form in (fast, slow):
            if (row := form.get(key)) is not None:
                row.update(fields)
    assert len(fast) == len(slow)
    return fast.records(), slow.records()


def test_a_batch_by_its_own_places_is_the_batch_of_a_full_comparison(document):
    project, rng, page = document(40), random.Random(7), Page()
    page.project = project
    for number in range(60):
        before = rows_of(project)
        short, full = batch(project, rng, number)
        outcome = []
        for records in (short, full):
            data = {'cues': copy.deepcopy(before)}
            for record in records:
                history._replay(data, record, False)
            outcome.append(copy.deepcopy(data['cues']))
            for record in reversed(records):
                history._replay(data, record, True)
            assert data['cues'] == before
        assert outcome[0] == outcome[1]
        session, target = ud.attached(project), f'{number:032x}'
        session.commit(session.head, target, short)
        project_records(page, [dict(delta=short, reverse=False)])
        assert rows_of(project) == outcome[0]
        # The writer holds the same rows, in the same order.
        assert session._send('studio_projection')['cues'] == outcome[0]


@pytest.mark.parametrize('count', [200, 4000])
def test_a_batch_reads_the_rows_it_names(document, monkeypatch, count):
    project = document(count)
    from twobyteasr.projects.studio_revisions import RenderCueDTO
    reads = []
    real = RenderCueDTO.to_dict
    monkeypatch.setattr(RenderCueDTO, 'to_dict', lambda row: (reads.append(1), real(row))[1])
    rows = preview._Rows(project)
    rows.get('c5')['text'] = 'new words'
    rows.remove('c9')
    rows.written['later'] = new_row('later', 10**7)
    records = rows.records()
    page = Page()
    page.project = project
    session = ud.attached(project)
    session.commit(session.head, 'a'*32, records)
    project_records(page, [dict(delta=records, reverse=False)])
    assert len(reads) < 12 and len(rows_of(project)) == count
