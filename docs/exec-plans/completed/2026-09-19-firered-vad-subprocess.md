# 2026-09-19 FireRedVAD 子进程路由（frozen 启用 VAD）

## Goal

frozen EXE 下 FireRedVAD 真正生效（当前必然回退轻量静音检测）。
日志证据：`[提示] FireRedVAD 不可用，自动改用轻量静音检测：No module named 'soundfile'`。

## 背景 / 根因

- `detect_firered_vad`（moss_firered_pipeline.py）原在 **GUI 主进程内** import
  `fireredasr2s.fireredvad`；import 链需要 soundfile(第9行) → kaldiio → kaldi_native_fbank → torch(第13行)。
- frozen GUI 按 spec excluded_modules 无 torch 全家桶 → 必然 ImportError → 上层 except 回退轻量检测。
  代码注释本就挂着 TODO："待 VAD 子进程路由落地后消除"。
- FireRedASR-AED 已是同架构（`firered_aed_worker.py` + `resolve_runtime_python("main")` 子进程），VAD 照搬。

## Non-goals

- 不改 VAD 阈值/config（保持进程内版数值）。
- 不改轻量检测与 moss 主力的失败语义（moss+dev 失败仍 raise）。
- 不动 EXE 重建流程（dist 手工补拷 worker 立即生效，下次构建 spec 自动带上）。

## Acceptance criteria

1. ✅ `.venv-main` 能 import soundfile/kaldiio/kaldi_native_fbank/textgrid + fireredasr2s.fireredvad（third_party 路径）。
2. ✅ `firered_vad_worker.py` 用 `.venv-main` 实跑真模型（models/FireRedVAD/VAD）+ 真音频
   （用户缓存统一音频 60s-180s 段）→ **34 个人声区间 / 311ms**（dist workers/ 布局）。
3. ✅ dist 布局（dist/2ByteASR/workers/ 副本，sys.path 语义与真实 spawn 一致）下 worker 跑通。
4. ✅ GUI 侧 `detect_firered_vad` spawn 链路实跑：34 区间、日志格式与原版一致；
   失败路径异常含 stderr 尾部（rc≠0 → RuntimeError，上层回退轻量的提示能显示真因）。
5. ✅ 单测回归：test_environment_preflight 33 过（含 fixture 补 textgrid）；pipeline 相关 35 过。
6. ✅ spec 根级清单 + workers/ 循环含 firered_vad_worker.py；lock environments.main 含四包。

## Tasks

- [x] 定位根因（frozen GUI 无 torch；import 顺序 soundfile 先于 torch 掩盖了真因）
- [x] .venv-main 安装 textgrid（soundfile/kaldiio/kaldi_native_fbank 本就已在）
- [x] 新建 firered_vad_worker.py（argv: --wav --model-dir --output；third_party + root 进 sys.path；原子写 JSON）
- [x] detect_firered_vad 重写为子进程 spawn（resolve_runtime_python("main")；写临时 wav；解析 JSON；stderr 透传）
- [x] dependencies.lock.json environments.main.packages 补四包（repair 契约持久化）
- [x] spec 两处补 worker；dist 根 + dist workers/ 手工补拷
- [x] 端到端验证（GUI 侧链路 + dist workers/ 布局双跑）
- [x] 单测回归（preflight+workshop 33 过；pipeline 相关 35 过）
- [x] wheels/ 补 textgrid wheel（gitignore 本机资产）；测试 FIRERED_CHAIN 补 textgrid==1.6.1
- [x] PROJECT_STATE + 提交

## Findings

- import 链（fireredvad/core/audio_feat.py）：soundfile → kaldiio → kaldi_native_fbank → torch，
  utils/io.py 另需 textgrid。frozen 下先报 soundfile 是 import 顺序造成的表象，真因是 GUI 进程无 torch。
- **`.venv-main` 本来就有 soundfile/kaldiio/knf**（前人装过），只缺 textgrid——"装 soundfile"本身治不了病，
  因为 VAD 在 GUI 进程跑、看不到 .venv-main 的包。子进程路由才是正解。
- `.venv-firered-llm` 依赖已齐（lock environments.firered_llm 含全套），但存在性取决于用户装过 LLM 模型；
  统一走 `main`（与 AED worker 一致、frozen 必有）。
- runtime_registry 无 pip 安装逻辑（repair=发现/注册 venv 位置）；lock environments 是部署契约，
  `deep_preflight` 按 packages 清单**逐包校验 installed**——lock 加包后测试 fixture 的健康 main venv
  也必须装齐（FIRERED_CHAIN 加 textgrid + wheels/ 放 wheel）。
- workers/ 副本启动时 sys.path[0]=workers/，必须 `sys.path.append(root)`（root 回溯 dist/仓库根）才能
  import twobyteasr——asr_api_worker.py 同款模式。
- 用户素材缓存 `%LOCALAPPDATA%\2ByteASR\cache\7795d4d5.../audio_16k.npy`（1799s 统一音频）是端到端好素材。

## Decisions

- **统一子进程**（不保留进程内快速路径）：dev/frozen 行为一致；GUI 进程永不加载 VAD 模型；单一代码路径。
- VAD 运行时 = `resolve_runtime_python("main")`，与 FireRedASR-AED worker 对齐。
- "FireRedVAD 没有检测到语音" 保持 raise 语义（上层回退轻量检测，与现状一致）。
- lock environments.main 补四包版本 = .venv-main 实装版本（soundfile 0.14.0 / kaldiio 2.18.1 /
  kaldi_native_fbank 1.22.3 / textgrid 1.6.1）。

## Blockers

无。

## Progress

- 2026-09-19：定位根因 + 建计划。
- 2026-09-19：全部完成。端到端：GUI 侧 spawn 链路 34 区间；dist workers/ 布局 34 区间/311ms；
  回归 preflight+workshop 33 过、pipeline 相关 35 过（basetemp 须指仓库 tmp/——系统临时目录触发
  fixture 路径保护断言，是存量环境约束非本轮回归）。
