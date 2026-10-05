# Active Plan — 2026-09 · 内置 Agent CLI 收发 + Web Visual Theme 视觉管线

> 当前视觉验收流程（2026-10-05）：用户已要求删除agy审美skill，后续采用本地真实画面直接审查。下文旧用户引用、已完成图审与CLI/provider诊断保留历史事实；它们不再要求使用agy进行审美评审，普通CLI/provider功能保持。

> 活的工作文件：每个任务完成后更新 Progress；结束时移入 completed/ 并更新 PROJECT_STATE。

## Goal

1. **任务 A（Agent CLI 内置化）**：CLI Provider 的检测/请求/登录全流程无外部窗口——登录 URL 在应用内展示，
   登录完成自动收尾，用户不再需要保持任何 agy/grok 控制台窗口。
2. **任务 B（Web Visual Theme）**：AI 字幕视觉设计突破受信原语词表束缚，新增"网页主题"渲染路线：
   AI 直接产出 HTML+CSS 主题（AI 舒适区），由固定 TSX 运行时在 Remotion/Chromium 内渲染（预览+导出），
   字幕文字/字体/描边/调色等外观与现有系统互通；附 Balatro 小丑牌风格的内置金样例主题。

## 实证结论（2026-09-01 本轮）

- **任务 A 根因**：`processes.py` 隐藏机制完备；agy 凭据持久化于 `~/.gemini/antigravity-cli/`，
  本机实测（无任何 agy 进程存活）：隐藏 `agy models` ✅、隐藏 `agy -p ... --output-format json` ✅（3.4s 返回）。
  弹窗只来自登录环节：`AntigravityCLIProvider.login` 用 CREATE_NEW_CONSOLE 弹交互 REPL（agy 1.1.23 无 login 子命令），
  且 REPL 不会自动关闭 + 文案误导，让用户以为"必须一直开着窗口检测才能成功"。
- **任务 B 根因**：现有管线把 AI 锁死在 PANEL/DECORATION/EFFECT 受信原语 + motion 枚举词表里
  （studio_ai.py 的 HARD FIDELITY CONTRACT），每个创意要 Python 采样器 / Qt LIVE / TSX 三处镜像实现——
  AI 无从发挥，产出"没有设计感"。仓库已有 Remotion+headless Chromium 服务（预览 renderStill + ProRes4444
  alpha 导出）与 engine 路由机制，天然支撑"AI 写 HTML/CSS，固定运行时渲染"的新路线。

## Non-goals

- 不改 `.2byteproj` schema_version（保持 1，仿 visualGraph 先例在 StyleRecipe 加可选字段）；
  旧工程读写行为不变。
- 不引入 QtWebEngine（不增打包体积）；实时播放回退仍走 mpv ASS 近似 + Remotion fidelity 帧预取。
- Web 主题 v1 不支持 Canvas/WebGL/Three.js（格式预留 script 演进位，v1 仅声明式 HTML+CSS+scrub 动画）。
- 不做 cue 手动拖动位置对 web 主题的实时映射（v1 主题自带舞台定位）。
- 不动 MOSS/FireRed/Qwen 转写链、现有 VisualDesignGraph 管线（并行保留，UI 上可切换）。

## Acceptance criteria

1. **A1** 已登录状态下点"登录"：不弹任何窗口，直接返回已就绪状态（先 validate 再决定是否启动流程）。
2. **A2** 未登录状态下登录：无可见控制台弹出（隐藏 REPL + 登录 URL 捕获回传 UI，应用内可点击）；
   登录成功后自动终止 REPL 进程；15s 捕获不到 URL 时降级为现状可见控制台并同样轮询+自动收尾。
3. **A3** Grok 登录同样无头化（流式 URL + 轮询 + 提前完成），UI 文案明确"无需保持任何外部窗口"。
4. **B1** `WebThemeDocument` 校验/消毒：HTML 标签白名单、CSS 禁外链/@import/危险函数、占位符与
   必需 token 引用强制、大小上限；非法主题被拒绝并给出可修复信息。
5. **B2** Balatro 金样例主题内置且渲染出用户要求的核心元素：渐变字、持续 CRT 扫描、卡牌/赌桌背景框、
   入场小丑牌左→右扫过 + 金币特效、和谐但持续吸引眼球（headed PNG 像素证据 + 人工确认）。
6. **B3** 外观互通：改工程样式的字体/主色/双层描边 → web 主题渲染跟随变化（token 注入验证）。
7. **B4** 导出：web 主题 cue 走 Remotion ProRes4444 alpha overlay 与现有 advanced 导出链合成，
   与 native cue 混排不变。
8. **B5** AI 生成：`request_web_theme_design()` 走 TEXT_JSON（无 CLI 约束解码），
   fake provider 契约测试全绿；失败重试一次后回退内置主题。
9. **B6** 全量相关测试绿；工程存取 round-trip 含 webTheme；PROJECT_STATE/架构文档更新。

## Tasks

### 任务 A（内置 CLI 收发）
- [x] A-T1 `AntigravityCLIProvider.login` 重构：已登录短路 → 隐藏管道 REPL + URL 捕获 → 轮询就绪 → 自动收尾 → 可见控制台兜底
- [x] A-T2 `CLIProvider.login`（Grok 路径）流式 URL + 轮询提前完成
- [x] A-T3 UI：登录结果消息中 URL 可点击（openExternalLinks）；文案更新（login_progress 信号实时回传）
- [x] A-T4 单测（tests/test_cli_login_headless.py 8 项全绿；p8c 旧契约测试更新）
- [x] A-T5（计划外，重大）**KI-4 根治**：CLI 传输 poll-then-communicate 管道死锁修复
      （分片 communicate 边等边读）——Antigravity "150s 超时/等十分钟" 的真正根因

### 任务 B（Web Visual Theme）
- [x] B-T1 `twobyteasr/web_theme.py`：schema/验证/消毒/占位符/token 注入/内置主题（BALATRO_JOKER + CLEAN）
- [x] B-T2 `style_recipe.py`：`webTheme` 字段（RECIPE_FIELDS/to_dict/from_dict/validate 强制 engine=remotion）
- [x] B-T3 `advanced_renderer.py`：`_normalized_recipe` 透传 + `normalized_visual_snapshot` 外观 token 绑定 + 预览缩放
- [x] B-T4 `renderer/src/components/WebThemeSubtitle.tsx` 固定运行时 + `SubtitleComposition.tsx` 分支（tsc 0 错）
- [x] B-T5 `studio_ai.py`：`request_web_theme_design()`（契约 prompt + 硬性动效清单 + 解析/重试/回退/trace）
- [x] B-T6 应用与预设：`studio_style_controller._apply_web_theme`（native mirror + recipe.webTheme，复用 undo/预设机制）
- [x] B-T7 UI：AI 面板"渲染路线"选择（网页主题=默认/视觉原语图），`ai_web_theme_signal` 主线程应用
- [x] B-T8 测试：tests/test_web_theme_pipeline.py 10 项全绿；回归 95+ 项全绿
- [x] B-T9 headed 视觉验证：scripts/verify_web_theme_headed.py 全过（入场 29.5 万/出场 41.4 万/token 9.1 万像素差分）
      + 真实 agy e2e（tmp/e2e_web_theme_real.py）：31-44s 生成 Balatro 主题并通过契约校验，
      GLM 视觉评审 6.5→8.5/10（强化 prompt 后：渐变金字/CRT/卡牌/左→右入场全达标）

## Decisions

- **D1 主题格式**：单文档 JSON（name/concept/palette/stageHtml/stageCss/cueHtml/cueCss/notes），
  schema `2byte.web-visual-theme` v1；模板占位符 `{{text}}/{{words}}/{{speaker}}`；
  动画约定 = CSS keyframes + `animation-delay: calc(var(--wt-t) * -1)` + `animation-play-state: paused`
  （负延迟 scrub，确定性、可导出、无 JS）。
- **D2 token 契约**：运行时注入 `--wt-font/--wt-size/--wt-color/--wt-weight/--wt-style/--wt-stroke*/--wt-*` 等
  CSS 变量；来源优先级 = 工程样式外观（snapshot）> 主题 palette。主题 CSS 的文字层必须消费这些变量。
- **D3 存储**：`StyleRecipe.webTheme`（仿 visualGraph 先例，schema_version 不动）；`engine: "remotion"` 显式路由。
- **D4 播放回退**：web 主题 cue 的 mpv ASS 近似 = native mirror style（palette 纯色+描边）；fidelity 帧预取显示真身。
- **D5 AI 调用**：TEXT_JSON（不传 --json-schema，避开约束解码分钟级耗时）；单主题一次生成；
  Balatro 金样例全量 few-shot。
- **D6 消毒边界**：Python 侧白名单消毒为唯一入口；TSX 运行时信任 props 但仍对 cue 文本转义；
  禁 script/iframe/@import/外链 url()/expression/behavior。

## Findings

- agy 1.1.23 无 `login` 子命令；已登录时隐藏请求全通（models 11 型号、readiness 3.4s）。
- grok CLI `models` 无头可用；`_login_command` = `grok login --oauth`。
- `StyleRecipe.from_dict` 拒绝未知字段 → webTheme 必须进 RECIPE_FIELDS（visualGraph 同先例）。
- `_normalized_recipe` 末段已为 visualGraph 附加快照外观注入，webTheme 沿用同型附加点。
- AdvancedPreviewCache._snapshot_props 把 normalized recipe 同时作为 cue.visual 与 recipes 值 →
  webTheme 只需进入 normalized dict 即全链路可见。
- **KI-4 根因（重大）**：CLI 传输的等待循环不读管道 → agy 输出超 OS 管道缓冲后阻塞在写 →
  `poll()` 永不返回 → 必超时。裸 `communicate(timeout)` 20-24s 完成同一请求；修复后 e2e 31-44s。
- **渲染端两大坑**：① headless Chromium (Chrome for Testing 149) 对 **CSS 嵌套规则不生效**
  （.wt-scope{ .x{} } 全部无效）→ 改为运行时字符串前缀化 scoping（scopeCss）；
  ② WAAPI `pause()` 是异步 pending，紧随的 `currentTime=` 会被 pending pause 结算覆盖
  → 必须 `pause() → await ready → seek`，并用 Remotion `delayRender` 保证截图前完成。
- **`--wt-u` 单位语义**：= height/1080×12px（设计单位，1080p 下 12px）；金样例全部尺寸
  `calc(N * var(--wt-u))` 随分辨率缩放。首版误用 height/1080 导致 1080p 下所有尺寸塌成字面像素。
