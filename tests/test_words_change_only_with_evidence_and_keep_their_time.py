"""校對、詞庫與網路名字：沒有根據就不改；改了以後，每個字仍然對著原來說它的時間；粘貼的資料與私人改寫不會被誤收。"""
import ipaddress

import pytest

import subtitle_core  # noqa: F401  產品的載入順序：先它，再其他模組
from twobyteasr.glossary import domain_terms, glossary_learning, smart_glossary, terminology, terminology_support
from twobyteasr.recognition.run_context import RuntimeContext, activate_runtime_context
from twobyteasr.recognition.transcript_data import SpeechSegment, WordUnit
from twobyteasr.subtitle_rules import correction_safety as safety


def row(number, text, words=(), **heard):
    segment = SpeechSegment(number, float(number), number + .9, text, .9, list(words))
    for name, value in heard.items():
        setattr(segment, name, value)
    return segment


def rows(*texts):
    return [row(number, text) for number, text in enumerate(texts, 1)]


def correct(text, *edits, heard=None, sources=("firered", "review"), language="zh", **options):
    evidence, decisions = [(family, heard) for family in sources] if heard else [], []
    with activate_runtime_context(RuntimeContext(task_language=language), legacy=subtitle_core):
        result, applied = safety.apply_correction_edits(text, [value for _, value in evidence], [dict(zip(("from", "to"), one[:2]), **(one[2] if len(one) > 2 else {})) for one in edits],
                                                        independent_sources=evidence, decisions=decisions, **options)
    return result, [(one["from"], one["to"]) for one in applied], [one["rule_id"] for one in decisions]


# ---------------------------------------------------------------- 校對：要有根據

def test_a_place_that_was_already_changed_is_not_changed_again():
    """第一個建議沒有寫位置就改掉了；第二個照原稿的位置再改同一處，那裡已經不是它要改的字。"""
    assert correct("今天去打进曲关卡", ("进曲", "禁区"), ("进曲", "进取", dict(start=4, end=6)), heard="今天去打禁区关卡进取") == (
        "今天去打禁区关卡", [("进曲", "禁区")], ["stale_original_span"])


@pytest.mark.parametrize("change", ["三十丑", "三十冲"])
def test_the_word_that_counts_the_pulls_stays(change):
    """數字沒變，但「抽」不見了：兩套都這樣聽也不能改。"""
    text = "今天一共三十抽真的很多"
    result, applied, reasons = correct(text, ("三十抽", change), heard=text.replace("三十抽", change))
    assert (result, applied) == (text, []) and reasons == ["quantity_unit_removed"]


@pytest.mark.parametrize("sources, expected", [(("firered",), "他说没问题的呀"), (("firered", "firered"), "他说没问题的呀"), (("firered", "review"), "他说没文体的呀")])
def test_an_everyday_phrase_gives_way_only_to_two_witnesses(sources, expected):
    assert correct("他说没问题的呀", ("没问题", "没文体"), heard="他说没文体的呀", sources=sources)[0] == expected


def test_a_name_from_the_whole_film_is_changed_only_by_the_film_wide_vote():
    text, change, heard = "我的专武很强", ("专武", "专五"), "我的专五很强"
    assert correct(text, change, heard=heard, protected_domain_terms=["专武"]) == (text, [], ["protected_domain_term"])
    assert correct(text, change, heard=heard, protected_domain_terms=["专武"], approved_global_mappings=[{"from": "专武", "to": "专五"}])[0] == heard
    assert correct(text, change, heard=heard)[0] == heard


def test_another_spelling_is_replaced_unless_it_is_a_checked_name_itself():
    known = [dict(canonical="禁区", status="confirmed", aliases=["专区"], sources=[], matches=[])]
    options = dict(contextual_term_candidates=known, protected_domain_terms=["专区"])
    change = ("专区", "禁区", dict(basis="glossary context"))
    assert correct("今天去打专区关卡", change, verified_terms=[], **options)[0] == "今天去打禁区关卡"
    assert correct("今天去打专区关卡", change, verified_terms=["专区"], **options) == ("今天去打专区关卡", [], ["protected_domain_term"])


