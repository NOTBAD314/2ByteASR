"""The Studio selection bridge returns immutable document order, subject to every exclusion."""
from types import SimpleNamespace as NS

import pytest

from twobyteasr.projects.document_read import published_root
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import StudioCue, StudioMedia, SubtitleProject
from twobyteasr.studio.presentation_scope import capture_scope


def sample(reverse, prefix):
    rows = [StudioCue(f"{prefix}{i}", i * 100, i * 100 + 150, "好", speaker_id=f"S{i%2}")
            for i in range(4096)]
    if reverse:
        rows.reverse()
    order = [row.id for row in rows]
    project = SubtitleProject(StudioMedia("", duration_ms=500000), cues=rows,
                              render_settings={"_cue_domain": "timeline"},
                              generation_metadata={"translations": {order[3]: "Hello"}})
    project.validate()
    own_loaded_project(project)
    bind_studio_reader(project)
    assert published_root(project) is not None
    return project, tuple(order)


@pytest.mark.parametrize("reverse", [True, False])
def test_all_ids_projection_retains_locks_and_rebinds(reverse, monkeypatch):
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    project, order = sample(reverse, "c")
    timeline = NS(locked_speakers=set())
    page = NS(project=project, timeline=timeline, selected_cue_id=order[3])

    def read(layer="original", ids=None):
        return capture_scope(page, scope="all", layer=layer, ids=ids)

    all_rows = read()
    assert all_rows.cue_ids == order and read() is all_rows
    if reverse:
        assert all_rows.cue_ids is published_root(project).tree.original_order
    assert read(ids=[order[8], order[2]]).cue_ids == (order[2], order[8])
    assert read("translation").cue_ids == (order[3],)
    assert read("translation").missing_layer_ids == order[:3] + order[4:]
    timeline.locked_speakers.add("S0")
    locked = read()
    assert locked.cue_ids == tuple(k for k in order if int(k[1:]) % 2)
    assert locked.locked_ids == tuple(k for k in order if not int(k[1:]) % 2)
    timeline.locked_speakers.clear()
    project.studio_state["locked_cue_ids"] = [order[9]]
    assert read().locked_ids == (order[9],)
    assert read().cue_ids == order[:9] + order[10:]
    page.project, new_order = sample(reverse, "new")
    assert read().cue_ids == new_order
    assert all_rows.cue_ids == order
