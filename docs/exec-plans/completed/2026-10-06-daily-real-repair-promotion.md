# 2026-10-06 真实修复候选提升日常

## Goal
按用户“打包进日常入口吧”授权，将已验收3eb60e…完整程序接入根2ByteASR.exe实际日常入口。

## Non-goals
不改产品代码、不重建同一二进制、不重跑ASR或云API、不清理未授权uv、不改用户工程/配置/词库/模型，不生成Setup或发布。

## Acceptance criteria
- [x] 新候选全树及BuildTruth保持已签收746f2a…/1093；旧日常先全SHA保全。
- [x] 无运行daily/候选消费者后，同盘移动完整目录；旧日常可回退，根launcher不变，用户r4会话不结束。
- [x] 根launcher实际接力到dist新GUI，parent/image/构建身份与两进程自然退出核实；真实48条只读副本正常工具栏五入口、窄窗/恢复/交互通过并查看原图。
- [x] 运行后新全树/旧保全/原件指纹保持，更新入口说明、状态/包装架构和计划并精确提交。

## Current state
已签收release完整候选EXE3eb60e876bd23399f1a0fa386898e939deb19e7eab8e43d6db9e242c5051f904、Source746f2a1efe406f448b32fca7b3366b8dbd5f730d4d8c7099399f0b639cc4fdb1/1093，原日常7f22a024…208d现已完整保全，新日常已验收接入。用户本条授权直接提升，无需再次确认。

## Tasks
1. 新旧整树和BuildTruth核验、保护基线及fresh进程检查。
2. 完整旧daily保全、新完整候选同盘移入dist。
3. 串行根启动器真实接力、正常UI、运行后全树及保护核验。
4. 说明/状态/架构更新、计划归档、精确提交。

## Verification strategy
复用已验原二进制，所有变动为路径提升。正常根launcher在private Windows desktop沿已验生产audit串行运行，tmp用户/工程副本隔离、不新API/ASR；root提前exit不代替GUI。前后wholepayload逐SHA及BuildTruth，不重复已过整片编码矩阵。

## Findings
只读Win32进程核对仅有用户r4 PID219720，15:46:55创建；daily和新候选未运行。保留该用户会话，最终移动前再核。默认sandbox WMI拒绝访问，正常权限只读核对成功，不绕过自动审批。

## Decisions
完整新载荷从release移入dist，保留release固定源码/证据并更新链接，不再复制一份2GiB新程序。旧当前日常完整移入本次previous-daily作路径提升回退，不动指定87ba回退。沿用已签收build身份，不伪造新channel/git。

## Blockers
无；授权提升及分项验收已完成。原功能边界保留，不扩大新验证结论。

## Progress
- 2026-10-06：用户授权提升，读项目规则/当前状态/此前日常机制；建立计划，开始wholepayload和身份核验。
- 新候选17,373文件/1,950,400,255B与上轮运行后逐SHA完全一致；BuildTruth1076raw/577compiled/7inputs/8assets errors0，当前产品源码仍746f2a…/1093。旧当前daily最新整树为17,374文件/1,948,009,658B（按本次实际扫描，不复用之前17,325清单），全SHA清单已生成。8项实际配置/凭据/库/工程/报告/launcher/回退保护基线已保存。开始fresh消费者复核及完整同盘提升。

## Final acceptance
1–4全部完成。候选新17373/1950400255B与之前签收及日常运行后全SHA一致，旧当前17374/1948009658B完整保全并全SHA一致；BuildTruth errors0。fresh无daily/候选消费者后完整同盘移动，根launcher保持且实际接力224388→112552、两自然exit0。正常五入口/窄窗/恢复/交互195通过/provider0，宽/窄/恢复原图直接查看；三主题整窗Qt原取图限制不扩大签收。8项真实原件SHA/mtime保持，用户r4原进程PID/birth/image保持。源码改动0，无新ASR/API/编码或uv执行。release固定源码/原证据保留，说明链接更新actual dist、新日常README/索引与回退路径，状态/包装架构按HEAD投影仅提交本轮增量；计划归档。