def test_the_same_japanese_word_in_other_letters_is_no_mistake():
    """片假名與平假名同音：不改，而且要記成「不用改」，不是「被拒絕」。"""
    assert correct("カナを書く", ("カナ", "かな"), language="ja") == ("カナを書く", [], ["equivalent_kana_notation"])


@pytest.mark.parametrize("left, right, same", [("我们四点", "我们十点", True), ("今天去禁区", "今天去进去", True), ("我们四点", "我们四十点", False), ("大家好", "再见了", False)],
                         ids=["one sound apart", "the same sound", "one word more", "other words"])
def test_two_transcripts_may_differ_by_a_sound_but_not_by_a_word(left, right, same):
    assert safety.reference_differences_are_compatible(left, right) is same


@pytest.mark.parametrize("firered, qwen, primary, expected", [
    ("今天去打禁区。", "今天去打禁区", "今天去打进曲", "今天去打禁区。"), ("今天去打禁区", "今天去打近区", "今天去打进曲", None), ("今天去打禁区", "今天去打禁区", "今天去打禁区", None),
    ("", "今天去打禁区", "今天去打进曲", None), ("今天去打禁区", "", "今天去打进曲", None), ("", "", "今天去打进曲", None)],
    ids=["both hear it", "they disagree", "nothing to change", "one is silent", "the other is silent", "both silent"])
def test_two_others_hearing_the_same_is_worth_a_hint(firered, qwen, primary, expected):
    hint = safety.build_strong_reference_consensus_hint(row(1, primary, firered_text=firered, qwen_asr_text=qwen))
    assert (hint and hint["candidate"]) == expected


@pytest.mark.parametrize("text, words, expected", [
    ("我们去打雷店将军吧", ["雷电将军", "胡桃"], ["雷电将军"]), ("今天抽胡陶好不好", ["胡桃", "", "，。"], ["胡桃"]), ("抽纳西打", ["纳西妲"], ["纳西妲"]), ("纳西", ["纳西妲"], ["纳西妲"]),
    ("今天天气不错", ["雷电将军", "胡桃"], []), ("", ["胡桃"], [])], ids=["inside a line", "empty words", "at the end", "one letter short", "nothing alike", "silence"])
def test_names_that_sound_like_the_line_are_offered(text, words, expected):
    assert safety.nearby_glossary_candidates(text, words) == expected


def test_a_witness_may_spell_the_same_sound_in_another_way():
    count = safety.broad_consensus_support_count
    assert count("禁区关卡很难", ["进去关卡很难", "今天天气不错", "", "禁区关卡很难"]) == 2
    assert count("禁区关卡很难", []) == count("禁区关卡很难", None) == count("", ["禁区关卡很难"]) == 0


def test_a_whole_new_sentence_is_reduced_to_the_part_that_sounds_the_same():
    assert [(one["from"], one["to"]) for one in safety.decompose_broad_edit("我觉得这个很好玩", "完全不同的一句话", "x")] == [("玩", "完")]
    assert safety.decompose_broad_edit("你好", "再见吧", "x") == []


# ---------------------------------------------------------------- 名字換了，時間還在原來的字上

SPOKEN = [WordUnit(0, 1, "今", .9), WordUnit(1, 2, "天", .8), WordUnit(2, 3, "来", .9), WordUnit(3, 4, "了", .9)]


def spans(words):
    return [(word.text, word.start, word.end) for word in words]


def test_a_shorter_name_covers_all_the_time_of_the_longer_one():
    """「明」不在原句裡：它代表「今天」兩個字的時間，不是只有第一個字。"""
    assert spans(terminology.remap_words("今天来了", "明来了", SPOKEN, 0, 4, .5)) == [("明", 0, 2), ("来", 2, 3), ("了", 3, 4)]
    assert spans(terminology.remap_words("今天来了", "天来了", SPOKEN, 0, 4, .5)) == [("天", 1, 2), ("来", 2, 3), ("了", 3, 4)]
    assert terminology.deletion_embedding("今天来了", "明来了") is None and terminology.deletion_embedding("今天来了", "今来了") == [0, 2, 3]


