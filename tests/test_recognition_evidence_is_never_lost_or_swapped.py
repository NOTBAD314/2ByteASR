"""工程旁邊的「識別證據」附件（逐字時間等）：壞了要認得出來、能從別的完整存檔救回，而且絕不拿別的內容頂替。"""
import copy
import gzip
import hashlib
import inspect
import json
import os

import pytest

from twobyteasr.projects import recognition_evidence_store as store

BIG = {f"segment:{n}": {"text": f"第{n}段", "words": [{"text": "字" * 20, "start_ms": n, "end_ms": n + 1}] * 40} for n in range(120)}
OTHER = {**BIG, "segment:0": {"text": "不一樣"}}


def payload(evidence=BIG, **metadata):
    return {"project_id": "p1", "cues": [], "asr_evidence": copy.deepcopy(evidence), "generation_metadata": {"small": 1, **metadata}}


def attachments(folder):
    return sorted(path for path in folder.iterdir() if path.name.startswith("recognition_evidence.") and path.name.endswith(".gz"))


def beside(path):
    """「晚點再讀」要知道附件在哪：能從備份救回的版本收工程檔的路徑，之前的版本收資料夾。"""
    return path if "path" in inspect.signature(store.EvidenceDirectory).parameters else path.parent


@pytest.fixture
def saved(tmp_path):
    path = tmp_path / "工程.2byteproj"
    stored = store.externalize(payload(), path)
    path.write_text(json.dumps(stored), "utf-8")
    return path


def opened(path):
    return store.restore(json.loads(path.read_text("utf-8")), path)


def test_large_evidence_goes_beside_the_project_and_comes_back_exactly(saved):
    blob, = attachments(saved.parent)
    assert json.loads(saved.read_text("utf-8"))["asr_evidence"] == {} and len(saved.read_bytes()) < 2000
    assert opened(saved) == payload()
    before = blob.stat().st_mtime_ns
    store.externalize(payload(), saved)
    assert attachments(saved.parent) == [blob] and blob.stat().st_mtime_ns == before, "內容沒變就不重寫"
    store.externalize(payload(OTHER), saved)
    assert len(attachments(saved.parent)) == 2 and opened(saved) == payload(), "舊工程檔還指著舊附件，不能被蓋掉"
    small = payload({"a": 1})
    assert store.externalize(copy.deepcopy(small), saved) == small


@pytest.mark.parametrize("damage", ["cut short", "other content", "not compressed", "longer", "empty"])
def test_a_damaged_attachment_is_noticed_and_written_again_when_saving(saved, damage):
    blob, = attachments(saved.parent)
    good = blob.read_bytes()
    bad = {"cut short": good[:-20], "other content": gzip.compress(json.dumps(OTHER, ensure_ascii=False).encode()), "not compressed": b"x" * 500,
           "longer": gzip.compress(gzip.decompress(good) + b" "), "empty": b""}[damage]
    blob.write_bytes(bad)
    with pytest.raises(ValueError):
        opened(saved)
    store.externalize(payload(), saved)
    assert opened(saved) == payload()
    aside = [path for path in saved.parent.iterdir() if ".damaged-" in path.name]
    assert len(aside) == 1 and aside[0].read_bytes() == bad, "壞掉的那份留著，不直接刪"
    assert not list(saved.parent.glob(".evidence-*"))


def previous_save(saved, where, evidence=BIG):
    if where == "bak":
        copy_path = saved.with_name(saved.name + ".bak")
    else:
        copy_path = saved.parent / "backup" / f"{saved.stem}.previous{saved.suffix}"
        copy_path.parent.mkdir()
    copy_path.write_text(json.dumps(payload(evidence)), "utf-8")
    return copy_path


@pytest.mark.parametrize("where", ["bak", "previous"])
def test_a_lost_attachment_is_restored_from_another_complete_save(saved, where):
    blob, = attachments(saved.parent)
    good = blob.read_bytes()
    blob.unlink()
    previous_save(saved, where)
    assert opened(saved) == payload() and gzip.decompress(blob.read_bytes()) == gzip.decompress(good)


def test_a_similar_but_different_save_is_never_used_instead(saved):
    attachments(saved.parent)[0].unlink()
    previous_save(saved, "bak", OTHER)
    with pytest.raises(ValueError, match="缺少"):
        opened(saved)
    assert attachments(saved.parent) == []


def test_every_lost_attachment_is_looked_for_in_every_save(tmp_path):
    path = tmp_path / "工程.2byteproj"
    field = sorted(store.FIELDS)[0]
    whole = payload(**{field: copy.deepcopy(OTHER)})
    path.write_text(json.dumps(store.externalize(copy.deepcopy(whole), path)), "utf-8")
    assert len(attachments(tmp_path)) == 2
    for blob in attachments(tmp_path):
        blob.unlink()
    previous_save(path, "bak", {"a": 1}).write_text("{ broken", "utf-8")
    second = previous_save(path, "previous")  # 只有 asr_evidence
    with pytest.raises(ValueError):
        opened(path)
    second.write_text(json.dumps(whole), "utf-8")
    assert opened(path) == whole


