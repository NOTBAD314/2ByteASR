# P6.7 — Interactive Runtime / Playback / Transform / Style Fidelity Report

日期：2026-08-24  
实现状态：**COMPLETE FOR SOURCE / TEST / FORMAL HEADED RUNTIME**  
真人状态：**POST-FIX REAL USER CLICK VERIFIED = NOT VERIFIED**

P6.7 已完成既有 Studio 架构内的定点修复；没有 Export redesign，没有新增大型产品模块，也没有执行 reset / checkout / clean / stash / commit。当前 dirty worktree 与无关修改均保留。

## 1. 证据结论

| 证据层 | 结论 | 说明 |
|---|---|---|
| SOURCE VERIFIED | PASS | 根因路径、单 overlay、空播放、Transform、preset、字体、颜色边界、AI 卡片、debounce、审计均已落到正式代码 |
| TEST VERIFIED | PASS | P6.7 focused 19/19；15 文件宽回归 205/205 |
| FORMAL RUNTIME VERIFIED | PASS | 真实 Windows / PySide6 / mpv / 2:01:38 FLV / Remotion headed harness 完整结束，exit code 0 |
| REAL USER PRE-FIX EVIDENCE | CONFIRMED | 用户截图中的小型 `2ByteASR` 视频/overlay 窗、Transform 脱节、黑色渐变、单字体列表均视为最高 pre-fix 证据 |
| REAL USER CLICK VERIFIED | **NOT VERIFIED** | 本轮没有把程序化 headed harness 冒充真人点击；需要用户在正式 GUI 再点一次确认 post-fix 结果 |

正式结果：

- `tmp/p67-runtime/runtime-result.json`
- `tmp/p67-runtime/interaction-latency.json`
- `tmp/p67-runtime/child-processes.jsonl`
- `tmp/p67-runtime/01-headed-baseline.png`
- `tmp/p67-runtime/02-font-dropdown.png`
- `tmp/p67-runtime/03-gradient-yellow-cyan.png`
- `tmp/p67-runtime/04-ai-card-A.png`
- `tmp/p67-runtime/04-ai-card-B.png`
- `tmp/p67-runtime/04-ai-card-C.png`
- `tmp/p67-runtime/04-ai-abc-renderer-cards.png`
- `tmp/p67-runtime/05-final-headed.png`

## 2. 问题 1–5：闪窗、同步阻塞与 renderer 方案

### 1. 真人看到的 `2ByteASR` 小闪窗是什么

源码根因是同一个 Studio Python 进程内的第二个顶层 Transform surface：

- 正常路径已经有一个 `SubtitlePositionOverlay(page.video, top_level=False)`，它是 native `MpvCanvas` 的普通非 native child。
- 回归路径又创建了 `SubtitlePositionOverlay(page, top_level=True)`，并由 `_sync_transform_visual_overlay()` 在刷新期间反复 `show()` / `raise_()`。
- 该 top-level 使用 Qt Tool/native surface，窗口标题继承应用标题 `2ByteASR`；它不是 FFmpeg 黑窗，也不是第二个 Python GUI Runtime。
- `AdvancedLiveCanvas` 同时也曾是 `Qt.Tool`，存在同类顶层 surface 风险。

因此 class/call site 是 `SubtitlePositionOverlay` 的 top-level mirror 与 `_sync_transform_visual_overlay()`；进程归属按源码为主 2ByteASR Python PID。由于修复前没有成功取得该瞬时 HWND 的 EnumWindows 快照，**pre-fix 精确 PID/HWND 是 SOURCE-INFERRED，不伪写为 FORMAL RUNTIME CAPTURED**。用户截图仍然是该缺陷是否真实发生的最高证据。

当前正式结构只有：

- 一个 `SubtitlePositionOverlay`；
- parent 是 `MpvCanvas`；
- `isWindow() == false`；
- 不设置 `WA_NativeWindow`；
- `_sync_transform_visual_overlay()` 只保留兼容 no-op；
- `AdvancedLiveCanvas` 也是视频区域的普通 child。

### 2. 为什么一个动作会闪十几次

一次 Razor / Undo / Delete / T 会触发多段同步刷新：sequence changed、cue selection、Transform sync、Style sync、preview sync、候选状态更新。旧的顶层 mirror 在这些调用点反复 show/raise；每一次 Qt native surface 激活、WinIdChange 和重绘都可能成为一次短闪。