def replaced(segment, *pairs):
    snapshot = terminology.snapshot_from_pairs(pairs)
    with activate_runtime_context(RuntimeContext(task_language="zh"), legacy=subtitle_core):
        terminology.apply_to_segments([segment], snapshot)
    return segment


def test_words_that_do_not_belong_to_the_line_are_not_used_for_its_times():
    """逐字時間是另一句的（或根本沒有）：整句當成一塊，從開頭到結尾，不拿錯的時間來用。"""
    for words in ([WordUnit(2.1, 2.3, "别", .9), WordUnit(2.3, 2.5, "的", .9)], []):
        fixed = replaced(row(2, "快打露克", words), ("露克", "鹿克"))
        assert fixed.text == "快打鹿克" and spans(fixed.words) == [("快打鹿克", 2., 2.9)]


def test_only_the_letters_change_when_only_the_case_differs():
    fixed = replaced(row(2, "ABC来了", [WordUnit(2.1, 2.3, "abc", .9), WordUnit(2.3, 2.5, "来", .9), WordUnit(2.5, 2.6, "了", .9)]), ("露克", "鹿克"))
    assert spans(fixed.words) == [("ABC", 2.1, 2.3), ("来", 2.3, 2.5), ("了", 2.5, 2.6)]


def test_half_a_pair_is_no_rule():
    snapshot = terminology.snapshot_from_pairs([("", "鹿克"), ("露克", ""), ("  ", " "), ("胡陶", "胡桃")])
    assert [(term.aliases, term.canonical) for library in snapshot.libraries for term in library.terms] == [(("胡陶",), "胡桃")]


# ---------------------------------------------------------------- 名字的線索

def test_a_short_piece_heard_everywhere_is_doubted_only_without_disagreement():
    pieces = [{"term": "飞药"}]
    lines = rows("甲飞药乙", "丙飞药丁", "戊飞药己")
    plain, = domain_terms.normalize_term_candidates(pieces, lines)
    assert (plain["verification_priority"], plain["asr_disagreement"]) == ("low", False)
    lines[1].firered_text = "丙飞要丁"
    disputed, = domain_terms.normalize_term_candidates(pieces, lines)
    assert (disputed["verification_priority"], disputed["asr_disagreement"]) == ("normal", True)


def test_a_very_long_line_shows_only_the_neighbourhood_of_the_name():
    context = domain_terms.normalize_term_candidates([{"term": "飞药"}], rows("一" * 60 + "飞药" + "二" * 60))[0]["contexts"][0]["text"]
    assert context == "一" * 48 + "飞药" + "二" * 48


def test_part_of_a_longer_name_is_not_listed_beside_it():
    assert [one["term"] for one in domain_terms.collect_stable_moss_term_candidates(rows("飞飞药来了", "我要飞飞药", "给我飞飞药吧"))] == ["飞飞药"]


def test_lines_without_a_dispute_never_push_out_the_ones_with_one():
    lines = [row(1, "今天天气不错"), row(2, "我们走吧"), row(3, "打开进曲的门", firered_text="打开禁区的门"), row(4, "胡桃来了")]
    with activate_runtime_context(RuntimeContext(task_language="zh"), legacy=subtitle_core):
        found = domain_terms.collect_global_term_disputes(lines, [{"term": "胡桃"}], limit=2)
        everything = domain_terms.collect_global_term_disputes(lines, [{"term": "胡桃"}])
    assert [one["id"] for one in found] == [4, 3]
    assert [(one["id"], one["audit_reason"]) for one in everything] == [(4, "asr_or_term_conflict"), (3, "asr_or_term_conflict"), (1, "broad_proper_noun_audit"), (2, "broad_proper_noun_audit")]


