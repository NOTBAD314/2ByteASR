"""Use a full Studio page with an isolated Rust worker, no media playback."""
from tests.studio_layers import opened
from tests.test_everyday_actions import Visit, pump, typed
from tests.test_silent_writes import made
from tests.writer_desk import needs_writer


def test_scrub_previews_without_mutating_until_release(tmp_path, monkeypatch):
    from hashlib import sha256
    from pathlib import Path
    import os
    from PySide6.QtWidgets import QApplication
    needs_writer()
    with opened(made(tmp_path), monkeypatch) as page:
        visit = Visit(page)
        page.select_cue('one')
        pump(.3)
        control = page.style_font_size
        before = visit.meaning()
        start = control.value()
        frames = {}
        publish = page.video.publish_compositor_overlay

        def observe(layer, image, *args, **options):
            context = options.get('context') or {}
            if context.get('caller') == 'CaptionScene' and getattr(page, '_style_scrub_frames', None):
                frames[context['scene_token']] = image.copy()
            return publish(layer, image, *args, **options)

        monkeypatch.setattr(page.video, 'publish_compositor_overlay', observe)
        pixels = set()
        page._begin_style_scrub()
        try:
            for turn in (4, 8, 12):
                control.setValue(start + turn)
                assert pump(3, lambda: getattr(page, '_style_scrub_frames', {}).get('one')
                            and page._prepared_caption('one').snapshot.font_size == start + turn)
                assert pump(3, lambda: page._caption_scene.token in frames)
                image = frames[page._caption_scene.token]
                assert not image.isNull()
                pixels.add(sha256(image.constBits()).hexdigest())
                if QApplication.platformName() == 'windows':
                    assert page.isVisible() and page.windowHandle().isExposed()
                    assert image.save(str(Path(os.environ['TWOBYTE_UNIFIED_HOME']) / f'scrub-{turn}.png'))
                assert page.style_preview._style.font_size == start + turn
                assert visit.meaning() == before
        finally:
            page._finish_style_scrub()
        assert len(pixels) == 3
        assert page.undo_stack.count() == 1
        assert not page._style_scrub_frames
        after = visit.save('dragged')
        assert after != before
        page.undo_stack.undo()
        assert visit.agree('undone') == before
        page.undo_stack.redo()
        assert visit.agree('redone') == after


def test_lock_and_stale_scrub_leave_no_edit(tmp_path, monkeypatch):
    from twobyteasr.studio.unified_caption_lock import toggle
    needs_writer()
    with opened(made(tmp_path), monkeypatch) as page:
        visit = Visit(page)
        page.select_cue('one')
        pump(.3)
        control = page.style_font_size
        toggle(page.timeline, {'S00', 'S01'}, locked=False)
        assert page.timeline.locked_speakers == {'S00', 'S01'}
        before = visit.meaning()
        page._begin_style_scrub()
        control.setValue(control.value() + 3)
        page._finish_style_scrub()
        assert visit.agree('locked') == before
        assert page.undo_stack.count() == 1
        page.undo_stack.undo()
        assert not page.timeline.locked_speakers
        before = visit.meaning()
        page._begin_style_scrub()
        control.setValue(control.value() + 5)
        typed(page, 'new revision', 'two')
        newer = visit.meaning()
        page._finish_style_scrub()
        assert page.undo_stack.count() == 1 and newer != before
        assert visit.save('stale scrub cancelled') == newer
