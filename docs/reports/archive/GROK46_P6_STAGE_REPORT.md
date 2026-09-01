# GROK-4.6 P6 阶段报告 — Lite NLE + 录播 AI 爆点候选

日期：2026-08-23 · 分支：`feature/subtitle-studio` · 前置：`GROK46_P5_3_STAGE_REPORT.md`

**未 git commit / stash / reset。** 基线是 P5.3 dirty tree。本阶段只做加法。

截图与数据：`tmp/p6-accept/`

---

## 一、总览

P6 把优兔泊从「字幕识别 / 编辑 / 压制」扩成「字幕驱动的轻量录播剪辑工作站」。不是 Premiere。只有：单源视频轨 + 字幕同步 + AI 剪辑候选。

| # | 诉求 | 状态 | 证据 |
|---|------|------|------|
| P0-A Advanced Remotion 真进度 | **COMPLETED** | `advanced-live-progress.json`：miss 跑完整 prepare→subtitles→remotion 6–100%→encode 10–99.9%→mux；hit 时 Remotion=100%/cache，encode 首包 4.3%，**没有**假 65% |
| P0-B i18n 漏网 | **IN PROGRESS** | 新文案入库 zh/en/ja；P5.3 识别页动态拼接句未重拍，按任务不拖延主路径 |
| P1 Video Track + schema | **COMPLETED** | `video-track.png` / `studio-video-track.png`；旧工程打开自动生成 1 个 identity segment |
| P2 Razor 切视频 | **COMPLETED** | `razor-boundaries.png`：三刀 clip boundary + 文件名 + 时长 + 缩略图；不切字幕 |
| P3 Q/W Ripple + 字幕同步 | **COMPLETED** | `ripple-qw.png`；一次 Undo 恢复 3 segment + cues（`evidence.json` undo） |
| P4 Video Lock | **COMPLETED** | 默认锁定；`video-lock.png` 显示 `V1 🔒`；锁定时 Q/W 仍修字幕 |
| P5 Playback 理解 Edit Sequence | **COMPLETED** | 优先 `edl://`（mpv 0.41 CLI 真播放）；`.edl` 文件 demuxer 不认，已避开；mapper 单测 5/15/25 |
| P6 Edited export | **COMPLETED** | `edited-timeline.mp4` ffprobe **20.020s** / expected 20.016s（切片 0–10 + 20–30） |
| P7 AI 剪辑候选 | **COMPLETED** | 接入用户 `livestream-clip-finder` + `light-danmaku-clip-ranker`；真 API 6 条候选；`candidate-lane.png`；生成成片 24.708s |
| P7-B 人工 I/O | **COMPLETED** | `I` / `O` / `Shift+I` 与 AI 共用 Highlight Bin |
| Bonus Marker | **COMPLETED** | `M` 写 TimelineMarker；AI 候选是独立 lane，不跟字幕轨混 |
| P8 工作流验收 | **COMPLETED** | 见第八节矩阵。headed mpv HWND 未另拍播放过程 |

成功标准不是「多了一条视频轨」，而是：

完整录播 → 字幕 → 弹幕 XML → AI 找爆点 → 预览/接受候选 → 生成剪辑序列 → Razor / Q / W 微调 → 字幕始终同步 → 直接导出成片。

这条链在 `tmp/p6-accept/` 上真跑通。

---

## 二、Root Cause

P5.3 明确没做视频轨。当前 Timeline 是 speaker subtitle tracks + waveform，Q/W 只修字幕 in/out，mpv 只 `loadfile` 原媒体，导出只 `-ss/-t` 原文件。所以：

1. Timeline 看起来永远是完整录播。
2. 即便以后画了「剪过」，播放和导出仍会播/压源文件。
3. 9 小时录播不能把整份 XML/字幕丢给 LLM。

P0 Remotion 假 65%：P5.3 已去掉 0–65 映射。本轮 live 短片证明 Remotion 阶段自己会经过 65%，那是 overlay 进度，不是 encode。Cache hit 把 **advanced_render 标 100%/cache**，encode 从 ~4% 开始。

---

## 三、Architecture

单一事实来源：

```
EditSequence
    ↓
Timeline paint / Playback (edl:// or mapper) / Export concat / Save
```

禁止四套互不一致的 segments。

