"""Separate removable-word scenarios from REVIEW-21. Production pronoun cases stay intact."""
import copy
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from twobyteasr.glossary.glossary_proofread import GlossaryProofreadPage, _StandalonePage, _issue
from twobyteasr.glossary.terminology import snapshot_from_pairs
from twobyteasr.projects.studio_project import SubtitleProject, StudioCue, StudioMedia

APP = QApplication.instance() or QApplication([])


@pytest.fixture
def review(tmp_path,monkeypatch,request):
    # Exercise enabled cleanup on removable repetitions. Keep the original protected
    # pronouns in the default fixture and explicitly check both refusal paths below.
    cleanup = getattr(request, 'param', '') == 'cleanup'
    first, second = ('快', '先') if cleanup else ('它', '那')
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(tmp_path/'qt'))
    p = SubtitleProject(StudioMedia('',duration_ms=20000),cues=[
        StudioCue('you',0,2000,'啊 这 有点 有点'),
        StudioCue('it',3000,5000,f'{first} {first}有什么很厉害的草系技能吗'),
        StudioCue('then',6000,8000,f'{second} {second}就很赚'),
        StudioCue('mixed',9000,11000,'那 那古龙很赚'),
    ])
    p.validate()
    w = GlossaryProofreadPage(SimpleNamespace(studio_page=None))
    w._project = p
    w._project_path = str(tmp_path/'work.2byteproj')
    w._standalone = _StandalonePage(p)
    w._bind_stack(w._standalone.session.undo_stack)
    w._build_rows(p,start_checks=False)
    monkeypatch.setattr(w,'_schedule_local_checks',lambda *_a,**_k:None)
    w.stutter_toggle.setChecked(True)
    for identity,span,original in [('you',(4,6),'有点'),('it',(0,1),first),('then',(0,1),second),('mixed',(0,1),'那')]:
        w._by_id[identity]['issues'] = [_issue('merge',span,original,'',checked=False)]
    w._by_id['mixed']['issues'].append(_issue('term',(3,5),'古龙','骨龙',checked=False))
    w._snapshot = snapshot_from_pairs([('古龙','骨龙')])
    w._apply_filter()
    yield w,p
    w._save_timer.stop();w._rematch_timer.stop()
    if hasattr(w,'_local_timer'):w._local_timer.stop()
    w.shutdown();w.close();w.deleteLater();APP.processEvents()


@pytest.mark.parametrize('review', ['cleanup'], indirect=True)
def test_disable_removes_pending_repeats_but_keeps_round_rows_until_explicit_dismissal(review):
    w,p = review
    before = copy.deepcopy((p.cues,p.studio_state))
    w.filter_buttons['suggested'].setChecked(True);w._apply_filter();w._batch_select_all()
    assert w._batch_selected == {'you','it','then','mixed'}
    w.stutter_toggle.setChecked(False)
    assert w._batch_selected == {'you','it','then','mixed'}
    assert [w._rows[i]['cue_id'] for i in w.list.visible] == ['you','it','then','mixed']
    assert len(w._groups(w._by_id['mixed'])) == 1
    assert w._unresolved(w._by_id['mixed'])[0]['kind'] == 'term'
    assert '1' in w.batch_count.text() and w.proposal_counts()['proposals'] == 1
    assert w.list._visible_issues(w._by_id['you']) == []
    assert (p.cues,p.studio_state) == before
    w._batch_adopt()
    assert [c.text for c in p.cues] == [c.text for c in before[0]][:3]+['那 那骨龙很赚']
    w._undo()
    w._set_all(True)
    assert p.cues[0].text == before[0][0].text and p.cues[3].text == '那 那骨龙很赚'
    w.filter_buttons['all'].setChecked(True);w._apply_filter()
    assert len(w.list.visible) == 4


@pytest.mark.parametrize('review', ['cleanup'], indirect=True)
def test_applied_cleanup_stays_in_text_after_disable(review):
    w,p = review
    issue = w._by_id['then']['issues'][0]
    issue['kind']='stutter';issue['default']=True
    w._toggle_issue('then',0)
    text = p.cues[2].text
    assert text.strip() == '先就很赚'
    w.stutter_toggle.setChecked(False)
    assert p.cues[2].text == text
