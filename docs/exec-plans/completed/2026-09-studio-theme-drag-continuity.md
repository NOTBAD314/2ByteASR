# Studio 主题完整性、工程库与拖拽连续性

## Goal
落实用户新 EXE 四张截图反馈：Studio 自绘主题、菜单与审核字体、主页入口区分、工程库紧凑行、无用分隔线、字幕实时拖拽；调查整个窗口偶发闪黑。交付独立新 EXE 和八项总结、下一阶段优先级。

## Non-goals
不改识别 schema、工程格式，不触碰用户配置/工程/输出；不顺手重写播放器或升级 Qt。用户已停用 agy，由 Codex 自身读图。

## Acceptance criteria
- [x] 五主题在主页、隐藏后重开的 Studio、时间轴实际像素、复用菜单/下拉和审核区一致。
- [x] 主页工作台有主题专属的区分色；紧凑行的状态/打开操作清晰，Hub 无孤立分隔线。
- [x] 字幕按下→连续移动→松开期间文字实时跟手；取消/撤销正确，拖动不反复写工程。
- [x] 全窗闪黑调查有证据，确定性问题修正，无法复现的原因明确保留；播放/seek/页面切换回归。
- [x] 源码及冻结进程 UI/交互验证、相关回归测试、独立包指纹核对。
- [x] 更新状态/架构/计划，交付八项总结及 3–5 项下一轮优先级。

## Current state
已完成本轮修订和源码/冻结验证；全窗闪黑没有稳定复现，不标修复，转KI-23继续追踪。入口HEAD d572f94，只有未跟踪的 dist-prev-8f242df-prebuild/，保持原状。上一包 feedback-20260908。上轮只检查外层 QSS，遗漏 timeline 实绘和复用菜单。用户明确闪黑涉及整个软件窗口。

## Tasks
1. 定位主题表/复用控件、局部字体与窗口重绘；建立回归。
2. 实现主题/工程库/工具栏 UI 修订，headed 验收并提交。
3. 修正实时字幕拖动，验证原生 mpv 像素、取消/提交与性能；调查闪黑。
4. 独立构建/冻结审计、项目质量审视，关闭计划。

## Verification strategy
Qt 文件隔离 offscreen；headed 固定隔离配置与合成媒体，用实际 Qt 控件事件以及 mpv 截图验证。主题检查覆盖注册表完整性及已创建 popup 的热切主题；拖拽在松开前采样文字位置，不能只检查 handles。冻结沿现有 acceptance 临时目录守卫。性能结果区别 GUI/提交帧与显示器/声卡实际输出。

## Findings
- timeline_theme.TIMELINE_PALETTES 缺 grape，未知 key 回退 WARM_TIMELINE，直接解释奶油时间轴。
- create_studio_menu 在创建时烘焙局部 QSS；隐藏菜单不在上一轮 visible-only 刷新覆盖内。
- Studio toolbar 隐藏项目动作，但分隔 QFrame 不在隐藏集合。
- LazyFontComboBox 在 parentless 阶段被 Polish 安装整窗奶油 QSS，加入 Studio 后仍以 91KB 局部样式覆盖主题。ParentChange 归还样式所有权，保留真正局部定制。
- 连续拖动每个 mouseMove 重启 24ms 单次定时器，导致饥饿；原生字幕还缺临时 LIVE 通道。松开后异步 LIVE 结果可复活，导致双份文字。

## Decisions
使用现有 PySide6、主题 token 和命令事务；采用现有设计审查 skill 的局部升级方法，保持用户指定葡萄紫品牌。