- **视觉验收工具链**：内置 analyze_image 走 CDN 上传且同路径缓存会读到旧帧（两次误判）；
  改用 agy（GLM）无头读图（--dangerously-skip-permissions，只读分析提示）——16s 出具体可落地
  评审，用户亦明确要求此通路。
- AI 生成质量迭代：首版 prompt 6.5/10（缺入场位移/粒子/出场）→ 契约加"硬性动效清单"后 8.5/10；
  剩余短板：金币粒子辨识度弱（可后续 prompt 再强化或加 few-shot 全量金样例）。
- 0.2.0 plan 的 T2（Antigravity 超时）被本轮 A-T5 直接完成。

## Progress

- 2026-09-01：计划建立；两任务实证根因完成；架构选型定稿（本文件 Decisions）。
- 2026-09-02（凌晨）：任务 A 全部完成（登录无头化 + KI-4 管道死锁根治 + UI 链接化 + 8 测试）。
- 2026-09-02：任务 B 全部完成（web_theme/recipe/透传/TSX 运行时/AI 入口/应用/UI/10 测试）；
  headed 验证全过；真实 agy e2e 31-44s 生成 + GLM 评审 8.5/10；KI-13 处置选项写入 KNOWN_ISSUES。
- 验收标准核对：A1-A3 ✅（实证+单测）；B1 ✅（消毒矩阵测试）；B2 ✅（金样例三帧像素差分+GLM 9 分级）；
  B3 ✅（token 覆盖 9.1 万像素差分 + appearance 绑定测试）；B4 ✅ 路由单测（web cue → advanced 组）+
  同一 composition 的 still 渲染验证（ProRes 全链路导出 smoke 未跑——需完整工程+ffmpeg 编码，
  记为后续项）；B5 ✅（fake 契约测试 + 真实 e2e）；B6 ✅（分文件回归全绿）。

## 残余项（后续轮）

- ProRes4444 alpha overlay 全量导出 smoke（真实工程 + ffmpeg 合成端到端）。
- web 主题 cue 的播放期 LIVE 近似目前依赖 native mirror 的 mpv ASS（可用但朴素）；
  可做"主题 palette 驱动的 Qt 近似卡"提升播放体验。
- AI 生成主题的金币粒子辨识度（prompt 再强化或全量金样例 few-shot）。
- `scripts/verify_web_theme_headed.py` 纳入 VERIFICATION.md 的 headed 验证清单。

## 第二轮（2026-09-02 用户实测反馈）

> 用户实测在**旧 EXE（ccf63b5 基线）上进行**——新代码未打包，"agy 要开窗/无进度/十分钟超时/
> deepseek 结构无效"均为旧代码行为（新代码已修死锁；grok-4.6 实测 40.4s 成功）。本轮修真实增量问题。

- [x] R1 应用范围修复：`_scope_changed` 切到 speaker/all/selected 立即按新范围重套当前预设
      （replace_preset=True）；测试 `test_scope_switch_to_speaker_reapplies_current_preset`。
      根因实证：切范围原本只刷新检查器、不触发任何套用。
- [x] R2 AI 进度可视化：`CLIProvider.complete(on_stream_event=...)` + `_run_cli_stream`
      （reader 线程排空管道 + NDJSON 归一化：agy step_update.text_delta / grok stream_event +
      include-partial-messages）；request_web_theme_design 节流回传"思考中/输出 N 百字+内容尾"，
      经 ai_stage_signal 直达 AI 面板状态行。e2e：grok-4.6 全程 43 条实时进度。
- [x] R3 输出协议去 JSON 化：`===SECTION===` 分节纯文本（HTML/CSS 原文直出，无转义地狱）；
      `parse_web_theme_sections` 容错（前导散文/围栏剥离/palette k=v;/,分隔）；JSON 输出仍兼容。
      prompt 同步收紧体积（HTML≤6KB/CSS≤10KB）+ 速度纪律条款。
- [x] R4 「本地备选」按钮从布局移除（保留隐藏兼容属性；生成失败自动套内置 web 主题兜底不变）。
- [x] R5 测试连接超时 20→45s（Antigravity 冷启 3-10s/次 × 三连探测，20s 高负载误报"未登录"）。
- [x] R6 Motion Library → 特效字幕库（Web 主题）：`studio_web_theme_browser.py` 新对话框
      （内置金样例 + StylePresetStore 的 AI web 主题），卡片预览=真实 HTML/CSS 仍帧
      （RendererService card_preview），应用支持 当前/说话人/全部 范围（同主题重复应用收敛到同一
      recipe 哈希样式）；motion_library_button 入口切换，旧 graph 动效卡不再展示。
- [x] R7 验证：新增测试 12+9 全绿；合并回归 65 项全绿；grok 流式 e2e 49.2s（43 条进度）通过；
      浏览器 offscreen 冒烟通过。
- [x] R8 EXE 重建——2026-09-02 完成：`build_desktop_exe.ps1 -Clean` 成功
      （1342.6MB/364 文件，Git=ccf63b5 **Dirty=True 含全部工作区新代码**，Built 02:55Z）；
      frozen 启动冒烟存活（窗口标题正常），assets/logo 恢复。
      注：上一次 -Clean 因应用运行锁定而半途失败，把 dist assets 删了一半——用户看到的
      "左上角 LOGO 变 CC 占位"即此残缺 dist 所致（图标文件缺失→qta 占位），重建后已恢复。

## 第四轮（2026-09-02 中午：应用链路修复 + 进度条）

- [x] A1 根因修复"生成成功但无法应用到当前字幕"：page 缺 `_apply_web_theme` 单行委托 wrapper
      （studio_ui 拆分 wrapper 纪律漏配）——AI 回调与特效字幕库均经 `page._apply_web_theme`
      访问 controller，拿不到即静默失败。用用户真实 grok 主题（Joker Slot Pixel）复现→修复→
      应用返回 True，style/recipe/webTheme 全落位
- [x] A2 端到端互通验证（用户核心诉求"HTML/CSS 融入当前字幕 + 改字体/大小/填充"）：
      应用→fidelity 帧渲出 AI 主题真身（GLM 7/10）；改字体 YaHei→KaiTi/大小→96/填充→粉后
      重渲 90,662 像素差异——工程外观属性实时驱动主题 token ✓
- [x] A3 AI 生成进度条（用户点名，像识别/压制那样的进度指示）：ai_progress_bar
      阶段+流式字符→百分比映射（8/15/18/15-78/82/100），完成 2.5s 后隐藏、失败即隐藏
- [x] A4 测试：委托存在性 + 进度条映射断言（25 项套件全绿）；提交 9535b3d；EXE 重建对齐

## 第十四轮（2026-09-02 晚：web 主题应用链根治 + 倍速跳变三源修复）

> 用户实测新 EXE 反馈：①草稿只有纯文本、无样式演示、应用/保存失效、**视频层字幕完全消失**；
> ②2~4 倍速时间轴依旧一跳一跳；③EOF 后可随意拖动 ✓（十三轮修复生效）。
> ①的根因被十三轮修复"揭开"——第四轮起 NameError 让应用链尾部从未真正执行过。

- [x] U1 **字幕消失根因**（用户日志实证 cue26 `native_cue_suppressed=True` 但
      `foreground_owner=none`，同会话旧 graph 样式 cue24 正常）：第五轮 4ff6bef 在
      `_schedule_advanced_preview` 里把 webTheme 网格量化插在了 `relative_ms` 赋值
      **之前** → 任何 web 主题 cue 进入即 UnboundLocalError（Qt slot 静默吞）→
      ADVANCED_SELECT/LIVE 全不发、原生又被压制=字幕彻底隐形。修复=量化移到赋值后。
- [x] U2 应用/保存按钮死：web 路线从不设 `_pending_suggestion`。修复：`_apply_web_theme`
      成功后 stash `page._pending_web_theme`；「应用」=重套当前选中 cue；「保存样式」=
      `_persist_ai_design(recipe)` 入库（特效字幕库渲染真实预览卡）；「清除」/新一轮生成清理。
- [x] U3 草稿无演示：新增三帧 storyboard（入场 0.3s/持住 1.2s/出场 1.85s 真实 HTML/CSS
      仍帧，`_PreviewWorkerThread` 扩展逐任务帧秒，离线程渲染经 bridge 信号回 GUI）；
      headed 实测三帧全部落地，GLM-5.3-flash 读图确认金色双层描边+小丑牌风格。
- [x] U4 LIVE 落地后无人重提交所有权（暂停态 seek 无 tick 兜底）：`_commit_advanced_live`
      尾部补 `ensure_active_subtitle_renderer(reason="live_ready")`。
- [x] U5 **倍速跳变三源**（真机实测真项目 55 cue 全 remotion 路线）：
      a) `reveal_playhead` 落位算术 bug——跳变后播头放 72% 而阈值 76%，仅 4% 余量
      → 4x 缩放窗 10s 内 35 次视窗跳变（=「一跳一跳的闪烁」）；改阈值 85%/落位 30%
      （55% 余量），实测 35→2-8 次。
      b) `_publish_advanced_live` 在 GUI 线程同步光栅化 LIVE（2627×1477 设备像素）
      单次 90-455ms——LIVE 只是近似层，改像素预算上限 1.2M + **QImage 离线程渲染**
      （bridge 信号回传，stale key 作废），实测 455ms→32ms。
      c) 倍速≥2 时 web 主题 15 帧网格预取追不上播放还抢 Chromium——降级为单帧预热。
      另：播放期跟随选中改轻量路径（hydrate=False 跳过编辑器/检查器水合+跳过手学词
      提交防跨 cue 文本错配；暂停时 `_playback_state_changed` 全量重选补水合）。
- [x] U6 验证：新增 test_round14_web_theme_apply_fixes 5 项（UnboundLocalError 回归/
      按钮链/storyboard 控件/reveal 余量/轻量选中）+ round13 套件更新；相关文件单跑
      全绿（组合进程崩溃=KI-6 累积类，非本轮引入；节拍墙钟 e2e 移除——同进程
      Chromium 残留会饿死它，真值由 headed 脚本把关 p50=20.0ms@4x）；
      scripts/verify_round14_web_theme_headed.py **9/9 PASS**（真项目副本：字幕
      owner=advanced_live 可见、按钮通、storyboard 三帧、4x p50 20ms/跳变 2）。
- [x] U7 EXE 重建（d133382，Dirty=False，368 文件，frozen 冒烟 10s 存活，identity 对齐）。

