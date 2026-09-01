# P7.2 - Long-media / Timeline / ASR + Progressive Visual Runtime

## 1. Final decision

P7.2 的 production implementation 已落地，核心 Timeline、Gradient residency、progressive media、incremental ASR 和 P7.1 interaction regression 均有新鲜运行证据。但本报告不声明 P7.2 COMPLETE。

```text
P7.2 IMPLEMENTED
FORMAL HEADED / REAL-MEDIA RUNTIME VERIFIED FOR THE RECORDED SCOPE
P7.2 COMPLETE NOT DECLARED
REAL USER CLICK NOT VERIFIED
1H / 2H REAL-MODEL ASR NOT VERIFIED
PROJECT SHELL / USABLE LATENCY TARGET NOT MET
```

原因不是代码或核心 headed matrix 失败，而是以下边界仍然真实存在：

1. 6h / 10k cues / 1k mixed 项目的 shell construct 为 `2457.485 ms`，project usable 为 `2969.286 ms`，没有达到 `<300 ms / <800 ms` 目标。
2. 真实 SenseVoice 只完成 10 分钟全量和 2 分钟 cancel/resume；1h、2h 只完成结构性 decode/chunk/resume 验证。
3. 自动 QTest/headed 不是用户本人点击；所有新鲜结果都记录 `real_user_click=false`。
4. 8 秒真实媒体验证了 proxy 成功路径和 waveform cancel；2-6h proxy 生成/取消/切换尚未做真实长媒体 acceptance。

### Evidence tiers

| Tier | 本轮证据 |
|---|---|
| SOURCE VERIFIED | P7.2 production modules、Studio integration、pipeline/UI CueDelta route |
| TESTED | `tests/test_p72_long_media_runtime.py`: `14 passed` |
| FORMAL HEADED VERIFIED | 6h Timeline、Gradient production `MainWindow` + `PrintWindow+Qt-overlay` |
| REAL MEDIA / REAL MODEL | 9.27 GB FLV 的 10 分钟 SenseVoice、2 分钟 cancel/resume；8 秒真实媒体 ffprobe/proxy/waveform |
| REAL USER CLICK | `NOT VERIFIED` |

---

## 2. Architecture

### 2.1 Timeline indexes and LOD

`TemporalIntervalIndex` 使用 start-sorted intervals 和 prefix-max end，`EditSequenceRuntime` 分别持有 segment、candidate、marker index。paint 和 hit-test 只查询 viewport 加 2% overscan，不再遍历整个 long project。

长 overview 具有三层退化路径：

```text
ordinary blocks + labels + thumbnails
  -> narrow pixel spans
  -> density / occupied-pixel aggregation
```

selected segment/cue、critical marker 和 playhead 仍单独绘制。非线性 waveform 也只读取 visible segments。

### 2.2 MediaService

`MediaService` 提供一次 ffprobe、多消费者复用的 immutable `MediaMetadataSnapshot`：duration、stream presence、codec、resolution、fps、video/audio timebase、sample rate、channels、rotation 和 source fingerprint。

Proxy 采用：

```text
original immediately usable
  -> background ProxyJob
  -> temporary output
  -> duration / stream / fps validation
  -> atomic publish + READY manifest
  -> caller may switch safely
```

同一 identity 的 in-process proxy request 返回同一个 job；cancel 会 kill 当前 FFmpeg 并写入 `CANCELLED` manifest。

### 2.3 Runtime cache

`CacheIdentity` 统一 namespace/schema/source/settings/model/renderer/resolution/range identity。`RuntimeCacheManager` 提供：

- memory LRU 和 disk artifact budget；
- active pin / project pin；
- one producer per key 的 in-flight registry；
- wait-existing subscriber；
- hit/miss/memory-hit/disk-hit/generate/wait-existing/evict/prefetch/cancel/stale-drop telemetry。

Artifact format 仍由 media、waveform、ASR、Advanced preview 各自拥有，没有强行塞入单一数据库。

### 2.4 ResourceGovernor

中央 governor 认识 PLAYBACK、DRAGGING、ASR、PROXY、WAVEFORM、ADVANCED_PREVIEW、EXPORT 和 AI。播放/拖动时，proxy、waveform refinement、AI 和 background fidelity cooperative yield；active Advanced LIVE 不受 fidelity worker 冷启动约束。默认 background concurrency 为 2。

### 2.5 Incremental and resumable ASR

`IncrementalASRPipeline` 使用 bounded one-slot decode-ahead：

