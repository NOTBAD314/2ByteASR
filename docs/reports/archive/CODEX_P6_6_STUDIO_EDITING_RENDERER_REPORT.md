# P6.6 — Studio Editing / Renderer / Long Livestream Report

日期：2026-08-24  
最终状态：**PARTIAL**

P6.6 的实现、聚焦测试、真实 Provider 调用和正式 Windows/Qt Runtime 驱动已经完成；但 Computer Use 无法附着当前窗口，连续两次返回 `SetIsBorderRequired failed: 不支持此接口 (0x80004002)`。因此本报告不把程序化 Qt 操作写成真人点击，`REAL USER CLICK VERIFIED` 仍为否。

## 1. 证据分层

| 层级 | 状态 | 证据 |
|---|---|---|
| SOURCE VERIFIED | PASS | 结构编辑映射、选择模型、刻度、识别用途、候选上下文、StyleRecipe/预设/渲染路由均已检查并修改 |
| TEST VERIFIED | PASS | P6.6 30/30；23 文件宽回归 258/258 |
| REAL PROVIDER VERIFIED | PASS | Antigravity CLI 已安装、已登录，真实请求返回 `2ByteASR_OK` |
| FORMAL RUNTIME DRIVER VERIFIED | PASS | 正式 `pythonw.exe`、真实 2:01:38 FLV、3840×2090 PrintWindow；最终 `accepted=true` |
| REAL USER CLICK VERIFIED | **NOT VERIFIED** | Computer Use 捕获接口连续两次失败；没有伪造真人点击结论 |

正式结果：`tmp/p66-runtime/internal4/runtime-result-full.json`  
正式子进程日志：`tmp/p66-runtime/internal4/child-processes.jsonl`  
真人手测清单：`REAL_USER_ACCEPTANCE.md`

## 2. Razor / Q / W 为什么会跳回 0

根因不是时间轴绘制，而是结构命令结束后调用 `_reload_edit_playback()`：线性序列走 `video.load(...)`，非线性序列走 EDL/loadfile。重新加载媒体会让 mpv 的当前时间回到 0；随后 timeline/project 的刷新又把这个 0 写回播放头。Q/W 使用同一结构回调，因此表现相同。

修复后：

- `EditSequenceCommand` 把变更前、变更后的序列传给回调。
- `map_playhead_between_sequences()` 先保留当前源帧，再映射到新时间线。
- 普通 Razor 保持播放头、可见窗口、缩放和所选片段。
- 删除发生在播放头前方时，播放头按删除时长前移；播放头所在内容被删时，落到下一可读边界。
- 结构刷新只更新 sequence/timeline，不再调用 media load、EDL load 或 mpv loadfile。
- 源帧没有改变时连重复 seek 也不发；只有所处源内容被删除时才 seek 到映射边界。
- Cue 未变化的 Razor/锁定操作不再执行完整 Cue/高级预览刷新。

首轮旧路径的正式压力驱动在第 6 次锁定后触发 Windows `AppHangB1`；优化后最终驱动完整结束。Razor 同步耗时从首轮最高约 2.74 秒降到最终约 0.46–0.74 秒。

## 3. CMD / 子进程真实证据

当前统一入口仍是 `run_hidden_subprocess()` / `popen_hidden_subprocess()`：Windows 同时设置 `CREATE_NO_WINDOW`、`STARTF_USESHOWWINDOW`、`SW_HIDE`，stdin/stdout/stderr 不连接可见控制台。`.cmd/.bat` 只能由 CreateProcess 通过显式 `cmd.exe /d /s /c` 执行，因此 Remotion 的 `.cmd` fallback 也走同一个隐藏入口。

最终正式 Runtime 日志中：

| 目的 | 可执行文件 | 记录数（start+exit） | hidden | 可见 HWND |
|---|---:|---:|---:|---:|
| project cover | ffmpeg.exe | 4 | true | 0 |
| Studio preview | mpv.exe | 2 | true | 0 |
| Provider version | agy.exe | 2 | true | 0 |
| Provider models | agy.exe | 2 | true | 0 |
| Provider request | agy.exe | 2 | true | 0 |

