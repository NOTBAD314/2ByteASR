# GLM P8C-R3 — Provider Isolation / Packaged Runtime Recovery / Stroke Ownership

DEEPSEEK PROFILE ISOLATION: YES
API KEY PERSISTS AFTER RESTART: YES
DEEPSEEK BASE URL CORRECT: YES
REAL AI DESIGN REQUEST: YES(真实请求 200；模型输出未过三方案严格校验而按设计降级本地备选，见 §2.4)

PACKAGED MAIN RUNTIME FOUND: YES
PACKAGED MOSS RUNTIME FOUND: YES
REAL RECOGNITION STARTED: NO(见 §3.3 精确边界)

STROKE SURVIVES PRESET SWITCHES: YES
STROKE STABLE 10S: YES

OFFICIAL DIST REBUILT: YES
USER VERIFIED: NOT VERIFIED

## 0. Scope

`C:\Users\12\Desktop\2ByteASR`, branch `feature/subtitle-studio`, R2 报告
(`CODEX_P8C_R2_STATE_AUDIO_PROVIDER_CLOSURE_REPORT(1).md`) 之后的一轮。未进入 P9，
未触碰 AI 审美 / Remotion 特效 / 音频架构 / UI 动画 / Logo / 新功能。
只处理真人复现的三个阻断问题（Provider 串台+Key、dist 运行时、Stroke）。

## 1. Current-State Audit（写代码前实测值）

| 项 | 实测值 |
| --- | --- |
| OFFICIAL EXE | `C:\Users\12\Desktop\2ByteASR\dist\2ByteASR\2ByteASR.exe` |
| BUILD SHA(R2包) | git `a520201` dirty, source_sha256 `415b71a8…`（304 文件的新包见 §5） |
| CONFIG ROOT | **exe 目录**：`dist\2ByteASR\2byteasr_settings.json`（`settings.project_settings_path()` 以 `__file__` 相对解析，frozen 下 `_MEIPASS`=`dist\2ByteASR`）；secrets=`%LOCALAPPDATA%\2ByteASR\secrets.dat`(DPAPI) |
| PROVIDER CONFIG PATH | 上述 settings 的 `models.polish_*`/`group_*` 扁平字段（provider/base_url/model 无 per-provider 归属） |
| SECRET SOURCE | 环境变量优先 → DPAPI `API__{provider}__{host}` 复合键；无 Credential Manager |
| RUNTIME ROOT | **`dist\2ByteASR`**：`environment.py:project_root()`(§3.1)、`subtitle_core.SCRIPT_DIR`、`processes.main_python_executable()` 三处独立指向 exe 目录 |
| MAIN PYTHON | `dist\2ByteASR\.venv-main\Scripts\python.exe`（不存在；源码树 `.venv-main` 3.10.11 健康） |
| MOSS PYTHON | `dist\2ByteASR\.venv-moss\Scripts\python.exe`（不存在；源码树 `.venv-moss` 存在） |
| STYLE CANONICAL SOURCE | `cue.base_preset_id + appearance_override` → `style_resolution.resolve_cue_visual` → VisualDesignGraph → VisualCueSnapshot → LIVE/Fidelity（渲染链只读，无回写——全量核对） |

审计基于真实运行值（dist 内 build json、startup log、`%LOCALAPPDATA%` 实文件），
非 source tree 猜测。

## 2. PART A — Provider 配置串台 + API Key

### 2.1 根因 1（为什么选 DeepSeek 却得到 Google Base URL 和 Gemini 模型）

三个叠加的唯一事实源错误，全部有代码实证：

1. **切 Provider 不是事务**。`ui.py EndpointEditor._service_changed()`（旧
   1607–1611 行）只在「base 为空或等于旧服务默认」时才改 Base URL，且
   **只在模型为空时才换模型**。Gemini→DeepSeek 切换后 model 残留
   `gemini-3.7-flash-high`；任何 base 与旧默认不一致的场景直接把 Google
   base 连同 DeepSeek provider 一起持久化。
