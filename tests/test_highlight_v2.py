"""Regression on full source-time SubtitleProject inputs, no model or remote required."""
import json
import os
from pathlib import Path
import wave

import numpy as np
import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio import studio_highlight_analyzer as analyzer


def sample(path, lines):
    p=SubtitleProject(media=StudioMedia(path=str(path),duration_ms=12000),cues=[
        StudioCue(str(i),i*3000, i*3000+2800, text) for i,text in enumerate(lines)])
    p.validate()
    return p


NEUTRAL=['這張椅子坐著很舒服。','窗外停著一輛車。','我先把背包拿過來。']
QUIET=['这扇门保证免费通行。','这扇门每人收费八十元。','钱包还在楼上。']
ROLE=['今天我负责保护队友。','现在队友在保护我。','下次换人带队吧。']
DENIAL=['宝箱里肯定有钥匙。','宝箱里根本没有钥匙。','咱们白跑了半天。']


def write_wav(path, pcm):
    with wave.open(str(path),'wb') as f:
        f.setparams((1,2,16000,0,'NONE','not compressed'))
        f.writeframes(np.rint(np.clip(pcm,-1,1)*32767).astype('<i2').tobytes())


def pulse():
    rng=np.random.default_rng(7218)
    x=np.zeros(12*16000)
    for i in range(7):
        start=round((3.42+.21*i+rng.uniform(-.017,.017))*16000)
        t=np.arange(2600)/16000
        phase=2*np.pi*np.cumsum((305-i*12)-620*t+6*np.sin(t*100))/16000
        voiced=sum((.5 if j in (3,4,6) else .15)*np.sin(j*phase) for j in range(1,10))
        x[start:start+len(t)] += np.sin(t/.1625*np.pi)**2*(voiced+rng.normal(0,.12,len(t)))
    return x*.065/max(abs(x))


def analyse(p, xml=None):
    # Empty location tests the optional model fallback without touching user data.
    return analyzer.analyze_highlights(p,mode='local',runtime_settings={},danmaku_path=str(xml or ''))


@pytest.mark.parametrize('case,lines,expected',[
    ('quiet',QUIET,1),('roles',ROLE,1),('denial',DENIAL,1),('pulse',NEUTRAL,1),
    ('spam',NEUTRAL,0),('flat',NEUTRAL,0),('single',NEUTRAL,0),
    ('unrelated',['公园里免费通行。','电影院每人收费八十元。','我们一会去吃饭。'],0),
    ('repeated',['这里免费通行。','这里免费通行。','这里免费通行。'],0)])
def test_v2(tmp_path,monkeypatch,case,lines,expected):
    monkeypatch.setenv('2BYTEASR_SENSEVOICE_DIR',str(tmp_path/'uninstalled'))
    path=tmp_path/'anonymous.wav'
    pcm=pulse() if case=='pulse' else np.zeros(192000)
    if case=='single':
        pcm[56000:56050]=.93
    if case=='flat':
        pcm[:]=.22*np.sin(2*np.pi*175*np.arange(len(pcm))/16000)
    write_wav(path,pcm)
    p=sample(path,lines)
    xml=None
    if case=='spam':
        xml=tmp_path/'fake.xml'
        xml.write_text('<i>'+''.join(f'<d p="{9+i*.005},1">刷屏刷屏！！</d>' for i in range(400))+'</i>','utf8')
    res=analyse(p,xml)
    cuts=[c for c in res['candidates'] if c.clip_range]
    print(json.dumps([case,[c.clip_range for c in cuts],[c.clip_reason for c in cuts],res['signal_summary']],ensure_ascii=False))
    assert len(cuts)==expected
    if cuts:
        assert cuts[0].clip_range==(0,8800)
        assert cuts[0].key_moment_ms==3000
        assert not cuts[0].user_confirmed and len(cuts[0].boundary_refs)==2
        assert ('疑似' if case=='pulse' else '反差') in cuts[0].clip_reason
    assert res['llm_status']=='local_only'
    assert '未安装' in res['signal_summary']
    if xml:
        assert res['signals']['spam']==396
    assert [c.text for c in p.cues]==lines

def test_plain_repeated_tone_clap_and_low_level():
    from twobyteasr.studio.highlight_acoustics import pulse_pattern
    sr=16000
    t=np.arange(sr*3)/sr
    tone=np.sin(2*np.pi*250*t)*np.maximum(0,np.sin(2*np.pi*5*t))**2
    assert not pulse_pattern(tone)
    assert not pulse_pattern(np.full(32000,np.nan))
    assert not pulse_pattern(np.zeros(32000))
    assert not pulse_pattern(pulse()*.001)
    assert '连笑' in pulse_pattern(pulse()*.4)
    rng=np.random.default_rng(847)
    clap=np.zeros(4*sr)
    for k in rng.integers(7000,55000,110):
        clap[k:k+1200] += rng.normal(size=1200)*np.exp(-np.arange(1200)/190)
    assert '掌声' in pulse_pattern(clap/max(abs(clap))*.075)