| 模块 | 职责 |
|------|------|
| `studio_edit_sequence.py` | `VideoSegment` / `EditSequence` / `HighlightCandidate` / `TimelineMarker`；razor、ripple、cue 时间同步、候选→序列、旧工程 migration |
| `studio_sequence_mapper.py` | `timeline_to_source` / `source_to_timeline` / `export_source_slices` / `edl://` |
| `studio_edit_commands.py` | 一次 QUndoCommand 覆盖 sequence + 全部 cues |
| `studio_video_track.py` | V1 / candidate lane 轻量 QPainter；缩略图 cache（sparse + disk） |
| `studio_danmaku.py` | Bilibili `<d p="t,...">` 解析 + 5s 窗聚合，不把整份 XML 塞给 LLM |
| `studio_highlight_analyzer.py` | Pass1 本地窗 → Pass2 只送候选 ±45s；加载用户切片 Skill |
| `studio_highlight_ui.py` | 剪辑助手 / 候选列表 / 候选箱 |
| `studio_render.py` | 一次 FFmpeg `trim/setpts/atrim/asetpts/concat` + ASS，不每段先出 mp4 |

UI 仍在 `WaveformTimeline` 上绘制 V1（不重写 Studio）。`studio_ui.py` 只接线，不把 ripple 逻辑写进按钮槽。

---

## 四、Project schema

`schema_version` 保持 **1**，避免旧加载器直接拒绝。新增可选字段：

```json
"edit_sequence": {
  "version": 1,
  "video_track_locked": true,
  "source_path": "...",
  "source_duration_ms": 30016,
  "segments": [
    {
      "id": "seg-…",
      "source_path": "...",
      "source_in_ms": 0,
      "source_out_ms": 30016,
      "timeline_in_ms": 0,
      "timeline_out_ms": 30016
    }
  ],
  "clip_candidates": [],
  "markers": [],
  "in_point_ms": null,
  "out_point_ms": null,
  "danmaku_path": ""
}
```

### Migration

旧 `.2byteproj` 没有 `edit_sequence`：

`open → ensure_edit_sequence() → 一个覆盖全片的 VideoSegment → save → reopen → timeline identical`

默认 **视频轨锁定**，避免抢走现有字幕 Q/W。解锁后 Q/W 才是 Premiere ripple。

源文件永不改。Razor 只建 edit point，不重编码、不复制媒体。

---

## 五、Undo model

| 操作 | Command | 一次 Ctrl+Z 恢复 |
|------|---------|------------------|
| C 剃刀切视频 | `razor_video_command` | 两段并回一段，字幕不动 |
| Q / W | `ripple_trim_command` | 视频段 + 删除/trim/shift 的全部 cue |
| 锁 | `set_video_lock_command` | 锁状态 |
| 生成剪辑 | `generate_edit_command` | 完整录播 sequence + 字幕时间 |
| 返回完整录播 | `restore_full_sequence_command` | identity segment |
| AI/I-O 候选 | `replace_candidates_command` | 候选列表 |

Q/W 内部即使改了 1 个 segment + 27 条 cue，也是一个 Undo step。

---

## 六、Playback

调查结果：本机 mpv **0.41.0-923**。

| 方式 | 结果 |
|------|------|
| 磁盘 `.edl` + `--demuxer=edl` | Failed to recognize file format |
| `edl://path,start,length;path,start,length` | **成功播放**（CLI `--vo=null` 看到 h264+aac 并 EOF） |
| 每帧 seek 自己拼 | 不做 |

实现：

- identity / 仅 razor 未删（linear source）→ 仍 `loadfile` 原媒体
- 有洞或重排 → `loadfile edl://…`
- 失败 fallback：`TimelineSequenceMapper` + 源文件 seek，缺口自动跳下一段

ASS 时间是 **edit timeline**。EDL 的播放时间就是 timeline，字幕不用改写。

Seek 合同（单测）：

```
source 0–10 + 20–30 + 40–50  → timeline 30s
seek 5  → source 5
seek 15 → source 25
seek 25 → source 45
```

---

## 七、Export

Native 编辑后导出 **一次** FFmpeg：

```
[0:v]trim=start=0:end=10,setpts=PTS-STARTPTS[v0];
[0:a]atrim=start=0:end=10,asetpts=PTS-STARTPTS[a0];
…
[v0][a0][v1][a1]concat=n=2:v=1:a=1[vcat][acat];
[vcat]ass=…[vout]
```

不每段先出 mp4。concat 后音频不能 copy，自动改 AAC。

实测 `0–10 + 20–30`（30.016s 源片）：

