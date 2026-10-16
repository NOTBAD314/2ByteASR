# 2026-10-17 术语库运行时的四个问题：热词顺序、隐藏参考词、绳匠别名、两份通用词表

## 一句话

2026-10-17 整理用户个人术语库时（2,003 → 1,188 行，另一会话完成）实测了术语库在识别时怎样起作用，发现四个靠整理数据解决不了的程序问题：送给识别模型的热词按字典序截头；在术语库页隐藏的参考词仍进入识别；内置绝区零资料把「法厄同」一律换成「绳匠」；两份通用词表有一份 JSON 坏了、两份都没被任何资料引用。本轮在程序里修这四处。

## Goal

1. 识别热词（Qwen3-ASR 上下文前 64 个 / 约 600 字、MOSS 云端前 20 个、百炼录音文件识别上下文 400 字）按价值排序：内置资料词保持在最前（原有顺序），个人词库里人名 / 角色 / 地点 / Boss / 阵营 / 选手 ID 和有记录误听写法的词在前，普通类别与机制、玩家用语、「其他」在后。不改个人词库文件格式、不改快照摘要（digest）。
2. 术语库页隐藏的内置参考词（写在 `hidden_reference_terms`）在识别快照里真正去掉：图鉴参考名不再进入弱候选，被隐藏的内置资料词不再作为热词和替换规则。
3. 内置绝区零资料里「绳匠」的别名「法厄同」去掉，「法厄同」作为独立写法收录。
4. `lexicons/streaming_common_terms.json` 修成合法 JSON；两份通用词表是否接入有明确决定和理由。

## Non-goals

- 不改 `%LOCALAPPDATA%\2ByteASR\learned_game_terms.json`（用户数据）。
- 不改 `subtitle_core.py`（今天另有会话在改术语库相关代码；本轮的修复都不需要动它）。
- 不改 `GlossarySnapshot.canonical_terms` 的顺序：AI 校对等处按批次文字挑相关词，不截头，顺序不影响结果；改它会牵动大量调用方和测试。
- 不改百炼录音文件识别「非 ASCII 词超过 15 字整批报错」的现有行为（见 Findings，另记）。
- 不打包、不换日常程序。

## Acceptance criteria

1. 单元测试：终末地式的个人库（字典序靠前的普通词 + 字典序靠后的角色 / Boss / 有误听写法的词）在 Qwen 上下文、MOSS 前 20、百炼上下文里先出现角色类；内置词仍排最前；`hotword_terms` 与 `canonical_terms` 元素相同、只是顺序不同；快照 digest 不变。
2. 单元测试：库条目只有 `hidden_reference_terms`（界面写的键）时，被隐藏的图鉴名不在 `reference_terms`，被隐藏的内置资料词不在 `canonical_terms`；旧键 `hidden_references` 仍有效。
3. 单元测试：内置绝区零资料里没有任何词以「法厄同」为别名；用内置资料解析「焚昼余火·法厄同」原样保留。
4. 单元测试：`lexicons/` 下每个 JSON 都能解析且有 `entries`；被资料引用的词表都存在。
5. 相关已有测试按单文件运行，与改动前对比没有新增失败（`LOCALAPPDATA`、`2BYTEASR_USER_DATA_ROOT` 都指向 `tmp/`）。
6. `KNOWN_ISSUES.md`、`PROJECT_STATE.md`、`RECENT_CHANGES.md` 按白话写作约定更新；计划移入 completed；只提交本轮文件。

## Current state（2026-10-17 动手前）

