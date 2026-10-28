# 2026-10-28：Mac 版下拉框选项点不中

**状态：源码已修（分支 `claude/mac-combo-click-20261028`，底 = 日常源码 `3a1962f5`，修正 `3d02bd21`、真实窗口检查 `ecdbacd6`）。Windows 真实窗口检查通过；没打包、没换日常、没发布。Mac 上还没实测（要走 GitHub Actions DMG 流程，等你同意）。所以计划留在 active。**

## Goal

Mac 用户：首页「标点」「字幕显示」等下拉框能打开、列出选项、鼠标停在选项上也有高亮，但点下去选不中。找出原因，只修这一处，Windows 的行为和外观不变。

## Non-goals

不改下拉框外观、行高、位置、动画；不碰原生 `QComboBox` / `StudioComboBox` 的弹出列表（`combo_popup.prepare_combo`）；不打包、不换日常、不发布。

## Acceptance criteria

1. 离屏测试能在旧代码上抓到这个问题，新代码通过。✅
2. 相关测试文件逐个运行，新旧失败项相同。✅
3. Windows 真实窗口（私有桌面、原生鼠标消息）：标点、字幕显示点选项能选中并收起；点列表外收起且不改值；再点一次框收起；长列表按滚动条不收起。✅
4. 写清楚 Mac 上还没实测。✅（Mac 实测待同意）

## Current state

- 首页、设置、术语库、快速设置、引导设置里的下拉框都是 `FramelessPopupCombo`（`twobyteasr/design/main_ui_popup.py`），弹出的是项目自己的 `_ComboPopup`（`Qt.Popup | FramelessWindowHint | NoDropShadowWindowHint`，`WA_TranslucentBackground`）。它打开时给整个应用装事件过滤器，按下在列表外就收起。
- 工作树 `tmp/mac-combo-click-20261028/source`，对照 `tmp/mac-combo-click-20261028/base`（`3a1962f5`）。任务原定底是 13:28 日常 `e3e522a2`；15:03 日常换成 `3a1962f5`（FLV 一轮），这个文件两边逐字相同，所以直接用新底。

## Findings

- **原因**：列表外判断写成 `self.geometry().contains(self.mapFromGlobal(gp))`。`geometry()` 是列表在屏幕上的矩形，`mapFromGlobal` 得到的是列表自己的坐标，两者比较几乎总是「不在里面」。所以在选项上**按下**时列表就收起了，而选中要等**松开**。
- **为什么 Windows 没事**：Windows 真实窗口里看到，按下后列表已隐藏、鼠标捕获也没了，系统把松开送到主窗口；Qt 记得按下落在哪一行，仍把松开交给那一行，于是照样选中。Mac 上推断是松开到不了已收起的列表（Qt 的 macOS 部分不会把没在本窗口按下的松开再转过去），所以什么都没选中——这一点在 Windows 上复现不了，Mac 上没验证。
- 同一个原因还让长列表（超过 10 项，如「视频里说的话」、模型列表）一按滚动条就收起，Windows 上也是。
- 这段代码 0.7.0 起就这样（`v0.7.0`、`v0.8.0`、`v0.8.2`、`v0.8.5`、`v0.8.7` 都有），不是最近改出来的。
- 同一函数里「点的是自己的框」那个判断也混了坐标（`combo.mapToGlobal(combo.geometry().topLeft())`）。现在列表开着时再点框，按下被列表吃掉、不会重开（真实窗口检查通过），所以这次不动，记进已知问题。
- 离屏测试以前抓不到：`QTest` 把松开直接发给列表，等于 Windows 的结果。

## Decisions

- 只改列表内外判断：`self.rect().contains(self.mapFromGlobal(gp))`，两边都用列表自己的坐标。按在列表外照旧收起、照旧不吞事件。
- 离屏测试：按下后列表还显示才把松开发给列表，否则发给下面的窗口（离屏时到不了列表，相当于 Mac 用户看到的）；断言按下后列表还在、松开后选中。列表放在屏幕上比自身宽度更靠右，保证旧代码的坐标混用一定出错（放在左上角时旧代码碰巧判对，滚动条那项第一次就是这样漏掉的）。
- 真实窗口检查用原生 `WM_LBUTTONDOWN/UP` 经 Windows 平台插件，按系统规则投递（有捕获给捕获窗口，否则给指针下的窗口）；每个选项再按「只给指针下的窗口」投一次。区分新旧代码的是「按住时列表还在」，不是最后选没选中。
- 「字幕显示」没连 AI 时是锁住的（灰、带锁），用户已连 AI；检查里用假 Key + 已记住的测试结果解锁，不联网（同 `home_widgets_audit`）。

## Tasks

- [x] 找到下拉框实现与原因
- [x] 修正 + 离屏测试（`3d02bd21`）
- [x] 相关 17 个测试文件新旧对照
- [x] Windows 真实窗口检查，新旧对照（`ecdbacd6`）
- [x] 文档、提交
- [ ] Mac 实测（GitHub Actions DMG，等你同意）
- [ ] 进日常 / 公开版（等你决定）

## Progress

- 15:40 找到原因。离屏探针：旧代码按下后列表 `visible False`；按「松开只给还显示的窗口」投递时值不变；新代码按下后仍显示、松开后选中。
- 新测试 2 项（`tests/test_dropdown_popups.py`）：旧代码 2 项都失败（反复跑结果一样），新代码 7/7。
- 相关 17 个测试文件逐个运行（字体复制进工作树后重跑）：新旧失败的 25 项完全相同，都与下拉框无关（缺 mpv/工程夹具等老问题）。
- 15:50 Windows 真实窗口（`scripts/verify_home_dropdown_click_headed.py`，私有桌面、隔离数据、120% 缩放、深紫主题）：新代码 28/28——标点、字幕显示各 4 次点选都选中并收起，按住时列表一直在；点列表外收起不改值；列表开着再点框收起；「视频里说的话」12 项列表按滚动条翻页且不收起。旧代码 19/28：8 次「按住时列表还在」与滚动条失败，但 8 次点选在 Windows 上都选中了（与 Windows 用户没遇到一致）。证据在 `tmp/mac-combo-click-20261028/source/tmp/headed-fix-r3`、`headed-old-r2`。
- 测试前后 `%LOCALAPPDATA%\2ByteASR`（除缓存、模型、日志）文件清单逐项相同。

## Blockers

- Mac 实测要构建 DMG 并在 GitHub 的 macOS runner 上跑，等你同意再做。