def test_worker_labels_and_no_transcript_capture():
    from twobyteasr.studio.highlight_acoustics import tags
    assert tags('<|zh|><|HAPPY|><|Laughter|><|withitn|>text')==('开心','笑声')
    assert tags('<|ko|><|Applause|><|ANGRY|>')==('生气','掌声')
    assert tags('<|ja|><|EMO_UNKNOWN|><|Speech|>text <|Applause|>')==('未知','语音')
    assert tags('普通话 <|HAPPY|>')==('未知','未知')


@pytest.mark.parametrize('failure',[TimeoutError,ValueError,RuntimeError])
def test_unavailable_model_stays_local(failure,monkeypatch,tmp_path):
    from twobyteasr.studio import highlight_acoustics as sound
    monkeypatch.setenv('2BYTEASR_SENSEVOICE_DIR',str(tmp_path))
    for name in ['configuration.json','model.pt']:
        (tmp_path/name).touch()
    def unavailable(*a,**kw):
        raise failure('untrusted diagnostic')
    monkeypatch.setattr(sound,'_sensevoice',unavailable)
    monkeypatch.setattr(analyzer,'rank_candidates_with_llm',lambda *a,**kw:pytest.fail('online fallback forbidden'))
    path=tmp_path/'x.wav'
    write_wav(path,pulse())
    res=analyse(sample(path,ROLE))
    assert res['llm_status']=='local_only'
    assert '保留本地特征' in res['signal_summary'] and 'untrusted' not in res['signal_summary']
    assert res['candidates'][0].clip_range==(0,8800)


def test_bounded_selection_and_time_domain():
    from twobyteasr.studio.highlight_semantics import sample_indices,dialogue_pairs,contrast
    rows=[StudioCue(str(i),1000*i,1000*i+900,'一般对话材料') for i in range(30000)]
    rows[123].text,rows[124].text=QUIET[:2]
    matches=dialogue_pairs(rows)
    ids=sample_indices(rows,matches)
    assert len(ids)==12 and {0,124,29999}<=set(ids)
    rows[124].start_ms+=2200
    assert 124 not in dialogue_pairs(rows)
    assert not contrast('这里并非免费通行','这里收费八十元')
    assert not contrast('我保护队友','队友保护队友')
    assert not contrast('现在点击免费选项','现在点击收费选项')
    assert not contrast('我'+'正在'*125+'打开了门','队友保护我')


def test_local_missing_source_no_upload(tmp_path,monkeypatch):
    monkeypatch.setattr(analyzer,'provider_for_stage',lambda *args,**kw:pytest.fail('remote call'))
    result=analyse(sample(tmp_path/'missing.wav',DENIAL))
    assert result['candidates'][0].clip_range==(0,8800)
    assert '不可读' in result['signal_summary']
    with pytest.raises(RuntimeError,match='取消'):
        analyzer.analyze_highlights(sample(tmp_path/'x.wav',ROLE),mode='local',cancel_check=lambda:True)

def test_short_reaction_stays_in_context(monkeypatch,tmp_path):
    from twobyteasr.studio import highlight_acoustics as sound
    p=sample(tmp_path/'synthetic.wav',NEUTRAL[:2]+['哈哈哈','还有人吗'])
    monkeypatch.setattr(sound,'review',lambda *a:(
        {2:dict(event='笑声',emotion='开心',pattern='')},dict(model='已分析 1 窗',checked=1)))
    r=analyse(p)
    c,=r['candidates']
    assert c.key_moment_ms==3000 and c.clip_range==(0,11800)
    assert '随后' in c.clip_reason and '笑声' in c.clip_reason
    assert '开心' not in c.clip_reason


def test_selector_disables_network_without_changing_preferences():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
    app=QApplication.instance() or QApplication([])
    h=HighlightAssistantPanel()
    h.set_project_status(sample('fixture.mp4',ROLE),'')
    original=h.selected_ai()
    h.mode.setCurrentIndex(h.mode.findData('local'))
    assert not h.ai_service_combo.isEnabled() and not h.ai_model_combo.isEnabled()
    options=[]
    assert '不请求在线 AI' in h.analyze_button.toolTip()
    h.analyze_requested.connect(options.append)
    h.analyze_button.click()
    assert options[0]['mode']=='local' and not options[0]['ai_service']
    h.analysis_finished()
    h.mode.setCurrentIndex(h.mode.findData('auto'))
    assert h.ai_service_combo.isEnabled() and h.selected_ai()==original
    h.close()


def test_local_card_distinguishes_dialogue_and_audience():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.studio.studio_highlight_ui import HighlightCandidateCard
    app=QApplication.instance() or QApplication([])
    c,=analyse(sample('missing.wav',ROLE))['candidates']
    card=HighlightCandidateCard(c)
    assert '本地对话分析' in card.basis_label.text() and '热度' not in card.basis_label.text()
    card.close()
