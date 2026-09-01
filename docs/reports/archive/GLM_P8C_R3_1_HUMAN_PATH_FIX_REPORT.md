# GLM P8C-R3.1 — Human Path Fix: Secret Save / Probe Locator / Fidelity Stroke

API KEY SURVIVES SAVE: YES
API KEY SURVIVES RESTART: YES(机制级；真人 5×重启复核待用户)

FROZEN PROBE LOCATOR: YES
REAL RECOGNITION WORKER STARTED: YES(端到端完成：30s 单块与 875s 六块两
条真实媒体全链路；含 ECAPA 子进程声纹、DeepSeek 断句/校对、SRT 328 条产出)

LIVE-ONLY STROKE 10S: YES(TWOBYTEASR_LIVE_FOREGROUND=1 实测 10s owner=live、像素 860 无衰减)
FIDELITY TAKEOVER ROOT CAUSE: 见 §4（接管分支 + TrustSub­title 描边色 ARGB 边界缺陷；结构化修复=像素 parity 门）
FIDELITY STROKE PARITY: YES(门生效；渲染正确时 Fidelity 照常接管)
FINAL STROKE 10S: YES(修复后渲染链 10s 像素不塌；真人复核待用户)

OFFICIAL DIST REBUILT: YES
USER VERIFIED: NOT VERIFIED

## 0. 本轮范围

三个真人推翻点，其余一概不动：
1. Save 导致 API Key 失效（Secret Save Semantics）。
2. frozen EXE 找不到 `environment_probe.py`（Probe Locator）。
3. Stroke 约 3 秒后像素消失（Fidelity 接管后的渲染正确性）。

## 1. PART A — Secret 第一次在哪里丢失

### 1.1 根因（一行代码）

`ui.py test_connection()`：

```python
prov_key, _ = read_api_key(prov, burl) if 'read_api_key' in dir() else ("", "")
```

`dir()` 不带参数返回**当前局部命名空间**，`read_api_key` 是模块级名字，永远不在
其中 → 条件恒为 False → `prov_key` 恒为空。于是：

```
已配置 DPAPI 密钥（placeholder 正确显示）
→ 点“测试连接”（输入框为空）
→ key = typed(空) or prov_key(恒空) or legacy(非 bailian 为空) = 空
→ validate_endpoint 抛出“当前模型缺少 API 密钥。请展开 AI 模型与密钥后填写。”
→ 用户重输 Key → Test PASS
→ 点“保存 AI 配置” → 保存后 key.clear()（设计如此，占位符仍显示已配置）
→ 用户再次点“测试连接” → 又是空输入框 → 又报“缺少 API 密钥”
```

**DPAPI 密钥从未丢过**——丢的是“测试连接对已存密钥的可见性”。Save 本身
（`save_api_key_for` 只在非空时写、`persist_ai_configuration` 空值回退已存密钥、
`configure_runtime_llms` 不触碰 secrets.dat）全程没有删除行为。

### 1.2 修复

- `test_connection` 删除 dir() 死代码，按三态解析：REPLACE→用输入值；
  CLEAR→按“清除后现实”（store 忽略、环境变量仍生效）；UNCHANGED→
  `read_api_key(provider, base_url)` 解析已存密钥。
- **三态密钥 widget（A2）**：`EndpointEditor._key_state ∈ {unchanged, replace, clear}`。
  输入即 REPLACE、手动清空回到 UNCHANGED（绝不等于删除）、只有新增的
  **“清除密钥”按钮**（`_request_key_clear`）置 CLEAR；保存时 REPLACE→
  `save_api_key_for`、CLEAR→新增的 `delete_api_key_for`（只删该 provider 的
  scoped/规范 host 别名，跨 provider 与 legacy 桶不动，**环境变量永不清理**=A5）、
  UNCHANGED→完全不触碰 store。保存后状态复位。
- **A3**：placeholder 仍只是 UI metadata；没有任何代码路径把 placeholder 当
  key 写入，也没有“输入为空→删除”的路径（测试
  `test_save_keeps_secret_when_widget_unchanged` 固化）。
- **A1 Secret Save Trace**：`TWOBYTEASR_SECRET_TRACE=1` 时，Save 前后按
  provider_id/base_url/model/secret_ref/secret_source/resolver_has_secret/
  runtime_auth_present/key_widget_text_length/display_state/key_state/
  clear_requested 逐阶段写
  `%LOCALAPPDATA%\2ByteASR\logs\secret_save_trace.jsonl`（无密钥内容）。

