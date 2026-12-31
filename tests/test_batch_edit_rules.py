"""Multi-rule text changes are proposals. Only the Studio transaction may write them."""
import time

import pytest

from twobyteasr.studio.batch_edit_rules import Program, Rule, RuleError, parse_lines


def run(text, *rules, mode='parallel', **opts):
    return Program(rules, mode, **opts).apply(text)


def test_parallel_is_not_sequential():
    rules = [Rule('literal', 'A', 'B'), Rule('literal', 'B', 'C')]
    assert run('A B A', *rules).after == 'B C B'
    applied = run('A B A', *rules, mode='sequential')
    assert applied.after == 'C C C' and applied.chains == ((1, 2),)
    assert applied.hits == ((1, 2), (2, 3))
    assert run('A B A', *reversed(rules), mode='sequential').after == 'B C B'
    assert run('A B', *rules, solo=2).after == 'A C'
    assert run('A B', *rules, solo=1).hits == ((1, 1),)


def test_conflicts_do_not_partially_write_other_spans_and_equal_spans_coalesce():
    a = Rule('literal', '古龙', '龙王')
    b = Rule('literal', '龙王', '龙')
    c = Rule('literal', '!', '！')
    result = run('古龙王！!', a, b, c)
    assert result.conflicts == ((1, 2),)
    assert result.after == '古龙王！!' and len(result.hits) == 3
    assert run('古龙', a, Rule('regex', '古.', '龙王')).after == '龙王'
    assert run('古龙', a, a).after == '龙王'
    assert '重复' in Program([a, a]).warnings[0]
    assert '冲突' in Program([a, Rule('literal', '古龙', '龙骑士')]).warnings[0]
    assert run('古龙', a, Rule('literal', '龙', '鸟', False)).after == '龙王'


def test_unicode_literal_and_regex_are_separate():
    text = r'A+B[1] $9 \1 🧑🏽‍🚀 é 兔白Lv.27'
    typed = Rule('literal', r'A+B[1] $9 \1', r'★\1')
    regex = Rule('regex', r'Lv\.(?P<level>\d+)', r'等级 \g<level>')
    assert run(text, typed, regex).after == '★\\1 🧑🏽‍🚀 é 兔白等级 27'
    assert run('汉字\n한글', Rule('regex', r'(?m)^', '· ')).after == '· 汉字\n· 한글'
    assert run('🧑🏽‍🚀', Rule('regex', '^', 'a'), Rule('regex', '^', 'b')).conflicts


def test_tidy_rules_use_the_same_original_and_do_not_normalize_unrelated_letters():
    assert run('Ａ　Ｂ①Ⅳｶﾅ', Rule('half')).after == 'A B①Ⅳｶﾅ'
    assert run('ABC 9✓', Rule('full')).after == 'ＡＢＣ　９✓'
    assert run('  X　 a\t b  ', Rule('space')).after == ' X a b '
    assert run(' \n  一 \r\n \t\n二  \n', Rule('lines')).after == '一\n二'
    assert run('嗯，嗯嗯 好啊啊！', Rule('repeat', '嗯')).after == '嗯 好啊啊！'
    assert run('那个 那个　那个 哈哈', Rule('repeat', '那个')).after == '那个 哈哈'
    assert run('aa guard', Rule('repeat', 'a')).after == 'aa guard'
    assert run('a  b  c', Rule('space'), Rule('literal', 'b', 'B')).after == 'a B c'


