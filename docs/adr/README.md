# ADR 索引（Architecture Decision Records）

普通读者可以把 ADR 理解为“为什么作出这个长期决定”。无需记住编号，按主题去[文档目录](../CATALOG.md)或[检索页](../library.html)找；项目现状仍看[当前状态](../PROJECT_STATE.md)。

- 2026-10-09：[0097 文档先让人读懂，再保留精确依据](0097-readable-document-library.md)。
- 2026-10-09：[0098 字幕按出现顺序紧凑避让，交接以可信字词收口](0098-compact-overlap-and-word-handoffs.md)。

只记录 **durable** 的架构决策（边界、所有权、协议、长期约定）。实现细节级别的决定写在当时的
exec plan 的 Decisions 节，不进这里。每条 ADR 一行索引：

| # | 标题 | 状态 | 一句话 |
|---|---|---|---|
| [0071](0071-editable-theme-scale-and-general-cue-proxies.md) | 可编辑主题整体缩放与纯cue透明代理 | Accepted | 采用即校验绑定、真实cue状态、现有placement手柄、显式本地文字精修与可丢弃透明缓存 |
| [0063](0063-caption-reference-and-source-recovery.md) | 字幕参考回执与源码分节恢复 | Implemented | 真实搜索/核验回执、前缀哈希与后缀补全、零正文区分、主预览独立采用 |
| [0061](0061-abstract-caption-components-and-motion-v2.md) | 抽象文字组件与独立候选 | Implemented | 分节组件一次展开、MotionSpec v2字组错峰、唯一时钟、默认单稿与真实阶段收据 |
| [0033](0033-cli-request-ownership-and-asr-coverage.md) | CLI请求资源与校对检查回执 | Implemented | 每请求进程树/文件/会话、完整检查ID、真实搜索来源和部分成功缓存 |
| [0031](0031-operation-budgets-and-authored-repair.md) | 操作预算与作者最小修复 | Implemented | 官方JSON文件输入、五操作预算、聚合独立错误、严格叶节点/CSS值事务及单候选再生成 |
| [0030](0030-caption-pixels-and-timely-observations.md) | 预备字幕像素与及时媒体观察 | Implemented | 32MiB真实像素预取、原子身份、非阻塞媒体观察与同Clock边界deadline |
| [0029](0029-numeric-patch-and-rendered-selection.md) | 数值patch与渲染选框所有权 | Implemented | validator白名单一次同Provider修复，完整重验；正式选框依据当前渲染主体alpha与单一坐标链 |
| [0028](0028-theme-metadata-input-and-publication.md) | 主题元数据输入与发布 | Accepted | 独占包装和名称别名单一迁移、严格id/name、一次仅元数据修复与原子保存重验 |
| [0027](0027-authored-fonts-and-production-decode.md) | 原始字体与生产解码所有权 | Accepted | 字体字节证明身份，明确字段预设覆盖，生产顺序解码退出预览邮箱，成片验证后发布 |
| [0025](0025-passive-cue-and-prepared-playback.md) | 被动cue与预备呈现 | Accepted | active与人工selected分离，后台快照/节点缓存，页面生命周期不跟随瞬时越界 |
| [0001](0001-service-layer-single-interface.md) | 服务层单一接口 | Accepted | UI 与字幕核心之间只经 `service.run_media_queue` 通信 |
| [0002](0002-playback-single-truth-source.md) | Studio 播放单一真相源 | Accepted | `playback_clock` 是唯一呈现时钟权威，transport 同源派生 |
| [0003](0003-dual-renderer-live-fidelity.md) | 双渲染器视觉管线 | Accepted | LIVE Qt 近似无条件立即发布，Remotion Fidelity 后台接管；近似 > 缺失 |
| [0004](0004-offscreen-qt-test-strategy.md) | Qt offscreen 测试与分层验收策略 | Accepted | 合成测试 offscreen 锁语义；UI/视觉结论必须 headed 像素验证 |
| [0006](0006-native-video-compositor-presentation.md) | 多轨视频原生呈现 | Accepted | Qt 合成经 mpv 位图显示，次视频/字幕/交互分槽，隐藏时清理 |
| [0007](0007-process-owned-overlay-decoding.md) | 叠加视频解码进程所有权 | Accepted | ffmpeg有界管道与代际隔离，GUI不持有Qt多媒体解码器 |
| [0008](0008-shared-video-graph-export.md) | 视频图导出 | Accepted | Native/Advanced共用预览几何与效果语义，经无损中间视频接入字幕链 |
| [0009](0009-autosave-graph-boundary.md) | 自动保存媒体图边界 | Accepted | 提交后完整DTO、会话分离、代际防迟到写及恢复图完整性校验 |
| [0015](0015-follower-real-pts-process.md) | 真实PTS独立视频进程 | Accepted | 单项目时钟驱动PyAV，decode队列16帧，最新帧与原生ACK有界 |
| [0016](0016-immutable-theme-drafts-and-browser-frames.md) | 不可变主题草稿 | Accepted | 当前请求身份、同模型Compiler、私有浏览器页与原子档案验证 |
| [0017](0017-owned-render-processes-and-stage-recovery.md) | 受控进程与阶段恢复 | Accepted | 私有隐藏Node、显式登录、音频端点有限恢复、阴影draft与AI阶段checkpoint |
| [0021](0021-asr-provider-snapshot.md) | ASR不可变ProviderSnapshot | Accepted | Stage8/9/预检/缓存同一身份，queue与request独立预算，验证AI结果才缓存 |
| [0022](0022-moss-candidates-and-display-timing.md) | MOSS候选保留与显示时间 | Accepted | 完整候选随工程保存，人工确认后离线恢复，声学未交叠时限制显示尾巴 |

