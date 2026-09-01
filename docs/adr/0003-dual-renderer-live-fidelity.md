# ADR-0003 双渲染器视觉管线（LIVE + Fidelity）

- 状态：Accepted（P9B 收敛 2026-08-31，P24/P24B/P25.3 系列补强）
- 影响范围：Studio 特效预览、AI 样式应用、压制导出

## 背景

高级字幕特效（渐变、描边环、动效）的最终真值来自 Remotion 渲染器（`renderer/`，经
`renderer_service` 常驻 JSON-lines 客户端调用），但 Remotion 一帧需要数百 ms 到秒级；
直接等待会产生秒级空窗（历史上"Apply 后字幕只出现 1~2 帧就消失"的一组根因之一）。
同时 Qt 栅格近似的坐标集合与 mpv overlay 实际渲染集合不相等（Qt 集合 ≠ mpv 渲染集合），
几何锚定错误曾把全画布位图重锚出屏。

## 决策

1. **近似 > 缺失**：production cue 的 LIVE 近似（`advanced_live_renderer`，Qt raster）
   无条件同步立即发布；renderer capability gap 只降级提示文案，绝不留空窗。
2. Fidelity（Remotion）帧在后台准备，完成后可接管前景（尤其暂停/静止）；
   恢复播放的第一个动 tick 必须重建 LIVE 层管线，不允许冻结僵死。
3. overlay 前景所有权（owner）切换必须单帧完成；mid-cue 透明帧不移除 mpv overlay。
4. 视觉原语与动效方向词汇（`motion_library`）在两个渲染器**同步实现**，新原语必须双端落地 +
   语义采样测试；几何改动用像素差分 probe（`scripts/overlay_diff_probe.py`）在真实 mpv 窗口验证。
5. 层栅格缓存（`live_layer_cache`）按内容 bbox 裁剪存储，命中时重铺全画布——重锚定只允许在
   全画布坐标系进行。

## 后果

- 改样式/动效的验收链固定为：语义测试（`test_p9b_motion_semantics`、`test_p24_visual_primitives`、
  `test_p24b_overlay_geometry`）→ headed 像素验证（`scripts/verify_p25_3*_windows.py` 模式）。
- AI 样式应用产出参数化 `VisualStyleRecipe` / `MotionRecipe` 作为单一事实源，双渲染器消费同一 recipe。

## 证据

- 归档报告：GLM_P9B_AI_VISUAL_MOTION_PIPELINE_REPORT（空窗三根因）、P24/P24B（原语与几何）、
  P25.3 系列（稳定性验收）
- 上述测试文件与 `twobyteasr/live_layer_cache.py` docstring
