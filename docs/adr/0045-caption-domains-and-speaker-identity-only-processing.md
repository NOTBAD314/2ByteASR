# 0045 — 字幕时间域与独立声学身份处理

状态：Accepted（2026-09-20）

## 背景
mpv 原生 ASS 消费 source 域字幕，Studio 合成层按 timeline 域选择 cue。共享同一投影 DTO 并重新构建运行索引会产生 ID/时间二次映射。另一方面，普通 API 缺失 speaker 不构成再次执行完整 ASR 的授权策略。

## 决策
- `SubtitleRenderRevision.cues` 保留 source 投影，`timeline_cues` 明确供 LIVE 准备使用。派生 DTO 不再次执行项目时间映射，持久化仍保存原始作者 cue。
- cue文字/样式事务也必须刷新播放投影视图，源编辑lookup更新不代表投影副本已更新。
- 单 cue 预览错误保留作者主题，临时使用基础文字；共享合成任务错误不杀工作线程，同一场景至多重试一次，随后让原生基础预览持有前景。新场景可以恢复。
- 原生 speaker 标签保留请求域身份，0/单标签均有效。Filetrans 只在用户显式选中时切换精确模型，不以参数降级为由关闭 diarization。
- 默认缺标签路径只执行 VAD 窗口/ECAPA/聚类，不执行文字转写。完整 MOSS 必须显式选择。ECAPA 输出为匿名、待复核身份，无法证明主播身份；无可靠身份的片段归档可恢复。
- 身份变更复用最终 cue 文字和时间。合并/忽略/恢复共享原始标签缓存与 undo；人工确认优先，重复应用不得复制 cue。新 API 工程禁止从 MOSS 原文替换已生成文字。

## 后果
增加一个结构共享的 timeline cue 集合与音频/模型/参数校验缓存。原生接口与声学模型仍需人工听辨；匿名聚类与说话人身份准确率分开验收。所有新候选数据留在现有 extensible metadata，不升级用户工程 schema。

## 证据
[本轮计划](../exec-plans/completed/2026-09-20-caption-stability-fast-speakers.md)、`test_caption_scene.py`、`test_fast_speaker_policy.py`、`test_speaker_recovery.py`；真实服务与GUI记录在计划指定的隔离目录。