@pytest.mark.parametrize("change", [
    {"file": "../recognition_evidence.{d}.json.gz"}, {"file": "other.json.gz"}, {"sha256": "x" * 64}, {"sha256": "{d}00"}, {"sha256": None},
    {"bytes": 0}, {"bytes": -5}, {"bytes": True}, {"bytes": "12"}, {"bytes": None}, {"file": None},
])
def test_a_reference_that_points_elsewhere_is_refused(saved, change):
    data = json.loads(saved.read_text("utf-8"))
    ref = data["recognition_evidence_files"]["fields"]["asr_evidence"]
    digest = ref["sha256"]
    ref.update({key: value.replace("{d}", digest) if isinstance(value, str) else value for key, value in change.items()})
    with pytest.raises(ValueError):
        store.field_path(saved.parent, ref)
    with pytest.raises(ValueError):
        store.restore(data, saved)


@pytest.mark.skipif(os.name == "nt", reason="Windows 建立連結需要權限")
def test_a_link_to_another_file_is_never_followed(saved, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "secret.gz"
    blob, = attachments(saved.parent)
    blob.rename(outside)
    blob.symlink_to(outside)
    kept = outside.read_bytes()
    with pytest.raises(ValueError):
        opened(saved)
    with pytest.raises(ValueError):
        store.externalize(payload(), saved)
    assert outside.read_bytes() == kept


@pytest.mark.parametrize("change", [dict(version=2), dict(fields={"unknown": 1})])
def test_a_newer_format_is_not_guessed(saved, change):
    data = json.loads(saved.read_text("utf-8"))
    ref = data["recognition_evidence_files"]["fields"]["asr_evidence"]
    data["recognition_evidence_files"].update({key: ({"unknown": ref} if key == "fields" else value) for key, value in change.items()})
    with pytest.raises(ValueError):
        store.restore(data, saved)


def test_a_rotated_project_shares_its_parents_attachments(saved):
    backup = saved.parent / "backup"
    backup.mkdir()
    rotated = backup / f"{saved.stem}.previous{saved.suffix}"
    rotated.write_bytes(saved.read_bytes())
    assert opened(rotated) == payload()
    blob, = attachments(saved.parent)
    blob.rename(backup / blob.name)
    assert opened(rotated) == payload(), "舊版本把附件放在 backup 裡，也要讀得到"


def test_attachments_move_into_place_before_the_project_does(saved, tmp_path):
    staging = tmp_path / "staging"
    staging.mkdir()
    blob, = attachments(saved.parent)
    content = blob.read_bytes()
    blob.rename(staging / blob.name)
    store.publish_staged(staging, saved)
    assert blob.read_bytes() == content and opened(saved) == payload()
    (staging / blob.name).write_bytes(b"0" * len(content))
    store.publish_staged(staging, saved)
    assert blob.read_bytes() == content, "名稱就是內容的指紋；已經有的那份不動"
    (staging / blob.name).write_bytes(content)
    blob.write_bytes(content[:-1])
    store.publish_staged(staging, saved)
    assert blob.read_bytes() == content


def test_evidence_read_later_is_checked_the_same_way(saved):
    data = json.loads(saved.read_text("utf-8"))
    refs = data["recognition_evidence_files"]["fields"]
    lazy = store.EvidenceDirectory({"small": 1}, refs, beside(saved))
    assert set(lazy) == {"small", "asr_evidence"} and len(lazy) == 2 and "asr_evidence" in lazy
    assert lazy["asr_evidence"] == BIG and lazy["asr_evidence"] is lazy["asr_evidence"]
    replaced = store.EvidenceDirectory({}, refs, beside(saved))
    replaced["asr_evidence"] = {"new": 1}
    assert replaced["asr_evidence"] == {"new": 1} and len(replaced) == 1
    removed = store.EvidenceDirectory({}, refs, beside(saved))
    del removed["asr_evidence"]
    assert "asr_evidence" not in removed and refs, "一份工程刪掉它，不影響別人手上的引用"
    attachments(saved.parent)[0].write_bytes(b"broken")
    with pytest.raises(ValueError):
        store.EvidenceDirectory({}, refs, beside(saved))["asr_evidence"]


def test_the_name_is_the_contents_fingerprint(saved):
    blob, = attachments(saved.parent)
    assert blob.name == f"recognition_evidence.{hashlib.sha256(gzip.decompress(blob.read_bytes())).hexdigest()}.json.gz"
