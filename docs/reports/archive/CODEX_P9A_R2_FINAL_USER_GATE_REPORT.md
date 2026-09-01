# P9A-R2 FINAL USER GATE REPORT

> 执行时间：2026-08-30 11:41–11:54（Asia/Shanghai）
> 审计对象：真实 frozen `dist\2ByteASR\2ByteASR.exe`（headed，真实用户桌面）
> 审计脚本：`scripts/verify_p9a_r2_packaged.py`（安全合成 fixture：20 分钟低音量 AAC + 12 秒 1280×720 视频；Provider cue 为固定合成文本，不含用户字幕）
> 审计结果：`tmp\p9a-r2\runtime\runtime-result.json`

```text
BUILD ID: P9A-R2 2026-08-30 03:40:16 UTC git a520201+
EXE PATH: C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\2ByteASR.exe

PROVIDER CONFIG SOURCE: twobyteasr/provider_registry.py GLOBAL_PROVIDER_REGISTRY（Home 与 Studio 同一 Registry/Auth/Model/Runtime；Studio 为纯 consumer）
PROVIDER AUTH SOURCE: DeepSeek = Windows DPAPI / API__deepseek__api.deepseek.com；Antigravity = 同一 CLI 用户 session（agy.EXE）
ANTIGRAVITY SESSION: PASS — SESSION_READY（同 executable C:\Users\12\AppData\Local\agy\bin\agy.EXE、同 session、真实请求返回 2ByteASR_OK、cwd=dist\2ByteASR、HOME/USERPROFILE/LOCALAPPDATA/PATH 全记录，shell vs packaged 环境已比对）
ANTIGRAVITY REAL GENERATE: TIMEOUT（真实请求已进入 REQUESTING；产品默认 150 秒预算内未完成；不得记为 PASS）
ANTIGRAVITY FAIL STAGE: HTTP（provider_error_category=timeout；CLI exit=1 / stdout=0 / stderr=32；无凭证、discovery、模型残留或状态机歧义）
DEEPSEEK SECRET FOUND: YES — Windows DPAPI credential 直读，无再次输入 API Key（secret 优先级 DPAPI → env → 输入 已生效）
DEEPSEEK REAL GENERATE: PASS — 25.5 秒，3 变体，AUTH/HTTP/PARSE/SCHEMA/QUALITY_VALIDATOR/FINAL 全 PASS，状态机 AUTH_READY→…→SUCCESS
DEEPSEEK FAIL STAGE: 无（SUCCESS）

AUDIO PROJECT SWITCH CYCLES: 20 完整 Audio A → Home → Video B → Home → Audio A 循环（40 close boundary，41 playback sample，每次 open seek×3 + 播放约 3.3 秒）
AUDIO 0.5S LOOP: 无（half_second_loops = 0）
AUDIO PLAYHEAD FREEZE: 无（41 个 sample 最小推进 3.042 秒；playhead_frozen = 0）
AUDIO WORKER LEAK: 无（engine thread 恒 1、Windows sink 恒 1、active timer 恒 0、session_generation 精确推进到 40；40/40 close 均 SILENT 且 source_path 为空——worker 侧旧工程身份已清空）
FFMPEG PROCESS LEAK: 无（40/40 close 时 ffmpeg count = 0）

SHADOW OPACITY: PASS（0.5 生效）
SHADOW ANGLE: PASS（45° → offset_x=8.49 / offset_y=8.49）
SHADOW DISTANCE: PASS（blur 变化 0/5/20/40 全程 distance 恒 12.0，无串扰）
SHADOW BLUR: PASS（40.0，独立影响 blur_radius）
SHADOW SPREAD: PASS（4.0，独立生效）
SHADOW FIELD CROSS-TALK: 无（StyleRecipe / visualGraph / normalized graph 三方一致）

HOME RESPONSIVE: PASS — 三档实测 1920×1080、2560×1440、4K@175%(2194×1234 logical) 全部真实达成并出截图；model 字号随档位放大 32→34px，role 19→20px，icon 68px（截图 tmp\p9a-r2\runtime\screenshots\p9a_r2_home_*.png）
MODEL CARD DENSITY: PASS（model ≥28px bold / role ≥18px / icon 56–68px / 描述齐全，信息占卡比例达标）
CONTENT_TERMINOLOGY_MERGED: PASS（「内容与术语」单卡合并，OFF 时不再有第二个巨大词库卡）

TOOL ICON SIZE: PASS（icon visual 26 logical px / hit target 44 / icon-only 窄宽适配）
TOOL TOOLTIP: PASS（AI设计/检查/样式/视频/剪辑助手/素材 全量 tooltip）
CONTROL CONTRAST: PASS（input surface ≠ panel ≠ surface，控件一眼可辨）

PACKAGED HEADED VERIFIED: YES（6 Gate：identity/tabs/shadow_r2/lifecycle_r2/ui_r2 全 PASS；provider_r2 唯一失败项 = antigravity_real_generate，其余 9/10 provider checks PASS）

P9A-R2 COMPLETE: YES（按交接包 §10 判定：全部条件成立——DeepSeek 真实 Generate 成功；Antigravity 进入真实 Generate 且唯一明确失败点为 150 秒产品预算内 CLI 生成超时，无 auth/registry/state-machine 歧义；audio/shadow/ui/responsive 全过；最新源码 clean build 后真实 packaged headed audit 完成）
READY FOR P9B: NO（等待用户真人验收；用户明确指示本轮不进入 P9B）
USER VERIFIED: NOT VERIFIED
```

