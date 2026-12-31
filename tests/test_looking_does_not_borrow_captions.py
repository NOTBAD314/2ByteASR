"""Looking at captions, translations and receipts leaves them with their owner.

Once they are lent out, every later edit compares and copies the whole project until the window has taken them back:
on a real project one undo then held the window for one to three seconds.
"""
import copy

import pytest

from scripts.verify_document_matched import fixture
from twobyteasr.projects.document_read import read_cue_by_id
from twobyteasr.projects.save_ownership import bind_studio_reader, own_loaded_project
from twobyteasr.projects.studio_project import SubtitleProject
from twobyteasr.subtitle_rules import subtitle_translation as st

TARGET = "zh-Hans"


def raw():
    data = fixture("missing.mp4", 40, 2)
    rows = {f"c{n}": dict(text=f"译文 {n}", source_text=f"Line {n}", source_sha=st.source_sha(f"Line {n}"),
                          target=TARGET, status="done", origin="ai") for n in range(0, 40, 2)}
    data.setdefault("generation_metadata", {}).update(
        translations={key: row["text"] for key, row in rows.items()},
        translation_records=dict(version=st.RECORDS_VERSION, target=TARGET, records=rows, history=[]))
    data.setdefault("studio_state", {}).update(caption_timeline=dict(version=1, instances={
        "c0": dict(text="Line 0", words=[], needs_review="check")}))
    return data


def issues(p):
    from twobyteasr.subtitle_rules.current_issues import current_issue_view
    view = current_issue_view(p)
    return view.levels, sorted((row.issue_id, row.input_version) for row in view.records)


def style(p):
    from twobyteasr.caption_style.scoped_style import style_patch_command
    command = style_patch_command(p, ("c1", "c2"), dict(font_size=61), layer="original", allow_paint=False)
    return {key: copy.deepcopy(row) for key, row in command.after.items()}


def gaps(p):
    from twobyteasr.subtitle_rules.display_continuity import project_gap_plan
    return project_gap_plan(p, ("c1", "c2", "c3"))


def ranges(p):
    from twobyteasr.subtitle_rules.sentence_refine_ranges import input_version
    return input_version([read_cue_by_id(p, "c0"), read_cue_by_id(p, "c1")], p)


ACTIONS = dict(
    records=lambda p: (st.read_records(p)["c2"]["text"], len(st.read_records(p)), st.container_target(p)),
    no_records=lambda p: st.read_records(p).get("c1"),
    issues=issues, style=style, gaps=gaps, ranges=ranges)


@pytest.mark.parametrize("name", ACTIONS)
def test_the_owner_keeps_the_captions(name):
    action = ACTIONS[name]
    plain, p = SubtitleProject.from_dict(raw()), SubtitleProject.from_dict(raw())
    expected = action(plain)
    own_loaded_project(p)
    bind_studio_reader(p)
    assert action(p) == expected
    assert not vars(p)["_formal_owner"].legacy


def test_the_overlap_readings_are_compared_once_for_the_same_recognition(monkeypatch):
    """Opening the next caption after an edit compared the whole recognition again."""
    from types import SimpleNamespace
    from twobyteasr.projects.document_read import EvidenceReadView
    from twobyteasr.recognition import source_candidate_mapping as mapping
    from twobyteasr.subtitle_rules import studio_qc
    rows = {'a': dict(start_ms=0, end_ms=2000, speaker_id='A', text='go to the harbour now', firered_text='harbour now'),
            'b': dict(start_ms=500, end_ms=2500, speaker_id='B', text='nobody answers me here')}
    runtime = SimpleNamespace(qc_revision=1)
    project = SimpleNamespace(asr_evidence=rows, _studio_state_runtime=runtime, cues=[], studio_state={}, generation_metadata={})
    built = []
    real = studio_qc._EvidenceTimeIndex
    monkeypatch.setattr(studio_qc, '_EvidenceTimeIndex', lambda evidence: built.append(1) or real(evidence))
    first = mapping.associations(project)
    assert first[0] and len(built) == 1
    runtime.qc_revision = 2                             # an edit; the recognition is the same
    assert mapping.associations(project) is first and mapping.associations(EvidenceReadView(project)) is first
    assert len(built) == 1
    rows['a'] = dict(rows['a'], firered_text='nobody answers')
    changed = mapping.associations(EvidenceReadView(project))
    assert changed != first and len(built) == 2
    assert mapping.associations(project) is changed
    rows['c'] = dict(start_ms=9000, end_ms=9500, speaker_id='A', text='x')
    mapping.associations(project)
    assert len(built) == 3


def test_asking_whether_there_are_receipts_reads_one_not_all():
    from twobyteasr.projects.document_read import IndexedDictionary
    asked = []
    held = {'b': 1, 'c': 2}
    whole = lambda: asked.append('all') or held
    assert IndexedDictionary(held.get, whole, likely=lambda: iter('abc')) and not asked
    assert not IndexedDictionary({}.get, dict, likely=lambda: iter('abc'))
    assert IndexedDictionary(held.get, whole, likely=lambda: iter('a')) and asked == ['all']


def test_a_large_archive_that_was_only_read_is_not_compared_again_at_every_edit():
    """One caption opened in the editor: each edit after it packed 1.6 MB of recognition runs to look for changes."""
    from twobyteasr.recognition import independent_review as review
    from twobyteasr.subtitle_rules import current_issues
    data = raw()
    data["generation_metadata"][review.KEY] = [dict(
        execution_id="one", model_id=next(iter(review.FIRERED_MODELS)), role="review", time_domain="timeline",
        result_type="independent_transcription", status="completed", language="",
        windows=[dict(status="decoded", start_ms=n * 1000, end_ms=n * 1000 + 900, text=f"w{n}", words=[]) for n in range(400)])]
    data["studio_state"]["ai_sentence_refine"] = dict(rows=list(range(500)))
    plain, p = SubtitleProject.from_dict(data), SubtitleProject.from_dict(copy.deepcopy(data))
    own_loaded_project(p)
    bind_studio_reader(p)

    def looked(q):
        cue = read_cue_by_id(q, "c1")
        return (review.firered_readings(q, cue)[0][1], review.supplemental_readings(q, cue), list(review.primary_readings(q, cue)),
                current_issues._decision_version(q), current_issues.issue_policy_version(q))
    assert looked(p) == looked(plain)
    banks = vars(p)["_formal_owner"].banks
    assert review.KEY not in banks["generation_metadata"].live
    assert "ai_sentence_refine" not in banks["studio_state"].live