## Progress
- 2026-09-08：读取当前状态/架构/活计划导航，确认用户黑屏范围并创建计划。
- 13:21：源码 headed 20260908-132023 的 29 项通过（五主题实绘/复用菜单、字体像素、原生字幕拖动/单次提交/撤销/取消、填充工程行与实际打开）。19 项相关单测通过。自读图发现少工程时行间距拉伸，增加顶对齐，待下一次验证。
- 本轮窗口 Hide/Show/WinIdChange 和 80ms 全窗截图监测未复现全窗闪黑；采样不能排除单帧，也不能据此宣称根因已修复。
- 13:30：源码最终 `tmp/theme-track-playback/headed-/20260908-132921/` 34/34。额外发现多轨普通字幕撤销只重绘 handles，LIVE 未失效；补入 cue 样式刷新分支后实际像素恢复。38 次临时栅格变换 P95 5.74ms、最大5.83ms，拖动期间 ASS 编译/undo 增量为0。自读图确认主页、工程库两状态紧凑行、复用菜单和审核字体；Qt截屏原生视频黑区不作黑屏证据，视频使用独立mpv截图。
- UI里程碑提交 cfb5eb7。15文件122项回归通过；新增隐藏画布发布测试及最后 cue 分支修改待定向复测。
- 13:35：最终定向复测38/38（7项新反馈契约+31项编辑渲染），合计15文件123项通过；源 `feedback` 原有22项真实G/适配/音频首尾/导出回归通过。开始独立构建及冻结审计。
- 13:42：独立新EXE f9c8ac3（13:36:15 CST）完成，冻结UI34/34+反馈22/22。UI证据`tmp/theme-track-playback/frozen-/20260908-133837/`，音频/适配/G/导出`20260908-134010/`。主题应用0.678–0.822s；拖动38次P95 5.87ms、最大6.42ms。1×/2×起播77/94ms、GUI P95 16/18ms、1152000/576000字节PCM首尾完整，−12dB导出幅度比0.25027。
- 全窗监测152样本未见闪黑、无Hide/Show/WinIdChange，仍不足以排除单帧；UI自读图与mpv原生像素分开判断，避免混用截图后端证据。
- 包为1,433,403,327字节/421源码文件；Source SHA ba1d1e41104b4aae8443a4892f3b8f16eda8421011dc117a3ece95a4f5783f59，EXE SHA da6bab0c986a025f80b287b0afb23296728a1f8e8d1fdf93b666c71f3e096abe；8新SVG与仓库字节一致。metadata dirty来自入口既有备份。
- 正规全量入口编译成功但2项accuracy_consensus断句期望失败后3%停滞，90s停止自身树；相关模块与入口HEAD无差异。发布卫生3项存量失败：旧备份ShortcutIdentity.exe、备份及当前round46脚本私人路径。不能宣称整仓全绿。

## 关键修改模块
主题：theme_manager / timeline_theme / studio_theme / themed_icons / assets/controls。
UI：design/control_qss / design/studio_qss / home_studio_entry / studio_workspace / studio_hub / studio_cards。
交互和前景：studio_canvas_edit / studio_live_canvas / studio_advanced_flow / studio_cue_controller。
验收：studio_polish_acceptance_audit / studio_acceptance_audit / verify_theme_track_playback_headed / test_studio_polish_feedback。

## 下一阶段建议（基于当前代码）
1. P0：预览/导出共用音频图。`video_export.capture_video_graph` 仅在 gain 映射非空时捕获 audio_mix，未设置G的旧工程仍从原 media_path 取声音；多轨混音/静音与成片可能不一致。以默认0dB、mute/solo、linked trim、混合顺序做实际音频对比。
2. P0：完整播放质量测量。对20分钟FLV/长GOP/AAC录播建立冷起播、切点、1×/2×、尾声及声卡loopback基线；结合GUI长帧、解码、合成、提交、Windows窗口生命周期记录定位全窗闪黑。
3. P1：时间轴编辑事务和恢复闭环。波形多级LOD/可见区缓存、吸附/滚动/剪切反馈预算，以及多轨批量剪切→undo/redo→autosave→故障注入恢复一致性。
4. P1：统一语义组件和主题注册，懒创建大型面板；主题、字体、图标、hover/disabled/选中一次声明，五主题+DPI+隐藏重开真实像素矩阵。少量组件仍同时有局部QSS/全局retheme/自绘palette三套入口。
5. P1/P2：先修发布测试入口（按文件隔离/超时/失败汇总及旧fixture），再做GPU原型。当前多路ffmpeg BGRA→QImage→mpv raw overlay有CPU复制与上传成本，单独加hardware decode未必抵消下载成本；应测量有界队列和端到端GPU合成原型。FFV1导出中间文件磁盘成本单独记录。

额外维护债：studio_hub.py 的 `_save_hub_preferences` 定义两次，后者覆盖前者，存在双实现漂移；本轮不扩展设置行为。现有autosave已有完整DTO/代际/摘要保护，不应把“重写保存”当作第一优先级，应补故障恢复矩阵。

## Blockers
无。整个窗口闪黑暂无触发步骤，调查与修复独立进行。
