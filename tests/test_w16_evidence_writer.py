"""Exercise the same reviewed occurrences on the classic and optional Rust writers."""
import pytest

from tests.test_w16_evidence_ui import film
from tests.writer_desk import Desk, needs_writer
from twobyteasr.projects.document_read import read_fields, read_cues
from twobyteasr.projects.project_snapshot import pin_edit
from twobyteasr.recognition.evidence_graph import build_graph
from twobyteasr.studio import evidence_proofread_actions as actions


@pytest.mark.parametrize("rust", [False, True], ids=("classic", "rust"))
def test_evidence_is_a_single_saved_history_step(tmp_path, monkeypatch, rust):
    monkeypatch.delenv("TWOBYTEASR_ASR_NEXTGEN", raising=False)
    if rust:
        needs_writer()
        monkeypatch.setenv("TWOBYTE_UNIFIED_STUDIO", "1")
    project = film(tmp_path / "voice.wav")
    project.studio_state["manual_caption_text"] = {"2": project.cues[2].text}
    project.generation_metadata["translations"] = {"0": "Moonblade"}
    original = {c.id: c.text for c in project.cues}
    expected = {k: (v if k == "2" else v.replace("月影箭", "月影剑")) for k, v in original.items()}
    desk = Desk(project.to_dict(), tmp_path / "evidence.2byteproj", rust=rust)

    def check(after):
        values = expected if after else original
        assert {c.id: c.text for c in read_cues(desk.project)} == values
        meta = read_fields(desk.project, "generation_metadata")
        assert meta["translations"]["0"] == "Moonblade"
        manual = read_fields(desk.project, "studio_state")["manual_caption_text"]
        assert manual == (values if after else {"2": values["2"]})
        if after:
            receipt, = meta["glossary_review_jobs"]
            assert receipt["source"] == "user_confirmed"
            assert {r["cue_id"] for r in receipt["confirmed_occurrences"]} == {"0", "1"}
        else:
            assert not meta.get("glossary_review_jobs")
        if rust:
            assert desk.session.head == desk.head
            for key, text in values.items():
                assert desk.session.client.request("get", id="cue:" + key)["text"] == text

    try:
        desk.page._changed = lambda *args, **kwargs: None
        check(False)
        initial = desk.head
        graph = build_graph(pin_edit(desk.project)())
        cards = tuple(card for card in graph.cards if card.batchable)
        assert {c.cue_id for c in cards} == {"0", "1"}
        preview = actions.planned_changes(desk.page, cards)
        assert actions.adopt(desk.page, preview, actions.revision(desk.page))
        check(True)
        desk.stack.undo()
        check(False)
        desk.stack.redo()
        check(True)
        accepted = desk.head
        desk.save()
        desk.reopen()
        check(True)
        # A newly opened window has a new Qt stack. The saved journal owns older history.
        assert desk.stack.checkout(initial)
        check(False)
        assert desk.stack.checkout(accepted)
        check(True)
    finally:
        desk.close()
