# 2026-10-28：Mac 版下拉框选项点不中

**状态：已换入日常（17:24，EXE `6604b497…`，源码 `claude/daily-mac-combo-click-20261028` `88519332` = 16:17 日常源码 `ebc55f42` + 修正 `3d02bd21` 与检查）。Windows 真实窗口、GitHub Actions 的 macOS 14 / 15 虚拟 Mac（DMG 装好的程序、系统级真实点击）都确认：修正后能选中，旧代码在 Mac 上正好选不中。Mac 包和公开版还没有。**

## Goal

Mac 用户：首页「标点」「字幕显示」等下拉框能打开、列出选项、鼠标停在选项上也有高亮，但点下去选不中。找出原因，只修这一处，Windows 的行为和外观不变。

## Non-goals

不改下拉框外观、行高、位置、动画；不碰原生 `QComboBox` / `StudioComboBox` 的弹出列表（`combo_popup.prepare_combo`）；不发布（换日常是你后来要的）。

## Acceptance criteria

1. 离屏测试能在旧代码上抓到这个问题，新代码通过。✅
2. 相关测试文件逐个运行，新旧失败项相同。✅
3. Windows 真实窗口（私有桌面、原生鼠标消息）：标点、字幕显示点选项能选中并收起；点列表外收起且不改值；再点一次框收起；长列表按滚动条不收起。✅
4. Mac 上实测（你同意后走 GitHub Actions DMG）。✅

## Current state

- 首页、设置、术语库、快速设置、引导设置里的下拉框都是 `FramelessPopupCombo`（`twobyteasr/design/main_ui_popup.py`），弹出的是项目自己的 `_ComboPopup`（`Qt.Popup | FramelessWindowHint | NoDropShadowWindowHint`，`WA_TranslucentBackground`）。它打开时给整个应用装事件过滤器，按下在列表外就收起。
- 工作树 `tmp/mac-combo-click-20261028/source`，对照 `tmp/mac-combo-click-20261028/base`（`3a1962f5`）。任务原定底是 13:28 日常 `e3e522a2`；15:03 日常换成 `3a1962f5`（FLV 一轮），这个文件两边逐字相同，所以直接用新底。
- Mac CI 分支 `ci/macos-dropdown-click-20261028`（`6fce219c`）= 公开 0.8.7 的 Mac CI 分支 `ci/macos-0.8.7-dmg`（`8179512d`）+ 本轮修正、测试、检查。0.8.7 与日常的 `main_ui_popup.py` 逐字相同。

## Findings

- **原因**：列表外判断写成 `self.geometry().contains(self.mapFromGlobal(gp))`。`geometry()` 是列表在屏幕上的矩形，`mapFromGlobal` 得到的是列表自己的坐标，两者比较几乎总是「不在里面」。所以在选项上**按下**时列表就收起了，而选中要等**松开**。
- **Mac 上实测确认**：macOS 14.8.9 与 15.7.9 运行器上，用 DMG 装好的程序、系统级鼠标事件（Quartz，经窗口服务器投递），把旧判断放回同一个程序里点：列表能打开、按下时消失、松开后**没有选中**（想选第 2 项，结果仍是第 1 项）——就是用户看到的样子。修正后同样的点击 17/17 全部选中。
- **为什么 Windows 没事**：Windows 真实窗口里看到，按下后列表已隐藏、鼠标捕获也没了，系统把松开送到主窗口；Qt 通常仍把松开交给按下的那一行，于是选中。但这不可靠：把旧判断放回后再跑一次，按「只给指针下的窗口」投递的 4 次里有 2 次也没选中。
- 同一个原因还让长列表（超过 10 项，如「视频里说的话」、模型列表）一按滚动条就收起，Windows 和 Mac 都是。
- 这段代码 0.7.0 起就这样（`v0.7.0`、`v0.8.0`、`v0.8.2`、`v0.8.5`、`v0.8.7` 都有），不是最近改出来的。
- 同一函数里「点的是自己的框」那个判断也混了坐标（`combo.mapToGlobal(combo.geometry().topLeft())`）。列表开着时再点框，在 Windows 和 macOS 14 / 15 上都能收起、不会重开，所以这次不动，记进已知问题。
- 离屏测试以前抓不到：`QTest` 把松开直接发给列表，等于 Windows 的结果。
- GitHub 的 macOS 运行器允许从任务里启动的程序发系统鼠标事件（`AXIsProcessTrusted` / `CGPreflightPostEventAccess` 都是 True），以后 Mac 上要真实点击可以照这次做。
- macOS 15 那一项的「旧版装机完整流程」失败在「识别结果进入工作台」（`recognized result enters Studio`），是 0.8.7 已知的 Mac 工作台载入问题（见已知问题 10-27），与下拉框无关。

## Decisions