```text
FFmpeg chunk N+1 decode
  ||
ASR chunk N
  -> immutable CueDelta(provisional)
  -> run event observer
  -> Qt GUI thread apply_recognition_cue_delta()
  -> final CueDelta invalidates/replaces provisional cues
```

Manifest identity 包含 source size/mtime、backend/model revision、settings、duration、chunk size 和 overlap。COMPLETE chunk 在 cancel/restart 后直接复用；PENDING/FAILED/CANCELLED chunk 重做。Cue IDs 由 manifest key + chunk index + row index 稳定生成。

### 2.6 Advanced preview lifecycle

Advanced route 现在区分：

```text
NOT_READY -> LIVE -> FIDELITY / CACHED_FIDELITY
```

`AdvancedPreviewIdentity` 将 static glyph identity 与 motion frame identity 分离。Motion None 的静态 Gradient 不再包含 playhead、selection、hover、viewport 或 autosave generation；animated frame 才量化真实 motion time。

进入 cue 时，Studio 从 canonical `VisualCueSnapshot` 同步生成 Qt raster LIVE pixels，随后才让 Remotion Fidelity 在 serial latest-pending worker 中运行。Foreground、prefetch 和 re-entry 使用相同 runtime in-flight key，避免同一帧重复生产。

---

## 3. Gradient root cause and measured timeline

### 3.1 为什么第一次可能先错很久

旧语义把“正确 Advanced 外观”绑定到 Remotion Fidelity still：Native solid fallback 先拥有画面，随后等待 debounce、serial worker、Node/Chrome cold start、render、publish 和 overlay ownership 切换。如果先前 Fidelity job 占据同一 serial route，当前 cue 只能继续显示错误的 solid fallback。

本轮没有复现用户所述的精确“一分钟”，因此不能把 60 秒归因给一个已测 caller。能够确认的是旧路径允许 correctness 等待 expensive Fidelity，而本轮 cold Fidelity 仍实测需要 `3197.845 ms`；这一架构足以造成秒级错误外观，队列积压可进一步放大。精确 60 秒仍是 `NOT REPRODUCED / NOT ATTRIBUTED`。

### 3.2 为什么回来会重新看到纯色

离开 cue 时 Advanced canvas 会隐藏，旧路径在 re-entry 重新经历 fallback/preparing/ready ownership。24-frame memory LRU miss 后还要从 disk 或重新 Remotion render；Native fallback 因此可以在正确 frame publish 前重新出现。

P7.2 不再等待这个恢复链。只要 canonical snapshot 存在，LIVE 会立即重新生成正确 Gradient；memory/disk Fidelity 命中只决定后续覆盖速度，不决定第一眼是否正确。

### 3.3 为什么离开越久可能越慢

用户反馈与 memory-frame eviction、disk-only restore、renderer idle/cold state 和 background queue depth 的组合一致，但旧版本没有一份可把“离开时间”单独映射到某个 caller 的 trace。因此该相关性保留为历史真人观察，不伪造单一根因。

修复后的 1/10/60/300 秒矩阵显示 latency 不再随离开时间扩大到秒级：所有 correct visual 都在 25-33 ms。

### 3.4 Cold activation timeline

来源：`tmp/p72/gradient-residency/runtime-result.json`。

| Event | T0 后时间 |
|---|---:|
| `ADVANCED_SELECT` | 1.592 ms |
| `SNAPSHOT_CREATED` | 10.978 ms |
| `LIVE_READY` | 15.485 ms |
| first correct Gradient composite | 78.556 ms |
| `WORKER_START` | 20.175 ms |
| `WORKER_FINISH` | 3129.845 ms |
| `WORKER_PUBLISH` | 3182.213 ms |
| `CANVAS_FRAME_SET` | 3195.379 ms |
| Fidelity visible | 3197.845 ms |

结论：correctness 在 78.556 ms 到达，Fidelity 仍可花约 3.2 秒，但已不再控制画面是否正确。cold-active、50 ms、100 ms、500 ms 四张 app-owned composite 的 blue/yellow/opaque pixel checks 全部为真。

---

## 4. Timeline benchmark

### 4.1 Before / after

P7 audit 的最近 baseline 是 synthetic QWidget canvas，6h / 2,160 cues + 各 360 segments/candidates/markers，paint p95 `139.836 ms`，sequence read `150.734-184.301 ms`。它排除了 mpv、waveform I/O、thumbnails 和完整 Studio refresh。

P7.2 after 是更重的 6h / 10,000 cues + 1,000 mixed overlays，在 production `MainWindow` headed path 中测得：

