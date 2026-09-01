# P9A-R2 模型交接包

> **当前状态：PAUSED / NOT COMPLETE / NOT READY FOR P9B**  
> 交接时间：2026-08-30（Asia/Shanghai）  
> 工作区：`C:\Users\12\Desktop\2ByteASR`  
> 分支：`feature/subtitle-studio`  
> HEAD：`a52020134bdbd54a86c00e320137e4f285c98a8a`

## 1. 给下一个模型的第一句话

继续 P9A-R2，不要进入 P9B。当前已经有一个可运行的 P9A-R2 packaged EXE 和完整 headed 审计结果，但总 Gate 仍为失败；不要沿用任何“已完成”的口头结论。先修复本文列出的 3 个 P0，再重新构建并从 `dist\2ByteASR\2ByteASR.exe` 跑完整 packaged headed audit。

工作树非常脏，包含用户和历次阶段的大量未提交修改、报告、截图和新增文件。**禁止 reset、checkout、clean 或批量删除；只改与 P9A-R2 直接相关的文件。**

## 2. 范围护栏

- 不进入 P9B。
- 不重新设计已经正确的 Shadow UI。
- 不大范围重构 Studio。
- 不修改 ASR Runtime 主流程。
- Provider、Audio project lifecycle、Shadow runtime binding、responsive density polish 是本轮唯一范围。
- 最终只能以真实 `dist\2ByteASR\2ByteASR.exe` 的 headed 用户路径为准。

## 3. 当前 packaged 构建身份

| 项目 | 当前值 |
|---|---|
| Build ID | `P9A-R2 2026-08-30 03:04:27 UTC git a520201+` |
| EXE | `C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\2ByteASR.exe` |
| Build time | `2026-08-30T03:04:27Z` |
| Source SHA-256 | `b81663a987ea67383d91bc2a18ca68d59a415eb6c31409c10c1f584194c61226` |
| Frozen | `true` |
| Packaged tree | 14,358 files / 1,256,174,034 bytes（约 1.17 GiB） |

重要：这个 EXE **不是最终候选**。构建完成之后，`twobyteasr/art_direction.py` 又加入了 impact/static 方向修复，因此当前源码与 EXE 已不一致。该补丁尚未编译、测试、回放真实 DeepSeek 响应，也尚未重新打包。

构建元数据：`build\2byteasr_build.json`。

## 4. 已完成的实现

### 4.1 Provider 单一事实源

- `twobyteasr/provider_registry.py`
  - 建立共享 `ProviderRegistry` / `ProviderSelection` / request state。
  - 统一状态包含：`UNCONFIGURED`、`AUTH_READY`、`SESSION_READY`、`REQUESTING`、`RESPONSE_RECEIVED`、`PARSE_OK`、`SCHEMA_OK`、`QUALITY_OK`、`SUCCESS`，以及 AUTH/SPAWN/TRANSPORT/TIMEOUT/MODEL/PARSE/SCHEMA/QUALITY 失败态。
- `twobyteasr/llm_config.py`
  - Secret 解析顺序已改为：DPAPI saved credential → environment variable → current input。
- `twobyteasr/ui.py`、`twobyteasr/studio_ui.py`、`twobyteasr/studio_ai.py`
  - Home 与 Studio 使用同一 registry/config source；Studio 是 consumer，不再拥有第二套 Secret。
  - Provider 切换后 model list 与同一 provider registry 绑定。
- `twobyteasr/ai_providers.py`
  - CLI trace 已记录 executable、resolved path、cwd、HOME、USERPROFILE、LOCALAPPDATA、PATH 摘要、session probe、脱敏 command、exit code、stdout/stderr size。
  - timeout/cancel 分支也会落 trace。
- `OpenAICompatibleProvider.validate()` 已是真实最小请求，并带 8 分钟 readiness cache。

### 4.2 Audio project lifecycle

- `twobyteasr/audio_engine.py`
  - Persistent audio actor；用 `session_generation` 拒绝旧请求和旧遥测。
  - `unload()` 代替每项目销毁线程。
- `twobyteasr/studio_session.py`
  - session generation、close reason 和 project close 语义。
- `twobyteasr/studio_mpv.py`
  - `unload_project_media()` 保留唯一 mpv actor，但清除 project media/clock mapping，并替换 PlaybackClock。
- `twobyteasr/studio_ui.py`
  - `_close_project_session()` 成为统一边界：取消 worker/timer、清 project ownership、先卸载 video，再用 audio unload 作最后 generation fence。

### 4.3 Shadow runtime binding