另一个放大器是 `HighlightPanel.set_project_status()`：结构编辑没有改变候选内容，却仍会重建整组候选卡片。现在使用候选 JSON signature，只在候选数据实际变化时重建。

### 3. 为什么动作要等闪窗结束才提交

旧路径把以下工作放在用户动作的同步调用栈中：

- 顶层 Qt Tool 的 show/raise/native surface 更新；
- 候选卡完整重建；
- 不必要的 cue/advanced preview refresh；
- Font popup show 之后再改 window flag/translucency，导致 HWND 重建。

Sequence command 本身并不需要一秒；阻塞来自命令后的同步 UI/native-window 副作用。当前交互审计显示独立动作全部低于 100 ms，证明提交不再等待 Remotion 或 helper surface。

### 4. 从同步路径移除了什么

- 删除第二个 top-level Transform mirror；保留一个非 native child overlay。
- `AdvancedLiveCanvas` 从 `Qt.Tool` 改为视频 child。
- Razor / Undo / Delete / selection change 不再请求 Advanced still。
- Font popup 不再在 `showPopup()` 之后切换 window flags/translucency。
- 候选卡不再在内容未变时重建。
- cue selection 默认 `refresh_advanced=False`。
- Advanced refresh 改成 220 ms debounce + generation id；旧 generation 结果不会 apply。

### 5. 是否采用 persistent renderer

采用 P2 的 **方案 B：deferred preview**，没有新增常驻 Remotion worker。

- mpv 本来就是且继续是一个常驻进程。
- Timeline 结构编辑完全不 render still。
- style/motion change 与 seek settle 才在 220 ms 后请求 Advanced still。
- 连续 30 次请求的 enqueue P95 0.142 ms、最大 0.218 ms；queue/flush 阶段普通交互子进程启动数 0。
- 真正的 Remotion still 仍只在显式 Advanced/AI 视觉渲染阶段启动隐藏 helper；不阻塞结构命令。

## 3. 问题 6：实际 latency

最终 `interaction-latency.json` 有 117 条记录：

- 总体 median 20.508 ms；
- P95 35.430 ms；
- max 91.941 ms；
- 4 条 ≥ 50 ms；
- 0 条 ≥ 100 ms；
- 普通记录 child starts 0；
- 意外 Qt top-level 0。

| Action | N | Median ms | P95 ms | Max ms |
|---|---:|---:|---:|---:|
| Razor | 20 | 20.16 | 30.02 | 40.75 |
| Delete | 11 | 33.51 | 91.94 | 91.94 |
| Undo | 21 | 28.68 | 30.67 | 76.82 |
| Redo | 10 | 17.71 | 37.68 | 37.68 |
| Lock | 20 | 21.83 | 31.87 | 33.18 |
| T new subtitle | 12 | 19.65 | 51.62 | 51.62 |
| Preset | 11 | 13.30 | 14.10 | 14.10 |
| Font | 11 | 7.62 | 35.43 | 35.43 |
| Transform commit | 1 | 13.26 | 13.26 | 13.26 |

补充：外层 stress helper 把 `Delete + Undo` 或 `T + Esc` 两个动作和 event pumping 合并计时，因此该“组合事务”的最高值可超过 100 ms；上表是实际 action instrumentation，独立命令没有超过 100 ms。

## 4. 问题 7–10：播放、Transform、Preset、字体

### 7. 空 Timeline 为什么还能播放旧视频

旧代码只清空 `EditSequence` 与时间映射，没有对 mpv 明确 stop/unload。mpv 仍保留 source playlist 和旧帧，所以 Play/Seek 还能继续旧媒体。

现在 playable segment 为 0 时：

- 向同一 mpv controller 发送一次 `stop`；mpv `--idle=yes` 保持进程但清空 playlist；
- 清除 media attached/source mapping/pending seek/Advanced/ASS/Transform 状态；
- 隐藏视频 surface，显示“时间线为空”；
- 禁用 Play；
- Play/Seek 后 `path` 仍 unavailable；
- Undo 后复用同一 mpv PID 并重新 attach 原媒体。

正式值：Delete-only 28.789 ms，Undo restore 76.955 ms，空前后 mpv PID 相同。

### 8. Transform Box 为什么能动但字幕不动

旧 overlay 自己维护 geometry；字幕 ASS/VisualCueSnapshot 仍读取 project style transform。拖动只改变框，没有改变 renderer 输入。

现在唯一链路是：

`video-local drag → live style override → VisualCueSnapshot/ASS → 字幕画面 + box → mouse release 单一 Undo command → project style`