| View | Paint p50 | Paint p95 | Seek feedback p95 | Result |
|---|---:|---:|---:|---|
| 6h overview | 17.842 ms | 25.032 ms | 21.124 ms | PASS |
| 30s zoom | 6.443 ms | 7.963 ms | 15.394 ms | PASS |

After fixture 含 334 segments、333 candidates、333 markers。30s viewport 的 visible temporal-index query 为 `0.016 ms`。

这不是严格同代码同 harness A/B，不能把 `139.836 -> 25.032 ms` 当成纯优化倍率；它是最近 baseline 与最终更重 headed workload 的方向性对照。正式 gate 的结论只基于 after：paint p95 `<33 ms`、seek first feedback `<50 ms` 均 PASS。

### 4.2 Project shell/open

| Metric | Measured | Target | Result |
|---|---:|---:|---|
| shell construct | 2457.485 ms | <300 ms | FAIL |
| project open usable | 2969.286 ms | <800 ms | FAIL |

昂贵 waveform/proxy/ASR 不再是 Timeline 可操作的 prerequisite，但 eager QWidget shell 和 project-open fan-out 仍未达到 P7.1/P7.2 product budget。

---

## 5. Gradient residency benchmark

来源：production `MainWindow`、Windows QPA、real mpv、app-owned `PrintWindow+Qt-overlay`。

| Case | Correct visual | Residency | Worker/pending | Gate |
|---|---:|---|---|---|
| cold first enter | 78.556 ms | LIVE first, then FIDELITY | Fidelity background | PASS <100 ms |
| re-entry after 1s | 25.597 ms | CACHED_FIDELITY | false / false | PASS <50 ms |
| re-entry after 10s | 25.024 ms | CACHED_FIDELITY | false / false | PASS <50 ms |
| re-entry after 60s | 29.678 ms | CACHED_FIDELITY | false / false | PASS <50 ms |
| re-entry after 300s | 32.097 ms | CACHED_FIDELITY | false / false | PASS <50 ms |
| A/B repeat seek x20 | p95 28.798 ms, max 31.857 ms | cached/live | no buildup | PASS |

Runtime cache recorded one Fidelity `generate`; artifact registry ended with one 36,641-byte frame and zero in-flight work。结果记录 `pass=true`、`remaining_child_pids=[]`、`no_remaining_children=true`、`real_user_click=false`。

---

## 6. Media preparation

来源：`tmp/p72/media-runtime/run-1787674778-54300/runtime-result.json`，真实 8 秒 H.264/AAC fixture。

### Metadata

| Path | Time | Result |
|---|---:|---|
| cold shared ffprobe | 38.928 ms | snapshot generated |
| warm lookup | 0.354 ms | same snapshot object |

Snapshot 正确记录 8,000 ms、640x360、30 fps、H.264/AAC、video `1/15360`、audio `1/48000`、48 kHz mono 和 rotation 0。

### Proxy

- 生成并验证：`245.204 ms`。
- READY manifest 已持久化，duration delta `0 ms`、fps delta `0`、streams match。
- 输出由 partial file 原子替换，只有 validation 后才 `switch_ready=true`。
- 成功路径 PASS；真实 2-6h cancel/switch `NOT VERIFIED`。

### Waveform

| Stage | Ready time |
|---|---:|
| coarse, 16 frames | 55.834 ms |
| full, 500 frames | 142.540 ms |
| warm full cache | 0.979 ms |

独立 cancel run 在 coarse publish 后停止 refinement，`cancelled_after_coarse=true`；Studio 线程不会要求 full waveform 完成后才显示 timeline。

---

## 7. ASR

来源：`tmp/p72/asr-runtime/latest-result.json`，9,273,779,557-byte FLV。

### 7.1 Real SenseVoice - 10 minutes

| Metric | Result |
|---|---:|
| media duration | 600 s |
| wall time | 19.701 s |
| RTF | 0.0328 |
| audio throughput | 30.456x |
| first useful cue | 14,319.818 ms |
| cues / chunks | 13 / 14 |
| decode queue depth max | 1 |
| decode/ASR overlap pairs | 13 |
| full resume | 10.205 ms, 14/14 reused |

第一 chunk 的 cold model path 约 13.7 秒，之后 chunks 约 0.37-0.48 秒。架构已经做到“首 cue 不等待 10 分钟 whole-file completion”，但 14.32 秒仍是普通用户可感知的首条等待，不应写成 instant。

GPU sampler 记录 SM p50/p95/max `50% / 87% / 92%`，framebuffer max `15,586 MB`。Persistent model session 记录 SenseVoice cold load 1 次、warm reuse 16 次。