- `GlossarySnapshot.canonical_terms`（`twobyteasr/glossary/terminology.py`）= 每个启用库先内置资料词、再个人映射（文件顺序）。程序每次写个人库都把映射按 `(to, from)` 重新排序（`subtitle_core.py` 保存映射处），所以文件顺序就是 Unicode 顺序。
- 截头的地方：`recognition/asr.py` `build_qwen_asr_context`（64 个 / 600 字）；`providers/mosi_asr.py` `keyterm_hints`（20 个，经 `providers/asr_api_process.py`）；`providers/qwen31_asr.py` `filetrans_hints`（上下文 400 字，经同一处）；`recognition/optional_model_process.py` 把全部词拼成 context_info（模型侧可能截断）。
- `snapshot_glossaries` 读 `entry["hidden_references"]`；术语库页 `set_reference_terms_hidden` 写的是 `hidden_reference_terms`；`glossary_task_manager.py` 两个都读。
- `game_profiles.json` 绝区零：`{"canonical": "绳匠", "aliases": ["法厄同"], "confirmed": true}`。因为 `confirmed: true`，快照把别名当确定替换；旧路径 `active_profile_alias_rules` 三字别名也按全局替换。
- `lexicons/streaming_common_terms.json` 末尾是 `]` 而不是 `}`，`json.load` 失败；`gaming_common_terms.json` 合法。两者都不在任何资料的 `lexicons` 列表里，只随安装包分发。

## Findings

- 用户个人绝区零库已有 `法厄同→法厄同`（阵营，用户确认，优先级 20），在解析时压过内置的 `法厄同→绳匠`（优先级 10），所以这台电脑上的绝区零字幕目前没被改坏；没有这条个人词的新用户会被改坏（「焚昼余火·法厄同」→「焚昼余火·绳匠」）。
- 「法厄同」是绳网上传奇绳匠的名号，3.x 剧情里也是人物名、Boss「焚昼余火·法厄同」的一部分（萌娘百科绝区零条目，2026-10-17 检索）。它是另一个专名，不是「绳匠」的误听，按「别名只收真实误听」的约定不该作为别名。
- 术语库页把内置资料词（`game_profiles.json` 里非用户核验来源的词）和图鉴名都列为「参考」行，可以隐藏，界面写着「用户已隐藏，不参与识别弱候选」；旧的非快照路径 `builtin_reference_terms_for_game` 也会去掉被隐藏的内置资料词。
- 通用词表内容是「弹幕、礼物、关注、点赞、辅助、坦克、暴击……」这类日常词。参考名会进入 AI 校对的近似匹配候选；这些词本身就是常用汉语，接入后对识别没有帮助，反而让近似匹配把普通说话往这些词上靠，并占用提示词预算。
- MOSS 云端请求的缓存身份包含 `mosi_keyterms`（`cache_hint_signature`），送出的前 20 个变了，同一素材第一次重跑会重新调用（热词内容确实变了，这是预期）。Qwen3-ASR 阶段缓存（`cache.py` `stage == "qwen"`）不含上下文，百炼录音文件识别只把语言放进缓存身份，这两者不受影响。
- 百炼录音文件识别遇到非 ASCII 超过 15 字的词会整批报错（`filetrans_hints`），排序不能解决，留作已知问题。
- 用个人库的只读副本（`tmp/glossary-runtime-20261017/probe/`）比较 MOSS 云端前 20 个：终末地以前是「三位一体、中继器、伊冯、余烬、佩丽卡、供电桩、供能高地、便携源石矿机、分流器…」，现在是「佩丽卡、弭弗、提弗洛斯、洛茜（这四个有误听写法）、三位一体（Boss）、伊冯、余烬、供能高地…」，中继器、供电桩这类「其他」不再占位；瓦罗兰特由 `BerLIN、CHICHOO、ECO局、EDG、K/O…` 变成 `CHICHOO、autumn、夜露、尚勃勒…`（有误听写法的选手与特工在前）；原神前 13 个是内置词，之后由「一命、一斗、七七、七圣召唤…」换成有分类的角色与地点；绝区零前 20 个全是内置词，前后相同（见 Decisions 的代价）。

## Decisions

