# P9B — AI Subtitle Visual / Motion Pipeline 报告

Date: 2026-08-31（深夜，接 P9A-R8 基线）
分支：`feature/subtitle-studio`（工作区延续未提交链）
ASR 主链未触碰；mpv 播放架构未大改（仅 AdvancedLiveCanvas 层管线内部重构）。

---

## 一、"Apply 后字幕只出现 1~2 帧就消失"的真实根因

**结论：不是 opacity/lifetime/local-time 算错**（R3 的 `normalize_motion_graph_to_cue` 之后 motion 语义是正确的）。真凶是 **Advanced 前景生命周期在"进入 AI cue"时的空窗**，由三个时序缺陷叠加：

### 根因 1（主因）：LIVE 兜底被 capability gap 门禁关闭 → 进 cue 空窗 1.6~2.4 秒

`_schedule_advanced_preview` 原逻辑：`live_gaps` 非空（LIVE 渲染器不完全支持该配方的某些能力，如 complex_motion/background/decoration）时**不发布 LIVE 近似帧**，只显示"当前效果需要高保真 renderer"并等待 Fidelity worker。

用户真实日志证据（`%LOCALAPPDATA%\2ByteASR\logs\studio-open.log`，打包 EXE 会话）：
- 23:10:47.327 `ADVANCED_SELECT cue 6 → CACHE_MISS → ASS_FALLBACK_SHOW(reason=preparing) → WORKER_START`——**无 LIVE_READY、无 LIVE_CAPABILITY_GAP**，字幕前景为空；
- 23:10:49.576 `WORKER_PUBLISH → CANVAS_FRAME_SET` —— 从进 cue 到字幕出现 **2.3 秒空窗**；
- 同会话里 native 侧已被 `ASS_ADVANCED_SUPPRESS`（advanced cue 从 ASS 剔除），所以空窗期**没有任何字幕**。

用户体验映射：进 cue 瞬间可能看到上一帧残影/进场帧闪 1~2 帧 → overlay 因 cue 切换被移除 → 空窗数秒 → Fidelity 完成后"又出现"。**"暂停时有时又短暂出现"** = 暂停使 `_fidelity_can_replace_live(paused=True)` 通过 → Fidelity 帧接管前景 → 字幕出现（随后用户又 seek/播放）。

**修复**：production cue 的 LIVE 近似**无条件立即发布**（`_publish_advanced_live`），capability gap 只降级文案为"近似预览·高保真后台准备中"并保留 `LIVE_CAPABILITY_GAP` trace。语义：近似 > 缺失。空窗从秒级降到 ≤1 个 tick（LIVE 发布在 `_schedule_advanced_preview` 内同步执行）。

### 根因 2：Fidelity 接管（暂停时）冻结动画，恢复播放后僵死

`_publish_advanced_frame` 的 Fidelity takeover 用 `set_visual(animate_graph=False)`，原实现会把 `_compiled_scene` 置 None 且 `_layer_images` 清空且**不启动层渲染线程**。恢复播放后 `sync_time` 虽惰性重建 compiled scene，但层图永远为空 → 每帧发布同一张静态 Fidelity 帧 → 动画僵死（用户感知"字幕不动了/像消失"）。

**修复**：`set_visual` 始终编译 scene；层管线提取为 `_start_live_layer_pipeline()`（generation 守卫幂等）；`sync_time` 在"有 tracks 且层图为空"的第一个动 tick 自动重启层管线。Fidelity 静态帧降级为层图就绪前的填充。

### 根因 3：cue 边界 owner 重建闪烁

Apply 提交/跨 cue 时 identity/active-cue 清空 + owner 经 `none` 重建（日志 22:44:23：`style_recipe_commit` → owner `none→advanced_live`，overlay 短暂 False ~0.2-0.6s）。修复 1/2 落地后该窗口缩短到单帧级（LIVE 同步发布），未再观察到 mid-cue 隐形帧。

### 修复后语义保证（deterministic 测试锁定）

新测试 `tests/test_p9b_motion_semantics.py`（5000ms cue，采样 0/16/100/300/800/1500/2500/4000/4800/4999）：
- entrance 完成后（≥300ms）到 4999ms **全程 opacity ≥0.99**（无 exit 时）；
- 有 exit 时只在 exit 区间离场（4000ms 处 ≥0.5、4999ms ≤0.5）；
- 尾部 opacity<0.5 自动识别为 exit，不吞 hold；
- Fidelity 接管后第一个动 tick 必须重建层管线（回归锁定）；
- mid-cue 透明帧（ENTRANCE/HOLD/EXIT 相位）不移除 mpv overlay，仅 AFTER_CUE 移除。

**5/5 通过。**

---

## 二、P9B AI Visual Pipeline 架构（单一 source of truth）

