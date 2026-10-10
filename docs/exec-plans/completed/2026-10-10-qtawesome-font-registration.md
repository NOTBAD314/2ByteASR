# 2026-10-10 测试不再让 qtawesome 向 Windows 登记字体

最后更新：2026-10-10 16:59（已完成，已归档；当天已并入主工作区）

## Goal

跑测试时 qtawesome 不再把图标字体复制进 `LOCALAPPDATA\Microsoft\Windows\Fonts`、不再调用 `AddFontResourceW`、不再写 HKCU 字体项；图标照常显示；跑完后 `tmp/pytest-user-data` 下的隔离目录可以删除。

## Non-goals

- 不改应用本身使用 qtawesome 的方式（正式程序首次运行仍按 qtawesome 默认装进真实用户字体目录）。
- 不清理之前测试留下、注销前删不掉的字体副本，只记录位置。
- 不在本任务里追查 GDI 字体相关崩溃，只记录是否看到关联。

## Acceptance criteria

- [x] `tests/conftest.py` 让 `qtawesome.iconic_font.IconicFont._install_fonts` 直接返回自带字体目录，且不在隔离生效前导入应用模块（补丁在 `qtawesome.iconic_font` 被导入时才打上，conftest 本身不导入 qtawesome）。
- [x] 用到 qtawesome 图标的测试照常通过，图标确实画出像素：`test_model_workshop.py` 17 项通过；`test_p68_acceptance_contracts.py` 7 项失败并以 0xC0000409 退出，与改前和上一任务的整套记录完全相同。整套里 147 个建了图标字体的进程，结束时各画一个 `fa5s.check`：146 个 229 像素、`test_p0_live_gui_driver`（真实窗口、高 DPI）712 像素，改前改后相同。
- [x] 按 `docs/VERIFICATION.md` 逐文件 offscreen 跑整套（615 个文件，6 并发）：改后 0 个字体副本；34 个隔离目录全部能改名，并已整体删除。改前对照同样一遍：74 个目录里 1,536 个字体文件，54 个目录改名被拒绝。
- [x] 改前/改后失败集合对比：改前 5003 通过 / 360 失败 / 54 错误 / 77 跳过，改后 5004 / 359 / 54 / 77；失败的测试 413 项相同，只有改前多 1 项（Findings 3）；0xC0000409 退出的 26 个文件、3 个超时文件相同。
- [x] 更新 `docs/KNOWN_ISSUES.md`“qtawesome 向系统登记字体”一条，以及 VERIFICATION / PROJECT_STATE / RECENT_CHANGES。

## Current state

工作分支 `claude/qtawesome-font-isolation`：`7a69b24f` 是主工作区未提交改动的镜像（不用于合并，已含 `claude/test-user-data-isolation` 的 conftest），其后的提交才是本任务。给主工作区用的补丁在本工作树 `tmp/handoff/`（未提交）；16:59 已并入主工作区（conftest 与 `f3de8ff3` 一致，文档按主工作区当时内容合入）。

## Findings

1. qtawesome 1.4.0 的 `load_font` 在检查 QApplication 之前就调用 `_get_fonts_directory()` → `_install_fonts()`；第一次 `qta.icon()` 用的是当时的 `LOCALAPPDATA`。`_instance()` 在字体 id 失效时会重建 `IconicFont`，同一进程可能装不止一次。补丁后它返回 qtawesome 自带的 `fonts` 目录，`load_font` 读出字节后走 `QFontDatabase.addApplicationFontFromData`（只在本进程内），载入的 12 个字体族与改前相同。
2. **HKCU 字体项**：`Software\Microsoft\Windows NT\CurrentVersion\Fonts` 里 qtawesome 的 12 个值（值名是文件名，不含路径）最后写入时间是 2026-09-22，改前那遍运行前后都没有变化——同样的数据再写一次不会改变时间戳，所以无法从注册表上区分两遍；改后不再执行写注册表的代码（整套 226 个导入 qtawesome 的进程里 `_install_fonts` 都是补丁版本）。
3. **唯一的结果差异**：`test_recognition_performance_scope.py::test_optional_preparation_consumes_the_same_task_deadline` 只在改前那遍失败（`44.985 <= 44.98`，差一个 Windows 计时刻度 15.6ms）；该进程根本没有导入 qtawesome，单独再跑 8 次全部通过，属于并发负载下的计时偶发，与本改动无关。
4. **旧副本确实一直被占用**：15:30 用“不允许共享地打开”只读检查（不改文件），之前各次运行留下的 8,066 个字体副本（3.32GiB）全部报共享冲突：系统 Temp `2byteasr-pytest` 3,720 个、测试隔离任务工作树 `tmp/` 3,662 个、主工作区 `tmp/` 684 个；预先复制、没有登记的 1,020 个不被占用。本任务改前那遍的目录在 Git Bash 里 `rm -rf` 时名字被删掉了，但文件很可能仍被占用到注销（未核实空间是否释放）。
5. **GDI 崩溃**：以 0xC0000409 退出的 26 个文件改前改后相同，所以这些崩溃不是由本进程登记字体触发的。两遍都在同一个已有数千个旧登记的会话里跑，旧登记是否有影响要注销后重跑才能判断。
6. 补丁只在 pytest 进程里生效：测试另开的 Python 子进程若载入 qtawesome 仍会安装（这次整套改后 0 个副本，说明目前没有这样的测试）；`scripts/verify_*` 用全新 LOCALAPPDATA 启动真实程序时也仍会登记（[性能计划](../active/2026-10-09-performance-overhaul.md)里“全新隔离配置首次启动多约 5 秒”同源）。

## Decisions

- 在 `qtawesome.iconic_font` 被导入时打补丁（`sys.meta_path` 上的查找器），而不是在 conftest 里直接导入 qtawesome：后者会让每个测试进程都加载 QtGui/QtWidgets/QtOpenGL/QtDataVisualization，约 0.1 秒，也改变不用图标的测试的导入情况（615 个文件里只有 226 个进程导入 qtawesome）。
- 补丁后 qtawesome 不再读 LOCALAPPDATA 里的字体，原来的 `_preinstall_icon_fonts`（预先复制字体）不再需要，删除。
- 改前对照必须真跑一遍旧做法，会再登记字体（这遍实际 54 套、648 个副本，注销前删不掉）；上一任务的整套记录之后已有 18 个源码文件变化，不能直接拿来比较。

## Blockers

无。

## Progress

- 2026-10-10 15:00 建立计划与工作分支；conftest 改动已写；p68 与 model_workshop 先行检查。
- 15:06–15:15 改后整套（`tmp/qta-fonts/after`，未提交）。
- 15:15–15:24 改前整套（临时换回旧 conftest，`tmp/qta-fonts/before`），之后恢复。
- 15:25–15:40 对比、隔离目录改名/删除、旧副本占用检查，更新文档。
- 16:59–17:02 并入主工作区：conftest 与 `f3de8ff3` 一致，文档按主工作区当时内容合入（`RECENT_CHANGES.md` 手动插入，因为顶部已有更晚的条目）。在主工作区逐文件复查：`test_model_workshop.py` 17 项通过；`test_round36_api_vad_timing.py` 2 项失败、`test_p68_acceptance_contracts.py` 7 项失败并异常退出，失败的测试名与改前改后两遍记录完全相同；在 pytest 里画 `fa5s.check` 得 229 像素，安装步骤已被跳过；新建的隔离目录里 0 个字体文件；真实用户目录前后只读对比（约 10.6 万项）无新增、修改或删除。证据在主工作区 `tmp/qta-merge-check/`（未提交）。
