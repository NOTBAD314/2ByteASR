# 模型工坊任务语义、播放头编辑与压制提醒

## Goal
落实用户附件中的模型工坊信息优化，并让普通 Studio 的 E 键编辑当前播放头字幕，压制成功主动提醒。

## Non-goals
不重做视觉系统、不重算现有有来源的参考分、不更改用户工程/设置/识别 schema、不改下载和运行后端协议。

## Acceptance criteria
- 普通模式 E 在播放/暂停时按序列播放头命中字幕；空白处不编辑旧选择；重叠轨道确定性选择；已有文本输入与复核模式编辑不被破坏。
- 实际发布成片成功后仅提醒一次，有声音和任务栏提示；失败/取消不发成功提醒。
- 工坊卡片/详情指标按任务命名，ASR 与 Aligner 明确区分；工作方式、适用范围和限制来自元数据。
- 标签最多五个；无分数不画空评分条；速度越高越快、跨任务不可比、大小不代表能力均有说明。
- 保留有来源的参考分与估算标记；Canary 可看英语指标，Omni/Aligner 无证据项不造分。
- 针对性测试、实际 UI 截图和冻结包验证通过，文档更新、分块提交。

## Current state
基线 1de688a，工作区仅既存未跟踪 .v2c/。日常包与最近 0.2.5 候选的状态需分别核验。

## Tasks
- [x] 定位与实现 E、成功提醒。
- [x] 整理结构化模型任务元数据和工坊消费。
- [x] 回归测试、真实 UI 与短成片验证。
- [ ] 构建完整独立包、包内审计、文档与提交。

## Verification strategy
所有生成工程/配置/日志放 tmp/workshop-playhead-20260923，设置 TWOBYTEASR_TEST_ROOT，Qt 单元测试逐文件运行。真实窗口使用程序化 Qt 事件及截图，短合成媒体完成一次真实生产压制。不改用户已有进程、配置或数据。冻结包独立 dist/work 路径，Build Truth 验证。

## Findings
- E 的显式分派要求 selected_cue_id 并直接打开该 cue；canvas 双击/列表双击共用编辑器，需仅改快捷键目标解析。
- 导出成功已有完成页与发布 receipt，没有主动提醒。
- WorkshopModel 已有 asr_capabilities、adapter_bindings、languages，ModelRegistry 仅管理安装健康；参考分与官方技术数据分别在 model_benchmarks/model_evaluation_metadata。
- 现有对齐 evidence caption 已为对齐精度，但详情场景标题仍取全局中文场景；普通转写仍为泛称准确度，无数据仍画中性空条。

## Decisions
优先复用序列域索引和公共播放位置；复核模式保留已锁定候选。元数据按任务扩展，不在 QWidget 按模型名特判；原有分数、来源与估算不变。

## Blockers
暂无。

## Progress
- 2026-09-23：读取用户附件、当前代码和相关活动计划，确认三部分范围并建计划。
- 源码里程碑：10 文件 136 项定向回归通过（Qt 逐文件）；新增 E 边界/重叠/锁定/复核、提醒幂等与系统失败、任务元数据与缺数据 UI 测试。
- `source-r4/runtime.json` 正常 quick_start 入口 40 项通过，实际空格播放保留旧选择后 E 切到当前 cue，提交只改当前字幕、撤销、空白提示通过。warm/plum 五模型与矮窗滚动均截图；6 秒真实 x264 成片发布一次通知，0.875 秒压制，完整解码通过。
- 首次脚本夹具误传 fps（source-r1）已修；source-r2 沙箱内系统互斥量使启动停在错误提示，仅关闭本轮进程；source-r3 默认 sizeHint 判定不考虑实际列宽误报，改用 heightForWidth 后通过，原失败留存。
- GitHub CLI 只读核实 Qwen3-ASR 官方 README（30语言/22方言、11语言对齐）与 FireRedASR2S（20+方言/口音、字词时间戳），原文在 tmp/.../sources。没有重算或补造 benchmark。
- agy 外发四张合成工坊截图被自动审批拒绝，理由是该特定外部目的地缺明确授权及 skip-permissions 风险；未绕过，改本地逐图阅读。视觉非用户审美代签，系统通知调用成功不冒称人工听音。