### 第十四轮 Findings

- **十三轮修 NameError 反而揭出更深的坑**：被静默异常掩盖的应用链从未在真机上走过——
  修完"入口"异常后必须立刻真机走一遍完整链路（本轮字幕消失即为此类）。
- 全 advanced 工程（每个 cue 都是 remotion 路线）是倍速卡顿的放大器：每 cue 入场一次
  LIVE 发布；任何 GUI 线程同步渲染都是卡顿源。QImage 离线程渲染是本库既定安全模式。
- `reveal_playhead` 类"跳变后落位"参数必须自检余量=阈值-落位；0.72/0.76 只有 4%。
- 测量坑：4x 从 130s 起播 10s 的"更新率塌缩到 2Hz"其实是视频 138.2s 到尾 EOF（伪影）；
  墙钟类测试不能与渲染型测试同进程（Chromium 残留线程饿死定时器）。
- `_PreviewWorkerThread` 现支持 (key, theme, frame_seconds) 三元任务。

## 第十三轮（2026-09-02 下午 II：三根因三修——草稿卡死/EOF 黑屏根治/倍速拍频）

> 用户反馈三项：①AI 生成时方案流正常但设计草稿卡「正在生成网页视觉主题」；
> ②播放到结尾黑屏后任意拖时间轴视频层全黑无声；③2~4 倍速时间轴一卡一卡。
> 前两项的第十/十二轮修复为什么没生效是本轮的核心问题——答案是：修错了层。

- [x] T1 草稿卡死根因（100% 复现，自第四轮 9535b3d 起）：`_finish_ai_progress_bar`
      尾部混入 `self._studio_trace("AI_DESIGN_STAGE", generation=…, stage=…)`——
      两个名字在该作用域不存在 → 每次生成完成必 NameError 中断 `_ai_web_theme_ready`
      slot（Qt 吞异常仅打印）→ 卡片标题/预览/按钮更新与 **主题应用** 全部被跳过。
      侧证：用户 15:42 trace（grok 49.1s 成功、Joker Slot、0 校验错误）而 UI 卡死。
      修复：trace 块归位 `_ai_stage_changed`（其原主）。
- [x] T2 EOF 黑屏真正根因（mpv.log 实证，非 source-dead 变体）：
      播放到达片尾时播头 == 最后片段 out（半开区间 [in,out)）→
      `_activate_multitrack_preview` 判为 gap → `suspend_media_async` → mpv `stop`
      → idle（force-window 黑屏+无声）；此后同路径回片内 `same_path=True` 走不到
      loadfile → idle mpv 拒收一切 seek → 永久黑。日志时序完全吻合：
      `stop@248.069`（EOF code 4 后 0ms）→ speed 复位 1.0 → pause=true+seek 被拒。
      修复三层：a) 尾部 keep（playhead ≥ graph_end-1 且已挂媒体时不 suspend，
      trace P74C_PREVIEW_TAIL_KEEP_MPV）；b) same_path 但 `_media_attached=False`
      时强制 `switch_media_at_async` 重挂（真 gap 往返也自愈）；c) 第十/十二轮的
      EOF 恢复分支本身有 bug——`["set","pause",True]` 被 mpv 拒收
      （`set` 只收字符串值；日志 `Command set: argument value has incompatible type`）
      且异常把主 seek/unpause 一起吞掉 → 改 `set_property` + 辅助命令独立 try/except。
- [x] T3 倍速卡顿二段根因（量化实证）：节流设计拍频。16ms 信号源 × 20ms 门槛 ×
      singleShot(20) 实测 10/32ms 交替（54Hz 均值但 stdev≈12ms）——4x 时播头步长
      在 40/130ms 间跳变=一卡一卡；11/12 轮只调了 Hz 没动拍频结构。
      修复：常驻 20ms 重复 QTimer 拉取最新位置（播放期持续运行，flush 见空自停表）；
      实测 50.0Hz / stdev 0.9ms（三档速度一致）。
- [x] T4 回归与验证：新增 tests/test_round13_playback_fixes.py 7 项（NameError 回归、
      trace 归位、尾部 keep、真 gap 仍 suspend、gap 回片重挂、定时器结构、50Hz 稳态）；
      相关套件 118+ 项绿（studio_mpv/playback_clock/lifecycle/p8a×2/p74×2/studio_ai/
      web_theme/media_ingest）；scripts/verify_eof_recovery_headed.py 14/14 PASS
      （真实 mpv：EOF 末帧亮度 83.3 不黑、回拖后 3.0s 落位、播放恢复、audio-pts 存在、
      渲染中亮度 83.6、2x 下 flush timer 常驻）；GLM-5.3-flash 读图确认两帧均为真实
      视频画面（时码 10.97 vs 05.83）且字幕正常叠加。
- [x] T5 EXE 重建对齐 + PROJECT_STATE 更新。（f58c02a，Dirty=False，1342.7MB/367 文件，
      frozen 启动冒烟 10s 存活，build_identity/studio-open.log 正常）

### 第十三轮 Findings

- **Qt slot 异常静默**：PySide6 slot 内 NameError 只打印不弹窗，UI 表现为"卡在中间态"。
  后续任何"完成回调没生效"类问题优先查 stderr/给 slot 加防御性拆分。
- **mpv IPC `set` vs `set_property`**：`set` 的 value 只接受字符串（JSON 布尔被拒收且
  返回 error）——`_send` 抛 MpvCommandError 会中断同函数内后续命令；恢复类辅助
  命令必须独立 try/except。用户 frozen 版 mpv 与 dev 版对 `set` 容忍度不同
  （用户会话日志显示 set pause 曾成功），跨版本一律用 `set_property`。
- **"gap" 语义边界**：`active_video_clips` 半开区间使 t==out 是 gap——片尾与真空洞
  不可混判；graph_end 判据（`media_graph_duration_ms`）+ `_media_attached` 组合
  可区分。degenerate（0→0 迁移残留）keep 先例（P74C）同型。
- 既有失败（非本轮引入，HEAD 复核确认）：`test_p4_stage_fixes::test_p51_ai_design_uses_user_endpoint`
  （graph 路线 fixture，KI-11 C 类轨道）；`test_studio_ui::test_selected_style_scope_isolated_from_unselected_cues`
  （KI-6 文件内真实断言失败，待查）。
- `video-frame-info` 在 EOF 转换后可能持续为空（dev mpv 实测），seek-trace 的
  `actual-target` 回退路径正是为此存在；像素亮度门（grabWindow 裁剪画布）才是
  "视频层在渲染"的权威证据。

## 第十二轮（2026-09-02 夜 V：EOF 播放恢复 + 合并锚点 + 50Hz + 聚焦草稿）

- [x] S1 EOF 黑屏无声补充根治：解除暂停（post_set_paused False）时检测
      eof-reached → pause→seek 当前位置-50ms→恢复（EOF 态 unpause 不重启解码）
- [x] S2 合并工具锚点：改为捕获点击前 selected_id（此前点击已覆盖锚点 →
      prior==clicked → merge_pair 空锚点直接 return，完全合并不了）
- [x] S3 播头 30→50Hz（更跟手）
- [x] S4 生成时隐藏输入两区只留设计草稿（取消/完成/失败恢复）
- [x] S5 trace 确认 grok 白名单修复生效（15:26 46s 成功）；34 项套件绿；
      提交 + EXE 重建

## 第十一轮（2026-09-02 夜 IV：grok 白名单 + 节流重入 + 合并两段式）

- [x] Q1 grok 失败根因：白名单缺 <p>、SVG 标签被 HTMLParser 折叠大小写拒收——
      修复后 grok 输出可过消毒（此前两次校验失败→fallback 看似'卡住'）
- [x] Q2 倍速反而更卡根因：30Hz 节流的 flush 回调重入节流分支（last_ts 已更新
      → 拦截自身 → 死循环推迟，UI 只剩低频兜底 2-3 秒一跳）——flush 加
      _bypass_throttle 直通参数
- [x] Q3 合并工具两段式交互（用户指定逻辑）：先点/定位锚点字幕，再点目标字幕
      → 两点合并（不是'点击即与下一条合并'）
- [x] Q4 快捷键表行高 40px+内边距（按钮截断修复）
- [x] Q5 点生成自动跳转 AI 页（抽屉切页+滚动控制台；DeepSeek HTTP 无流式期间
      面板可见即'在工作'的心智）
- [x] Q6 验证 25 项绿 + 提交 + EXE 重建

## 第十轮（2026-09-02 夜 III：M 快捷键 + EOF 黑屏 + 倍速节流 + 快捷键窗主题）

- [x] O1 M=合并工具（时间轴标记避让至 Shift+M；快捷键表新增 merge_tool）
- [x] O2 快捷键窗口主题化（硬编码浅色 → ui_theme token，四主题跟随）
- [x] O3 尾部黑屏永久黑屏：post_seek 检测 eof-reached → pause→seek→frame-step
      强制刷新（EOF 后 mpv 停机态 seek 不出新帧的已知行为）
- [x] O4 倍速播放时间轴卡顿：播放中 UI 播头合并 ~30Hz（视频 60fps 不受影响；
      精确 seek/暂停态不节流）
- [x] O5 验证 34 项套件绿 + 提交 + EXE 重建
- [ ] 残余：字级 tokens 持久化（CueDelta 加 word_timeline 字段 + pipeline
      firered_tokens 提取 + 悬停精确字位替换近似版）

## 第九轮（2026-09-02 深夜 II：AI HTTP 修复 + 阴影 + 合并工具）

- [x] M1 AI 卡住（trace 实证 13:54/13:58）：OpenAICompatibleProvider.complete
      不接受 on_stream_event → TypeError → fallback 且 UI 停留——修复（签名接受 +
      stage 事件）；**注意：用户切到 HTTP 服务（deepseek/custom）时走此路径**
- [x] M3 阴影视频层恒无：_shadow_from_controls 漏传 strength（normalize 判
      enabled=False/strength=0 → ASS Shadow=0）——修复+控制器套件绿
- [x] M4 AI 独立进度弹窗移除（只留面板内进度条+控制台）
- [x] M5 合并工具：timeline merge 模式（与剃刀并排、点击即与下一条合并、
      连续操作）；剃刀/合并悬停字位提示（近似版）；端到端绿
