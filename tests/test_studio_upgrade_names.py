from PySide6.QtWidgets import QApplication

from twobyteasr.projects import before_upgrade, studio_project
from twobyteasr.studio import studio_hub, studio_ui
from tests.test_the_file_from_before_an_upgrade_is_kept import _project


def test_user_backup_names_and_directories_remain_listed(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    root = tmp_path / 'library'
    monkeypatch.setattr(studio_hub, 'project_library_root', lambda *a: root)
    for module in (studio_hub, studio_project, studio_ui):
        monkeypatch.setattr(module, 'studio_settings_path', lambda *a: tmp_path / 'settings.json')
    regular = [root/'demo.backup.2byteproj', root/'folder.backup.2byteproj'/'ordinary.2byteproj',
               root/'bad.2.0.0之前-2.backup.2byteproj'/'inside.2byteproj']
    saved = [root/'demo.2.0.0之前.backup.2byteproj', root/'demo.2.0.0-dev之前-2.backup.2byteproj']
    for path in regular + saved:
        path.parent.mkdir(parents=True, exist_ok=True)
        studio_project.save_project(_project(), path)
        assert studio_hub._listed_by_name(path) == (path in regular)
        assert before_upgrade.is_kept_name(path.name) == (path in saved)
    page = studio_ui.SubtitleStudioPage()
    shown = []
    try:
        monkeypatch.setattr(page, 'recent_project_records', lambda: [dict(path=str(saved[0]), name='backup')])
        page.library_records_ready_signal.connect(lambda rows, _: shown.extend(rows['partial']))
        listed = page._project_library_records()
        assert {r['path'] for r in listed} == set(map(str, regular))
        assert {r['path'] for r in shown} == set(map(str, regular))
    finally:
        page.close_page()
        app.processEvents()
