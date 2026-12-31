"""A direct reverse may restore a previously computed caption statistic, not infer one."""
import weakref
from types import SimpleNamespace as NS

import pytest

from tests.test_query_projection_p5 import movie
from twobyteasr.projects import accepted_caption_order as order
from twobyteasr.projects.document_read import published_root
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.studio import studio_finish_flow as flow
from twobyteasr.timeline.caption_revision import editable
from twobyteasr.timeline.managed_caption_fields import with_rows
from twobyteasr.timeline.native_projection import _caption_view


@pytest.mark.parametrize("case", ["empty", "tie", "text", "marks", "preset", "override", "cold"])
def test_verified_parent_preset_survives_reverse_only_when_proven(case, monkeypatch):
    from twobyteasr.caption_style.style_presets import StylePresetStore
    monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    monkeypatch.setenv("TWOBYTE_QUERY_PIN", "1")
    monkeypatch.setattr(StylePresetStore, "all", lambda self: {})
    data = movie(1024)
    data.pop("asr_evidence")
    data["studio_state"]["caption_timeline"] = {"version": 1, "instances": {}}
    for i, row in enumerate(data["cues"]):
        row.pop("evidence_refs")
        row["style_id"] = "default"
        row["base_preset_id"] = "" if case == "empty" else ("red" if i % 2 else "blue")
    project = SubtitleProject.from_dict(data)
    own_loaded_project(project)
    bind_studio_reader(project)
    root = published_root(project)
    assert root.tree.original_order is not None
    if case != "cold":
        expected = "" if case == "empty" else "blue"
        assert flow.current_style_visual(project).get("subtitle_style_preset", "") == expected
        assert vars(root)["_finish_preset"] == expected
    if case in ("text", "marks", "preset", "override"):
        row = editable(root.tree.get_by_id("c1023"))
        row.text = "文字"
        if case == "marks":
            row.appearance_override = {"original": {"font_size": 50}, "text_marks": []}
        if case == "preset":
            row.base_preset_id = "red"
        if case == "override":
            row.appearance_override = {"original": {"preset_id": "red"}}
        root = with_rows(root, [row]).seal()
    monkeypatch.setattr(order, "published_root", lambda p: root)
    session = NS(_project_ref=weakref.ref(project), client=NS(revision=0, query_epoch=3),
                 _suspect=False, head="parent")
    candidate, hint = order.prepare(session, "studio_native",
                                    dict(parent="parent", target="child", command={"op":"ripple"}))
    assert candidate is not None and hint is None
    cut, _ = _caption_view(root, {}, (2000, -2000))
    # A cut may have a different document order. Never copy the summary
    # into a different revision merely because the number of cues matches.
    assert "_finish_preset" not in vars(cut)
    patch = dict(reverse=True, order_from="parent", _accepted_order=candidate)
    restored, _ = _caption_view(cut, {}, (0, 2000), patch)
    visits = []
    full = flow._most_used_preset
    def watched(rows):
        visits.append(len(rows))
        return full(rows)
    monkeypatch.setattr(flow, "_most_used_preset", watched)
    expected = ("red" if case in ("override", "preset") else "" if case == "empty" else "blue")
    answer = flow.current_style_visual(NS(_caption_revision=restored))
    assert answer.get("subtitle_style_preset", "") == expected
    assert visits == ([1024] if case in ("override", "preset", "cold") else [])


def test_preset_proof_does_not_interpret_unknown_payloads():
    from twobyteasr.projects.studio_revisions import freeze_json

    def row(appearance):
        return NS(appearance_override=appearance, style_id="x", base_preset_id="y")
    old = row(freeze_json({"original": {"preset_id": "A"}}))
    same = row(freeze_json({"original": {"preset_id": "A", "font_size": 50}}))
    other = row(freeze_json({"original": {"preset_id": "a"}}))
    assert order._same_original_preset(old, same)
    assert not order._same_original_preset(old, other)
    assert not order._same_original_preset(row({"unknown": 1}), row({"unknown": 1}))
    assert not order._same_original_preset(row(freeze_json({"original": {"preset_id": True}})),
                                           row(freeze_json({"original": {"preset_id": 1}})))
    same.style_id = "changed"
    assert not order._same_original_preset(old, same)