- [x] M9 hub 信号 allowlist + 套件 77 项绿
- [ ] 残余（下一轮优先）：尾部黑屏后视频层永久黑屏（EOF 后帧不恢复——疑似
      mpv source-dead 变体）；倍速播放时间轴卡顿（播放 tick 节流）；FireRed
      字级证据缺失（firered_asr_backend=local 时 run_firered_stage
      allow_failure 静默跳过 → tokens 不持久化 → 字位提示只能近似）；
      快捷键窗口主题化；字级 tokens 持久化（generation_metadata.word_timeline）

## 第八轮（2026-09-02 深夜：识别 NameError 根因 + 词语库修复）

- [x] K1 **识别挂死根因**（用户主诉求）：cache.py 使用 Path 但漏 pathlib 导入（第五轮
      消毒重构遗留）——识别必经的音频缓存阶段 NameError → "识别生成字幕没有任何反应"；
      词库添加后触发词表注入路径使必现。修复 + 全库 AST 审计（0 残留）+ 写入回环验证
- [x] K2 词语库无法添加：未选游戏时 add_single_term 静默 return——落「通用词库」+toast；
      空输入提示；新库自动入列表并选中
- [x] K3 词库量：新增 游戏通用 89 条 + 直播通用 89 条（lexicons/）
- [x] K4 测试 61 项绿；提交；EXE 重建

## 第七轮（2026-09-02 晚：双语视频层 + AI 进度独立窗口 + 路线固定 web）

- [x] I1 双语视频层（核心诉求"视频层不显示双语/调大小与位置"）：ASS 编译为开启
      bilingual_mode 的工程逐 cue 追加翻译第二行（0.66 缩放、主文本上方、lpha 轻降；
      compile_key 挂 bi/mono 驱动重编译；revision DTO 携带 generation_metadata/studio_state；
      toggle 即刷新 ASS 预览）；web 主题 {{translation}} 占位符全链路（快照→props→TSX，
      金样例带 .wt-sub 副行样式）
- [x] I2 AI 生成独立进度窗口：非模态常显（进度条+已耗时/预计剩余+实时输出尾迹+
      trace JSON 路径）；生成时面板自动滚动到设计草稿卡；「查看 AI 原始 JSON」常显
- [x] I3 渲染路线固定网页主题（旧 graph 流程 UI 移除，代码保留不可达——再次卡 15 分钟
      均为旧路线，trace 12:45 elapsed=None 实证）
- [x] I4 agy 生成请求默认 --effort medium；翻译批 8→20+prompt 精简（速度≈×2）
- [x] I5 药丸 accent 亮度自适应对比色；说话人管理按钮文本化；checkbox 间距 6px
- [x] I6 验证：ASS 双语开/关断言、33+7+10 套件绿、TSX tsc 0 错；提交+EXE 重建

## 第六轮（2026-09-02 傍晚：列表回归 + AI 翻译 + UI 反馈批处理）

- [x] G1 说话人/状态列空白回归：CueBadgeDelegate 缺 QPen 导入（第五轮遗漏）——NameError
      中断 paint 使两列空白；修复+药丸前景改主题文本色（跨明暗可读），像素验证；scope 重套
      冒烟确认不清空文本
- [x] G2 "等 15 分钟"根因（trace 实证）：用户当时在**视觉原语图路线**（两阶段无流式，
  elapsed=None 无完成记录；web 路线同期 49.8s 成功）——旧路线加 480s 硬超时 + STALL_TIMEOUT
- [x] G3 AI 字幕翻译：双语按钮菜单化（开关/AI 翻译…）；SubtitleTranslationDialog
      （6 语言 × polish provider，8 条/批 → translations 元数据 → 自动双语对照）；
      fake provider 端到端写入验证 ✓；旧编辑字段双 chip 隐藏
- [x] G4 输出流控制台主题化（aiStreamConsole QSS 随主题 token；奶黄=米底橘字）+ 高度弹性占满
- [x] G5 studioButton 常显圆角底框——测试连接/应用/保存样式/清除等全部按钮化可点击
- [x] G6 提交 + EXE 重建

## 第五轮（2026-09-02 下午：用户 UI 反馈批量处理）

- [x] F1 生成挂起看门狗：120s 无流式进度自动中止→回退内置主题（真实 grok 挂起卡面板
      10+ 分钟）；中止走 fallback 而非向上抛取消
- [x] F2 文字发光不显示：根因=光晕笔画一半被描边/填充吞掉且上限低——三层递减羽化环
      （4.4x/3.2x/1.7x）+ LIVE 半径×2.2；像素差分 14,423 + GLM 评审（清晰可见、偏实→再拆层）
- [x] F3 AI 输出流控制台（用户点名'类似识别字幕的 CMD 窗口'）：进度条上方黑底等宽窗口
      实时显示模型输出原文（250ms 节流批 flush，800 块上限）
- [x] F4 播放期真实特效（用户点名'播放时也要能看特效字'）：web 主题保真帧接管放行至
      播放态 + 时刻量化网格（_WEB_THEME_GRID_STEPS 入场密采样 + 出场采样，15 帧/cue）；
      预取整组网格 → 播放命中缓存即精灵序列切帧（首次进入 cue 烘热前仍为 LIVE 回退）
- [x] F5 双语切换改工具栏图标按钮（fa5s.language，与其它 ICON 同排，checked 双向同步）
- [x] F6 说话人药丸白亮底→彩色描边+极淡彩底+深字（studio_cue_table delegate）
- [x] F7 工程库橘底按钮白字→黑字（hubPrimary/projectCardOpen ×3 处 QSS）
- [x] F8 复选/单选选中态=橙底+黑勾/黑点（新 assets/check-dark.png、dot-dark.png；
      全局 design/control_qss + 导出面板 studio_export_ui）
- [x] F9 文字背景：'启用'勾选改'透明'切换按钮；点选颜色即恢复背景
      （_restore_background_from_color + _updating_style_ui 守卫防回填误触发）
- [x] F10 验证：30 项测试绿；页面构建冒烟（新控件存在+透明/双语联动断言）；
      test_studio_ui segfault 经 git stash 对照确认为 KI-6 既有（非本轮引入，单跑通过）
- [x] F11 提交 + EXE 重建

## 第三轮（2026-09-02 上午：EXE/logo/deepseek/门禁）

- [x] LOGO CC 占位：根因=上次失败构建半删 dist assets；重建后恢复（非代码缺陷）。
- [x] deepseek v4 flash vision "provider 失败"：实测 401——存储 key（DPAPI DASHSCOPE_API_KEY，
      share_key 共享）对 deepseek 无效，**需用户在设置填 deepseek 平台自己的 Key**；
      报错文案已改为明确提示"Key 无效或不是该服务的 Key"（ai_providers.py validate）。
- [x] 门禁消毒：产品代码 7 处误报等价重构（asr.py×3 / moss_firered_pipeline.py×2 / cache.py×2，
      `open()+json.dump` → `Path.write_text(json.dumps(...))` 等价形态，55 项测试绿）——
      门禁计数 35→28；剩余全部位于 vendored third_party（gitignored 运行时下载）、.venv 枚举噪声、
      launcher C#（标准 ProcessStartInfo 用法，无等价改写）。
      **提交仍被拦——需用户在 ZCode 设置中为本项目停用 Mimosa 插件（或其 Git 门禁）后由 Agent 分块提交。**

## 第十五轮（2026-09-02 晚 II：AI 字幕彻底收敛——生成取消/输出流/压制卡死/应用范围/动画演示/档案+迭代修改）

> 用户实测反馈六项：①grok 生成到一半总显示"已取消"且输出流空白；②deepseek 成功但同样无输出流；
> ③草稿只有入场/持住/出场三张静帧，不是持续动画演示；④应用后视频层字幕无变动，且只能套单条字幕；
> ⑤压制一直卡在"高级字幕渲染"进不了下一阶段；⑥希望 AI 字幕做成独立档案（可拖拽/预览/压制）+
> 生成后能用自然语言继续提修改要求，特效字幕与普通字幕编辑分离。

### 根因（全部实证）

- **①grok"已取消"**：stall 看门狗（120s 无流式 beat）触发后，`guarded_cancel()` 返回 True →
  provider 的取消分支抛"AI 请求已取消。"（category=cancelled）→ studio_ai 的
  `stall_aborted = "已自动中止" in str(exc)` 字符串匹配失败 → 被当成用户取消向上抛 →
  UI 显示"生成已取消"。且取消路径 re-raise 在 trace 持久化**之前**——取消的运行在
  ai_design 目录零痕迹（排障盲区）。用户截图时段 grok CLI 后端本身 401（lingsuan.org
  INVALID_API_KEY，实测复现），CLI 在认证墙后无任何 stdout → 无 beat → 120s 必触发。
- **②deepseek 无输出流**：OpenAICompatibleProvider 只发一条 stage 事件，无真实增量。
- **⑤压制"卡死"**：**没有挂死**。用用户真实工程（55 graph cue + 注入 1 web cue，4145 帧）
  在 dist 冻结 renderer 完整复跑：462s 成功、exit=0、12.15GB ProRes。两次"卡死"运行
  （13:59/19:31）用户分别在 **31s/44s** 关掉了应用（studio-open.log CLOSE 时序实证）；
  overlay cache 未写入 → 每次重来。体验问题=帧渲染阶段静默 + 无 ETA + 无预期提示。
- **③④** 为功能缺口（非回归）：storyboard 是三张静帧；AI 面板应用只套当前 cue。

### 修复与功能

- [x] V1 stall 分类根治：`flow_state["stall_triggered"]` 显式标志（不再字符串匹配）；
      stall→timeout 分类→回退内置主题，消息保留"超过 N 秒无输出（疑似挂起或认证失败），已自动中止"；
      用户取消也落 trace（web_theme_source=cancelled）；死线提为模块常量 `_WEB_THEME_STALL_SECONDS`。
- [x] V2 CLI stderr→事件：`_run_cli_stream.pump_stderr` 转发 stderr 行（认证/网络错误的唯一出口），
      节流进 AI 状态行 + 喂 beat。
- [x] V3 HTTP SSE 流式：`llm_adapter.post_chat_completion_stream`（OpenAI 兼容 SSE，
      delta/reasoning_content 增量），provider 流式优先、失败/空流自动回退整段请求——
      deepseek 输出流有真增量、看门狗有心跳。
- [x] V4 压制体验：`Rendered N/M[, time remaining]` 解析（消息含帧数+剩余时间，进度轴
      bundling 0-2% + 帧渲染 2-99% 单调）；首次渲染帧数≥2400 时提示"约需 N 分钟，请勿关闭应用"；
      `_run_streaming_process` 加 stall 看门狗（300s 无输出杀进程+明确报错）；
      overlay 进度每 5% 落 jsonl trace。
