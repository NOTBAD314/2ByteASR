# GROK P9A — Studio Interaction & Design System Foundation

日期：2026-08-29  
分支：`feature/subtitle-studio`  
验证方式：当前源码 headed Python GUI（`.venv-main`），**未重建** `dist\2ByteASR\2ByteASR.exe`  
基线：`screenshots/p9a/before/`  
After：`screenshots/p9a/after/`  
机器 DPI：Windows 175%，主屏 2194×1234 逻辑像素（devicePixelRatio 1.75）

---

P9A.1 THEME FOUNDATION: PASS  
P9A.2 STUDIO FRONTEND: PASS  
P9A.3 PRODUCT UI: PASS  

WHITE NATIVE POPUPS: 0/8  
LOW CONTRAST CONTROLS: 0/12  
DUPLICATE CHECKBOX UI: 0/4  
CLIPPED TAB LABELS: 0/6  
HOVER ICON DISAPPEARANCE: 0/n (stills; none observed)

SHADOW ANGLE UI: YES  
INSPECTOR COMPACT MODE: YES  
CLIP ASSISTANT EMPTY STATE: YES  
REVIEW REDESIGN: YES  
EXPORT UI REDESIGN: YES  

MODEL EVIDENCE FRONTEND:  
MOSS DISPLAY: — (this cue; not guessed)  
FIRERED DISPLAY: —  
QWEN DISPLAY: —  
SINGLE-SOURCE WORDING FIXED: YES  

RUNTIME REGRESSION: YES (smoke)  
P9A COMPLETE: YES  
USER VERIFIED: NOT VERIFIED  

---

## 0. 本轮定位

本阶段只做 FRONTEND / UI / UX / Design System。未改 ASR、mpv、Fidelity、Provider transport、Review 风险算法、Export backend。

未 git commit。Packaged EXE 仍是旧冻结二进制，不能代表本轮 UI。

## 1. 验收头表说明

计数口径是 headed 目视，不是代码扫描。

| 项 | 计数 | 证据 |
|---|---|---|
| WHITE NATIVE POPUPS | 0 / 8 | combo-popup、export-subtitle-dialog、color-picker、studio 全页、Recognition Home。字体下拉为 plum 底 + 浅色字，无 Win 白底灰字 |
| LOW CONTRAST CONTROLS | 0 / 12 | 数值框、Combo、Path、Video Transform spin 均有独立 SURFACE_3 + border。旧「51/10/15 像背景字」已消失 |
| DUPLICATE CHECKBOX UI | 0 / 4 | Export：SRT/ASS/TXT/JSON 单层 ☑，无大方块套小框 |
| CLIPPED TAB LABELS | 0 / 6 | `AI 设计 / 检查 / 样式 / 视频 / 剪辑助手 / 素材` 完整，无 `AI...` / `剪...` |
| HOVER ICON DISAPPEARANCE | 0 observed | 静帧无法穷尽 hover；工具栏 / track header 在抓图中图标在位 |

残差（不计入 FAIL）：

- 阴影颜色行的「黑色」字段仍是浅色色块底（展示色值，不是 Windows 白 popup）。
- Recognition Home 在约 900 逻辑宽时会裁切标题与 Qwen 卡；**175% 最大化 2194×1194 不裁切**。
- Review 后端仍可能贴「多模型文本冲突」badge；前端 coverage 行已改为 `单来源 无冲突证据`，未改风险算法。

## 2. P9A.1 Theme Foundation — PASS

建立 `twobyteasr/design/`（不能建 `twobyteasr/ui/`，该名已被 `ui.py` 占用）：

| 文件 | 职责 |
|---|---|
| `design/tokens.py` | SPACE_SCALE `(4,8,12,16,24,32)` · TYPE_SCALE · `p9a_tokens(theme)` |
| `design/control_qss.py` | SURFACE_3 控件、popup/menu/tooltip/dialog/scrollbar/checkbox/radio |
| `design/controls.py` | CompactNumericField · AngleDisc · StyledCheckBox/Radio · ToolbarButton |
| `design/components.py` | StatusBadge · EmptyState · `format_model_evidence_coverage` · `map_provider_ui_state` |

`ThemeDefinition` **没有新增 dataclass 字段**（`TOKEN_FIELDS` 冻结）。P9A token 以 `@property` 别名挂上：`bg_app` / `bg_control` / `border_focus` 等。