- opacity / angle / distance / blur / spread 已分离。
- angle/distance 独立映射到 `offset_x/offset_y`；blur 不再串到 distance。
- rich shadow 字段已进入 StyleRecipe / VisualGraph，并根据需要走 Remotion/live graph。
- 隐藏 X/Y 控件改为两位小数，极坐标 distance=12 不再被整数舍入成 11。
- 第二轮 packaged audit 的 Shadow 全部 PASS。

### 4.4 UI / responsive polish

- Studio CTA 使用短中文：`测试连接`、`本地备选`、`应用`、`保存样式`、`清除`，窄面板为两行。
- READY 为小型 `● Session Ready` badge。
- 工具栏 icon visual 26 logical px、hit target 44、完整 tooltips、窄宽 icon-only fit。
- Home 模型名 28px、role 18px、icon 56px，并加入描述。
- “通用内容 + 本批字幕词库”已合并为“内容与术语”。
- input/control surface 与 panel 背景已有清晰层级。
- 第二轮 packaged audit 的 Tabs/UI 全部 PASS。

## 5. 已有测试证据

最后一轮已知绿色回归（发生在最新 `art_direction.py` 补丁之前）：

- Provider/audio core：66 passed。
- UI/IA：28 passed（其中 P9A-R2 build-id 断言已更新）。
- 综合关键回归：**89 passed in 16.28s**，包含：
  - `tests/test_p9a_r2_final_user_gate.py`
  - `tests/test_p73c_runtime_stability.py`
  - `tests/test_p74_provider_discovery.py`
  - `tests/test_p8c_r2_state_audio_provider.py`
  - `tests/test_p8c_r3_provider_profiles.py`
  - `tests/test_p8c_r4_review.py`
  - `tests/test_p8b_art_direction.py`
  - `tests/test_p8c_production_integration.py`
  - `tests/test_studio_style_controller.py`
- 新增 shadow graph/polar 回归 `test_shadow_inspector_preserves_polar_distance_and_materializes_live_graph` 已通过。
- 第一轮 DeepSeek 真实响应在本地修复器回放后，两个返回的三变体集合均得到 `[(3, [True, True, True]), (3, [True, True, True])]`。

注意：最新 `art_direction.py` 补丁之后还没有重新运行 pycompile 或上述测试，因此当前源码不能称为 green。

## 6. 第二轮真实 packaged headed audit

审计结果：`tmp\p9a-r2\runtime\runtime-result.json`  
进度：`tmp\p9a-r2\runtime\runtime-progress.json`  
执行时间：2026-08-30 11:06–11:14，约 458.7 秒  
执行进程：真实 frozen `dist\2ByteASR\2ByteASR.exe`  
总结果：`accepted=false`

| Gate | 结果 | 说明 |
|---|---:|---|
| identity | PASS | round/build/frozen identity 都正确 |
| tabs | PASS | 全标签存在、窄宽不裁切、tooltips 完整 |
| provider_r2 | FAIL | 审计 harness 字段错误；底层 DeepSeek schema fail、Antigravity generate timeout |
| shadow_r2 | PASS | 5 字段独立，distance 保持 12，graph 一致 |
| lifecycle_r2 | FAIL | 40 次 close 都 SILENT，但 worker 遥测仍保留旧 `source_path` |
| ui_r2 | PASS | Home 密度、合并区块、图标、tooltip、控件对比均通过 |

截图：

- `tmp\p9a-r2\runtime\screenshots\p9a_r2_home_1700x980.png`
- `tmp\p9a-r2\runtime\screenshots\p9a_r2_studio_controls.png`
- `tmp\p9a-r2\runtime\screenshots\p9a_r2_shadow_controls.png`

### 6.1 Audio 实测明细

- 20 个完整 Audio A → Home → Video B → Home → Audio A 循环。
- 40 个 close boundary，41 次 playback sample。
- 每次 open seek 3 次并播放约 3.3 秒。
- 0.5 秒循环：未发现。
- playhead freeze：未发现。
- PCM decoded/consumed：PASS。
- session generation：推进到 40。
- mpv object：1。
- audio engine：1。
- audio thread：1。
- Windows sink 最大值：1。
- 40/40 close 的 ffmpeg count 为 0。
- active timer 最大值：0。
- 40/40 close 的 state 为 `SILENT`。
- 40/40 close 的 `source_path` 仍是旧项目路径，因此唯一 lifecycle check `old_sources_silent` 为 false。

这说明用户原始的卡顿/0.5 秒循环/冻结/进程增长已经在此构建中没有复现，但 project unload 的 worker-side telemetry/state 清理还不完整，必须修正后再判定 lifecycle Gate PASS。

### 6.2 Shadow 实测明细

