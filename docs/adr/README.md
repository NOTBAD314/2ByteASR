- 2026-11-25。[字幕 AI 思考策略由最终请求层处理](2026-11-25-cloud-reasoning-policy.md)。模型范围的策略、重试与响应证据。

- 2026-11-15：[先完成单视频，再独立交付后台工程](2026-11-15-complete-video-background-delivery.md)：任务应用级持有、逐视频可靠保存、已交付引用复用和人工编辑保护。

- 2026-11-11：[字幕导航身份与居中视口](2026-11-11-subtitle-navigation-and-centered-view.md)：主动ID/原译层、统一seek、手势、播放意图和文字输入优先。
# ADR 索引（Architecture Decision Records）

- 2026-11-10。[当前字幕集合的临时避让与用户基准位置](2026-11-10-current-caption-collision-layout.md)。基准/临时位移分离，暂停编辑立即刷新，预览与导出共享活动集合布局。

- 2026-11-09。[Studio 字幕任务按启动输入归属和提交结果计数](2026-11-09-studio-subtitle-task-ownership.md)。本地候选编号、共享修复预算、固定原始输入计数和显式提交终态。


<!-- export-first-auto-adr-20261106:start -->
- 2026-11-06：[固定导出代码、字幕资产与自动加速各自负责什么](2026-11-06-export-code-assets-and-auto.md)：分层身份、局部重叠组、字体首帧屏障和运行时自动选择；独立候选，原日常保持。
<!-- export-first-auto-adr-20261106:end -->

- 2026-11-03：[文本修改回执与加载决策的输入归属](2026-11-03-text-edit-and-recovery-choice.md)：真实提交后登记撤销、单建议局部撤回、文本范围校验、校对页退出清理与异步恢复决策。

- 2026-11-03：[源监视器、源选段与工程放置分别归属](2026-11-03-source-monitor-and-selection-insertion.md)：左侧独立源播放器、源范围快照、半开区间和单次V/A加入事务；复用现有媒体/音频图。

- 2026-11-01：[原文和译文的文本目标](2026-11-01-bilingual-text-targets.md)：字幕 ID、层、语言与轨道共同寻址；译文批量写入继续使用原记录和单一撤销事务。

- 2026-10-31：[字体选择器的真实字形与正式提交](2026-10-31-font-picker-glyphs-and-commit-boundary.md)：实际字体面、非零glyph覆盖、可见项有界缓存；浏览搜索与正式选择分开，源码候选。

- 2026-10-31：[自动双语、有效配方与渲染字体](2026-10-31-automatic-bilingual-layout-and-font-truth.md)：组锚点与独立层位置分开，完整预设替换/单字段合并，仿射循环复用栅格，导出使用实际字体；源码候选。

- 2026-10-30：[GitCode 更新档优先上传，发布说明按上一版比较](2026-10-30-gitcode-first-release-publication.md)：每次必发、中文默认，预传核验后才向 GitHub 上传与公开。

- 2026-10-30：[字幕语言策略与原文跨度由单一配置持有](2026-10-30-shared-subtitle-language-policy.md)：界面/内容/目标语言分开，所有断句消费者共用有效策略。

- 2026-10-29：[已完成近邻帧的定位确认](2026-10-29-completed-seek-frame-acknowledgement.md)：保持实际解码帧，只在当前世代、完成事件和有界距离内免除错误超时等待。

- 2026-10-28：[词库校对按字幕行保存“已忽略”](2026-10-28-proofread-row-decisions.md)（源码验收）：状态关联 cue ID、正文版本与建议；忽略可撤销并进入“已修改”，不算采纳或改字。

- 2026-10-28：[录音文件识别默认用服务商临时空间，自己的 OSS 改为可选](2026-10-28-filetrans-temporary-space-by-default.md)（修订 0112 决定 1、2；源码分支，未打包）：教程默认不出现「建 OSS」，没有 Bucket 的 `auto` 走临时空间；已设好 OSS 的照旧，有 Bucket 没 AccessKey 的开始前停下。
- 2026-10-26：[0150 链接下载以媒体、轨道身份和原稿收据接入工程](0150-link-download-source-receipts.md)（开发源码，Windows 实际下载/编辑/导出验证；未替换日常）。

