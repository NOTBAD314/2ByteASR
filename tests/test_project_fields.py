"""The table of project entries is complete, and nobody writes project content past the writer unnoticed."""
from collections import Counter
from dataclasses import fields
import json

import pytest

from scripts.studio_write_inventory import KNOWN, inventory, scan, writes
from twobyteasr.projects import project_fields
from twobyteasr.projects.project_fields import GROUPS, UNKNOWN


def test_the_root_table_covers_the_entire_product_snapshot():
    from twobyteasr.projects.studio_project import SubtitleProject
    table = project_fields.table()['root']
    names = [name for group in table.values() for name in group]
    assert len(names) == len(set(names))
    assert set(names) == {f.name for f in fields(SubtitleProject)}
    assert {'render_settings', 'glossary_ids', 'original_outputs'} <= set(table['formal'])


def test_every_entry_the_program_names_is_listed():
    missing = {f'{group}.{key}': file for file, _, _, group, key, _ in scan()
               if group in GROUPS and key and project_fields.kind(group, key) == UNKNOWN}
    assert not missing, f'add them to project_fields.json: {missing}'


def test_an_entry_has_one_kind():
    for group in GROUPS:
        table = project_fields.table()[group]
        keys = [key for kind in ('formal', 'view', 'derived', 'history') for key in table[kind]]
        assert [key for key, count in Counter(keys).items() if count > 1] == []
        assert set(table.get('unrecorded', ())) <= set(table['formal'])


def test_no_new_way_to_write_project_content():
    known = json.loads(KNOWN.read_text(encoding='utf-8'))
    allowed = {place: count for rows in known['places'].values() for place, count in rows.items()}
    more = {place: count for place, count in writes().items() if count > allowed.get(place, 0)}
    assert not more, f'{known["about"]} {more}'
    assert writes() == allowed, 'remove stale permissions when retiring a writer'


def test_inventory_separates_admission_from_native_publication():
    report = inventory()
    assert report['counts']['writers'] == len(writes())
    assert all(item['owner'] for item in report['writes'])
    assert all(report['counts']['candidates'][route] for route in ('delta', 'rehearsal', 'staged'))
    rows = {r['command']: r for r in report['commands']}
    assert rows['ConvertChineseScriptCommand']['adapter'] == 'caption_proposals'
    assert rows['SetCueFieldsCommand']['routes'] == ['delta', 'rehearsal', 'staged']
    assert rows['MergeSpeakerCommand']['routes'] == ['rehearsal', 'staged']
    assert rows['NativeCursor']['routes'] == ['checkout']
    sites = report['counts']['sites']
    assert sites['studio_native'] and sites['studio_edit|apply_listen_decision'] and sites['beginMacro']
    assert 'manual_text' in report['native']['studio/native_text.py']


def test_an_entry_of_a_later_version_is_never_written_over():
    """An undo takes back what its step wrote; a value that something else put there since stays."""
    from twobyteasr.studio.history_drawer_ui import _replay
    step = [['studio_state', 'of_a_later_version'], [1], [2]]
    data = {'studio_state': {'of_a_later_version': 2}}
    _replay(data, step, True)
    assert data['studio_state'] == {'of_a_later_version': 1}
    data['studio_state']['of_a_later_version'] = 7
    _replay(data, step, False)
    assert data['studio_state'] == {'of_a_later_version': 7}
    with pytest.raises(ValueError):                 # going to a point of the history refuses, as it always did
        _replay(data, step, False, strict=True)
    look = [['studio_state', 'zoom'], [1], [2]]
    assert project_fields.kind(*look[0]) == 'view'
    seen = {'studio_state': {'zoom': 9}}
    _replay(seen, look, True, strict=True)          # what a session looks at follows its step
    assert seen['studio_state'] == {'zoom': 1}
