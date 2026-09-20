# 2026-09-20 运行日志横滚 / MOSS 乱码 / DeepSeek 模型复活 三修

## Goal

1. 「本次完整运行日志」追加任何长度的行时，水平滚动条恒保持最左（minimum/0）；纵向追尾不受影响；完成页首次填充同样从左侧显示；用户仍可手动横滚。
2. MOSS 子进程中文日志彻底去乱码：父子进程协议统一 UTF-8（含冻结 EXE）。
3. DeepSeek 模型选择持久化：保存后不再被复活成已失效的 `deepseek-v4-flash-vision-exp`；失效模型显式标记、禁止静默回退。

## Non-goals

- 不删除水平滚动条（长命令仍可手动查看）。
- 不改变识别方案（profile）的其它快照语义（asr_config、语言等）。
- 不改 Recognition 结果 schema / `.2byteasr` 工程格式。
- 不为第三方 CLI（grok/agy 等）强改编码协议（它们不是我们的 Python worker）。

## 根因（已取证）

### A. 日志横向滚右
`twobyteasr/ui.py::_append_console_line` 用 `QTextEdit.append(html)`（NoWrap）追加长行；
append 内部把 text cursor 移到新块末尾并 ensureCursorVisible → 光标 x 在长行最右端 →
水平滚动条被带到最右。之后只恢复了纵向（`verticalScrollBar().setValue(max)`），横向从未复位。
完成页 `result_console.setHtml(console_log.toHtml())` 同族风险（首次填充定位）。

### B. MOSS 中文乱码
MOSS worker 以 `python -I moss_worker.py` 启动（moss_firered_pipeline.py:1089/2070）。
**`-I`（isolated mode）隐含 `-E`，忽略全部 `PYTHON*` 环境变量** → 已设置的
`PYTHONIOENCODING=utf-8`/`PYTHONUTF8=1` 对子进程无效；ACP=936 的 Windows 上管道子进程
stdout 默认 GBK，父进程按 `encoding="utf-8", errors="replace"` 解码 → 中文全变 U+FFFD
（ASCII 数字/拉丁不受影响，与截图吻合）。实验：本机 `python -I -c ...` → `sys.stdout.encoding=gbk`。
同族 `-I` + utf-8 解码 spawn：moss_firered_pipeline.py:3549、processes.py:178、
asr.py:176、environment.py:298、hardware.py:217。FireRedVAD（moss_firered_pipeline.py:2255）
无 `-I` 但依赖环境变量兜底，需显式 env。

### C. vision-exp 复活（三环链）
1. 识别方案 `profiles.json` 的「Qwen api」存着陈旧 `llm_config_ref=deepseek-v4-flash-vision-exp`。
2. 启动 `_restore_last_project_profile → _apply_project_profile`（ui.py:6343）：
   `findText(vision-exp)` 命中（因 `AI_SERVICE_SPECS.deepseek.models` 目录里有它）→
   静默 `setCurrentIndex`（`_applying_profile=True` 连脏标都不亮）。
3. 任务启动 `_save_ai_configuration(require_ready=True)`（ui.py:8261）把编辑器当前值
   （被污染的 vision-exp）持久化并用于本次 API 请求 → 死模型真的被调用。
   用户改回 pro + 保存只更新全局 settings.json，方案 ref 不跟随 → 下次启动再复活。

## 方案

### 修复 1（日志横滚）
- 新增统一 helper（模块级函数，`ui.py` 内，两控件共用）：
  - `append_console_html_keep_left(edit, html)`：append 后 h→minimum，v→maximum。
  - `set_console_html_keep_left(edit, html)`：setHtml 后 h→minimum。
- `_append_console_line` 与三处 `result_console.setHtml(...)`（8807/8862/9567）全部改走 helper。

### 修复 2（MOSS UTF-8）
- `twobyteasr/processes.py` 新增：
  - `python_utf8_command(command)`：在解释器后插 `-X utf8`（显式 CLI 选项，`-I` 下仍生效）。
  - `utf8_worker_environment(env=None)`：sanitized + PYTHONIOENCODING/PYTHONUTF8（供无 `-I` 子进程）。
- 上述 7 个 spawn 点全部接入；MOSS 父进程仍按 utf-8+replace 解码。

### 修复 3（模型持久化，SSOT 收敛）
权威源=全局 `provider_profiles[service_id].model`（保存即写）。方案 `llm_config_ref` 是书签，保存 AI 配置时同步刷新。
- `llm_config.py`：`RETIRED_MODEL_IDS={"deepseek-v4-flash-vision-exp"}`；从 deepseek 目录移除该 id；
  `resolved_service_values`/`endpoint_from_settings` 遇 retired → 不解析它（回落默认）；
  `validate_endpoint` 拒绝 retired id（明确报错）。
- `EndpointEditor`：载入/服务切换遇 retired 模型 → 显示警告「此前选择的模型 X 已不可用，请重新选择」，
  编辑器回落默认；模型发现完成后若当前模型 retired → 状态警告。
