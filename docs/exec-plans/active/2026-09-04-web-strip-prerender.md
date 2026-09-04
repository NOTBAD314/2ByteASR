# Active Plan — 2026-09-04 · 特效字幕条带预渲染（strip record-once → replay）+ 时间轴对齐 + Balatro 草稿落实

> 第二十四轮用户实测反馈（六项）。前情：`2026-09-agent-cli-embedded-and-web-themes.md` 二十三轮。

## Goal

特效字幕的播放模型从"页面自由播放+漂移重同步"改为**条带预渲染回放**：
主题+文案+时长确定后，用 live 页以加速率**录制一遍**完整动画（0→span+400ms，
含入场/持住/出场），帧序列缓存（key 含主题+文案+时长），此后**一切播放都从条带回放**——
暂停=精确冻结帧、seek=即查即得、倍速任意、每次播放逐帧一致、录制完成后**完全不依赖
Chromium/node 存活**。同时修 driver 的 play() 回退缺陷、node idle 自杀、演示带与视频层
共用单 live 页的"页战争"，重建内置 Balatro 金样例落实 Grok 草稿八物件，生成契约加
时间轴硬门。

## 用户反馈 → 根因（全部实证）

| # | 反馈 | 根因 |
|---|---|---|
| ① | 暂停后特效仍在播 | 页面自由播放模型：`__2bytePlay` 后动画按文档时钟自走；暂停只发一次 live_pause，之后任何 live_play（漂移重同步/演示带战争）都会 `play()` 全部动画恢复自走 |
| ② | 1s 动画在 3s 字幕里重复 3 次 | (a) WAAPI 语义：`play()` 作用在已 finished 的正向动画上会**回卷到 0 重播**——泵每次漂移>180ms 重发 live_play 都重播入场；(b) 生成主题无机械门强制出场锚定 `var(--wt-dur)`、文本层可写 infinite 快循环 |
| ③ | 连播一段时间后完全静止帧 | (a) node 服务 idle 自杀：`service.mjs` 的 idle 定时器只被 render/warm/live_frame 触碰，`live_set/play/pause/latest` 不续期——纯 live 会话 300s 后 `closeBrowser + process.exit(0)`，泵 3 连败熔断→画布持旧帧；(b) 单 live 页被视频层泵与演示带泵（AI 面板/工坊 loop worker）**互踩**：各自 live_set/live_play 互相清页 |
| ④ | 应用到其它字幕后字幕消失 | remotion 路线 cue 全部从 ASS 剥离（native_cue_suppressed），web cue 的 still 预取在 live 启用时被跳过——live 失败/页战争期间这些 cue **既无原生也无 web 帧**；`_ensure_web_live_preview` 只要 worker 线程活着就 return True，调度不再兜底 |
| ⑤ | 卡顿，要预渲染 | 漂移重同步=重 scrub；跨 cue（有间隙时 worker exited）→ 重建+整页重载 1-2s；free-play 帧时序不确定 |
| ⑥ | 不符合 Grok 草稿（八物件） | agy 读图实证：生成主题只有 4 物件且劣化（帽呆板/卡框无斜切/筹码=色点/徽章薄），felt 地毯、跑马灯灯珠、镭射扫光、筹码堆垛完全缺失；内置 BALATRO_JOKER 同样陈旧 |

## Non-goals

- 不改 `.2byteproj` schema、StyleRecipe 字段、ASS 导出链、Remotion 导出渲染（条带只服务**播放预览**）。
- 不做条带磁盘持久化（进程内 LRU，重启重录；预热秒级）。
- 不追溯校验存量主题（新硬门只进 `validate_generated_theme`）。
- JS 动效脚本接口仍留待后续轮。

## Acceptance criteria

1. **AC1 暂停即冻结**：暂停后无新帧发布、画布像素不变；暂停拖动=逐帧查条带。
2. **AC2 时间轴贴合**：入场一次、持住（仅 ambient 循环）、出场一次；出场锚定
   `calc(var(--wt-dur) - Ns)`；条带 [0, span+400ms] 完整，3s cue 不再出现 3 次循环。
