# 繁體中文、文字复核真正运行、Mac 上的 MOSS / FireRed、并入日常程序（第三轮）

日期：2026-10-14 起。分支：本机 `claude/no-cuda-r2-20261014`（接在[第二轮](2026-10-14-no-cuda-cloud-round2.md)之后）；Mac 计时用的公开分支 `ci/macos-local-models-20261014`（公开 `main` + 两个 worker、锁定文件、计时脚本、工作流程）。

## Goal

用户 2026-10-14 凌晨的第二份需求：

1. 加繁體中文界面，与简体分开。
2. 推送分支到 GitHub，在付费 Mac 上测：Mac 的显卡（MPS）或 CPU 能不能流畅跑 MOSS 与 FireRed；剪辑和导出流畅、用起来没问题；MLX 与 MPS 都要测。
3. 本机已存的 API 在软件内运行可尽管用（用户自设预算上限）。
4. 修文字复核（校对）的错误。
5. 全部并入日常程序，再更新、推送、测试，不用停下来询问。

## Non-goals

- 不改 `.2byteasr` 工程格式、识别结果 schema、settings 既有键含义。
- 不公开 Release、不上传安装包（用户只要求推送分支、并入日常）。
- 不把密钥写进文件、日志、截图、仓库或安装包；真实调用只经程序自己的路径读取已存密钥（只读）。
- 不碰新手引导会话（dde421）正在改的文件；打包时用它“可冻结”的版本。

## Acceptance criteria

1. 设置里可选“繁體中文”，界面、Qt 标准按钮、API 教程都是繁體（台湾用词）；字幕、文件名等用户内容不转换；之后新增的界面文字没翻译时也按字转换，不会冒出简体。
2. 文字复核在执行前摘要里写清会上传什么、另计费用，实际执行与摘要一致；测试防止探测条件再写回 lambda 内。
3. Mac（GitHub 的 Apple Silicon runner，标准与付费大型各一）上：MOSS 与 FireRed 用 MPS 与 CPU 实际跑完，记录 PyTorch 是否看得到 MPS、速度（实时倍数）、内存、文字正确率；MLX 识别与对齐计时；安装版程序的云端流程、钥匙串、首页→工作台、编辑与导出检查。
4. 本机真实付费调用（百炼两种上传、Qwen3-ASR、OpenRouter）通过，报告里没有密钥。
5. 日常程序（`dist/2ByteASR`）换成含本轮 + 新手引导会话 + 其他已完成工作的候选版：先在私有桌面跑 API 设置、云端流程、对齐与新手引导的真实窗口检查，比对 PYZ 模块与源码一致，保留上一版可回退。
6. 现状、近期变化、能力矩阵、已知问题更新；文档库 build + check 通过。

## Current state（2026-10-14 02:30）

- 已提交：`26d8554e`（繁體中文、文字复核运行、MOSS/FireRed 设备选择、Mac 计时脚本与工作流程）、`1f56bdc9`（临时上传 400 修正）。
- Mac 计时：run `38447238738`（macos-15）与 `38447244284`（macos-15-xlarge，付费）运行中。
- 日常整合等新手引导会话通知“可冻结”。

## Tasks

- [x] T1 繁體中文：`scripts/make_zh_hant.py`（OpenCC s2twp + 覆盖表）、`i18n` 单字备用、Qt `zh_TW`、教程 `.zh-Hant.md`、`i18n_locales check`。
- [x] T2 文字复核探测修正 + 执行前摘要写上传与费用（`26d8554e`）。
- [x] T3 MOSS / FireRed `--device auto|cuda|mps|cpu`；Windows CUDA 行为不变（本机复测）；CPU 本机实测。
- [x] T4 真实付费调用（本机已存密钥，`scripts/live_cloud_check.py`）；修临时上传 400（`1f56bdc9`）。
- [x] T5a Mac 本地模型计时（MPS / CPU，标准与付费大型 runner）：见 Findings。
- [x] T5b Mac 安装版检查（r5g `f773bf86`, run 38505949233 起在标准 runner **全部通过**，见 Progress）：第一轮（`1ccefdb9`）、第二轮（r5 `9419490f`）找出并修好 MLX 哈希、MLX 下载器缺 requests、钥匙串探测 HOME、下载按钮点击、首次教学遮罩、测试收尾崩溃；第三轮（r5b `ff3d2bc3`）运行中。
- [x] T6 日常整合：r1 中止（指纹在对方还原文件前取得）、r2/r3/r4 因发现问题作废，**r5 于 04:07 换入**（见 Progress）。
- [~] T7 文档：能力矩阵、现状、近期变化、已知问题、待办已更新（Mac 安装版第三轮结果待补）。

## Findings

- GitHub 文件写明它的 arm64 macOS runner 不支持 MPS（虚拟化框架没有 GPU 直通）；计时脚本照实记录 PyTorch 回报的 `mps.is_available()`，不假设。
- 百炼临时上传第一次真实调用被 OSS 以 400 拒绝：`requests` 对没有 `tell()` 的上传体同时送出分块与 `Content-Length`。加 `tell()` 后真实通过。