@pytest.mark.parametrize("confidence, low, state", [(0, True, "observed"), (.71, True, "observed"), (.72, False, "observed"), (1, False, "observed"), (None, False, "unknown"), (-1, False, "unknown"), (1.5, False, "unknown"), (True, False, "unknown")])
def test_only_a_real_number_counts_as_how_sure_it_was(confidence, low, state):
    line = row(1, "今天天气不错")
    line.confidence = confidence
    with activate_runtime_context(RuntimeContext(task_language="zh"), legacy=subtitle_core):
        found, = domain_terms.collect_global_term_disputes([line], [])
    assert (found["low_confidence"], found["confidence_state"]) == (low, state)


LONG_NAMES = [("露克大王", "鹿克大汪"), ("胡陶公主", "胡桃宫主"), ("飞要老师", "飞药老诗"), ("禁去守位", "禁区守卫"), ("星见鸦女", "星见丫女"), ("火绅大人", "火神大仁")]


def test_a_longer_name_goes_first():
    """整個長名字都聽錯時，先用長的名字；先改前兩個字的話，後半就再也找不到根據。"""
    words = [name for _, name in LONG_NAMES] + [name[:2] for _, name in LONG_NAMES]
    lines = rows(*[f"{heard}{tail}" for heard, _ in LONG_NAMES for tail in ("来了", "走了")])
    with activate_runtime_context(RuntimeContext(task_language="zh"), legacy=subtitle_core):
        domain_terms.repair_with_user_glossary_terms(lines, words)
    assert [line.text for line in lines] == [f"{name}{tail}" for _, name in LONG_NAMES for tail in ("来了", "走了")]


def test_ordinary_lines_are_checked_across_the_whole_film_not_only_its_beginning():
    lines = rows(*[f"今天天气{letter}错" for letter in "不没有很真太好多少大"])
    with activate_runtime_context(RuntimeContext(task_language="zh"), legacy=subtitle_core):
        assert [one["id"] for one in domain_terms.collect_global_term_disputes(lines, [], limit=4)] == [1, 3, 6, 8]


# ---------------------------------------------------------------- 詞庫屬於另一個遊戲：說一次，說清楚

def blocked(monkeypatch, lines, *libraries, reviewed=()):
    """``libraries``：每個詞庫是（遊戲名, {聽錯: 正確}）；首頁填的遊戲是原神。"""
    from types import SimpleNamespace
    from tests.test_content_scene_polish import library
    from twobyteasr.recognition import content_scene
    snapshot = terminology.GlossarySnapshot(tuple(library(name, name, number, tuple(terminology.TermEntry(right, (wrong,), category="角色") for wrong, right in pairs.items())) for number, (name, pairs) in enumerate(libraries, 1)))
    scene = content_scene.resolve_content_scene(SimpleNamespace(enable_domain_terms=True, game_name="原神"), snapshot)
    monkeypatch.setattr(content_scene, "runtime_content_scene", lambda: scene)
    events, reviews = [], []
    legacy = SimpleNamespace(record_run_event=lambda name, **values: events.append((name, values)), add_review_item=lambda at, category, detail, *rest, **more: reviews.append((at, category, detail)))
    context = RuntimeContext(task_language="zh")
    context.review_items = list(reviewed)
    with activate_runtime_context(context, legacy=subtitle_core):
        terminology.apply_to_segments(lines, snapshot, legacy)
    return [[(one["library_name"], one["skipped_matches"]) for one in values["libraries"]] for name, values in events if name == "terminology_library_domain_blocked"], reviews


MINGCHAO = ("鳴潮", {"露克": "鹿克", "胡陶": "胡桃", "黑鹅": "黑天鹅"})


def test_a_library_of_another_game_changes_nothing_and_says_how_much_it_left(monkeypatch):
    lines = [row(7, "今天天气不错"), row(8, "快打露克"), row(9, "露克和胡陶")]
    reported, reviews = blocked(monkeypatch, lines, MINGCHAO)
    assert [line.text for line in lines] == ["今天天气不错", "快打露克", "露克和胡陶"]
    assert reported == [[("鳴潮", 3)]]
    (at, category, detail), = reviews
    assert at == 7. and category == "词库未套用" and "「鳴潮」" in detail and "3 处" in detail and "「原神」" in detail