- 2026-10-24：[0149 返回主页保留工程，首次工作台按步骤创建](0149-home-suspends-studio-and-incremental-entry.md)（源码实施，验收状态见本轮计划）。

- 2026-10-22：[0145 编辑的成本只和改动有关（冻结数据按对象共享、自动保存写检查点加增量、重活进常驻工作进程）](0145-edits-cost-what-they-change.md)（10-22 21:50 随日常换入，EXE `b9260c23…`）。
- 2026-10-22：[0144 桌面程序的垃圾回收只在界面线程做（关掉 Python 自动回收，界面线程按同样阈值回收）](0144-garbage-collection-only-on-gui-thread.md)（源码完成，等换入日常）。
- 2026-10-22：[0142 拆分字幕时译文跟着拆（本地估计、标需更新）；刀片切在字的声音中间时移到字界](0142-split-divides-translation-and-razor-snaps-to-words.md)（10-22 14:37 随日常换入）。

- 2026-10-20：[0139 实际请求用量与当次费率快照](0139-api-attempt-ledger-and-price-snapshots.md)、[0140 姓名作为显示与输出视图](0140-speaker-names-as-display-view.md)。

- 2026-10-20：[0137 SRT 保留正文并独立回读，字幕救援沿用保存文字与当前时间轴](0137-srt-readback-and-subtitle-rescue.md)（独立测试包与完整应用候选分别验收）。

- 2026-10-19：[0135 西、德、法、葡、意、俄共用按词断句器，各带词表](0135-european-languages-share-the-word-breaker.md)（源码，未打包；补充 0114 英语、0134 韩语）。
- 2026-10-19：[0133 Montreal Forced Aligner 作为实验字幕时间轴：自己的 conda 运行环境，接口与 Qwen 对齐器相同](0133-mfa-experimental-timeline-conda-runtime.md)（源码，未打包；只用于中文、日语，英语韩语仍用 Qwen3）。
- 2026-10-19：[0134 韩语任务语言：按词（어절）断句，Qwen3 对齐，Netflix 韩语长度](0134-korean-task-language-and-word-based-line-breaking.md)（源码，未打包；补充 0114 英语）。
- 2026-10-19：[0132 繁体中文字幕在交付前转换一次，字词时间匹配不分简繁](0132-traditional-chinese-subtitles-converted-at-delivery.md)（源码，未打包；首页字幕语言分简体中文 / 繁体中文，本机 OpenCC 词典转换；下午补：工作台“简繁”转换已有工程，繁體工程的词库比对与复核不分简繁）。
- 2026-10-17：[0130 视频转场效果共用一套画法，接缝记录用可选 `look` 字段](0130-video-transition-looks-shared-painter-and-look-field.md)（源码，未打包；推移模糊、甩镜、缩放模糊、闪白、色散故障、拉伸）。
- 2026-10-17：[0129 运行环境跟随程序文件夹；模型和运行环境可在应用里移到其他磁盘](0129-runtimes-follow-program-folder-and-in-app-move.md)（源码，未打包；补充 2026-10-14 模型跟随程序文件夹与 0125）。
- 2026-10-17：[0128 逐词字幕使用实测时间，动效独立于外观且按明确范围提交](0128-speech-timed-caption-motion.md)。

普通读者可以把 ADR 理解为“为什么作出这个长期决定”。无需记住编号，按主题去[文档目录](../CATALOG.md)或[检索页](../library.html)找；项目现状仍看[当前状态](../PROJECT_STATE.md)。

