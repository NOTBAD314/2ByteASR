# 2026-10-16 中文的副词「十分」不再被改成「10分」

## 一句话

修日语用户的识别失败时发现：中文任务也会把副词 `十分` 改成 `10分`（`十分感谢` → `10分感谢`），0.7.1 起就有。原因是 `number_fidelity.numeric_events` 只要单独的「十」后面跟着量词「分」就当数字。现在单独的 `十分` 只有明确是分数或分钟时才算数字，其余保留原文；数字改写、AI 改写的还原、断句禁切点和最后核对用同一个判断。

## Goal

- 副词 `十分`（十分感谢、十分重要、十分好、他十分厉害）保留原文。
- 分数和分钟照旧：`打了十分`、`得了十分` → `10分`，`十分钟` → `10分钟`，`三十分` → `30分`，`五点三十分` 不变。
- `numeric_events`、`restore_source_number_style`、最后核对（`subtitle_fidelity` 用的 `numeric_event_values`）和断句禁切点（`numeric_unsafe_cut_offsets`）共用同一个判断。

## Non-goals

- 不改其他数字规则（`三十分之一` 一类分数写法、小数、约数都不动）。
- 不改识别结果 schema、工程格式、设置格式；不打包。

## Acceptance criteria

1. 用户选定的规则写进代码。
2. `tests/test_conservative_numbers.py` 新测试覆盖副词、分数、分钟三类；去掉这条规则时副词的测试失败。
3. 相关测试文件一个文件一个进程地跑，失败名单与改前相同。
4. 已知问题、近期变化、当前状态已更新。

## Current state

- 已完成（共享工作区源码，未打包）。规则在 `twobyteasr/subtitle_rules/number_fidelity.py` 的 `_adverb_shifen_spans`。

## Tasks

- [x] 列出规则方案给用户选（三种：只认分数/分钟、再加句末标点、副词词表）
- [x] 改前基线
- [x] 写规则、升规则版本号
- [x] 测试（并确认去掉规则会失败）
- [x] 改后对照
- [x] 文档

## Findings

- 只有“单独的十分”有歧义：`三十分`、`九十分` 的「十」前面还有数字字，`五点三十分`、`十点十分` 被时刻规则保护，都不受影响。
- 改前 `感到十分高兴`、`打得十分精彩`、`伤害十分高` 也会变成 `10分…`：通用的数字前缀里有 `到`、`伤害` 等，不能拿来判断 `十分`；单独的「得」也不能算打分词（`打得十分精彩`）。
- 改前 `十分之一` 会变成 `10分之一`。

## Decisions

- **规则（用户选方案 A）**：单独的 `十分`（「十」前面不是数字字）只在下列情况算数字，其余当副词保留原文：
  - 前面是打分的词：打、打了、得了、考、拿、扣、加、减、差、满、满分、领先、落后、赢、输、超过、一共、只有、还剩、还差、总共（“了”可有可无的都接受，中间可以有空格）；
  - 后面是：钟、制、以上、以下、左右；
  - 前后都是句子边界：开头/结尾或 `，,、。.！!？?；;`。空格不算边界（识别文本常在停顿处有空格，`我十分 感谢` 应保留）。
- 副词 `十分` 放进 `_protected_spans`，和固定词语、时刻一样受保护：`numeric_events` 跳过它，`restore_source_number_style` 把 AI 写成 `10分` 的副词改回 `十分`，`numeric_event_values` 与 `numeric_unsafe_cut_offsets` 随之一致。
- **规则版本号升为 `numeric-events-conservative-v3`（用户同意）**：AI 校对缓存和最终时间轴缓存失效，已识别过的文件重跑时 AI 校对要重新调用一次。`mapped_content_timeline` 原来只对“当前版本”的回执直接返回 None，升版后 v2 回执会误走旧映射；改成所有 `numeric-events-conservative-` 回执都直接返回 None，旧映射只留给 v1。
- `tests/test_japanese_number_timing.py` 的“改写后每个字都有时间”测试原来用了用户第三句（`見てくれるだけ十分だし`），这句唯一的数字就是“足够”的 `十分`，现在不再改写，所以只用前两句，第三句改成“不改写”的测试。

## Blockers

无。

## Progress

- 2026-10-16：改前基线：38 个相关测试文件（日语那轮的 37 个加 `test_japanese_number_timing.py`）逐个运行，10 项既有失败，与日语那轮相同（`test_confirmed_alias_source_spans` 3、`test_midword_boundaries` 1、`test_module_layout` 2、`test_round38_diarization_speakers` 1、`test_short_identifier_context` 1、`test_valorant_real_terminology_chain` 2）。
- 2026-10-16：用户选方案 A、同意升版本号。新测试 9 项全过；把 `_adverb_shifen_spans` 换成空函数（等于旧行为）时其中 5 项失败（副词三组、共用判断、经过断句和最后核对的整段），分数、分钟的 4 组照样通过。
- 2026-10-16：改后同样 38 个文件逐个运行，`test_japanese_number_timing` 多 1 项失败（第三句不再改写，见 Decisions），改测试后失败名单与改前完全相同（10 项）。脚本与日志在 `tmp/shifen-adverb-20261016/`。没有真实识别，没有打包。
- 仍会出错的说法：没带打分词的分数留着汉字（`这道题十分`、`十分的差距`，意思不变）；打分词后面其实是副词时被改成 `10分`（`只有十分努力才行`、`得了十分严重的病`）；两个标点之间单独的副词（`真的十分，十分感谢` 的第一个）也会被改成 `10分`。