- opacity = 0.5。
- angle/distance 映射得到 offset_x=8.49、offset_y=8.49。
- distance 在 blur 多次变化后始终为 `[12.0, 12.0, 12.0, 12.0]`。
- blur = 40.0。
- spread = 4.0。
- StyleRecipe、graph shadow、normalized graph shadow 完全一致。
- 所有 shadow checks PASS。

### 6.3 UI 实测明细

- model font sizes：28 / 28 / 28。
- role font sizes：18 / 18 / 18。
- icon sizes：56 / 56 / 56。
- tool icons：26。
- merged content/glossary：PASS。
- short actions / unclipped：PASS。
- tooltips / narrow tabs：PASS。
- input surface distinct：PASS。

## 7. Provider 真实证据

### 7.1 DeepSeek

Trace：`C:\Users\12\AppData\Local\2ByteASR\logs\ai_design\design-20260830-110712-038000.json`

- Provider：`deepseek`。
- Model：`deepseek-v4-flash`。
- Credential source：`Windows DPAPI / API__deepseek__api.deepseek.com`。
- 不需要再次输入 API Key；DPAPI 优先级路径已在真实 EXE 中生效。
- 真实 request 已进入 `REQUESTING`，两次都收到真实 response，并进入 `RESPONSE_RECEIVED` / `PARSE_OK`。
- 最终失败：`SCHEMA_ERROR`。
- 唯一 schema 原因：`ART_DIRECTION_MISMATCH: impact effect is absent or static`。
- `art_direction.py` 已在构建后补了 final semantic direction repair，但尚未回放此真实 trace、测试或重新打包。

### 7.2 Google Antigravity

Trace：`C:\Users\12\AppData\Local\2ByteASR\logs\ai_design\design-20260830-110943-109400.json`

- Provider：`google_antigravity`。
- Model：`gemini-3.7-flash-high`。
- CLI：`C:\Users\12\AppData\Local\agy\bin\agy.EXE`，version 1.1.22。
- `agy models` 成功并确认模型存在。
- packaged working directory：`C:\Users\12\Desktop\2ByteASR\dist\2ByteASR`。
- Session readiness 真实请求成功，返回 `2ByteASR_OK`，state 达到 `SESSION_READY`。
- Generate 已进入 `REQUESTING`，不是 Missing Credentials，也不是 readiness 假通过。
- Generate 在约 138.6 秒处超时；trace 最终：`TIMEOUT` / failure stage `HTTP` / exit code 1 / stdout size 0 / stderr size 32。
- executable、HOME、USERPROFILE、LOCALAPPDATA、PATH 摘要、cwd、command、session probe、exit、stdout/stderr size 均已记录。
- 因而 Antigravity 当前唯一明确失败点是：**同一 session 下完整 Generate request 超时**，不是凭证、CLI discovery、模型残留或 spawn 问题。

## 8. 当前必须修复的问题

### P0-1：Provider audit harness 自身在成功返回对象上访问不存在字段

文件：`twobyteasr/p9a_r2_packaged_audit.py:76`

当前代码访问 `suggestion.provider_id`，但 `AIDesignSuggestion` dataclass 没有该字段，所以 DeepSeek 和 Antigravity 两项最终都被记录为：

`AttributeError: 'AIDesignSuggestion' object has no attribute 'provider_id'`

这发生在真实 request 已完成/失败并已写 trace 之后，导致聚合结果丢失 trace 路径、CLI 环境比较和实际失败态。改为从 trace 的 `provider.provider_id`（或 `_studio_telemetry` 中的已存在字段）读取，不要给 dataclass 再造一份重复状态。

### P0-2：Audio worker SILENT 时没有清掉旧 source identity

文件：`twobyteasr/audio_engine.py`，worker `synchronize()` 的 `if not audible:` 分支。

外层 `StudioAudioEngine.unload()` 已把 GUI-side telemetry 设为 `source_path=""`，但 worker 在停止 decoder 后直接 `_emit("SILENT")`，没有把 worker 的 `_source_path`（以及 source start / generation / clock state）清空。随后同 generation 的 SILENT telemetry 会覆盖外层空路径，因此 40 次 close 都出现 `state=SILENT` 但 `source_path=旧项目`。

修复要求：在 worker SILENT 分支停止 decoder 后、emit 之前清理 project-owned source identity/clock fields；保留 persistent thread/sink actor，不要退回每项目销毁架构。添加单元测试证明 SILENT telemetry 的 `source_path` 为空，并重新跑 20 轮 packaged gate。

### P0-3：最新 art-direction impact 修复未验证且未打包

文件：`twobyteasr/art_direction.py`。

