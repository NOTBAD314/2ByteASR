# 2026-10-28：Mac 上已下载的 Qwen3 对齐模型，首页仍显示「需要下载」

**状态：源码已修（分支 `claude/mac-mlx-ready-20261028`，底 `94143745` = 17:24 日常源码 `88519332` + 文档），未打包；日常、Mac 版和公开版都还没有，真 Mac 没试。**

## Goal

Mac 用户截图：「字幕时间轴」卡写着 `mlx_qwen_aligner`「需要下载 · 安装模型」，开始栏「开始前还需处理：字幕时间轴」，而模型已经下载好了。查清是不是只有 Mac 才有，修正判断。

## Non-goals

不改模型下载、安装位置、模型清单（`installed_model_keys` / 注册表扫描）和识别流程；不改卡片外观；不打包、不发布。

## Acceptance criteria

1. 离屏测试在旧代码上抓到问题，新代码通过。✅（新 9 项，旧代码 6 项失败）
2. 相关测试文件逐个运行，新旧失败项相同。✅（27 个文件，新旧都是同样 36 项）
3. 真实窗口里卡片和开始栏显示正确。✅（Windows 真实窗口内模拟 Apple Silicon：新 9/9，旧 0/9）
4. 真 Mac 实测。❌ 未做（需要 GitHub Actions 虚拟 Mac，等你同意）

## Findings

- **只有 Mac 有**：`MainWindow.recognition_role_state`（首页三张识别卡和工作台「识别字幕」面板共用）里有一份手写的 `required` 表（每个选择需要哪些模型文件），漏了 Apple Silicon 的 `mlx_qwen3_asr`、`mlx_qwen3_asr_1_7b`、`mlx_qwen_aligner`。查不到就当没装，所以这三个永远「需要下载」。下拉框自己的 `PRIMARY/REVIEW/TIMELINE_MODEL_CHOICES` 里有它们，所以下拉框能选、识别也能跑，只有卡片和开始栏错。Windows 上没有 MLX 选项，不受影响。
- 卡片短名字表也没有 `mlx_qwen_aligner`，所以名字显示成内部键名（与截图一致）。
- 日语、英语等（`ALIGNED_LANGUAGES`）时，卡片把时间轴一律换成查 `qwen_aligner`（CPU/CUDA 版）的文件；而识别时 `run_qwen_aligner_worker` 看到 `mlx_qwen_aligner` 就走 MLX。Mac 上没有 CPU 版，所以这些语言也会误报「需要下载」。
- 开始栏只是提示，不拦开始；识别本身不受影响。

## Decisions

- `required` 直接由三份 `*_MODEL_CHOICES` 生成，不再另抄一份（`api` / `off` 本来就在查表前处理）。
- 选了 `mlx_qwen_aligner` 时，对齐语言也按它自己的文件判断（与 MFA 跑日语同一处）。
- 卡片短名：`mlx_qwen_aligner` → 「Aligner」（同 Windows 的 Qwen3 对齐），MLX Qwen3-ASR → 「Qwen3-ASR 0.6B / 1.7B」。GLM-ASR Nano、Canary-Qwen 也缺短名（显示键名，就绪判断不受影响），不在本次范围，记进已知问题。

## Progress

- `1db83ba8` 修正 + `tests/test_mac_mlx_home_readiness.py`。
- `6835ddd7` 真实窗口检查 `scripts/verify_home_mlx_readiness_headed.py`（场景 `home-mlx-readiness`）：私有桌面、隔离资料、离线；在真实程序里模拟 Apple Silicon、用户的方案（FireRed、Qwen3 对齐 MLX、SenseVoice）和这三个模型，读卡片与开始栏（中文、日语）。新代码 9/9，旧代码 0/9。
- 证据：`tmp/mac-mlx-ready-20261028/`（`probe/` 测试汇总，`source/tmp/headed-new`、`base/tmp/headed-old` 截图与结果）。