正式验证：live、project、Style controls 都是 `(706, 812)`，ASS 含 `\pos(706,812)`；live 更新 0.081 ms，commit 14.036 ms，overlay 不是 top-level。

### 9. Preset 为什么以前只换 ID 不换视觉

旧逻辑会在当前 cue 已有 advanced recipe/modified style 时继续复用现有 recipe、effect 或位置，导致 dropdown ID 变化但视觉仍继承旧填充/描边/字体。

现在 preset activation 显式调用 `replace_preset=True`：materialize 目标 preset 的完整 `SubtitleStyle`，清理前一个 recipe/effect 继承，并按当前/all scope 原子写入 cue、project、Style UI 和 preview。正式切到 `game` 后 font/size/bold/outline 全匹配 built-in preset，`recipe_inherited=false`。

### 10. Font combo 为什么只有当前字体

旧 editable combo 的过滤重建抑制状态会把 model 缩成当前匹配项；delegate 又对同一行重复绘制文字；popup 显示后再改 flags 导致空白/重复/native recreation。

现在：

- 第一次展开读取 `QFontDatabase.families()`；
- 使用单一 QComboBox model/QListView，不创建数百个子 widget；
- type-to-search、键盘、滚动、每行自身字体 preview 可用；
- delegate 只画一次；
- 当前 harness 隔离 LOCALAPPDATA 会话中 106/106 families，missing 0。

正常 QComboBox popup 本身必然是一个合法顶层输入 surface；它不属于 helper-window 回归。

## 5. 问题 11–13：Gradient 与 AI Style

### 11. Gradient 为什么曾渲染成黑色

根因是 renderer boundary 与 CSS text clipping 的组合，而不是简单地把一个 stop 取错：

- project 使用 Qt canonical `#AARRGGBB`，浏览器使用 CSS `#RRGGBBAA`；旧边界没有把该约定写成明确、可逆的 API。
- Chromium gradient text 需要 `background-clip:text` 同时将 `WebkitTextFillColor` 设为 transparent；缺失时黑色 text fill 会盖住 gradient。
- native/libass fallback 无法忠实表达任意文字渐变；detached Advanced top-level 又会让正确渲染层不可见。

现在：

- `project_color_to_css()` 与 `css_color_to_project()` 明确做 Qt ARGB ↔ CSS RGBA；
- payload debug 标记两侧 encoding；
- gradient 一律明确 route Remotion；
- `TrustedSubtitle` 使用透明 text fill + clipped background；
- 背景板与 shadow 也进入同一 trusted renderer，不再只存在 recipe 数据里。

正式 frame 的两个 renderer stop 为 `#FFE45EFF`、`#20D9FFFF`，实际画面左黄右青，不是黑字或单色。

### 12. AI recipe 到视频 renderer 的完整 route

`AI provider/local validated fallback`
→ compact safe schema/parser（禁止 raw code/raw ASS）
→ `VisualStyleRecipe`
→ `StyleRecipe`
→ `project.style_recipes[cue.style_id]`
→ `build_visual_cue_snapshot()`
→ `VisualCueSnapshot`
→ `normalized_visual_snapshot()`（ARGB→RGBA、fill/strokes/glow/background/shadow/layout/motion）
→ `AdvancedPreviewCache`
→ Remotion `SubtitleOverlay`
→ `TrustedSubtitle`
→ Studio child `AdvancedLiveCanvas`。

最终 export 仍使用同一个 `VisualCueSnapshot`/composition route；本轮没有 redesign Export。

### 13. AI A/B/C real preview 如何实现

- 每个 card 都生成一个临时 project/cue/style snapshot。
- 三张卡按序调用正式 `AdvancedPreviewCache.render_snapshot()`；不是 QLabel/QPainter fake preview。
- renderer 返回的真实 PNG 回写各 card；路径保存在 `_ai_variant_preview_paths`。
- card 有“选择 / 播放动效 / 应用 / 保存”；播放按钮创建真实 motion animation。
- 应用后普通 Style UI 同步 font/size，完整 recipe 保留 fill/strokes/glow/background/motion。
- generic/default-only provider payload 会触发 corrective retry；A/B/C signature 相同也会拒绝。

指定提示词 `1930s 橡皮管胶片卡片` 的正式结果：

- A：粗黑边奶油色 Rubber Hose；
- B：深色影院卡片背景 + 复古 serif；
- C：双边/阴影 Manga Vintage；
- 三张都是真实 `示例字幕 Aa 123` renderer pixels；
- motion animation 已创建；
- card 渲染总等待约 6.627 s，但发生在显式异步视觉生成阶段，不在 Timeline action 栈中。

