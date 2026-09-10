# 后续最小实施计划（待审阅，不自动实施）

2026-09-10。本轮用户确认只审计；下面是可选后续工作，不是本轮已完成的修复。详细文件行号与证据分别见三个审计报告。

## 下一轮唯一推荐切片：Stage 9 配置、发送、缓存使用同一身份

问题有直接离线反证：Stage 8读取当前DeepSeek配置，Stage 9仍可能持有旧CLI配置，日志与缓存却标当前模型。先修这个最小一致性问题，再讨论速度、并发或断句美学。

**结果约束**：UI选DeepSeek时，Stage 9必须实际使用OpenAI-compatible HTTP；选CLI时使用明确对应CLI。一次任务冻结同一份配置，排队、重试、日志、缓存保持一致。已成功polished缓存可以复用，禁止重跑1–8阶段、删除用户缓存或加长timeout掩盖问题。

| 文件/函数 | 改动范围 | 必要短验收 |
|---|---|---|
| `twobyteasr/grouping.py::call_grouping_api/group_subtitles`，必要时`segmentation.py` wrapper | 消除导入时旧settings引用；本次run冻结动态真实配置 | Grok→DeepSeek与反向；独立与统一配置；排队中改设置不污染当前批 |
| `ai_providers.py::provider_for_stage/adapter_for_stage`、`provider_service.py::submit/_execute` | 发送前输出脱敏resolved身份，区分queue/transport开始及错误分类 | HTTP与CLI route、空响应、格式/文本拒绝、排队与执行超时不混名 |
| `cache.py::cache_stage_signature/run_cached_api_batch` | 与发送共享resolved身份；含protocol/transport/prompt version；仅grouped签名升级 | 模型/host/protocol/transport/prompt变化均隔离缓存；fallback不入缓存；旧文件原样保留 |
| 必要routing/cache回归 | 真实配置重绑路径和不可变身份的短例 | 测试秒级；不增加长时ASR或UI全量运行 |

首轮先不统一Stage 8调度、不改现有数字boundaries协议、不调整DeepSeek并发、不重写所有Provider。发送开始时间与排队时间先独立观测；是否把排队预算移出timeout及采用独立connect/read/total预算，依据本轮已证实机制另做清晰边界，不以直接加秒数代替。

风险：旧成功partial可能已被错误provider写到新模型身份下，因此不能无条件复用旧grouped键；按新逻辑版本隔离并保留旧文件。只对新请求生效，不变更Recognition结果schema、工程格式或用户配置契约。回滚：代码和对应测试作为独立commit可revert；旧缓存没有被删除，polished版本不改变。

真实验收在实施获准之后进行：仅从已有polished重放最长失败批3，先并发1，记录resolved adapter/host/model、queue、HTTP status、TTFT、response bytes和validator。必要时同请求direct对照，所有真实请求累计最多3；不为了用满次数请求。本次审计已用0次。

## 之后可独立选择的时间轴改进

| 切片 | 文件/函数 | 验收重点 | 风险/回滚 |
|---|---|---|---|
| 接话时收敛人工显示尾巴 | `timing.py::normalize_cue_times/extend_cue_tails_by_speaker`，`pipeline_runtime.py::finalize_cues` | A→B不新增重叠，原始叠说保留；三人嵌套；量化；原文与cue顺序守恒；阅读预算不能强推迟B | 区分可信声音/均匀字时间/unknown；只动自动显示补偿，原工程不自动裁切，独立commit |
| 宽热区及拉伸反馈 | `studio_timeline.py::_cue_at/mouseMoveEvent/mousePressEvent/_flush_timing_preview/paint` | 边缘内外各10–12逻辑px候选，水平双箭头和hover高亮；窄cue两端均可用；锁定、工具、DPI、取消Undo | 扩大热区可能抢占移动，必须共同hit-test和窄cue规则；独立commit |
| 清楚稳定的磁吸 | `studio_timeline.py::_snap_time/_paint_timing_guides`，`studio_timing.py::snap_candidates` | 起终两端/多选；内容宽度换算；吸住/释放滞回；目标标记+标签；关闭/取消；剪后时域 | 防跳跃与自吸，全局cue扫描改附近候选；保留现有开关，独立commit |

每项先用本轮tmp短fixture扩展验证，真实headed检查图形与cursor事件；最终用户运行的是EXE，源码通过后仍不冒称旧EXE已经变化。新包只在后续明确允许构建时再做。

## 主题V3待后续授权

主题分支首个切片为Balatro局部视觉系统→既有paused GSAP运行时：同句、同背景静态hero先审；修正原档案遮字与缺字体验，不移植infinite/setInterval/旧定位。通过后验证短动作和一次3秒静音导出，再考虑新的北极熊资产。

文件边界及风险详见 [AI_CAPTION_PIPELINE_V3_PROPOSAL.md](AI_CAPTION_PIPELINE_V3_PROPOSAL.md)：新增作者DesignSpec/AssetManifest、可信resolver，增强偏好和选择记录；编译到现有WebTheme，不先更改工程契约。技术和审美状态分开，零检查不可放行，用户未选择不推进第四方向。

停止门：审阅并明确选定切片后才建立生产active plan并实现。本轮完成的是审计文件和证据，没有任何修复在生产代码生效。

IMPLEMENTATION NOT STARTED — WAITING FOR USER REVIEW
