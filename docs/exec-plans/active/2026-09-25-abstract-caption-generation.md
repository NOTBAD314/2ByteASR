# 抽象文字优先的字幕生成机制

## Goal
修复普通 AI 字幕设计入口的默认方向、能力表达、时间线与候选等待体验。文字为主，框/薄底板为支撑，保持源码分节与唯一 cue 时钟。

## Non-goals
不精修旧骑士/小丑/木框，不改 ASR、音频、Nemotron、说话人、多视频轨、用户数据或设置 schema。不调用付费模型，不新建工程框架，不引入多代理评审。

## Acceptance criteria
- 默认抽象、字体优先；具象仅凭本次明确需求启用；旧主题兼容。
- 可组合能力经本地真实浏览器与导出验证；逐组错峰由真实拓扑展开，有界窗口，短 cue 稳定阅读，终点清理保留。
- 默认一个候选，三完整候选显式选择、有界并发；单稿取消和独立采用。
- 记录真实阶段、活动与调用数，不推断供应商内部耗时，不自动追加未授权修复。
- 候选以真实比例动画为主，详情折叠，技术与审美分开。
- 本地普通入口 fixture、Studio 播放/seek、保存重开、短片导出；新模型生成与真人审美另列待授权/待签收。

## Current state
工作区已有大量用户未提交修改。开始快照位于 tmp/abstract-caption-20260925/baseline，哈希与原 diff 同目录；只增量编辑相关文件。

## Tasks
- [x] 附件、原文、实际提示、trace 与调用链审计。
- [x] 版本化文字组件接口与 MotionSpec 拓扑错峰，补齐进退场示例能力。
- [x] 默认方向/精简缓存指导与单稿/三稿调度、取消、耗时收据。
- [x] 候选卡动画优先、折叠说明、真实任务状态。
- [x] 相关回归、真实浏览器/Studio/导出与保护清单核验。
- [x] 文档、增量交付和验收界限。
- [ ] 用户指定供应商/模型并授权后验证全新模型作品；用户明确审美签收（本轮没有代签）。

## Verification strategy
默认零模型：已有成功响应取证；本地 fixture 经生产源码协议、技术检查与预览；浏览器逐帧及连续播放；独立 tmp 数据根下 Qt/Studio 验证与短片导出。必要定向测试分文件执行，不重跑全仓。既有附件哈希保持不变。

## Findings
- 附件 HTML 已含 GSAP/MotionSpec；.cluster=20.2em×4.15em，.rank=1.7em。
- 原成功 PARAMETERS 的9条轨道只针对 board-move/knight-move/hoof-dent；正文为 {{text}}，未选 {{words}} 或 data-emphasis；没有文字轨道被编译删除的证据。
- 当前 MATERIAL_DIRECTION 与打包技能仍要求框/字/角色共同构图且排斥细框，和此次目标直接冲突。
- authored_generation 固定3方向/串行3实现，默认每稿2次自动修复；已有单稿独立采用，应保留。
- 保存 trace：首 stdout 3.536481s，首正文1197.235s，最后 stdout1254.503557s，进程1255.676280s；调用1256.156s；候选预览23.813s。实际1实现、0修复、0重做；供应商内部排队/推理时间未知。重叠时段不相加。

## Decisions
- 保留安全、完整成功终态、分节源码、预览指纹和终点硬清场；不以审美分数触发循环。
- 仅新增小范围版本化能力；不把旧主题迁移为抽象，不自动重写已选草案。
- 用安装技能中的字体、层次、seek-safe paused GSAP 方法，按需缓存精简指导；不安装依赖/塞入完整宣传片流程。

## Blockers
本轮未指定和授权新的供应商/模型调用；新生成品质和用户审美签收不能由 fixture 代替。

## Progress
- 2026-09-25：审计和保护快照完成，开始实现。

