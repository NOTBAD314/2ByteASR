"""No provider or project access. Check the public controls against the two generation modes."""
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QWidget

from twobyteasr.caption_design.design_stream import StreamPreview
from twobyteasr.studio.design_effort_ui import caption_detail_combo


def test_ideas_keep_direction_order_across_fragmented_output():
    output=StreamPreview()
    output.add('{"ideas":[{"name":"晨光","design":"银线\\n滑入"},{"name":"雪')
    partial=output.snapshot()
    assert [v['name'] for v in partial['previews']]==['晨光','雪']
    output.add('花","design":"白色颗粒向外展开"}]}')
    assert output.snapshot()['previews'][1]['name']=='雪花'
    assert partial['previews'][0]['text']=='银线\n滑入'


def test_detail_preserves_classic_wait_and_effort_and_limits_concurrency(monkeypatch):
    from twobyteasr.caption_design import design_effort
    from twobyteasr.providers.provider_registry import GLOBAL_PROVIDER_REGISTRY
    monkeypatch.setattr(GLOBAL_PROVIDER_REGISTRY,'settings',lambda: {})
    monkeypatch.setattr(design_effort,'delivery',lambda *a:{'note':'经典模式说明'})
    app=QApplication.instance() or QApplication([])
    page=QWidget()
    def combo(*values):
        field=QComboBox(page)
        for v in values:
            field.addItem(str(v),v)
        return field
    page.ai_effect_scope=combo('subtitle','fullscreen')
    page.ai_candidate_mode=combo()
    parallel=page.ai_candidate_concurrency=combo(1,2,3)
    effort=page.ai_effort=combo('high','max')
    wait=page.ai_wait_mode=combo('long30','long15','long60','configured')
    wait.setCurrentIndex(2)
    note=page.ai_effort_note=QLabel(page)
    try:
        choice=caption_detail_combo(page)
        assert not effort.isEnabled() and '不启用' in effort.currentText()
        assert '240' in wait.currentText() and '240' in note.text()
        assert parallel.findData(3)<0 and not parallel.isEnabled()
        page.ai_candidate_mode.setCurrentIndex(1)
        assert parallel.currentData()==2 and parallel.isEnabled()
        assert '290' in wait.currentText() and '290' in note.text()
        parallel.setCurrentIndex(0)
        wait.setCurrentIndex(wait.findData('configured'))
        choice.setCurrentIndex(choice.findData('classic'))
        assert wait.currentData()=='long60' and wait.count()==4
        assert effort.isEnabled() and effort.currentData()=='high' and note.text()=='经典模式说明'
        assert parallel.currentData()==3
        effort.setCurrentIndex(1)
        choice.setCurrentIndex(choice.findData('precision'))
        assert parallel.currentData()==1 and wait.currentData()=='configured'
        page.ai_effect_scope.setCurrentIndex(1)
        assert parallel.currentData()==3 and effort.currentData()=='max' and wait.currentData()=='long60'
    finally:
        page.close()
        page.deleteLater()
        app.processEvents()