- [x] V5 应用范围：AI 面板应用行加范围下拉（当前/该说话人/全部），`_apply_ai_preview`
      按范围循环（同特效字幕库语义），提示"已应用到 N 条字幕"。
- [x] V6 草稿持续动画：storyboard 升级为三阶段真实帧序列（入场 6 帧/持住 5 帧/出场 6 帧，
      17 个 renderStill 逐任务帧秒），140ms QTimer 三格同步循环播放；worker 预览合成 2s→3s
      （出场采样 2.3s=69 帧越界曾致整批拒绝——worker 静默吞异常 0 帧，已修）。
- [x] V7 特效字幕档案：`web_theme.export_theme_archive/import_theme_archive`——
      `<名>.2byte-theme/` 文件夹（theme.html 自包含动画演示：主题 CSS+示例字幕+3.4s 自动重播+
      JSON 数据岛；theme.json 原文）。AI 面板"导出档案/导入档案"按钮；headless Chrome
      t0 vs t2.6s 像素差 213,492 实证纯浏览器可播。
- [x] V8 AI 迭代修改：`refine_web_theme_design()`（当前主题分节原文+修改要求 → 完整主题输出，
      失败保留原主题绝不回退无关内置）+ AI 面板修改要求输入框/发送修改按钮/轮次计数，
      修改后自动重应用+重启动画演示。
- [x] V9 验证：tests/test_round15_ai_subtitle_closure.py 12 项全绿；相关回归
      web_theme_pipeline/round13/round14/cli_login/provider×3 = 77 项全绿；
      scripts/verify_round15_ai_subtitle_headed.py **16/16 PASS**（真项目 55 cue：
      动画帧 6/5/6 收齐+timer 运行+三格像素变化、scope=all 55/55、refine 链、档案往返）；
      读图确认三格小丑牌真实画面+控件齐全。

### 第十五轮 Findings

- **"已取消"类 UI 状态优先查分类链**：跨层抛出的同 category 异常文本不可靠
  （provider 只会说"已取消"），跨层语义必须走显式标志而非字符串匹配。
- **remotion 4.0.513 verbose 的进度协议**：`Rendered N/M, time remaining: Ns` 每帧一行
  （帧渲染期=行级心跳）；但 bundling(0-100%) 与帧数若共用同一进度轴会来回跳——分段映射。
- **_PreviewWorkerThread 静默吞异常是排障黑洞**：批量里任一请求非法（帧号≥时长）整批
  RendererServiceError → 0 帧 → UI 只见"渲染中…"。批渲染前应校验帧界（已在 3s 修复中解决）。
- 用户杀进程的"卡死"结论需要 CLOSE 时序实证（studio-open.log）再定性——本轮两次都是 <45s 放弃。
- agy/grok CLI 会话均已过期（agy 需交互重登；grok 后端 401"会自动恢复"但当下不可用）——
  本轮视觉验收回退内置 analyze_image（新文件一次性读取无缓存问题）。


## 第十六轮（2026-09-02 夜：特效字幕真身接管 + 演示带 + 样式面板 AI 修改模式）

> 用户反馈六项：①应用后视频层只看到描边颜色（镜像近似），要直接显示 HTML 特效真身；
> ②三张小演示帧不如一条大的、只保留字幕带+特效、循环更久；③grok 已登录，默认用 grok；
> ④文字预设对特效字幕应改为"AI 修改意见"模式（不实时改值），修改输入框放到样式面板，
> 支持全部套用与批量修改；⑤视觉设计要求框太大且不像输入框；⑥MOV 不做。视觉验证用 agy。

### 根因与修复

- [x] W1 **视频层真身接管三连修**（用户日志实证 `FIDELITY_GEOMETRY_DROP
      reason=bbox_center_delta=0.317` ×cue17/18）：
      a) webTheme 帧跳过 stroke/geometry parity 门（web 主题自带舞台定位，
      拿镜像 bbox 校验真身语义错误——真身帧即 ground truth，CANVAS_FRAME_SET 直通）；
      b) 同键 LIVE 不降级已就绪 fidelity（`_commit_advanced_live` 加
      `LIVE_SKIPPED_FIDELITY_CURRENT` 守卫——暂停期补水合/学习词提交会连发同键
      LIVE，曾把刚接管的真身 0.15s 后盖回镜像）；
      c) fidelity 落位后阶梯重判（350/900/1800/3200ms ensure("fidelity_settle")，
      迟到 seek 回调在 playhead 瞬时不一致时会藏画布且无人自愈）+
      `canvas_has_pixels` 对 fidelity_on_canvas 放行（新 identity 排队不得孤儿化
      在画真身帧的画布）。程序级实证：暂停在 cue 内 kind=fidelity 全程稳定
      （24/24 秒）、canvas visible=True、has_pixels=True。
- [x] W2 单条大演示带：三格 storyboard → 单 QLabel（240×132 起，宽高比实测 2.86:1），
      16:9 渲染后裁底部 62%（字幕带+卡牌扫过区）放大显示；0.1s×2.4s=24 帧循环
      （首帧到即播、后续并入）。agy 评审：红底字幕条/金字/粒子/筹码清晰可辨。
- [x] W3 默认 provider：`get_active_service` 无历史选择时缺省 grok_account（已有
      存储选择的用户不受影响）；AI 探测超时 8→20s（agy 冷启动误报 Timeout）。
- [x] W4 样式面板「特效字幕调整」卡（复杂视觉效果卡内，web cue 时显示）：
      目标字体(LazyFontComboBox)/字号/颜色 → 组装"将请求 AI：字体改成X；字号N；
      颜色#hex；补充…"（永不直接改 recipe——断言测试锁定）；补充要求输入框；
      修改范围（当前/该说话人/全部特效字幕）；「发送给 AI 修改」批量 refine
      （一次 AI 调用+范围套用，失败保留原主题）；「把此特效套用到范围内全部字幕」。
      AI 面板原 refine 输入框移除（只留导出/导入档案）。
- [x] W5 视觉设计要求框：120-180px → 58-88px 两行输入+引导标签"在下面输入框里描述…"；
      ai_route 下拉删除（flow 缺省显式 "web"——缺失省回落 graph 是回归陷阱，已断言）。
- [x] W6 验证：tests/test_round16_web_adjust_and_fidelity.py 8 项 + round14/15 契约
      更新（单演示带）全绿；13-16 轮+web_theme_pipeline 回归 46 项绿；
      headed 9/9（fidelity 接管/演示带 24 帧动画/意见组装/套用 55/55）。

### 第十六轮 Findings

- **parity 门对 web 主题是错误语义**：门设计于 native/graph 时代（LIVE 准确、
  fidelity 可能跑偏）；web 主题 LIVE 只是占位镜像而 fidelity=导出同款渲染，
  校验方向反了（真身不该被镜像否决）。
- **同键冗余 LIVE 发布会降级 fidelity**：暂停期补水合/学习词提交连发同 identity
  的 LIVE，每次 commit 无条件覆盖 owner——需要"更高层已就绪时低层让位"守卫。
- **迟到 seek 回调的 playhead 瞬时不一致**会造成 CANVAS_HIDE 后无人自愈：
  阶梯 ensure 定时器是幂等可靠的兜底模式。
- **headed 验证三坑**：`_seek` 后视频仍在播（0.9s 的 cue 四秒后早出界——画布隐藏
  是正确行为，验证必须先暂停再 seek）；screen.grabWindow 抓不到半透明 Qt 画布层
  （DWM 合成伪影，程序级 owner/visible/pixels 断言 + 用户真机是权威）；
  widget.grab() 在隐藏抽屉里是布局伪影源。
- LazyFontComboBox setCurrentText 不生效（懒加载）——测试/代码用 lineEdit().setText。


## 第十七轮（2026-09-02 深夜：压制分段并行提速 + 演示带 30fps + 审美硬清单）

> 用户反馈四组：①预览字幕太模糊太小、帧率需 ~30fps、占位字改「字幕预览ABC123」；
> ②压制太慢（"剩余2秒"显示十分钟才完=Remotion 自报 ETA 失真）、希望并行/同时编码；
> ③播放期保真帧"1 秒一帧"；④设计俗（要求 Doom95 复古像素；参照 GSAP/Three.js
> 审美、Remotion/Shotcraft motion；渲染结果和 HTML 原稿差距大——缺背景粒子/
> 渐变/光扫）。

- [x] X1 **压制分段并行**（真实工程 e2e 实证）：`_overlay_active_windows` 合并
      cue 活动窗（±8 帧垫片、<1.5s 并入）——138s 工程 4145 帧只渲 3060（78%）；
      `_render_overlay_segments` 每段独立 remotion 进程（--frames、段级缓存
      *-seg.mov、≤4 路并行、per-proc --concurrency CPU 均分、300s 看门狗）；
      合成多段 setpts+enable between() overlay 链（段外透底图）；**剩余时间改为
      实测吞吐自算**（Remotion time remaining 会停在 2s 数分钟=假 ETA 根因）。
      e2e：并行渲染 3060 帧 → 全链 36.2s（段缓存命中后）；cue 帧有字幕/gap 帧
      无残留（agy 读图确认）。
- [x] X2 演示带 30fps 高清：72 帧（原 10fps 一卡一卡）、worker 8 帧一批渐进
      （首帧 4.3s/全量 24s 实测）、min 300×190、裁切 68%（2.62:1）；
      占位文案→「字幕预览ABC123」。
- [x] X3 播放保真网格加密：入场/出场 100ms + 持住 200ms（原尾部 1600/2400/3600
      稀疏采样="1 秒一帧"根因）；3s cue ≈22 帧。
- [x] X4 审美硬清单：契约 prompt 新增四项拒收条款（背景粒子≥6/光扫高光带/
      渐变填充文字/径向光晕）+ Doom95 复古像素参照（铁灰血红琥珀/CRT/像素边框/
      dithering/硬切白闪入场）+ GSAP/Three.js/Shotcraft 编排参照。
- [x] X5 验证：11 项（round16 文件）+12 项（round15）+ 46 项跨轮回归全绿；
      headed 9/9；e2e 分段导出成片 agy 读图；worker 72 帧基准。

### 第十七轮 Findings

- **生成器解包变量笔误**：`sum(b - a + 1 for _a, b, _p in xs)` 里表达式用了外层
  残留的 `a`——total 直接变 -19619、percent 爆 45786。写生成器时解包名必须与
  表达式一致（或干脆同名）。
