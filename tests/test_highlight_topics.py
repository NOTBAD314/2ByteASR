"""Offline evidence replay. Run directly for two exposed Windows result panels."""
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

if __name__ == '__main__':
    sys.path.insert(0, str(Path.cwd()))
    folder = Path('tmp/highlight-check').resolve()
    folder.mkdir(parents=True, exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM='windows', LOCALAPPDATA=str(folder),
                      **{'2BYTEASR_USER_DATA_ROOT':str(folder)})

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton
from twobyteasr.studio import studio_highlight_analyzer as analyzer
from twobyteasr.studio.studio_highlight_ui import HighlightAssistantPanel
from twobyteasr.studio.highlight_workflow import recognize_lead
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.timeline.studio_edit_sequence import sequence_of


@pytest.mark.parametrize('spoken', [False, True])
def test_review(spoken, tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    comments = ['哈哈哈哈哈', '？？？', '怎么选红色也不对', '前面说红色是安全的', '明明上一题选了蓝色', '蓝色才是正确答案吧']
    xml = tmp_path / 'review.xml'
    xml.write_text('<i>'+''.join(f'<d p="{34+i/10},1">{word}</d>' for i,word in
                                 enumerate(comments*8))+'</i>', encoding='utf-8')
    p = SubtitleProject(media=StudioMedia(path='sample.mp4', duration_ms=120000), cues=[
        StudioCue('a',29000,31500,'我以为他说红色才是安全的。'),
        StudioCue('b',32000,33500,'结果选红色也错了！'),
        StudioCue('c',34000,37000,'那刚才说的到底是什么意思？')] if spoken else [])
    p.validate()

    class Replay:
        def complete(self, messages, **kwargs):
            window = json.loads(messages[1]['content'])['windows'][0]
            rows = window['evidence']
            actual = [r['text'] for r in rows if r['kind']=='danmaku']
            assert len(set(actual)) >= 3 and set(actual).issubset(comments[2:]), actual
            lines = [r['id'] for r in rows if r['kind']=='subtitle']
            item = dict(candidate_id=window['candidate_id'], title='红色明明安全，为什么又错了？',
                        clip_reason='观众对前一题的提示有两种解读，争议在红色到底代表什么。',
                        evidence_refs=[r['id'] for r in rows],
                        recommended_range=dict(start_ref=lines[0],end_ref=lines[-1]) if lines else None,
                        key_moment_ref=lines[1] if lines else None, hook='上一题的提示还能信吗？',
                        edit_direction='先留颜色提示，答案揭晓时停半拍，再接观众质疑。')
            return json.dumps(dict(candidates=[item]))

    monkeypatch.setattr(analyzer, 'provider_for_stage', lambda *a,**kw: Replay())
    result = analyzer.analyze_highlights(p, mode='subtitles_xml' if spoken else 'xml',
                                         danmaku_path=str(xml), runtime_settings={}, post=lambda:None)
    assert result['llm_status']=='completed', result
    candidate = result['candidates'][0]
    assert candidate.origin == 'ai' and candidate.clip_range == ((29000,37000) if spoken else None)
    assert len(candidate.danmaku_evidence) >= 3
    sequence_of(p).clip_candidates = [candidate]
    panel = HighlightAssistantPanel()
    panel.resize(448, 910)
    panel.show()
    panel.set_project_status(p, str(xml))
    panel.reload_candidates([candidate])
    panel.show_candidates_stage()
    QTest.qWait(200)
    card = panel.results.itemWidget(panel.results.item(0))
    assert card.isVisible()
    assert any('剪法' in w.text() for w in card.findChildren(QLabel))
    receipts = []
    if spoken:
        panel.add_to_bin_requested.connect(receipts.append)
        card.accept_button.click()
        assert receipts == [candidate.id]
    else:
        page = SimpleNamespace(project=p, timeline=SimpleNamespace(locked_speakers=set()),
                               _open_recognition_sheet=lambda **kw: receipts.append(kw['range_ms']))
        panel.recognize_requested.connect(lambda key: recognize_lead(page, key))
        card.findChild(QPushButton, 'highlightRecognize').click()
        assert receipts == [candidate.view_range]
    if __name__ == '__main__':
        assert panel.windowHandle().isExposed() and app.platformName()=='windows'
        assert panel.screen().grabWindow(int(panel.winId())).save(str(tmp_path / f'card-{spoken}.png'))
        print(card.title_label.text(),card.range_label.text(),receipts)
    panel.close()
    panel.deleteLater()
    app.processEvents()


def test_rejected_cut_keeps_only_audience_lead(tmp_path, monkeypatch):
    xml = tmp_path/'lead.xml'
    words = ['这个开关藏在门背后', '怪不得一直打不开门', '哈哈哈哈', '？？？']
    xml.write_text('<i>'+''.join(f'<d p="{34+i/10},1">{t}</d>' for i,t in enumerate(words*12))+'</i>', encoding='utf8')
    p = SubtitleProject(media=StudioMedia(path='lead.mp4', duration_ms=120000),
                        cues=[StudioCue('a',29000,30000,'一条无关字幕')])
    monkeypatch.setattr(analyzer,'provider_for_stage',lambda *a,**kw:
                        SimpleNamespace(complete=lambda *a, **kw:'{"candidates":[]}'))
    result = analyzer.analyze_highlights(p, danmaku_path=str(xml), runtime_settings={}, post=lambda:None)
    assert result['llm_status']=='no_topic'
    lead = result['candidates'][0]
    assert lead.evidence_kinds == {'danmaku'} and not lead.clip_range and lead.origin=='local'


def test_range_archive_is_not_source_time():
    from dataclasses import asdict
    from twobyteasr.studio.highlight_evidence import source_project
    from twobyteasr.timeline.studio_edit_sequence import VideoSegment
    cue = StudioCue('range-123456789abc-task', 5000, 7000,'只认这一段')
    p = SubtitleProject(media=StudioMedia(path='sample.mp4',duration_ms=120000),cues=[cue])
    p.validate()
    p.render_settings['_cue_domain']='timeline'
    sequence_of(p).segments=[VideoSegment('v','sample.mp4',20000,120000,0,100000)]
    p.studio_state['caption_timeline']={'source_archive':[asdict(cue)],'instances':{}}
    assert [(r.start_ms,r.end_ms) for r in source_project(p).cues]==[(25000,27000)]


if __name__ == '__main__':
    app = QApplication([])
    for spoken in (False,True):
        with pytest.MonkeyPatch.context() as patch:
            test_review(spoken,folder,patch)
