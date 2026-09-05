# 2026-09-05 四十四轮：429 限流根治 + 轨道层级 + 自动剪口播气口 + 素材效果子系统设计

## Goal

用户五项：

1. **T1（P0）** OpenRouter 识别大面积 429（590 块连续失败）：现有重试仅 3 次亚秒退避，
   失败块直接丢弃=字幕空洞。
2. **T2** V1/V2 轨道层级自由切换（导入视频要在原视频上面显示）。
3. **T3** 剪辑面板加"自动剪口播气口"：静音≥5s（可调）自动剪切（可撤销）。
4. **T4** 工具面板视频参数 Premiere 式拖拽调参+画布直接拖拽。
5. **T5** Ultra Key 绿幕抠像+混合模式。

## 处置

- T1：进程级自适应节流（429→指数抬高最小间隔+冷却，成功 streak 回落）+ 单请求 6 次指数
  退避（尊重 Retry-After）+ **失败块补扫轮**（主扫后串行重试至多 4 轮，不再丢弃）。
- T2：调查发现**轨道上移/下移已存在**（"…"菜单 reorder_video_track，z_index 重写，
  active_video_clips 按 z 序产出，Qt 合成 mpv 基底之上按序绘制）——本轮：headed 双视频
  实测合成与重排是否生效，修发现的问题+提升可发现性。
- T3：新增 studio_autocut：能量 VAD（免模型，复用轻量 VAD 思路）→ 静音区间→
  source→timeline 映射→ delete_timeline_range+ripple_cues 累积应用（EditSequenceCommand
  可撤销，字幕同步波纹）。UI 落剪辑面板设置区（阈值/缓冲/检测/预览/应用，解码+VAD 走线程）。
- T4/T5：**设计+ADR 落盘，下轮实施**（素材效果子系统：per-clip transform/chroma key/
  blend 的数据模型、预览管线、ffmpeg 导出链）。

## Non-goals

- API 并行化提速（节流后顺序自然变慢——429 修复优先正确性；并行+令牌桶优化另开）。
- T4/T5 实施。

## Acceptance criteria

1. 429：模拟限流下失败块经补扫轮全部恢复（不丢块）；节流间隔自适应升降；Retry-After 被尊重。
2. T2：headed 双视频——V2 素材在预览中显示于原视频上方；轨道上移/下移后绘制顺序跟随。
3. T3：合成音频（语音+长静音）检出静音区间；命令应用后时间轴缩短、静音段移除、
   cue 波纹位移；Ctrl+Z 恢复。
4. ADR-000x 素材效果子系统。

## Current state

**全部完成**（T4/T5 落 ADR-0005 设计待下轮实施）。测试 6 新增全绿；
headed 6/6（双视频层级/重排/代理换路径/剪气口卡片）。

## Tasks

- [x] T1 429 修复 + 单测（节流器/Retry-After 解析/补扫轮恢复）
- [x] T2 headed 双视频实测 + FLV 代理换路径（根因=QMediaPlayer 不吃 FLV）
- [x] T3 自动剪气口（studio_autocut 模块+剪辑面板卡片+单测）
- [x] T4/T5 ADR-0005 素材效果子系统
- [x] 测试+headed+文档+提交+EXE

## Findings

- **叠加轨解码器是 QMediaPlayer（WMF）——FLV 容器不被支持**：用户导入 B 站录播 FLV
  到 V2 后画面永远不出来（mp4 正常）。修=非主轨层优先走 mp4 代理
  （GLOBAL_MEDIA_SERVICE 的 ffmpeg h264/aac 管线，四十四轮前已建好但无人消费），
  代理未就绪先发启生成、下一次合成同步自动换上（5s manifest 记忆防每 tick 读盘）。
- 轨道层级机制完整：`reorder_video_track`（"…"菜单）重写 z_index，
  `active_video_clips` 按 z 序产出，Qt 合成在 mpv 基底之上按序绘制；
  mpv 永远承载主轨（最底层）。headed 6/6 实测重排即时翻转绘制顺序。
- 暂停态手动改媒体图后合成不自动同步（测试需手动 `_sync_video_compositor`）；
  真实导入/加轨路径都调 `_sync_multitrack_preview_at`，无用户可见问题。
- 剪气口复用 `delete_timeline_range`+`ripple_cues`+`EditSequenceCommand`
  （与 Q/W 波纹修剪同构）；静音在**源时间域**检出再映射时间轴（已剪区域不重复处理）。

## Decisions

- 429 失败块补扫后仍失败：**不再丢弃也不整轮作废**——完成运行但显著警告（缺 N 块约 X 秒）；
  正确的节流+退避下预期几乎不再发生。
- 气口检测用**能量 VAD**（免模型免 torch，frozen 可用）；FireRedVAD 需模型+进程内 torch，
  不进 Studio GUI 进程。
- 静音区间在**源时间域**计算，经 sequence 映射到时间轴再删（已剪过的区间不误删）。

## Blockers

（无）

## Progress

- 全部完成。6 单测+headed 6/6；EXE 重建入位 dist（aafe3bf，120s 冒烟+swap+18s 复验）。
