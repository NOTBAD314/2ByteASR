"""詞庫修正與聯網查證：只改聽起來一樣、又有根據的字；查證時絕不連到內部網路，也不會因為一個巨大的網頁卡住。"""
import socket
from types import SimpleNamespace

import pytest

import subtitle_core  # noqa: F401  載入順序
from twobyteasr.glossary import domain_terms
from twobyteasr.glossary.terminology_support import confirmed_patch_evidence, enrich_reference_bridges, suspicious_spans
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment


def row(number, text, **heard):
    segment = SpeechSegment(number, float(number), number + .9, text, .9, [])
    for name, value in heard.items():
        setattr(segment, name, value)
    return segment


def repaired(segments, words, title=""):
    with activate_runtime_context(RuntimeContext(task_language="zh"), legacy=subtitle_core):
        domain_terms.repair_with_user_glossary_terms(segments, words, title)
    return [segment.text for segment in segments]


# ---------------------------------------------------------------- 自己的詞表：同音才改，而且要有第二個根據

def test_a_name_heard_wrong_twice_is_fixed_everywhere():
    assert repaired([row(1, "露克出现了"), row(2, "快打露克"), row(3, "今天天气不错")], ["鹿克"]) == ["鹿克出现了", "快打鹿克", "今天天气不错"]


@pytest.mark.parametrize("segments, title, expected", [
    ([row(1, "快打露克")], "", "快打露克"), ([row(1, "快打露克")], "鹿克攻略", "快打鹿克"), ([row(1, "快打露克", firered_text="快打鹿克")], "", "快打鹿克"),
    ([row(1, "快打露克", qwen_asr_text="快打鹿克")], "", "快打鹿克"), ([row(1, "快打露克", firered_text="快打路克")], "", "快打露克")],
    ids=["heard once", "in the title", "another program heard it", "a third one too", "the other heard something else"])
def test_one_odd_spelling_needs_another_reason(segments, title, expected):
    assert repaired(segments, ["鹿克"], title) == [expected]


@pytest.mark.parametrize("words, text", [(["鹿克"], "露丝打了路人"), (["鹿克大王"], "露克出来 露克走了"), (["LUKE"], "路克路克"), (["鹿"], "路上"), ([], "露克露克"), (["鹿克", "露克"], "露克来了")],
                         ids=["other sound", "other length", "latin", "one letter", "no words", "both are words"])
def test_words_that_only_look_alike_are_left(words, text):
    assert repaired([row(1, text), row(2, text)], words) == [text, text]


def test_a_correct_word_is_not_touched_and_only_the_wrong_one_moves():
    assert repaired([row(1, "鹿克来了"), row(2, "露克走了"), row(3, "露克回来")], ["鹿克"]) == ["鹿克来了", "鹿克走了", "鹿克回来"]


# ---------------------------------------------------------------- 圖鑑：只挑相關的少數名字給 AI 參考

@pytest.fixture
def lexicon(monkeypatch):
    names = ["喵喵", "火神", "迪莫", "水蓝蓝", "魔力猫", "圣光迪莫", "一二三四五六七八九十一二三", "猫"]
    monkeypatch.setattr(domain_terms, "load_enabled_game_lexicon_names", lambda: (names, [("宠物", len(names), len(names))]))
    return names


def chosen(segments, *, enabled=True, **options):
    with activate_runtime_context(RuntimeContext(task_language="zh", enable_domain_terms=enabled), legacy=subtitle_core):
        return domain_terms.select_relevant_game_lexicon_terms(segments, **options)


def test_names_said_or_sounding_the_same_are_suggested(lexicon):
    found = chosen([row(1, "我的迪莫很强"), row(2, "迪莫快上"), row(3, "磨力猫", firered_text="魔力毛")])
    assert found[0] == "迪莫" and "魔力猫" in found and "水蓝蓝" not in found and "火神" not in found and "猫" not in found
    assert len(found) == len(set(found))


def test_the_most_certain_come_first_and_the_list_is_short(lexicon):
    segments = [row(1, "迪莫"), row(2, "迪莫"), row(3, "迪莫"), row(4, "喵喵"), row(5, "水兰兰")]
    full = chosen(segments)
    assert full[:2] == ["迪莫", "喵喵"] and full[2:] == ["水蓝蓝"]                                # 說過的先、次數多的先，最後才是同音
    assert chosen(segments, limit=2) == ["迪莫", "喵喵"] and chosen(segments, limit=1) == ["迪莫"]


