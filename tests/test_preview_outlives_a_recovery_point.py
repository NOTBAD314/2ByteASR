"""What a recovery point writes about the view does not make a paid answer useless (QA F87, 2026-12-26)."""
import pytest

from tests import translation_layers as walk


@pytest.fixture
def page(tmp_path, monkeypatch):
    with walk.opened(walk.film(tmp_path), monkeypatch) as page:
        walk.pump(.5)
        yield page


@pytest.mark.parametrize('what', ['a recovery point', 'a click on a clip'])
def test_the_view_is_not_the_project(page, what):
    from twobyteasr.studio.studio_find_replace import PreviewBinding
    binding = PreviewBinding.capture(page.project)
    if what == 'a recovery point':
        page._capture_studio_state()                    # what every save and every recovery point does first
        assert page.project.studio_state.get('timeline_view')
    else:
        page._video_clip_selected('V1', 'clip')
    assert binding.matches(page.project)


def test_a_change_of_the_project_still_counts(page):
    from twobyteasr.studio.studio_find_replace import PreviewBinding
    binding = PreviewBinding.capture(page.project)
    page.project.studio_state['project_gain_db'] = -3.0
    try:
        assert not binding.matches(page.project)
    finally:
        del page.project.studio_state['project_gain_db']
