"""An exact parked Studio revision can lend a preview, a reused name cannot."""
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import weakref

import pytest

from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.projects.studio_revisions import StudioRevisionStore
from twobyteasr.studio.studio_ass_flow import StudioAssFlowMixin


def document(text="MATCHED-CAPTION"):
    project = SubtitleProject(media=StudioMedia(path="fixture.mp4", duration_ms=2000),
                              cues=[StudioCue("same-cue", 0, 1000, text)])
    project.project_id = "same-id"
    project.render_settings["_cue_domain"] = "timeline"
    project.validate()
    return StudioRevisionStore(project)


class Page(StudioAssFlowMixin):
    """Receive real actor results and apply them on the test thread."""

    def __init__(self, folder):
        self.project_path = folder / "same-name.2byteproj"
        self._ass_actor = self._preview_path = None
        self._ass_generation = 0
        self._ass_profile = []
        self._close_requested = False
        self._pending_motion_replay_cue_id = ""
        self._playback_mode = "cut_preview"
        self._cut_preview = SimpleNamespace(shift=0)
        self._advanced_ass_hidden = set()
        self._live_edit_text_overrides = {}
        self._live_transform_overrides = {}
        self.ready, self.failed, self.displayed = [], [], []
        self.ass_ready_signal = SimpleNamespace(emit=lambda *args: self.ready.append(args))
        self.ass_failed_signal = SimpleNamespace(emit=lambda *args: self.failed.append(args))
        self.video = SimpleNamespace(reload_subtitle=lambda path: self.displayed.append(Path(path).read_bytes()))

    def _studio_trace(self, *_args, **_kw):
        pass

    def _preview_target(self, project, path, generation):
        return path.parent / f"{project.project_id}-{generation}.ass"

    def start(self, store):
        self._revision_store, self.project = store, store.project
        self._ass_generation += 1
        self._start_ass_worker(self._ass_generation)

    def accept(self):
        assert self._ass_actor.wait_idle(20)
        assert not self.failed and len(self.ready) == 1, (self.failed, self.ready)
        generation, path = self.ready.pop()
        assert generation == self._ass_generation
        self._ass_ready(generation, path)
        assert not self._ass_worker_running
        return self._ass_profile[-1]

    def resume(self, store):
        self.start(store)
        return self.accept()

    def leave(self, clean=True):
        self._ass_generation += 1
        actor = self._ass_actor
        if clean and hasattr(actor, "submit_preview"):
            actor.invalidate_cache(parking=self._revision_store)
        else:
            actor.invalidate_cache()
        self._revision_store = self.project = self._preview_path = None
        assert actor.diagnostic_state()["cached_chars"] == 0


@pytest.fixture
def page(tmp_path):
    value = Page(tmp_path)
    try:
        yield value
    finally:
        if value._ass_actor is not None:
            value._ass_actor.close()


def test_parked_preview_uses_a_new_target_without_compiling_twice(page):
    store = document()
    assert not page.resume(store)["cache_hit"]
    original = page._preview_path
    assert b"MATCHED-CAPTION" in page.displayed[-1]
    for _ in range(2):
        page.leave()
        assert page.resume(store)["cache_hit"]
        assert page._preview_path != original
        assert page.displayed[-1] == page.displayed[0]
        assert page._ass_actor.telemetry()[-1]["executions"] == 0


def test_reopening_keeps_the_first_following_change_incremental(page):
    store = document()
    page.resume(store)
    page.leave()
    page.resume(store)
    page._preview_path = None
    before = store.render
    updated = tuple(replace(x, text="AFTER-REOPEN") for x in before.timeline_cues)
    store.render = replace(before, timeline_cues=updated, visual_revision=before.visual_revision + 1)
    result = page.resume(store)
    assert not result["cache_hit"] and b"AFTER-REOPEN" in page.displayed[-1]
    assert page._ass_actor.telemetry()[-1]["mode"] == "delta"


def test_same_name_id_and_version_do_not_grant_access_to_other_project(page):
    owner, other = document(), document("NEW-CAPTION")
    assert owner.render.compile_key == other.render.compile_key
    page.resume(owner)
    page.leave()
    assert not page.resume(other)["cache_hit"]
    assert b"NEW-CAPTION" in page.displayed[-1] and b"MATCHED-CAPTION" not in page.displayed[-1]


@pytest.mark.parametrize("change", ["text", "style", "override", "shift", "path", "dirty"])
def test_replaced_input_never_borrows_published_preview(page, change):
    store = document()
    page.resume(store)
    page.leave(clean=change != "dirty")
    before = store.render
    if change == "text":
        cues = tuple(replace(x, text="REVISED") for x in before.timeline_cues)
        store.render = replace(before, timeline_cues=cues)
    elif change == "style":
        styles = tuple(replace(x, font_size=x.font_size + 9) for x in before.styles)
        store.render = replace(before, styles=styles)
    elif change == "override":
        page._live_edit_text_overrides = {"same-cue": "OVERRIDE"}
    elif change == "shift":
        page._cut_preview.shift = 300
    elif change == "path":
        parent = page.project_path.parent / "copy"
        parent.mkdir()
        page.project_path = parent / page.project_path.name
    assert before.compile_key == store.render.compile_key
    assert not page.resume(store)["cache_hit"]
    if change in ("text", "style", "override", "shift"):
        assert page.displayed[-1] != page.displayed[0]