新增 ADR：复制编号模式 `NNNN-slug.md`，含 状态/背景/决策/后果/证据。

- [0065 — 特效首帧所有权与字幕本体预览](0065-authored-first-frame-and-subject-preview.md)（Accepted）

- [0057 — 公开执行回执与应用 HTTP 信任边界](0057-public-execution-receipts-and-network-trust.md)（Accepted）

- [0055 — 编辑任务、方案与渲染资源边界](0055-release-blocker-ownership-and-resource-boundaries.md)（Accepted）

- [0034 — 桌面媒体接入与单实例 IPC](0034-desktop-media-intake-and-ipc.md)（Accepted）
- [0045 — 字幕时间域与独立声学身份处理](0045-caption-domains-and-speaker-identity-only-processing.md)（Accepted）
- [0052 — GIMP 作为可选编辑组件](0052-optional-gimp-cover-runtime.md)（Accepted）
- [0053 — 本地封面与自包含模板](0053-local-only-cover-templates.md)（Accepted，替代 0052 产品入口）

- [0059 — 私有自举与执行证据边界](0059-private-bootstrap-and-evidence-boundaries.md)（Accepted）
- [0060 — 源码工件与有效说话人方案](0060-source-artifacts-and-effective-speaker-plans.md)（Accepted）
- [0062 — 实际参考支撑的概念化 UI 字幕](0062-reference-led-caption-ui.md)（Accepted）

- [0066 — 共享冰体材质与确定性轻颤](0066-encased-material-and-deterministic-wiggle.md)（Accepted）
- [0067 — 可编辑字幕源码与可丢弃透明代理](0067-editable-caption-source-and-disposable-proxies.md)（Accepted）

- [0068 — 源像素动作与候选恢复尝试](0068-source-pixel-motion-and-candidate-attempts.md)（Accepted）

- [0069 — 可读源像素分层与显式时长策略](0069-readable-source-pixel-timing.md)（Accepted）
- [0070 — 字幕设计共享预算与真实活动](0070-shared-design-budget-and-honest-progress.md)（Accepted）

- [0072 — 工程像素生命周期与冻结版 Setup](0072-project-pixel-lifetime-and-frozen-setup.md)（Accepted）

- [0074 — 工程区间编辑与明确字幕实例归属](0074-project-interval-edits-and-caption-instance-ownership.md)（Accepted）

- [0075 — 任务角色快照、只读方案恢复与数字事件](0075-task-role-snapshots-and-numeric-events.md)（Accepted）
- [0076 — 片段事务预演与说话人展示身份](0076-clip-preview-and-speaker-presentation.md)（Accepted）
- [0077 — 显式字幕目标、MOSS身份与越界分页](0077-explicit-cue-targets-and-speaker-identities.md)（Accepted）
- [0078 — 播放头编辑目标、命名历史与移除检查页](0078-playhead-edit-target-and-export-affix-history.md)（Accepted；覆盖0077的E手选优先规则）
- [0081 — Mac内嵌视频与应用自有运行环境](0081-macos-video-sink-and-managed-runtime.md)（Accepted；原生构建/模型/Studio验证仍分层保留）
- [0082 — 当前词库文字校对任务](0082-current-glossary-review-jobs.md)（Accepted；固定快照、预览版本围栏与单次撤销）
# 2026-10-04 新增

[0083 工程实体确认与文字任务总时限](0083-scoped-entity-and-text-task-time.md)


- [0085 — 原生身份、独立字幕时间及实例输出](0085-native-identities-independent-timeline-output.md)（Accepted；统一Q/W事务、实例音频和持久转场定义）

- [0086 — 识别结果三层状态与独立可选搜索](0086-recognition-outcomes-and-optional-search.md)（Accepted；共享展示、缓存/范围重试和真实恢复见证）

- [0089 — 识别任务拥有独立结果与确切工程引用](0089-recognition-job-owned-results.md)（Accepted；输入SHA、job-owned工程、幂等提交、late callback与实际loaded验证）

- [0090 — 已提交词库、场景来源与分位置裁决](0090-committed-glossary-scene-and-position-adjudication.md)（Accepted；普通保存/批次快照、明确来源场景、名称规范化与模型裁决分账）

- [0091 — 应用存储归属与消费者生命周期](0091-owned-storage-lifecycle.md)（Accepted；安全删除、空闲维护、uv与开发产物边界）

- [0094 — 语义视觉体系：状态色与品牌色分离、两字面字重、最后一层公共组件](0094-semantic-visual-system.md)（Accepted；语义属性、旧字面量重映射、字重规则、真实阶段状态）

- [0095 — 剪后任务与导出绑定逐素材连续内容时钟](0095-edited-media-content-clock.md)（Accepted；逐源代理、v2任务缓存、保留原稿）

- [0096 — 字幕来源回执与可编辑呈现区间分离](0096-caption-source-and-display-intervals.md)（Accepted；验证任务恢复、多父来源、真字时间、滚动编辑）