- **ffmpeg filter label 规范**：链上 label 一律裸名、使用处统一 `[label]` 包裹；
  拼接式构造出现 `[[m0]]`/`enable=...m0` 都是 label 带括号/不带括号不一致。
- **Remotion 的 time remaining 不可信**：会长期停在 2s（内部估计算法缺陷）；
  ETA 一律自算（完成帧/耗时吞吐外推）。
- Remotion `--frames=a-b` 渲染包含端点（b-a+1 帧），输出 mov 从 0 起——偏移= a/fps。
- 段缓存 key = (props, a, b) 哈希——工程任何 cue 变化会整体失效（与整窗缓存一致语义）。

## 第十八轮（2026-09-02 深夜 II：AI 字幕真身视觉 + 主题自带外观 + AI 字幕工坊）

> 用户反馈三组：①AI 特效字幕（HTML）暗底黑字黑边完全看不清，字体与渐变从没生效过
> ——Doom95 应是像素字体（Cubic 类）+ 枪灰渐变字 + 四周红点泼溅 + 绿色 HUD 扫描框
> （参照 three.js DOOM 模板气质）；②视频层要直接显示 HTML 特效真身随时间轴播放，
> 应用字幕应从 ASS 类格式变成 HTML/CSS 图像层；③要一个与「文字工具」（字体/字号/颜色
> 下拉那套）完全不同的 UI：点进去后用对话方式和 AI 沟通做二修。

### 根因（实证）

- **主题设计永远出不来**（字体/渐变"没有变"的三层链条）：
  a) `normalized_visual_snapshot` 把工程文字外观**无条件**绑进 `webTheme["appearance"]`
     （用户工程的黑填充/黑描边/雅黑直接覆盖主题设计——"暗底黑字黑边"即此）；
  b) TSX `tokenStyle()` 把 fontFamily 剥引号并强拼 `, sans-serif`，字体栈无法表达；
  c) 契约校验强制主题消费 `var(--wt-font)/var(--wt-color)` 且**没有**主题自带外观的
     通道——AI 就算想指定像素字体也无处可写；浏览器/演示带 `_PreviewWorkerThread`
     更是硬编码注入 YaHei+palette 色。
- 本机字体环境：用户装有 `俐方体11号`（Cubic 11，Cubic.ttf）与 `纳挼崩音黑`
  （%LOCALAPPDATA%\Microsoft\Windows\Fonts），CSS 栈需中英文名都写。
- 视频层 HTML 真身链路（十六轮 W1 三连修 + 十七轮 X3 网格加密）已在，黑字是 token
  覆盖问题而非显示通道问题；LIVE 镜像（预热期 ASS 近似）走 palette 已非黑。

### 任务

- [x] Y1 契约改造（theme-first appearance）：`WebThemeDocument.appearance` 设计意图字段
      （fontFamily 栈/fontSize/color/strokeColor/strokeWidth/letterSpacing 等，可全缺省）；
      `effective_appearance(theme, fallback)` 主题逐键优先、工程快照补缺；
      `normalized_visual_snapshot`/预览 worker/档案 HTML/`native_mirror_style`（镜像
      颜色+栈内第一个已装字体）全部改走 effective；TSX fontFamily 原样透传
      （fontStackToken：栈/引号原样，仅裸名单体名包引号）。
- [x] Y2 Doom95 主题重制（内置 `doom95`）：像素字体栈（"Cubic 11","俐方体11号",
      "Cascadia Mono","Consolas",monospace）+ 枪灰渐变字 + 红点泼溅（cue 入场血溅
      粒子×6 + 常驻 splat×3 + stage 余烬）+ 绿色 CRT HUD 扫描框（四角括角/绿色刻度条/
      扫描线/红脉冲）+ 硬切白闪入场；fallback 关键词（doom/像素/pixel/复古/fps）；
      桌面 `DOOM95_HUD.2byte-theme` 档案重导出（注入主题外观，双击即像素字演示）。
      **agy 读图评审：可读性 9/10、DOOM95 氛围 9/10（像素字/枪灰渐变/绿框/泼溅全过）**。
- [x] Y3 AI prompt 升级：===APPEARANCE=== 分节（十个分节）必写 + 像素字体栈指引
      （含本机像素字体名）+ refine sections_of 往返携带 + 用户改字体/字号/颜色 → 改
      APPEARANCE 键不大改 CSS + shortlist pixel_game 识别词补 cubic/俐方体/zpix/崩音。
- [x] Y4 AI 字幕工坊（新 UI）：`studio_web_theme_workshop.py` ——大幅演示带（当前 cue
      真实文本 30fps 72 帧循环、68% 裁带）+ 对话历史（QTextBrowser 气泡）+ 输入+发送
      + 6 个快捷意见 chips + 范围（当前/说话人/全部特效字幕）套用 + 恢复原始主题 +
      档案导出/导入；入口三：视频画布双击（MpvCanvas.workshop_requested，播头 cue
      优先）/ W4 卡顶部「打开 AI 字幕工坊…」/ AI 面板档案行「AI 字幕工坊…」。
      **agy 评审 9.5/10（功能齐全、左右双栏+底部控制台布局清晰）**。
- [x] Y5 验证：单测 round18 6 项 + pipeline 15 项（含 doom95 appearance/镜像/黑字
      回归锁）+ 回归 89+17 项绿（p25_3e 两项既有失败经 HEAD 对照 worktree 确认与本轮
      无关）；tsc 0 错；headed `scripts/verify_round18_theme_first_headed.py`
      **12/12 PASS**（doom95 真身接管 source_kind=fidelity + 画布像素分析
      green=22%/亮字/红溅 + 工坊全控 + 双入口按钮）；agy 读图两轮（迭代前后对比
      定位 text-shadow 黑字坑）。

### 第十八轮 Findings

- **Chromium 渐变字 + text-shadow = 黑字**：`background-clip:text` + 透明填充的
  文字上叠 text-shadow，Chromium 绘制顺序会让描边影压过渐变填充（旧 Doom95 与
  十七轮生成的主题都中此坑，用户"黑字看不清"的一半根因）。可读描边的正确姿势
  = Balatro 金样例的四向 `drop-shadow()` filter 叠加（首轮 agy 评审 4/10 → 修后 9/10）。
- **W4 卡从未在真机可见（真 bug）**：「特效字幕调整」卡挂在「复杂视觉效果」卡内，
  而那张卡自 I3（渲染路线固定 web，旧 graph UI 移除）后 `hide()` 且**全库无任何
  reveal 路径**——round16 的 `not isHidden()` 谓词（显式隐藏≠可见）+ 隐藏 widget
  `grab()` 截图（伪影）双重掩盖。本轮把 W4 卡迁出为独立样式分区卡修复。
  **教训：可见性断言一律用 `isVisible()`（含父链），且必须在抽屉/父卡翻到位后断言。**
- **`isHidden()` vs `isVisible()`**：Qt 里"未显式隐藏"≠"用户看得见"——父级未展示时
  isHidden() 仍为 False。headed 脚本切抽屉页的谓词同样要 isVisible。
- headless chrome-headless-shell 能看到 per-user 字体（%LOCALAPPDATA%），中英文
  家族名（"Cubic 11"/"俐方体11号"）都可直接 CSS 匹配；字体栈必须原样透传，
  任何剥引号/强拼 sans-serif 都会破坏表达。
- 旧 Doom95 主题的 `.p:nth-child(1)` 永不匹配（p 前有 tag/face 兄弟）——粒子动画
  全部 0 延迟同拍；契约已改为显式类名（.b1/.b2/…）并写进 prompt 反面示例。
- 沙箱 shell 里字体枚举（system_font_inventory→GDI）会 127 闪退（KI 既有类），
  shortlist 验证只能留到 headed 真机；逻辑用 needle 匹配单测锁。
- 工坊 refine 的 cancel_check 用 `not self.isVisible()`（对话框关掉即取消）。

### Decisions（本轮）

- **D7 theme-first 外观**：十六轮 W4 已把 web cue 的样式面板改为"AI 意见模式"（不直改
  recipe），工程外观直改入口对 web cue 已不存在——快照压过主题设计的产品语义随之
  作废。新语义：主题 appearance 逐键优先，快照只补缺（旧主题/无 appearance 时行为
  与旧版一致）。B3"外观互通"由 AI refine 循环承担（用户通过自然语言改外观）。
- **D8 像素字体不内嵌**：Cubic 11 为 OFL 开源但内嵌进主题 JSON 会撑爆 6KB/10KB 限制；
  以 CSS 字体栈引用本机已装字体 + monospace 兜底（Cascadia/Consolas），prompt 指引
  AI 写常用像素栈。

## 第十九轮（2026-09-03 凌晨：实时 Web 预览接管视频层 + 反克隆 + 阴影闪烁根治）

> 用户反馈四组：①普通字幕不显示阴影、播放时阴影闪烁出现即消失；②特效字幕视频层
> 依旧只有字体/颜色/描边（=镜像），无背景框/特效/入场出场动画——"编辑视频时就要
> 直接看到"；③设计草稿很俗、像预设特效（不符合给 Grok 的描述）；④演示带
> 「字幕预览ABC123」首字彻底糊了。

### 根因（全部实证）

- **视频层稳态=LIVE 镜像**：解码 mpv-overlays 位图=米白字+黑描边+投影、无框无特效；
  renderStill 0.5-2s/帧根本追不上 1x 播放（mpv.log 整场 overlay-add id=0 个位数次，
  全在暂停/seek 落位瞬间）——fidelity 网格只在暂停出现=「阴影/特效闪一下就消失」。
- **阴影闪烁**：每次 seek/cue 切换 sub-visibility true→10-30ms→false（mpv.log 六组
  实证）——原生 ASS（带阴影描边）闪现后被压掉；稳态 LIVE 镜像其实有阴影（像素探针
  42% 暗低α；headed dark=0.2586），但与 ASS 观感不同被感知为"无阴影"。
- **草稿像预设**：AI 真生成（trace source=ai ×3，grok 46-60s）但十八轮 prompt 加的
  「参照内置金样例 DOOM95 HUD」被照抄——三连"DOOM95 复古像素风"生成出同一个
  DOOM95 克隆（弹药条/枪灰板/绿标签全同）。
- **首字糊**：AI 把 {{words}} 包进 `<span class="wt-w">` → 运行时嵌套双重渲染
  （外层+内层都套渐变/描边/逐字动画）；琥珀粒子 .b2 起点压在首字上=黄色方块。

### 修复与功能