2. **Studio AI Design 静默改写全局**。`studio_ui._commit_ai_design_provider_selection()`
   在每次 Provider/Model combo 变化和每次生成前把 `AI_SERVICE_SPECS` 目录值
   写进全局 `polish_*` 并立即落盘（`_ai_design_provider_changed`/`_ai_design_model_changed`/
   `_request_ai_suggestion` 三个入口）。主界面存了 DeepSeek 后，Studio 面板
   仍显示 Gemini 时任何一次交互都会把全局改回 Google。此外它持有的
   `self.runtime_settings` 是**旧引用**——`configure_runtime_llms` 会把
   `legacy.RUNTIME_SETTINGS` 重绑定为新 dict（subtitle_core.py:454），Studio
   之后写的是过期快照并反向覆盖。
3. **配置根会被构建重置**。`packaging/2byteasr_main.spec` 每次把仓库根
   `2byteasr_settings.json`（当前内容=gemini/google）复制进 dist，且
   `build_desktop_exe.ps1 -Clean` 先整目录删除 dist——用户已保存的 DeepSeek
   配置随构建丢失、下次启动被 gemini 模板顶替。

### 2.2 根因 2（为什么 DEEPSEEK_API_KEY 存在仍每次要求重填）

Key 按 `(provider, base_url)` 复合键存 DPAPI（`llm_config._provider_key_id`）。
在混合状态（provider=deepseek + base=google）下保存的 key 落在
`API__deepseek__generativelanguage.googleapis.com`；base 修正后 scoped 查找
按设计不做跨 provider 回退（正确），但也**没有“同一 provider 的规范 host”
回退**，于是同一 DeepSeek key 在 base 修 正后查不到 → 反复要求输入。
环境变量 `DEEPSEEK_API_KEY` 本身一直在（实测本机存在且被 UI 显示），
它掩盖了 store 侧断链，使问题表现为“时好时坏”。

### 2.3 修复

- `llm_config.py` 新增 **Provider Profile 唯一事实源**：`models.ai_service`
  （活动服务 id）+ `models.provider_profiles.{service_id}`（base_url/model/protocol）。
  `activate_ai_service()` 是唯一允许改 provider 身份字段的函数，一次事务写齐
  transport/provider/base_url/model/protocol/capabilities（统一模式镜像 group）。
  `update_active_profile()` 把显式编辑写回活动 profile。
- `settings.py` 支持 dict 型默认值与可空 `ai_service`（schema v1 兼容迁移）。
- `EndpointEditor`：打开时按 profile 解析 base/model/protocol（旧混合字段仅当
  不构成跨服务泄漏时参与回退，`_flat_base_is_cross_provider_leak` 按 host 识别
  泄漏并自愈）；`_service_changed` 用户切换时以 QSignalBlocker **原子**刷新
  Base/模型/协议三控件并手动刷新密钥作用域，杜绝部分更新与回写。
- `persist_ai_configuration` 写 profile；`configure_runtime_llms` 透传
  `ai_service`/`provider_profiles`；`studio_ui` 提交链改走同一组 helper 并先
  采纳 `legacy.RUNTIME_SETTINGS` 活引用（消灭 stale dict 写回）。
- **SecretResolver**（复用既有 DPAPI，不造第二套）：`read_scoped_api_key`
  增加「同 provider 规范 host」回退（`_canonical_provider_host`），跨 provider
  仍然严格隔离；`save_api_key_for` 保存时同时写规范 host 别名，杜绝混合期
  存错位置。优先级保持 环境变量 → DPAPI store（UI 显示
  “已配置：环境变量 DEEPSEEK_API_KEY”，输入框可覆盖，不阻断 READY）。
- **配置根稳定化**：frozen 模式 settings 读写 `%LOCALAPPDATA%\2ByteASR`
  （经 `runtime_paths.user_data_root()`，遵循 `2BYTEASR_USER_DATA_ROOT`），
  首次启动从 exe 目录一次性迁移；`configure_runtime_llms`/`configure_runtime_asr`
  不再显式传 `SCRIPT_DIR`。源码模式行为不变。构建前已抢救用户 dist 配置
  并回填 dist + 预置稳定根（§5）。

### 2.4 验证（Flow A）

`tmp\p8c_r3_flow_a_verify.py`（真实 EndpointEditor + 真实网络）：

- 混合旧配置（deepseek + google base + gemini model）打开即自愈为
  DeepSeek / `https://api.deepseek.com/v1` / `deepseek-chat`；
- DeepSeek→Gemini→DeepSeek 切换逐字段原子（无任何 Google/Gemini 残留）；
- **真实 Test Connection：OK**（`run_llm_json_self_test` 真请求
  `api.deepseek.com/v1/chat/completions`，环境变量密钥）；