构建后新增的逻辑在 quality repair 后再次跑 `validate_graph_for_direction()`，并用 `_repair_direction_mismatch()` 为 impact/glitch/shards 等声明补真实结构和 motion track。该逻辑用于修复第二轮真实 DeepSeek response 的 `impact effect is absent or static`。

必须先做：

1. pycompile。
2. 直接回放 `design-20260830-110712-038000.json` 中两份 raw provider responses。
3. 验证三变体全部 parse/schema/quality PASS。
4. 跑 `tests/test_p8b_art_direction.py` 与综合回归。
5. 确认没有违反“最多一次 local repair”的契约；当前流程可能先 quality repair，再 direction repair，需要测试明确裁决。
6. 重新 clean build；旧 EXE 不得继续作为最终候选。

### P0-4：Antigravity 完整 Generate prompt 太重，真实调用超时

文件重点：`twobyteasr/studio_ai.py`、`twobyteasr/ai_providers.py`。

`request_style_design()` 给 CLI 的 request context 仍包含巨大 `visual_capability_manifest()`、`art_direction_manifest()`、完整 schema 和 semantic requirements。`CLIProvider.structured_complete()` 已有 compact system contract，继续把完整 manifests/schema 放进 user prompt 会造成高 token/延迟。readiness trace 已显示输入 token 规模异常大（13,735），完整 generate 更重。

推荐最小改法：

- 只对 CLI transport 构造 compact request context。
- 保留 synthetic cue、用户 instruction、font shortlist、准确 ArtDirectionSpec keys、family → allowed layers/panel、trusted primitive/property allowlists。
- 不把完整 JSON schema 和全部大 manifests 重复放进 CLI user prompt。
- HTTP provider 路径保持现状，避免扩大改动。
- CLI trace 增加 `prompt_size_bytes` / 可选 token estimate，只记录大小，不记录 secret 或用户文本。
- 先用 fake CLI 做单元测试，再用真实 packaged `agy` 生成。
- 若压缩后仍超时，保留当前完整 trace；按照用户 Gate，可以以“用户机器真实 trace 唯一明确失败点 TIMEOUT”交付，但不得写成 REAL GENERATE PASS。

### P1：最终 responsive 证据还应补齐三档窗口

当前 packaged UI audit 证明 1700×980 headed 页面、窄 panel、图标、tooltip、控件对比和信息密度均正确；原要求还点名 1920×1080、2560×1440、4K @175%。最终报告前应补三档截图/几何结果，或明确 1700×980 logical 对应哪一档高 DPI，避免证据缺口。

## 9. 下一步执行顺序（直到完成 P9A-R2）

### Step 1 — 先修审计 harness 与 Audio SILENT 清理

只改：

- `twobyteasr/p9a_r2_packaged_audit.py`
- `twobyteasr/audio_engine.py`
- 对应 P9A-R2 / audio tests

要求：Provider outcome 从 trace 取 identity；Audio worker 的 SILENT telemetry 清空 project source，不新增线程、不销毁 persistent engine。

### Step 2 — 验证最新 art-direction 补丁

建议命令：

```powershell
.\.venv-main\Scripts\python.exe -m py_compile twobyteasr\art_direction.py twobyteasr\studio_ai.py twobyteasr\audio_engine.py twobyteasr\p9a_r2_packaged_audit.py
.\.venv-main\Scripts\python.exe -m pytest -q tests\test_p8b_art_direction.py tests\test_p9a_r2_final_user_gate.py
```

增加/运行一个 trace replay 回归，读取第二轮 DeepSeek trace 的 `raw_provider_responses`，用生产 parser/validator 验证三变体。

### Step 3 — 缩小 CLI Generate prompt

实现 transport-specific compact context 和 prompt-size trace；必须保持：同 registry、同 executable、同 user session、同 model、状态机先 REQUESTING 再报告 timeout/model/schema/quality。

### Step 4 — 跑关键回归

```powershell
.\.venv-main\Scripts\python.exe -m pytest -q `
  tests\test_p9a_r2_final_user_gate.py `
  tests\test_p73c_runtime_stability.py `
  tests\test_p74_provider_discovery.py `
  tests\test_p8c_r2_state_audio_provider.py `
  tests\test_p8c_r3_provider_profiles.py `
  tests\test_p8c_r4_review.py `
  tests\test_p8b_art_direction.py `
  tests\test_p8c_production_integration.py `
  tests\test_studio_style_controller.py
```

同时运行与 CLI adapter、Studio AI、audio unload、shadow pixel rendering 直接相关的 targeted tests。任何失败都不能仅通过放宽断言解决，必须核对生产语义。

### Step 5 — Clean build 新候选

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\build_desktop_exe.ps1 -Clean
```