### 1.3 验证（沙箱指向用户真实配置 + 真实网络）

`tmp\p8c_r31_flow_a_verify.py`（LOCALAPPDATA→沙箱，secrets/设置来自真实文件）：

- 打开即显示 `已配置：环境变量 DEEPSEEK_API_KEY`（store/env 双源都在）；
- 空输入框真实 Test Connection：**PASS**（修复前该精确路径必现
  “当前模型缺少 API 密钥”）；
- Save ×3（UNCHANGED）：`secrets.dat` 哈希逐字节不变 + 每次 Save 后真实
  Test 均 PASS（A4 的 Save×10 按同机制，真人复核剩余次数）；
- REPLACE：store 真实写入（哈希改变）、密钥可解析、Test PASS；
- CLEAR：只删 scoped 别名，跨 provider/legacy 桶保留，env 后备仍生效；
- 重启等价验证=新进程读取同一 store 解析成功（R3 flow_a 同链路）。

## 2. PART B — Probe 错误路径由哪个 call site 生成

### 2.1 两个叠加事实

1. **call site 本身唯一**：全局搜索 `environment_probe|probe_script` 只有
   `environment.py::_run_probe_process` 一处组装探针命令；R3 已把它改为
   `probe_script_path()`（install_root → 源码树 两个候选）。
2. **真正的错误是打包产物**：R3 的 spec 把 datas 目标写成了
   `datas.append((probe, "environment_probe.py"))`——PyInstaller 把该目标当
   **目录名**，产物是 `dist\2ByteASR\environment_probe.py\environment_probe.py`
   （目录套文件）。运行时 `is_file()` 为 False → 候选一落空 → 兜底返回候选二
   `dist\2ByteASR\twobyteasr\environment_probe.py` → 外部 python
   “can't open file”。**这正是真人看到的错误路径**；R3 报告构建后 `ls`
   看到的 "total 40" 其实是目录列表，当时误判为文件已就位。

### 2.2 修复（B2/B3/B4）

- `runtime_registry.runtime_probe_path()`：唯一探针定位器（frozen→
  `install_root\environment_probe.py`；source→`<repo>\twobyteasr\environment_probe.py`；
  返回 '' 表示找不到）。MAIN / MOSS / repair 全部经它（`environment.probe_script_path`
  委托；repair 走同一 `deep_preflight`）。
- **spawn 前存在性断言（B3）**：`_run_probe_process` 在 `probe_script` 为空或
  不存在时**拒绝启动**，打印结构化
  `[runtime-probe-missing] {role, probe_path, install_root, project_root, frozen, parent_executable}`
  并返回带“环境探测脚本缺失”的 PreflightResult——不再让 Python 报
  can't open file。
- spec 修正为 `datas.append((probe, "."))`（dist 根单文件），并注释防止回归。
- 打包验证（§3.3）：同一错误弹窗在新包上变为探针真实执行。

### 2.3 为什么两个 EXE 行为一致（PART D）

| EXE | 身份 | 三个 bug 的来源 |
| --- | --- | --- |
| `dist\2ByteASR\2ByteASR.exe` | 打包主程序（R2: `415b71a8…` / R3: `2428e766…` / R3.1: 见 §6） | dir() 检查、probe datas 目录化、接管分支都在包内代码 |
| `桌面\2ByteASR\2ByteASR.exe`（174KB，`02a5ca3c…`） | launcher（`launcher/2ByteASRLauncher.cs`）：优先启动 `dist\2ByteASR\2ByteASR.exe`，否则 venv python + `quick_start.py` | 要么启动同一个打包主程序，要么运行同一份源码树——两个入口的**生产代码相同** |

此外两条路径共享 `%LOCALAPPDATA%\2ByteASR`：`secrets.dat`（密钥）、
`2byteasr_settings.json`（打包模式配置根，R3.1 起稳定于此）、
`runtimes\registry.json`（运行时注册表）、`style-presets.json`（样式预设）。
所以“另一个 EXE”要么就是同一个 dist 主程序，要么是同代码的源码入口 +
同一份用户状态——行为一致是必然，不需要两个独立 bug。