def test_punctuation_lexical_fence_and_units():
    s = 'Dr. A.B. in U.S.A. v1.2.3, 3.14! https://a.co/b?q=1, C++ F.E.A.R?'
    assert run(s, Rule('zh'), terms=('F.E.A.R?',)).after == (
        'Dr. A.B. in U.S.A. v1.2.3， 3.14！ https://a.co/b?q=1， C++ F.E.A.R?')
    assert run('好，3.14！', Rule('en')).after == '好,3.14!'
    assert run('０１２，３４５．６％', Rule('digits')).after == '012,345.6%'
    assert run('１２．５ 公斤 300毫秒 4 千米/小时 42 % 120FPS', Rule('units')).after == '12.5 kg 300 ms 4 km/h 42% 120 fps'
    assert run('16 ： 09  1920 x 1080 NVIDIA X199', Rule('format')).after == '16:09  1920×1080 NVIDIA X199'
    assert run('1msec 5GBps foo10ms A32GB', Rule('units')).hits == ()


def test_paste_and_line_errors():
    rules = parse_lines('A+B\tB\\1\nfoo → bar\n删掉=>\n  名称  \t  空格 \n')
    assert rules == [Rule('literal', 'A+B', 'B\\1'), Rule('literal', 'foo', 'bar'),
                     Rule('literal', '删掉', ''), Rule('literal', '  名称  ', '  空格 ')]
    assert parse_lines(r'(\d+) -> \1 kg', 'regex') == [Rule('regex', r'(\d+)', r'\1 kg')]
    with pytest.raises(RuleError, match='第 3 行'):
        parse_lines('a\tb\n\nbad')
    with pytest.raises(RuleError, match='第 2 条'):
        Program([rules[0], Rule('regex', '(')])
    with pytest.raises(RuleError, match='第 1 条'):
        Program([Rule('regex', r'(X)', r'\2')])
    assert run('A', Rule('regex', '(', '', False), Rule('literal', 'A', 'B')).after == 'B'


@pytest.mark.parametrize('bad', [Rule('repeat', ''), Rule('literal'), Rule('missing'), Rule('regex', 'a{999999999}'),
                                 Rule('regex', '(?R)'), Rule('regex', 'a' * 3000), Rule('literal', '1', '\0')])
def test_unsafe_or_invalid_rules_located(bad):
    with pytest.raises(RuleError, match='第 1 条'):
        Program([bad])


def test_extreme_regex_single_timeout_aborts_and_output_bounded():
    start = time.perf_counter()
    with pytest.raises(RuleError, match='第 1 条.*超时'):
        run('a' * 30000 + '!', Rule('regex', r'(a+)+$', 'oops'))
    assert time.perf_counter() - start < 2
    with pytest.raises(RuleError):
        run('a' * 4000, Rule('literal', 'a', 'B' * 1024))
    assert run('一', Rule('literal', '一', '')).reason
    assert run('A', Rule('literal', 'A', 'X'), Rule('literal', 'X', 'A'), mode='sequential').after == 'A'

def test_named_plans_copy_and_cross_window_conflicts(tmp_path):
    from dataclasses import replace
    from twobyteasr.studio.batch_edit_store import Scheme, SchemeStore

    path = tmp_path / '本地' / 'rules.json'
    first = SchemeStore(path)
    plan = Scheme('游戏名称 🎬', 'parallel', (Rule('literal', 'x', 'y'), Rule('zh', enabled=False)))
    first.save(plan)
    second = SchemeStore(path)
    assert second.read() == {plan.name: plan}
    clone = replace(plan, name='副本', mode='sequential')
    second.save(clone)
    assert first.read()[clone.name] == clone
    with pytest.raises(ValueError, match='同名'):
        first.save(plan)
    first.save(replace(plan, mode='sequential'), plan)
    with pytest.raises(ValueError, match='更改'):
        second.delete(plan)
    second.delete(clone)
    assert list(first.read()) == [plan.name]


def test_named_plan_write_failure_leaves_original_bytes(tmp_path, monkeypatch):
    from twobyteasr.studio import batch_edit_store as store

    path = tmp_path / 'plans.json'
    bank = store.SchemeStore(path)
    plan = store.Scheme('人物名', 'parallel', (Rule('literal', 'x', 'y'),))
    bank.save(plan)
    data = path.read_bytes()

    def disk_full(*args):
        raise OSError('disk full')

    monkeypatch.setattr(store, 'write_text_atomic', disk_full)
    with pytest.raises(OSError):
        bank.delete(plan)
    assert path.read_bytes() == data
    path.write_text('broken', 'utf8')
    with pytest.raises(ValueError, match='原文件已保留'):
        bank.save(plan)
    assert path.read_text('utf8') == 'broken'