- 2026-10-09：[0097 文档先让人读懂，再保留精确依据](0097-readable-document-library.md)。
- 2026-10-09：[0098 字幕按出现顺序紧凑避让，交接以可信字词收口](0098-compact-overlap-and-word-handoffs.md)。
- 2026-10-10：[0099 重叠字幕取最低空位，不再一直往上叠](0099-overlap-stacking-reuses-lowest-free-row.md)（取代 0098 的向上排列一条）。
- 2026-10-10：[0100 界面缩放只放大程序界面；校对页每个修改立即写回工程；大页面按需构造](0100-interface-zoom-and-immediate-proofread-writes.md)。
- 2026-10-10：[0101 剃刀按实测字词切分，预览画在字幕块内](0101-measured-word-razor-and-in-track-preview.md)（取代 0046 的“无证据按比例分配”与大预览卡）。
- 2026-10-10：[0102 识别结果的交付核对与重新打开核对分开；校对建议按完整名字成组；搜索结果里选字批量替换](0102-delivery-vs-reopen-reference-and-proposal-groups.md)（补充 0100 的校对页写回与批量替换）。
- 2026-10-11：[0103 元件级程序内更新与签名更新清单](0103-component-updates-and-signed-feed.md)（取代停用的 ZIP 热替换；Setup 仍是唯一新安装入口与完整主程序包回退）。
- 2026-10-13：[0108 公开主线 PR #2 与开发线合流：采用字体同步与压缩包忽略，审计模块留在程序包内](0108-public-pr2-reconciliation.md)
- 2026-10-14：[0114 英语是一种任务语言；英文字幕按单词断句，走独立的断句与成片步骤](0114-english-task-language-and-word-based-line-breaking.md)（源码，未打包；扩展 0105 决定 1 与 8）。
- 2026-10-14：[0112 录音文件识别的正式路线是自己的 OSS；服务商临时上传只作“仅供试用”；云端时间按服务商的实测粒度保存](0112-own-oss-is-the-filetrans-route-and-honest-provider-timing.md)（源码，未打包；取代 0111 决定 4）。
- 2026-10-14：[0113 大陆无代理下载：国内固定来源、第三方镜像作最后备用、换源不重下](0113-mainland-auto-sources-and-third-party-mirror-fallback.md)（源码，未打包；修订 0107“第三方镜像只能手动选择”）。
- 2026-10-14：[0115 新安装的模型默认下载到程序所在文件夹](0115-model-downloads-default-beside-the-program.md)（日常 r10；已有模型不搬）。
- 2026-10-14：[0116 「匹配文稿」只用字级时间戳对齐用户自己的文稿](0116-script-match-uses-word-timestamps-only.md)（日常 r10；工作台用已有字词时间，首页只跑 FireRed 字级时间）。
- 2026-10-14：[0117 Windows 随附的 FFmpeg 只用构建脚本与依赖提交全部公开、固定的构建](0117-bundled-ffmpeg-from-pinned-public-build-scripts.md)（开发树已换为 BtbN 月末构建；首个随附版本待定）。
- 2026-10-14：[0118 CUDA 版 PyTorch 由应用自己下载：看得到进度、暂停可续传、慢时中途换镜像；下载源选择也管运行环境](0118-app-fetches-cuda-pytorch-resumable-with-live-source-switch.md)（源码，未打包；取代 0.7.1 开始前的 8 MB 测速）。
- 2026-10-14：[0119 界面主题＝冻结颜色表＋主题特征表；深浅色看背景亮度，不按主题名分支](0119-themes-are-tokens-plus-traits-not-key-branches.md)（源码，未打包；新增 10 套主题与外观页主题画廊）。
- 2026-10-14：[0120 GitCode 作为第二个正式发布来源：程序内更新同时问两边，官网按地区选，发布后同步](0120-gitcode-mirror-for-updates-site-and-releases.md)（源码分支；官网待上线）。
- 2026-10-15：[0121 无边框主窗口保留系统窗口能力，并自己检查是否还在屏幕内](0121-frameless-window-keeps-native-behaviours-and-checks-its-screen.md)（源码，未打包；最大化窗口被移到别的屏后回到屏内、最小化还原回原屏、单击标题栏不还原）。
- 2026-10-15：[0122 twobyteasr 按功能分子套件，根目錄只留外部程式直接載入的模組](0122-feature-packages-and-root-allowlist.md)（10-15 18:26 已併入共享工作區；搬移由 `scripts/module_moves.py` 依對照表重放）。
- 2026-10-17：[0127 线上词库：一个 Git 仓库加签名目录，GitHub 为源、GitCode 镜像；安装成普通个人词条，更新不碰用户改过的行](0127-online-glossary-hub.md)（源码，未打包；线上仓库已发布首批 7 个词库）。
- 2026-10-17：[0126 本机 MCP：Claude Desktop 开着时不写它的配置、可写入 Claude Code 用户配置；术语库工具经程序内批准保存](0126-mcp-client-config-quit-first-and-glossary-tools.md)（源码，未打包；补充 0106、0111 第 5 条）。
- 2026-10-16：[0125 运行环境文件夹自动清理：旧版本运行环境自动删除、装完立刻维护下载缓存、存储页按实际占用显示](0125-runtime-storage-automatic-cleanup.md)（源码，未打包；取代 0118 第 7 条“装完保留安装包”）。
- 2026-10-16：[0124 字幕里的数学公式：`$…$` 写法、开关存在工程里、只用一套 KaTeX 排版、含公式的字幕不走 ASS](0124-math-formulas-in-captions.md)（提议；没写代码，排版引擎待出图验证）。
- 2026-10-15：[0123 没填 API Key 的文字 AI 步骤，这次任务改用本地规则，而不是拒绝开始](0123-text-ai-step-without-key-runs-locally.md)（源码，未打包；只认“没填”，其它配置错误照旧拦下；已保存开关不变）。
- 2026-10-13：[0111 首页按实际状态提示下一步；标点是显示与导出样式；快捷键只有一份定义；录音文件识别默认用服务商暂存上传；MCP 连接分清“已写入”与“已连线”](0111-onboarding-display-punctuation-shortcut-registry-mcp-connection.md)（源码，未打包；修订 0109 轮“录音文件识别必须自备 OSS”）。
- 2026-10-13：[0110 MOSS 能放下就整段；放不下按本机显存与上下文分成几个大窗口，跨窗口用声纹拼接](0110-moss-context-windows-for-long-audio.md)（修订 2026-10-06 的“一律整段”）。
- 2026-10-13：[0109 云端识别不依赖本地运行环境；时间来源如实标记；对齐后端可替换；Mac 本地用独立 MLX 运行环境](0109-cloud-recognition-without-local-runtime-and-honest-timing.md)（源码，未打包）。
- 2026-10-12（深夜）：[0106 本机 MCP 只经运行中的程序读写、修改须程序内批准；说话人主要/次要分组只改时间轴显示](0106-local-mcp-single-writer-and-speaker-role-groups.md)（2026-10-22 晚修订：默认只留字幕最多的两位各一轨、其余一轨，个数可在应用设置改）。
- 2026-10-12：[0105 识别任务按语言分流；日语字级时间只取对齐模型实测；译文与原文分开记录](0105-task-language-forced-alignment-and-bilingual-records.md)。
- 2026-10-11：[0104 Q/W 自动目标取播放头处或最近的字幕；生成剪辑时字幕随剪辑走](0104-qw-auto-target-and-generated-edit-captions.md)（取代 0077 中“自动高亮不占用字幕目标”一条）。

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

- [2026-11-01 — 播放器通信失败的有界恢复](2026-11-01-bounded-player-recovery.md)（Accepted；单一恢复 worker、实例/连接/媒体证据、外部窗口响应检查）

- [2026-11-01：字幕编辑身份与播放结果交付](2026-11-01-caption-session-and-delivery.md)

- [字幕实例拥有显示期内的自动避让位置](2026-11-10-stable-caption-instance-layout.md)

- [长期应用监听共用事件分发入口](2026-11-15-shared-application-event-dispatch.md)

- [用户改动与应用截图的归属](2026-11-16-user-overlay-and-window-images.md)（2026-11-16）。