核对新 `build\2byteasr_build.json`、Build ID、source hash、EXE timestamp。确认新 EXE 包含 art-direction、audio telemetry、provider audit/prompt 修复。

### Step 6 — 从新 EXE 跑完整 packaged headed audit

```powershell
.\.venv-main\Scripts\python.exe scripts\verify_p9a_r2_packaged.py `
  --exe dist\2ByteASR\2ByteASR.exe `
  --timeout 780
```

该脚本使用安全合成 fixture：20 分钟低音量 AAC + 12 秒 1280×720 视频；发送给 Provider 的 cue 为固定 synthetic text，不含用户字幕。不要换成 source-only 审计。

### Step 7 — 必须逐项检查的新结果

- `identity/tabs/provider_r2/shadow_r2/lifecycle_r2/ui_r2` 全部 true；若 Antigravity 仍是真实 TIMEOUT，Provider 聚合必须保留 trace 和唯一失败点，不得因为 harness exception 丢证据。
- DeepSeek DPAPI credential found，无再次输入 Key。
- DeepSeek 真实 response 至少 3 variants，parse/schema/quality 均 PASS。
- Antigravity readiness 复用同 session；Generate 成功最佳。若失败，只接受真实 request 后的唯一明确 stage/exit/trace。
- 20 次 A→B→A、41 次 playback sample、seek×3、无 0.5 秒循环、无 freeze、40 个 close 均 `SILENT + source_path empty`。
- audio thread / sink / timers / ffmpeg 不增长。
- Shadow 五字段独立、graph/renderer 生效、pixel tests 通过。
- 三档 responsive 证据齐全。

### Step 8 — 生成最终报告

创建 `CODEX_P9A_R2_FINAL_USER_GATE_REPORT.md`，头部必须逐字包含：

```text
BUILD ID:
EXE PATH:

PROVIDER CONFIG SOURCE:
PROVIDER AUTH SOURCE:
ANTIGRAVITY SESSION:
ANTIGRAVITY REAL GENERATE:
ANTIGRAVITY FAIL STAGE:
DEEPSEEK SECRET FOUND:
DEEPSEEK REAL GENERATE:
DEEPSEEK FAIL STAGE:

AUDIO PROJECT SWITCH CYCLES:
AUDIO 0.5S LOOP:
AUDIO PLAYHEAD FREEZE:
AUDIO WORKER LEAK:
FFMPEG PROCESS LEAK:

SHADOW OPACITY:
SHADOW ANGLE:
SHADOW DISTANCE:
SHADOW BLUR:
SHADOW SPREAD:
SHADOW FIELD CROSS-TALK:

HOME RESPONSIVE:
MODEL CARD DENSITY:
CONTENT_TERMINOLOGY_MERGED:

TOOL ICON SIZE:
TOOL TOOLTIP:
CONTROL CONTRAST:

PACKAGED HEADED VERIFIED:

P9A-R2 COMPLETE:
READY FOR P9B:
USER VERIFIED: NOT VERIFIED
```

在用户尚未亲自验收前，最后一行始终保持 `USER VERIFIED: NOT VERIFIED`。

## 10. 完成判定

只有以下全部成立，才允许把 `P9A-R2 COMPLETE` 写为 YES：

- Home 与 Studio 确认同一 Provider Registry/Auth/Model/Runtime。
- DeepSeek DPAPI 不再重复要求 API Key。
- Antigravity 同 CLI executable、同 session、同环境进入真实 Generate。
- Provider 真实 Generate 成功，或真实用户机器 trace 指向唯一明确失败点且没有 auth/registry/state-machine 歧义。
- 20 轮 Audio project switch/reopen 无循环、无冻结、无音频/worker/timer/ffmpeg 泄漏，且关闭后旧 source identity 清空。
- Shadow 五参数独立并真实渲染。
- Home 模型卡密度、内容与术语合并、输入控件对比、工具 icon + tooltip、responsive 三档证据通过。
- 最新源码重新 clean build，真实 packaged headed audit 完成。

在此之前：

```text
P9A-R2 COMPLETE: NO
READY FOR P9B: NO
USER VERIFIED: NOT VERIFIED
```

## 11. 本次暂停状态

- 第二轮 audit 已写完 `runtime-result.json` 并退出。
- 审计启动的两个 `2ByteASR.exe` 和一个 packaged `ffmpeg.exe` 均已退出。
- 当前没有这次审计遗留的 2ByteASR/agy/ffmpeg 运行进程。
- 没有删除任何用户文件，没有清理工作树，没有提交或切换分支。
