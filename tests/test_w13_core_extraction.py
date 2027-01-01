"""The old page APIs and the Qt-free rules must describe the same objects."""
from dataclasses import replace
from pathlib import Path
import subprocess
import sys

from twobyteasr.glossary import proofread_state as state
from twobyteasr.local_models import workshop_catalog as catalog
from twobyteasr.local_models import workshop_profiles as profiles


def test_data_and_rules_load_without_third_party_packages_or_windows():
    # Isolated pytest itself preloads PySide6. Use a fresh interpreter without site.
    source = """
import sys
from twobyteasr.glossary import proofread_state
from twobyteasr.local_models import workshop_catalog, workshop_profiles
assert workshop_catalog.MODELS
assert workshop_profiles.CANONICAL_MODEL_ORDER
assert proofread_state.parse_term_input("甲=乙")[0]["canonical"] == "乙"
assert "twobyteasr.local_models.model_workshop" not in sys.modules
assert "twobyteasr.glossary.glossary_proofread" not in sys.modules
assert "PySide6" not in sys.modules
"""
    subprocess.run([sys.executable, "-S", "-X", "utf8", "-c", source],
                   cwd=Path(__file__).resolve().parents[1], check=True, timeout=15)


def test_catalog_is_shared_and_the_original_module_still_owns_lookups(monkeypatch):
    from twobyteasr.local_models import model_workshop as page

    for name in ("WorkshopModel", "MODELS",
                 "RECORDING_SERVICES", "MLX_DOWNLOAD_KEYS", "MAC_GPU_DOWNLOAD_KEYS", "MAC_GPU_INSTALL_KEYS",
                 "MAC_GPU_MODE"):
        assert getattr(page, name) is getattr(catalog, name)
    for name in ("CANONICAL_MODEL_ORDER", "_RATING_WORDS", "_RATING_WORDS_EN",
                 "_TECHNICAL_PROFILES", "_TECHNICAL_PROFILES_EN"):
        assert getattr(page, name) is getattr(profiles, name)
    assert page.ROLE_CAPABILITY_REQUIREMENTS["primary"] == (("ASR_TEXT",),)
    assert set(page.RECORDING_SERVICES) <= page._PRIMARY_TAB_API_MODELS
    monkeypatch.setattr(page, "_adapter_backend", lambda candidate, role: "patched")
    assert page.model_for_backend("primary", "patched") is page.MODELS[0]
    monkeypatch.setattr(page, "_adapter_backend", catalog._adapter_backend)
    sample = replace(catalog.MODELS[0], key="test", adapter_bindings=(("primary", "test"),))
    monkeypatch.setattr(page, "MODELS", (sample,))
    assert page.model_for_backend("primary", "test") is sample
    assert sample not in catalog.MODELS
    monkeypatch.setattr(page, "_get_eval_profile", None)
    monkeypatch.setattr(page, "current_language", lambda: "zh")
    monkeypatch.setattr(page, "_TECHNICAL_PROFILES", {"test": {"purpose": "current"}})
    assert page._technical_profile(sample) == {"purpose": "current"}


def test_legacy_parser_and_rebase_read_current_helpers(monkeypatch):
    from twobyteasr.glossary import glossary_proofread as page

    monkeypatch.setattr(page, "parse_term_entry", lambda item: {"canonical": item.upper()})
    assert page.parse_term_lines("aa,aa,bb") == [(None, "AA"), (None, "BB")]
    calls = []
    monkeypatch.setattr(page, "rebase_issue", lambda *args: calls.append(args))
    monkeypatch.setattr(page, "proposal_changes", lambda issue, text: False)
    issue = {"stale": False}
    issues = [issue]
    page.rebase_issues(issues, "古龙", "骨龙")
    assert len(calls) == 1 and calls[0][0] is issue
    assert calls[0][1:3] == ("古龙", "骨龙") and calls[0][3]
    assert not issues


def proposal(kind="term", span=(1, 3), old="古龙", new="骨龙", checked=False):
    return dict(kind=kind, span=span, original=old, replacement=new,
                checked=checked, reviewed=False, stale=False)


def test_stale_proposal_tracks_manual_edit_undo_and_redo_without_writing_the_row():
    from twobyteasr.glossary import glossary_proofread as page

    issue = proposal()
    row = dict(base="有古龙吗", issues=[issue])
    applied = page.adopt_text(row["base"], row["issues"])
    assert applied == "有骨龙吗" and row["base"] == "有古龙吗"
    page.rebase_issues(row["issues"], row["base"], applied)
    assert issue["checked"] and not issue["stale"]
    page.rebase_issues(row["issues"], applied, "手改了")
    assert issue["stale"] and not issue["checked"] and issue["anchor"] == (applied, True)
    page.rebase_issues(row["issues"], "手改了", applied)
    assert issue["checked"] and not issue["stale"] and "anchor" not in issue
    page.rebase_issues(row["issues"], applied, row["base"])
    assert not issue["checked"] and issue["span"] == (1, 3)
    page.rebase_issues(row["issues"], row["base"], applied)
    assert issue["checked"] and row["issues"] == [issue]


