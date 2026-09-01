# GROK-4.6 P5.2 阶段报告 — 命名 / 编辑器状态 / Premiere Picker / 导出编码 / 导航

日期：2026-08-23 · 分支：`feature/subtitle-studio` · 前置：`GROK46_P5_1_STAGE_REPORT.md`

**未 git commit / stash / reset。** 基线是当前 dirty tree + P5.1 报告。

截图与数据：`tmp/p52-accept/`

---

## 一、总览

| # | 诉求 | 状态 | 证据 |
|---|------|------|------|
| A | 产品命名 + Library 图标 | **COMPLETED** | `library-brand.png`：优兔泊 / 继续字幕编辑；Home 旁工程库图标 |
| B | 字幕编辑器仅 E 模式 | **COMPLETED** | `studio-editor-hidden.png` vs `studio-editor-e.png`；单测 `test_edit_card_hidden_until_e` |
| C | Premiere 式 Fill | **COMPLETED** | `fill-solid.png` / `fill-linear.png` / `fill-radial.png` |
| D | Encoder capability + probe | **COMPLETED** | `encoder-matrix.json`；probe **640×360** 8 帧；驱动 RTX 5070 Ti 610.88 |
| D | Native 短片 benchmark | **COMPLETED** | `native-benchmark.json` |
| D | GPU 全链路 / Advanced 计时 | **IN PROGRESS** | 代码：overlay cache + 仅渲染 Advanced 时间窗；未跑 Remotion 长片计时 |
| E | 导出预设 | **COMPLETED** | `export-page.png` / `export-presets.png`：推荐 + 保存/另存为/删除 |
| F | Export 导航粘滞 | **COMPLETED** | 根因：Home 不关 `export_workspace`。修后 `export-back-studio.png`、`library-reopen-studio.png` |
| G | Export 顶栏裁切 | **COMPLETED** | `export-page.png`：`← 返回优兔泊` 完整可见，未被顶栏切开 |

Recognition 壳层 **Home → 继续创作** 的整窗截图本轮未拍（verify 走的是 Studio page 本体）。代码上 Home 会先关掉 Export。该项截图记 **IN PROGRESS**。

---

## 二、P5.2-A 命名与导航入口

显示名统一为 **优兔泊**。未改 Python 模块 / class / objectName / schema。

文案：

- 「继续你的字幕故事」→「继续字幕编辑」
- 「CREATIVE PROJECTS」→「工程库」
- 副文案改为「打开已有工程，继续编辑字幕。」

i18n：`优兔泊` 在 zh/en/ja 都保持「优兔泊」，不机器翻译。

工具栏语义：

| 按钮 | 行为 |
|------|------|
| Home | 字幕识别 |
| Library（新） | 优兔泊工程库 |
| Back | Export→Studio；Studio→工程库；工程库隐藏 Back（避免与 Home 重复） |

---

## 三、P5.2-B 编辑器

根因：选中 cue 时 `studio_cue_controller` 会 `subtitle_edit_card.show()`，提交/取消也不关。

现：默认隐藏；仅 E / 双击 / `_begin_canvas_inline_edit` 打开。Enter 提交并关，Esc 放弃并关，Shift+Enter 换行。不占时间轴行（本来就是叠在视频上）。

---

## 四、P5.2-C Fill

数据逻辑未改。布局改成 Premiere 栈：

Mode →（同一 elevated surface 内）Gradient strip + Opacity/Location/Angle → SV + 竖向 Hue + 紧凑 HSB/RGB/HSL/YUV + HEX。

窗口约 500×620。常用色在底部小方块。Current/Previous 保留（点右侧可恢复），不是废色块。

---

## 五、P5.2-D Encoder / Pipeline

### Capability Matrix（本机）