- 2026-10-14 真程序繁體巡检（私有桌面）：`translate()` 只转换有英文翻译的键，没英文翻译的说明与拼接字串（API 栏位提示、地域、计数单位、下载进度）留着简体。改成生成器把程序里所有中文字面量（含 `常量 + '…'` 拼接）转成 `zh-Hant-literals.json`，只在选繁體时载入；程序自己拼的字用 `ui_literal()`。改后巡检 0 处，简体模式反查 0 处误转。
- `build_release.py` 的快照不含 `docs/api-setup`：候选版的 API 教程显示“找不到教程文件”。API 真实窗口检查原本不看教程内容，所以没抓到；已补快照与检查项。
- Mac：GitHub 的 arm64 虚拟机上 PyTorch 2.11 报告 MPS 可用（与 GitHub 文件说法不同）。大型 runner（虚拟 M2 Pro）4 分钟两人中文：MOSS MPS 176 秒 / CPU 256 秒，FireRed MPS 142 秒 / CPU 895 秒，错字率 MOSS 0.9%、FireRed 0.2%；标准 runner（虚拟 M1、7 GB）MOSS 因可用内存约 1 GB 在开始前拒绝，FireRed MPS 807 秒 / CPU 1893 秒。
- Mac 安装版：`.app`/DMG、安装、空白工程、搬移启动、硬件探测、云端整条流程（第二轮起）通过；MLX 准备必定失败的两个原因（`mlx-metal` 哈希、下载器需要 `requests`）已修；Qt 模拟点击在 Mac 上没送达刚出现的下载窗口按钮；全新资料夹的首次选择与 20 步教学遮罩挡住首页开始；工作台编辑流畅（拖动每帧 11–29 ms），导出在检查里报“素材不存在”待诊断。
- 设置向导（含无边框下拉弹出窗口）留给 Python 循环回收时进程崩溃（Windows 0xC0000374 / macOS SIGSEGV）；测试改为显式删除，程序端根因另开任务。

## Decisions

- 繁體中文由简体原文自动生成（OpenCC s2twp，台湾用词）+ 少量覆盖，不手工维护第二份；未进表的新文字按单字转换，只作用于已知界面键。
- MOSS / FireRed 在 Windows / Linux 的 `auto` 仍要求 CUDA（不让 Windows 用户在不知情下跑 CPU）；只有 macOS 的 `auto` 才退到 MPS → CPU。

- 并入另一会话已验证的 × 修正（`036ecd4e`）与新手教学批次：用户要求全部整合进日常；只动约定的片段并通知对方。
- 不在本轮把 MOSS / FireRed 做成 Mac 版的安装选项：数字证明能跑，但需要 Mac 运行环境安装、模型工坊入口与整条流程，规模接近一轮新功能；先记录数据与做法。

## Blockers

- 实体 M 系列 Mac（GitHub 虚拟机没有 GPU 直通，MPS 结论只能来自实体机）。

## Progress

- 2026-10-14 02:14 `26d8554e`；02:17 `1f56bdc9`；真实付费调用 4 项通过（见近期变化）。
- 2026-10-14 02:20 推送 `ci/macos-local-models-20261014`，派发两个 Mac 计时运行（两台都成功，见 Findings）。
- 02:43 新手引导会话冻结打包文件。r1 中止；r2 建成后真程序繁體巡检发现漏网简体 → `434b2263`；r3 检查全过但并入 × 修正 → r4；Mac CI 发现教程未打包、MLX 哈希 → r5（`7d7c4307`）。
- r5 候选（私有桌面、隔离资料、离线）：API 设置 28/28、云端 32/32、云端 + CPU 对齐 32/32（`--main-python/--model-root`）、新手教学 32/5/4、MCP 22/22、工作台效能通过；你的资料目录前后一致。用你的百炼 Key 经 r5 的云端 worker 完整识别一次（33 条、30 条有实测字时间，OSS 对象已删除）。
- 04:07 r5 换入 `dist/2ByteASR`（18332 文件 0 差异），上一版 r3 在 `releases/local-daily-20261014/previous-daily`；原入口复核 API 28/28、云端 32/32。
- 04:20 Mac 修正 `46b72b7a`，推送 `ci/macos-app-20261014-r5b` 并派发标准与大型两台。
- 05:12 付费大型 runner 碰到支出上限（GitHub：spending limit），之后只用标准 runner。05:20 日常换成 r6（r5 + 新手教学高亮与显卡检测线程修正）。
- r5c–r5f（标准 runner）逐个修掉：MLX bfloat16 转 numpy、Mac 首页识别“部分降级”是单模型 + 轻量 VAD 的正常状态、同一素材重新打开卡住（QMediaPlayer 同网址 setSource）、打开时音频端点短暂断线（给 8 秒恢复）、MLX 就绪回执路径。
- 11:20 查出“Qwen3 对齐被 FireRed 文件夹挡住”（没装 FireRed 的电脑没有字时间），源码重现修前 0 / 修后 33 条；r5g 标准 runner **整条检查全部通过**（含云端 + MLX 对齐 6/6）。11:31 日常 r7 建好、检查全过；你正开着兔白，设定关闭 5 分钟后自动换入。
