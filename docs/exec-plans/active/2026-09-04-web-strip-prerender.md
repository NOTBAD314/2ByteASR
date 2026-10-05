# Active Plan — 2026-09-04 · 特效字幕条带预渲染（strip record-once → replay）+ 时间轴对齐 + Balatro 草稿落实

> 当前流程更新（2026-10-05）：用户已要求删除agy审美skill；后续视觉验收使用本地整页截图与真实动画直接审查。下文关于固化skill、默认通路及已完成评审的内容仅为历史记录，不再作为后续要求。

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

## 第二十七轮（2026-09-04 用户三项反馈：预览帧率 / 设计高级感 / 工具面板）

> 用户要求：①AI 特效字幕在视频层流畅预览（现 ~10fps 一卡一卡 → 目标 30fps），
> 入场出场不卡顿；②AI 输出要有真正的设计感和高级感——遵从视觉方案（死亡搁浅：
> 手印潮/Q-pid 环/奥德拉德克/金尘/焦油/雨幕六装置+三拍入出场），现在"单调且难看"
> （agy 读图实证：视频层只剩金边深色底板+白字，六装置全不可见）；③特效字幕的
> 工具面板只保留 AI 字幕调整（隐藏下方 文字/外观 等），AI 调整 UI 重排（太挤没重点）。
> 另：用户指定视觉评审固化为 Skill（.agents/skills/agy-visual-review）——本轮起
> 视觉工作默认走 agy 对话式评审，不再每次额外吩咐。

### 根因分析

- **帧率**：回放泵/条带密度本身 ~30fps 没问题；瓶颈在 GUI 发布链——每帧
  `set_visual` 全路径（QPixmap.fromImage → pixmap.toImage 回读 → _rescale 再拷
  → _publish_to_mpv 再 toImage → convertToFormat → 全画布 crop → 3.7MB 同步
  磁盘写）≈6 次全画布拷贝+磁盘写全在 GUI 线程 ≈ 30-60ms/帧 → 有效 ~10-15fps
  且每帧阻塞 GUI（卡顿感）。另：KI-14 推流降级走 `_record_by_frame_pull`
  step=120ms → 条带密度 8.3fps（部分条带系统性一卡一卡）。
- **设计**：契约只管"物件数量/存在性"，不管视觉质感——模型输出扁平几何件
  （低透明度、小尺寸、无辉光无材质无景深）；"环境层低调"规则被泛化成
  "装饰全部低 alpha 不可见"。视频层一叠加，六装置全灭。
- **面板**：web cue 激活时 AI 调整卡+预设+文字+外观+动效+应用范围+位置同屏，
  原生参数对 web cue 无效（theme-first）却占大半屏；AI 卡内部一行挤三个
  字段、主按钮（工坊）埋在说明文字下面，无视觉层级。

### Tasks

- [x] T1 web-live 快速发布通道：worker 帧改发**原始 PNG bytes**（解码完全离开
      worker emit 路径与 GUI）；studio_video_canvas 常驻发布线程做 alpha bbox
      裁剪+ARGB32+双缓冲 BGRA 写盘+mpv post_raw_overlay（epoch 失效+最新帧
      获胜+文件锁）；GUI 侧到达只存 pending+**常驻 33ms 重复 drain 定时器**
      （`Qt.TimerType.PreciseTimer`——CoarseTimer 在 Windows 对齐 15.6ms 节拍，
      33ms 间隔实际 47ms 触发，是量化后 ~22fps 的最后一段）；Qt 镜像降频 8fps。
      探针实测 p50 帧距 31ms ≈ **28.5fps**（用户报告起点 ~10fps）。
- [x] T1b 录制降级通道 step 120ms→40ms（密度 8.3→25fps）。
- [x] T2 契约新增高级感设计规范 A-G（分层景深/辉光体系/材质细节/装置具象化/
      尺寸戏剧性 8-20u/色彩层次/海报帧意识+"弱透明度小几何件在视频上等于不存在"）
      + 硬性底线 #9 底板必须带渐变材质（玻璃豁免；只查 SIMPLE 选择器，小零件
      平涂合法）。附带修复 sanitize_html 驼峰闭合标签泄漏 depth（SVG 主题误杀）。
- [x] T2b chiral-port 金样例：SVG 贝塞尔金手印/三臂奥德拉德克（扫描锥+眼）/
      透视双环 Q-pid/8 粒金尘汇聚/货箱底板四层材质（磨损+光泽+扫描线+警示条）/
      焦油波浪上涌吞没/金色压印字（双层描边+渐变）；agy 四轮迭代 3.0→7.2→7.8
      →**8.5 PASS**；档案 `Chiral_Port.2byte-theme` 已导出桌面。