## 6. 问题 14–15：HWND 与 child process

### 14. visible HWND count

最终正式 harness 同时使用 EnumWindows、`QApplication.topLevelWidgets()` 与 Show/Hide/WinIdChange/PlatformSurface/WindowActivate event filter。

- 普通交互记录意外 Qt top-level：**0**。
- `SubtitlePositionOverlay` / `AdvancedLiveCanvas` 意外顶层：**0**。
- title/helper window：**0**。
- Win32 唯一新增 visible HWND：**1 个合法 Font QComboBox popup**，class `Qt692QWindowPopupDropShadowSaveBits`；同一 HWND 被轮询记录两次，只出现在 Font popup/settle。
- 该 popup 的 title 会继承主窗标题，但 class、geometry、时段都证明它是用户主动展开的字体列表，不是带视频帧的 `2ByteASR` helper。

因此准确结论是 **0 unexpected/helper HWND**，不是虚报“Windows 绝对没有任何 popup HWND”。Razor / Undo / Redo / Delete / T / Preset / AI 的 post-fix helper count 为 0。

### 15. child process count

- 117 条普通交互 action：child starts **0**。
- 正式整轮 direct starts 共 9，均是非普通交互、hidden、visible windows 0：
  - mpv Studio preview：1（长期存活）；
  - FFmpeg waveform：2（project open/reload）；
  - FFmpeg thumbnail：1（project open）；
  - Remotion advanced still 的 hidden `cmd.exe` wrapper：5（1 gradient + 3 A/B/C + 1 applied preview）。
- 独立 monitor 也看到了显式 renderer 的 node/remotion/chrome/conhost descendants；这些只属于正式视觉渲染阶段，没有可见 HWND。

## 7. 问题 16：Tests

请求中的 P16 测试名称全部存在于 `tests/test_p67_interactive_runtime_style.py`，覆盖：

- zero process / zero unexpected top-level；
- empty mpv / no resume / Undo restore；
- T editor/Transform lifecycle；
- Transform actual subtitle + single truth；
- full preset replacement / no inheritance；
- installed font model；
- ARGB/RGBA roundtrip、gradient not black、advanced route；
- real renderer cards、generic retry、Style UI sync；
- generation stale-drop / nonblocking interaction。

最终测试：

- `tests/test_p67_interactive_runtime_style.py`：**19 passed**。
- Advanced renderer + P6.7 directed：**22 passed**。
- 15 文件宽回归：**205 passed, 37 warnings, 220.01 s**。
- focused mpv/overlay subset：**32 passed**。
- `py_compile`：通过。
- `git diff --check`：通过；仅输出既有 CRLF 提示。

## 8. 问题 17：Remaining issues / acceptance boundary

1. **POST-FIX REAL USER CLICK VERIFIED 仍是 NOT VERIFIED。** 用户截图确认修复前缺陷真实存在；当前修复后结果是正式 headed harness，不冒充真人手点。请用户用当前正式 GUI 再执行一次 Razor / Undo / Delete / T / Font / Gradient / AI 即可关闭最后一层 acceptance。
2. **严格字面上的 “ANY new top-level HWND = 0” 不适用于用户主动展开的 QComboBox。** 当前是 0 helper/unexpected HWND + 1 合法 Font popup HWND；如果要求连下拉框都不能是 native popup，必须改成内嵌 font browser，属于另一项 UI 设计选择。
3. **本轮没有重新调用线上 AI Provider。** corrective retry/schema 有测试；`1930s 橡皮管胶片卡片` 的 post-fix A/B/C 是本地 validated fallback + 真实最终 renderer。先前 P6.5 的真实 Provider 验证不能冒充本轮 current live-provider acceptance。
4. **100/125/150/175/200% 的完整真人 DPI 矩阵没有在本轮逐档手点。** 当前坐标链、非 native overlay、focused tests 和当前 Windows headed session 均通过；全档真人视觉仍属于最终人工验收。
5. 外层组合 stress 的 `Delete+Undo` / `T+Esc` 包含两个动作与 event pumping，个别组合值超过 100 ms；独立 action instrumentation 全部低于 100 ms，普通操作没有等待一秒 renderer。

没有已知仍会生成带视频帧 `2ByteASR` helper window 的 P0/P1 代码路径。P6.7 在此停止；不进入 Export redesign 或相邻功能扩张。