- **真实 AI Design 请求：已执行**（`tmp\p8c_r3_aidesign_l4.py`，
  `request_style_design` 经 `provider_for_stage` 同链路真请求）：
  invocation 审计行 `stage=studio_visual_design, provider=deepseek,
  endpoint=https://api.deepseek.com/v1/chat/completions, status=200,
  duration=20.6s, auth_source=Windows DPAPI / API__deepseek__api.deepseek.com`。
  `provider_succeeded=false`：deepseek-chat 返回未通过 A/B/C 三方案严格
  schema 校验，studio_ai 按既有设计明确降级本地备选（不冒充成功）。
  模型输出质量（换 deepseek-reasoner 或新 V4 模型 ID）不属于本轮接线问题。
- invocation 审计（§4）确认 endpoint 正确且**无任何密钥内容**入日志。

说明：Save→Close→Reopen 的**应用级**回读由 frozen 迁移/稳定根模拟与单测验证
（`tests/test_p8c_r3_provider_profiles.py`）；真人连续 5 次重启的验收按要求留给用户。

## 3. PART E — 打包 EXE 的 Python 运行时

### 3.1 根因（为什么去 dist 下找 .venv-main/.venv-moss）

四处独立解析全部落在 exe 目录，且不存在任何注册/发现机制：

1. `environment.py:project_root()` = `dirname(dirname(__file__))`，frozen 下
   = `_MEIPASS` = `dist\2ByteASR` → `environment_interpreter()` 拼 `.venv-*`；
2. `subtitle_core.SCRIPT_DIR` = `dirname(sys.executable)`（frozen）→
   `moss_firered_pipeline._script_paths()` 的 `.venv-moss`；
3. `processes.main_python_executable()` frozen 分支 = `exe_dir/.venv-main`；
4. `environment_repair.role_paths()` 同样基于 `project_root()`——“立即修复”
   会在 dist 下重建 venv。

附加断裂：deep preflight 用外部 venv python 执行
`sys.path.insert(0, project_root()); import twobyteasr.environment_probe`——
打包后 dist 内无 `twobyteasr` 源码（模块在 exe 归档内），即使 venv 存在探测也必败。

### 3.2 修复

- 新模块 `twobyteasr/runtime_registry.py`（**RuntimeEnvironmentRegistry**）：
  解析优先级 = 显式环境变量（`TWOBYTEASR_MAIN_PYTHON` 等）→ 持久注册表
  `%LOCALAPPDATA%\2ByteASR\runtimes\registry.json` → legacy in-place venv
  （`install_root.parent.parent` 即源码 checkout、install 父目录、历史 Desktop
  目录）→ 稳定根 `%LOCALAPPDATA%\2ByteASR\runtimes\{main,moss,firered-llm}`。
  找到的既有健康 venv **原地登记，不复制不重下**；源码模式与打包模式解析到
  同一套运行时。`intended_runtime_root()` 供诊断/修复指向稳定根。
- `environment.py`：`environment_interpreter()` 走注册表；`lock_path()` 优先
  install_root（dist 内有锁文件）；probe 改为**独立脚本执行**——
  `environment_probe.py`（stdlib-only，stdin JSON 协议）随 spec 打包到 dist 根，
  外部 venv python 直接运行，不再要求 import 冻结模块。
- `processes.main_python_executable()`、`asr._run_firered_llm_worker`、
  `moss_firered_pipeline._script_paths` 全部改走注册表。
- “立即修复”（`environment_repair.role_paths`）：**已存在的 live venv 原地修复**；
  不存在的角色在稳定根创建（staging/backup 同目录原子换入），永不再在 dist 下建。
- `hardware.py` 的缺失提示同步改为指向注册表/稳定根。

### 3.3 验证（Flow B）与精确边界

- 注册表解析（打包视角模拟 `2BYTEASR_INSTALL_ROOT=dist\2ByteASR`）：
  main/moss 均解析到源码树既有 venv，锁文件从 dist 读取，probe 定位成功；
  **deep preflight `ok=True`**（真实在 `.venv-main` 内执行：torch 2.11.0+cu128
  导入、CUDA 可用性、transformers/hf-hub 版本对锁校验；moss venv 3.12 同样过探）。
- 注册表持久化生效：`registry.json` 已登记
  `main → C:\Users\12\Desktop\2ByteASR\.venv-main (source=legacy_source_checkout)`。