```
AI Provider（视觉导演）
  ├─ ArtDirectionSpec（语义设计意图：family/hierarchy/composition/contrast/motion concept/avoid rules）
  └─ VisualDesignGraph V1（= DesignSpec 的可执行形态：textLayer/panel/decorations/effects/motionGraph）
        │  存储边界：project 只保存 DesignSpec(graph) + MotionGraph + assets reference
        ▼
  CompiledLiveScene.compile(graph, cue_duration_ms)   ← 唯一 cue 绑定点（normalize_motion_graph_to_cue）
        ├── Qt LIVE 渲染器（advanced_live_renderer）  ← 实时预览：进程内 raster，16ms tick 合成，零外部进程
        └── Remotion 渲染器（renderer/src，TSX）      ← Fidelity 预览 + 最终导出：逐帧渲染
```

两个渲染器消费**同一份 graph + 同一 sampler 语义**（Python `CompiledLiveScene.sample` ↔ TSX `sampleGraph`，本轮同步扩展），Card Preview / Studio Live / 暂停 / seek / Export 全部走 `compile_live_scene` 编译——不存在四套状态系统。Remotion/HyperFrames/GSAP **没有**被引入为第二状态系统：实时侧由 Qt raster LIVE 承担（每帧无外部进程，满足性能目标），Remotion 只做逐帧生产渲染。

### 本轮新增的设计词汇（两个渲染器同步实现，语义一致）

| 类别 | 新增 | 用途 |
| --- | --- | --- |
| Panel | `MARKER`（马克笔斜切高亮）、`TAPE`（胶带条）、`PIXEL_FRAME`（8bit 阶梯角框） | 背景不再是矩形 |
| Decoration | `PIXEL_TILES`（像素块 dissolve 网格）、`CROSSHAIR`（HUD 瞄准角）、`INK_SPLAT`（墨迹）、`FLOAT_GLYPHS`（日综漂浮符号 ✦★●） | 装饰围绕文字 |
| Effect | `RGB_SPLIT`（常驻轻微色差，区别于 GLITCH 全套） | 文字自身视觉 |
| Text motion | `tracking`（字距动画，LIVE 按需重绘 text raster；TSX 动态 letterSpacing）、`char_reveal`（0→1 逐字揭示，LIVE 条带裁剪；TSX clipPath） | 文字本身的动效（per-character stagger 由 staggerMs+step keyframes 组合表达） |

### 5 个新视觉方向 golden graph（fallback 与语义基准）

`cyber_hud`（TECH_FRAME+CROSSHAIR+RGB_SPLIT+tracking settle）、`retro_crt`（SCANLINES+RGB_SPLIT+滚动 slice）、`pixel_arcade`（PIXEL_FRAME+PIXEL_TILES+step+char_reveal）、`anime_variety`（MARKER+FLOAT_GLYPHS+弹跳）、`clean_premium`（无 panel+渐变+tracking/char_reveal 克制动效）。连同原有 6 个共 11 个方向，覆盖用户点名的全部 7 类视觉方向。

### AI 生成质量门（既有 + 本轮加强）

- A/B/C 强制角色分工（typography-led / shape-led / FX-led）+ `structural_distance ≥ 2` 成对硬门（R3 已有）；
- system prompt 新增**curated 视觉方向表**（每方向给出 panel/decoration/effect/动效组合范式，禁止一 cue 混全部）；
- **Design Critic**（`score_visual_graph` + `readability_issues`）本轮新增：高能装饰 >3 判"装饰压字"、层总数 >6 判"效果栈过密"、decoration overflow >0.9 判"占屏过大"——不合格走既有 REPAIR 阶段（一次重做）；
- schema 枚举（studio_ai JSON schema + prompt + visual_design_graph frozenset）三处同步，新原语从生成到渲染全链可信。

---

## 三、删除/合并的旧路径

| 项 | 位置 | 说明 |
| --- | --- | --- |
| LIVE capability-gap 抑制分支 | studio_ui `_schedule_advanced_preview`（miss 与 memory_hit 两处） | 行为删除：gap 不再阻止 LIVE 发布 |
| `set_visual` 内 offscreen 同步/线程双份层启动代码 | studio_ui AdvancedLiveCanvas | 合并为 `_start_live_layer_pipeline()` 一份实现（generation 幂等守卫） |
| `ensure_active_subtitle_renderer(reason="live_capability_gap")` 调用 | studio_ui | 随 gap 分支删除（LIVE 已在场，无需补 ensure） |
| frame trace 的 `text`/`panel` 硬编码目标 | studio_ui `_trace_frame_sample` | 改用 graph 真实 layer id（此前日志 text_opacity 恒 1.0 是假象） |

