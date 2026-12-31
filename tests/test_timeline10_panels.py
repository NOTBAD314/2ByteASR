from types import SimpleNamespace

from .studio_layers import studio


def test_clip_inspector_rebinds_cards_once_after_media_publication(tmp_path, monkeypatch):
    with studio(tmp_path, monkeypatch) as page:
        track = page.project.video_tracks[0]
        page._video_clip_selected(track.id, track.clips[0].id)
        refreshes = []
        real = page._refresh_video_summaries

        def count():
            refreshes.append(page.timeline.selected_video_clip_id)
            real()

        with monkeypatch.context() as m:
            m.setattr(page, "_refresh_video_summaries", count)
            request = SimpleNamespace(pending=(page.project, page.session.runtime.revision), media=True)
            m.setattr(page, "_after_caption_paint", request, raising=False)
            page.space_rows._inspector_changed(1)
            assert not refreshes
            request.pending = None
            page._refresh_video_transform_panel()
            assert refreshes == [track.clips[0].id]
            page.timeline.selected_video_clip_id = ""
            request.pending = (page.project, page.session.runtime.revision)
            page.space_rows._inspector_changed(2)
            assert page.space_rows.switch.isHidden()
            request.pending = None
            page._refresh_video_transform_panel()
            assert refreshes == [track.clips[0].id, ""]
            # A non-media edit still synchronises the summaries immediately.
            request.pending = (page.project, page.session.runtime.revision)
            request.media = False
            page.space_rows._inspector_changed(3)
            assert refreshes == [track.clips[0].id, "", ""]
