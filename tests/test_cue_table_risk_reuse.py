from PySide6.QtWidgets import QApplication
from twobyteasr.studio import studio_cue_table as table
from twobyteasr.projects.studio_project import StudioCue,StudioMedia,SubtitleProject


def test_filter_and_status_share_one_risk_map(monkeypatch):
    app=QApplication.instance() or QApplication([])
    project=SubtitleProject(media=StudioMedia(path='fixture.mp4',duration_ms=120000),
        cues=[StudioCue(str(i),i*1000,i*1000+900,'正文') for i in range(120)])
    calls=[]
    def risks(_project, *, refresh):
        assert refresh is False
        calls.append(1)
        return {str(i):dict(level=('suggested','high','confident')[i%3]) for i in range(120)}
    monkeypatch.setattr(table,'cached_review_risks',risks)
    model=table.CueTableModel(project)
    assert not calls and model.rowCount()==120
    for status,total in (('priority',40),('critical',40),('issue',80)):
        calls.clear();model.set_filter(status)
        assert len(calls)==1 and model.rowCount()==total


def test_bulk_ripple_keeps_persistent_rows_and_rejects_a_reorder():
    from PySide6.QtCore import QPersistentModelIndex
    app=QApplication.instance() or QApplication([])
    cues=[StudioCue(str(i),i*1000,i*1000+700,'正文') for i in range(120)]
    project=SubtitleProject(media=StudioMedia(path='fixture.mp4',duration_ms=120000),cues=list(cues))
    project.render_settings['_cue_domain']='timeline'
    model=table.CueTableModel(project)
    kept=QPersistentModelIndex(model.index(100,0))
    removed=QPersistentModelIndex(model.index(37,0))
    resets=[];ranges=[]
    model.modelReset.connect(lambda:resets.append(True))
    model.rowsRemoved.connect(lambda _,first,last:ranges.append((first,last)))
    project.cues=cues[:30]+[c.with_interval(c.start_ms-10000,c.end_ms-10000) for c in cues[40:]]
    affected={c.id for c in cues[30:]}
    assert model.refresh_ordered_splice(affected)
    assert kept.isValid() and kept.row()==90 and model.cue_at(90).id=='100'
    assert not removed.isValid() and ranges==[(30,39)] and not resets
    project.cues=list(cues)
    assert model.refresh_ordered_splice(affected)
    assert kept.isValid() and kept.row()==100 and model.row_for_cue_id('37')==37
    project.cues[100]=cues[100].with_interval(600,950)
    assert not model.refresh_ordered_splice({'100'})


def test_reading_row_cached_geometry_matches_editor_and_hit_target():
    from PySide6.QtCore import QRect
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QStyleOptionViewItem

    app = QApplication.instance() or QApplication([])
    project = SubtitleProject(media=StudioMedia(path='fixture.mp4', duration_ms=900),
                              cues=[StudioCue('a', 0, 900, '正文')])
    model = table.CueTableModel(project)
    delegate = table.CueReadingDelegate()
    option = QStyleOptionViewItem()
    option.rect = QRect(0, 0, 390, 88)
    for bold in (False, True):
        font = app.font()
        font.setBold(bold)
        option.font = font
        meta = delegate._font(font, 'meta')
        assert meta == delegate.meta_font(font)
        assert meta is delegate._font(font, 'meta')
        height = max(22, QFontMetrics(meta).height() + 6)
        width = QFontMetrics(delegate.mono_font(font)).horizontalAdvance('1') + 2
        assert delegate._text_rect(option, height) == delegate._text_rect(option)
        assert delegate._confirm_rect(option, model, 0, height, width) == delegate._confirm_rect(option, model, 0)
