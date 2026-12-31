"""A demand for the original preset after a cut can prove only an empty election."""
from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from tests.test_query_projection_p5 import movie
from twobyteasr.projects.document_read import published_root
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio import studio_finish_flow as finish
from twobyteasr.timeline.caption_revision import editable
from twobyteasr.timeline.managed_caption_fields import with_rows
from twobyteasr.timeline.native_projection import _caption_view


def project(monkeypatch, initial):
    from twobyteasr.caption_style.style_presets import StylePresetStore
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    monkeypatch.setenv("TWOBYTE_SUBTITLE_INDEX", "1")
    monkeypatch.setattr(StylePresetStore, "all", lambda _: {})
    data = movie(512)
    data.pop("asr_evidence")
    data["studio_state"]["caption_timeline"] = {"version": 1, "instances": {}}
    for item in data["cues"]:
        item.pop("evidence_refs")
        item["style_id"], item["base_preset_id"] = "default", initial.get(item["id"], "")
    value = SubtitleProject.from_dict(data)
    own_loaded_project(value)
    bind_studio_reader(value)
    return published_root(value)


def visual(root):
    return finish.current_style_visual(NS(_caption_revision=root)).get("subtitle_style_preset", "")


def shifted(root, removed=(), born=None):
    changes = {}
    for key in removed:
        old = root.tree.get_by_id(key)
        record = dict(old.to_dict(), _track=old.speaker_id, _receipt=root.row_state(key)[0])
        changes[key] = (record, None)
    if born is not None:
        record = dict(born.to_dict(), _track=born.speaker_id, _receipt=None)
        changes[born.id] = (None, record)
    return _caption_view(root, changes, (2000, -2000))[0]


@pytest.mark.parametrize("case", ["shift", "delete", "text", "off", "cold", "style", "override",
                                  "new", "many", "tie", "winner_removed", "reverted"])
def test_post_ripple_preset_is_exact_and_never_assumed_from_a_winner(monkeypatch, case):
    monkeypatch.setenv("TWOBYTE_QUERY_EMPTY_PRESET", "0" if case == "off" else "1")
    initial = {"c1": "red", "c2": "blue"} if case == "tie" else {"c3": "red"} if case == "winner_removed" else {}
    base = source = project(monkeypatch, initial)
    if case != "cold":
        assert visual(base) == ("blue" if case == "tie" else "red" if case == "winner_removed" else "")
    if case in ("text", "style", "override", "many", "reverted"):
        updates = [editable(base.tree.get_by_id(f"c{i}")) for i in range(65 if case == "many" else 1)]
        updates[0].text = "自主改字"
        if case in ("style", "reverted"):
            updates[0].style_id = "special"
        if case == "override":
            updates[0].appearance_override = {"original": {"preset_id": "overlay"}}
        source = with_rows(base, updates).seal()
        if case == "reverted":
            updates[0].style_id = "default"
            source = with_rows(source, updates).seal()
    new = replace(source.tree.get_by_id("c14"), id="new", base_preset_id="added") if case == "new" else None
    removed = {"c3"} if case == "winner_removed" else {"c6", "c8"} if case in ("text", "delete") else ()
    after = shifted(source, removed, new)
    assert "_finish_preset" not in vars(after)
    original = finish._most_used_preset
    expected = original(tuple(after.tree))
    visits = []

    def scan(rows):
        visits.append(len(rows))
        return original(rows)

    monkeypatch.setattr(finish, "_most_used_preset", scan)
    assert visual(after) == expected
    assert visual(after) == expected
    assert visits == ([] if case in ("shift", "delete", "text", "reverted") else [len(after.tree)])
    if case == "tie":
        assert expected == "red"  # current time order, independent of the opening file order
    if case == "winner_removed":
        assert not expected


def test_never_use_another_project_or_a_modified_caption_as_the_opening(monkeypatch):
    monkeypatch.setenv("TWOBYTE_QUERY_EMPTY_PRESET", "1")
    empty = project(monkeypatch, {})
    nonempty = project(monkeypatch, {"c14": "second"})
    assert visual(empty) == ""
    assert visual(shifted(nonempty, {"c8"})) == "second"
    changed = editable(empty.tree.get_by_id("c17"))
    changed.base_preset_id = "new"
    step = with_rows(empty, [changed]).seal()
    after = shifted(step, {"c50"})
    assert visual(after) == "new"
    assert visual(shifted(after, {"c3"})) == "new"
    assert visual(empty) == ""


def test_missing_entry_for_a_notified_style_change_never_proves_an_empty_preset(monkeypatch):
    from types import MappingProxyType
    monkeypatch.setenv("TWOBYTE_QUERY_EMPTY_PRESET", "1")
    root = project(monkeypatch, {})
    assert visual(root) == ""
    row = root.tree.get_by_id("c1")
    before = dict(row.to_dict(), _track=row.speaker_id, _receipt=None)
    after = dict(before, base_preset_id="different", start_ms=row.start_ms-2000, end_ms=row.end_ms-2000)
    view, _ = _caption_view(root, {"c1": (before, after)}, (2000, -2000))
    # A malformed adapter may lose its sparse entry without changing row count.
    assert view.native_modified == {"c1"}
    vars(view)["native_receipts"] = MappingProxyType({})
    assert visual(view) == "different"
