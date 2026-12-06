"""Source-supported Mandarin boundaries and time-aware correction regressions."""
import pytest
import subtitle_core as core
from twobyteasr.subtitle_rules import ai_boundary_policy as policy
from twobyteasr.subtitle_rules.grouping_quality import quality_for_segments, cues_from_quality
from twobyteasr.subtitle_rules.grouping_quality_request import candidate_answer, correction_regression
from twobyteasr.subtitle_rules.language_rules import language_scope
from twobyteasr.subtitle_rules.number_fidelity import numeric_events, numeric_unsafe_cut_offsets
from twobyteasr.subtitle_rules.pause_marks import candidate_marks


def quality(*texts):
    segments = [core.SpeechSegment(i, i*3, i*3+3, text, .9, []) for i, text in enumerate(texts, 1)]
    with language_scope('zh'):
        q = quality_for_segments(segments, acoustic_evidence=([], {}))
    policy.select_model_boundary_domain(q)
    return segments, q


@pytest.mark.parametrize('left,right', [
    ('就不得不提到', '二游玩家老生常谈的大招动画了'),
    ('我们不难推导出', '她们所各自致敬的汽车品牌原型'),
    ('出于对极致速度的追求', '机械改装痕迹在他们身上尤为常见'),
    ('借由落地瞬间地面予以的推力加速冲刺', '动作流畅优美'),
    ('在天灾肆虐', '机骸横行的近未来'),
])
def test_agreed_source_and_model_edge_survives_both_placement_steps(left, right):
    _, q = quality(left, right)
    edge = len(left)
    if right.startswith('二游'):
        assert edge + 1 not in policy.break_candidates(q)
    assert edge in policy.break_candidates(q)
    cuts = [edge, q.total]
    assert policy.place_on_marks(cuts, policy.break_candidates(q), quality=q) == (cuts, [])
    assert policy.snap_offset_errors(q, cuts) == (cuts, [])
    assert not any(x['reason'] == 'verb_object_split' for x in policy.dangling_edges(q, cuts))
    assert correction_regression(q, cuts, [q.total], 0, q.total)


@pytest.mark.parametrize('verb', ['提到', '看到', '想到', '听到', '找到', '说到', '遇到', '拿到', '收到', '注意到', '没想到'])
@pytest.mark.parametrize('word', ['二游玩家', '二次元', '一环', '一边', '一般'])
def test_complement_is_not_a_numeric_range(verb, word):
    assert not numeric_events(verb+word)
    assert len(verb) not in numeric_unsafe_cut_offsets(verb+word)


def test_real_numeric_range_is_still_recognised():
    assert [e.value for e in numeric_events('一到二')] == ['1', '2']
    assert [e.value for e in numeric_events('看到二十个玩家')] == ['20']


@pytest.mark.parametrize('left,right', [
    ('时不时还给', '你断两下的任务规划路线'),
    ('无限速车队的引擎', '少女们纷纷出动'),
    ('战斗也是任务', '执行期间难以避免的一环'),
    ('而这也促使', '我们见到这些美少女的'),
    ('借由落地瞬间地面予以的', '推力加速冲刺'),
])
def test_retry_cannot_introduce_broken_phrase_to_reduce_length(left, right):
    _, q = quality(left+right)
    assert correction_regression(q, [q.total], [len(left), q.total], 0, q.total)
    if left.endswith(('还给', '促使')):
        assert len(left) not in q.clause_edges


def test_short_non_response_cannot_win_on_length():
    _, q = quality('是不是因为他对这道菜情有独钟啊')
    q.acoustic_starts[0] = (3., 'measured')
    q.acoustic_ends[3] = (3.20, 'measured')
    old, new = [q.total], [3, q.total]
    assert correction_regression(q, old, new, 0, q.total) == 'new_short_display_fragment'
    assert policy.answer_score(q, new) > policy.answer_score(q, old)


def test_marked_object_followed_by_predicate_is_an_offered_soft_pause():
    rows, q = quality('而这也促使我们 见到这些美少女的')
    edge = len('而这也促使我们')
    marks = policy.break_candidates(q)
    assert edge in marks and q.explain_boundary(edge)['allowed']
    assert candidate_answer(q, [q.total], 0, q.total, marks) == [edge, q.total]
    cues, _, _ = cues_from_quality(rows, [edge, q.total], quality=q, repair=False)
    assert [c.text for c in cues] == ['而这也促使我们', '见到这些美少女的']


@pytest.mark.parametrize('left,right', [('无限速车队的','引擎少女们纷纷出动'),
                                         ('战斗也是','任务执行期间难以避免的一环'),
                                         ('是不是因为','他对这道菜情有独钟啊')])
def test_no_new_pause_after_unfinished_modifier_or_conjunction(left,right):
    assert len(left) not in candidate_marks(left+right)