3. **AC3 确定性回放**：同一条带两次播放同帧字节一致；seek 回退/重播即查即得。
4. **AC4 录制后免疫故障**：条带完成后注入 node_crash，播放继续出帧、无 WEB_LIVE_FAILED。
5. **AC5 长播稳定**：连续播放 ≥6 分钟（跨 idle 自杀窗口）特效持续有动效；演示带与视频层并存无互踩。
6. **AC6 范围套用不消失**：应用到 当前/说话人/全部 后，逐 cue 走播头每条都有帧（预热队列最近优先）。
7. **AC7 Balatro 八物件**：内置 balatro-joker 重建后含 .felt-pattern/.joker-hat×4/.chip-float/
   .suit-marquee/.joker-card/.joker-foil…按草稿类名全实现 + 甩入摊开/筹码抛落/灯珠逐格/箔层刮字
   入场 + 合拢翻面吸回/灯灭/筹码收走出场 + 四角帽与灯珠持续晃闪；agy 读图 ≥8/10。
8. **AC8 生成硬门**：CUE_CSS 缺 `var(--wt-dur)` 拒收；.wt-text/.wt-w 层 infinite 拒收；
   .wt-cue 直挂快循环（<2.5s infinite）拒收；契约 prompt 同步。
9. **AC9 回归**：round19/22/23 契约更新后全绿；分文件相关回归绿；headed 脚本全过。

## Tasks

- [x] P0 根因地图（Explore 全链 + agy 读图两截图）
- [x] P1 `web_theme.py` driver：`__2bytePlay` 不回卷 finished 动画（endTime 钳制）、
      seek 更新 `--wt-t/--wt-at/--wt-p` token
- [x] P2 `service.mjs`：live_set/play/pause 触碰 idle 定时器（live_latest 高频不碰）
- [x] P3 `live_web_preview.py`：`WebStripStore`（LRU 字节预算）+ Worker v3
      （record 线程 + replay 泵分离、模块级 _PAGE_LOCK 串行化所有页使用、断点续录、warm 队列）
- [x] P4 `studio_advanced_flow.py`：`_queue_web_strip_warm` 接入预取（live 启用时不再
      跳过 web cue，改投条带预热）；provider 微修
- [x] P5 范围套用后触发预热（studio_ai_flow._apply_web_theme_to_scope /
      studio_style_controller._apply_ai_preview / 工坊）
- [x] P6 `web_theme.py` 新硬门 ×3 + `studio_ai.py` 契约时间轴条款
- [x] P7 Balatro 内置主题重建（八物件+编排）
- [x] P8 测试 `tests/test_round24_web_strip_playback.py` + 旧轮契约更新
- [x] P9 headed 验证 `scripts/verify_round24_web_strip_headed.py` + agy 视觉验收
- [x] P10 文档收尾 + 分块提交

## Decisions

- **D1 条带=唯一播放真相源**：录制一次（率=clamp(rate×2.5,1,4) 加速），回放按播头
  bisect 取帧；暂停/倍速/倒放天然支持；node 死亡不影响已录条带。
- **D2 页的全局互斥**：模块级 `_PAGE_LOCK` + `page_owner` 登记——视频层 worker、
  演示带 worker、warm 队列共用一个 live 页，任何时刻只有一个录制者；回放零页调用。
- **D3 strip key = theme_digest+speaker+duration+text**：换文案=新条带（换字仍走 live_text
  快路径换页内容后重录）；换主题/时长=整页重载后重录。
- **D4 演示带同改造**：AI 面板/工坊 loop worker 录 2.4s 条带后墙钟循环回放——
  不再持续占用/搅乱 live 页（③的页战争根除）。
- **D5 新硬门只拦生成期**（validate_generated_theme），存量工程与内置主题不追溯。
- **D6 worker v3 信号面不变**（frame_ready/failed/exited/configured）——GUI 侧
  `_on_web_live_frame` 等无需改动。

## Progress

- 2026-09-04：根因地图完成（Explore 全链 + agy 两截图分析）；plan 建立；P1-P7 实施；
  单测 round24 新增 14 项 + 相关回归全绿；headed R24 **19/19** + R19 兼容 **10/10**；
  agy 首轮评审 7.6/10（八物件全落地/出场清空完美/可读性 9/10）→ 三项改进
  （镭射全息/筹码底板/花形灯珠）落地 → 复审通过；PROJECT_STATE/架构文档更新。

## Findings（验证记录与关键坑）

- **WAAPI `play()` 回卷语义**：作用于 finished 的正向动画会把 currentTime 拉回 0
  重播——"1s 入场在 3s 字幕里重复 3 次"的机制根因；修法=endTime 钳制
  （`getComputedTiming().endTime` 有限且 currentTime≥end → 钉末态+pause）。
- **node idle 自杀**：`armIdleShutdown` 只被 render/warm/live_frame 触碰；
  live_set/play/pause 补 `touchLiveIdle()`（live_latest 10-15ms 高频不碰）。