def test_libraries_chosen_together_are_all_used(monkeypatch):
    lines = [row(1, "快打露克"), row(2, "魈宝来了")]
    assert blocked(monkeypatch, lines, MINGCHAO, ("原神", {"魈宝": "魈"})) == ([], [])
    assert [line.text for line in lines] == ["快打鹿克", "魈来了"]


def test_nothing_is_said_when_nothing_was_lost_or_it_was_said_already(monkeypatch):
    assert blocked(monkeypatch, [row(1, "今天天气不错")], MINGCHAO) == ([], [])
    assert blocked(monkeypatch, [row(1, "快打露克")], MINGCHAO, reviewed=[dict(category="词库未套用")])[1] == []
    assert len(blocked(monkeypatch, [row(1, "快打露克")], MINGCHAO, reviewed=[dict(category="其他"), None])[1]) == 1


# ---------------------------------------------------------------- 玩家 ID 的旁證

def support(primary, heard, source="stu", canonical="Stew", anchor="stw"):
    return tuple([one["heard"] for one in found] for found in terminology_support._current_reference_support(row(1, primary, firered_text=heard), source, canonical, anchor))


@pytest.mark.parametrize("primary, heard, expected", [
    ("快看stu点掉了一个", "快看stew点掉了一个", (["stew"], [])), ("快看stu点掉了一个", "快看stu点掉了一个", (["stu"], [])), ("快看stu点掉了一个", "快看panda点掉了一个", ([], ["panda"])),
    ("快看stu点掉了一个", "快看p90点掉了一个", ([], ["p90"])), ("快看stu点掉了一个", "快看st点掉了一个", (["st"], [])), ("快看stu点掉了一个", "快看su点掉了一个", ([], [])),
    ("快看stu点掉了stu", "快看stew点掉了stew", ([], [])), ("快看stu点掉了一个", "你好stew再见", ([], [])), ("快看stu走", "快看stew来", (["stew"], []))],
    ids=["the right name", "the same mistake", "somebody else", "a code", "cut short", "cut short, other letters", "said twice", "another place", "the words before are enough"])
def test_what_another_program_heard_in_the_same_place(primary, heard, expected):
    assert support(primary, heard) == expected


def test_a_short_piece_must_fit_both_names_and_a_much_longer_name_is_somebody_else():
    assert support("快看stu点掉了一个", "快看st点掉了一个", canonical="Skew") == ([], [])                     # st 是 stu 的開頭，但不是 Skew 的
    assert support("快看sta点掉了一个", "快看stu点掉了一个", source="sta", canonical="Stuff", anchor="stuf") == ([], ["stu"])


def test_only_the_reason_context_allows_the_going_on_correction():
    line = "我现在再往前走"
    assert terminology_support.contextual_spelling_patch("再往", "在往", "语境", line, 3) and terminology_support.contextual_spelling_patch("再往", "在往", "Context", line, 3)
    assert not terminology_support.contextual_spelling_patch("再往", "在往", "读音相同", line, 3)
    assert not terminology_support.contextual_spelling_patch("再往", "在往", "语境", "我们再往前走", 2)


def left_over(text, final, **checked):
    receipt = dict(input_text=text, recall_gaps=[dict(surface="stu", spans=[[0, 3], [5, 8]])], suspect_results=[dict(dict(suspect_id="s1:0:3", disposition="keep", validation_state="validated_against_input_and_local_edits"), **checked)] if checked else [])
    return [one["spans"] for one in terminology_support.unresolved_recall_gaps(receipt, 1, final)]


def test_only_what_was_really_checked_leaves_the_list_of_doubts():
    text = "stu快打stu"
    assert left_over(text, text) == [[[0, 3], [5, 8]]]
    assert left_over(text, text, disposition="keep") == [[[5, 8]]]
    assert left_over(text, text, disposition="unsure") == [[[0, 3], [5, 8]]] and left_over(text, text, validation_state="not_checked") == [[[0, 3], [5, 8]]]
    assert left_over(text, "啊stu快打stu") == [[[1, 4], [6, 9]]]                                       # 前面多了字，位置跟著走
    assert left_over(text, "快打stu") == [[[2, 5]]]                                                     # 已經改掉的不再列
    assert left_over(text, "快打") == []