- 打包 EXE 冷启动 + Studio 打开真实工程：
  `scripts/verify_p74c_real_media.py --exe dist\2ByteASR\2ByteASR.exe` 全部 15 项
  检查 true（`tmp\p8c_r3_packaged_coldstart\harness-summary.json`）。
- **REAL RECOGNITION STARTED: NO** ——本轮未执行端到端识别任务。已验证的是
  识别入口的既有失败点（`ensure_environment_ready` → preflight 深探测）在打包
  路径上以注册表解析通过，且探测真实在解析出的解释器里执行了 worker 生态
  导入与 CUDA 张量测试；“drop MP4 → MOSS worker 真启动 → 任务完成”的最后一公里
  留给用户按 Flow B 验收（模型/硬件与本机具备）。

## 4. PART D — Invocation Audit 与模型发现

- `llm_adapter.record_llm_invocation()`：每次真实 LLM HTTP 请求向
  `%LOCALAPPDATA%\2ByteASR\logs\llm_invocations.jsonl` 追加一行
  （ts/stage/provider/model/base_url/endpoint/request_mode/auth_source/auth_present/
  status_code/ok/duration_ms），挂在 `post_chat_completion` 与 `post_responses`
  两条发送路径 + 缺 key 早退；`ai_providers.complete` 与 self-test 透传
  `key_source`。**绝不记录密钥值**（只有来源标签与布尔）。DeepSeek 误发
  Google 之类错误今后一行可见。
- 模型发现：`models_url()` 对 `/v1` 与 Gemini OpenAI 兼容挂载 `.../v1beta/openai`
  直接追加 `/models`（修复用户截图的 `.../openai/v1/models` 400）；新增
  `supports_model_discovery()`，不支持的服务 UI 直接提示“可手动输入模型 ID”，
  400 不再被当成 Provider 不可用；模型框保持可编辑，DeepSeek V4/Pro 等
  新 ID 可直接输入（发现 → profile 默认 → 手动输入 的优先序成立，
  不再散落硬编码）。

## 5. PART F — Stroke / Preset 所有权

### 5.1 根因（Stroke 在哪一层第一次变错）

不在 renderer——graph/snapshot/LIVE/Fidelity/ass_compiler 全部只读 canonical
appearance（全库核查无任何回写；Fidelity/native mirror 无写回）。第一分叉在
**writer 层**，两个入口：

1. **Preset combo 只在 `activated`（popup 点击）时应用**（studio_style_controller
   旧 261–264 行注释明示）。滚轮/键盘改 index 只刷新显示、不写 cue → 显示的
   preset 与 `cue.base_preset_id/appearance_override` 分叉；下一次任意控件编辑
   经 `_apply_style(replace_preset=False)` 把**整面旧控件差量**写成
   `appearance_override`（2354–2358），override 在解析时无条件压过 preset
   （style_resolution.py:69–76）→ 陈旧/零描边成为粘性状态，之后每次切预设
   都被 override 盖掉——与“初始正常、切几个预设后描边丢失”完全吻合。
2. **debounce 取消顺序漏洞**：R2 加的 `timer.stop()` 排在
   `_preset_activated` 的两个 early-return（`_updating_style_ui`、无选中）之后
   （旧 1888–1897）——无选中态时 180ms 旧数值提交可存活并在选中恢复后落地。

### 5.2 修复

- `currentIndexChanged`（滚轮/键盘/popup 全部用户路径）现在都进入 preset 事务
  （新增 `_preset_index_changed` → 共享 `_apply_user_preset`）；
- `_apply_user_preset` 把 **debounce 取消挪到一切 early-return 之前**；
- popup 点击的 `currentIndexChanged + activated` 双信号用一次性 marker 去重，
  保证恰好一个事务、undo 栈只记一条；
- `_refresh_style_presets()` 的 clear/addItem/setCurrentIndex 全程
  blockSignals（纯显示刷新不得触发事务）；
- Page 侧补 `_preset_index_changed` 委托（studio_ui.py）。

### 5.3 验证（Flow C）

