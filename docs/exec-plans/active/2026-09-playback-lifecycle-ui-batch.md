# 2026-09 播放稳定性/性能 + UI 一致性批（用户十项反馈）

## Goal

用户六图十项反馈一次修完（P0 稳定性 → P1 性能 → P2/P3 UI），优先级：
稳定性 > 播放正确性 > 播放流畅度 > UI 体验 > 节省资源。

1. **P0-1 视频 clip 结束后最后一帧残留**：播放头越过 clip end 后该轨画面必须立即消失。
2. **P0-2 返回主页卡死/直接退出**：根治生命周期竞态 + 可观测性。
3. **P1 多视频轨 1.5x/2x 播放卡顿**：播放管线性能。
4. **P2-4** 播放时间显示重设计；**P2-5** 剪辑 tab 色调统一；**P2-6** 主页暗色主题独立设计；**P2-7** 主页 typography 层级。
5. **P3-8/9** 工程库 toolbar 对齐 + 图标可见性；**P3-10** 紧凑列表整行可点重设计。

## Non-goals

- 不动识别管线、工程格式、settings schema、多轨 z 序语义、字幕编辑。
- 不推翻 Light Theme（用户明确：暖白是基准）。
- 不删 lavender/slate 主题（保留为可选项）。
- 不做 GPU 硬解接入（本轮只做管线内优化；记录方向）。

## 根因（代码级实证）

### P0-1 残留
`_activate_multitrack_preview`（studio_video_flow.py）两个 "keep mpv" 早退路径
（degenerate keep / tail keep）直接 `return None`，**跳过 `_sync_video_compositor`**。
`media_graph_duration_ms` = 全轨最大 timeline_out，V3 的 clip 排最尾时播放头一越过其
end 即进 tail keep：compositor 的 `_layers` 永不刷新，mpv 里最后一次发布的
VIDEO_OVERLAY 位图永久残留。跳转几次能清 = 跳回 V3 范围外位置时正常路径 resync。
mid-timeline（V1 继续）不受影响（每 16ms tick resync，layers 重建即 suspend→hide→remove）。

### P0-2 返回主页楔死
`secondary_video.py:490`（8636ab8 引入）极性反转 bug：
`_conversion_enabled = env("TWOBYTEASR_INLINE_FRAME_CONVERT") != "1"` 使**跨线程
frame.toImage() 默认开启**，与同段注释及五十一轮消融结论（跨线程转换使 WMF 样本
越会话存活→会话析构与 GIL 编组互等）相反。且 `release()` 顺序反了：
worker.shutdown()（GUI 线程卸载 WMF 会话）先于 converter 线程 quit/wait——
转换在途持有样本时卸会话 = 楔死竞态被重新引入（返回主页/换工程路径；app 退出有
parking 兜底，project close 没有）。

### P1 性能瓶颈链（多轨 2x）
- 每叠加层每帧 `_secondary_frame_arrived` → 全量 `_render_composition`（新分配
  ~8MB QImage + 全层重绘）+ publish；2x 时 WMF 以 2x 速率供帧（120fps/层），
  N 层 = N×120 次/秒渲染请求。
- `frame.toImage()` 每帧全量转换（GUI 线程 inline 或转换线程），无显示速率上限。
- publish 对"空帧"也反复 remove（无空态签名去重）。

### P2-5 剪辑 tab 孤儿样式
`_studio_theme_override` 中 `QWidget#highlightAssistant QGroupBox` 用
`theme.surface_elevated`（warm=纯白 #ffffff）+radius 6；视频 tab 用 `t.surface`
+radius 12、其它 tab 是 hairline 扁平节 → 剪辑 tab 视觉上另一套。

### P2-6 暗色主页
暗色 = `retheme_qss(APP_QSS, theme)` + `_global_qss(theme)`。plum 的 token 本身
紫底+珊瑚 accent（#f47c68），三角色卡在暗色变成紫底+珊瑚边框（accent_soft/primary_role），
"强行反色感"来自把暖白体系的字面量映射到紫灰 token。

### P2-4 时间显示
可见的时间显示是 `timelineTimecodeInput`（QLineEdit），全仓库**无任何 QSS 规则**，
落到 Windows 原生样式（用户：太小/廉价/不融合）。`timelineTimecode` 样式存在但该
label 已被隐藏（studio_workspace.py:888）。

### P3-8/9 toolbar
project_sort（默认高）/project_search（min-height 36）/view_switcher（32+4）三者
高度与基线不齐；图标色 `HUB_TEXT_MUTED` 在部分状态对比不足。

## Acceptance criteria

- [ ] 播放头越过最尾 clip end（含 V3-only 场景）后其画面 ≤1 帧刷新内消失；1x/1.5x/2x、
      拖动、点击跳转、暂停 seek、相邻/重叠 clip 行为一致。
- [ ] Studio↔主页往返 ≥5 次无卡死/崩溃/残留线程；关闭链有耗时 trace。
- [ ] V1+V2、V1+V2+V3 在 1x/1.5x/2x 下预览连续（合成渲染合帧 + 转换限速后 GUI p95 改善）。
- [ ] 四主题下：剪辑 tab 与相邻 tab 同一视觉系统；主页暗色为独立设计的暖夜炭调色板。
- [ ] 时间显示清晰有层级、不抢播放按钮主视觉；tabular 数字。
- [ ] 工程库 toolbar 三控件同高同基线；两视图图标在四主题可见。
- [ ] 紧凑列表整行可点进工程；hover/信息层级/次级操作到位；搜索/排序不回归。
- [ ] 相关回归测试绿；UI 改动过 headed + 本地整页截图/真实动画审查。

