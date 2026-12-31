import copy
import pytest
from twobyteasr.subtitle_rules import subtitle_translation as st
from tests.test_subtitle_translation import make_project,FakeProvider


def provider():return FakeProvider(lambda body,n:{'items':[{'id':k,'translation':'你好'} for k in body['output_ids']]})

@pytest.mark.parametrize('changed',['speaker','speaker_name','neighbor','neighbor_speaker','locale'])
def test_context_change_misses_cache_but_keeps_what_was_paid_for(changed):
    p=make_project(['Hello there','Do not go'],language='en');cache={}
    first=st.translate(p,['c0'],provider(),target='zh-Hans',cache=cache)
    assert first.requests==1
    second=st.translate(p,['c0'],provider(),target='zh-Hans',cache=cache)
    assert second.requests==0
    if changed=='speaker':p.cues[0].speaker_id='another'
    elif changed=='speaker_name':p.speakers[0].name='different speaker'
    elif changed=='neighbor':p.cues[1].text='You can go now'
    elif changed=='neighbor_speaker':p.cues[1].speaker_id='another'
    else:p.generation_metadata['language']={'code':'en','locale':'en-GB'}
    st.apply_translation_result(p,first)
    if changed=='locale':        # the user says the film is in another language: ask again
        assert first.discarded=={'c0':'source_language_changed'} and not st.records_of(p)
    else:                        # 2026-12-24: the caption still says the same, its answer is written
        assert not first.discarded and st.records_of(p)['c0']['text']=='你好'
        assert st.statuses(p)['c0']==(st.NEEDS_UPDATE if changed=='neighbor' else st.DONE)
    third=st.translate(p,['c0'],provider(),target='zh-Hans',cache=cache)
    assert third.requests==1


def test_request_names_output_ids_and_readonly_context_are_explicit():
    p=make_project(['Hello there','Do not go'],language='en');bodies=[]
    def reply(body,n):
        bodies.append(body)
        return {'items':[{'id':'c1','translation':'别走'},{'id':'c0','translation':'你好'}]}
    result=st.translate(p,['c0','c1'],FakeProvider(reply),target='zh-Hans')
    assert {k:v.text for k,v in result.translations.items()}=={'c0':'你好','c1':'别走'}
    assert all(row.get('speaker_id') for row in bodies[0]['lines'])


def test_neighbor_edit_marks_only_dependent_translations_and_keeps_manual_protection():
    p=make_project(['Hello there']*10,language='en')
    result=st.translate(p,None,provider(),target='zh-Hans');st.apply_translation_result(p,result)
    st.set_manual(p,'c0','人工译文')
    assert st.statuses(p)['c0']==st.MANUAL and st.statuses(p)['c9']==st.DONE
    p.cues[1].text='Do not go'
    states=st.statuses(p)
    assert states['c0']==st.NEEDS_UPDATE and states['c1']==st.NEEDS_UPDATE and states['c9']==st.DONE
    fresh=st.translate(p,['c0'],provider(),target='zh-Hans');st.apply_translation_result(p,fresh)
    assert st.records_of(p)['c0']['text']=='人工译文'


def test_old_record_context_baseline_is_explicit_and_persists_without_changing_text():
    p=make_project(['Hello there','Do not go'],language='en')
    st.set_manual(p,'c0','你好')
    record=st.records_of(p)['c0'];record.pop('source_context_identity',None)
    st.prepare_context_dependencies(p)
    assert st.records_of(p)['c0']['text']=='你好'
    assert st.records_of(p)['c0']['source_context_basis']=='first_observed_project_revision'
    # 2026-12-23 (#28): who says the next line, or when, is no reason to translate this one again. What it says is.
    p.cues[1].speaker_id='new-speaker';p.cues[1].start_ms+=40
    assert st.statuses(p)['c0']==st.MANUAL
    p.cues[1].text='You can come in now'
    assert st.statuses(p)['c0']==st.NEEDS_UPDATE


def test_an_edit_that_touches_no_words_throws_nothing_away():
    """2026-12-24: naming a speaker, a colour or a cut told every caption 「you changed」, and a whole paid run was dropped."""
    from PySide6.QtGui import QUndoStack
    from twobyteasr.projects.studio_runtime_state import DirtyDomain, state_for
    from twobyteasr.timeline.studio_commands import BatchTimingCommand
    p=make_project(['Hello there']*12,language='en')
    result=st.translate(p,None,provider(),target='zh-Hans')
    assert len(result.translations)==12
    stack=QUndoStack()
    stack.push(BatchTimingCommand(p,{c.id:(c.start_ms+500,c.end_ms+500) for c in p.cues[4:]}))
    p.speakers[0].name='主播'
    with state_for(p).transaction(p,action_id='legacy_project_changed',affected_cue_ids=[c.id for c in p.cues],
                                  dirty=DirtyDomain.CUE_MODEL|DirtyDomain.CUE_CONTENT|DirtyDomain.CUE_STYLE):
        pass                      # what the workbench reports after about 130 different edits
    p.cues[7].text='Something else entirely'
    st.apply_translation_result(p,result)
    assert result.discarded=={'c7':'source_changed'}
    assert set(st.records_of(p))=={c.id for c in p.cues}-{'c7'}
    states=st.statuses(p)
    assert states['c7']==st.UNTRANSLATED and states['c0']==states['c11']==st.DONE
    assert states['c6']==st.NEEDS_UPDATE          # the line beside it was one sentence with it


def test_a_caption_moved_to_a_track_in_another_language_is_not_written():
    p=make_project(['Hello there','Do not go'],language='en')
    result=st.translate(p,None,provider(),target='zh-Hans')
    p.generation_metadata['subtitle_imports']={'tracks':{'other':{'language':'ja'}}}
    p.cues[0].speaker_id='other'
    st.apply_translation_result(p,result)
    assert result.discarded=={'c0':'source_language_changed'} and set(st.records_of(p))=={'c1'}


def test_a_note_about_one_line_needs_only_the_lines_around_it():
    """The note a manual translation keeps is the one the whole film gives, without reading the whole film."""
    import random
    from twobyteasr.timeline.caption_interval_tree import CaptionTree
    rng = random.Random(4)
    for case in range(12):
        p = make_project([rng.choice(('Hello there', 'Do not go.', '', '  ', 'and then')) for _ in range(60)], language='en')
        rng.shuffle(p.cues)
        for cue in p.cues:
            cue.speaker_id = rng.choice(('S0', 'S1', 'S2'))
            cue.start_ms = rng.randrange(0, 60_000, 500)
            cue.end_ms = cue.start_ms + rng.choice((400, 3000))
        if case % 2:
            p.generation_metadata['subtitle_imports'] = dict(tracks=dict(S1=dict(role='translation'), S2=dict(language='ja')))
        tree = CaptionTree.capture(p.cues)
        whole = st.translation_context_source(p)
        assert st.named_language(p) == 'en'
        for cue in p.cues:
            source = st.translation_context_source(p, (tree, cue.id))
            assert len(source.cues) <= 7 and (source.cue(cue.id) is None) == (whole.cue(cue.id) is None)
            assert st._context_note(source, cue.id, 'x') == st._context_note(whole, cue.id, 'x')