@pytest.mark.parametrize("damage", ["missing", "same-size", "truncated"])
def test_missing_or_untrusted_preview_uses_the_original_compiler(page, damage):
    store = document()
    page.resume(store)
    old = page._preview_path
    page.leave()
    if damage == "missing":
        old.unlink()
    elif damage == "same-size":
        old.write_bytes(b"Z" * old.stat().st_size)
    else:
        old.write_bytes(b"not a whole file")
    assert not page.resume(store)["cache_hit"]
    assert page.displayed[-1] == page.displayed[0]


def test_leaving_before_publication_cannot_create_a_hit(page):
    store = document()
    page.start(store)
    assert page._ass_actor.wait_idle(20) and len(page.ready) == 1
    stale = page.ready.pop()
    page.leave()
    page._ass_ready(*stale)
    assert not page.displayed
    assert not page.resume(store)["cache_hit"]


def test_retired_store_does_not_stay_owned_by_the_page(page):
    store = document()
    ref = weakref.ref(store)
    page.resume(store)
    page.leave()
    del store
    assert ref() is None


def test_first_edit_after_park_matches_full_compile(page):
    from twobyteasr.rendering.ass_compiler import compile_ass_revision

    store = document()
    page.resume(store)
    page.leave()
    assert page.resume(store)["cache_hit"]
    page._preview_path = None
    raw = store.render
    changed = tuple(replace(c, text="NEXT") for c in raw.timeline_cues)
    store.render = replace(raw, timeline_cues=changed, visual_revision=raw.visual_revision + 1)
    original = compile_ass_revision(page._ass_preview_revision())
    page.resume(store)
    assert page.displayed[-1] == original.encode("utf-8")


def test_switch_during_file_read_cannot_reopen_or_publish_the_old_generation(page, monkeypatch):
    import threading
    from twobyteasr.studio import reopen_ass_preview as reuse

    first, second = document("ONLY-FIRST"), document("ONLY-SECOND")
    page.resume(first)
    page.leave()
    entered, allow = threading.Event(), threading.Event()
    read = reuse._File.read

    def held(file):
        entered.set()
        assert allow.wait(8)
        return read(file)

    monkeypatch.setattr(reuse._File, "read", held)
    page.start(first)
    try:
        assert entered.wait(6)
        page.leave(clean=False)
        page.start(second)
    finally:
        allow.set()
    assert not page.accept()["cache_hit"]
    assert len(page.displayed) == 2
    assert b"ONLY-SECOND" in page.displayed[-1] and b"ONLY-FIRST" not in page.displayed[-1]


def test_lost_worker_requires_real_compile_even_with_an_identical_file(page):
    store = document()
    page.resume(store)
    page.leave()
    actor = page._ass_actor
    assert actor.wait_idle(5)
    actor._stop_process(force=False)
    assert not page.resume(store)["cache_hit"]
    assert page._ass_actor.telemetry()[-1]["mode"] == "snapshot"
    assert page.displayed[0] == page.displayed[1]


def test_invalidating_a_parked_owner_also_retires_the_offer(page):
    store = document()
    page.resume(store)
    page.leave()
    page._ass_actor.invalidate_cache()
    assert not page.resume(store)["cache_hit"]


def test_pending_visual_revision_refuses_a_hit(page):
    store = document()
    page.resume(store)
    page.leave()
    store._render_pending_revision = store.render.revision_id + 1
    assert not page.resume(store)["cache_hit"]


def test_an_unproven_same_key_hit_cannot_be_carried_into_a_new_session(page):
    store = document()
    page.resume(store)
    # Replaced content can share ALL numeric revision counters. An in-session
    # key match alone cannot certify which input the compiler acknowledged.
    before = store.render
    revised = tuple(replace(c, text="NEW-AT-SAME-KEY") for c in before.timeline_cues)
    store.render = replace(before, timeline_cues=revised)
    assert before.compile_key == store.render.compile_key
    page._preview_path = None
    page.resume(store)
    page.leave()
    assert not page.resume(store)["cache_hit"]
    assert b"NEW-AT-SAME-KEY" in page.displayed[-1]


def test_second_retirement_without_an_acknowledged_checkpoint_discards_offer(page):
    store = document()
    page.resume(store)
    page.leave()
    page._ass_actor.invalidate_cache(parking=store)
    assert not page.resume(store)["cache_hit"]


def test_unchanged_extra_publication_before_parking_is_safe(page):
    store = document()
    page.resume(store)
    page._preview_path = None
    assert page.resume(store)["cache_hit"]
    page.leave()
    assert page.resume(store)["cache_hit"]
    assert page.displayed[0] == page.displayed[-1]


def test_failed_publication_leaves_no_offer(page, monkeypatch):
    store = document()

    def broken(path, content):
        raise OSError("simulated preview write failure")

    with monkeypatch.context() as patch:
        patch.setattr(page, "_write_ass_content", broken)
        page.start(store)
        assert page._ass_actor.wait_idle(20)
        assert page.failed and not page.ready and not page.displayed
        page.failed.clear()
    page.leave()
    assert not page.resume(store)["cache_hit"]
