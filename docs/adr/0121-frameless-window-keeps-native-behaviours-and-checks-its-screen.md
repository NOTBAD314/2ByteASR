# 0121 无边框主窗口保留系统窗口能力，并自己检查是否还在屏幕内

日期：2026-10-15　状态：采用（源码，未打包）

## 背景

- 用户（2026-10-14 深夜）：最大化识别时窗口异常展开，上面的控制按钮被挡住、无法还原，只能重启；窗口不是 Windows 自带的，有些 bug。
- 主窗口是 `FramelessWindowHint` 自绘标题栏（Windows 上是 WS_POPUP，没有最小化/最大化/系统菜单样式）。显示器休眠、唤醒或重新排列时 Windows 会移动顶层窗口；在用户三块不同缩放的屏上（主屏 4K 175%、竖屏 125%、竖屏 100%）实测，最大化窗口被移到别的屏后变成 3840×2090 物理像素放在 1080 宽的竖屏上，或左上角跑到主屏外（-811,-286），标题栏按钮全在屏幕外。
- `window_constraints.WindowBounds` 只约束“普通”窗口：Qt 说最大化或原生 `IsZoomed` 时直接跳过，于是这种坏掉的最大化状态没人修。
- 另外：副屏最大化后最小化再还原，会回到主屏；单击最大化窗口的标题栏就会把它还原（原生窗口只有拖动才还原）。

## 决定

1. **主窗口保留系统窗口能力**：`Qt.FramelessWindowHint | Qt.WindowSystemMenuHint | Qt.WindowMinMaxButtonsHint`。外观不变（仍无系统标题栏），但窗口有 WS_SYSMENU / WS_MINIMIZEBOX / WS_MAXIMIZEBOX：任务栏点图标可最小化/还原，Win+↑/↓、Win+Shift+←/→、Alt+空格系统菜单可用，作为按钮够不到时的兜底。
2. **最大化/全屏要正好铺满所在屏**：`window_constraints.special_geometry_broken` 用原生窗口矩形对比所在显示器的工作区（全屏对比显示器矩形），差超过 2 像素即视为坏掉。`WindowBounds` 在窗口移动、改尺寸、换屏、状态变化后检查；发现坏掉时等 350 ms（显示器唤醒会连续移动窗口）再查一次，仍坏才修：在当前所在的屏上放一个合理的普通尺寸，再重新最大化/全屏（`place_on_screen`）。5 秒内最多修 3 次，不与窗口管理器来回拉锯。
3. **最小化前记住所在屏**：最小化后窗口被停在 (-32000,-32000)，此时 Qt 报的是主屏，所以 `WindowBounds` 在窗口未最小化时持续记录所在屏；还原后若落在别的屏，搬回原屏并恢复最大化/全屏。
4. **标题区只有拖动才还原**：主窗口标题栏与 Studio 工具栏共用 `window_constraints.begin_title_drag`：单击（含双击的第一下）不改变最大化；鼠标移动超过系统拖动距离后，在光标下还原为普通窗口（尺寸夹在当前屏内），再交给窗口管理器移动（`startSystemMove`，含按屏缩放），做不到时退回手动移动。双击照常切换最大化。
5. 原生调用都用 `window_constraints` 内私有的 `user32` 绑定，不改全局 `ctypes.windll.user32` 的参数类型。

## 影响

- 坏掉的最大化窗口会自己回到所在屏；被移成普通窗口的会被普通约束放进屏内。实机检查（`scripts/verify_review_window_headed.py`，私有桌面、本机三块屏）覆盖移屏、最小化还原（Qt 与任务栏 SC_RESTORE）、单击/双击标题栏、Studio 自己的窗口按钮。
- 没有改成系统标题栏，也没有加 WS_THICKFRAME / WS_CAPTION：拖到屏幕顶部自动最大化（Aero Snap）仍不支持。
- 对话框（`SpringDialog` 等）同样装了 `WindowBounds`，它们不会最大化，检查直接跳过。
