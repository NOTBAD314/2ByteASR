# Mac 模型工坊加入 MOSS 与 FireRed（2026-10-14）

日期：2026-10-14 中午起。分支：本机 `claude/no-cuda-r2-20261014`（接在[第三轮](../active/2026-10-14-zh-hant-mac-local-daily.md)之后）；Mac 实测用公开分支 `ci/macos-local-20261014-w*`。

## Goal

用户 2026-10-14 中午：“把 MOSS 和 FireRed 加进 Mac 模型工坊”。

Apple 芯片 Mac 上，模型工坊的 MOSS（主力转写 + 说话人）与 FireRed（字级时间轴 / 独立识别）卡片可以一键准备：程序自己下载锁定的运行库与模型，在 Apple 芯片的 GPU（MPS）上实际跑一段内置样本，成功后才登记；之后首页可以选 MOSS + FireRed 在本机识别，不需要 NVIDIA。

## Non-goals

- 不改 Windows CUDA 路线、不改 `.2byteasr` 工程格式、识别结果 schema、settings 既有键含义。
- 不支持 Intel Mac 跑 MOSS / FireRed（没有 Apple GPU，CPU 太慢）；卡片照实写“仅限 Apple 芯片 Mac”。
- FireRed LLM、本地 Qwen3-ASR 1.7B（PyTorch 版）等其他 CUDA 模型不在本轮。
- 不公开 Release、不上传安装包。

## Acceptance criteria

1. Mac（Apple 芯片）模型工坊：MOSS、FireRed 卡片可下载，写明“本地 · Apple 芯片 GPU（MPS）”和内存建议；Intel Mac 显示不可用原因。
2. 准备过程：校验过的 Python 3.12（MOSS）/ 3.10（FireRed，共用主运行库）+ 全部带哈希的依赖；锁定版本的模型；在 MPS 上实际跑内置样本成功后才登记运行库；失败保留上一次可用的登记。
3. 计划与执行：Apple 芯片 Mac 上 MOSS / FireRed 不再被“需要 NVIDIA 显卡”挡住（首页角色卡、执行前检查、新手引导的方案判断）；Intel Mac 与 Windows 无 NVIDIA 维持原样。
4. MOSS 在 8 GB 级 Mac 上：要么能跑（选对精度），要么在开始前说清楚内存不够、该怎么办，不在中途崩。
5. 测试：Windows 上的单元测试覆盖门槛、路由、准备流程（模拟）；GitHub Mac 标准机实测：安装版程序经工坊同一子进程准备 MOSS + FireRed，再跑一次 MOSS + FireRed 识别，回执有说话人与实测字时间。
6. 文档：能力矩阵、现状、近期变化、已知问题；文档库 build + check。

## Current state（2026-10-14 14:40，完成）

- 全部验收标准满足；剩余：实体 Mac 速度、8 GB Mac、Mac 国内来源在大陆网络实测（记在已知问题）。

### 开始时（12:10）

- 日常 r7 已在 12:01 换入（`dist/2ByteASR`），换入后 API 设置真实窗口检查 28/28。
- Mac 工坊目前只允许 SenseVoice CPU 与 MLX；`ModelDownloadDialog.start()` 对其他模型报“本次 macOS 实验仅支持 SenseVoice CPU”。
- 已知数据（GitHub 虚拟 Mac，合成语音 4 分钟）：大型机 MOSS MPS 176 秒 / FireRed MPS 142 秒；标准机（7 GB）MOSS float32 因内存不足被拒（模型以 float32 载入后只剩约 0.8 GB），FireRed 能跑但慢（807 秒）。

## Tasks