def test_replacing_priorities_affects_overlap_and_sorting_is_stable(monkeypatch):
    from twobyteasr.glossary import glossary_proofread as page

    first = proposal("ai", checked=True)
    second = proposal(checked=True)
    row = dict(cue_id="a", base="有古龙吗", issues=[first, second])
    monkeypatch.setattr(page, "PRIORITY", {"ai": 0, "term": 1})
    page.resolve_overlaps(row)
    assert first["checked"] and not second["checked"]
    marker = proposal("suspect", (0, 1), "有", "")
    third = proposal(new="故龙")
    fresh = [second, third, marker, dict(marker), dict(first)]
    ordered = state.ordered_proposals(row, fresh, [first], priority=page.PRIORITY)
    assert ordered == [marker, second, third, first]
    assert marker["context"] == ("", "古龙") and "context" not in first


def test_grouped_filter_counts_and_hidden_speaker_gaps():
    rows = [dict(cue_id=key, group_id=key[0], origin="", base="文字" if key[0] == "b" else "",
                 speaker_id="S", speaker=("",)) for key in ("a", "b", "b2", "c", "d", "e")]
    counts, changed, ignored = state.grouped_counts(
        rows, {"b": True, "b2": True, "e": True},
        {"b": (True, False, True), "b2": (True, True, True)}, {"d": {"ignored": True}})
    assert counts == dict(all=2, suggested=1, pending=1, changed=1)
    assert (changed, ignored) == (1, 1)
    shown, gaps = state.sorted_groups(rows, {"e": [5], "b": [1, 2]}, {"e", "b"}, [4, 0, 3],
                                      searching=True, unnamed="unknown")
    assert shown == [1, 2, 5]
    assert gaps[0]["count"] == 1
    assert gaps[2] == dict(count=2, speakers=["S"], names=["unknown"], search=True)


def test_batch_confirmation_and_row_retention_are_independent_of_widgets():
    item, merge = proposal(), proposal("merge", (3, 4), "吗", "")
    row = dict(cue_id="one", origin="有古龙吗", base="有古龙吗", issues=[item, merge])
    group = dict(state="open", reviewed=False, after="有骨龙吗", parts=[0], options=[], pending=False)
    groups = [group, dict(group, after="有古龙", parts=[1])]
    assert state.row_state(row, groups, moves_of=lambda row: ()) == (True, True, False)
    assert row["review_retained"] and state.row_summary(row, groups)[1] == 1
    assert state.batch_choices(row, groups, row["issues"], set()) == ([item], True)
    group["pending"] = True
    assert state.batch_choices(row, groups, row["issues"], {"one"}) == ([], True)
    assert row["base"] == row["origin"] and not item["checked"] and not merge["checked"]


def test_group_pair_uses_the_current_word_and_span_rules(monkeypatch):
    from twobyteasr.glossary import glossary_proofread as page

    row = dict(base="有古龙吗", issues=[proposal("ai")])
    group = dict(before=row["base"], after="有骨龙吗", parts=[0], options=[], name="", formed="")
    monkeypatch.setattr(page, "single_replacement", lambda old, new: (old, new))
    assert page.group_pair(row, group) == (row["base"], group["after"])
    monkeypatch.setattr(page, "issue_pair", lambda row, issue: issue["span"])
    assert page.group_pair(row, group) == (1, 3)
    monkeypatch.setattr(page, "text_changes", lambda *_: [])
    assert page.group_pair(row, group) is None


def test_library_order_and_combined_sources_preserve_ties():
    rows = [dict(id=i, name=name) for i, name in enumerate(("Beta", "Alpha", "ALPHA", "Zulu"))]
    assert [r["id"] for r in state.ordered_libraries(rows, {"3"})] == [3, 1, 2, 0]
    assert [r["id"] for r in rows] == [0, 1, 2, 3]
    a, b, c = ({"library": name} for name in ("A", "B", "C"))
    first = dict(provenance=dict(b, sources=[a, b]))
    second = dict(provenance=dict(c, sources=[a]))
    state.merge_sources([first, second], [0, 1], first, proposal_kinds=lambda *_: ("term", "ai"))
    assert first == dict(provenance=dict(b, sources=[a, b, c]), source_kinds=("term", "ai"))
    assert second == dict(provenance=dict(c, sources=[a]))


def test_language_and_platform_replacements_remain_local_to_the_page(monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.local_models import model_workshop as page
    from twobyteasr.providers import llm_config
    from twobyteasr.system import macos_compatibility

    monkeypatch.setitem(sys.modules, 'twobyteasr.app.ui', SimpleNamespace(ASR_API_PRESETS={}))
    monkeypatch.setattr(llm_config, 'read_asr_api_key', lambda *args: ('', ''))
    monkeypatch.setattr(page, 'translate', lambda text, language: 'local-' + language)
    monkeypatch.setattr(page, 'current_language', lambda: 'xx')
    monkeypatch.setattr(page, 'tr', lambda text, **kwargs: 'local-role')
    assert page._api_combo_label({}) == ('local-xx', False)
    assert page.model_role_line(page.MODELS[0], 'primary') == 'local-role'
    assert catalog.translate is not page.translate and catalog.tr is not page.tr
    monkeypatch.setattr(page, 'sys', SimpleNamespace(platform='darwin'))
    monkeypatch.setattr(page, 'MLX_DOWNLOAD_KEYS', frozenset({'test_local_backend'}))
    monkeypatch.setattr(macos_compatibility, 'compatibility_problem', lambda role, system: role == 'mlx')
    model = replace(page.MODELS[0], download_key='test_local_backend', platforms=())
    assert not page.model_platform_available(model)
    assert catalog.model_platform_available(model, system='darwin')
