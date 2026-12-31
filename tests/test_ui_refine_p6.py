"""Literal refinements must use only the current verified rank mask."""
from types import SimpleNamespace as NS

import pytest

from twobyteasr.projects import unified_document
from twobyteasr.projects.studio_project import StudioCue
from twobyteasr.studio import caption_list_provider as provider
from twobyteasr.timeline.caption_interval_tree import CaptionTree


@pytest.fixture
def search(monkeypatch):
    rows = [StudioCue(f"r{i}", i*10, i*10+30, f"測試第{i:05d}行") for i in range(96)]
    current = NS(tree=CaptionTree.capture(rows))
    project = NS(render_settings={"_cue_domain": "timeline"}, speakers=[])
    model = NS(project=project, text_layer="original", query="第0004",
               scope_ids=None, filter_status="all", review_anchor_id="")
    requests, checked = [], []
    owner = NS(head="initial", broken=False, _suspect=False)
    def request(op, *, text, offset, **kw):
        requests.append((op, text, offset))
        part = rows[offset:offset+provider.PAGE]
        value = sum(1 << n for n, cue in enumerate(part) if text in cue.text)
        return dict(total=len(rows), offset=offset, size=len(part), head=owner.head,
                    revision=owner.client.revision, literal_display=True, verify=[],
                    bits=value.to_bytes((len(part)+7)//8, "little").hex())

    def matches(cue):
        checked.append(cue.id)
        return model.query in cue.text
    owner.client = NS(request=request, query_epoch=1, revision=7)
    model.matches_query = matches
    monkeypatch.setattr(provider, "PAGE", 32)
    monkeypatch.setattr(provider, "published_root", lambda _: current)
    monkeypatch.setattr(unified_document, "attached", lambda _: owner)
    monkeypatch.setenv("TWOBYTE_QUERY_REFINE", "1")
    def ask():
        return provider._scan(model, current)
    assert len(ask()) == 10 and len(requests) == 3
    requests.clear()
    return NS(model=model, current=current, owner=owner, requests=requests,
              rows=rows, checked=checked, ask=ask)


@pytest.mark.parametrize("needle, ids", [("第00042行", ["r42"]), ("字第00042", []),
                                        ("第0004x", []), ("試第00049行", ["r49"])])
def test_verified_literal_subset_only_consults_its_hits(search, needle, ids):
    search.model.query = needle
    mask = search.ask()
    assert not search.requests
    assert [r.id for r in mask] == ids
    assert search.checked == [f"r{i}" for i in range(40, 50)]


@pytest.mark.parametrize("state", ["head", "epoch", "revision", "query", "anchor", "mode", "switch"])
def test_change_of_authority_or_predicate_requires_fresh_query(search, state, monkeypatch):
    m, client = search.model, search.owner.client
    m.query = "第00042行"
    if state == "head":
        search.owner.head = "other"
    elif state == "epoch":
        client.query_epoch += 1
    elif state == "revision":
        client.revision += 1
    elif state == "query":
        m.query = "第00052行"
    elif state == "anchor":
        m.review_anchor_id = "r0"
    elif state == "mode":
        m.query = "原:第00042行"
    else:
        monkeypatch.setenv("TWOBYTE_QUERY_REFINE", "0")
    mask = search.ask()
    assert len(search.requests) == 3 and not search.checked
    assert len(mask) == (2 if state == "anchor" else 1)


def test_changed_project_with_same_ids_and_revision_cannot_reuse_old_hit(search):
    search.model.project = NS(render_settings={"_cue_domain": "timeline"}, speakers=[])
    search.model.query = "第00042行"
    search.rows[42].text = "no longer a match"
    assert len(search.ask()) == 0 and len(search.requests) == 3


def test_display_reentrancy_invalidates_refined_result(search):
    search.model.query = "第00042行"
    def change(cue):
        search.owner.client.query_epoch += 1
        return True
    search.model.matches_query = change
    assert search.ask() is None
    assert not search.requests


def test_broad_hit_list_stays_on_worker(search):
    search.model.query = "測試"
    assert len(search.ask()) == len(search.rows)
    search.requests.clear()
    search.model.query = "測試第00059行"
    assert [r.id for r in search.ask()] == ["r59"]
    assert len(search.requests) == 3 and not search.checked


def test_no_match_and_review_anchor_do_not_leak_normal_rows(search):
    search.model.review_anchor_id = "r1"
    search.model.query = "impossible"
    assert [r.id for r in search.ask()] == ["r1"]
    search.requests.clear()
    search.model.query = "impossible-extended"
    assert [r.id for r in search.ask()] == ["r1"]
    assert not search.requests


@pytest.mark.parametrize("switch,expected", [("1", [40]), ("0", list(range(40, 50)))])
def test_refining_dense_hits_seeks_once_or_uses_original_reads(search, monkeypatch, switch, expected):
    monkeypatch.setenv("TWOBYTE_QUERY_RUNS", switch)
    positions = []
    original = CaptionTree.at_rank

    def observed(tree, position):
        positions.append(position)
        return original(tree, position)
    monkeypatch.setattr(CaptionTree, "at_rank", observed)
    search.model.query = "第00043行"
    answer = search.ask()
    assert answer.bits == 1 << 43 and not search.requests
    assert search.checked == [f"r{i}" for i in range(40, 50)]
    assert positions == expected


def test_refinement_keeps_sparse_gaps_and_uses_time_order(search, monkeypatch):
    monkeypatch.setenv("TWOBYTE_QUERY_RUNS", "1")
    hits = {0, 9, 10, 12, 30, 31, 32, 33, 65, 78, 79, 95}
    for i, row in enumerate(search.rows):
        row.text = ("target " if i in hits else "") + row.text
    search.owner.client.revision += 1
    search.current.tree = CaptionTree.capture(list(reversed(search.rows)))
    search.model.query = "target"
    assert len(search.ask()) == len(hits)
    search.requests.clear()
    search.model.query = "target 測試第0003"
    answer = search.ask()
    assert list(answer.ranks(0)) == [30, 31, 32, 33]
    assert search.checked == [f"r{i}" for i in sorted(hits)] and not search.requests