| | |
|--|--|
| expected | 20.016s |
| ffprobe | **20.020s** |
| Δ | 4ms |
| file | `tmp/p6-accept/edited-timeline.mp4` (20.8 MB) |

字幕 `compile_ass` 使用 ripple 后的 timeline。Audio 跟视频一段删除。

导出预设仍用 P5.2/P5.3 的 NVENC/HEVC/AV1/CPU，没有第二套导出 UI。

Advanced 路径同样吃 `job.edit_segments`；P0 短片是 identity，走原 composite。

---

## 八、Danmaku + AI

### Parser

标准 `<d p="12.33,1,25,…">笑死</d>` → timestamp + text。128 条测试 XML：count=128，5s 窗聚合出 笑死×40 / 草×28 / 卧槽×22，不把 XML 原文送给模型。

### Token

Two-pass：

1. 本地：弹幕峰、字幕语义（翻车/反杀/笑死…）、5s bucket，Top N
2. LLM：只收候选 ±45s 的 transcript + 弹幕摘要 JSON

5 小时 / 20k 字幕 / 100k 弹幕不会一次 POST。

### 用户 Skill

**找到了，没有重写。**

```
C:\Users\12\.codex\skills\livestream-clip-finder\SKILL.md
C:\Users\12\.codex\skills\light-danmaku-clip-ranker\SKILL.md
```

规则（弹幕峰、笑/草/？？、反转、可独立成片、不要音量）进 system prompt。`bilibili-title-lab` 是标题技能，已排除。

API：Recognition 已配置的 polish endpoint（用户 DeepSeek），没有第二套 Key。

真调用 6 条结构化候选，例如：

| title | in–out |
|-------|--------|
| 翻车瞬间笑死弹幕 | 0.0–7.2s |
| 队友反杀名场面 | 5.0–13.5s |
| 离谱操作卧槽反应 | 15.0–24.0s |
| 主播翻车后收工 | … |
| 开局悬疑铺垫 | … |

选 3 条生成 Edit Sequence，导出 `highlight-reel.mp4` **24.708s**（expected 24.7s）。Ctrl+Z /「返回完整录播」回到 identity。

---

## 九、Changed files

新建：

- `twobyteasr/studio_edit_sequence.py`
- `twobyteasr/studio_sequence_mapper.py`
- `twobyteasr/studio_edit_commands.py`
- `twobyteasr/studio_video_track.py`
- `twobyteasr/studio_danmaku.py`
- `twobyteasr/studio_highlight_analyzer.py`
- `twobyteasr/studio_highlight_ui.py`
- `tests/test_p6_stage.py`
- `scripts/verify_p6_stage.py`
- `scripts/verify_p6_advanced_progress.py`

主要修改：

- `studio_project.py` — `edit_sequence` 字段 + load/save ensure
- `studio_ui.py` — V1 绘制、Q/W 路由、EDL 加载、I/O/M、剪辑助手槽
- `studio_workspace.py` — 顶栏「剪辑助手」+ 第 4 个工具 tab
- `studio_render.py` / `advanced_renderer.py` — concat 一次编码
- `studio_export_ui.py` — 时长与 slices 来自 EditSequence
- `studio_mpv.py` — `load_edl`
- `studio_commands` 体系经 `studio_edit_commands.py` 扩展
- `studio_shortcuts.py` / `i18n.py` / `studio_cue_controller.py` / `studio_project_controller.py`

未改：ASR / MOSS / FireRed / Qwen 推理。

---

## 十、Screenshots

全部 `tmp/p6-accept/`。

| 文件 | 证明 |
|------|------|
| `video-track.png` | V1 在字幕轨上方，默认锁，源文件名 + 时长 |
| `studio-video-track.png` | 真 Studio 整页 |
| `razor-boundaries.png` | 三刀 clip + thumbnail |
| `ripple-qw.png` | ripple 后 timeline 变短，字幕跟着走 |
| `video-lock.png` | 锁定态 |
| `candidate-lane.png` | AI CANDIDATES 独立色条 |
| `highlight-bin.png` / `highlight-assistant-results.png` | 助手 + 候选箱（6/3 条数据已写入控件） |
| `studio-clip-results.png` | 助手 tab + V1 + 候选 lane |
| `edited-timeline.mp4` | 编辑后成片 |
| `highlight-reel.mp4` | 候选生成成片 |
| `advanced-live.mp4` | Remotion 短片 |
| `advanced-live-progress.json` | 阶段事件 |
| `evidence.json` | undo / reopen / ffprobe / XML / AI JSON |
| `danmaku.xml` | 真 XML 输入 |
| `edited.edl` | 调试用 EDL 文本（播放走 edl://） |