def test_words_found_elsewhere_can_bring_a_name(lexicon):
    assert chosen([row(1, "没有名字")]) == []
    assert chosen([row(1, "没有名字")], source_candidates=[{"term": "火绅", "occurrences": 3}, "水蓝兰"]) == ["火神", "水蓝蓝"]


def test_without_a_lexicon_or_when_switched_off_there_is_nothing(lexicon, monkeypatch):
    assert chosen([row(1, "迪莫")], enabled=False) == []
    monkeypatch.setattr(domain_terms, "load_enabled_game_lexicon_names", lambda: ([], []))
    assert chosen([row(1, "迪莫")]) == []


# ---------------------------------------------------------------- 查證網址

class Page:
    def __init__(self, url="", *, status=200, headers=None, chunks=(), encoding="utf-8", peer=None, where=0):
        self.url, self.status_code, self.headers, self.encoding, self.chunks, self.closed = url, status, headers or {}, encoding, list(chunks), False
        if peer is not None:
            sock = SimpleNamespace(getpeername=lambda: (peer, 443)) if peer != "gone" else SimpleNamespace(getpeername=lambda: (_ for _ in ()).throw(OSError("closed")))
            if where == 0:
                self.raw = SimpleNamespace(_connection=SimpleNamespace(sock=sock))
            elif where == 1:
                self.raw = SimpleNamespace(_connection=SimpleNamespace(sock=None), connection=SimpleNamespace(sock=sock))
            else:
                self.raw = SimpleNamespace(_fp=SimpleNamespace(fp=SimpleNamespace(raw=SimpleNamespace(_sock=sock))))

    def iter_content(self, **_options):
        yield from self.chunks

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError("HTTP error")

    def close(self):
        self.closed = True


class Web:
    def __init__(self, pages):
        self.pages, self.asked, self.given = pages, [], []

    def get(self, url, **options):
        self.asked.append(url)
        assert options["allow_redirects"] is False and options["proxies"] == {"http": None, "https": None}
        self.given.append(self.pages[url])
        return self.pages[url]


ADDRESSES = {"public.example": "93.184.216.34", "other.example": "93.184.216.35", "inside.example": "192.168.1.5", "local.example": "127.0.0.1", "meta.example": "169.254.169.254"}


@pytest.fixture(autouse=True)
def names(monkeypatch):
    def look_up(host, port, *_args, **_options):
        if host not in ADDRESSES and not host[:1].isdigit():
            raise OSError("no such host")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ADDRESSES.get(host, host), port))]
    monkeypatch.setattr(domain_terms.socket, "getaddrinfo", look_up)


def check(pages, *urls, word="圣光迪莫", **options):
    web = Web(pages)
    return domain_terms.verify_term_source_urls(word, urls or list(pages), web, **options), web


FOUND = ["图鉴：圣光".encode("utf-8"), b"", "迪莫，光系。".encode("utf-8")]


@pytest.mark.parametrize("url", ["http://public.example/a", "https://inside.example/a", "https://local.example/a", "https://meta.example/latest", "https://10.0.0.8/a", "https://user:pw@public.example/a", "https://public.example/a#x",
                                 "https://nowhere.example/a", "file:///etc/passwd", "https://", "ftp://public.example/a"])
def test_unsafe_addresses_are_never_opened(url):
    found, web = check({}, url)
    assert found == [] and web.asked == []


def test_a_word_that_is_really_on_the_page_counts():
    page = Page(chunks=FOUND)
    found, web = check({"https://public.example/a": page})
    assert found == ["https://public.example/a"] and page.closed
    assert check({"https://public.example/a": Page(chunks=["别的内容".encode()])})[0] == []
    assert check({"https://public.example/a": Page(status=404, chunks=FOUND)})[0] == []
    assert check({"https://public.example/a": Page(chunks=["图鉴：圣光迪莫".encode("gbk")], encoding="gbk")})[0] == ["https://public.example/a"]
    assert check({"https://public.example/a": Page(chunks=FOUND)}, word="。")[0] == []