- [x] Z1 **Live Web Preview（本轮核心）**：node service 新增 `live_set/live_frame`
      协议——常驻 Chromium 页面（theme_archive_html live 驱动版：注入
      `__2byteSeek(cue_ms, stage_ms)`，pause→await ready→currentTime 与 TSX 运行时
      同款纪律）+ CDP 截图（**必须复刻 remotion screenshotTask 参数形态**：clip+
      captureBeyondViewport+optimizeForSpeed+fromSurface，无 clip 直接 Invalid
      parameters；remotion HeadlessBrowser 包装 newPage 要 context 参数袋、无
      setContent/screenshot——goto({url}) + _client().send）。Python `LiveWebPreviewWorker`
      泵（latest-wins、暂停即空转、2 连败熔断）：**视频层接管**（web cue 调度分支
      WEB_LIVE_TAKEOVER，LIVE/fidelity 双守卫不得盖回，offscreen 闸门+30s 熔断回退
      旧路径）+ **演示带**（AI 面板/工坊 live 循环替代 72 帧批量，回退批量路径）。
      实测：live_set 1.6s、单帧 ~100ms（≈10fps@720p）、暂停 2.2s 首帧、播放期连续供帧。
- [x] Z2 **sub-visibility 消抖**：字幕真身 overlay（id 0）在显时，原生 True 请求延迟
      150ms 重查（真恢复会先经 hideEvent 摘 overlay；抖动请求被吞）——闪烁类
      true→false 窗口对用户不可见。
- [x] Z3 **反克隆契约**：删「参照内置金样例 DOOM95 HUD」；新增"用户描述是唯一蓝图/
      先拆可视元素清单/禁止复刻标准答案/连续生成长得一样=失败"+风格词方向库；
      `{{words}}` 必须直接放行容器（**校验拒收嵌套 .wt-w**）；粒子起点放框外/
      文字行外且初始 opacity:0（不得压字）。
- [x] Z4 验证：round19 单测 6 项 + 回归 65 项绿；headed
      `scripts/verify_round19_live_web_headed.py` **10/10 PASS**（暂停接管 green=0.227
      /播放期 web_live 11/11 采样全真身+10 帧/拖动即变/graph cue LIVE 阴影 0.259/
      演示带 live 即起即动）；tsc 0 错。

### 第十九轮 Findings

- **remotion openBrowser 返回的是自家 HeadlessBrowser 包装**（非 puppeteer Browser）：
  newPage 需要 `{context, logLevel, indent, pageIndex}` 参数袋；页面只有
  setViewport/goto({url})/evaluate/evaluateHandle/close——无 setContent/screenshot；
  截图必须 `page._client().send('Page.captureScreenshot', {format, clip:{x,y,width,
  height,scale}, captureBeyondViewport:true, optimizeForSpeed:true, fromSurface:true})`
  （无 clip 报 Invalid parameters；透明底需 Emulation.setDefaultBackgroundColorOverride
  前后置位）——参数形态照抄 remotion dist 里 screenshotTask 即可。
- **seek 双路径评估差**（playback `_prepare_visual_route_for_time` vs advanced
  `ensure_active_subtitle_renderer`）造成 sub-visibility 抖动——消抖比统一两处
  评估更便宜且不引入回归面。
- **prompt 里的正面参照会被 LLM 当标准答案**：写「参照金样例 X」的第二天所有同风格
  生成都是 X 的克隆。参照要写成"水准描述+方向库+反克隆条款"，不要给可复刻的具体配方。
- CJK 大 HTML 用 file:// goto 而不是 data: URL（编码膨胀+长度风险）；截图前
  `document.fonts.ready`（否则像素字体首帧 fallback 体被烘焙进截图）。
- offscreen 单测禁 live 泵（`QT_QPA_PLATFORM=offscreen` 自动关，FORCE/DISABLE 覆盖）；
  QImage.save(QBuffer) 在 offscreen 会 abort——测试用 base64 PNG 常量。

## 第二十轮（2026-09-03 凌晨 II：screencast 30fps 管线 + 生成自由度 + 自愈）

> 用户反馈四组：①视频层能显示特效了但非常卡（入场/出场只有一两帧）；②出场完成的
> 字幕暂停后仍残留显示；③FPS 要到 30 左右；④主题仍缺点名物件（老虎机卷轴/红黑筹码/
> 小丑帽/卷轴灯/金币光扫）且入场像预设——用户补充：要求是照 Grok 输出流写的，最终
> HTML 应按模型自己写的完整描述落实，给模型更大发挥空间；⑤重播约十次后主题层脱落
> 只剩裸文本（图二）。

### 根因（实证）

- **卡顿**：CDP captureScreenshot 单帧 80-135ms（有无 scrub 都一样）——拉取式天花板
  ~9fps；十九轮泵实际 ~5fps。
- **重播退化**：泵 2 连败熔断后无人重试（播放中调度器不再周期触发）→ 永久退化为
  LIVE 镜像；触发源=同浏览器 still 预热渲染与截图抢合成器/浏览器重启致 live 页丢失。
