# 超长录播在 MOSS 自动分段前超过输入上限

## Goal

2026-10-17：用户补回 0.7.5 原始报告，确认 RTX 5060、12939.349 秒音频在 `run_windows → prompt_inputs` 抛出 `Prompt/audio sequence exceeds max_length=131072`。模型已加载、空闲显存约 5.146 GiB、generation_attempts=0。修好分段前的整段预处理，让输入超过模型上限的素材也能先规划再逐段处理；准备尽可能小的 0.7.5 用户修订文件。

## Non-goals

- 不改识别结果/设置/工程格式，不增加模型上限、不截掉音频、不自动换识别模型。
- 不声称复现用户实际语音、跨段识别准确率或 5060 整机表现；用户只给了报告。
- 不更换日常程序、不发布新版本、不写用户数据。

## Acceptance criteria

1. 输入 token 数在提取整段音频特征前计算，计算与锁定处理器的真实输出一致（整块/尾块/时间标记）。
2. 207029589 样本的反馈案例先分窗，每窗有足够上下文和输出额度；真实处理器不再收到超限整段。
3. 短音频保持原始完整输入、一次处理与一次生成；模型只加载一次；相邻窗仍重叠 20 秒。
4. 回归测试、真实处理器前后对照、短音频实际模型检查；与 0.7.5 隔离分支同步并提交。
5. 若单 worker 修订能独立装入现有 0.7.5，则提供有版本校验/备份的本地补丁与最短操作；否则明确说明限制。

## Current state

已修正并准备本地小补丁，未发布完整新版、未换日常。原容量规划本身能分窗，但先调用 processor(audio=整段,max_length=131072) 取实际 token 数，超过约 2.7 小时的输入先在处理器失败，规划永远到不了。原测试 Processor 没执行 max_length 检查，三小时的单测因此漏检。现在计数仅用样本数与锁定 tokenizer，真实特征提取只发生在计划后的窗口中。

## Tasks

- [x] 新增轻量 token 计数，先计划再按窗口提特征，补失败类型提示。
- [x] 补会拒绝超限输入的回归与实际处理器/模型验证。
- [x] 准备 0.7.5 小补丁、验证安装/恢复与外部 worker 入口。
- [x] 更新相关文档；在隔离分支提交本轮修订。

## Verification strategy

保留原始失败与改后证据于 tmp/moss-context-overflow-20261017；使用本机已安装的锁定处理器/模型，不联网。报告只提取必要事实，不复制用户路径/整份报告到提交。GPU 测试顺序运行。补丁安装只在 tmp 合成安装目录测试，不改本机日常或用户配置。

## Findings

- 报告完整异常足以锁定这次根因，不是当前看到的 CUDA OOM/1455。
- 原始测试期待「规划先处理整段」，需要改成真实处理器限制下的正确行为。

## Decisions

- 遵循既有 ADR 0110 的分窗政策，只修正 token 计数的时机与方法，不改变上下文上限或模型输入内容。

## Blockers

- 用户原始视频未提供；其机器上的全片完成还需补丁后复测。

## Progress

- 2026-10-17：读取用户报告与 0.7.5 worker，定位输入上限异常发生在规划前。
- 2026-10-17：共享源码 57 项相关回归通过。真实处理器用 207029589 个合成样本复现原异常，算出 172545 输入 tokens；按报告 5.146 GiB 可用显存分成 18 窗，18 窗全部通过真实特征处理与上下文/输出预算检查。10 个块尾、时间标记边界与真实处理器计数一致。
- 2026-10-17：原始 0.7.5 和修订 worker 在同一 5.47 秒合成语音、同一锁定模型上实际生成；原文和所有 segments 完全相同，均一次生成完成。本机 RTX 5070 Ti，不冒充用户 RTX 5060 实测。
- 2026-10-17：隔离分支第一次回归 56 通过、1 失败，原因是复制的测试仍用了迁移后的 reporting 路径；只调整测试导入回 0.7.5 平铺路径。已确认公开载荷与分支原 worker SHA256 相同，可仅替换 workers/moss_worker.py。
- 2026-10-17：最终隔离分支 `test_moss_long_audio_windows`、`test_moss_full_context`、`test_moss_worker_failure`、`test_moss_hotfix` 合计 65 项通过；源代码正常完成页的 5 类失败真实窗口通过并查看截图。诊断提示仍需未来完整打包才进入公开 GUI，小补丁仅修 worker。
- 2026-10-17：补丁安装器在中文/空格路径检查安装、重复安装、恢复、错误版本/worker/载荷/备份/清单拒绝。测试期间修正 Windows PowerShell 的 BOM 编码、哈希命令可用性与 null 字符串互操作问题，制包器修正含版本号的 ZIP 文件名；失败草稿归入 tmp，交付目录只有最终版。
- 2026-10-17：最终 ZIP 解压到 tmp，使用发布版真实 EXE/版本文件/worker 建最小安装副本，安装→重复安装→恢复→再安装全部通过；按打包版 `python -I -X utf8 workers/moss_worker.py` 运行真实 5.47 秒语音成功，与原版原文相同。用户实际长语音未提供，不能宣称在其 5060 上全片验收。

## Evidence and delivery

- 本机证据：`tmp/moss-context-overflow-20261017/processor-result.json`、`model/comparison.json`、`package-check/result.json`、`headed/result.json` 与截图。长输入使用与用户相同的 207029589 样本数的合成音频，真实 processor 跑全部 18 窗，生成测试是短语音。
- 隔离提交分支：`codex/moss-worker-failure-20261017`，基于公开 `v0.7.5` 和前一诊断提交 `ff240949`。共享工作区的未发布功能未带入 worker。
- 最终交付：`releases/2ByteASR-0.7.5-MOSS-LongAudio-Fix.zip`，23566 bytes；SHA256 `79703894cacc91025a18d3ea7ed5b89431e96498b50cac3e52d0a7eeb0e4c078`。worker 原哈希 `a84ebbfe…`、修订哈希 `0988e6a6…`，安装前校验并备份，文件写入后原子替换。
- 用户操作：退出软件 → 解压 ZIP → 双击 `install.cmd` → 重开软件重试失败项；原任务不在时重新导入开始。自定义安装目录可把实际 `2ByteASR.exe` 拖到 `install.cmd`。不需重装模型。`restore.cmd` 恢复原 worker。
- 可重建：`scripts/build_moss_long_audio_hotfix.py --original <发布的workers/moss_worker.py> --patched <隔离分支moss_worker.py> --output <全新目录>`；构建时反向比对，拒绝带入本轮之外的 worker 修改。未使用通用旧 hotfix 全量清单。
- 验收 1–5 均有上述证据；用户原片完整成功仍是交付后待反馈项，不属于已验证结果。
- 文档：共享库 `document_library.py build/check` 通过（1300 篇）；公开 0.7.5 分支缺原有 `docs/document-library-overrides.json`，其目录构建/检查无法运行，保留该既有缺项，不为这次补丁扩建公开文档系统。
- 公开分支正常 GUI 入口另跑 `scripts/verify_moss_failure_headed.py --output tmp/moss-context-overflow-headed`：5 类失败全部通过，旧界面的新超限提示也可见、完整；该提示仍只在源码分支，用户 ZIP 只替换 worker。