- 2026-09-25：组件/分节解析、MotionSpec v2有界字组错峰、可选强调层、单稿/三草案/有界三稿、独立取消、阶段收据和候选UI已实现。定向回归68项通过。
- 2026-09-25：实际浏览器定位GSAP自动合成导致的反向seek像素差异；v2固定force3D:false后原运动验收21项通过。三组组合的最终运行矩阵75项、源码扩展/字体回退11项通过；包含12个生产Remotion对照帧、短句/900ms/长句/显式换行、完整6秒视频、旧HTML起终点回放。字形CDP证实SourceHanSansSC-Heavy真实加载。
- 2026-09-25：首次Studio验收因旧播放按钮文字查找失败（非动画失败），已修正验收定位。最终入口等待实际查看后已推进采用/保存/重开/导出。发现既有Cubic11许可证副本LF/CRLF字节差异，字体本体相同；不顺带改资源许可证。

- 2026-09-25：最终普通入口fixture通过生成37项、独立进程重开/导出10项；实际QMovie完整播放、Studio播放/seek、保存样式/工程均有记录。压制为1080p30fps、3秒90帧（不是6秒），候选动画为6秒。修正逐字排版的行首逗号后，定向运动/生产帧21项通过；连续三cue/往返/3个生产帧与源码能力共37项通过。最终定向套件121项通过，含取消预览和空方向响应拒绝；无额外模型调用。

## 修改清单与调用链

1. `caption_material_direction` / `design_guidance` / `authored_prompt`：默认抽象文字、短方向、按需缓存指导。旧角色优先技能不再作为默认生成输入；题材名不是具象授权。
2. `source_artifact` / `caption_components`：保留原文分节；可选组件参数由宿主一次展开。结构、字面、框与节奏独立组合；仍允许安全源码。实际调用输入与原始完整成功输出保存在每次请求目录，根provider-prompt明确只是清单。
3. `theme_motion` / `motion_ownership` / 两个共享JS：v2字组错峰、受控变量、缺省关键词、短cue阅读、进退场顺序与seek一致；新组件标点与前字组保持同行，不修改正文。旧v1终点清场保持。
4. `authored_generation` / `candidate_scheduler` / `design_timing` / `design_progress`：默认1稿、3草案一次请求、完整3稿有界并发、独立取消、真实阶段及调用数。默认自动修复0、无隐式付费图审；并发不宣称省费用。
5. `authored_preview` / `theme_direction_preview` / `web_theme_fonts`：浏览器会话租用、runtime/字体缓存及失效指纹、游戏背景动画、真实字体回执与替代提示。
6. Studio AI入口/草稿控制器/候选对话框：临时选择模式与并发，不改持久settings schema；生成卡展示状态，可用稿独立采用，完整画幅优先、详情折叠，审美建议不阻断技术可用作品。
7. 三份定向验证脚本与测试；未修改ASR、音频、Nemotron、说话人、多视频轨实现或数据契约。用户原有同文件改动保留；没有reset/clean/checkout/stash，也未修改附件作品或安装包。

实际链为：`studio_ai_flow → studio_ai.request → caption_creative_pipeline.request_creative_options → authored_prompt/方向请求 → 分节实现请求 → source_artifact.to_theme → accept_authored_set/安全校验 → theme_archive_html → render_candidate_preview → ThemeConceptDialog/独立采用 → 同WebTheme进入Studio/保存/Remotion生产导出`。

## 证据与耗时

所有本地证据位于 `tmp/abstract-caption-20260925/`：

- `audit.json`：原成功输出→最终CSS/MotionSpec一致，HTML差异仅SVG标签大小写。`capabilities-final/legacy`在3秒cue重绑下复现原稿0/160/1500/2966.67/2999/3000ms，非透明像素分别323509/323797/312839/325044/324243/0，直接支持“晃动后到点清场”。未把旧稿修改成新稿。
- `capabilities-final/result.json`：三组合75项、各自完整6秒视频、显式换行/长句/关键词/短cue、9生产帧。
- `sequence-final/result.json`：最终runtime源码能力/字体回退/连续换句/前后seek共37项，含6生产帧。
- `punctuation-final/result.json`：换行补丁后的21项、6生产帧，`live-1500.png`实际长句无行首逗号。
- `studio-entry-final/result.json`：真实源码Studio普通入口47项。`new-generation-export.mp4`实际3秒短片，`direction-cards.png`卡片，`review.json`明确仅技术fixture观察、没有用户审美签收。
- `studio-entry-final-setup/local-http-calls.json`：本机HTTP方向+实现共2次，外部模型0次、自动修复0、重做0、候选并发1。
- 逐请求`timing.json`、`invocation.json`和候选`preview.json`保存相同作品全过程。以下相对方向请求起点，区间重叠，不能相加：

