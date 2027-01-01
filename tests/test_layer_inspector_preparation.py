"""A caption-only Studio should not construct the two artwork inspectors."""
from types import SimpleNamespace

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QComboBox

from twobyteasr.studio.studio_ui import SubtitleStudioPage
from twobyteasr.studio.studio_workspace import refresh_artwork_cards


def test_selection_updates_mounted_cards_even_after_the_clip_was_deselected():
    seen = []
    class Cards:
        project = object()
        kind = 'text'

        def _selected_video_clip(self):
            if not self.kind:
                return None, None
            return None, SimpleNamespace(effects={'contentLayer': {'kind': self.kind}})

        def __getattr__(self, name):
            assert name in ('text_card', 'shape_card')
            seen.append(('build', name))
            self.__dict__[name] = SimpleNamespace(refresh=lambda: seen.append(('sync', name)))
            return self.__dict__[name]

    page = Cards()
    refresh_artwork_cards(page)
    assert seen == [('build', 'text_card'), ('sync', 'text_card')]
    page.kind = 'shape'
    refresh_artwork_cards(page)
    assert seen[-3:] == [('build', 'shape_card'), ('sync', 'shape_card'), ('sync', 'text_card')]
    page.kind = None
    refresh_artwork_cards(page)
    assert seen[-2:] == [('sync', 'shape_card'), ('sync', 'text_card')]


def test_public_access_attaches_each_canvas_editor_once():
    app = QApplication.instance() or QApplication([])
    page = SubtitleStudioPage()
    try:
        from twobyteasr.studio.studio_workspace import artwork_card
        page._refresh_video_summaries()
        assert {'shape_card', 'text_card'}.isdisjoint(vars(page))
        for name in ('text', 'shape'):
            assert artwork_card(page, name, idle=True) is None
            assert name + '_card' not in vars(page)
            control = getattr(page, name + '_card')
            assert getattr(page, name + '_card') is control
            assert artwork_card(page, name, idle=True) is control and not page._artwork_steps
            assert getattr(page.video_compositor, name + '_editor') is control.editor
            assert control.card.isHidden() and page.video_clip_controls.isAncestorOf(control.card)
            area = page.context_drawer.widget(page.video_transform_tab_index)
            assert all(page._wheel_scroll_owners[c] is area for c in control.card.findChildren(QComboBox))
    finally:
        page.close_page()
        page.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_first_double_click_after_reopening_an_unselected_title(tmp_path, monkeypatch):
    from tests import text_kernel
    from tests.studio_layers import opened, save_page, studio
    from tests.text_page import mouse, settle
    from twobyteasr.playback import text_fonts
    from twobyteasr.studio.shape_canvas_geometry import Space
    from twobyteasr.studio.text_layout_map import LayoutMap
    from twobyteasr.timeline import content_text
    from twobyteasr.timeline.media_generators import CreateGeneratorCommand, GeneratorSpec

    kernel = text_kernel.use(monkeypatch)
    with studio(tmp_path, monkeypatch, seconds=25) as first:
        command = CreateGeneratorCommand(first.project, GeneratorSpec(
            'text', width=480, height=270, duration_ms=1000), 0, '')
        first.undo_stack.push(command)
        asset_id = command.asset.asset_id
        saved = save_page(first, tmp_path / 'reopened.2byteproj')
    with opened(saved, monkeypatch, seconds=25) as page:
        scene = page.video_compositor
        title = next(clip for track in page.project.video_tracks for clip in track.clips if clip.asset_id == asset_id)
        layer = content_text.layer_of(title.effects)
        text_fonts._read(content_text.fonts_of(layer))
        page._sync_video_compositor(0)
        settle()
        assert page._selected_video_clip()[1] is not title
        assert 'text_card' not in vars(page) and scene.text_editor is None
        row = next(item for item in scene._layers if item['clip_id'] == title.id)
        coordinates = scene._layer_geometry(row, float(row.get('source_w') or 0.), float(row.get('source_h') or 0.))
        space = Space(*coordinates, layer['doc']['size'])
        frame = content_text.frame_json(layer, 0, text_fonts.registered_key, text_fonts.registered_fallback(layer))
        top, foot = LayoutMap(kernel.layout_text(frame), layer).caret(1)
        point = space.point((top[0] + foot[0]) / 2, (top[1] + foot[1]) / 2)
        mouse(page, QEvent.Type.MouseButtonDblClick, point)
        settle()
        assert scene.text_editor is not None and scene.text_editor.active
        assert page.text_card.editor is scene.text_editor and scene.text_editor.clip_id == title.id
        assert page.undo_stack.index() == 0
