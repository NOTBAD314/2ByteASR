# ADR 0022 — MOSS 候选保留与显示时间边界

状态：Accepted，2026-09-10。

## 背景
AUTO 的持续度筛选与 host_priority 的独立文字支持门会排除持续标签。此前 Studio 仅持有筛后 cues/speakers，无法在不重新识别的情况下人工恢复；显示尾巴也可能制造本来不存在的跨说话人重叠。

## 决策
- 在 Stage 5 之前复制原始 MOSS 段到 RuntimeContext，归档到工程既有 `generation_metadata.speaker_recovery`。不升级工程 schema，不修改 Recognition/ProviderSnapshot/缓存身份契约。
- 主要/节目/忽略/待确认是用户选择；持续度仅触发确认，不证明真人身份。AUTO 仍为 0，人数约束复用既有设置。
- 旧工程仅读任务报告指定的 MOSS 缓存，并核对媒体路径、大小、mtime；下次工程保存携带完整候选。失败显示错误与缓存选择入口，不写源缓存。
- 恢复服务只筛选已确认标签，复用已有字幕、样式与编辑结果。新增标签保留 MOSS 原文和自然段，超过 5 秒时只做本地显示拆分并标记估算/待复核；声学证据始终为原始 MOSS 段。无 ASR、声纹或 Provider 请求。
- 恢复、轨道数量、角色选择、证据、隐藏候选的旧字幕以一个 Undo command 提交。原始候选不因撤销或筛选永久丢失。
- 显示区间与声学区间分离。只有证据确定声学未交叠时才裁显示尾巴；真实交叠与不明证据保留。FireRed degraded 时强制用 MOSS，不能让遗留的正置信度字段覆盖失败事实。

## 后果

2026-09-10用户确认修订：人工已选main为最终标签权威，旧预计人数和其它未确认候选均只提示，不得阻断应用。`unconfirmed_candidates`单独保留；`needs_confirmation`在已应用后清除，编辑草稿另用“待应用”。原始speaker ID不变，`display_labels`按累计语音时长、段数、首次出现时间稳定编号；默认speaker.name同步显示编号，实名保留；SRT分轨消费独立映射。恢复失败回滚metadata/evidence/order/speakers/cues，Qt槽中的异常必须作为具体错误返回管理页面，不能静默保留单轨。
工程可携带原始候选独立于外部缓存继续恢复。新加入标签的校对、字级时间及真人身份仍可能需要人工复核；本服务不声称模拟选择是身份认定。长段本地显示拆分不是新声学对齐结果。

## 证据
`tests/test_speaker_recovery.py`、`tests/test_display_overlap_evidence.py`；`tmp/speaker-recovery/headed-final` 的真实70段/6标签副本、20项窗口门与原数据哈希；原始 Stage 5 函数的只读 JSON 回放在 `tmp/speaker-recovery/regression/real-stage5-read-only.json`。
