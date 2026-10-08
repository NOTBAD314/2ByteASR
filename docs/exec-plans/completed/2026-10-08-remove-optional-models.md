# 2026-10-08 删除 DiariZen / VibeVoice，保持当前日常新版

## Goal
按最新授权在当前源码和日常程序删除 DiariZen v2、VibeVoice-ASR-Streaming（1.5B / 7B）的入口、下载/准备与实际安装模型；不回退版本。

## Non-goals
不回退视觉精修或 MOSS 整段上下文；不改工程/schema、自有 GPL 分界，不发布/推送。不删除历史封存材料、其他模型、用户工程/素材/词库/API 配置或共用 Python/cache。

## Acceptance criteria
- 工坊、首页、模型存储/下载清单均无这两家族；直接准备路径不可再安装/运行。
- 两版 Vibe、Diari 及仅其使用的辅助模型按确认归属清理，其他模型保持。
- 以当前工作树为输入重新完整构建并替换原日常 dist，原根启动器/快捷方式不变；保留当前新版的可恢复程序备份。
- 从真实日常根入口执行正常窗口验收，确认新身份、无两个入口、原组合与视觉保留，正常退出及重启。

## Current state
当前 HEAD 9907405；共享工作树已有大量未提交修改，进入状态保存于 tmp/remove-optional-models-20261008/enter-status.txt。本轮只合入相对进入源码的明确差异。
实际最新日常为 visual-refresh r6：0.5.0 / b5838200 dirty / 2026-10-08T04:50:23Z，源 fd90ae…de958 / 1395，EXE b9caf928…50500；不是 PROJECT_STATE 尚列的 r5。根入口 C:/Users/12/Desktop/2ByteASR/2ByteASR.exe 指向 dist/2ByteASR 完整程序树。
检测到运行实例 PID 852，已请求保存并正常退出；修改/构建可继续，部署与物理清理等待退出。

## Tasks
1. 固定进入文件及模型归属清单；独立工作区并行处理 UI / 下载登记，root 集成。
2. 移除可用入口与下载准备，保留历史工程中来源标签兼容；定向回归。
3. 核实 exact 安装路径后清理目标模型，保存清理回执。
4. 固定同一最新源码构建，完整部署原日常入口并验收。
5. 更新状态与架构，完成计划。

## Verification strategy
定向 schema/选择/registry/download 及工坊测试，Qt offscreen；正常私有 Windows 桌面运行真实根入口，原生截图/进程内身份/正常退出；BuildTruth 核对完整冻结输入。模型文件清理前后精确清单，其他模型与配置不重置。

## Decisions
历史字幕工程中的 Vibe/Diari 来源、时间/说话人证据仍可读取，不因删除模型损坏旧工程。历史许可记录保留并注明当前移除。

## Findings
日常最新部署记录比 PROJECT_STATE 更新；以实物身份为准。

## Progress
- 进入核查、独立 UI / 下载工作区集成完成：两家族卡及首页选项删除，旧下载/安装 key 在落盘前拒绝，两个 runtime role 退役；冻结 fingerprint/spec/input 共享排除策略，历史许可保留。
- 定向：UI 42 项、下载退役行为检查、新 availability 8 项通过；MOSS 完整上下文 17 与原生边界 5 通过。旧 settings 默认值断言及 speaker 折叠断言各 1 失败，进入实现已有相同值/文件，不回退当前代码，也不据此声称全库绿。
- 确认用户正常退出；无程序/目标模型 worker 活动。清理范围为 14 个精确目录：4 正式模型、4 旧 QA 权重硬链接、4下载锁桶、2专有runtime。权重 42 文件 / 23,309,207,436 逻辑 bytes，无未知成员；其他 model、共享 Python/cache 和历史验证记录保护。
- 模型清理完成，14目录/3有效回执缺席，两注册项移除，保护配置/其余模型/registry一致。共享cache/底层Python不删除。
- 首R1模型删除功能正确，验收器误点已选MOSS卡触发正常取消使用；只影响隔离配置，失败保留。修正验收动作并从新固定输入完整构建R2，无产品行为追加。
- R2源f9dc601a…f01a/1125，EXEe4d79e9b…48c3，17405文件完整部署原根，前最新r6单份同盘保留。BuildTruth1107raw/586compiled/7inputs/8assets errors0，退役模块及worker/vendor缺席。
- 原根正常main31204和restart41708各24门/自然exit0/provider0；截图已直接查看；原组合和设置保持。真实user-profile另正常启动关闭0，保护设置/凭据SHA一致。未跑新ASR/视频导出/Mac/全矩阵，未公开发行。
- Acceptance criteria逐项完成，状态/架构与交付更新；计划完成。

## Blockers
用户已确认保存退出；当前无该阻塞。