| Encoder | 状态 |
|---------|------|
| h264_nvenc | AVAILABLE / functional |
| hevc_nvenc | AVAILABLE / functional |
| av1_nvenc | AVAILABLE / functional |
| h264_amf | AVAILABLE / functional |
| hevc_amf | AVAILABLE / functional |
| h264_qsv / hevc_qsv / av1_qsv | LISTED / probe failed（MFX session -9） |
| av1_amf | LISTED / probe failed |
| libx264 / libx265 / libaom-av1 | AVAILABLE / functional |
| libsvtav1 | UNAVAILABLE（本 FFmpeg 未编入） |

Probe：`640x360` 黑场 8 帧 + yuv420p。**不再使用 64×64 / 256×256。** 缓存 schema 3。stderr / returncode / driver 写入 `encoder-matrix.json`。

### Native 2s 1280×720 benchmark

| encoder | wall | realtime | size |
|---------|------|----------|------|
| libx264 | 0.144s | 13.9× | 25 KB |
| h264_nvenc | 0.283s | 7.1× | 26 KB |
| hevc_nvenc | 0.309s | 6.5× | 27 KB |
| av1_nvenc | 0.302s | 6.6× | 26 KB |

2 秒片 NVENC 慢于 x264，是编码器初始化开销，不能外推到长片。

### Before Profiling Table（代码路径，不是猜）

| 阶段 | Native | Advanced |
|------|--------|----------|
| decode | FFmpeg 默认 CPU decode（无 -hwaccel） | 同左，在 composite 步 |
| subtitle raster | libass CPU `-vf ass=` | Native cue 另编 ASS；Advanced cue 走 Remotion |
| Remotion | 无 | 一次 process 渲 **整段** ProRes 4444 overlay，`--image-format=png` |
| overlay | 无 | ffmpeg overlay，中间文件在临时目录 |
| CPU↔GPU | encode 前上传给 NVENC | overlay 文件先落盘再读入 |
| encode | NVENC/QSV/AMF 或 libx264 | 同上 |
| audio | copy/aac | copy/aac |
| mux | ffmpeg 同进程 | ffmpeg 同进程 |

**GPU 全链路：未改。** libass 必须在 CPU 上画字幕；硬上 CUDA decode 会在 ass 前 hwdownload，更慢。保持 CPU decode + 最后一步 NVENC。

### Advanced 瓶颈（代码）

| 瓶颈 | 说明 | 本轮 |
|------|------|------|
| 整段 Remotion | 以前按导出总时长渲 overlay | 改为只覆盖 Advanced cue 时间窗 |
| PNG 中间帧 | Remotion `--image-format=png` | **未改**（要保 alpha） |
| ProRes 落盘 | overlay.mov 再 overlay | **未改** 容器 |
| 重复渲相同 recipe | 每次导出都跑 Remotion | 增加 overlay SHA1 缓存 |
| 每 cue 起 process | **不是**；一次 Remotion 吃全部 advanced cues | 确认 |

Advanced 长片 wall-clock **未测**，所以 D 的 Remotion 优化记 IN PROGRESS。

---

## 六、P5.2-E 预设

导出页「导出预设」下拉：推荐 / 快速 / 高质量 / 小体积（需 HEVC 硬件）/ AV1 高压缩（需 AV1 硬件）/ 自定义 + 用户预设。

保存到 `%LOCALAPPDATA%/2ByteASR/SubtitleStudio/export-presets.json`，不写进 `.2byteproj`。

---

## 七、P5.2-F 导航根因

`StudioExportWorkspace` 被加到 Studio page 上并 `workspace_splitter.hide()`。Home 只 `return_requested.emit()`，**不关 Export**。再进 Studio 还是导出页。

修复：

- open_project / show_project_hub / Home 都 `_close_export_workspace`
- 返回按钮在运行中也会 emit back（不再卡在 cancel）
- 重新打开工程 → Editor，不是 Export（`library-reopen-studio.png`）

---

## 八、测试

```
tests/test_p52_stage.py
tests/test_p25_3c.py
tests/test_studio_render.py
```

`.venv-main`：相关用例通过（含命名、probe 尺寸、编辑器隐藏、Fill 变窄）。