## Tasks / Progress

- [x] 根因定位（P0-1/P0-2/P2-4/P2-5/P2-6 见上；P0-1 headed 追加发现第三条路径：
      audio-only 兜底分支不 suspend 场景）
- [x] T1 P0-1 修复（tail/degenerate 补 resync + audio-only 分支 suspend）+ 单测 + headed
- [x] T2 P0-2 修复（drain 顺序 + 极性注释对齐 + 关闭链 PROJECT_CLOSE_STEP trace）
- [x] T3 P1 性能（转换限速 ≤62fps/层 + 渲染合帧 12ms + headed 实测 1x 30.5fps/2x 合帧）
- [x] T4 P2-4 时间码重设计（MONO_FONT_STACK chip + 总时长 muted，agy 达标）
- [x] T5 P2-5 剪辑 tab token 统一（QFrame#contextPanel 前缀压特异度，agy 达标）
- [x] T6 P2-6 暗色重设（plum→暖夜炭/奶油绿，key 保留；timeline 调色板同步；
      HighlightedText text_on_accent 化）
- [x] T7 P2-7 typography（TYPE_SCALE+APP_QSS+内联 全档 +1，层级 14/13/12）
- [x] T8 P3-8/9 toolbar 40px 统一 + install_themed_icon 注册（烘焙色根因）
- [x] T9 P3-10 紧凑列表整行可点（QToolButton Expanding 修塌陷）
- [x] T10 验证矩阵（headed 播放矩阵全绿 + 生命周期 5 轮 + agy 五轮评审 + 回归无新增失败）
- [x] 文档收尾（PROJECT_STATE/KNOWN_ISSUES）

## 验证证据（层级：offscreen 单测 / headed 真窗口 / agy 视觉）

- `tests/test_round52_playback_lifecycle.py` 3 项（tail resync 语义/释放顺序契约/转换限速）
- headed `tmp/round52-feedback/verify_playback.log`：1x/2x/暂停 seek 越过 9s
  → layers=0 + active=[]；seek 回场重发布；1x 双叠加 30.5fps；2x 46 发布/56 到达
- headed `tmp/round52-feedback/verify_lifecycle.log`：播放态（players=2 活跃）往返 ×5，
  hub close 0.6-0.8s / close_page 0.4s / exit=0
- agy 五轮（`tmp/round52-feedback/shots/`+`crops/`）：传输条/剪辑tab/暗色/列表/图标
  全项通过；行塌陷与图标不可见两轮抓出并修复
- 回归：播放链 6 文件 52 项 + 主题/hub/home/UI 12 文件——失败均为 HEAD 存量
  （stash 对照：p68 6/p74 1/p1 7→5/p25 3→0/p0 2→0/ui_design 1/ui_polish 1/perf 1）

## Findings（本轮新知）

1. **残留三副面孔同族**：tail/degenerate 早退跳过 resync + audio-only 兜底分支不
   suspend。后者触发条件：关联音轨 clip 时间范围可比视频 clip 长（数据面见 KI-21），
   播放头越过后 target 落 audio-only，掩盖 tail 分支。
2. **secondary_video 转换极性 bug（8636ab8）**：注释宣称默认 inline、代码 `!= "1"`
   默认跨线程——五十一轮 close 楔死结论被静默反转。本轮以确定性 drain（removePostedEvents
   → join → 再卸 WMF 会话）保住跨线程性能同时根治竞态。
3. **视图切换图标"看不见"根因**：`_icon()` 在创建时烘焙主题色，未走
   install_themed_icon 注册——切主题不重着色，暗色 hub 下残留深色图标。
4. **offscreen 思源字体度量膨胀**：QSS font-family 指定思源黑体时工具栏最小宽
   ~3400px（同为 14px），截图/布局断言在 offscreen 不可信（记 KNOWN_ISSUES）。
5. QSS 同特异度时后拼接者胜：`_studio_theme_override` 在 `surface_qss` 之前拼接，
   `QFrame#contextPanel QGroupBox`（surface_qss）压过同特异度的 highlightAssistant
   规则——跨模块样式覆盖必须显式提高特异度（QFrame#contextPanel 前缀）。
6. 截图 harness 陷阱：未 show() 的 page 布局退化（timelineHost 640 默认宽）；
   `_refresh_studio_empty_state`/`_rebuild_project_library`（后台扫描回调）都会把
   hub 遮罩弹回；被杀实例的 autosave 会把工程存丢轨。

## Decisions

- plum key 保留（settings 兼容），调色板值重设为暖夜炭+奶油+低饱和绿，label 更名；
      lavender/slate 不动。
- 跨线程转换默认保持 ON（HEAD 既成事实 + 性能），以**确定性 drain**根治楔死；
      `TWOBYTEASR_INLINE_FRAME_CONVERT=1` 逃生门保留。
- P1 采用"转换限速 + 渲染合帧"而非解码架构重写：WMF 解码本身不可丢帧，限速点放在
  toImage 转换（≤62fps/层），2x/4x/8x 下成本封顶。
- 时间码总时长用去毫秒短形态（`/ 3:13:52`），压传输条占宽。

## Blockers

（无）