| 阶段 | 本机fixture实测 |
|---|---:|
| 方向请求首事件/首正文/完成 | 约16ms / 16ms / 16ms |
| 实现请求相对起点 | +37ms |
| 实现请求首事件/首正文/完成（该请求内） | 约15ms / 15ms / 31ms |
| 解析后技术编译 | 57ms |
| 技术浏览器校验完成 | +5.609s |
| 首份静态预览保存 | +7.738s |
| 首份完整动画保存 | +37.858s |
| 生成流水线结束 | +38.125s |
| 从验收进程开始首次可采用卡片 | 39.922s |
| 本次预览总耗时 | 37.688s |
| 最终3秒Studio生产压制 | 13.766s |

Windows单调时钟此环境约15–16ms粒度，保留UTC epoch原时间戳，不伪造更精细精度。供应商内部排队/推理均null。本次HTTP fixture很快，不能外推真实模型速度；旧1256秒样本的主要等待落在首正文之前，但不能据此拆成推理/队列，也不是修复循环。

## 可复现步骤

本地不付费检查（在仓库根，使用新的tmp输出目录）：

```powershell
$env:QT_QPA_PLATFORM='offscreen'
.venv-main/Scripts/python.exe -m pytest tests/test_abstract_caption_generation.py tests/test_authored_generation.py tests/test_theme_motion.py tests/test_motion_ownership.py tests/test_source_artifact.py tests/test_authored_request_assembly.py tests/test_authored_delivery_contract.py tests/test_authored_repair.py -q
.venv-main/Scripts/python.exe scripts/verify_abstract_caption_runtime.py --output tmp/caption-runtime-new --game-frame tmp/artifact-speaker-20260924/new-artwork-continue/game-frame.png
```

真实UI验收应单独进程运行，清除当前shell的offscreen设置后：

```powershell
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
.venv-main/Scripts/python.exe scripts/verify_abstract_caption_entry.py --output tmp/caption-entry-new --game-frame tmp/artifact-speaker-20260924/new-artwork-continue/game-frame.png
```

它只启动127.0.0.1 fixture与隔离桌面/配置。生成后读取`review-needed.json`，实际查看列出的图片，再写同manifest_hash的`review.json`，包括selected_id和每稿pixels_inspected/reviewer/notes/accepted/blocking；不能盲复制旧审核。脚本继续实际播放、采用、保存重开和生产压制。

用户正常使用：启动源码`quick_start.py` → 选择字幕 → AI字幕设计 → 默认1个完整候选（需要比较可改3个组件草案，明确3完整稿则选择并发）→ 填写抽象文字/框/节奏需求 → 生成字幕设计 → 播放完整动画/主体放大 → 独立采用 → Studio播放/前后seek → 保存工程/样式 → 重开与短片导出。用户点击前选定自己的供应商和模型；本代理本轮没有代为调用真实模型。

## 交付边界

- 源码机制通过本地技术验收；没有新外部模型作品，没有用户审美签收；本计划因此保留active。没有承诺1–3分钟或3–5分钟实际供应商完成时间。
- 验证了旧稿兼容、宿主组件和fixture，不能称为模型已学会设计。游戏背景原有的人物/主播头像不是新字幕生成的具象素材。
- `test_material_font_stack`额外跑时1项失败：Cubic11-OFL两个已有副本的LF/CRLF差异，字体本体字节一致；基线哈希证实不是本轮更改，不顺手改许可证资源。
- 未重新打包/替换EXE。既有大量未提交改动不混入提交；本轮增量补丁和保护核对保存在同tmp目录，供单独审阅/提交。

最后复验边界：Studio 47项闭环之后增加了仅新组件的标点同行修正；修正后通过21项运动/导出与37项连续cue/源码能力检查，未重复整套Studio入口。闭环正文无标点，定义未改。最后补充空方向响应和未知v2顶层能力的拒绝，最终121项回归通过。