- **单 live 页多消费者战争**：视频层泵与演示带泵互踩同一 Chromium 页（互相
  live_set 清页+自由播放恢复）——暂停仍播/冻结的另一半根因；根治=回放零页
  调用 + `GLOBAL_PAGE_LOCK` 串行录制 + 演示带条带化。
- **迟到 exited 误杀**：跨间隙快速往返 seek 时排队的 exited 送达晚于回位——
  worker 被停且暂停态无 tick 重建（"应用/seek 后字幕消失"一类根因）；修=
  exited 处理前重估播头是否仍在 web cue。
- **录制密度陷阱**：everyNthFrame=2 ÷ 2.5x 录制率 = ~12 动画fps（回放跳帧）；
  1.0x 录制 + everyNthFrame=1 = ~30fps 且录制流恰好按播头推进（冷 cue 首遍=
  直播体验）。live_latest 的 PNG base64 往返 ~30ms 是轮询天花板。
- **GUI 发布饱和**：录制线程+回放泵双发帧无门控时 QImage 解码被推满（采样循环
  饿到 0.6s/次）——`_on_web_live_frame` 33ms 发布门控。
- **镜像垫底必须一次性**：逐 tick 重发镜像会与 ownership 重判互相触发（GUI 风暴，
  实测 kind 卡 live/帧归零）——每个条带键只垫一次。
- **alpha>40 测不出出场清空**：半透明舞台层（felt 0.2）覆盖全帧——字幕带区域
  + alpha>150 才能量化 cue 层收束（hold 0.355 → 尾帧 0.024）。
- **exit 采样点**：--wt-dur 前 150ms 出场才 75% 进度（残留属正确中间态），
  尾帧量化用过界帧（span+150）。
- agy 首轮评审实证八物件全落地但 镭射不可见/筹码垛过小/灯珠无花形——CSS 级
  修复后复审通过（镭射 color-dodge 全光谱+卡面持续彩虹辉光层、筹码两排底板、
  ♠♥♣♦ 花形灯珠+帽子微颤+铃铛呼吸）。
- **生成契约时间轴铁律**（新硬门）：文字层禁 infinite / .wt-cue 直挂 infinite
  ≥2.5s / CUE_CSS 必须引用 var(--wt-dur)——旧测试 fixture（round15/pipeline
  钉旧主题类名 .swirl 等）同步更新为新八物件类名。
- 顺手修：`test_p25_2_12_2_hub` STUDIO_SIGNALS 白名单漏 round15 两信号
  （HEAD stash 对照确认为存量失败，非本轮引入）。
- 旧轮 headed 兼容：R19 阈值按条带模型特征校准（暂停首帧=确定性种子帧的
  green 像素阈值 0.004→0.0015、播放帧数 ≥8→≥4、kind 占比 0.8→0.5、演示带
  等待 1.2s→10s 首圈录制）。

## 第二十五轮（2026-09-04 用户实测新 EXE 六项反馈）

> 用户反馈：①特效字变"只换字体+颜色"且一直静止；②重叠在其它字幕上/只显示特效字其它
> 不显示；③普通字幕也会重叠；④V1/V2 轨道图标 hover 消失再恢复；⑤死亡搁浅主题生成后
> 无特效甚至字不见（附完整草稿与桌面 theme.2byte-theme 档案）。

### 根因（全部实证）

- **⑤死亡搁浅字隐形**＝AI 生成的 CSS 语法错误：`.wt-w` 的
  `translateY(calc(.6 * var(--wt-u));` 少一个右括号 → 未闭合括号把后续声明整段吞掉
  （含 `animation:wt-flip`）→ 字永远 `opacity:0`。补一个括号后同管线录出完整
  入场/持住/出场（探针：0.199/0.212/0.001 带区不透明度）。agy 读帧佐证；另发现
  手印 SVG 缺 viewBox 被裁剪。
- **②③重叠/压字**＝多重：33ms 发布门控直接丢弃"最后到达帧"（出场清屏帧之后不再有
  新帧→画布残留不透明旧帧）；`_stop_web_live_preview` 不清残留（snapshot/cue_id/旧
  pixmap→ownership 重判时"复活"旧帧）；mpv 位置与 UI 播头失联（打开初期/seek 飞行/
  媒体未挂载 pos=0）时 provider 直接判出界→exited→worker 反复死亡churn（边沿触发
  调度无重建）。
- **①全程镜像**＝冷启动链：node+bundle 冷启动（实测 8.5-30s）撞 45s live_set 超时三连
  败熔断 30s + worker churn 死亡无人重建 + 被停 worker 持页锁卡在长 live_set 里。