@pytest.mark.parametrize("where", [0, 1, 2])
@pytest.mark.parametrize("peer, fine", [("93.184.216.34", True), ("127.0.0.1", False), ("10.1.2.3", False), ("::1", False), ("gone", False)])
def test_a_name_that_leads_inside_after_all_is_refused(where, peer, fine):
    """查名字時是外面的位址，真的連上時卻是內部的。"""
    page = Page(chunks=FOUND, peer=peer, where=where)
    assert check({"https://public.example/a": page})[0] == (["https://public.example/a"] if fine else []) and page.closed


def test_a_page_that_moved_is_followed_a_few_times():
    pages = {"https://public.example/1": Page(status=302, headers={"Location": "/2"}), "https://public.example/2": Page(status=308, headers={"Location": "https://other.example/3"}), "https://other.example/3": Page(chunks=FOUND)}
    found, web = check(pages, "https://public.example/1")
    assert found == ["https://other.example/3"] and web.asked == list(pages) and all(page.closed for page in web.given)
    ring = {"https://public.example/1": Page(status=301, headers={"Location": "/1"})}
    found, web = check(ring)
    assert found == [] and len(web.asked) == 4
    for target in ("https://inside.example/x", "http://public.example/x", ""):
        found, web = check({"https://public.example/1": Page(status=302, headers={"Location": target})})
        assert found == [] and len(web.asked) == 1


def test_a_huge_page_is_not_read_to_the_end():
    read = []

    def endless():
        for number in range(1000):
            read.append(number)
            yield b"x" * 100_000
    page = Page()
    page.chunks = endless()
    assert check({"https://public.example/a": page})[0] == [] and len(read) <= 17 and page.closed
    limit = 1_500_000
    just = "圣光迪莫".encode() + b"x" * (limit - 12)
    assert len(just) == limit and check({"https://public.example/a": Page(chunks=[just], headers={"Content-Length": str(limit)})})[0]
    for size in (str(limit + 1), "a lot"):
        assert check({"https://public.example/a": Page(chunks=FOUND, headers={"Content-Length": size})})[0] == []


def test_two_sources_are_enough_and_at_most_five_are_tried():
    pages = {f"https://public.example/{number}": Page(chunks=FOUND) for number in range(6)}
    found, web = check(pages)
    assert found == list(pages)[:2] == web.asked
    none = {f"https://public.example/{number}": Page(chunks=[b"nothing"]) for number in range(8)}
    assert len(check(none)[1].asked) == 5
    broken = {"https://public.example/0": Page(status=500), "https://public.example/1": Page(chunks=FOUND)}
    assert check(broken)[0] == ["https://public.example/1"]


def test_stopping_the_task_stops_the_search():
    pages = {f"https://public.example/{number}": Page(chunks=FOUND) for number in range(3)}
    assert check(pages, cancel_check=lambda: True)[1].asked == []
    from twobyteasr.providers.ai_providers import AIProviderError
    budget = SimpleNamespace(remaining_seconds=lambda: 5.0, expired=False, deadline_monotonic=float("inf"))
    assert check(pages, budget=budget)[0] == list(pages)[:2]
    with pytest.raises(AIProviderError) as stopped:
        check(pages, budget=budget, cancel_check=lambda: True)
    assert stopped.value.category == "cancelled"
    late = SimpleNamespace(remaining_seconds=lambda: 0.0, expired=True, deadline_monotonic=0.0)
    with pytest.raises(AIProviderError) as stopped:
        check(pages, budget=late)
    assert stopped.value.category == "total_timeout"


@pytest.mark.parametrize("provider, transport, url, fine", [
    ("bailian", "api", "", True), ("deepseek", "api", "https://api.deepseek.com/v1", True), ("deepseek", "api", "https://relay.example/v1", False), ("openai", "api", "", False),
    ("bailian", "claude_cli", "", False), ("x", "grok_cli", "", True), ("x", "antigravity_cli", "", True)])
def test_only_services_that_really_search_may_check_words(provider, transport, url, fine):
    assert domain_terms.transport_can_search(provider, transport, url) is fine


# ---------------------------------------------------------------- 玩家 ID：同一句的另一套辨識聽到接近的，才有資格提出修改

def roster(name="Stew", heard="stw", cue=1, **more):
    return {"canonical": name, "candidate_id": "p1", "status": "confirmed", "entity_types": ["player"], "aliases": (), "matches": [dict(cue_id=cue, asr_source="moss_text", heard=heard, score=.9)], **more}