---

## 十一、Tests

```
tests/test_p6_stage.py
tests/test_studio_project.py
tests/test_studio_ui.py::test_p203_trim_razor_follow_and_shortcut_registry
tests/test_studio_ui.py::test_project_restores_and_captures_studio_navigation_state
```

`.venv-main`：上述通过。含：旧工程 migration、razor 不碰字幕、Q/W undo、mapper 5/15/25、concat filter 交错 `[v0][a0]…`、3 小时 synthetic 4000 cue paint < 2.5s、Skill 发现。

---

## 十二、ffprobe / Remotion

### Native edited

`0–10s + 20–30.016s` → 20.020s（Δ 4ms）

### Highlight reel

`0–7.2 + 5.0–13.5 + 15.0–24.0` → 24.708s（Δ 8ms）

### Advanced live（6.006s identity，NVENC）

|  | remotion | composite | mux | wall | cache |
|--|----------|-----------|-----|------|-------|
| miss | 18.13s | 1.52s | ~0 | 19.67s | miss |
| hit | 0.00s | 2.30s | ~0 | 2.33s | hit |

Remotion 阶段 6%→14%→46%→65%→100%（自身进度，不是总进度映射）。Encode 与 Remotion 分开。Hit 时 encode 从 4.3% 起，不跳 65%。

---

## 十三、Performance

- 缩略图：clip 中点一帧，disk cache，paint 不解码
- Timeline：viewport culling 原逻辑保留；V1 固定在字幕滚动区之上
- 3h synthetic / 4000 cues / 18 segments：8 次 repaint < 2.5s
- AI：本地筛窗后再请求；本轮 5 local → 6 LLM 候选

---

## 十四、Acceptance matrix

| 项目 | 必须验证 | 状态 |
|------|----------|------|
| Video Track | 真 Studio screenshot | COMPLETED |
| Razor | 真项目 | COMPLETED |
| Q/W | 真 ripple | COMPLETED |
| Video Lock | 视频不变、字幕可改 | COMPLETED（默认锁） |
| Undo/Redo | 一次操作完整恢复 | COMPLETED |
| Project migration | 旧项目可打开 | COMPLETED |
| Save/Reopen | 剪辑保留 | COMPLETED |
| Playback mapping | 真播放 | COMPLETED（edl:// CLI + mapper 单测；headed HWND 未另拍） |
| Export | ffprobe duration | COMPLETED |
| XML parsing | 真 XML | COMPLETED |
| XML aggregation | 统计 | COMPLETED |
| AI Highlight | 真 API | COMPLETED（6 条） |
| Candidate Timeline | screenshot | COMPLETED |
| Highlight Bin | screenshot + 3 accepted | COMPLETED |
| Generate Edit | 真 sequence | COMPLETED |
| Edited export | 真 mp4 | COMPLETED |

---

## 十五、Known Issues

1. mpv **磁盘 `.edl` 文件**无法识别；**`edl://` 协议可用**。播放走协议，文件只当调试产物。
2. 默认视频轨锁定。这是有意的：P6 之前 Q/W 是字幕 trim，老用户肌肉记忆不能丢。解锁 V1 才进入 NLE。
3. 剪辑助手列表在 offscreen 截图里 CJK 对比偏弱；控件 count 已确认 6 候选 / 3 箱。真数据在 `evidence.json`。
4. 生成剪辑按候选箱顺序拼接，源范围允许重叠（本轮 0–7.2 与 5–13.5）。合法，但会重复编码重叠源。P6.1 可加“合并重叠”。
5. headed Studio 里 mpv HWND 的 EDL 播放没有另开窗口录屏；CLI 已验证 demux+EOF。
6. P0-B：识别页运行时拼接句、方案下拉仍可能中英夹杂。未为 i18n 停 P6。
7. Advanced **长片** Remotion 拆时仍缺 9 分钟 live（P5.3 遗留）。本轮只补了短片阶段进度。
8. 不做：多轨、转场、变速、调色、混音、proxy、自动章节、响度爆点、视觉模型通片。

---

## 十六、Remaining / P6.1 候选

- headed EDL 播放截一张 Studio 预览
- 候选重叠合并开关
- 剪辑助手列表对比度
- Advanced 9 分钟 overlay 拆时
- i18n 识别页动态句

P6 主链已闭合。
