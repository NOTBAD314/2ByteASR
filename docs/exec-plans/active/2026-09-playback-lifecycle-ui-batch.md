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
- [ ] 相关回归测试绿；UI 改动过 headed + agy 视觉评审。

## Tasks / Progress

- [x] 根因定位（P0-1/P0-2/P2-4/P2-5/P2-6 见上）
- [ ] T1 P0-1 修复 + 场景测试
- [ ] T2 P0-2 修复（drain 顺序 + 极性 + trace）
- [ ] T3 P1 性能（转换限速/渲染合帧/光栅复用/空发布去重）
- [ ] T4 P2-4 时间显示重设计
- [ ] T5 P2-5 剪辑 tab token 统一
- [ ] T6 P2-6 暗色调色板重设（plum→暖夜炭，key 不变）
- [ ] T7 P2-7 typography 层级
- [ ] T8 P3-8/9 toolbar + 图标
- [ ] T9 P3-10 紧凑列表重设计
- [ ] T10 验证矩阵（播放场景/生命周期/四主题/回归）+ agy 评审
- [ ] 文档收尾（PROJECT_STATE/架构文档）

## Decisions

- plum key 保留（settings 兼容），调色板值重设为暖夜炭+奶油+低饱和绿，label 更名；
      lavender/slate 不动。
- 跨线程转换默认保持 ON（HEAD 既成事实 + 性能），以**确定性 drain**（先停路由→
  converter quit/wait→再卸 WMF 会话）根治楔死；`TWOBYTEASR_INLINE_FRAME_CONVERT=1`
  逃生门保留，另加 `TWOBYTEASR_CROSS_THREAD_FRAME_CONVERT=1` 显式开关。
- P1 采用"转换限速 + 渲染合帧"而非解码架构重写：WMF 解码本身不可丢帧，限速点放在
  toImage 转换（显示上限 ~62fps/层），2x/4x/8x 下成本封顶。

## Blockers

（无）