- 新增 `GlossarySnapshot.hotword_terms`（只读属性，不进 `to_dict`，digest 不变）与 `recognition_hotwords(snapshot)`（兼容只有 `canonical_terms` 的对象）。只用于识别热词；`canonical_terms` 不变。
- 排序分层（同层保持原出现顺序）：0 内置资料词；1 名字类且有误听写法；2 名字类或有误听写法；3 其他已知类别（技能、物品、装备、货币、活动、方块、game_term 等）；4 普通：机制、玩家用语、其他、常用词、未分类。名字类 = 角色、人物、选手 ID、Boss、阵营、地点、生物、模型及对应英文键。仅大小写不同的写法不算误听。
- 「保持内置词原有优先」：内置资料词仍排在所有个人词前面（按资料原顺序）。代价：内置资料超过 20 词时，MOSS 云端的 20 个名额全给内置词；用户可在术语库页隐藏不需要的内置词腾出名额（本轮修好的第 2 项）。
- 被隐藏的内置资料词：只去掉非用户核验来源的（与 `builtin_reference_terms_for_game` 相同口径），用户核验来源的内置词界面不作为参考行显示，也不受影响。
- 「法厄同」：从「绳匠」的别名里删掉，另加一条独立的内置写法（类别 game_term，没有别名，只作热词和规范写法），不按上下文保留别名。
- 通用词表：修好 JSON，不接入任何资料（理由见 Findings）；保留文件随包分发，加测试保证 `lexicons/` 下 JSON 都可解析。

## Blockers

无。

## Tasks

- [x] 计划（本文件）
- [x] 隐藏参考词：快照读两个键，并去掉被隐藏的内置资料词；测试
- [x] 热词排序：`hotword_terms` / `recognition_hotwords`，Qwen3-ASR 上下文、MOSS keyterms、Filetrans、可选模型 context_info 改用；测试
- [x] 绝区零「法厄同」；测试
- [x] 通用词表 JSON；测试（放在已有的 `tests/test_lexicons.py`）
- [x] 相关测试单文件运行，对比改动前
- [x] 文档：KNOWN_ISSUES、PROJECT_STATE、RECENT_CHANGES、`architecture/recognition.md`、目录；计划归档；分支提交

## Progress

- 2026-10-17：读完相关代码，记下现状与决定；改动前的文件副本在 `tmp/glossary-runtime-20261017/before/`。
- 2026-10-17：代码改动——`twobyteasr/glossary/terminology.py`（`hotword_terms`、`recognition_hotwords`、隐藏参考词）、`recognition/asr.py`、`providers/asr_api_process.py`、`recognition/optional_model_process.py`、`game_profiles.json`（绝区零 72 → 73 词）、`lexicons/streaming_common_terms.json`。没有改 `subtitle_core.py`。
- 2026-10-17：新测试 `tests/test_glossary_runtime_defects.py` 7 项 + `tests/test_lexicons.py` 1 项，全部通过；在改动前的副本上 6 项失败（热词顺序 3 项、隐藏参考词、法厄同、词表 JSON），另 2 项（旧键 `hidden_references`、只有 `canonical_terms` 的替身）本来就通过。
- 2026-10-17：73 个相关测试文件（`tmp/glossary-runtime-20261017/related-tests.txt`）在同一份共享工作区副本上跑两遍——一遍放回改动前的文件、一遍用改后的文件，每个文件单独一个 pytest 进程，`LOCALAPPDATA` 与 `2BYTEASR_USER_DATA_ROOT` 都指向 `tmp/`。15 个文件两边失败名单完全相同（副本里没有模型、`tools/`、发布文件等，属于原有失败，含 `test_terminology_resolution.py` 的 Qwen worker 清单一项）；`test_p8c_r5_closure.py` 两边都卡住，被我停掉。唯一不同是改后多了 `test_recognition_performance_scope.py::test_broker_completion_cannot_erase_adapter_pending_cleanup`：它是 AI 服务调用的 30 毫秒计时测试，与术语库无关，单独在改后副本上重跑 5 次都通过，属于三个文件并行时的偶发。结果 `baseline.json` / `after.json`。
- 2026-10-17：验收 1–4 由上述测试覆盖；验收 5 见上一条；验收 6 本条完成。个人库只读副本上的 MOSS 前 20 个对比见 Findings。没有用真实识别看命中率；没有打包。
