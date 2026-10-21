# 支持弹窗居中与日常入口交付

## Goal
按用户反馈将支持/确认弹窗文字居中，加入主题相近色的克制层次；重新构建并接入日常入口。

## Non-goals
不改变自愿支持与永久关闭语义、固定外链、配置键、其他页面、全局配色；不发布Release、不重建Setup、不强停用户工作进程、不触碰正式用户数据。

## Acceptance criteria
- 标题、三段正文与操作区域居中；相近色从当前主题令牌派生，五主题和三语均清楚、无裁切。
- 永久关闭继续可见，普通关闭/取消/失败不隐藏，一次确认、取消默认焦点等原验收保留。
- 源码与新EXE真实入口验证，Build Truth确认随包源码/编译模块一致。
- 旧日常目录完整保留，新日常目录由根启动器实际启动，重启持久化验证；原工作分支/index保留。

## Current state
本轮居中与日常交付完成：support-daily-20260930已进入dist/2ByteASR；旧i18n日常完整备份。当前仓库包含既有其他工作，使用独立快照构建与本地审核分支提交，不将HEAD冒充完整源码。

## Tasks
- [x] 居中排版与局部同色系层次
- [x] 将原主程序验收复用到冻结EXE，源码三语五主题验证
- [x] 独立构建、Build Truth和候选EXE验证
- [x] 安全提升日常目录、根入口与重启验证
- [x] 状态/架构更新和本地提交

## Verification strategy
复用 TWOBYTEASR_TEST_ROOT、私有Windows桌面、正常入口的隔离测试。原有支持场景与几何/居中检查一起执行，外链拦截。构建使用 scripts/build_release.py 到全新tmp目录，用户级配置不参与打包。根入口验证等待实际子进程回执及正常关停。

## Findings
- 弹窗目前沿用DialogSurface，正文左对齐且Header/Body/Footer同一底色。
- 上轮agy未登录，按技能保留直接读真实截图的回退，不重复登录尝试。

## Decisions
- 用局部DialogSurface子类覆写表面主题：标题/正文居中，强调段用accent_soft淡底，两个渠道分别使用同主题的surface_elevated/selected邻近色，底部操作组居中。
- 不修改全局DialogSurface，也不加入新文案/图片/动画。

## Progress
- 2026-09-30：建立后续交付计划，开始修改。
- 支持行为16项测试通过；源码正常入口实际DPR1.75 178项及新进程重启3项通过，居中与文本边界检查包含三语五主题。中文葡萄紫支持/确认和暖色支持截图直接复核通过；250%复验运行中。
- 原同一套验收移入 opt-in support_entry_audit，接入已有受保护 acceptance 场景；支持候选EXE和根启动器，回执包含实际EXE身份、PID与正常GUI退出。
- 首次构建 build-1 停于缺失 BUILD_FROM_SOURCE.md，未触碰日常包。只读核对发现另一个任务正在实施GPL迁移，已将版本更新为test.3并修改构建必备清单；不覆盖该任务或创建伪文档，等待其必备文件就位时继续独立构建。
- 源码250% 178项+重启3项通过。实现本地提交f47afcf，当前分支/index保留。
- build-2在复制期间遇并行源码指纹变化并停止；其完整936输入快照事后与当时当前源码精确一致（5dff7ddd…f46ae5）。build-3再次检测到并行新增GPL审计文件，不编译；最终build-4锁定上述已核对完整快照，以硬链接克隆不可变源码到全新目录（不链接正式仓库原文件），保持失败证据。此后并行新增的GPL专用验收入口不自动混入本包；快照/当前差异在post-snapshot-changes.json。
- 新EXE `0.2.6-test.3` / `support-daily-20260930` 构建成功。SourceSHA `5dff7ddd4ff5fa02da8040507609baea215937a88f533910db48e0238ff46ae5`，EXE SHA `4bceca36bbee1f9d4a43a604e87f4ffe34ad39c10bba66886825a9f6175f87b8`。
- Build Truth 936输入/924随包原文件/488编译模块/2构建专用输入，零差异。旧快照验收脚本把新纳入指纹的installer .iss误判运行时缺失；现有主分支脚本已正确将.spec/.iss分类为构建输入，使用该新版核验器显式绑定不可变快照根复核通过；原失败回执与新版核验器SHA均保留，未改动快照或EXE迎合检查。
- 候选EXE真实正常入口175% 178项+新进程3项通过（candidate/）。确认目标目录无运行进程且旧EXE SHA未变后，完整旧目录移动到 `dist/previous-support-20260930/2ByteASR`，新包进入 `dist/2ByteASR`；无强停。最终日常路径Build Truth再次零差异（daily-build-truth.json）。根启动器250%验证运行中。
- 最终原根启动器（开始菜单快捷方式原目标）→实际日常EXE250% 178项+重启3项通过；回执executable为dist/2ByteASR/2ByteASR.exe，gui_shutdown=true，launcher_exit=0，child_exit=0。源/候选/日常为相同场景重复验证，不合计独立用例数。实际日常葡萄紫支持弹窗原生截图已直接复核，居中/相近色/文字留白符合反馈。

## Delivery and evidence
- 启动入口：原 `2ByteASR.exe`，SHA仍为e7160c12…708664；开始菜单同一.lnk仍指向它。
- 新包：`dist/2ByteASR/2ByteASR.exe`，身份与SHA见Progress。旧包：`dist/previous-support-20260930/2ByteASR/2ByteASR.exe`，SHA仍为f4247c68…88ba7bc。
- 证据根：`tmp/support-polish-daily/`。source/和source-250/是源码；candidate/是提升前冻结包；daily/是原根入口的实际子进程。每轮result/restart-result及原生PNG均保存。
- `build-4/source`为已锁定完整源码；evidence下有构建清单、元数据和PyInstaller日志。`build-truth-final.json`/`daily-build-truth.json`为候选/日常核对；`promotion.json`/`old-entry.json`保留切换及旧身份；失败构建和原核验失败保留。
- 若需回退，在日常程序完全退出后，将当前dist/2ByteASR另存，再把完整previous-support-20260930/2ByteASR移回dist/2ByteASR；不改用户级设置。

## Limits
仅EXE日常更新，Setup和远端未改。模型识别/正在播放中的并发长任务未新实跑；外链只拦截确认地址及失败提示，无付款访问。与并行GPL迁移的独立候选/安装验收不互相代签；本轮未改变其工作区文件，也未把后续新增GPL审计入口混入已锁定包。

## Blockers
无。