未命中缓存的一轮还真实记录了 `remotion.cmd → cmd.exe → node.exe`：父 `cmd.exe` 使用隐藏 flag，记录到的 top-level windows 为 0；它仍是 Windows 上剩余的 shell 包装层，但当前源码与程序化 Runtime 没有发现可见窗口。

动作证据必须这样解读：

| 动作 | 当前证据 | 结论 |
|---|---|---|
| Razor | 正式 Runtime 10 次 + 聚焦测试 20 次 | 程序化通过；真人无闪窗待确认 |
| T | 正式 Runtime 10 次 | 程序化通过；真人无闪窗待确认 |
| Lock | 正式 Runtime 10 次 | 程序化通过；可见进程窗口 0 |
| Candidate Preview / Add | 正式 Runtime 各 5 次 | 程序化通过；真人 10 次 Add 未做 |
| Q / W / Delete | 聚焦测试、source routing | 未完成真人动作追踪 |
| AI Design | 真实 Provider + 未缓存 Remotion 子进程日志 | Provider 通过；真人点击无闪窗待确认 |
| 分析录播 | worker/hidden source + purpose test | 未执行完整 3 小时真实分析 |

所以不能用本表否定用户曾看到的闪窗；只能说明当前构建的正式程序化路径已不产生可见 HWND。最终仍需 `REAL_USER_ACCEPTANCE.md` 的真人手测。

## 4. Timeline 编辑语义

- 视频片段支持 single、Ctrl additive、Shift range、marquee selection。
- Delete 优先删除全部 unlocked video selections；字幕支持 Ctrl+A、Shift/Ctrl 多选并一次删除。
- 批量视频/字幕删除各自产生一个 Undo command，一次 Ctrl+Z 全部恢复。
- 视频轨锁定后禁止 Razor、Ripple、Delete；播放不受影响。
- 当前 EditSequence 把视频及其原音视为同一 linked segment；独立 unlinked audio clip 不是现有 schema，未宣称已经验收。
- 显式空时间线可以持久化，不再被旧 identity fallback 自动复原。

## 5. 长时间轴刻度

新增 viewport-aware `adaptive_timeline_ticks()`：根据 visible duration 与 viewport width 选择 major/minor interval，文字标签目标间距约 70–100 px。短范围显示毫秒，分钟范围显示 `mm:ss`，小时范围显示 `h:mm:ss`；minor tick 不绘制文字。3 小时/1720 px 测试保证 major tick 至少 10 分钟且不超过约 20 个标签。

## 6. T / Review / Transform

- T 在 playhead 创建 cue、立即选中、打开 Current Subtitle Editor 并把键盘焦点放入文字框。
- Enter 提交，Shift+Enter 换行；新建 cue 按 Esc 会撤销该次创建并恢复原选择。
- Review 改为 Shift+R；单独 R 不切换。快捷键表和实际 dispatch 同步。
- 暂停并选中 cue 时显示 Transform bounding box 与 8 个 handle；正常播放隐藏。
- interaction overlay 继续是 mpv child overlay，未设置 `WA_NativeWindow`；最终 175% DPR 正式截图记录 `visible=true`、`interaction_visible=true`、`interaction_native=false`、`overlay_nonblank=true`。

## 7. Fill Editor

布局改为：Alpha → Angle → Gradient rail → SV/Hue/Numeric picker；删除冗余 Position slider/field。单击 marker 只选择，拖动实时改位置，双击 rail 新增插值 stop，Delete 删除 selected stop且至少保留 2 个。正式截图测得 SV 424×424、比例 1.0，gradient 位于 picker 上方。

## 8. AI StyleRecipe、渐变和 Advanced renderer

此前发生两种降级：

1. Advanced recipe 的 native approximation 把 gradient 的第一个 stop 写进 `primary_color`，视频层只看到单色。
2. 完整 recipe 曾按 recipe hash 保存，而运行时 renderer 按 `cue.style_id` 查询，导致重新打开/应用后找不到 advanced route。

现在：

- 完整 recipe 按实际 `plan_style.id` 写入 `project.style_recipes`。
- Fill、双描边、Glow、Motion 等普通 Style UI 同步到同一 recipe。
- 可由 ASS/libass 表达的简单样式继续走 native；任意文字渐变、纸片背景、复杂 motion 等路由到 Remotion advanced preview/render。
- 应用 Advanced recipe 后立即调度当前 cue 的 advanced preview，不再显示“Renderer 尚未接入”的误导文案。
- `VisualCueSnapshot` 仍是 preview/render 的共同输入；渐变 stop/angle 到 snapshot 后保持完整。

