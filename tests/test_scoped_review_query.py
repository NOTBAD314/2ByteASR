"""Scoped review search uses the real document service when available."""

from tests.test_p8_core import desk
from twobyteasr.studio import caption_list_provider as provider
from twobyteasr.studio.published_caption_edit import FilteredRoot
from twobyteasr.studio.unified_caption_lock import toggle


def rows(model):
    return [model.record_at(i).id for i in range(model.rowCount())]


def test_scoped_search_matches_review_fallback(desk, monkeypatch):
    model = desk.cue_model
    calls = []
    client = desk.core.client
    request = client.request

    def observed(op, **fields):
        if op == "studio_list_query":
            calls.append((fields["head"], fields["offset"]))
        return request(op, **fields)

    monkeypatch.setattr(client, "request", observed)
    monkeypatch.delenv("TWOBYTE_LIST_QUERY", raising=False)
    model.set_scope_ids(["b", "missing", "b"])
    model.set_query("原:甲")
    assert calls == [(desk.core.head, 0)]
    assert isinstance(model._filtered_root, provider.QueryRoot)
    assert rows(model) == []
    model.move_review_anchor("a")
    assert rows(model) == []
    model.move_review_anchor("b")
    assert rows(model) == ["b"]
    model.move_review_anchor("")
    assert rows(model) == []
    model.set_scope_ids(["a"])
    assert rows(model) == ["a"] and len(calls) == 1
    model.set_scope_ids(None)
    assert rows(model) == ["a"] and len(calls) == 1
    assert model._review_membership is None

    for ids in ((), ("a",), ("b",), ("b", "a"), ("missing",)):
        model.set_scope_ids(ids)
        for term in ("原:乙", "譯:blue", "@Narrator", "跨:乙丙", "no match"):
            model.set_query(term)
            got = rows(model)
            with monkeypatch.context() as local:
                local.setenv("TWOBYTE_LIST_QUERY", "0")
                model.refresh()
                assert isinstance(model._filtered_root, FilteredRoot)
                assert rows(model) == got
    assert client.revision == 0


def test_scoped_stale_page_and_worker_timeout(desk, monkeypatch):
    model = desk.cue_model
    model.set_scope_ids(["b"])
    client = desk.core.client
    request = client.request
    root = provider.published_root(desk.project)
    model.query = "原:甲"

    def switch(op, **fields):
        reply = request(op, **fields)
        model.scope_ids = ("a",)
        return reply

    with monkeypatch.context() as m:
        m.setattr(client, "request", switch)
        assert provider._visible_mask(model, root) is None
        assert not model._query_results

    def timeout(*args, **kwargs):
        raise TimeoutError

    monkeypatch.setattr(client, "request", timeout)
    model.refresh()
    assert rows(model) == ["a"] and isinstance(model._filtered_root, FilteredRoot)


def test_lock_checkout_and_scope_rebind(desk):
    model, client = desk.cue_model, desk.core.client
    model.set_scope_ids(["b", "a"])
    model.set_query("原:甲")
    assert rows(model) == ["a"]
    toggle(desk.timeline, {"S00"}, locked=False)
    before = client.revision, desk.core.head, desk.undo_stack.index()
    desk.controller.split_at("a", 1500, require_measured=True)
    assert before == (client.revision, desk.core.head, desk.undo_stack.index())
    assert rows(model) == ["a"]
    desk.undo_stack.undo()
    desk.controller.split_at("a", 1500, require_measured=True)
    desk.publish()
    doc = desk.snapshot()
    child, = [row["id"] for row in doc["cues"] if row["id"] not in ("a", "b")]
    model.set_scope_ids(["a", "b"])
    model.set_query("原:乙")
    assert rows(model) == []
    model.include_review_split("a", child)
    model.refresh()
    assert rows(model) == [child]
    desk.undo_stack.undo()
    desk.publish()
    assert rows(model) == ["a"] and model.record_at(0).text == "甲乙"
    desk.undo_stack.redo()
    desk.publish()
    assert rows(model) == [child]
    assert client.revision == before[0] + 4


def test_scope_replacement_before_anchor_move(desk):
    model = desk.cue_model
    model.set_scope_ids(("b",))
    model.set_query("原:甲")
    assert rows(model) == []
    model.include_review_split("b", "a")
    model.move_review_anchor("a")
    assert rows(model) == ["a"]
    model.forget_review_split({"a"})
    model.move_review_anchor("")
    assert rows(model) == []
    model.set_scope_ids(())
    model.set_query("原:丙")
    assert rows(model) == []


def test_sparse_review_does_not_visit_unselected_rows(monkeypatch):
    from types import SimpleNamespace as NS
    from tests.test_caption_list_provider import tree
    source = tree(1025)
    root = NS(tree=source)
    model = NS(scope_ids=("k947", "k3", "missing"))
    full = provider.RankMask(source, (1 << len(source)) - 1)
    monkeypatch.setattr(provider, "_scan", lambda m, r, *, scope: full)

    def forbidden(*args):
        raise AssertionError("sparse scope cannot walk all records")

    monkeypatch.setattr(type(source), "query_range", forbidden)
    result = provider._visible_mask(model, root)
    assert list(result.ranks(0)) == [3, 947]
    monkeypatch.setattr(type(source), "row_number", forbidden)
    assert provider._visible_mask(model, root).bits == result.bits


def test_restore_filter_publishes_once_and_drops_membership(desk):
    model = desk.cue_model
    model.set_scope_ids(["a"])
    model.set_query("original")
    model.move_review_anchor("a")
    seen = []
    model.modelReset.connect(lambda: seen.append((model.scope_ids, model.query, rows(model))))
    model.restore_review_filter("all", "blue")
    assert seen == [(None, "blue", ["b"])]
    assert model._review_membership is None and not model.review_anchor_id
    model.set_query("")
    assert rows(model) == ["a", "b"]
