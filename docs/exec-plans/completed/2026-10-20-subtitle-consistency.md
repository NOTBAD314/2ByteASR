# 字幕工程的一致性检查与保留人工改稿

2026-10-20：任务 A 的子计划。现在 Studio/导出共用只读检查；人工改稿保留，旧字级记录失效显示警告。加载明确坏工程时保留现有会话并提供救援入口。主任务负责公共现状文档、提交与候选打包。

## Goal

建立只读的一致性接口；在工程加载边界发现明确损坏，保留人工文字与来源证据，给导出/救援同一套错误分类。隔离已测得的重复模糊对齐阻塞。

## Non-goals

不改变工程 schema，不修改 ASR/AI grouping 协议；纯断句的全文覆盖由上游契约负责。不修改任务 B 所有的 exports 文件，不操作用户工程/设置，不宣称已复现未提供的原始失败项目。

## Acceptance criteria

- [x] validate_project 和 validate_export_view 可由 A/B 直接调用，返回不可变 errors/warnings 与 ok。
- [x] 人工改字、双语或可见轨筛选不被 ASR 全文等值规则拒绝；stale alignment 不阻断句级 SRT。
- [x] 非有限/非法句级时间、明确缺失来源及说话人引用定位到 cue；不同说话人时间重叠合法。
- [x] 验证只读，不触发对齐、工程修复或缓存写入；没有每键全工程扫描。
- [x] Studio 在建立时间轴前处理冲突；两类坏工程不替换旧会话，可进入真实救援窗口。
- [x] 有可离线回放 fixture、专项测试与恢复成本记录，真实私有 Windows 窗口已验。
- [x] 正常启动入口 quick_start 的 27 项行为检查与正常退出通过，人工稿与失败提示像素已检查。
- [x] 主任务最终冻结EXE的27项、101项整合验收通过；救援焦点输入框对比度经实际截图修正并复验。

## Current state

公共接口已交付 B，字段保持兼容。加载前后检查与 StudioReadiness 解析失败提示完成。恢复、字级动画和显示尾部建议的读取路径不再隐式重对齐手改文字；主动对齐仍可调用，极端重复文字匹配有计算上限。未知时间不按字符等分标成 measured。

## Tasks

1. [x] 落公共只读接口与测试，通知主任务和 B。
2. [x] 建立合法手改、坏引用、坏时间、坏收据和隐式 acoustic_words 五份合成样本。
3. [x] 度量并修复重复对齐；精确修改 controller load 段，保留其它 agent 的 save 改动。
4. [x] 运行相关回归并提供私有窗口证据。
5. [x] 正常入口最后复核；已向主任务交付稳定接口、精确文件清单和候选未验事项。

## Findings

- 现有 cue_words 在旧收据和当前人工文字不同后会进入 SequenceMatcher。3000 个重复字中改一个字，原 cue_words 1803.839 ms、recover_caption_words 1811.265 ms、字级预览 1837.958 ms。
- 修改后同数据：读取用恢复 0.043 ms、字级预览 0.053 ms；主动调用因匹配预算返回 alignment_complexity_limit，16.483 ms。句级文字/时间保留，失效字级信息以 warning/status 呈现。
- 1000 字主动调用仍能对齐，首轮约 201.212 ms。相同文字的后续主动对齐缓存操作码；时间始终从本次 tokens 重建，测试证明改变时钟不会拿到旧时间。
- 同文收据也可能有坏索引/时间；receipt words 和 source words 分别校验。JSON 隐式 cue-align 来源优先 caption_arbitration.acoustic_words，公共模块已按相同顺序检查。
- 既有 controller 测试选中 cue-a 而非 cue-b 的一项失败，在修改前保存的 controller 原件也复现，未把它归因于本轮。
- 老 display_tail_scaling 的 spy 只接受两个参数；更新为转发 allow_realign 参数，仍检查每条只计算一次，14 项通过。

## Decisions

- 公共结果为不可变 dataclass；cue_index 是传入范围的零基索引。报错正文不含字幕原文或文件路径。
- 接收/加载/导出边界可以完整检查，输入事件不调用。当前人工文字是字幕真值；ASR/旧收据属于证据。
- 明确句级/来源归属错误为 errors；过期或坏词级资料为 warnings，不阻句级 SRT。
- source_word_* 覆盖可选隐式对齐和 acoustic_words，导出层复用结果决定 JSON 的字级不可用说明，避免第二套规则。
- 显示/加载只做精确词级恢复；主动对齐保留，复杂度上限仅限制模糊匹配。缓存只保存至多 32 对文字的操作码，不缓存项目/时间。
- 数据契约和 schema 不变；救援界面懒加载调用任务 B 的 SubtitleRescueDialog，不在本层做自动修复。

## Blockers

用户未提供原始失败工程或 AI 原始响应，不能把合成样本等同于已重现用户整条故障。此子任务不持有冻结候选，EXE 证据待主任务。

## Progress

- 2026-10-20：读取现行模型/投影/加载实现，建立接口与基线备份。
- 2026-10-20：完成 cue_words 与 recover_caption_words 的重复文本前后量测；见 tmp/editor-diagnostics-20261020/consistency-cost-before.json、consistency-cost-after.json。
- 2026-10-20：既有词级对齐 11、razor split 16、word motion 13、letter motion 16、studio project 21 项通过；display overlap evidence 5、caption source receipts 4 项通过。各套件分进程运行，避免已知 Qt 顺序退出问题。
- 2026-10-20：最终专项 66 项通过（公共检查 38、加载/对齐 14、display_tail_scaling 14）。20 次连续编辑证明读取不调用模糊匹配；改时钟后的主动调用仍使用新时间。
- 2026-10-20：私有 Windows 桌面真实窗口 27 项通过；目录 tmp/editor-diagnostics-20261020/consistency-headed-r2，包含 manual-open.png、fallback-open.png、两类失败提示和真实 B 救援窗口。11 项真实 provider 流程的离线 FakeProvider 检查生成安全 fallback，再由生产 project_from_runtime_cues 保存并在 Studio 正常打开；不是云端调用证据。


- 2026-10-20：正常入口最终目录 tmp/editor-diagnostics-20261020/consistency-headed-normal-r3，27/27、exit_code 0、gui_shutdown true。前两次目录保留：r1 验收 handler 按可复用的 Python id 去重导致漏处理第二弹窗而超时；r2 行为通过但部分抓图早于首帧。验收改为 dialog property 并等待真实首帧，r3 图像有效。
- 2026-10-20：r3 的真实救援窗口显示低对比度：白底配近白正文，输入框仍深色；已向主任务转交 B 修其主题。故此处只确认救援入口与路径有效，未将其视觉计为通过。失败提示、手改稿和 warning 均清晰。源码产品模块稳定，可供主任务快照；EXE 验证命令为 scripts/verify_subtitle_consistency_headed.py --exe <候选路径> --output tmp/<新目录>。

## 主任务最终冻结验收（2026-10-20）

A+B候选EXE7d59cf25…、source47b740c0…：完整工作流101项、正常导出9项、数据契约/救援27项通过。源码与冻结截图均已检查；共同接口保持兼容。对应 tmp/editor-diagnostics-20261020/workflow-exe-r2、b-export-exe-r3、consistency-exe-r2。原始用户失败工程/真实模型质量仍未取得，不据合成回归宣称已解释用户所有问题。本子计划范围已完成；播放长尾/真实用户异常仍由主active计划跟进。