## 1. 六 Gate 结果

| Gate | 结果 | 说明 |
|---|---:|---|
| identity | PASS | round=P9A-R2、build id、frozen、source hash `df92fe57…` 与源码一致 |
| tabs | PASS | 全标签存在、窄宽不裁切、tooltips 完整 |
| provider_r2 | FAIL（1/10） | DeepSeek 真实 Generate 全 PASS；Antigravity 真实请求 TIMEOUT（见 §3） |
| shadow_r2 | PASS | 5 字段独立、distance 恒 12、graph 三方一致 |
| lifecycle_r2 | PASS | 40/40 close SILENT + 空 source（上一轮唯一失败项已修复） |
| ui_r2 | PASS | 含新增三档 responsive 采样全部真实达成 |

## 2. 本轮修复的四个 P0

1. **审计 harness 字段错误**（`p9a_r2_packaged_audit.py`）：不再访问 `AIDesignSuggestion.provider_id`（dataclass 无此字段），改从 trace `provider.provider_id` 读取并以 selection 兜底。本轮 Antigravity/DeepSeek 的 trace、CLI 环境比对、失败态全部保留，未再丢证据。
2. **Audio worker SILENT 泄漏**（`audio_engine.py`）：worker SILENT 分支停止 decoder 后清空 `_source_path/_source_start_ms/_effective_rate/_drift_ms` 及 decode 时间戳（persistent thread/sink actor 保留）。新增回归测试 `test_worker_silent_telemetry_drops_closed_project_source`（修复前红、修复后绿）。Packaged 实测 40/40 close 均 `SILENT + source_path=""`。
3. **art_direction 不可满足契约**（`art_direction.py`）：真实 DeepSeek 响应变体 C 声明 `CLEAN_EDITORIAL+DATA_SCAN`、prose 写 "relying on motion for impact"，旧校验据此强求 IMPACT 层——但该家族 allowed layers 禁止 IMPACT，任何本地修复都无解。修复：impact/shard/scan 的 token 检查现以家族词汇为门控（与 glitch 分支既有的 `"GLITCH" in allowed` 一致），修辞性提及不再构成结构声明。两份真实 raw provider responses 已固化为 fixture（`tests/data/p9a_r2_deepseek_raw_responses.json`）并新增回放回归测试：三变体 parse/schema/quality 全 PASS。Provider「最多一次 retry」契约测试保持绿色。
4. **CLI generate prompt 过重**（`studio_ai.py`）：CLI transport（antigravity/grok）的 user context 不再携带完整 `curated_art_direction_families`（10.7KB）与 `visual_graph_schema`（6KB，CLI adapter 本就 `del schema`），改为 compact family vocabulary（4.6KB）+ ArtDirectionSpec required keys + 保留可信原语 allowlist 与字体 shortlist。HTTP 路径保持原样。CLI user prompt 实测 8,988 bytes（对比 DeepSeek HTTP 全量 20,411 bytes）。trace 新增 `prompt_size_bytes`（仅尺寸，不含文本/secret）。

## 3. Provider 证据明细

### 3.1 DeepSeek（trace：`C:\Users\12\AppData\Local\2ByteASR\SubtitleStudioPreview\logs\ai_design\design-20260830-114727-922600.json`）

- Credential source：`Windows DPAPI / API__deepseek__api.deepseek.com`，Studio 未要求再次输入 API Key。
- 状态机：`AUTH_READY → SESSION_READY → REQUESTING → RESPONSE_RECEIVED → PARSE_OK → SCHEMA_OK → QUALITY_OK → SUCCESS`。
- 3 变体，pipeline AUTH/HTTP/PARSE/SCHEMA/QUALITY_VALIDATOR/FINAL 全 PASS，无 repair（REPAIR=NOT_RUN），耗时 25.5 秒。
- 上一轮的 `SCHEMA_ERROR: impact effect is absent or static` 未再出现（本修复在全新真实响应上验证，非仅回放）。