- [x] T1 MOSS 在 MPS 上的精度（run `38509966168`，标准机 7 GB）：float32 开始前因内存不足被拒；bfloat16 4 分钟片段 445 秒、float16 398 秒，错字率都是 0.93%、两位说话人都对（与大型机 float32 相同）。**Mac GPU 默认改为 bfloat16**（与 CUDA 路线同精度）。
- [x] T2 MOSS 短音频内存提示：30 秒的片段不再说“需要 3 分钟窗口”（`moss_worker.plan_windows` + 测试）。
- [x] T3 `packaging/macos/requirements-moss.txt`（Python 3.12、与 Windows MOSS 运行库同版本、全部哈希，去掉网页服务包）+ `bootstrap.lock.json` 加 CPython 3.12.13。
- [x] T4 `macos_model_prepare.prepare_local()`：主运行库（复用 SenseVoice 那套）+ MOSS 运行库；下载锁定模型；MPS 实跑样本；成功后登记 `main` / `moss`；回执写入 `model-readiness`。
- [x] T5 入口：`--macos-prepare-local --keys …`（`scripts/macos_launch.py`）。
- [x] T6 工坊：卡片状态、下载对话框路由、Mac 卡片文字（MPS、内存建议）。
- [x] T7 门槛：`recognition_choices.unavailable_on_host`、`hardware.selected_cuda_components`、`ui.py` 提示、新手引导方案判断（新手引导文件属另一会话，先协调）。
- [x] T8 测试（Windows 上模拟 darwin-arm64）：`tests/test_mac_gpu_workshop.py` 23 项；相关旧测试更新。
- [x] T9 Mac CI：安装版经工坊子进程准备 + MOSS/FireRed 识别回执。**run `38518931474`（`ci/macos-local-20261014-w8`）全部通过**：准备、首页→工作台、导出解码、重启复用；4/4 条字幕有实测字时间。途中 w2 / w5 / w7 依次暴露并修好 4 个问题（见 Findings）。
- [x] T9b FireRed 在 MPS 上 float32 / float16 比较（run `38513551099`）：文字相同、866 个字时间只有 1 个差 40 ms，float16 解码快 2.6 倍 → **Mac 默认 float16**。
- [x] T10 文档与日常整合：能力表、现状、近期变化、已知问题、待办；**日常 r8 14:16 换入**（含新手引导会话的 M11 与英文字幕；大陆下载与 widget_teardown 两轮在快照里拿掉，清单 `tmp/daily-20261014/build-r8/evidence/exclusions.json`），候选版 API 28、云端 32、对齐 32、无 FireRed 对齐 32、新手教学 39/5/4、MCP 22，换入后原位置 API 28。

## Findings

- 工坊卡片下载只送卡片自己的键（MOSS 卡 = `moss`）；Windows 下载脚本会自动带上 FireRedVAD 与 ECAPA。Mac 的 `prepare_local` 现在同样补齐（另一会话 db28a8 发现）。
- 引导文件（uv / Python）只从 GitHub、pip 只走 pypi.org，大陆网络慢：接上 db28a8 的 `download_sources.bootstrap_urls` / `pip_index_urls`，逐个来源试、每次核对锁定 SHA-256，pip 只在全部带哈希的安装上换源。
- Mac 实机流程依次暴露的问题（均已修、各有测试）：① MOSS 运行库检查导入 speechbrain，torchaudio 2.11 下导入即报错（worker 并不用它）；② 识别队列的环境预检对 moss 角色一律做 CUDA 严格检查 → Apple 芯片改查 MPS；③ FireRed 时间轴阶段的运行环境探测要求 `cuda_available` → darwin 上 FireRed 不要求；④ FireRed float16 选项在 `TimedFeatures.__call__(self, *args)` 里读到被遮住的 `args`。
- `tests/test_environment_preflight.py` 3 项失败是既有问题（测试自建 venv 缺 speechbrain / psutil，已记在已知问题），与本轮无关。

- MOSS 包本身（`third_party/MOSS-Transcribe-Diarize`）依赖 fastapi / uvicorn，只给它自带的网页界面用；worker 不需要。Mac 运行库只装 worker 用到的包，MOSS 源码直接复制进运行库的 site-packages（纯 Python）。
- 模型输入在 MOSS 模型代码里会转成编码器的精度（`input_features.to(dtype=encoder_dtype)`），所以 MPS 上 bfloat16 / float16 不需要 autocast。

## Decisions

- Python 3.12.13（build 20260414，与 Windows MOSS 同版本）来自 uv 0.11.7 自带的官方下载清单，SHA-256 写进 `bootstrap.lock.json`。
- 依赖版本以 Windows MOSS 运行库的锁定表（`scripts/runtime_package_hashes.json` 的 `moss|3.12.13|cpu`）为约束，用 `uv pip compile --python-platform aarch64-apple-darwin --python-version 3.12 --generate-hashes --only-binary :all:`（macOS 15）生成。

## Blockers

- 付费大型 Mac runner 已到用户设的支出上限：只用免费标准机（7 GB、3 核虚拟 M1）。

## Progress

- 12:10 计划建立；T2 完成（测试 32 passed）；T1 已派发。
- 14:40 T9 通过（run `38518931474`）；日常 r8 换入；文档更新；计划移入 completed。
- 13:10 T1 结论 → MPS 默认 bfloat16；T3–T8 完成，提交 `d00834a9`（`claude/no-cuda-r2-20261014`，model_workshop.py / onboarding.py 只含本轮区块）；新手引导会话同意并由我加 onboarding.py 三处；T9 / T9b 派发。