### 7.2 Cancel / resume

| Metric | Result |
|---|---:|
| cancel request -> settled | 203.166 ms |
| completed before cancel | 1 chunk |
| resume reused/generated | 1 / 2 chunks |
| resume wall time | 0.907 s |

### 7.3 Long-media structural evidence

| Scope | Chunks | Structural wall | Decode throughput | Resume reuse |
|---|---:|---:|---:|---:|
| 1h | 81 | 9.428 s | 381.832x | 81/81 |
| 2h | 162 | 18.276 s | 393.954x | 162/162 |

这些 run 证明 bounded decode、manifest persistence、chunk identity 和 resume reuse，不证明 1h/2h 的真实模型准确率、RTF、GPU lifetime 或 time-to-first-cue。两项保持 `NOT VERIFIED`；6h real/structural ASR 也未运行。

---

## 8. Cache telemetry and correctness

| Surface | Key telemetry |
|---|---|
| Media metadata | miss 1, generate 1, hit 2, memory_hit 2 |
| Gradient Fidelity | generate 1, artifact 1, in-flight 0 |
| ASR | generate 17, hit 15, disk_hit 1; full 10m resume 14/14 reused |
| Proxy | duplicate active identity returns same `ProxyJob` |
| Runtime cache test | six callers -> one producer + five wait-existing |

Focused tests verify：

- source size/mtime change invalidates file identity；
- model revision、settings、renderer version、resolution change identity；
- static Gradient request ignores runtime cue ID、playhead and non-pixel metadata；
- memory LRU evicts disposable entries but retains active pin；
- disk budget does not delete project-pinned artifact；
- empty COMPLETE ASR chunk is reusable；
- immutable CueDelta recursively freezes nested evidence。

Font family is part of `VisualCueSnapshot.pixel_hash()` and therefore part of Advanced request identity。DPI participates in LIVE raster key；Fidelity identity uses requested resolution。未单独运行 OS DPI-change headed matrix，因此跨显示器 DPI transition 保持 `NOT VERIFIED`。

---

## 9. P7.1 regression matrix

三组 profiler 均为 production visible `MainWindow`、real bundled mpv、9.27 GB FLV、low-perturbation mode。每组 198 actions，0 errors，`real_user_click=false`。

### 9.1 Core gates

| Run | Razor first / quiet max | Undo first / quiet max | Redo first / quiet max | Result |
|---|---:|---:|---:|---|
| normal / 3 cues | 18.090 / 97.677 ms | 14.687 / 70.868 ms | 16.013 / 71.515 ms | PASS |
| dense overview / 10k | 29.313 / 159.387 ms | 23.816 / 84.158 ms | 23.950 / 82.506 ms | PASS |
| dense zoom30 / 10k | 25.646 / 101.582 ms | 23.535 / 83.099 ms | 25.061 / 84.478 ms | PASS |

所有 core first p95 `<50 ms`、quiet max `<250 ms`。三组 action phase 的 UI-thread mpv IPC 都是 `0`；唯一 UI-blocking mpv record 是 startup `loadfile`，动作期 IPC 全在 `studio-mpv-actor`。

### 9.2 Drag / Seek / Select first feedback p95

| Run | Drag | Seek | Select |
|---|---:|---:|---:|
| normal | 4.713 ms | 3.640 ms | 24.031 ms |
| dense overview | 9.673 ms | 6.802 ms | 13.705 ms |
| dense zoom30 | 9.849 ms | 6.278 ms | 14.463 ms |

Dense overview r4 的 Select 30/30 均正确，max settle `228.510 ms`。较早一次 overview run 曾在真实 difficult-seek FLV 的 Select #17 等待 exact mpv seek 超过默认 6 秒；最终 r4 未复现该尾部。不能为了 benchmark 将 subtitle-review seek 改为 keyframe-only。

### 9.3 Style first feedback p95

| Run | Preset | Fill | Stroke | Gradient | Shadow |
|---|---:|---:|---:|---:|---:|
| normal | 14.428 | 11.130 | 11.717 | 17.296 | 22.935 |
| dense overview | 62.154 | 56.627 | 67.570 | 59.916 | 65.719 |
| dense zoom30 | 58.818 | 55.367 | 55.910 | 64.500 | 66.947 |

Normal path PASS。Dense strict `<50 ms` style gate 仍 FAIL/PARTIAL，范围约高出 5-18 ms。Overview Fill #4 还出现一次 visual/quiet `1206.362/1284.266 ms` process tail；它没有变成 UI-thread mpv IPC，但属于真实余尾，不能隐藏。

