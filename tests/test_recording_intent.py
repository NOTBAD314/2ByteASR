"""Frozen offline paraphrase and polarity cases using saved recording fixtures."""
from pathlib import Path

import pytest
from twobyteasr.projects.studio_project import StudioCue, save_project
from twobyteasr.studio.recording_find import Index
from twobyteasr.studio.recording_find_library import LibrarySources
from tests.test_recording_find import movie, project

QUERY = "關門嚇到"
TARGET = "你把門帶上幹嘛，嚇死我了"


def sample(path, text):
    path.mkdir(parents=True)
    p = project(movie(path/"同名.mkv"))
    p.cues = [StudioCue("one", 2000, 3500, text, "a")]
    p.media.width, p.media.height = 128, 72
    p.validate()
    return save_project(p, path/"同名.2byteproj")


def studio_samples(root):
    return [sample(root/"中文", "那扇門突然合上，把我嚇了一跳"),
            sample(root/"日本語", TARGET)]


def search(paths):
    index = Index()
    loader = LibrarySources(paths)
    assert index.refresh(loader(lambda: False)) == len(paths), loader.warnings
    return index


def test_top_three(tmp_path):
    rows = ["開門嚇到我了", "關窗嚇到", "關門沒嚇到我", "沒有關門，嚇死了",
            "門邊有個怪物，嚇死我了", "把書帶上很可怕", "關門睡覺", TARGET,
            "他把大門合上，我嚇了一跳", "门关了，吓坏我了"]
    paths = [sample(tmp_path/str(i), text) for i, text in enumerate(rows)]
    expected = set(rows[-3:])
    for order in (paths, paths[::-1]):
        index = search(order)
        results = index.search(QUERY)
        texts = [h.evidence[0].text for h in results.hits]
        print("ranked", texts)
        assert TARGET in texts[:3] and set(texts) == expected
        assert index.search(QUERY, 3).hits == results.hits[:3]
        assert not index.search("原話「關門嚇到」").hits
        assert not index.search("畫面：關門嚇到").hits
        assert not index.search("聲音：關門嚇到").hits
        assert not index.search("OCR：關門嚇到").hits
        with pytest.raises(InterruptedError):
            index.search(QUERY, cancel=lambda: True)


@pytest.mark.parametrize("query,positive,negative", [
    ("打開窗戶大笑", "把窗戶推開，大家哈哈大笑", "把窗戶關上，大家哈哈大笑"),
    ("關燈尖叫", "他把電燈關掉，主播慘叫", "他把電燈打開，主播慘叫"),
    ("拿起鑰匙逃跑", "他撿起了鑰匙，拔腿就跑", "放下鑰匙，拔腿就跑"),
    ("關上箱子受驚", "箱子蓋上了，我嚇壞了", "箱子打開了，我嚇壞了"),
])
def test_transfer(tmp_path, query, positive, negative):
    index = search([sample(tmp_path/"a", negative), sample(tmp_path/"b", positive)])
    assert [h.evidence[0].text for h in index.search(query).hits] == [positive]


def test_workbench_intent():
    from PySide6.QtWidgets import QApplication
    from twobyteasr.projects.studio_project import project_library_root
    from twobyteasr.studio.studio_ui import SubtitleStudioPage
    from tests.test_recording_find_studio import route
    app = QApplication.instance() or QApplication([])
    paths = studio_samples(project_library_root()/"intent-v2")
    page = SubtitleStudioPage()
    try:
        page.resize(1520, 900)
        page.show()
        page.show_project_hub()
        page._request_library_scan()
        route(page, paths, query=QUERY)
    finally:
        page.close_page()
        page.close()
        page.deleteLater()
        app.processEvents()