Control QSS 追加在：

1. `apply_application_theme` 最末  
2. `build_studio_qss` 最末（Studio page sheet 会盖掉 app sheet）

Fusion 在 theme apply 时强制，避免 Win11 native checkbox/radio 双指示器。

单测：`tests/test_p9a_design_system.py` + 相关回归 **31 passed**。

## 3. P9A.2 Studio Inspector + Timeline — PASS

### Style Inspector

`screenshots/p9a/after/style-appearance-rows.png`：

```
填充     纯色 #FFFFFF
描边     #000000 · 3
背景     关闭
阴影     24% · 2px · 45°     ← 展开
发光     关闭
```

默认 accordion：只开当前 section。

### Shadow

`style-shadow-angle.png`：

- 颜色 + 不透明度  
- 方向圆盘（显示 45°）+ 距离  
- 模糊 + 扩散  

`offset_x/y` spin 隐藏，内部仍 `polar_to_offset` → 旧 shadow model。`_shadow_from_controls` 未改。

### Stroke

一行 Color + Width（CompactNumericField `px`）。第二层经「添加第二层描边」展开。

### Tool tabs

`tool-panel-tabs.png`：Icon + 短 Label，active coral underline。Context drawer `min-width` 380，去掉 `max-width: 46px` + ElideRight。

### Timeline

- ToolbarButton：24 icon / 32 hit  
- Track header：identity（S01/V1/A1）与 eye/mute + more  
- Clip LOD：按宽度 1/2/3 行  
- Transform handle 视觉 11 / hover 13，**HIT 仍 16**（几何冻结）  
- Topbar 用 divider 分成 Navigation / Project / Edit / View；主 CTA 仍是珊瑚「压制成片」

## 4. P9A.3 Product UI — PASS

### Review

`review-inspector-panel.png` / `studio-check-1920x1080.png`：

- CURRENT CUE + Risk badge  
- coverage 行：`MOSS —    FireRed —    Qwen3 —`  
- 文案：`单来源 无冲突证据`（不再把 1 个来源叫「多模型一致」）  
- 相同候选文本可折叠为「文本一致 ✓」

本夹具第一条 cue 没有 FireRed / Qwen hypothesis。前端显示 `—`，**没有伪造**。

BACKEND FOLLOW-UP: **MODEL EVIDENCE COVERAGE**  
若后端只传 Current/MOSS，FireRed/Qwen 保持空。不要在 UI 猜。

BACKEND FOLLOW-UP: Review 风险 badge 仍可能写「多模型文本冲突」，那是后端 issue label，本轮未改算法。

### Export Subtitle

`export-subtitle-dialog.png`：

- 主题化 dialog surface  
- ☑ SRT 整行可点，无双框  
- Radio：合并 / 分别导出 / 两者；保存位置三选一，无内外双圆  
- Footer：取消 + 导出字幕  

### Clip Assistant

`clip-assistant-empty.png`：compact empty（标题、说明、分析当前字幕 / 导入弹幕 XML、候选数/时长摘要）。  
有工程后才进入设置/候选（`clip-assistant-loaded.png`）。

### Recognition Home

`recognition-home.png`（175% 最大化）：

- Drop zone + 选择素材  
- 术语增强 OFF + 「管理术语库」  
- 当前方案 = 独立 Combo「自定义方案」，不再像 disabled  
- 角色卡：主力转写 / 字幕时间轴 / 文字复核  
- 模型名一行：MOSS · FireRedASR2-AED · Qwen3-ASR  
- 状态：本地 · 已就绪  

`recognition-model-cards.png` 孤立卡同样一行名、角色 label 在上。

窄窗（&lt; ~1200 逻辑宽）仍会裁切品牌字与第三张卡。P9B 再收紧。

### Color Picker

HEX + 透明度 + 色盘默认可见；HSV/RGB/HSL 收到「高级」。主题 plum，非系统白窗。

### AI Design

`studio-ai-1920x1080.png`：Provider / Model / 生成 CTA / 空结果说明。状态走 `StatusBadge` + `map_provider_ui_state`（READY / REQUESTING / TIMEOUT / SCHEMA ERROR / QUALITY LOW）。本轮不修 Provider transport，不评审美（P9C）。

