# GROK-4.6 P5 阶段报告 — Library 响应式 + Fill/Gradient + AI Design + Advanced Style 生命周期 + Export

日期：2026-08-23 · 分支：`feature/subtitle-studio` · 前置：`GLM53_P4_STAGE_REPORT.md`

**状态来源**：当前 dirty working tree + `git diff` + 用户最新截图 + 本轮真实启动/导出。  
**未继承**任何声称 P0–P11 已完成、但无 commit / 无 diff / 无实拍的报告。

本轮 Definition of Done 以真实窗口截图和真实出片为准，不以 tests-green 代替。

截图目录：`tmp/p5-accept/`

---

## 一、总览

| # | 诉求 | 结果 | 验证 |
|---|------|------|------|
| P0 | Library Hero / Cards / Header 响应式 | ✅ 实拍 | `library-compact.png` / `library-wide.png` |
| P1 | Fill Editor 第二轮 UX | ✅ 实拍 | `fill-editor.png` |
| P2 | Gradient 选中 = Picker 当前色；Alpha 方向 | ✅ 实拍 + 单测 | fill 截图 + `test_p5_alpha_slider_left_is_opaque` |
| P3 | 外观填充一次点击进编辑器 | ✅ 代码 + 结构 | 点击 `StylePropertyRow("填充")` 直接 `_open_fill_editor` |
| P4 | Motion Library 卡顿 / 几乎不动 | ✅ 代码 + 截图 | hover 才播；卡片默认静态 `motion-library.png` |
| P5 | Advanced Style → AI Design 引导 + 工作流反转 | ✅ 实拍 | `style-panel.png` / `ai-design.png` |
| P6 | 可移除 Advanced Style | ✅ 实拍 + undo 命令 | 「移除高级样式」按钮 |
| P7 | 高级渲染路由找不到 Advanced Style | ✅ **真实 Remotion 出片** | `tmp/p5-advanced-mixed.mp4` |
| P8 | 压制慢 / 硬件编码 | ✅ NVENC 探测修复 + 2s bench | encoder=`h264_nvenc` |
| P9 | 进度条一格一格跳 | ✅ 代码 | 80ms 插值；未做长片进度录屏 |
| P10 | 压制完成页太空 | ✅ 实拍 | `export-success.png` Result Card |
| P11 | 当前字幕编辑器位置 | ✅ 实拍 | `studio-editor.png`：Video → Editor → Timeline |

---

## 二、每个问题的真实 root cause

### P0.1 Hero 预览裁切 / 全屏不够大

**Root cause**

1. `resume_hero` 锁死 `minHeight=238 / maxHeight=268`，全屏无法长高。
2. `resume_preview.setMaximumWidth(560)`，宽窗口浪费空间。
3. `CoverPreviewLabel` + `_cover_pixmap(..., KeepAspectRatioByExpanding)` 在 **非 16:9 容器**里二次裁切。
4. 预览下方还有独立 play 行，容器比例更怪，出现「Hero 框套 Preview 框套图」的空 Frame。
5. `project_library_header/resume_hero.setMaximumWidth(1600)` + 网格 `row_host.setMinimumWidth(...)` 在非最大化窗口把内容撑出 viewport；横向滚动条被关掉 → 右侧直接裁掉。

**修法**

- Hero 预览按封面宽高比（默认 16:9）自己定几何，高度约普通卡片封面的 **125%**，宽窗口再长到约 420px。
- Preview 用 `contain`，不再 ByExpanding 硬裁。
- Play 叠在画面右下，不再占一行。
- Header/Hero `maximumWidth` 跟 **可见 content width** 走，网格 min-width 不超过 viewport。
- 网格 metrics 预留 18px 滚动条槽，避免竖条出现后把横向挤爆。

### P0.2 打开工程按钮不够像主操作

**Root cause**：`QPushButton#projectCardOpen` QSS 是描边透明底，和次按钮同一权重。

**修法**：实底 accent / `HUB_CORAL`，白字，hover/pressed 明确。

### P0.3 Header 新建工程被裁、mascot 被裁

**Root cause**

- 按钮跟在被撑宽的 header 最右侧，viewport 更窄时被 `ScrollBarAlwaysOff` 裁掉。
- Library mascot `setFixedSize(44, 44)`，而 `HeaderMascot` 默认 72×58 + face crop，等于二次裁头像。

**修法**：`left content / stretch / actions`；按钮 min 42×132；Library 用 `HeaderMascot(full_artwork=True)` 56×56 完整 icon。

### P1 Fill 空白 / 色块 / 字段 / Mode / 层次