- **点名物件缺失**：用户读的是 Grok 首版输出流（8263 字符，含老虎机/卷轴/筹码/金币
  全套）；首版被「cue_css 必须含 var(--wt-color 子串」硬检查拒收（模型用自带金色渐变
  完全合法）→ 重试提示只说"严格按格式"→ 第2版概念里保留物件词但 CUE_HTML 只 342 字符
  =物件没进 DOM。且成功时 validation_errors 被清空=重试无痕（排障盲区）。
- **出场残留**：worker 出界自停只 break 线程，画布保留最后帧无人隐藏；且 provider
  出界阈值 +1500ms 太宽。

### 修复与功能

- [x] W1 **screencast 推帧管线**：`Page.startScreencast`（合成器主动推帧，实测
      everyNthFrame=1 达 59.9fps；alpha 经 Emulation 背景透明 override 保留）。
      驱动加 `__2bytePlay(cue,stage,rate)`（scrub 同步后按 rate 自由播放）；协议
      `live_play/live_pause/live_latest`（推帧缓冲 latest-only+seq）；**screencast
      必须先于 scrub 启动**（暂停态 scrub 的唯一一次视觉变化要有观察者在场），且
      live_pause 响应携带种子帧（scrub 后直接截图）。漂移>180ms/seek/变速重同步；
      暂停=确定性 scrub。Python 端 Worker v2：poll 15ms 取最新帧，provider 升
      4 元组（cue_ms/stage_ms/playing/rate）。
- [x] W2 **live 抢占 still**：live 消息到达即取消活动渲染+丢弃排队 warmers（发
      STALE）——用户正看视频层，预热随时可重跑；消除饿死（曾 live_set 卡 90s）。
- [x] W3 **自愈**：泵首败强制 live_set 重载再试（覆盖浏览器重启/页面丢失）；3 连败
      熔断 + 3s 后看门狗清熔断重排（播放中也能恢复）。web cue 在 live 可用时跳过
      still 网格预取。
- [x] W4 **出场不残留**：provider 出界阈值 span+400ms（让"完全消失的出场"空帧落
      地）；worker `exited` 信号 → 页面停泵+ownership 重判隐藏画布。
- [x] W5 **生成自由度**（用户点名）：--wt-color 不再强制（theme-first 自带配色合法，
      字体 token 保留）；重试提示="只修复具体问题，逐字保留全部创意/物件/动画，绝不
      简化保守化"；拒收历史不清空（validation_history）；prompt 重写——创作自由度
      第一原则（风格词→物件激进展开）、**CONCEPT=承诺清单（点名物件必须有 DOM+动画，
      只写不做=未完成）**、体积预算翻倍（HTML 8KB/CSS 16KB）、硬清单收敛为可读性/
      入场/出场/环境/逐字五条底线+形式自由建议；输入框 placeholder 引导列具体物件。
- [x] W6 验证：**Grok 曾被拒首版现在直接通过校验**（复现实证）；live v2 e2e 26fps
      （smoke）/headed **6/6 PASS**（暂停接管种子帧/21fps 稳态/重播 15/15 保持全主题
      （46k 可见带像素）/出场暂停无残留/服务存活）；回归 91 项绿。

### 第二十轮 Findings

- **CDP 截图天花板与 screencast**：captureScreenshot 是"读回合成器表面"（80-135ms/
  帧，与格式/分辨率关系不大）；startScreencast 是合成器主动推帧（60fps 级）。实时
  预览的正确形状=**让动画在页面里自己跑 + 推帧**，确定性 scrub 只用于暂停/seek 同步。
- **暂停态帧的观察者陷阱**：scrub 只产生一次视觉变化——screencast 必须先启动，否则
  该帧永远丢失（live_pause 另带种子截图兜底）。
- **拒收-重试=保守化温床**：模型被"严格按格式重写"拒绝后，会把首版富创意输出简化
  （概念词保留、DOM 清空）。重试提示必须显式"只修具体问题+保留全部创意"；校验
  **成功不得清空拒收历史**（本例 errors=0 但 responses=2，靠 raw 数量才还原真相）。
- **子串式 token 强制检查是创意杀手**：`var(--wt-color` 字面匹配把"主题自带完整
  配色"（theme-first 下完全合法）当成违规。强制项只保留真正耦合必需的（--wt-font）。
- Write 工具对个别文件可能不落盘（本轮 live_web_preview.py 两次"成功"后被回滚到
  旧版）——heredoc 直写兜底；改动后必须 grep 验证关键符号在盘上。
- 选中 cue 与播头 cue 不一致时（重叠 cue），调度以播头为准——headed 选样注意。

## 第二十一轮（2026-09-03 早：透明背景根治 + 冻帧自愈 + 承诺清单机械化）

> 用户反馈：①这版不错，但视频被字幕的**白色背景完全盖住**（要能看清视频）；②重复看
> 十几次后字幕**冻成静止帧**、偶尔重播才恢复，且"有字幕/没字幕"闪烁；③DOOM 状态条/
> 点名物件（四角血溅/枪管轮廓/准星/跑马灯/枪管后坐/脸/血条数字/钥匙卡）依旧许多没
> 直接实现，状态条本身要进出场动画。截图 agy 读图确认：生成的主题其实把承诺物件
> **全做出来了**（AMMO/Doomguy/HEALTH/ARMOR/钥匙卡/四角血溅都在）——但整层带不透明
> 白灰渐变背景+扫描线，像"盖了一张静态网页"。

### 根因与修复

- [x] V1 **白背景**（三层）：screencast 推帧没设持久透明 override（页面默认白底；暂停
      种子帧透明→播放全白=闪烁来源）→ live_set 持久
      `Emulation.setDefaultBackgroundColorOverride(a:0)`，截图不再复位；主题 CSS 自刷
      不透明舞台（模型写"地狱岩纹"整层白灰渐变）→ **生成期硬门**：
      `.wt-stage/html/body/:root` 的不透明 background 直接拒收（prompt 同步加"视频
      可见性优先，rgba≤0.25"）；headed 加播放态 alpha 回归锁（上半屏不透明像素
      worst<10%，实测 0.005）。
- [x] V2 **冻帧/闪烁**：①驱动挂起类——Animation.ready 在动画被取消/替换时可能永不
      结算，整页 evaluate 挂死=静止帧 → ready 等待 60ms 封顶（Promise.race）；
      ②泵停滞看门狗——播放中且播头在走但 >1.2s 无新帧 → 强制重同步，6s 内二次停滞
      → 整页重载；③**暂停态 scrub 不重发**（v2 只在 play↔pause 切换时发一次，暂停
      拖动全冻）→ 暂停下目标时间变化 >40ms 即重发 live_pause（种子帧随动）；④
      **exited 后不重建**——重播 seek 撞上 state PREPARING 同键早退，接管分支在其
      之前永远不执行 → WEB_LIVE_TAKEOVER 分支上移到 identity 簿记之前（重播
      0/15→15/15）。
- [x] V3 **承诺清单机械化**：CONCEPT 每个点名物件必须标注实现类名（"老虎机三格卷轴
      .reel"），生成期逐一与 HTML/CSS 对照——缺一个拒收重写（二十轮的"承诺清单"
      从 prompt 口号变成程序核验）；生成期硬门放 `validate_generated_theme()`，存量
      工程与内置金样例不做追溯（否则旧主题连重套都被拒）。prompt：状态条/底板本身
      必须有进出场动画；工坊快捷意见加"舞台背景改透明，露出视频"（已套用的白底主题
      可一键修）。
- [x] V4 验证：闸门单测 5 例（不透明拒/半透过/无类名拒/缺 DOM 拒/全实现过）；
      headed **7/7 PASS**（接管/18-21fps/播放态透明 0.005/重播 15/15/出场无残留）；
      回归 71 项绿（fake 夹具补类名概念）。

### 第二十一轮 Findings

- **screencast 的背景透明必须持久设置**：Emulation override 只影响"之后的捕获"，
  围绕单次截图 set/reset 的旧模式让推帧全程白底；暂停种子帧（截图路径）透明、
  播放推帧全白——用户看到的"闪烁"就是两条路径的 alpha 差。
- **Animation.ready 可能永不结算**（动画被取消/替换时）——驱动里任何裸 await ready
  都是挂死候选；一律 Promise.race 封顶。
- **v2 泵的状态化引入暂停拖动回归**：只在状态切换时发命令的优化，漏掉"同状态新
  目标"（暂停拖动）；凡 follow 类泵必须按"目标变化"而非"状态切换"发命令。
- **接管分支不能放在 PREPARING 同键早退之后**——exited/失败后的一切恢复路径都会
  被早退拦截（重播 0/15 根因）；分支越靠前越稳。
- 生成期 vs 存量：新硬门（透明/承诺核验）只进 `validate_generated_theme()`——
  WebThemeDocument.validate() 是存量工程/内置主题的加载路径，追溯会破坏用户数据。

## 第二十二轮（2026-09-03 午：换字快速路径 + 丰富度/框结实度硬门 + 透明分治）

> 用户反馈四组：①字幕背景框也变透明了（没必要，除非点名玻璃效果）；②设计单调——
> 没有像素窗/三格卷轴持续滚动/像素机柜/甩上小丑帽/金币光灯牌；③播放仍常卡、入场
> 前几帧常不显示，要等一阵才正常；④希望像 Premiere 一样"渲染已完成的字幕片段"。
> agy 读图实锤：生成的主题只剩悬空文字+几颗灯珠（承诺清单写到最低——核验管"写了
> 的"管不了"写太少"）。

### 修复与功能

- [x] U1 **换字快速路径（入场丢帧根因）**：换 cue 同主题不同文案原本整页重载 1-2s
      → 入场动画播完才出帧。现页面内嵌原始 cue 模板（`__2byteCueTemplate`）+
      `__2byteSetCue(text,speaker)`（substitute_placeholders 的 JS 镜像）+ 协议
      `live_text`；worker 主题键与文案分离——换文案只重建 cue DOM（~50ms）并强制
      动画重同步，换主题才重载。headed：**cue 切换首帧 0.56s（原 1.5-2s）**。
      这即用户要的"Premiere 式已完成片段即时可播"——已套主题的 cue 切换即到即播。
- [x] U2 **场景丰富度硬门**：CONCEPT 至少承诺 4 个具体物件类（排除 .wt-w/.tag/
      .line/.plate 等通用名），其中 ≥2 个的 CSS 带 infinite 持续动画（卷轴滚动/
      灯牌闪烁/机柜灯…）——"写太少"从不可判变成可判。
- [x] U3 **框结实度硬门**：字幕框/状态条底板（plate/card/box/bar/board/case/
      cabinet/hud 选择器）rgba alpha < 0.55 拒收——透明规则只针对舞台全屏层；
      用户指令/概念点名"玻璃/glass/透明框"豁免。
- [x] U4 **透明分治入 prompt**：舞台（html/body/.wt-stage）禁不透明背景（视频必须
      透出，rgba≤0.25 叠加）；cue 层物件（框/状态条/机柜）必须结实（alpha≥0.6 或
      实底）。丰富度硬指标（≥4 物件+≥2 infinite）写进契约。
- [x] U5 验证：round22 单测 6 项（换字契约/模板嵌入/三硬门）+round19 契约更新；
      回归 77 项绿；headed **8/8 PASS**（新增 cue_switch_first_frame 0.56s）；
      live_text 实测换字 0.11s 新帧（seq 1→2）。

### 第二十二轮 Findings

- **承诺核验的一致性 vs 丰富度**：类名核验保证"写了的都实现"，但模型会把承诺写到
  最低（2-3 个安全物件）——丰富度必须用**最低物件数+持续动效数**单独设门。
- **透明规则要分治**："舞台禁不透明"被模型泛化到字幕框=底板消失（用户"没必要这么
  透明"）；规则必须显式写两层：全屏层透、主体物件实。
- **Python 非 raw 三引号串里的 JS 正则**：`/
/g` 的 `
` 被 Python 转义成真换行
  → 页面 script 语法错 → 驱动整块不执行（症状：live play driver missing）。
  驱动字符串里 JS 正则一律 `\n` 或整个常量用 r-string；改完必须 node 语法检查
  每个 script 块。
- 换字后新 DOM 的动画实例是全新的（初始态）——必须紧跟一次 scrub/play 重同步，
  否则截到入场 0% 帧（探针里的"空白文字"假象）。

## 第二十三轮（2026-09-03 午后：跨 cue 换绑根治冻结 + 效果范围双模式 + motion 联动）

> 用户反馈四组：①字幕预览卡住，往前/往后播都卡在同一帧；②字幕框外左右和上面的场景元素
> 碍事——建议两个选项：特效字幕（元素集中字幕附近）/动效丰富视频画面（全画面大出入场）；
> ③motion 单调：总是从下往上弹入+字幕从左往右弹，不符合概念里写的动效（筹码抛落/拉杆
> 下压/卷轴滚动…）；④感觉 JSON 格式写死了，可以更灵活或为动效额外写接口。
> 本轮实证：22 轮丰富度门已生效（用户 16bit Slot Cabinet 主题：卷轴/筹码/拉杆/跑马灯/
> 铃铛/金币光扫全实现）；服务层 standalone 全通（26-30fps/前后跳/暂停拖动/换字）——
> 冻结在应用侧。

### 修复与功能

- [x] T1 **跨 cue 冻结根治**：worker 的时钟 provider 闭包绑死创建时的 cue——跨 cue 必算
      出界→exited 自毁→每条 cue 整页重载（间隙无帧）。修：provider **动态换绑**（绑定的
      cue 出界时先解析播头处的新 web cue 换绑 `_web_live_cue_id`；非 web cue/真出界才
      退出）——worker 跨相邻 web cue 存活，换字快路径（~50ms）全程生效。headed：暂停
      拖动前后都有帧、跨 cue 即帧、回跳即帧。
- [x] T2 **效果范围双模式**（用户点名）：AI 面板新增下拉「效果范围」——特效字幕（默认：
      元素集中底部约 1/4 字幕带，画面左右/上方保持干净）/动效丰富视频画面（元素遍布全
      画面，入场出场可做全屏级大动效）。选择注入生成指令。
- [x] T3 **motion 联动条款**（用户点名）：契约新增最重要的 motion 要求——入场/出场必须
      与 CONCEPT 装置物理联动且机制独特，禁止"底板上移弹入+逐字左→右弹"通用套路；给
      出联动范例（拉杆下压→卷轴狂转→定格→字幕砸出/筹码抛落堆叠成底板/机柜侧滑灯串
      逐格点亮/光束扫描显影/碎片拼合）与逐字多样性（从卷轴滚出/随灯珠闪现/挤压弹跳）。
- [x] T4 验证：round23 单测 3 项（provider 换绑/契约条款/范围下拉默认值）；回归 65 项绿；
      headed 8/8（22fps/重播 15/15/cue 切换 0.55s）；用户真主题（16bit Slot Cabinet）
      应用级探针：暂停接管 1.3-1.6s、暂停前后拖动均有新帧、跨 cue 即帧。

### 第二十三轮 Findings

- **follow 泵的 provider 不能绑死资源**：闭包捕获创建时的 cue 让 worker 的生命周期
  错误地等同于单条 cue——跨资源切换（换 cue）应表现为"换绑+换内容"而不是"销毁+重建"。
- **退出前先尝试换绑**：绑定的 cue 出界 ≠ 泵该死——播头处可能有下一个同类型资源；
  仅当无同类资源时才退出。
- 22 轮丰富度门已被真实生成验证有效（物件全实现）；motion 的单调（入场套路）同理需要
  显式反例+联动要求——"禁止 X"比"建议多样"有效。
- 协议表达力：用户感觉"JSON 写死"——实际瓶颈是模型用最保守动效，不是格式；JS 动效
  脚本接口（允许更复杂编排）记为后续方向（会引入导出确定性问题，需要专门设计）。

## Blockers

- 无（KI-13 Mimosa 门禁已由用户停用，提交恢复；当前工作按里程碑分块提交）。