- [x] T3 工具面板：web cue 隐藏全部原生分区（恢复普通字幕后自动回来）；AI 卡
      重排=身份头（含**作用对象第 N 句**）→唯一橙色主按钮（工坊）→输入+次级
      发送→意见回显→**范围/套用/恢复上移到折叠区之上**（展开也不出视口）→折叠
      快速调整（字体列 2 倍伸缩）；样式面板常驻滚动条。agy 可用性 5.5→**8.0
      PASS**（五项核对全解决；截断/滚动为静态截图误读，程序化验证 scrollMax=89）。
- [x] T4 验证：单测 12 新（round27×2 文件）+组合批 83/83 绿（R24 14/R25 7/
      pipeline 15/R16 11/style 9/R18-R19/R22-R23/ai_revision/advanced）；
      R20 headed 8/8（takeover 4.5s、透明底、15 轮重播、退出无残留）。
      修复过程中发现的真 bug：稳态帧对无 `publish_web_frame` 的画布/测试桩
      静默丢帧（AttributeError 被吞）→getattr 降级 set_visual（R25 trailing-flush
      回归锁定）。test_studio_ui 1 项失败为 HEAD 存量（KI-11，stash 验证非本轮）。
- [x] T5 EXE 重建入位 dist+冷启动冒烟（跑满 warm 窗口）：full -Clean 重建
      identity=a2c7023 Dirty=False、1.4GB/15631 文件；argv 开 webtest（含持久
      web 样式）跑满 120s——webpack 缓存 140MB 完整落地（.pack 全部新于 EXE）、
      窗口标题正常、干净退出；swap_staged_build.ps1 换入后 18s 冷启动复验通过、
      dist-staging 清空。本轮 EXE 同时携带 CLI 登录轮（516d11d）修复。

### Decisions（二十七轮）

- GUI 线程帧成本预算：解码/写盘/投递全离线程，GUI 每帧只做常数级几何+入队；
  常驻 drain 优于按需起表（与到达流解耦，尾帧必然落地）。
- 面板"操作闭环上移"原则：恢复/套用/范围永远在折叠区之上——可展开区块只放
  参数，不放唯一出口。
- 主题 notes 是用户可见文案（身份头直接展示），研发过程术语一律不入 notes。
- agy 视觉评审 Skill 化（.agents/skills/agy-visual-review，gitignored 同伴位），
  ≥8/10 或用户叫停为止；评审输出落 tmp/review/。

## 第二十八轮（2026-09-04 用户八项反馈：播放 bug×2 / Antigravity / Grok 档位 / 死亡搁浅重制 / 美学 / 面板）

> 用户反馈：①Antigravity 登录总错但 Grok 顺畅；②Grok4.6 设计不满意——没有
> 高级感、大元素显俗、"死亡搁浅完全变成钢铁侠"；③AI 特效字入场闪烁几次；
> ④特效字幕结束后衔接的下一条普通字幕直接消失；⑤Grok4.6 默认调最高推理
> 强度（之前怕连不上才调低）；⑥Chiral_Port 也不符合死亡搁浅——主色应枪灰+
> 黑流体而不是金色渐变；⑦上网找美学 skills 增强提示词；⑧AI 调整 UI 再设计
> （占满工具栏窗口、输入框更明显更大）。新视觉方案（十装置+三拍编排）与
> 用户原文一致落入 strand-timefall 主题 concept。

### 根因与修复

- [x] B2 下一条普通字幕消失（双根因）：`ensure_active_subtitle_renderer` 的
      NATIVE 分支用 `cue_inside`（**选中** cue 在播头）做门——手动选择锁让
      选择钉在已放完的 web cue 上，每个位置 tick 重复
      `set_native_subtitle_visible(False)`；改用 `audio_cue_inside`（播头确实
      在该 cue 内，与选择无关）。第二根因：清场 REMOVE 后回放泵迟到帧带
      **新** epoch 入队照样复活 overlay → libass 恢复被 150ms 消抖循环无限
      押后；加 **web-live overlay 会话门**（REMOVE 关会话/首帧 begin 重开/
      迟到帧拒发/stop 清队列）。探针实证：wt1(web)→wt2(native) subvis
      False→True 恢复、REMOVE 后零复活。
- [x] B1 入场连闪：调度器每个播放 tick 重复 `configure`（每次换 snapshot
      对象→`_publish_web_live_frame` 判 identity 变化→首帧整幅重发；探针实测
      wt3 入场 175ms 内 3 次 SLOW_PUBLISH+2 次 set_visual）→ 同 cue+同
      stable_hash 幂等保活不重配。出场复活消除（B2 会话门）。残留：冷 cue
      镜像垫底→chromium 首帧的单次渲染器切换（二十四轮设计内，条带暖后无）。