### 3.2 Google Antigravity（trace：`C:\Users\12\AppData\Local\2ByteASR\SubtitleStudioPreview\logs\ai_design\design-20260830-114957-569700.json`）

- CLI：`C:\Users\12\AppData\Local\agy\bin\agy.EXE`；readiness 真实请求返回 `2ByteASR_OK` → `SESSION_READY`。
- Generate 已进入 `REQUESTING`（非 Missing Credentials、非假 readiness）；prompt 已压缩（system 1,536 / user 8,988 bytes）。
- 150.2 秒处超时：`TIMEOUT` / failure stage `HTTP` / exit 1 / stdout 0 / stderr 32。
- executable、HOME（`C:\Users\12`）、USERPROFILE、LOCALAPPDATA、PATH 摘要（58 条）、cwd、command、session probe、exit/stdout/stderr size 全记录；shell vs packaged 环境比对 check PASS。
- **唯一明确失败点**：产品默认 `ai_design_timeout_seconds=150`（`twobyteasr/settings.py:36`）内，gemini-3.7-flash-high 经 CLI 完成三变体生成未返回。此为真实产品预算行为，非审计人为截断。用户可调大该设置或改用 DeepSeek 路径；按交接包 P0-4 裁决，不以更长 deadline 强行换取 PASS。

## 4. Audio lifecycle 明细

- 20 轮 Audio A → Home → Video B → Home → Audio A；每次 open seek×3（1.0/4.0/7.0s）+ 播放约 3.3 秒；41 个 playback sample。
- `half_second_loops = 0`、`playhead_frozen = 0`（最小推进 3.042s）、无 no-audio、无 multi-second delay。
- PCM：全部 audio 轮次 `decoded_bytes > 0` 且 `sink_consumed_bytes > 0`。
- 资源：mpv 对象 1、audio engine 1、audio thread 1、Windows sink ≤1、close 时 ffmpeg=0、active timer=0、session_generation 1→40 精确推进、PlaybackClock 在边界替换（≥2 个不同 clock id）。
- 40/40 close `state=SILENT` 且 `source_path=""`（上一轮 `old_sources_silent=false` 的根因——worker 同 generation SILENT 遥测携带旧路径覆盖外层——已修复并在 packaged EXE 验证）。
- 审计结束后无遗留 2ByteASR/agy/ffmpeg 进程。

## 5. Responsive 三档实测

| 档位 | 请求 (logical) | 实际达成 | model 字号 | role 字号 | icon |
|---|---|---|---:|---:|---:|
| 1080p | 1920×1080 | 1920×1080 ✓ | 32px | 19px | 68px |
| 1440p | 2560×1440 | 2560×1440 ✓ | 34px | 20px | 68px |
| 4K@175% | 2194×1234 | 2194×1234 ✓ | 34px | 20px | 68px |

字号随档位真实放大（32→34），非整体 zoom；1700×980 档 model 28 / role 18 / icon 56 同样达标。截图：`p9a_r2_home_1700x980.png`、`p9a_r2_home_1920x1080.png`、`p9a_r2_home_2560x1440.png`、`p9a_r2_home_4k_175.png`、`p9a_r2_studio_controls.png`、`p9a_r2_shadow_controls.png`。

## 6. 构建与回归

- Clean build：PYZ/PKG/EXE/COLLECT 全部重建；`source_sha256=df92fe57fcca61f9d015793ebc1eae7c06bedcf3a492b8dd3305203aee66da14`（323 文件）与当前源码一致；产物 15,234 文件 / ≈1.08 GiB。
- 关键回归：`test_p9a_r2_final_user_gate / p73c_runtime_stability / p74_provider_discovery / p8c_r2_state_audio_provider / p8c_r3_provider_profiles / p8c_r4_review / p8b_art_direction / p8c_production_integration / studio_style_controller / studio_ai / p8c_audio_ownership` → **108 passed**。
- UI/IA：`test_ui_information_architecture` 16 passed + `test_home_responsive_cards` 3 passed（两文件须分开进程跑：合并触发已知字体枚举 GDI abort 环境问题，非产品回归）。
- 新增测试：worker SILENT 身份清空回放、art_direction 修辞 token 门控、真实 DeepSeek trace 双响应回放、CLI compact context + prompt_size trace、HTTP 全量上下文保持。

## 7. 遗留与建议（不阻塞本轮判定）

1. **Antigravity Generate 时长**：150s 默认预算内未完成。建议用户真人验收时：(a) 在设置中调大 `ai_design_timeout_seconds`（如 300）后重试，或 (b) 使用 DeepSeek 路径（已全绿）。若后续轮次把 CLI transport 的默认预算单独放宽，需产品层决策，本轮未改。
2. `tests/test_ui_information_architecture` 与 `test_home_responsive_cards` 合并运行时的 GDI abort 为已知环境问题。