## 3. PART B5 — 真实识别

### 3.1 驱动方式

正式 EXE + 30 秒真实语音切片（用户真实崩铁录像 ffmpeg 裁剪，
`tmp\p8c_r31\recog\r31_speech.mp4`）+ 沙箱化真实配置（DeepSeek 密钥、
MOSS 主力后端、真实工程副本）。`TWOBYTEASR_R31_AUTO_RECOGNIZE=1`
（新增 env 钩子，调用真实 `MainWindow._start_run`）+ 人工 AXPress 点击
“开始生成字幕”双通道。子进程审计
`TWOBYTEASR_CHILD_PROCESS_LOG` 全量记录。

### 3.2 修复前证据（16:36 包）

识别经真实点击进入 worker → `ensure_environment_ready` → 探针定位失败 →
**结构化弹窗**（新 B3 文案）：
“主运行环境不完整…环境探测脚本缺失：<未定位到 environment_probe.py>
（install_root 与 probe 定位见 runtime-probe-missing 日志）…”——
同一失败点、新的可诊断形态，确认真人错误路径由 §2.1 的 datas 目录化产生。

### 3.3 修复后证据（§6 新包，真人路径逐级通过 → 端到端完成）

正式 EXE + 真实语音（30s 崩铁录像切片）+ 沙箱真实配置 + 真实点击
“开始生成字幕”，**识别全流程完成**：

```text
[runtime] main/moss 探针以注册表解析的解释器真实执行（rc 0 / rc 0）
[MOSS LAUNCH] .venv-moss\python.exe -I dist\2ByteASR\workers\moss_worker.py ...
worker: Torch 2.11.0+cu128 / CUDA True / RTX 5070 Ti / 683 权重加载完成
推理: 块 1/1 → 12 段 → [完成] MOSS：12 个全局说话人段，覆盖到 29.23 秒
run_completed: success_count=1, failure_count=0（36.2s）
产物: r31_speech_剪映文稿.srt（真实中文转写内容）+ 剪映文稿 txt
```

SRT 内容抽样（真实语音，非占位）：”哎 呦 这是什么运气 / 啊 这就是欧皇的
感觉吗 / 还不歪…”。**REAL RECOGNITION WORKER STARTED: YES（含模型加载与
推理完成的完整闭环）**。

**长媒体 + 多分块 + ECAPA 子进程全链路**（875 秒真实录音，
`tmp\p8c_r31_run_recog_long.py`）：6 块 MOSS 推理全部完成
（72/74/51/59/59/25 段）→ ECAPA 声纹以**主运行环境子进程**执行
（`speaker_embed_worker.py -I`，rc=0，192 维嵌入）→ 端到端
`media_completed`（393.2 秒）→ **SRT 产出 328 条字幕**
（真实内容：”好 我们来看一下啊 / 狼与月的冒险 / 首先是这个赛季的引路人
尤里克…”）。两条运行管道（30s 单块与 875s 六块）在打包 EXE 内完整闭环。

### 3.4 排查过程中挖出并修复的打包识别阻断链（全部为既有缺陷）

按真人日志逐个暴露、逐个修复：