- [x] C Antigravity"登录失败"实为 CLI 拒收：模型名 `-high/-medium/-low` 后缀
      与 `--effort` 冲突（"invalid model selection ... conflicts with --effort"）
      → 后缀在时省略 `--effort`（截图实证+测试锁定）。
- [x] D Grok CLI `--reasoning-effort` low→high（用户确认连接顺畅）。
- [x] E 死亡搁浅重制：`chiral-port`（金版）→ `strand-timefall`——按用户新
      视觉方案十装置（Odradek 伞骨/时雨帘/BT 五指手印/掌纹脉/chiral 晶体/
      BB 舱/Strand 缆线/Q-pid 铭牌/货运角码/雨水痕）+ 枪灰+黑流体主调
      （BT 手印炭黑、底板黑流体多层暗渐变、装置做旧枪灰、chiral 金只留
      中段缆线金丝+晶体簇+Q-pid 金芯三处点缀）；修掉用户导出档案里
      `rain-bead b1` 的畸形 `</i>` 标签。
- [x] F 美学增强：契约新增 H 条（**色彩比例铁律 70/25/5**——高饱和点缀只许
      小装置/细线/指示灯，大面积金属渐变=钢铁侠俗艳拒改）+ I 条（**质感优先
      于发光**）+ B 条改克制律（强辉光全画面 ≤2 处）；上网研究死亡搁浅 UI
      语言（新川洋司/BT 黑+chiral 金/非对称 diegetic 面板）落盘
      `.agents/skills/subtitle-theme-aesthetics`。
- [x] G AI 调整 UI：输入框改 `_PromptEdit`（QPlainTextEdit 多行 84-150px，
      QLineEdit API 兼容）+通栏"发送修改给 AI"按钮；整卡纵向 Expanding+
      尾部 stretch（卡片占满面板高度，余量收折叠区下方）；v2 重排卡片
      顺序=身份→工坊→输入框→发送→范围行(2:1)→恢复→意见标签→快速调整，
      发送=studioPrimary 橙主按钮、工坊/套用/恢复=studioButton。
- [x] agy 评审固化增强：Skill 补"打分硬要求+子代理模式"（视觉循环可派发
      后台子代理跑，主代理并行改代码）。

### 验证

- 单测：antigravity effort 冲突 2 项、B2 仲裁回归 1 项、会话门 1 项、
  panel 重排 4 项（strand-timefall 对齐）、pipeline/gates 22 项；
  组合批 52 通过（p68 存量 6 失败 stash 对照=KI-11 基线）。
- headed：R20 8/8（takeover/透明底/15 轮重播/退出无残留）；B1/B2 专用
  探针（tmp/probe_r28_playback.py / probe_r28_entry_warm.py）。
- strand-timefall agy 子代理评审（E）：v1 4.9 →（子代理 8 条 CSS 级重构：
      手印焦油高光/掌纹有机脉/BB 舱羊水+月牙玻璃/Odradek 70° 折叶拍动/时雨
      全高双层/晶体簇破土/Q-pid 数据坞/角码 L 型+文字接生锁相 0.52s）→
      v2 4.5（**评审背景被污染**：合成底图混入 14 个调试矩形被当主题元素扣分，
      换干净渐变底重评）→ v3 **9.1/10 PASS**（金色占比核算 ≈1.1%＜5% 铁律、
      强辉光恰好 2 处；工坊已重导出桌面 `Strand_Timefall.2byte-theme`，
      取代旧 Chiral_Port 金版）。
- EXE 重建入位 dist：-Clean 重建 identity=5c56c60 Dirty=False（1342.9MB）；argv 开
  webtest 跑满 120s（存活/标题正常/cache 139.8MB 稳定无重打包——构建期随
  node_modules 复制的缓存即为有效热缓存）；干净退出；swap_staged_build.ps1
  换入+identity 复核+18s 冷启动复验通过。
- 面板 agy 评审（G）：**8.0/10 PASS**——占满工具栏高度无死白、输入框
      "大尺寸多行文本域+两行占位提示"明显、发送为主橙按钮、修改范围/套用
      可见；扣分项记为遗留 nit（恢复按钮在可滚动卡片折叠线下 244px、范围行
      与发送的归属歧义、工坊位置切断快速链路——后续可做分隔线/角标优化）。
  **教训**：grab 脚本先 show 再截图存在竞态（本轮某次截图面板实际是折叠的，
  agy 在无面板截图上按提示词"脑补"出截断细节=假阴性）→ grab 前 re-show+
  processEvents+isVisible 断言才可信；Qt 几何探针与读图描述矛盾时先查截图
  本身。
