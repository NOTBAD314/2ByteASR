import json
import sqlite3
from pathlib import Path

import pytest

import subtitle_core as core
from twobyteasr.glossary.multilingual_terms import card_rows, name_record, translation_state
from twobyteasr.glossary.query_index import CardIndex, PAGE, rebuild, stable_id
from twobyteasr.storage import guarded_publish


def fixture_cards():
    terms = [dict(id=f"c{i}", category="角色", categories=["角色","组"+str(i%3)],
                  names={"ja":name_record("試し"+str(i),mishearings=["前缀_"+str(i)])},candidates={})
             for i in range(137)]
    terms[0]["names"]["en"] = name_record('A"_x%',confirmed=False)
    terms[1]["candidates"]["en"] = [{"name":"candidate"}]
    ref = dict(source="未确认",target="未确认",category="来源",status="hidden",searchable="未确认")
    return [ref,*card_rows(terms)]


def test_all_filter_ids_order_conflicts_and_snapshot_pinning(tmp_path):
    rows = fixture_cards()
    db = tmp_path/"cards.sqlite"
    rebuild(db,"A","rev1","hash1",rows,137,lambda:True)
    reader = CardIndex.open(db,"A","rev1")
    reader.set_conflicts(frozenset(["試し2"]))
    assert reader.conflict_count == 1
    assert reader.db.execute("SELECT source_hash FROM revision WHERE library_id='A'").fetchone() == ("hash1",)
    assert reader.db.execute("SELECT count(*) FROM provenance").fetchone()[0] > 0
    for text in ('','试','前','缀_','前缀_1','"_x','%','未确认','a"_x%',"％"):
        for category,status,lang in [('','',''),('组1','',''),(('组1','组2'),'',''),(('组1','来源'),'','missing'),('','conflict',''),('','','pending'),('','','missing'),('','','has')]:
            view = reader.query(text,category,status,"en",lang)
            expected = []
            for row in rows:
                if text not in row["searchable"]:continue
                wanted = (category,) if isinstance(category,str) else category     # several names of one category
                if category and not set(wanted) & set(row.get("categories",[row["category"]])):continue
                if status=="conflict" and row["target"]!="試し2":continue
                if row.get("concept") and lang:
                    state = translation_state(row["concept"],"en")
                    if lang=="pending" and state not in ("pending","candidate"):continue
                    if lang=="missing" and 'en' in row['languages']:continue
                    if lang=="has" and 'en' not in row['languages']:continue
                expected.append(stable_id(row))
            assert [stable_id(view[i]) for i in range(len(view))] == expected
            assert len(view.pages)<=2
    for category in ("", "角色", "组1", "来源", ("组1", "来源")):
        for status in ("", "confirmed", "reference", "hidden", "conflict"):
            for language in ("", "pending", "missing", "has"):
                for code in ("", "en", "ja", "und"):
                    facet = reader.query("", category, status, code, language)
                    expected = reader.db.execute("SELECT count(*) FROM concept WHERE "+facet.where,facet.args).fetchone()[0]
                    assert len(facet) == expected, (category,status,language,code)
    view = reader.query()
    last = view[-1+len(view)]
    rows = rows[1:]
    rows[3]["tooltip"]="changed"
    rebuild(db,"A","rev2","hash2",rows,137,lambda:True)
    newer = CardIndex.open(db,"A","rev2")
    assert newer.info['delta']['changed']==['c3']
    assert newer.query().index_of(last["concept_id"]) == len(rows)-1
    assert view[0]["status"]=="hidden" and len(view)==138
    reader.db.close();newer.db.close()


def test_single_publication_rollback_and_external_replacement(tmp_path,monkeypatch):
    path=tmp_path/"terms.json";monkeypatch.setattr(core,"LEARNED_TERMS_PATH",str(path))
    path.write_text('{"schema":2,"games":{"A":{"game":"A","mappings":[]},"B":{"game":"B","mappings":[]}}}',"utf8")
    rows=[{"from":str(i),"to":"词"+str(i)} for i in range(100)]
    assert core.import_reviewed_mappings("A",rows)==100
    saved=path.read_bytes()
    with pytest.raises(ValueError,match="冲突"):
        core.import_reviewed_mappings("A",[{"from":"extra","to":"fresh"},{"from":"0","to":"other"}])
    assert path.read_bytes()==saved
    assert core.import_reviewed_mappings("B",[{"from":"0","to":"other"}])==1
    external=b'{"schema":2,"games":{"external":{}}}'
    real=core.atomic_write_json
    def race(dest,data):
        path.write_bytes(external)
        real(dest,data)
    monkeypatch.setattr(core,"atomic_write_json",race)
    with pytest.raises(ValueError,match="别处"):
        core.confirm_learning_candidate("A","new","valid")
    assert path.read_bytes()==external and not list(tmp_path.glob("*.tmp"))


def test_batch_conflict_cache_tracks_other_enabled_lexicons(tmp_path,monkeypatch):
    from types import SimpleNamespace
    from twobyteasr.glossary.query_index import batch_summary_key, read_batch_summary, write_batch_summary
    lexicon = tmp_path / "other.json"
    lexicon.write_text("one","utf8")
    legacy = SimpleNamespace(LEARNED_TERMS_PATH=tmp_path/"terms.json", GAME_PROFILES_PATH=tmp_path/"profiles.json",
        SCRIPT_DIR=tmp_path,load_game_profiles=lambda: {"B":{"identity":"B","lexicons":["other.json"]}},
        runtime_game_identity=str.casefold,glossary_display_name=lambda name:name)
    spec = (tmp_path/"A.sqlite","A","revision A")
    enabled = ("A","B")
    cache = batch_summary_key(legacy,spec,enabled,True,"zh")
    result = [["A","B"],{"conflicts":[{"key":"alias"}]},{"conflict_card_targets":["first"]}]
    assert read_batch_summary(cache) is None
    write_batch_summary(cache,result)
    from twobyteasr.glossary import query_index
    query_index._batch_results.clear()
    assert read_batch_summary(cache) == result
    assert read_batch_summary(batch_summary_key(legacy,spec,("A",),True,"zh")) is None
    lexicon.write_text("two","utf8")
    assert read_batch_summary(batch_summary_key(legacy,spec,enabled,True,"zh")) is None


def test_cross_page_delete_rejects_external_change_to_displayed_revision(tmp_path, monkeypatch):
    from hashlib import sha256
    from twobyteasr.glossary.multilingual_terms import delete_concepts, read_concepts
    path = tmp_path / "terms.json"
    monkeypatch.setattr(core, "LEARNED_TERMS_PATH", str(path))
    rows = [{"from":"first","to":"First","confirmed":True,"origin":"手动"}]
    path.write_text(json.dumps({"games":{"id":{"game":"Title","revision":2,"mappings":rows}}}),"utf8")
    selected = [row["id"] for row in read_concepts(core,"id")]
    assert len(selected)==1
    visible = sha256(path.read_bytes()).hexdigest()
    external = path.read_bytes() + b" "
    path.write_bytes(external)
    with pytest.raises(ValueError, match="别处"):
        delete_concepts(core,"id",selected,source_hash=visible)
    assert path.read_bytes()==external