def bridge(primary, other, *more, rows=None):
    rows = rows or [roster()]
    segments = [row(1, primary, moss_text=other), *more]
    enrich_reference_bridges(rows, segments)
    return rows, segments


def allowed(rows, segment, source="stu", target="Stew", basis="glossary+context"):
    return confirmed_patch_evidence(source, target, basis, rows, segment.segment_id, segment.text)


def test_a_misheard_player_can_be_corrected_with_a_witness():
    rows, segments = bridge("stu点掉了一个", "stw点掉了一个")
    found = allowed(rows, segments[0])
    assert found["rule_id"] == "confirmed_id_reference_bridge" and found["source_token"] == "stu" and found["acoustic_verified"] is False
    assert allowed(rows, segments[0], basis="glossary") is None and allowed(rows, segments[0], basis="context") is None
    assert allowed([{**rows[0], "ambiguous": True}], segments[0]) is None and allowed([{**rows[0], "status": "candidate"}], segments[0]) is None
    assert allowed([rows[0], roster("stu")], segments[0]) is None                                 # 真的有一個人叫 stu


@pytest.mark.parametrize("primary, other", [("stu点掉了一个", "stw打中了两个"), ("stu点掉了一个", "点掉了一个"), ("abu点掉了一个", "stw点掉了一个"), ("stu点掉了一个", "stw点掉了stw"), ("stuuuu点掉了一个", "stw点掉了一个")],
                         ids=["another sentence", "nobody", "another start", "twice", "too different"])
def test_a_weak_witness_is_not_enough(primary, other):
    rows, segments = bridge(primary, other)
    assert allowed(rows, segments[0], source=primary.split("点")[0]) is None


def test_the_same_mistake_nearby_needs_its_own_support():
    near, far, against = row(5, "stu也过来了", firered_text="stew也过来了"), row(40, "stu也过来了", firered_text="stew也过来了"), row(6, "stu也过来了", firered_text="panda也过来了")
    alone, english = row(7, "stu也过来了"), row(8, "stu is here", firered_text="stew is here")
    rows, _ = bridge("stu点掉了一个", "stw点掉了一个", near, far, against, alone, english)
    assert allowed(rows, near)["rule_id"] == "confirmed_id_batch_entity_bridge"
    assert [allowed(rows, segment) for segment in (far, against, alone, english)] == [None] * 4


def test_a_confirmed_other_spelling_is_enough():
    rows = [roster(aliases=("斯图",))]
    assert allowed(rows, row(9, "斯图来了"), source="斯图")["rule_id"] == "confirmed_exact_alias"
    assert allowed(rows, row(9, "他来了"), source="斯图") is None


# ---------------------------------------------------------------- 交給 AI 檢查的位置

def test_every_doubtful_place_is_listed_once_with_its_reasons():
    segments = [row(1, "stu交出了大招"), row(2, "快看ab打人交出")]
    wrong = dict(asr_source="text", method="phonetic", heard="stu", cue_id=1, start=0, end=3)
    rows = [roster(matches=[wrong, dict(wrong), {**wrong, "method": "reference_bridge"}, {**wrong, "method": "exact", "start": 5, "end": 7}, {**wrong, "asr_source": "moss_text", "start": 1, "end": 2},
                            {**wrong, "cue_id": 99}, {**wrong, "start": None}, {**wrong, "method": "exact", "matched_alias": "x", "start": 0, "end": 4}])]
    gaps = [dict(cue_id=1, surface="大招", spans=[[6, 8]]), dict(cue_id=2, surface="AB")]
    found = {(item["cue_id"], item["start"], item["end"]): item for item in suspicious_spans(segments, rows, gaps)}
    assert sorted(found) == [(1, 0, 3), (1, 0, 4), (1, 6, 8), (2, 2, 4)]
    assert found[1, 0, 3]["reasons"] == ["phonetic", "reference_bridge"] and found[1, 0, 3]["candidate_ids"] == ["p1"] and found[1, 0, 3]["entity_role"] == "player"
    assert found[1, 6, 8]["reasons"] == ["no_recalled_candidate", "action_object_may_be_misheard"] and found[1, 6, 8]["surface"] == "大招"
    assert found[2, 2, 4]["surface"] == "ab" and found[2, 2, 4]["suspect_id"] == "s2:2:4"