**Root cause**：常用色占右栏核心区，右栏 `addStretch(1)` 制造大片空白；色块 30×24 长条；Mode 无 checked 样式；Picker 与对话框同平面。

**修法**：左 Picker（带 `fillPickerSurface` 边框）/ 右 Mode+Preview+HEX+Gradient / 底 36×36 圆角色块；Mode `fillModeButton:checked` 实底绿。

### P2 Gradient 两套选中 + Alpha 反了

**Root cause**

1. 选 stop 只改了 picker，没把 `GradientEditor._selected` / `opacity_spin` 一起切过去。
2. `picker.set_color()` 不 `emit`，点常用色不会改当前 stop。
3. `AlphaSlider` **画**的是左不透明→右透明，**鼠标/手柄**却按左=0 右=255。用户截图 A=218 手柄却在透明端。

数值本身：A 255=不透明、UI 85% = 218/255，HEX `#DAD2FF20` 是 Qt `#AARRGGBB`。反的是 **slider 映射**，不是百分比文案。

**修法**：stop selection ≡ picker `currentColor`；opacity_spin → picker；`set_color` emit；slider 左=255 / 右=0，手柄跟 paint 一致。

### P3 填充要点两次

**Root cause**：`StylePropertyRow` 先展开中间层，再点子色块才进 `FillEditorDialog`。

**修法**：填充行 `on_activate=_open_fill_editor`，一次点击直达。描边/阴影等保留 inline 数值，仍可展开。

### P4 Motion 几乎不动 + Library 卡

**Root cause**

- 上一轮把 **hold** 加到 2–4s，但入场仍是 ~180ms，看起来「闪一下然后僵住」。
- `MotionCard.__init__` 对 **每一张可见卡** `play_motion(loop=True)` + 16ms timer → CPU/paint 爆炸。

**修法**：默认静态；hover/selected 才 loop；仅预览副本把短 motion 拉到约 1.1–1.6s 入场，不改工程里的真实 duration。

### P5 AI Design 关系不清、输入藏起来

**Root cause**：Advanced Style 没有入口；AI 页先放只读「设计草稿」，真正输入「设计要求」默认折叠。

**修法**：Advanced Style 增加「AI 设计字幕样式」切到 AI tab；AI 页 STEP1 大输入 + 生成；草稿生成后才出现。

### P6 无法移除 Advanced Style

**Root cause**：只有套用，没有 detach recipe / 清 motion / 回 Native 的命令。

**修法**：`_clear_advanced_style` 走 `SetCuePresentationCommand`（可 Undo）：删 recipe、effect=`none`、尽量回到预设 id、刷新 preview/ASS/overlay。

### P7 「高级渲染路由没有找到 Advanced Style 字幕」

**Root cause**：`compile_composition_data` / `project_requires_advanced` 只用 `style_recipes[cue.style_id]` 精确键。Fill/scope/cue 派生 id（`cyber-fill-…`）把 cue 指到新 id，recipe 仍挂在 `cyber` → 路由认为「有 Advanced」或预览还在，出片却 0 条 Advanced cue。

GLM53_P4 已写明：双层描边 Remotion **只验证到 recipe 层**。单测 green 不能证明出片。

**修法**：`recipe_payload_for_style()` 回退 `-fill-/-scope-/-cue-/-canvas-` 基 id。  
**实拍出片**：Native + Advanced + Motion 三条 cue，Remotion overlay + NVENC composite，成功写出 `tmp/p5-advanced-mixed.mp4`。

### P8 压制明显偏慢

**Root cause（本机）**

1. 硬件编码器探测用 `64x64` lavfi。NVENC 报 *Frame Dimension less than the minimum* → 缓存里全是 probe failed → 永远 `libx264`。
2. Advanced 合成写死 `-c:v libx264`，无视 `select_encoder`。
3. Remotion 仍走 ProRes 4444 overlay 再 ffmpeg composite（启动成本大）。PNG 逐帧盘 IO 不是本轮主路径，但 Remotion 进程启动仍在。

**修法**：probe 改为 `256x256` + `yuv420p`，capability cache schema=2；Advanced composite 用 `select_encoder`。本机现选择 `h264_nvenc`（AMF 也可，QSV 仍失败）。

### P9 进度一格一格跳

**Root cause**：worker 把整数 percent 直接 `setValue`；Remotion 段映射到 1–65 的整数阶梯。

**修法**：80ms timer 插值显示；文案仍用 renderer 的 time/frame/speed。未做长片录屏。

### P10 完成页悬浮在空背景

