# MotionSpec 定点修复与字幕编辑选框

## Goal
在正常 Provider/Studio 入口实现一次白名单数值修复和真实渲染选框；完成合成素材真实生成、本人视觉审核、应用保存及新进程重开，交付独立完整包。不 push。

## Non-goals
保留 ±80、作者/名称/身份/保存契约、完成页/三路导出/P6.2/取消/Build Truth；不扩张修复严格播放四门、mpv PTS、旧 HTML 像素等价或 ASR。用户配置、工程、旧包及已有 README 修改均保留。

## Acceptance criteria
- [ ] 两指定请求取证与重放，缺失原稿明确记录。
- [ ] 完整本地验证；只修 validator 标明的有限数值越界路径，一轮同 Provider patch，严格 diff、重验、取消/operation/generation/stage 与 receipt 关联。
- [ ] 选框依据最终字幕主体/描边，字体 ready/稳定布局和单一坐标链路；无选择/播放无 handles，事件驱动失效，不每 tick 同步 DOM/repaint。
- [ ] 合成同句/短/超长/多行 × 普通/静态/HTML，125/150/175/200% DPI、缩放/resize/样式/选择/播放，真实截图与几何。
- [ ] 最多三轮正常 UI 真 API 三稿，本人查看15帧、选择、应用、保存、退出/新进程重开一致。
- [ ] 聚焦与既有回归、三路导出/取消/P6.2；新隔离 onedir 与 Build Truth/完整目录、包内复验。
- [ ] PROJECT_STATE、架构、交接 README/索引、分块提交，区分源码/冻结/本人视觉/未验证。

## Current state
入口 HEAD 459a4b2d9f0c666e6e0e95813e8c65f866eae9c9；已有修改 docs/reports/archive/2026-09-12-cli-playhead-html/README.md 与未跟踪 dist-prev-8f242df-prebuild/。历史构建为9683056，不能当当前HEAD。

## Tasks
1. 取证、复现与可控几何诊断。
2. 白名单 MotionSpec repair 实现、恶意/迟到/重放与真 Provider 入口。
3. 渲染主体选框实现与 headed 矩阵。
4. 正常 AI 闭环、回归、构建/冻结、交接。

## Verification strategy
新隔离目录 tmp/motion-selection-20260912；Qt 单测逐文件 offscreen，headed 审计经正常应用入口。只使用合成字幕/画面调用既有 Provider，不输出凭据。视觉由本助手直接读图；不调用外部模型审核。性能与构建串行。

## Decisions
用户本轮直接请求覆盖历史外部视觉/次数限制；不把历史计划的子代理分工当作本轮委派要求。

## Findings
- 现有 recover_generated_names 会先完整 WebTheme 验证；MotionSpec 越界在这里抛错，现有 repair_names 仅处理缺名，数值建议没有可执行 repair 协议。
- 现有 SubtitlePositionOverlay 自行用 Qt 字体估算文字代理；需对照实际源渲染与坐标实测后修复。

## Progress
- 已读取用户完整请求、截图、最新交接和当前入口状态，开始精确取证。
- MotionSpec typed range error、一次同客户端 patch/严格字段与结构 diff/完整重新验收/独立 receipt 已实现；28项新增与40项名称回归通过。首次沙箱 Shiboken DLL 拒绝访问不作为代码失败，正常本地隔离进程复验通过。
- 两历史原稿均存在。cfd03 实际另有 track4.to.rotationY=180、B rotation=360 和 B/C 的 backgroundPositionX="0%"/"100%"；严格只改单字段不能关闭整组，此事实不会被隐去。fbbc 有两处 ±180。历史有效prompt未持久化，依据当时堆栈与源码可核对构造路径，但不能冒称保存了请求HTTP正文；新请求补存真实有效prompt/hash/schema/client type。
- 已定位选框源码差异：Qt代理使用基础style并强制按viewport软换行；高级/HTML渲染使用解析appearance与transform、实际字形。可见性判定仅查播放头cue，漏查人工selected_id。新几何通路与headed取证进行中。

## Blockers
尚未判定；历史严格播放/PTS/像素门按原状态保留，不作为本轮扩张理由。
