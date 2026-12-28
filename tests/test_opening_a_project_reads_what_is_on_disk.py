"""打開工程：讀到的永遠是磁碟上現在的內容；大檔、小檔、背景讀取、記憶體裡留著的那份，結果都一樣。"""
import json
import math
import os
import random
import threading
import time
from types import SimpleNamespace

import pytest

from twobyteasr.projects import frozen_json_text as text
from twobyteasr.projects import project_read_cache as cache
from twobyteasr.projects.studio_revisions import FrozenBlob, FrozenMap, freeze_json


@pytest.fixture(autouse=True)
def empty():
    cache.clear()
    yield
    cache.clear()


def write(path, value):
    path.write_text(value if isinstance(value, str) else json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return path


# ---------------------------------------------------------------- 讀檔

AWKWARD = ['{"n": 12345678901234567890123, "list": [-9223372036854775809, 18446744073709551616]}', '{"a": 1, "a": 2}', '{"x": NaN, "y": [Infinity, -Infinity]}',
           '{"t": "\\ud83d\\ude00 \\ud83d \\u0000 字"}', '{"f": [1e400, 1E-400, 0.1, -0.0, 1.0, 1e16, 5e-324]}', '{}', '{"asr_evidence": {}}', '\ufeff{"a": 1}',
           '{"asr_evidence": {"b": {"z": [1, [2, {"k": null}]]}, "a": []}, "cues": [[], {}, 0, "", null, false], "one": 3}']


@pytest.mark.parametrize("raw", AWKWARD)
def test_the_quick_reader_reads_the_same_as_the_ordinary_one(tmp_path, raw):
    path = tmp_path / "p.2byteproj"
    path.write_bytes(raw.encode("utf-8"))
    wanted = json.loads(path.read_bytes())
    frozen, _ = cache.parse_document(path)
    quick = cache._thaw(frozen)
    assert repr(quick) == repr(wanted) and list(quick) == list(wanted)
    assert repr(cache.read_payload(path)) == repr(wanted) == repr(cache.read_payload(path))


def test_a_very_large_project_reads_the_same_and_hands_over_its_evidence(tmp_path):
    value = {"asr_evidence": {f"segment:{n}": {"text": "聽到的話" * 40, "words": [{"start_ms": n * 7 + k, "score": k / 7} for k in range(20)]} for n in range(4000)},
             "cues": [{"id": f"c{n}", "text": f"第{n}句"} for n in range(300)], "name": "長錄影", "count": 3}
    path = write(tmp_path / "big.2byteproj", value)
    assert path.stat().st_size > 4 * 1024 * 1024
    for _ in range(2):                                   # 第一次從磁碟，第二次用留著的那份
        rows = {}
        found = cache.read_payload(path, evidence_rows=rows)
        assert found == value and list(found["asr_evidence"]) == list(value["asr_evidence"])
        assert rows.keys() == value["asr_evidence"].keys()
        assert all(rows[key][0] is found["asr_evidence"][key] for key in rows)
    cut = write(tmp_path / "cut.2byteproj", path.read_text(encoding="utf-8")[:-1])
    with pytest.raises(ValueError):
        cache.read_payload(cut)
    assert cache.stats()["inflight"] == 0


def test_a_changed_file_is_read_again_and_a_kept_copy_is_never_shared(tmp_path):
    path = write(tmp_path / "p.2byteproj", {"cues": [{"id": "a", "text": "第一版"}]})
    first, second = cache.read_payload(path), cache.read_payload(path)
    first["cues"][0]["text"] = "還沒存檔的修改"
    assert second["cues"][0]["text"] == cache.read_payload(path)["cues"][0]["text"] == "第一版"
    kept = path.stat()
    replacement = write(tmp_path / "new", {"cues": [{"id": "a", "text": "第二版"}]})     # 大小、時間都一樣，只是換了一個檔
    os.utime(replacement, ns=(kept.st_atime_ns, kept.st_mtime_ns))
    os.replace(replacement, path)
    assert path.stat().st_size == kept.st_size and path.stat().st_mtime_ns == kept.st_mtime_ns
    assert cache.read_payload(path)["cues"][0]["text"] == "第二版"
    assert cache.stats()["entries"] == 1                                                    # 舊的那份已經丟掉


def test_a_file_replaced_while_reading_is_not_mixed(tmp_path, monkeypatch):
    path = write(tmp_path / "p.2byteproj", {"name": "舊"})
    freeze = cache._freeze

    def slow(payload, **options):
        write(path, {"name": "新的內容"})
        return freeze(payload, **options)
    monkeypatch.setattr(cache, "_freeze", slow)
    with pytest.raises(OSError):
        cache.read_payload(path)
    monkeypatch.undo()
    assert cache.read_payload(path) == {"name": "新的內容"}


@pytest.mark.parametrize("raw", ["[1, 2]", "3", '"text"', "", "{", "null"])
def test_something_that_is_not_a_project_is_refused_and_can_be_tried_again(tmp_path, raw):
    path = write(tmp_path / "p.2byteproj", raw)
    with pytest.raises((ValueError, AttributeError)):
        cache.read_payload(path)
    write(path, {"name": "修好了"})
    assert cache.read_payload(path) == {"name": "修好了"}


def test_many_readers_at_once_all_get_the_whole_project(tmp_path):
    value = {"cues": [{"id": f"c{n}"} for n in range(500)]}
    path, found = write(tmp_path / "p.2byteproj", value), []
    before = cache.stats()["reads"]
    workers = [threading.Thread(target=lambda: found.append(cache.read_payload(path))) for _ in range(12)]
    [worker.start() for worker in workers]
    [worker.join(30) for worker in workers]
    assert found == [value] * 12 and len({id(one) for one in found}) == 12
    assert cache.stats()["reads"] - before <= 12 and cache.stats()["inflight"] == 0


def test_memory_kept_for_reopening_stays_within_its_limit(tmp_path, monkeypatch):
    paths = [write(tmp_path / f"{n}.2byteproj", {"name": "x" * 1000, "n": n}) for n in range(4)]
    monkeypatch.setattr(cache, "budget", lambda: 10 ** 9)
    cache.read_payload(paths[0])
    one = cache.stats()["bytes"]
    assert one > 1000
    monkeypatch.setattr(cache, "budget", lambda: one * 3 + 100)
    for path in paths[1:3]:
        cache.read_payload(path)
    cache.read_payload(paths[0])                                 # 剛用過的留下，最久沒用的先丟
    cache.read_payload(paths[3])
    assert [os.path.basename(key[0]) for key in cache._entries] == ["2.2byteproj", "0.2byteproj", "3.2byteproj"]
    assert cache.stats()["bytes"] == sum(size for _, size in cache._entries.values()) <= one * 3 + 100
    monkeypatch.setattr(cache, "budget", lambda: one + 50)
    cache.trim()
    assert len(cache._entries) == 1 and cache.stats()["bytes"] == sum(size for _, size in cache._entries.values())
    cache.release_open_bytes(paths[3])
    assert cache.stats()["bytes"] == 0 == cache.stats()["entries"]
    monkeypatch.setattr(cache, "budget", lambda: 0)
    assert cache.read_payload(paths[1])["n"] == 1 and cache.stats()["entries"] == 0


# ---------------------------------------------------------------- 剛關掉的工程

def closed(path, **runtime):
    return SimpleNamespace(project_id="p", _studio_state_runtime=SimpleNamespace(**dict(dict(has_subscribers=False, _active=None, revision=5), **runtime)), _studio_disk_version=cache.identity(path))


def test_a_project_just_closed_opens_again_once_and_only_if_nobody_changed_it(tmp_path, monkeypatch):
    path = write(tmp_path / "p.2byteproj", {"name": "一"})
    project, store = closed(path), object()
    cache.park(path, project, store, "checked")
    assert cache.take(path) is project and project._prepared_open == ("p", 5, "checked", 0, store)
    assert cache.take(path) is None                              # 只能有一個人拿走
    cache.park(path, project, store, "checked")
    write(path, {"name": "別的程式改過"})
    assert cache.take(path) is None
    cache.park(path, project, store, "checked")                 # 手上這份已經不是磁碟上的版本
    assert cache.take(path) is None
    for busy in (closed(path, has_subscribers=True), closed(path, _active=object())):
        cache.park(path, busy, store, "checked")
        assert cache.take(path) is None


def test_a_closed_project_is_let_go_after_a_while(tmp_path, monkeypatch):
    path = write(tmp_path / "p.2byteproj", {"name": "一"})
    now = [1000.0]
    monkeypatch.setattr(cache, "time", SimpleNamespace(monotonic=lambda: now[0], perf_counter=time.perf_counter, sleep=time.sleep))
    for wait, there in ((cache.PARK_SECONDS - 1, True), (cache.PARK_SECONDS, False)):
        for collect in (False, True):
            project = closed(path)
            cache.park(path, project, object(), "")
            now[0] += wait
            if collect:
                cache.trim()
                assert cache.stats()["parked"] == there
            assert (cache.take(path) is project) is there


# ---------------------------------------------------------------- 寫檔用的文字

def value(pick, depth=0):
    kind = pick.randrange(9 if depth < 4 else 6)
    if kind < 6:
        return pick.choice([None, True, False, 0, -7, 10 ** 25, 0.1, -0.0, 1e300, math.inf, "", "字幕", 'a"b\\\n\t\u2028', "\U0001f600", "x" * 20])
    if kind < 7:
        return [value(pick, depth + 1) for _ in range(pick.randrange(4))]
    return {pick.choice(["a", "b", "名字", "z\n", "studio", "1"]) + str(pick.randrange(3)): value(pick, depth + 1) for _ in range(pick.randrange(5))}


@pytest.mark.parametrize("seed", range(8))
def test_the_quick_writer_writes_exactly_the_same_text(seed):
    pick = random.Random(seed)
    for _ in range(40):
        document = {name: value(pick) for name in "abcdef"}
        document["f"] = {"k": value(pick), "deep": {"er": value(pick)}}
        frozen = freeze_json(document)
        compact, formal = text.FrozenTextCache(), text.FrozenTextCache(text.pretty)
        for _again in range(2):                              # 第二次用記得的文字
            assert "".join(text.frozen_part(frozen, compact)) == json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            parts = {key: item for key, item in frozen.items if isinstance(item, FrozenMap)}
            assert "".join(text.pretty_document_pieces(document, parts, formal)) == json.dumps(document, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
            compact.finish()
            formal.finish()
        import marshal
        blob = FrozenBlob(marshal.dumps(document, 2))
        assert "".join(text.frozen_part(blob, compact)) == json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        without = {key: item for key, item in document.items() if key not in ("a", "f")}
        for source in (blob, frozen):
            assert json.loads("".join(text.frozen_part(source, compact, skip=("a", "f")))) == json.loads(json.dumps(without))


def test_an_empty_or_tuple_value_is_written_like_the_ordinary_way():
    cached = text.FrozenTextCache()
    assert "".join(text.frozen_part(freeze_json([1, {"a": []}, "字"]), cached)) == '[1,{"a":[]},"字"]'
    assert "".join(text.frozen_part(freeze_json([]), cached)) == "[]" and "".join(text.frozen_part(freeze_json({}), cached)) == "{}"
    assert "".join(text.frozen_part(freeze_json({"a": 1}), cached, skip=("a",))) == "{}"
    assert "".join(text.frozen_part(7, cached)) == "7"