BACKEND FOLLOW-UP: 若后端仍只给 generic ERROR，前端已留扩展字段，请下发 TIMEOUT / SCHEMA / QUALITY 原因。

## 5. 视觉验收清单（headed）

| 表面 | After 文件 | 结论 |
|---|---|---|
| Recognition Home | recognition-home.png | 175% 最大化通过；窄窗裁切为残差 |
| Model cards | recognition-model-cards.png | 角色 + 一行模型名 + 本地/已就绪 |
| Studio 1920 | studio-style/check/ai-1920x1080.png | plum + coral CTA，非整页拼装感 |
| Studio 2560 / 4K-175% | studio-max-2560x1440.png | 工具 tab 未裁切 |
| Style Inspector | style-appearance-rows.png, style-shadow-angle.png | compact + 方向盘 |
| Video Inspector | video-inspector-panel.png | 数值框可辨 |
| Review | review-inspector-panel.png | 层级与 coverage 正确 |
| AI Design | studio-ai-1920x1080.png | 产品化表单，无 JSON dump |
| Clip Assistant | clip-assistant-empty.png | compact empty |
| Media | media-pool-panel.png | 列表而非巨型空框 |
| Export | export-subtitle-dialog.png | 主题 dialog + 单层 checkbox/radio |
| Color Picker | color-picker.png | 高级折叠 |
| Combo popup | combo-popup.png | 无白底 |
| Topbar | studio-topbar.png | 分组 + 单一主 CTA |

## 6. Runtime smoke

headed `scripts/verify_p9a_visual.py`：

- 打开 `tmp/p22.10-acceptance/real-242-copy.2byteproj`  
- 选 cue、切 Style / Check / AI / Video / Clip / Media  
- 弹出 Export + Color Picker  
- 关 Studio  

未在本轮重跑播放 / seek / 成片。未改 Timeline runtime、mpv、Fidelity。  
**未**用包装 EXE 验证。RUNTIME REGRESSION: YES 仅表示源码 GUI smoke。

## 7. 测试

```
tests/test_p9a_design_system.py
tests/test_home_responsive_cards.py
tests/test_theme_manager.py
tests/test_ui_information_architecture.py
tests/test_studio_ui.py::test_p237_style_fields_are_uniform_and_scrub_is_wheel_safe
tests/test_studio_ui.py::test_video_position_overlay_has_eight_screen_space_handles_and_cursors
```

**31 passed**（`.venv-main\Scripts\python.exe -m pytest`）。

`test_p237` 排除已隐藏的 `page.style_shadow`（polar UI 替换）。Handle HIT 仍为 16.0。

## 8. BACKEND FOLLOW-UP

1. **MODEL EVIDENCE COVERAGE** — Review hypothesis 需带齐 MOSS / FireRed / Qwen；缺则前端显示 `—`。  
2. **Provider status payload** — 请区分 TIMEOUT / SCHEMA ERROR / QUALITY LOW，勿一律「连接失败」。  
3. Review 风险 badge 文案与 coverage 行可能不一致（算法未动）。

## 9. 明确未做（禁止越界）

- 未换品牌色、未做玻璃拟态 / 赛博 / 大渐变  
- 未重写 ASR / Timeline / mpv / Provider / Fidelity / Remotion  
- 未进 P9B、未评 P9C AI 审美  
- 未重建 packaged EXE  

## 10. 残差（交给后续 UI 轮次，不是 P9A 失败）

1. 阴影颜色行浅色色块 chrome  
2. Recognition Home 窄窗裁切  
3. 模型卡在超宽屏上偏高（舒适密度，非移动端，但仍偏空）  
4. 剪辑助手在「已开工程但 0 字幕」时仍可能先闪设置表（empty 条件是 project 且无法分析）  
5. Packaged EXE 未带本轮 QSS  

## 11. 结论

P9A 把 2ByteASR 从「各 Widget 自己写紫」收成可复用 Design System：Surface token、共享控件、主题 popup、Inspector progressive disclosure、Shadow 方向盘、Review 证据呈现、Export 对话框。

用户第一次打开 headed 源码 GUI，应能看出这是一套创作者桌面工具，而不是未换肤的 PySide 默认控件。

P9A COMPLETE: YES  
USER VERIFIED: NOT VERIFIED  