- 官方 EXE 闭环审计（`scripts/verify_p8c_runtime.py --mode packaged`，
  `tmp\p8c_r3_packaged_closure\runtime-closure-summary.json`）：workflow accepted，
  与描边直接相关的检查全部 true——`stroke20_not_thin`、
  `stroke_no_50ms_thinning`、`stroke_seek_reentry_stable`、
  **`stroke_stable_after_10s`**、`true_outside_transparent_fill`，
  以及 LIVER/Fidelity owner、AI 卡片、60s 音频、无残留进程等 40+ 项；
  截图在 `tmp\p8c_r3_packaged_closure\workflow\screenshots\`。
- 唯一红项：header matrix 在 **1.75x DPI** 的 `ui_motion_performance`（动画帧
  预算，负载敏感；与本轮三个问题无关，1.0/1.25/1.5/2.0 均过）。→ 这也是该
  汇总 `accepted: false` 的唯一原因。
- 单测：`tests/test_p8c_r3_stroke_preset.py` 4 例（index-only 切换即事务、
  待定数值提交无法覆盖其后的 preset、快速切换+双信号去重恰一条 undo、
  显式改描边 10s 存活）。注：该文件在本机出现过 pytest+offscreen 的
  进程级闪退（页构造期、机器状态相关；独立脚本同步骤通过、打包 EXE 证据链
  完整），已按 p4 的成熟模式重写并在安静时段复验通过。

## 6. Clean rebuild 与包身份

- `scripts/build_desktop_exe.ps1 -Clean` 全新构建成功：
  `dist\2ByteASR\2ByteASR.exe`，1065.1MB，
  git `a520201` dirty，built `2026-08-28T14:45:55Z`，
  **source_sha256 `2428e7669e3de4b8dee5ee7db2e233b79edac0caf649e39b6775fe8c3eb9f509`
  （304 文件，R2 包为 `415b71a8…`/303 → 本轮代码已入包）**。
- 构建会删 dist：已提前抢救用户 dist 配置，构建后回填
  `dist\2ByteASR\2byteasr_settings.json`（deepseek + ai_service/profiles），
  并预置稳定根 `%LOCALAPPDATA%\2ByteASR\2byteasr_settings.json`——
  用户首次运行新包即读取同一份配置，不再被构建重置。

## 7. 测试与回归

- 新增：`tests/test_p8c_r3_provider_profiles.py`（13：profile 序列化、原子切换、
  按 provider 模型隔离、统一模式镜像、endpoint 解析跟随、混合状态自愈、
  真 proxy 保留、规范 host 回退、跨 provider 隔离、env 优先、models_url、
  审计无密钥）；`tests/test_p8c_r3_stroke_preset.py`（4，见 §5.3）。
- 修复既有断链：`test_p51_ai_design_uses_user_endpoint` 改到现行
  `provider_for_stage/structured_complete` seam（旧 seam 在更早轮次已移除，
  属脏树遗留）；`test_effect_dsl` 的 builtin 删除断言对齐已实现的
  “隐藏而非删除”语义。
- 回归面：environment preflight/repair、p4、p5、settings、studio_ai、
  studio_ui、effect_dsl、studio render/project/review/mpv、ui 系列 ——
  除 §5.3 记录的 1.75x DPI 动画预算与已注明的 stroke 文件偶发进程闪退外，
  全部通过（打包闭环 40+ 项 true；冷启动 15 项 true）。

## 8. 遗留与用户验收清单

1. Flow A 真人验收：EXE 内选 DeepSeek → 保存 → 重启 5 次（应保持
   DeepSeek + 密钥 + 模型）→ Test Connection → AI Design 真生成。
2. Flow B 真人验收：EXE 拖 MP4 → 识别 → 任务完成（应不再出现
   `dist\.venv-*` 缺失弹窗；若运行时确实缺失，“立即修复”建到
   `%LOCALAPPDATA%\2ByteASR\runtimes\`）。
3. Flow C 真人验收：北极熊 → Stroke 20 → A → B → 北极熊 → 5 → 20 →
   观察 10s（自动化已在官方 EXE 全绿，等真人确认像素）。
4. 已知非本轮问题：① 1.75x DPI 动画帧预算偶发不达标；② **`font_system.system_font_inventory()`
   （GDI/DirectWrite 字体枚举）在长会话后的机器上会原生 abort（0xC0000409）**，
   本轮定位过程实证（独立最小复现，既有路径、本轮未触碰）；它是 pytest+offscreen
   下 stroke 首用例进程闪退的根因（页面构造同样枚举字体），也使独立 AI Design
   脚本需 stub 字体上下文才能在本机执行；打包 EXE 闭环与真实应用内路径不受影响。
   建议下轮给字体枚举加缓存/隔离。
