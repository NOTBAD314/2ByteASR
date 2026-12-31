"""Export options must not materialize editable copies of a whole caption revision."""
from types import SimpleNamespace
import pytest

from twobyteasr.exports.studio_subtitle_export import has_translations
from twobyteasr.projects import document_read
from twobyteasr.projects.studio_revisions import freeze_json
from twobyteasr.subtitle_rules import karaoke_timing, subtitle_translation


@pytest.mark.parametrize('text,legacy,expected', [
    ('','',False), ('  ','',False), ('','fresh',True), ('manual','',True), ('kept','  ',True)])
def test_translation_presence_keeps_current_ids_only(monkeypatch, text, legacy, expected):
    cue = SimpleNamespace(id='a',text='source')
    records = {'a':{'text':text},'removed':{'text':'stale'}}
    project = SimpleNamespace(cues=[cue],generation_metadata={
        'translation_records':{'records':records},'translations':{'a':legacy,'removed':'old'}})
    view = subtitle_translation.translation_view(project, include_status=False)
    assert any(r['text'].strip() for r in view.values()) is expected
    monkeypatch.setattr(document_read, 'read_cues', lambda *_: pytest.fail('editable caption scan'))
    assert has_translations(project) is expected


def test_karaoke_checks_only_the_named_field(monkeypatch):
    from twobyteasr.projects import studio_revisions
    timing = {'version':1,'text':'a','duration_ms':500,'spans':[[0,1]],'marks':[0,500]}
    row = SimpleNamespace(text='a', start_ms=100,end_ms=600,transform={'karaoke': timing})
    expected = karaoke_timing.status(row)
    assert expected == 'ok'
    row.transform = freeze_json({'karaoke':timing,'unrelated':{'proof':'untouched'}})
    original = studio_revisions.thaw_json
    def checked(value):
        assert value is not row.transform
        return original(value)
    monkeypatch.setattr(studio_revisions,'thaw_json',checked)
    assert karaoke_timing.status(row) == expected
    row.text = 'b'
    assert karaoke_timing.status(row) == 'text_changed'