**Root cause**：`stretch / 内容 / stretch`，无卡片容器。

**修法**：居中 `exportResultCard`（elevated + radius 16）；主 CTA 打开视频，次打开文件夹，第三行返回 / 重导出。

### P11 当前字幕编辑器找不到

**Root cause**：`subtitle_edit_card` 建在 Video 下方但 **默认 hide**，只在 canvas inline edit 时出现，commit 再 hide。视觉上不属于时间轴工作流。

**修法**：常驻在 Video 与 Timeline 之间；18–22px（QSS 20px）；Enter / Shift+Enter / Esc 仍有效。

---

## 三、修改文件和 function

| 文件 | function / 要点 |
|------|-----------------|
| `twobyteasr/studio_hub.py` | `_library_grid_metrics` 预留 scrollbar；`_sync_resume_hero_geometry`；`_cover_source_pixmap`；卡片打开按钮 |
| `twobyteasr/studio_workspace.py` | Library header layout；Hero 16:9 preview overlay；AI panel 反转；字幕编辑卡常驻 |
| `twobyteasr/cover_label.py` | `set_fit_mode(contain/cover)` |
| `twobyteasr/main_ui_branding.py` | `HeaderMascot(full_artwork=True)` |
| `twobyteasr/studio_theme.py` | `projectCardOpen` 实底；header 按钮；fill mode/picker QSS |
| `twobyteasr/color_picker.py` | Alpha 映射；更大 SV/字段；`set_color` emit |
| `twobyteasr/studio_ui.py` | `FillEditorDialog` 布局；stop≡picker；`MotionCard` hover preview；`StylePropertyRow.on_activate`；AI/字幕编辑生命周期 |
| `twobyteasr/studio_style_controller.py` | 填充一击；AI 入口；`_clear_advanced_style` |
| `twobyteasr/studio_cue_controller.py` | `select_cue` 同步当前字幕编辑器 |
| `twobyteasr/style_recipe.py` | `recipe_payload_for_style` |
| `twobyteasr/advanced_renderer.py` | 派生 id 查找；composite 走 `select_encoder` |
| `twobyteasr/visual_snapshot.py` | 同样的 recipe 回退 |
| `twobyteasr/studio_render.py` | NVENC probe 256×256 + schema 2 |
| `twobyteasr/studio_export_ui.py` | 进度插值；Result Card |
| `tests/test_p1_library_layout.py` 等 | Hero/header、alpha、派生 id 路由、motion hover |

未改：ASR / MOSS / FireRed / Qwen、project schema、timeline 坐标、mpv 核心、Undo 架构。

---

## 四、用户截图 Before / After

| 用户图 | Before（用户提供） | After（本轮实拍） |
|--------|-------------------|-------------------|
| Library | 新建工程被裁；Hero 右预览裁掉；小 CC 空框 | `library-compact.png`：新建工程完整；Hero 16:9 大预览；mascot 完整。`library-wide.png`：747×420 预览 |
| Fill | 右下大空白；长条色块；Mode 像普通按钮；Alpha 手柄在透明端 | `fill-editor.png`：底栏方块色；线性渐变实底选中；A=218 手柄在不透明端；85% 与 A 一致 |
| 外观 | 先展开再点填充 | 填充行✎，点击即 Fill Editor（结构验证） |
| Motion Library | 12 卡同时动，卡且几乎不动 | `motion-library.png` 默认静态；hover 才播 |
| Advanced Style | 不知如何去 AI | `style-panel.png`：「AI 设计字幕样式」+「移除高级样式」 |
| AI 设计 | 草稿在上、输入折叠 | `ai-design.png`：先「视觉设计要求」大输入 + 生成 |
| 压制完成 | 内容漂在空白里 | `export-success.png`：居中 Result Card |
| 当前字幕 | 找不到 / 不在时间轴工作流 | `studio-editor.png`：预览和 Timeline 之间，大字「去哪里玩好玩的呢」 |

---

## 五、Export benchmark

机器：Windows · FFmpeg 9.0-essentials gyan.dev · 探测后 `h264_nvenc`（亦有 `h264_amf`；QSV 仍失败）

| 路径 | 素材 | 视频时长 | 导出耗时 | Realtime factor | encode backend |
|------|------|----------|----------|-----------------|----------------|
| Native burn-in | 尼奈早稻机VLOG.mp4 切片 | **2.00 s** | **0.86 s** | **0.43×**（快于实时） | **h264_nvenc** |
| Advanced mixed（Native cue + Advanced cue + Motion cue） | 同上 | **1.00 s** | **6.36 s** | **6.36×** | Remotion overlay + **h264_nvenc** composite |