Advanced renderer 仍然必要：libass 无法忠实表达任意文字渐变及部分高级 motion/background。它现在是明确路由，不再静默伪装成等价单色 ASS。

正式截图：

- `tmp/p66-runtime/internal4/screenshots/04-fill-editor.png`
- `tmp/p66-runtime/internal4/screenshots/07-style-ui-synced.png`
- `tmp/p66-runtime/internal4/screenshots/08-transform-overlay.png`

## 9. AI preset 管理

- Built-in、Custom、AI Generated 分组；AI 显示 `AI · <name>`。
- Built-in 不可删除。
- Style Library 支持扩展多选、Delete selected、Delete all AI-generated、保留收藏。
- 危险的 Delete all AI-generated 需要确认。
- AI preset 按 `created_at` 新到旧排列；重命名/收藏不再把 AI 来源误改为 Custom。

## 10. 快速分析字幕与候选

- `RunOptions` / `RuntimeContext` 新增 `recognition_purpose = final | analysis`。
- Studio 识别弹窗提供“快速分析字幕”和“最终字幕”；analysis 自动选择现有最快方案，不做最终稿承诺。
- pipeline 写回 `recognition_purpose` 与 `analysis_transcript` metadata。
- 正式识别替换 cues 时保留 edit sequence、candidate、styles、style recipes、设置和其他工程状态。
- Clip Assistant 支持 transcript-only、XML-only、combined；Combined 只把 spike 周围 compact transcript windows 送入模型，不发送完整 3 小时文本。
- candidate 同时持久化 `signal_range` 与扩展后的 `recommended_clip_range`。
- 卡片把“发生什么 / 为什么值得剪 / 高能核心 / 推荐完整范围”放在上层；density/count/关键词等 debug 数据进入详情。
- 时间线浅橙绘推荐范围、深橙绘高能核心。

正式截图：`tmp/p66-runtime/internal4/screenshots/05-clip-candidates.png`

## 11. 测试与 Runtime 结果

- `tests/test_p66_studio_editing_renderer.py`：**30 passed**，包括请求原名和更具体的 20 Razor/零 reload/零 FFmpeg、Q/W 映射、单 Undo、T/Shift+R、Transform、Fill、preset、analysis、candidate、AI/gradient route。
- 23 文件宽回归：**258 passed, 35 warnings**，243.19 秒；warnings 均为既有 PySide6 deprecation。
- `py_compile`：本轮涉及的 production modules 全部通过。
- `git diff --check`：通过，仅有仓库原有 CRLF 提示。
- 最终正式 Runtime：`accepted=true`，`formal_runtime_checks_accepted=true`，`provider_connection_accepted=true`，`stress_accepted=true`，67.775 秒。
- 正式压力：10 T、10 Razor、10 Lock、5 Candidate Preview、5 Candidate Add；全部成功，可见进程窗口 0。
- 20 次 Home/Workshop/Studio 页面切换：state mismatch 0。

## 12. 未完成 / 边界

- **REAL USER CLICK VERIFIED：未完成。** Computer Use 无法捕获窗口，所以总体必须是 PARTIAL。
- 用户要求的真人 20 Razor / 20 T / 20 Lock / 20 Delete / 10 Candidate Add 未完成；正式程序化压力规模较小，20 Razor 只在聚焦测试完成。
- 没有做 15+ 次完整冷启动矩阵。
- 没有跑真实 3 小时 ASR，因此快速分析的真实速度、模型选择体验和完整长任务无闪窗仍待用户确认。
- 独立 unlinked audio clip 不属于当前 EditSequence schema，没有扩展为新的轨道系统。
- 未做 Export redesign；最终渲染只验证了现有 shared snapshot/route 与 Advanced preview，不把本轮写成新的 Export 验收。
- 当前工作树原本就很 dirty；未 reset、checkout、clean、stash、批量格式化、删除 dirty Runtime 文件或 commit。

P6.6 到此停止实现，下一步只做 `REAL_USER_ACCEPTANCE.md` 中的真人确认或针对确认结果修缺陷。