def test_very_long_run_and_website_do_not_block_other_marks():
    text = 'x' * 45000 + ', https://example.org/' + 'q' * 8000 + '?v=1.2 结束!'
    start = time.monotonic()
    result = run(text, Rule('zh'))
    assert result.after == text.replace(',', '，').replace('!', '！')
    assert time.monotonic() - start < 2


def test_canonical_name_edges_near_chinese_and_cpp_symbols():
    s = '这款ark不是market，Ark99、ARK 和 Ark_2。c++ C++17'
    assert run(s, Rule('name', 'ark', '方舟'), Rule('name', 'C++', 'CPP')).after == (
        '这款方舟不是market，Ark99、方舟 和 Ark_2。CPP C++17')
    assert run('见到雷文时', Rule('name', '雷文', '瑞文')).after == '见到瑞文时'
    assert run('locke LOCKE Locke', Rule('name', 'Locke', 'Locke')).after == 'Locke Locke Locke'
    with pytest.raises(RuleError):
        Program([Rule('name', 'Locke', '')])


def test_optional_chinese_quantities_keep_the_number_formatter_provenance():
    from twobyteasr.subtitle_rules.language_rules import language_scope, active_task_language
    from twobyteasr.subtitle_rules.number_fidelity import format_numbers

    engine = Program([Rule('quantity')])
    words = ('啊 一百五十五的攻 一百四十五的魔攻', '一个问题', '30三十以上的', '三十30以上的',
             '一万五千', '负三十', '三到四人', '百分之十到百分之二十', '六十帧', '一心一意')
    for text in words:
        with language_scope('zh'):
            expected = format_numbers(text)[0]
        with language_scope('ja'):
            assert engine.apply(text, language='zh-Hans').after == expected
            assert engine.apply(text, language='ja').after == text
            assert active_task_language() == 'ja'
    assert run('游戏有六十帧', Rule('quantity'), Rule('literal', '游戏', '动画')).after == '动画有60帧'
    assert run('六十帧', Rule('quantity'), terms=('六十帧',)).after == '六十帧'


def test_glossary_prefilter_retains_all_overlaps_word_boundaries_and_rule_order():
    import random

    head = [Rule('literal', 'A', 'Q'), Rule('literal', 'AA', 'W'), Rule('literal', 'aa', 'w'),
            Rule('name', 'ab', 'B'), Rule('name', 'C++', 'CPP'), Rule('regex', 'x+', 'X'),
            Rule('literal', '猫猫', '喵'), Rule('literal', '🧑🏽‍🚀', '宇航员'), Rule('digits')]
    extras = [Rule('literal', f'另一条规则{i}', str(i)) for i in range(100)]
    short = Program(head)
    many = Program(head + extras)
    assert many.candidates is not None and Program(head + extras, mode='sequential').candidates is None
    rng = random.Random(20712)
    texts = ['A' * 1520, '猫猫猫猫AAxx🧑🏽‍🚀 C++', 'C++17 中文ab１２', 'aB', 'aB_z', 'AA ab 猫猫']
    texts.extend(''.join(rng.choices('aAbx C++猫AB１２ß́', k=34)) for _ in range(200))
    for text in texts:
        assert many.apply(text) == short.apply(text)
    assert many.apply('新建另一条规则5').hits == ((15, 1),)


def test_long_bare_domain_keeps_its_query_and_formats_the_final_sentence_mark():
    address = 'example.org/' + 'x' * 530 + '?v=1'
    assert run('打开 ' + address + '!', Rule('zh')).after == '打开 ' + address + '！'