- `_apply_project_profile`：retired 的 `llm_config_ref` 不再回灌。
- `_save_ai_configuration` 成功后：同步更新当前方案的 `llm_config_ref`/`llm_enabled`（写回书签，杜绝复活源）。
- 结构化日志：保存成功 `AI_CONFIG_SAVED service=... provider=... model=...`；
  实际请求 `llm_adapter.post_chat_completion` 首次尝试打 `AI_REQUEST stage=... provider=... model=...`
  （绝不打 key）。

### 最终优先级（DeepSeek 模型解析）
用户显式保存值（provider_profiles / 方案书签同步后一致）
> Provider 目录/发现列表（用于展示与校验）
> spec 默认（deepseek-v4-flash）。
retired id 在任何一层都不参与解析。

## Acceptance criteria

- [ ] Test A-E（日志）：100 条普通行 v 追尾 + h=0；5000 字符超长行 h=0；多条超长路径不漂移；setHtml 重载 h=0；手动横滚可用。
- [ ] MOSS worker 输出中/英/日/emoji/中文路径在 GUI 日志无 U+FFFD（`-X utf8` 子进程实测）。
- [ ] Test 1-8（模型持久化，见 tests/test_ai_model_selection_persistence.py）。
- [ ] 真实流程：短音频 MOSS+FireRed+AI 断句跑通，运行日志横向恒左、纵向追尾、无乱码、AI_REQUEST model=保存值。
- [ ] 冻结 EXE 冒烟行为一致（构建后验证）。
- [ ] 回归：现有相关测试不劣化。

## Current state

**已完成并交付**（源码 HEAD 7a6cd1a + 冻结 EXE git 7a6cd1a 已入位 dist/2ByteASR）。

### 验证证据（分层注明）

- 源码单元/回归：`tests/test_utf8_worker_stdio.py` 5 项、`tests/test_runtime_log_left_edge.py` 5 项、
  `tests/test_ai_model_selection_persistence.py` 11 项（Test1-8 + 方案复活链端到端）全绿；
  相邻回归（profile/provider/settings/ui_motion/p5_llm 等 54+29+104+14 项）全绿（offscreen）。
- 真实链路（source）：真实 `_run_streaming_worker` + 真实 `.venv-moss` 解释器 + `-I` 子进程
  → 中文/日文/emoji/中文路径零 U+FFFD；反事实（仅环境变量旧姿势）纯中文行必乱码
  （`'[�� 1/1] 0.0s ����Ƶ 112.5�룬��� 2048 tokens'`，与用户截图形态一致）。
- 真实数据：用户真实 profiles.json 副本（方案「Qwen api」ref=vision-exp）启动应用后
  编辑器保持全局 deepseek-v4-pro，状态栏提示「方案中的断句模型 … 已不可用」。
- 真实请求：用户配置的 DeepSeek 端点真实自测成功，`[AI_REQUEST] provider=deepseek
  model=deepseek-v4-pro`，无密钥泄漏；`[AI_CONFIG_SAVED]` 留痕已验证。
- headed 真屏：真实 MainWindow 真字体，追加含 run-signature 超长行 → 运行页/完成页 h=0、
  纵向追尾、手动横滚可达 max（截图 tmp/verify_log_scroll_headed.png）。
- frozen：`--runtime-fixes-audit` 源码与冻结 EXE 双跑 ok=true（utf8_stdio/log_left_edge/
  retired_model 三节全过），EXE=dist/2ByteASR（git 7a6cd1a=最终 HEAD，2026-09-20T14:56Z，
  SourceSHA 6b6b1b0e…abc67 与 14:34Z 构建完全一致——docs/test 增量不进包；
  Dirty=true 来自未跟踪 .v2c/；重建期间 dist/av/** 出现路径位删除锁，整树 rename
  走后可删，疑为并行会话进程加载，未影响最终构建）。
- 未做：整段 GPU MOSS 模型级 E2E（对三修无增量覆盖：stdio 链路已用真实 venv 验证，
  模型加载与编码无关）；真人验收待用户。

## Tasks

- [x] 根因定位（三问题）
- [x] 修复 1 + 测试
- [x] 修复 2 + 测试
- [x] 修复 3 + 测试
- [x] 真实链路验证（streaming worker/真实 profiles/真实 API/headed）
- [x] EXE 重建 + frozen 自检
- [x] 文档收口（PROJECT_STATE、plan→completed）

## Findings

- 用户 settings.json 全局已是 deepseek-v4-pro（保存链路本身没坏）；污染源是方案书签 + 启动回灌 + 运行前自动保存三环。
- 本机（用户机）机器级环境变量有 PYTHONUTF8=1，但 `-I` 全部忽略——这就是"有些机器不乱、用户机器乱"的原因。

## Decisions

- `-X utf8` 显式 CLI 选项而非去掉 `-I`（隔离语义是 P8C-R3.1 防混载 .pyd 的关键，不能动）。
- retired 模型走墓碑集合（显式、可扩展），不用"不在列表即失效"（自定义端点合法拥有任意模型 id）。
- 保存 AI 配置时同步方案书签（llm_config_ref），使「用户显式保存」成为唯一权威写入时刻。

## Blockers

- 无。