- **④V1/V2 图标消失**＝GUI 线程被 30fps QImage 解码（10-15ms×30）饿死重绘。

### 修复

- [x] 生成期新硬门：**CSS 括号配对**（_reject_unbalanced_css，注释剥离后 {} () 计数，
      指明差多少个与首个未闭合位置）+ 契约 prompt 补括号/viewBox 条款。
- [x] 发布门控改 **trailing-flush**：被拦帧存 pending，35ms QTimer 补发最新帧——
      出场清屏帧必落地。
- [x] `_stop_web_live_preview` 清全部残留状态（snapshot/cue_id/pending/mirror_key/
      旧 pixmap）。
- [x] provider 位置失联回退：|presentation−UI 播头|>2s 时按 UI 播头驱动条带
      （cue 区间与 playhead 同为 timeline 域，自洽）。
- [x] **水平触发看门狗**（1.5s QTimer）：播头在 web cue 内+无活 worker+熔断清→强制重排
      （边沿触发调度之外的安全网）。
- [x] 启动 2.5s 后后台 `warm()` node 服务（冷启动 bundle 提前跑）；live_set 超时 45s；
      失败重试 gap 场景最多再排 3 次。
- [x] **QImage 线程内解码**（worker 侧 _decode_png，signal 改 object）——GUI 只做
      QPixmap 转换；演示带消费端双态兼容。
- [x] 种子帧截图前双 rAF 等待（scrub→上屏帧间隙，修暂停首帧半渲染）。
- [x] 录制**吞吐看门狗**（2s 窗口<2 帧→kick live_play；连续两个病态窗口→
      `_record_by_frame_pull` 逐帧拉取兜底）——worker 线程推流偶发长静默（KI-14）。
- [x] 拿锁前/锁内停机检查（被停 worker 不再进长 live_set 持锁）。
- [x] 测试基建：`scripts/make_web_theme_test_project.py` 合成工程（realproj 媒体已失联
      且被历轮 autosave 污染）；R24/R25 脚本切换至合成工程。

### 验证

- 单测：round25 新增 4 项（平衡门×2+通过+trailing-flush）+ round24 14 项适配 QImage +
  相关回归全绿（68 项批次）。
- headed：**R25 重叠回归 6/6**（跨 cue 释放时 native=True 正确恢复、暂停 seek 释放、
  重入接管）；**R24 19/19**（合成工程：条带 143 帧、暂停冻结、确定性、node 崩溃免疫、
  范围套用、出场贴 --wt-dur）。
- 死亡搁浅主题：补括号实验复现"坏→好"（带区不透明 0.2123 恒定 → 0.199/0.212/0.148/
  0.001 完整动画）；生成期平衡门已拦同款事故形态（单测锁定）。

## 第二十六轮（2026-09-04 用户实测：打开黑屏两分钟才播）

> 根因：二十五轮的"启动 2.5s 后台 warm 渲染服务"在**新换入的 dist（冷 webpack 缓存）**
> 上=全量打包（重 CPU/IO），正好砸在工程打开的媒体挂载窗口——视频层黑屏、约两分钟后
> 才开始播放。且换入流程的 14s 冒烟会打断首次 bundle 留下半成品缓存，用户首开承担重建。

### 修复

- [x] warm 重排：删除启动定时；改为"工程打开确认**含特效字幕**（无则永不 warm）且媒体
      READY 后**延迟 15s**"（8s 门→10s×6 次等工程就绪→15s warm）。单测锁定三态门控。
- [x] `_ensure_web_live_preview` + 看门狗加 **READY 门**：媒体未就绪前 web 接管让位
      （恢复播头落在特效 cue 上时，打开即 live_set 的冷 bundle 同样会砸挂载窗口）；
      READY 后看门狗 1.5s 内自然接管。
- [x] 换入流程教训：staging 冒烟必须跑满 warm 窗口（≥60s）让首次 bundle 完整落地，
      dist cache 烘热后用户首开不再吃冷打包。

### 验证

- 启动时序探针（合成工程）：project READY 0.9s、**playback 立即前进**（31.71→31.94）、
  renderer 服务仅在 READY 后启动（挂载窗口零渲染负载）。
- 单测 48 项批次全绿（含新 warm 门控三态）；R25 6/6 + R24 19/19 headed 复跑全绿。

## Blockers

- 无。EXE 已重建入位 dist（a16c01e，1342.8MB/15627 文件，冷启动冒烟通过）。