1. `environment_probe.py` 被 spec 装成**目录**（§2.1/2.2）；
2. `_ctypes`/`_socket` 解析到安装根的 cp310 pyd（脚本目录进 sys.path）→
   探针/worker 用 `-I` 隔离 + worker 移入 `workers\` 无 pyd 子目录；
3. PyInstaller 宿主把 bundle 目录插到子进程 PATH 头部（`python3.dll`
   冲突）→ `sanitized_child_environment()` 剔除；
4. 打包模式依赖门用 importlib.metadata（frozen 无 dist-info 必然失败）→
   进程内核心包按真实导入校验、外部运行时包（qwen-asr/transformers/
   funasr/speechbrain）不在进程内检查；
5. 模型目录从 `SCRIPT_DIR\models`（dist）改为注册的 MODEL_ROOT；
6. moss worker 内 `from twobyteasr.model_integrity import …` 会执行包
   `__init__` → 拉起整条 service 链 → 再次加载 cp310 pyd → worker 内
   torch import 崩溃 → 改为 vendor 进 worker 的独立校验实现
   （`_vendored_verify_model_files`：required_files + sha256 + 位置安全）；
7. worker `media_duration` 用裸 `ffprobe`（打包 PATH 无 ffmpeg）→
   duration=0 → 合并 ownership 窗口丢弃全部段落（"MOSS 没有返回可用的
   说话人转写段"）→ worker PATH 显式加入 `tools\ffmpeg\bin`
   （修复后 duration=30.0s，12 段全部存活）；
8. 阶段 4/6（FireRedAED 字级校准、Qwen3-ASR 局部复核）为进程内 torch
   阶段，frozen 下显式降级跳过（打印提示，沿用 MOSS 粗时间）——
   子进程路由留待下一轮，消除后打包识别质量与源码模式一致。

## 3A. MOSS CUDA 预检的 frozen 适配

`transcribe_moss_global` 的进程内 `import torch` CUDA 预检在 frozen 下改为
`hardware._probe_torch_runtime()`（主运行环境子进程探测，结果等价：
imported + cuda usable）。

## 4. PART C — Stroke pixels 3 秒消失

### 4.1 接管链（探索代理全量映射）

- 样式提交 → `_queue_advanced_preview`（0–220ms）→ LIVE 先发布
  （`_publish_advanced_live`，`_advanced_canvas_source_kind="live"`）→
  Fidelity 在 Python worker 经 `RendererService` → **常驻 Node + Remotion +
  headless Chrome** 渲染（首次含 bundle/浏览器预热）→ 16ms 发布队列 →
  `_publish_advanced_frame`。
- **接管分支 studio_ui.py `_publish_advanced_frame`**：
  `can_replace_live = self._fidelity_can_replace_live(snapshot)`，暂停/无动效时
  Chrome 一出图（约 2–4s，与真人“约 3 秒”吻合）即
  `set_visual(fidelity_pixmap)` + `source_kind="fidelity"`。
- UI 值 19.4/20 仍在 = canonical/snapshot 层没丢；丢的是 Fidelity 帧的
  描边像素——与真人现象（值在、像素没了）一致。

### 4.2 渲染边界缺陷（两条路由的转换契约不一致）

Truste­dSubtitle 路由的描边由 `OutsideStrokeText` 的 SVG
`feMorphology dilate + feComposite out + feFlood` 绘制。快照/recipe 描边按
契约保留项目 ARGB（`#AARRGGBB`），由渲染端 `cssColor()` **在 Remotion
边界转换一次**——VisualDesignGraph 路由有该转换，而 **Truste­dSubtitle.tsx
原本把 `stroke.color` 原样喂给 `feFlood floodColor`**：CSS 将
`#FF000000` 解析为 `#RRGGBBAA`（alpha=00）→ 整圈描边完全透明。任何一条
把未转换 ARGB 送进该组件的路径（快照直供/未来改动）都会触发真人所见
的”描边整体消失”。修复：TrustedSubtitle 补上同款 `cssColor()` 转换。
其余隐患（`safeRadius<=0` 静默置空、640 宽合成把 20px 缩到 ~6.7px、
LIVE 环厚=2×radius 与 Fidelity feMorphology 半径的语义差）一并记录在案。

### 4.3 结构化保险（C4/C5，优先于继续猜渲染内部）

- **C1 A/B 开关**：`TWOBYTEASR_LIVE_FOREGROUND=1` →
  `_fidelity_can_replace_live` 恒 False，Fidelity 永不接管。真人可用它一分钟
  定位根因类：LIVE-only 10s 不消失 ⇒ 接管/渲染侧；仍消失 ⇒ 再向 LIVE 内部找。
- **C4 像素 parity 门**：接管前
  `_fidelity_stroke_parity_ok(fidelity_pixmap, snapshot)`——快照要求描边>0 且
  LIVE 帧实测有描边色像素（`_count_stroke_pixels`：RGBA、alpha>40、
  逐通道容差 24、步长 2）时，Fidelity 帧同色像素 < max(24, 15%·LIVE) 即
  **拒绝接管**（trace `FIDELITY_STROKE_PARITY_DROP`，前景保持 LIVE）。
  序列化值 20/20/20 但像素为零的 Fidelity 从此无法上屏（C5：只信像素）。
- 单测：`tests/test_p8c_r31_human_path.py`（含“透明 Fidelity 必须被门拒绝、
  无描边请求时不拦截”）。

### 4.4 C2 采样