### 9.4 Broad regression

| Check | Result |
|---|---|
| P7.2 focused suite | `14 passed` |
| broad retained suite | `196 passed, 3 failed, 31 warnings` |
| baseline failures | 2 x `test_studio_review.py`, 1 x `test_studio_secondary_theme.py` |
| renderer TypeScript | `tsc --noEmit`: PASS |
| targeted Python syntax | `py_compile`: PASS |
| `git diff --check` | PASS, existing CRLF warnings only |
| P7.2 helper children | Runtime JSON: no remaining children |

三个 broad failures 与 P7.2 baseline 相同，没有改写 stale assertion 以制造全绿结果。

---

## 10. Final acceptance matrix

| Surface | Result | Evidence boundary |
|---|---|---|
| 6h / 10k + 1k Timeline paint | PASS | formal headed |
| overview/zoom seek feedback | PASS | formal headed |
| clip/candidate/marker viewport index + LOD | PASS | source + focused + headed |
| Gradient cold correct <100 ms | PASS | headed composite pixels |
| Gradient re-entry 1/10/60/300s <50 ms | PASS | headed composite pixels |
| Fidelity cold state independent of correctness | PASS | LIVE 78.556 ms vs Fidelity 3197.845 ms |
| Advanced same-key in-flight dedupe | PASS | focused test + runtime telemetry |
| Shared metadata | PASS | real ffprobe cold/warm |
| Progressive waveform + cancel | PASS | real media runtime |
| Proxy successful build/validation/switch contract | PASS | real 8s media runtime |
| 2-6h proxy cancel/switch | NOT VERIFIED | no real long-media run |
| Incremental CueDelta reaches Studio GUI thread | PASS | source + event route |
| 10m real SenseVoice | PASS for recorded run | real model/runtime |
| ASR cancel/resume/reuse | PASS for recorded run | real model/runtime |
| 1h/2h bounded chunk/resume | PASS structural only | no real model |
| 1h real-model ASR | NOT VERIFIED | not run |
| 2h real-model ASR | NOT VERIFIED | not run |
| 6h ASR | NOT VERIFIED | not run |
| project shell <300 ms / usable <800 ms | FAIL | 2457.485 / 2969.286 ms |
| P7.1 Razor/Undo/Redo/mpv gates | PASS | three formal profiler runs |
| dense strict style first <50 ms | FAIL/PARTIAL | table above |
| autosave/reopen/project schema | PASS | focused/broad retained suites |
| real user click | NOT VERIFIED | automated/headed only |

---

## 11. Remaining real bottlenecks

1. **Eager Studio shell/project-open fan-out**：6h fixture 仍需约 2.46/2.97 秒，远高于目标；progressive asset architecture 已建立，但 shell 本身尚未 progressive/lazy 到预算内。
2. **Cold first ASR cue**：10 分钟 SenseVoice 首条约 14.32 秒，主要由第一 chunk cold model/recognition 决定；后续 chunk 已进入约 0.4-0.5 秒节奏。
3. **Dense style first paint**：Preset/Fill/Stroke/Gradient/Shadow 在两个 dense viewport 均略超 50 ms；Overview Fill 还有一次 1.28 秒 process tail。
4. **Difficult-FLV exact seek tail**：一次较早 overview Select 在 exact seek 后超过 6 秒才 settle，最终 r4 未复现；需要 mpv seek-state/codec evidence，而不是直接牺牲 subtitle-review 精确度。
5. **Long-real-workload coverage**：1h/2h real-model ASR、2-6h proxy cancel/switch、6h ASR 和跨显示器 DPI transition 未验证。
6. **Manual acceptance**：Gradient 原始真人症状的精确 60 秒未复现；修复后有正式 headed pixel evidence，但用户本人 click/seek/visual confirmation 仍未完成。

---

## 12. Evidence inventory

- `tmp/p72/timeline-benchmark/runtime-result.json`
- `tmp/p72/gradient-residency/runtime-result.json`
- `tmp/p72/media-runtime/run-1787674778-54300/runtime-result.json`
- `tmp/p72/asr-runtime/latest-result.json`
- `tmp/p72/p71-regression/normal/profile-result.json`
- `tmp/p72/p71-regression/dense-overview-r4/profile-result.json`
- `tmp/p72/p71-regression/dense-zoom30-r4/profile-result.json`
- `tmp/p7-audit/timeline-scale-result.json`

Worktree 中原有 tracked/untracked 改动均保留。没有使用 reset、checkout、clean、stash、bulk format、commit，也没有删除 runtime evidence。