# ---------------------------------------------------------------- 粘貼與網頁

def test_pasted_names_take_the_heading_above_and_stay_within_forty_letters():
    found = smart_glossary.PastedTextSource().collect("", "角色：\n胡桃\n" + "长" * 40 + "\n" + "短" * 41 + "\n武器：护摩、狼末")
    assert [(one.term, one.category) for one in found] == [("胡桃", "character"), ("长" * 40, "character"), ("护摩", "weapon"), ("狼末", "weapon")]


def test_an_answer_of_the_ai_is_recognised_by_its_heading():
    assert smart_glossary.is_ai_glossary_tsv("```tsv\n标准词\t分类\n禁区\t地点\n```")
    for text in ("", "# 只有标题", "禁区\t地点", "标准词"):
        assert smart_glossary.is_ai_glossary_tsv(text) is False
    assert [one.term for one in smart_glossary.parse_ai_glossary_tsv("标准词\t分类\n单独一行\n禁区\t地点\t进曲")] == ["禁区"]


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "100.64.0.1", "224.0.0.1", "240.0.0.1", "0.0.0.0", "::", "::1", "fe80::1", "ff0e::1", "64:ff9b::a00:1", "::ffff:127.0.0.1"])
def test_no_inside_address_may_be_opened(address):
    assert smart_glossary._is_blocked_web_ip(ipaddress.ip_address(address), allow_proxy_fake_ip=False)
    assert not smart_glossary._is_blocked_web_ip(ipaddress.ip_address("8.8.8.8"), allow_proxy_fake_ip=False)


# ---------------------------------------------------------------- 學習：只改乘號不是新詞

@pytest.mark.parametrize("source, target, only_the_sign", [("奖金×3", "奖金x3", True), ("伤害乘2", "伤害x2", True), ("乘客", "客", False), ("X光", "光", False), ("奖金×3", "奖励x3", False), ("伤害2", "伤害x2", True), ("伤害x2", "伤害2", True)])
def test_changing_only_the_multiplying_sign_is_no_new_word(source, target, only_the_sign):
    assert glossary_learning.multiplier_tweak(source, target) is only_the_sign


# ---------------------------------------------------------------- 學習候選：畫面過期就不能再確認

def test_a_word_put_aside_for_this_film_cannot_be_confirmed_from_an_old_screen(tmp_path):
    from twobyteasr.glossary.silent_term_harvester import selection_stamp
    store = glossary_learning.GlossaryLearningStore(tmp_path / "learning.json")
    store.record_manual_edit("星见鸦很强", "星见雅很强", token="一", evidence_details={"project_id": "本片"})
    word, = store.pending()
    seen = {word["id"]: selection_stamp(word, "本片")}
    added = []
    def confirm(*arguments, **more):
        added.append(arguments)
        return True
    assert store.ignore([word["id"]], project_id="本片", expected=seen) == 1                          # 本片不用
    for act in (lambda: store.accept([word["id"]], "我的詞庫", add_mapping=confirm, project_id="本片", expected=seen), lambda: store.ignore([word["id"]], project_id="本片", expected=seen)):
        with pytest.raises(ValueError, match="已变化"):
            act()
    assert added == [] and [one["id"] for one in store.pending()] == [word["id"]]                      # 其他影片仍可決定


def test_a_word_of_a_translation_is_not_edited_as_a_word_of_the_original(tmp_path):
    store = glossary_learning.GlossaryLearningStore(tmp_path / "learning.json")
    store.record_manual_edit("星见鸦很强", "星见雅很强", token="一")
    payload = store.load()
    payload["candidates"][0]["scope"] = "zh>en"
    store._save(payload)
    word, = store.pending()
    with pytest.raises(ValueError, match="译名词库"):
        store.edit_candidate(word["id"], "星见鸦", "星见雅", "g1")
    assert store.load() == payload
