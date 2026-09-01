# GROK-4.6 P5.1 阶段报告 — Hero / Fill 拾色器 / Stroke / AI / 字幕编辑器

日期：2026-08-23 · 分支：`feature/subtitle-studio` · 前置：`GROK46_P5_STAGE_REPORT.md`

**状态来源**：当前 dirty working tree + 本轮真实窗口截图。未 git commit / stash / reset。

截图目录：`tmp/p51-accept/`

---

## 一、总览

| # | 诉求 | 结果 | 验证 |
|---|------|------|------|
| A | Hero 左栏字重 / 留白 | ✅ 实拍 | `hero-wide.png` / `hero-compact.png`：标题+元数据+按钮成一组顶对齐，不再把主按钮钉在 16:9 卡片底部 |
| B | Fill 按专业拾色器排版 | ✅ 实拍 | `fill-solid.png` / `fill-linear.png` / `fill-radial.png` |
| C | 描边行压缩 | ✅ 实拍（P5.1 已落地） | `stroke-row.png` |
| D | AI 走真实 polish 端点 | ✅ 单测 + 既有实拍 | `test_p51_ai_design_uses_user_endpoint` |
| E | 字幕编辑器贴近画面文字 | ✅ 实拍（P5.1 已落地） | `subtitle-edit-card.png`：叠在视频底部居中 |

本轮用户追加：「调色板你按照这个排版和设计做吧，其它的也都继续」。B 按参考图整页重做，不再沿用左右两栏。

---

## 二、Fill Editor：对照参考图做了什么

参考结构是 GIMP / Photoshop 那一类专业拾色器，不是再加一列 HEX。

现在的栈从上到下：

1. **模式** `纯色 / 线性渐变 / 径向渐变` 下拉
2. **渐变色标条**（仅渐变）：Photoshop 式三角形色标，点条添加、拖动、Delete 删除
3. **透明度 / 位置 / 删除** 滑杆行；线性另有 **角度** + `0° 45° 90° -45°`
4. **大 SV 平面 + 竖向色相条**
5. **当前 / 之前** 色板（点右侧恢复）
6. **HSB + RGB / HSL + YUV** 互斥 radio + 数字
7. **HEX `#RRGGBB` + 屏幕取色**
8. 常用色 + OK / Cancel

选中渐变色标 ≡ 拾色器当前色；改 SV / HEX / 通道都会写回该 stop（含 Alpha）。纯色 Alpha 走顶部透明度滑杆，255=不透明。

描边 / 阴影 / 发光走同一套 `SimpleColorDialog`（`simple-color.png`），不再弹出系统「基本颜色」。

---

## 三、其余 P5.1

**Hero**  
`resume_info` 不再把 stretch 夹在状态和按钮之间。宽窗口 16:9 预览仍然很高，左栏下方会有余白，但主操作贴在文案下面，不再像「中间空了一块」。

**描边 / AI / 编辑器**  
结构未回退。Fill 行仍然一点进入编辑器。AI 设计继续走用户 polish 端点（单测锁定 `api_key` / `model` / `stage=studio_visual_design`）。

---

## 四、测试

```
tests/test_p4_stage_fixes.py
tests/test_p25_3e.py::test_gradient_stop_uses_main_color_picker
tests/test_p25_3e.py::test_style_color_dialog_is_themed_simple_picker
tests/test_p25_3d.py::test_fill_editor_gradient
```

`.venv-main` 下 **16 passed**（含新用例 `test_p51_fill_editor_professional_picker_layout`：竖向色相、12 个通道 radio、纯色隐藏渐变条、YUV 往返）。

未改 ASR / MOSS / FireRed / Qwen、工程 schema、时间轴坐标、mpv 核心、undo 架构。
