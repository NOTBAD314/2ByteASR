"""Opt-in ablation inside the real matched window. Never part of production dispatch."""
from contextlib import contextmanager, ExitStack
from unittest.mock import patch


@contextmanager
def layers(page, level):
    from twobyteasr.studio import native_intent
    from twobyteasr.studio import caption_seek_preparation
    assert level in range(3, 12)
    with ExitStack() as stack:
        def skip(owner, *names):
            for name in names:
                if hasattr(owner,name):
                    stack.enter_context(patch.object(owner,name,lambda *args,**kw:None))
        if level < 4:
            skip(page.project._studio_state_runtime, '_emit')
            skip(native_intent,'refresh')
        if level < 5:
            skip(type(page.cue_controller),'consume_state_delta')
            from twobyteasr.studio import published_caption_edit
            # The paired edit/undo returns to exactly the original rows.
            # Leave the detached list at that root for this diagnostic only.
            stack.enter_context(patch.object(published_caption_edit,'install_table_root',
                                             lambda *a,**kw:True))
            page.cue_table.setUpdatesEnabled(False)
            stack.callback(page.cue_table.setUpdatesEnabled,True)
        if level < 6:
            page.context_drawer.setUpdatesEnabled(False)
            stack.callback(page.context_drawer.setUpdatesEnabled,True)
            skip(page,'_refresh_video_transform_panel','_sync_video_tab_selection')
            skip(page.media_pool_panel,'refresh_edit')
        if level < 7:
            skip(page,'_seek','_sync_multitrack_preview_at','_refresh_edit_playback_state')
        if level < 8:
            skip(caption_seek_preparation,'coordinate_caption_seek')
            skip(page,'_queue_caption_presentation','_flush_caption_presentation')
        if level < 9:
            skip(page,'_schedule_autosave','_start_autosave_worker')
        if level < 10:
            skip(page,'_start_chunked_qc_scan','_queue_review_publication')
        if level < 11:
            skip(page, '_reclaim_window_focus')
            skip(page.media_pool_panel,'refresh_edit')
        yield
