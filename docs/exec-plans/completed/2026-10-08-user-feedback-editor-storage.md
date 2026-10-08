# 2026-10-08 用户反馈：工程库、窗口、编辑手势与模型目录

## Goal
修复最后一个工程无法删除、最大化窗口最小化后恢复失去最大化；加入 Alt 拖动复制选中块、显式添加字幕按钮、Ctrl 在字幕中间拖动调整时长、模型下载目录设置。

## Non-goals
不改识别结果或工程格式；不改模型算法；不自动搬迁/删除现有权重；不操作真实用户工程、reports 或配置；不发布远端。

## Acceptance criteria
- [x] 唯一工程的卡片与批量删除均清理最近记录/索引；失联工程可移除；旧扫描不复活。
- [x] normal/maximized 各自最小化/恢复仍保持原状态和可用屏幕几何。
- [x] Alt 拖动复制字幕/选中媒体，原块保持，新 ID、样式/媒体引用保留，一次撤销；锁轨/碰撞/取消保持安全。
- [x] 添加字幕按钮在播放头创建可编辑字幕；空工程、锁轨和短素材边界正确。
- [x] Ctrl 字幕中间拖动保持起点、调整选中字幕终点，支持预览/提交/撤销/取消、最短时长；Ctrl 点击多选保持。
- [x] 设置可选择/保存模型目录，新下载与断点缓存跟随，重启保持；取消/无效/占用时不更改。
- [x] 定向测试与 headed 窗口截图/交互验证，更新事实源和架构。

## Current state
入口已有大量其他任务 dirty 修改。已逐文件保留本轮入口副本至 tmp/user-feedback-20261008/baseline，仅追踪本轮差分。现有 .venv-main 可用。Ctrl 操作经用户确认是左右拖动改变字幕长度。

## Tasks
1. 工程删除入口统一及最小化恢复状态。
2. 编辑复制手势与命令、添加按钮、Ctrl 时长手势。
3. 模型根设置与验证。
4. 回归、真实窗口验收、文档及分块提交。

## Verification strategy
逐文件独立 offscreen pytest，所有配置和 fixtures 位于 tmp。真实窗口使用私有 Windows desktop 和隔离 profile，不切换用户桌面；保存 PNG/JSON 并实际查看。源码与冻结结果分别记录，未重建包不得声称日常 EXE 已更新。

## Findings
- 卡片删除只 unlink，不移除 recent/index；失联 path.exists 为 false 时删除无动作。
- DesktopIntake 和任务通知使用 showNormal 恢复最小化，丢失最大化状态。
- 已有 T 新建字幕和瞬态时轴预览/一次 undo，可复用。
- RuntimePaths 已提供 set_model_root；当前设置没有可见入口。

## Decisions
Ctrl 中部拖动以选中字幕固定起点、同增量改变终点；Ctrl 单击保留切换选择。Alt 在选择工具从块中部或边缘拖动均复制；普通边缘裁切和其他工具已有吸附行为保持。

## Blockers
无未解决阻塞。已完成本机源码/冻结/原入口验证和日常接入。

## Progress
- 2026-10-08：需求澄清和入口定位，创建计划。
- 源码里程碑：最后卡片删除统一清理 recent/index、路径正规化、扫描索引锁/代次；未创建库目录为空态。窗口恢复清除仅最小化位，最大化角部尺寸柄隐藏。添加字幕按钮、短素材/播放头边界、Alt 复制新 ID/关联 AV/声学来源 receipt、Ctrl 中部终点拖动已接入。
- 模型设置复用 runtime_paths v1 的 model_root/discovered_model_roots，验证绝对路径、实际可写与活动任务；保留曾选目录发现，避免切目录导致旧自定义模型丢失。
- 定向：新编辑15、新路径4、既有手势/跨轨17、窗口6、runtime_paths5通过。旧 test_studio_timing 两项失败在入口 baseline 模块逐字复跑同样出现，证据 tmp/user-feedback-20261008/baseline-timing-r3.log。
- headed source r4 正常 quick_start，23检查（自然DPR1.75）、gui_shutdown/exit0；实际查看最大化、新增字幕、模型设置、删除最后工程4张截图。此前 r1 沙箱IPC卡住超时、r2/r3 空态失败均保留。新增播放头严格门后的 source r5 受控Qt1.25：24门通过、正常退出0，最大化/新增/空态截图实际查看。自然缩放与Qt受控不代表修改系统DPI或多屏验证。

- 构建里程碑：源码两次精确分块commit a23415b3/26684ecf；新回归补充旧扫描不得复活索引、Ctrl多字幕同增量、手动锁轨。6文件47项通过，源码UI复验通过。固定输入1130 / 8149fb8c…728fec，在独立 build-r1 目录执行PyInstaller；入口当前日常和用户数据保持，冻结验收待执行。

- 最终交付：独立frozen r1自然175%24门/正常退出0，三张关键截图实际查看；完整新17416/旧17405程序逐SHA清单后同盘提升，原launcher SHA不变，前后路径/大小清单一致。相同build env Python许可按正式build_release规则补齐，没有混用旧二进制。固定source与新日常提升后BuildTruth1111raw/590compiled/7inputs/8assets errors0。
- 原根r1驱动误以launcher先退出0结束等待，实际GUI随后24门完成；保留原件，不以该driver退出签GUI。r2桥接等待EARLY_INSTANCE_OWNER实际PID208320，原根→新dist身份一致，24门、gui_shutdown、entry/gui exit0，最大化截图实际查看。交付releases/local-user-feedback-20261008含固定输入、回执、完整前版及默认只读restore-daily。
- 验收逐项完成，PROJECT_STATE、Studio/packaging架构、VERIFICATION已更新。本轮6需求完成；不签全仓测试、多屏/物理125%系统DPI或整套权重下载/迁移。计划移入completed。