- 只改列表内外判断：`self.rect().contains(self.mapFromGlobal(gp))`，两边都用列表自己的坐标。按在列表外照旧收起、照旧不吞事件。
- 离屏测试：按下后列表还显示才把松开发给列表，否则发给下面的窗口（离屏时到不了列表，相当于 Mac 用户看到的）；断言按下后列表还在、松开后选中。列表放在屏幕上比自身宽度更靠右，保证旧代码的坐标混用一定出错（放在左上角时旧代码碰巧判对，滚动条那项第一次就是这样漏掉的）。
- 真实窗口检查（场景 `home-dropdown-click`）：Windows 用原生 `WM_LBUTTONDOWN/UP` 经 Windows 平台插件，按系统规则投递，再按「只给指针下的窗口」投一次；macOS 用 Quartz 事件交给窗口服务器。`TWOBYTEASR_DROPDOWN_OLD_CHECK=1`（脚本 `--old-check`）把旧判断放回同一个程序，用来在同一份构建上对照。区分新旧的是「按住时列表还在」，Mac 上还有「选中」。
- 「字幕显示」没连 AI 时是锁住的，用户已连 AI；检查里用假 Key + 已记住的测试结果解锁，不联网（同 `home_widgets_audit`）；存不了 Key 时只把检查用的 AI 状态报成就绪。
- Mac 构建用公开 0.8.7 的 CI 分支而不是 10-27 的工作台载入实验分支，这样 DMG 只比 0.8.7 多这一处修正。

## Tasks

- [x] 找到下拉框实现与原因
- [x] 修正 + 离屏测试（`3d02bd21`）
- [x] 相关 17 个测试文件新旧对照
- [x] Windows 真实窗口检查，新旧对照（`ecdbacd6`，`a78696e8` 加 Mac 部分与 `--old-check`）
- [x] Mac 实测（运行 40656999054）
- [x] 文档、提交
- [x] 进日常（你要的；17:24 换入）
- [ ] Mac 包 / 公开版（等你决定）

## Progress

- 15:40 找到原因。离屏探针：旧代码按下后列表 `visible False`；按「松开只给还显示的窗口」投递时值不变；新代码按下后仍显示、松开后选中。
- 新测试 2 项（`tests/test_dropdown_popups.py`）：旧代码 2 项都失败（反复跑结果一样），新代码 7/7。
- 相关 17 个测试文件逐个运行（字体复制进工作树后重跑）：新旧失败的 25 项完全相同，都与下拉框无关（缺 mpv/工程夹具等老问题）。
- 15:50 Windows 真实窗口（`scripts/verify_home_dropdown_click_headed.py`，私有桌面、隔离数据、120% 缩放、深紫主题）：新代码 28/28；旧代码 19/28（8 次「按住时列表还在」与滚动条失败，点选在这次都选中）。证据 `tmp/mac-combo-click-20261028/source/tmp/headed-fix-r3`、`headed-old-r2`。
- 16:20 加 Mac 部分后 Windows 再跑：新代码 29/29；`--old-check` 18/29（另有 2 次按指针投递的点选没选中）。证据 `tmp/.../source/tmp/headed-v2-fix`、`headed-v2-old`。
- 16:28 推送 `ci/macos-dropdown-click-20261028`（`6fce219c`），运行 [40656999054](https://github.com/NOTBAD314/2ByteASR/actions/runs/40656999054)（不下模型）。macOS 14 任务：构建、DMG、装机、空白工程都通过；下拉框真实点击新代码 17/17、旧判断 10/17（4 次选择里 2 次该变没变、按住时列表都不在、滚动条收起）；离屏测试 6/6。macOS 15 任务：同样 17/17 与 10/17。证据（回执 1 天后在 GitHub 上过期，已下载）：`tmp/mac-combo-click-20261028/mac-run-40656999054`。DMG 没下载，运行页上保留 1 天。
- 测试前后 `%LOCALAPPDATA%\2ByteASR`（除缓存、模型、日志）文件清单逐项相同。
- 17:05 打日常：工作树 `tmp/mac-combo-click-20261028/build`（分支 `claude/daily-mac-combo-click-20261028`），从 16:17 日常源码 `ebc55f42` 挑入 `3d02bd21`、`ecdbacd6`、`a78696e8`（无冲突）= `88519332`；被 git 忽略的输入从 16:17 日常的冻结源码复制 13,892 个并核对哈希，git 仍干净；`build_release.py --channel daily-mac-dropdown` 冻结（1,739 个源码文件）。与日常逐模块对照：3,541 个模块只差 `main_ui_popup`、`studio_acceptance_audit` 与新增 `home_dropdown_click_audit`；逐文件只差新 EXE、构建记录、2 个改动与 3 个新增源码副本；从日常复制 52 个运行库与说明（同上一轮）。
- 打包候选：下拉框真实窗口 29/29，旧判断放回 18/29；打包真实识别（61 秒数字讲课、SenseVoice、不开 AI）31/31，识别文字、17→15 条与上一版日常的同一检查相同。检查写进候选的 48 个 `.pyc` 按清单删掉。
- 17:24 换入日常（`releases/daily-mac-dropdown-20261028`，备份 EXE `eccf78a5…`，按 `eccf78a5…` 守门）；经桌面入口下拉框 29/29、真实识别 31/31，身份 `88519332`；写进日常的 48 个 `.pyc` 按清单删掉，日常 18,975 / 备份 18,972 个文件再校验一致。

## Blockers

无。Mac 包或公开版等你决定。