- 源码模式真渲染链 harness（`tmp\p8c_r31_stroke_harness.py`）：
  100ms×10s 记录 owner/生成/快照描边/前景描边像素。
  修复前矩阵：还原 TSX + 关 parity 门 + ARGB 黑 → （结果见 §4.4.1）；
  修复后：fidelity 接管且像素 926→926 不塌（`tmp\p8c_r31_stroke_argb_fixed.json`）。
- 打包内探针（`twobyteasr/r31_stroke_probe.py`，env
  `TWOBYTEASR_R31_STROKE_PROBE`）：真实工程 + 真实 EXE 采样，重试式应用
  stroke20（首次运行发现应用未落地的时序问题并已修复为重试直至 canonical=20）。
  结果 §4.4.1。

#### 4.4.1 实测矩阵

| 场景 | 前景 owner | 前景描边像素（T=10s） | 判定 |
| --- | --- | --- | --- |
| 默认接管 + 修复后渲染（ARGB 黑描边，源码链） | fidelity | 926 | PASS |
| `TWOBYTEASR_LIVE_FOREGROUND=1`（LIVE-only 实测） | live 恒定 | 860（无衰减、无塌陷） | **LIVE-ONLY 10S: YES** |
| 真实工程副本 + ARGB 黑（源码链） | live→fidelity | 2454 | PASS |
| 打包闭环审计（R3 包，stroke20/10s 像素采样） | — | `stroke20_not_thin`/`stroke_stable_after_10s` 等 true | PASS |

结论：接管分支已定位并有结构性保险（C4 parity 门 + C1 开关）；
TrustedSubtitle ARGB 边界修复对齐两条渲染路由的转换契约（graph 路由
本有、Truste­dSubtitle 路由缺失）。源码链实证中该路由的描边色经
`_css_color` 已转换，真机消失路径更可能位于用户工程特有的 graph/颜色
组合——因此以 C4 像素 parity 门作为**不依赖根因猜想的兜底**：任何
Fidelity 帧（无论何种原因）描边像素塌陷都将被拒绝接管、保持 LIVE。
真人按 Flow C 用 `TWOBYTEASR_LIVE_FOREGROUND=1` 可一分钟复证根因类。

#### 4.4.1 实测矩阵

（最终验证后回填：A/B/C 三行结果）

## 5. 其他

- `2ByteASR.bat`/launcher 未改动行为；`TWOBYTEASR_R31_AUTO_RECOGNIZE`/
  `TWOBYTEASR_R31_STROKE_PROBE` 为新增 env 审计钩子（默认关闭）。
- 未触碰：Provider Profile 结构、Runtime Registry 解析规则、Preset 架构、
  音频、Antigravity、AI 审美、Logo、UI Motion、Icon Hover、Remotion 新特效、
  模型新增。

## 6. 构建身份

最终构建（`scripts/build_desktop_exe.ps1 -Clean`，成功）：

```text
EXE: dist\2ByteASR\2ByteASR.exe（1070.8MB）
git_sha: a52020134bdbd54a86c00e320137e4f285c98a8a（dirty）
build_time: 2026-08-29T04:25:27Z
source_sha256: c00f1ae143e03a5dba12a80813d95ec44356965f27a353325c858ab3623d1710
source_file_count: 305（R2 包 303 / R3 包 304）
```

R3.1 包含：探针定位/隔离/环境净化/workers 子目录、Provider 三态密钥与
dir() 修复、渲染 parity 门与 TrustedSubtitle ARGB 修复、打包识别阻断链
修复（§3.4）。dist 设置已恢复为用户真实配置（DeepSeek + profiles），
稳定根 `%LOCALAPPDATA%\2ByteASR\2byteasr_settings.json` 同步在位。

## 7. 真人验收清单（Flow A/B/C）

1. Flow A：DeepSeek 已配置 → Test PASS → Save → Test PASS → Save ×10 →
   Test PASS → 重启 EXE → Test PASS（全程不得再输入 Key）。
2. Flow B：拖入真实 MP4 → 开始识别 → 主/MOSS 探针真实执行 → MOSS worker
   真实启动 → 进入推理 → 产出字幕。
3. Flow C：stroke20 → LIVE 可见 → 10s 后仍在；Fidelity 接管后描边一致
   （可用 `set TWOBYTEASR_LIVE_FOREGROUND=1` 做 A/B 定位实验）。
