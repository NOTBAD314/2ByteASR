import copy
import json
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtGui import QUndoStack

from twobyteasr.glossary import multilingual_terms as m
from twobyteasr.glossary.translation_terms import normalize, relevant, KEY
from twobyteasr.glossary.translation_terms_import import parse_libraries, settle_direction_libraries
from twobyteasr.glossary.term_window import TermWindow
from twobyteasr.glossary.translation_terms_ui import project_widget
from twobyteasr.projects.studio_project import save_project, load_project
from tests.test_multilingual_terms import store    # noqa: F401 - fixture: an isolated personal glossary
from tests.test_subtitle_edit_integrity import project

APP = QApplication.instance() or QApplication([])


def policy(**extra):
    return normalize(dict(enabled=True, selected_ids=['a'], libraries=[
        dict(id='a', name='鸣潮（日译中）', source_language='ja', target_language='zh-Hans', terms=[
            dict(source='アリス', target='爱丽丝', aliases=['ありす'], context='人物', target_aliases=['艾丽丝'])]),
        dict(id='b', name='废案', source_language='ja', target_language='zh-Hans', terms=[
            dict(source='石', target='石头', aliases=[], context='')])], **extra))


def names(library):
    return {row['names']['ja']['name']: row['names']['zh-Hans']['name'] for row in library if 'ja' in row['names']}


def page_for(p):
    stack = QUndoStack()
    return SimpleNamespace(project=p, session=SimpleNamespace(project=p, undo_stack=stack), _changed=lambda: None), stack


def press(widget, accept, act=lambda dialog: None):
    """Open the real window from the real button, do ``act``, then press 就用这些 or ×."""
    seen = []
    def run():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, TermWindow)
        seen.append(dialog); act(dialog)
        (dialog.use_button if accept else dialog.close_button).click()
    QTimer.singleShot(20, run); widget.edit()
    return seen[0]


def test_the_old_library_section_is_gone_and_the_strip_shows_only_when_needed(store):
    clean = TermWindow(dict(enabled=True, concept_library_ids=['test']))
    carrying = TermWindow(policy())
    try:
        assert clean.older is None
        assert '鸣潮（日译中）' in carrying.older.text.text() and '2' in carrying.older.text.text()
        assert '仍在使用' in carrying.older.text.text()
        unused = TermWindow(dict(policy(), selected_ids=[]))
        assert '没有使用' in unused.older.text.text()
        # Turning a shared library on must not bring back words that were off.
        unused.rows['test'].translate.setChecked(True)
        assert unused.value()['enabled'] and unused.value()['selected_ids'] == []; unused.close()
        # Nothing chosen: the words and their effect stay exactly as they were.
        assert carrying.value() == policy()
    finally:
        clean.close(); carrying.close()


def test_moving_keeps_every_word_working_and_can_be_undone(store, tmp_path):
    p = project(); p.generation_metadata[KEY] = policy()
    page, stack = page_for(p); parent = QWidget(); widget = project_widget(page, parent)
    press(widget, True, lambda dialog: dialog.older.move_button.click())
    saved = p.generation_metadata[KEY]
    assert saved['libraries'] == [] and saved['selected_ids'] == []
    assert len(saved['concept_library_ids']) == 1       # 废案 was not in use, so it is not switched on
    catalog = {row['name']: row['id'] for row in store.glossary_catalog()}
    assert names(m.read_concepts(store, catalog['鸣潮（日译中）'])) == {'アリス': '爱丽丝'}
    assert names(m.read_concepts(store, catalog['废案'])) == {'石': '石头'}
    live = m.hydrate_policy(saved, store)
    hit = relevant(live, 'ja', 'zh-Hans', 'ありすが来た')
    assert hit[0]['target'] == '爱丽丝' and hit[0]['context'] == '人物' and hit[0]['target_aliases'] == ['艾丽丝']
    assert not relevant(live, 'ja', 'zh-Hans', '石')
    reopened = load_project(save_project(p, tmp_path / 'moved.2byteproj'))
    assert reopened.generation_metadata[KEY] == saved
    stack.undo(); assert p.generation_metadata[KEY] == policy()
    parent.close()


def test_dropping_leaves_the_shared_glossary_alone_and_cancel_changes_nothing(store):
    p = project(); p.generation_metadata[KEY] = policy()
    page, stack = page_for(p); parent = QWidget(); widget = project_widget(page, parent)
    before = [row['id'] for row in store.glossary_catalog()]
    press(widget, False, lambda dialog: dialog.older.move_button.click())
    assert p.generation_metadata[KEY] == policy() and not stack.count()
    press(widget, True, lambda dialog: (dialog.older.drop_button.click(),
                                                      dialog.older.undo_button.click()))
    assert p.generation_metadata[KEY] == policy()
    press(widget, True, lambda dialog: dialog.older.drop_button.click())
    assert p.generation_metadata[KEY]['libraries'] == [] and not p.generation_metadata[KEY]['concept_library_ids']
    assert [row['id'] for row in store.glossary_catalog()] == before
    parent.close()


