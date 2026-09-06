# V2 原生呈现链修复（2026-09-06）

## Goal
修复合成器有 V2 帧而真实 mpv 窗口只显示 V1 的问题。用户在本轮诊断后明确要求继续。

## Non-goals
不更改工程/识别/设置 schema，不替换主播放时钟，不新增独立透明顶层窗口。

## Acceptance criteria
- 既有真实媒体工程副本中 V1/V2 同时显示，播放采样画面更新；真屏与 native mpv screenshot 为证。
- 视频位图层低于普通/高级字幕和交互层；普通字幕复用已有 multitrack promotion。
- seek 出 V2 区间、隐藏轨道、关闭工程后清除位图层，不残留旧帧。
- 相关语义/桥接/字幕回归通过；运行时验证透明度与帧更新，标清开发版/EXE范围。

## Current state
已完成开发版验收，提交740dbc5。最终证据 `tmp/ui-polish-recovery/v2/20260906-215712/`。
UI两里程碑2d47242/9734f2e。EXE与Fidelity导出不在本次实施范围。

## Tasks
- [x] 复现、确认帧已解码、对照单帧 native bridge。
- [x] 接通常驻视频位图发布与离场清理，明确槽位顺序。
- [x] 验证普通字幕 promotion 与高级字幕在视频之上。
- [x] 回归、真屏/原生截图、性能采样，更新状态与问题矩阵，提交。

## Findings
- `VideoCompositionScene` 只绘制 Qt 子控件；mpv `--wid` D3D 输出覆盖该 backing store。
- raw overlay 在 mpv 内置ASS之上（随包manual.pdf），但项目已实现 `compositor_promotion`，
  可将普通字幕经现有 LIVE 前景层呈现；必须复验其切换条件与清场。

## Decisions
- 复用已有 mpv bitmap bridge；视频/字幕/交互分槽，避免新增 HWND。
- 视频发布最多30fps；Qt合成器仍拥有变换命中与图像合成，mpv只负责最终呈现。

## Verification strategy
单文件offscreen回归；tmp隔离的现有真实媒体工程+字幕fixture；同时抓Qt合成器与实际显示面，
不再以painted=1代替真屏证据。原生视觉检查，按用户要求不使用agy。

## Blockers
无。

## Progress
- 已确认原生呈现缺口和普通字幕提升通路，开始接线。
- 桥接/alpha/单V2共3项、mpv20项、web快通道9项、round50变换5项、p74b相关2项、p68相关3项通过。
  p74b 旧测试未等待异步光栅化，改为有界等待；p68旧层级诊断字面量同步新名称，行为断言保留。
- `20260906-214520/` 原生图确认字幕在V2之上、45%透明度、高级LIVE和交互框；隐藏/离场0号槽清理，关闭后无槽。
  探针改进：字幕坐标用ASS像素，初版0..1是错误fixture；最终用 `_seek` 而非只更新UI的 `_apply_project_playhead`，
  防止播放从旧实际位置开始。最后一轮补验视频变换框和字幕文本更新。
- 最终 headed：`tmp/ui-polish-recovery/v2/20260906-215712/`，三个播放样本都有V1/V2及普通前景，
  真实seek切换到独立高级cue后新文本正确；45%透明度、视频绿色变换框在字幕之上均经原生读图。
  hidden/outside无视频槽，关闭后槽位空；native发布p95最高3.621ms。测试总计42项通过（5项与UI里程碑重复）。
  高级cue预先建入fixture，避免运行中直接改数据绕开编辑命令导致旧缓存混淆。Fidelity导出和EXE不在本次验收范围。
- 验收逐条通过：V1/V2同显并更新、字幕/交互层顺序、隐藏/seek/close清理、42项相关回归。
  已同步PROJECT_STATE、KI-19、BM-03及架构/ADR；保留发行版待重建范围，不宣称用户真人验收。
