# 0082 当前词库文字校对任务

Status: Accepted（2026-10-04）

## Context

识别成功缓存属于旧任务的词库/模型快照。失败联网核验的重试不能静默更换快照，也不能替代用户更新词库后的文字重校对。Studio 的人工编辑须先预览，再由用户选择写入。

## Decision

沿用 FindReplaceDialog「应用术语库」及服务边界，建立独立 current_glossary_text_review。启动时复制工程原始转写、选择范围、规范词完整内容/修订及校对角色配置；复用生产候选和安全裁决，不运行 ASR、搜索或清空缓存。当前 legacy 全局 RuntimeContext 由 operation lock 互斥拥有，已有识别/校对未结束时拒绝另一任务，不能跨工程串写。

预览绑定工程对象、ID、版本、文本/时间/身份指纹及词库 digest；线程完成时和应用时均检查。取消、新编辑、换工程或词库修订使旧预览失效。选择写入通过单个 BatchReplaceTextCommand，同时维护派生文字映射和 generation_metadata.glossary_review_jobs，撤销/重做恢复全部相关字段。原始 ASR、说话人及时间不改；文本模型证据不升级成听音结论。

## Consequences

旧任务重试继续使用其 RunOptions 快照。新文字任务留有 parent_snapshot_digest、job_id、provider 和候选采纳/拒绝记录，保存重开可追溯。现有 schema 的可扩展 metadata 被使用，无工程格式迁移。全局上下文未重构为线程局部上下文；互斥门是当前明确边界。