def test_the_defaults_stop_seeding_new_projects_with_the_same_libraries(store, monkeypatch):
    from twobyteasr.storage.settings import DEFAULT_SETTINGS, load_runtime_settings
    settings = copy.deepcopy(DEFAULT_SETTINGS)
    kept = dict(policy()['libraries'][1], id='only-in-defaults')
    settings['glossary'][KEY] = dict(policy(), libraries=[*policy()['libraries'], kept])
    monkeypatch.setattr(store, 'RUNTIME_SETTINGS', settings, raising=False)
    p = project(); p.generation_metadata[KEY] = policy()
    page, _stack = page_for(p); parent = QWidget(); widget = project_widget(page, parent)
    press(widget, True, lambda dialog: dialog.older.drop_button.click())
    assert [lib['id'] for lib in settings['glossary'][KEY]['libraries']] == ['only-in-defaults']
    stored = load_runtime_settings()[0]['glossary'][KEY]
    assert [lib['id'] for lib in stored['libraries']] == ['only-in-defaults']
    parent.close()


def test_moving_twice_adds_nothing_and_never_replaces_a_name_already_there(store):
    value = settle_direction_libraries(store, policy(), 'move', ['a'])
    identity = value['concept_library_ids'][0]
    row = m.read_concepts(store, identity)[0]
    row['names']['zh-Hans']['name'] = '艾莉丝'
    m.save_concept(store, identity, row)
    again = settle_direction_libraries(store, policy(), 'move', ['a'])      # the same library from another project
    assert again['concept_library_ids'] == [identity]
    assert names(m.read_concepts(store, identity)) == {'アリス': '艾莉丝'}
    assert [lib['id'] for lib in again['libraries']] == ['b']


def test_words_that_were_off_do_not_start_to_act_and_a_chosen_priority_follows(store):
    value = policy(preferred_libraries={'アリス': 'a', '石': 'b'})
    value['libraries'][0]['terms'].append(dict(source='レン', target='莲', aliases=[], context='', enabled=False))
    moved = settle_direction_libraries(store, value, 'move', ['a'])
    live = m.hydrate_policy(moved, store)
    assert not relevant(live, 'ja', 'zh-Hans', 'レン') and relevant(live, 'ja', 'zh-Hans', 'アリス')
    assert moved['preferred_libraries'] == {'アリス': live['selected_ids'][-1], '石': 'b'}
    assert settle_direction_libraries(store, value, 'drop', ['a'])['preferred_libraries'] == {'石': 'b'}


def test_two_shared_libraries_with_that_name_are_left_alone(store):
    for _ in range(2):
        store.create_learned_content('鸣潮（日译中）', create_new=True)
    moved = settle_direction_libraries(store, policy(), 'move', ['a'])
    same = [row for row in store.glossary_catalog() if row['name'] == '鸣潮（日译中）']
    assert len(same) == 3 and [len(m.read_concepts(store, row['id'])) for row in same] == [0, 0, 1]
    assert moved['concept_library_ids'] == [same[2]['id']]


def test_a_failed_write_keeps_the_window_open_and_the_words_in_place(store, monkeypatch):
    dialog = TermWindow(policy())
    monkeypatch.setattr(store, 'create_learned_content', lambda *a, **k: (_ for _ in ()).throw(OSError('disk full')))
    dialog.older.move_button.click(); dialog.accept()
    assert dialog.result() == 0 and 'disk full' in dialog.note.text() and dialog.value() == policy()
    dialog.close()


def test_a_file_exported_by_the_old_window_still_imports(store):
    rows = m.parse_import(json.dumps(policy(), ensure_ascii=False))
    assert names(rows) == {'アリス': '爱丽丝', '石': '石头'}
    m.import_concepts(store, 'test', rows)
    stats, _ = m.import_preview(m.read_concepts(store, 'test'), m.parse_import(json.dumps(policy(), ensure_ascii=False)))
    assert stats['added'] == 0 and stats['duplicates'] == 2


def test_an_old_export_is_read_whole_or_not_at_all():
    libs = policy()['libraries']
    assert len(parse_libraries(json.dumps(dict(libraries=libs), ensure_ascii=False))) == 2
    broken = copy.deepcopy(libs); broken[1]['terms'].append(dict(source='bad'))
    for bad in (dict(libraries=broken), dict(libraries=[dict(libs[0], target_language='')]), dict(terms=[])):
        with pytest.raises(ValueError): parse_libraries(json.dumps(bad))
