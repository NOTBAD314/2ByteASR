from twobyteasr.app.home_studio_entry import latest_studio_entry


def test_latest_available_and_relative_or_generated_cover(tmp_path):
    project = tmp_path/'sample.2byteproj'
    project.write_text('{}')
    record = {'path': str(project), 'cover_path': 'preview/custom.png'}
    assert latest_studio_entry([{'path': str(tmp_path/'moved')}, record]) == (
        'sample', str(tmp_path/'preview/custom.png'))
    (tmp_path/'preview').mkdir()
    (tmp_path/'preview/project-cover.jpg').write_bytes(b'fixture')
    assert latest_studio_entry([record])[1] == str(tmp_path/'preview/project-cover.jpg')
    assert latest_studio_entry([str(project)])[0] == 'sample'


def test_missing_and_invalid_recent_records_do_not_keep_a_cover(tmp_path):
    assert latest_studio_entry(None) == ('', '')
    assert latest_studio_entry([{}, {'path': str(tmp_path/'missing')}]) == ('', '')


def test_home_hover_updates_rounded_edge_not_cover(monkeypatch):
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QApplication
    from twobyteasr.app.home_studio_entry import RecentProjectHero
    app = QApplication.instance() or QApplication([])
    hero = RecentProjectHero()
    hero.resize(800, 450)
    dirty = []
    monkeypatch.setattr(hero, 'update', dirty.append)
    hero._update_hover()
    region, = dirty
    assert region.contains(QPoint(6, 6))
    assert region.contains(QPoint(798, 230))
    assert not region.contains(hero.rect().center())
    hero.close()