说明：

- 用户观感「比剪映/Premiere 慢」的本机主因之一是 **NVENC 从未被选中**（64×64 probe）。修探测后 2s native 已经快于实时。
- Advanced 仍被 Remotion 冷启动/overlay 主导。1s 片 6.36s 里大部分是 Remotion，不是 NVENC。
- 未对用户 9 分钟整片重压，避免覆盖用户成片、也避免把「计划」写成「已压完」。
- 产物：`tmp/p5-mixed-nvenc.mp4`、`tmp/p5-advanced-mixed.mp4`。

---

## 六、Advanced Style 真实导出验证

工程（内存构造，不写回用户项目）：

- Native cue `style_id=default`
- Advanced cue `style_id=cyber-fill-demo`（**派生 id**，recipe 只存在 `cyber`）
- Motion cue `effect_id` 保持 default 轨道

结果：

- `recipe_payload_for_cue` 命中 `cyber`
- `compile_composition_data` 只把 `adv-cue` 送进 Remotion
- `AdvancedRendererBackend.status().available == True`
- `backend.render(...)` **成功**，未再抛「没有找到 Advanced Style 字幕」
- 输出 `tmp/p5-advanced-mixed.mp4`（约 1.4 MB）

这是 P4 明确没做的 **真实 Remotion 出片**，不是 recipe JSON 自测。

---

## 七、Theme / responsive 实拍

- Compact 1100×760：新建工程 132×52 完整；mascot 56×56；Hero 551×310 ≈ 16:9。
- Wide 1600×960：Hero 747×420，明显大于卡片封面 125%。
- 暖纸主题截图见 `tmp/p5-accept/library-*.png`。未再切 plum 实拍（P4 已覆盖主题 token）；本轮改的是几何而不是色板。

已知小瑕疵：compact 下 Hero 变高后卡片落到折线下，右侧偶发「最近」字样与滚动条抢位。未用坐标 hack 强行钉死。

---

## 八、Fill / Gradient 实际交互验证

`fill-editor.png` + `test_p5_alpha_slider_left_is_opaque`：

- 选中 stop 1.000 → picker HEX `#DAD2FF20`，R210 G255 B32 **A 218**，透明度 **85%**（218/255）。
- 改 picker 颜色会写回当前 stop（`set_color` emit）。
- Alpha 滑条：点左侧 ≥240，点右侧 ≤15；手柄在不透明端。
- 线性渐变按钮实底选中。

---

## 九、Motion Library 性能

- Before：N 张卡 × 16ms `QTimer` 全开。
- After：默认 0 个 timer（`test_motion_browser_cards_are_live`：初始化全部 inactive；`start_preview()` 后该卡 active）。
- 未再做「duration × N」。预览副本单独拉长入场，工程 motion 不变。
- 未接外部 FPS 采样器；验证方式是 timer 计数 + 静态截图。若还觉得某一条 hover 仍太慢/太快，应针对 **那条 builtin effect 的预览副本** 调，而不是全局乘系数。

---

## 十、尚未解决 / 诚实限制

1. **Remotion 全片仍明显慢于 Native NVENC**：overlay 是独立 Remotion 进程 + ProRes 中间件。本轮没改框架，只让最终 encode 走硬件。长 Advanced 成片要再做 persistent process / 内存管道才可能接近剪映。
2. **Intel QSV** 本机 256×256 probe 仍失败；NVIDIA NVENC / AMD AMF 可用。
3. Fill 右栏在渐变模式下仍有一块空白（比用户原图小很多，未强行塞控件）。
4. Compact Library 卡片可能要滚一下才看见（Hero 变高是预期）；右侧偶发标签与滚动条抢位。
5. P9 长导出进度条没有录屏，只有插值代码。
6. 用户 `settings.json` 的 recent 被 pytest 临时工程污染，Hub 第一张可能是无封面 CC（8月22日是 MP3，本来就没有视频封面）。
7. 未把本轮改动 commit（按任务：不要覆盖 dirty tree，也未要求提交）。

---

## 十一、验收命令

```text
.venv-main\Scripts\python.exe -m pytest tests/test_p1_library_layout.py tests/test_p4_stage_fixes.py tests/test_advanced_renderer.py tests/test_p25_3e.py::test_motion_browser_cards_are_live tests/test_p25_3c.py -q
.venv-main\Scripts\python.exe scripts\verify_p5_stage.py
# mixed advanced 出片见 tmp/p5-advanced-mixed.mp4
```