未做整体性重构（遵 R8 原则）；`_legacy_motion_tracks`（StyleRecipe→graph 桥）仍在生产兼容路径上使用，保留。

---

## 四、验证矩阵

### 自动测试（.venv-main，分文件跑）
- 新增 `tests/test_p9b_motion_semantics.py` **5/5 ✓**
- 回归：test_studio_ui 75 ✓ / test_studio_ai+service_layer+commands ✓ / test_p9a_r4 5 ✓ / test_studio_project 21 ✓ / test_studio_mpv 20 ✓ / test_effect_dsl 8 ✓ / test_ui_motion 21 ✓ / test_studio_review+release_readiness 21+16 ✓ / test_studio_render+secondary_theme+service_layer 37 ✓
- renderer TSX `tsc --noEmit` ✓

### headed 真实链路（真实窗口 + 真实 mpv + 真实播放，r31_speech.mp4）
三轮复现/验证：
1. **真实 Provider 图**（trace 落盘的真实 DeepSeek 输出：`text_main.opacity RESET` + entrance/exit 在文字层）：Apply（`_apply_style_recipe` 生产路径）→ 播放整条 cue → ADVANCED_FRAME_TRACE 全程 HOLD `overlay_present=True`（local 444ms→4717ms 连续）→ AFTER_CUE 才移除；
2. **Pause/Seek/Resume**：暂停 mid-cue（3700ms canvas+overlay 在）→ seek 5600ms（near-end，canvas+overlay 在）→ resume 播出 cue；全程唯一 mid-cue 隐形帧是 **seek 后首帧**（owner 重建单帧，下帧恢复）；
3. **Cyber HUD 新方向图**（含 tracking/char_reveal/RGB_SPLIT）：同样全程 HOLD 可见，EXIT 区间 4869/4975ms 仍在、cue 结束移除。

修复前的同一 harness 在用户日志对应的场景（remotion-routed 配方 + cache miss）会出现秒级空窗；修复后 `_publish_advanced_live` 同步执行，空窗消除。

### Export E2E（生产渲染链，Cyber HUD 新原语）
`AdvancedRendererBackend.render` 全流程：Remotion prores-4444 overlay（进度 0→100%）→ ffmpeg 合成 → **8.0s / H.264 1920×1080 60fps / AAC / 8.2MB**，ffprobe 通过、`ffmpeg -v error -f null -` 全量解码 exit 0。
**字幕真实存在于成片**：cue 前 0.5s 帧 HUD 青色像素=0；cue 内 2.0/3.5/5.9s 帧 HUD 青色像素=550/566/720（TECH_FRAME+CROSSHAIR+RGB_SPLIT 均有贡献），底部字幕带 diff 持续存在。产物在 `tmp/p9b-export/`（验证后可清理）。

---

## 五、尚未真人验证 / 遗留

1. **Provider 真人生成**：本轮 prompt 扩展（新原语/视觉方向/tracking/char_reveal 指引）未经真实凭证的 DeepSeek/Antigravity 生成验证（沙箱无凭证）；Provider 输出旧图（无新原语）完全兼容。
2. **打包 EXE 未重建**：用户当前 EXE（P9A-R7, 21:23 构建）不含本轮修复；需重建后真人 Gate（重点复测：播放进入 AI cue 不再空窗、暂停→恢复动画不僵死）。
3. Remotion 端 `PIXEL_FRAME` 用角块渐变近似 8bit 阶梯（Qt 端为阶梯块），视觉略有差异，语义一致；可在后续轮统一。
4. `staggerMs` 的 per-character 全真 stagger（每字符独立变换）未做逐字拆层（成本高）；`char_reveal`+step 已给出等价的逐字节奏。旧 `ASS_FALLBACK_SHOW reason=preparing` 事件在当前源码与 dist 源码均不存在来源（疑为 21:23 构建后源码演进），不影响本轮结论。
5. 多 AI cue 连播的 prefetch 命中率未量化（机制已有 `_upcoming_advanced_cue_ids`）。

## 六、修复文件清单

- `twobyteasr/studio_ui.py` — LIVE 无条件发布、层管线提取与恢复、trace 目标修正
- `twobyteasr/visual_design_graph.py` — 新原语/属性枚举、RGB_SPLIT 采样、Critic 扩展、5 新 golden 图
- `twobyteasr/advanced_live_renderer.py` — 新 panel/decoration 绘制、char_reveal/tracking、RGB_SPLIT 合成、LiveLayerImages 带 snapshot
- `twobyteasr/studio_ai.py` — prompt/JSON-schema 枚举同步、视觉方向表、text-level motion 指引
- `renderer/src/components/VisualDesignGraphSubtitle.tsx` — 同步全部新原语与 text motion
- `tests/test_p9b_motion_semantics.py` — 新增确定性语义回归
