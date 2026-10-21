# 2026-10-17 没有显卡驱动的电脑打不开工作台播放器：随包 mpv 必须有 vulkan-1.dll

## 一句话

随包的 `tools/mpv/mpv.exe` 一启动就要加载 `vulkan-1.dll`（Vulkan 运行库），而这个文件只随 NVIDIA / AMD / Intel 显卡驱动安装。所以虚拟机、远程桌面服务器、只装微软基本显示驱动的电脑打开工作台时，mpv 立刻退出，工作台等满 30 秒后显示“准备播放器失败，准备超时”。原因是 mpv 的第三方构建项目在 2026-08-04 改成了动态链接 Vulkan 运行库，我们 08-14 的构建正好在这之后。本轮在没有显卡的 Windows Server 2019 虚拟机上复现了问题，比较了三种修法，并实测了推荐做法：自带一份 Khronos 官方 Vulkan 运行库，只在系统里没有时才用。用户在当晚选了推荐做法 (a′) + (c)，并同意下载 LunarG 组件包；源码已改完。当晚用“当前日常程序 + 本轮”编了一个只供测试的冻结程序和安装包（没有换入日常程序、没有发布），在没有显卡的 Server 2019 虚拟机里验收通过。这一步还发现并修好了一个问题：从资源管理器启动程序时，Windows 会为启动不了的 mpv 弹出系统错误框，mpv 就卡在那里不退出。

## Goal（用户同意后）

1. 没有 Vulkan 驱动的 Windows 电脑开箱就能打开工作台，播放、拖动、字幕正常。
2. 已经有显卡驱动的电脑行为不变：mpv 仍用系统自己的 `vulkan-1.dll`。
3. 万一 mpv 因为缺 DLL 启动不了，工作台在两三秒内说清楚原因和办法，不再等 30 秒后只说“准备超时”。
4. 第三方声明、许可原文、依赖锁、构建脚本同步更新。

## Non-goals

- 不换 mpv 构建，不改 mpv 的启动参数（Windows 仍是 `--vo=gpu-next --gpu-api=d3d11 --hwdec=auto-safe`）。
- 不装系统级 Vulkan Runtime（要管理员权限，本程序按当前用户安装）。
- 不处理 Studio 以外直接调用 `mpv.exe` 的开发脚本。
- 本轮不打包、不推送、不换入日常程序。

## Acceptance criteria（实现后）

1. 虚拟机快照 `after-075-checks`，删掉其中的测试补丁 `tools\mpv\vulkan-1.dll`，装上新候选：直接打开工程，工作台就绪，播放、暂停、跳转、字幕切换正常；mpv 进程加载的是程序自带的那份运行库。
2. 这台 NVIDIA 电脑上，工作台的 mpv 仍加载 `C:\Windows\System32\vulkan-1.dll`，硬件解码仍是 `d3d11va`。
3. 在虚拟机里删掉自带的那份运行库后打开工作台：3 秒内显示缺少运行库的说明（含 `vulkan-1.dll` 字样和办法），不再出现 30 秒的“准备超时”，也不再重复启动一个注定失败的 mpv。
4. 下一次程序内更新不会因为这项改动重新下载“媒体工具”组件。
5. `THIRD_PARTY_NOTICES.md`、`licenses/` 原文、`dependencies.lock.json` 都有这份运行库的来源、版本、SHA-256 和许可。

## Current state（2026-10-17 动手前）

- 随包 mpv：`mpv v0.41.0-923-g7b8915bc1`，shinchiro/mpv-winbuild-cmake 的 `mpv-x86_64-20260814-git-7b8915bc1d.7z`，见 `dependencies.lock.json` 的 `tools.mpv` 和 `scripts/collect_tools.ps1` 的 `Install-MpvTool`。`packaging/2byteasr_main.spec` 把整个 `tools/mpv` 收进冻结程序。
- `mpv.exe` 的 SHA-256 是 `09dc5c35…0a0243`。本机 `tools/mpv`、日常程序、0.7.4 和 0.7.5 发布载荷里都是同一个文件。
- Git 历史里只锁过这一个 mpv 构建（2026-08-18 `00eeb1f7` 起），以前没有随包过别的 mpv。
- Studio 启动 mpv：`twobyteasr/playback/studio_mpv.py` 的 `mpv_startup_arguments` 和 `MpvController.start`，用 `popen_hidden_subprocess` 启动，环境来自 `sanitized_child_environment`（继承父进程 PATH，只去掉冻结程序自己的目录）。
- 失败时：`twobyteasr/studio/studio_readiness.py` 的 `_tick` 在开始后满 30 秒才报“准备超时；请检查素材和播放器状态。”，不看 mpv 是否早已退出。

## Findings

### 1. 硬依赖从哪来

- `mpv.exe` 的普通导入表（不是延迟加载）里有 `vulkan-1.dll`，共 12 个函数，包括 `vkCreateWin32SurfaceKHR`、`vkGetInstanceProcAddr`、`vkGetPhysicalDeviceProperties2`。其余 46 个导入都是 Windows 自带的 DLL。证据：`tmp/vulkan-loader-20261017/harness/imports_current.json`（用 pefile 读 PE 头）。
- shinchiro 构建项目在 2026-08-04 合入提交 `5f773c91`“vulkan: disable static loader”（作者 zhongfly，08-01 写成）。理由是 Khronos 的开发者建议动态链接，并且 Khronos 说明静态链接在 Windows 上已经不受支持。在这之前，Vulkan 运行库是静态链接进 `mpv.exe` 的。
  - 对照：用户“下载”文件夹里有一份旧构建 `mpv-x86_64-20260201-git-40d2947.7z`（mpv v0.41.0-156）。只解出 `mpv.exe` 读 PE 头，没有运行：导入表里**没有** `vulkan-1.dll`。我们从没随包过这一版。
  - shinchiro 在 GitHub 上只保留最近约 30 个发布，SourceForge 上保留每周一版。SourceForge 上改动前能下到的最后一版是 `20260607`，下一版 `20260809` 已在改动之后。这只是按日期推断，没有下载核对。GitHub 上的最新版 `20261017` 构建脚本没变，仍是动态链接。
  - shinchiro 的 issue #831（2026-06-25 开）和 #842（2026-08-22 开）报的都是这个现象，至今没关闭，维护者没有表示要改回去。#842 的报告人把 Chrome 带的 `vulkan-1.dll` 复制到 mpv 旁边后就好了。
- **上游 mpv 自己的 Windows 构建（MSVC 版）就把 `vulkan-1.dll` 放在 `mpv.exe` 旁边一起发**（`ci/build-win32.ps1` 编 Vulkan-Loader，复制成 `build/vulkan-1.dll`）。Chrome 也一样，在自己的目录带一份。

### 2. Studio 实际用不用 Vulkan

不用。Windows 上 Studio 传 `--gpu-api=d3d11`。mpv 的详细日志里只建立 D3D11 设备；`--hwdec=auto-safe` 依次试 `d3d11va`、`nvdec`、`vaapi`、`d3d11va-copy`、`dxva2-copy`、`nvdec-copy`、`vaapi-copy`，从不试 Vulkan 解码，也不创建 Vulkan 实例。唯一带 “vulkan” 字样的一行是 libplacebo 报的着色器方言 `GLSL version: 450 (vulkan)`。所以 `vulkan-1.dll` 只是用来让 `mpv.exe` 能被 Windows 加载；它是哪个版本，不影响画面。

### 3. 受影响的电脑

- **System32 里没有 `vulkan-1.dll`**：虚拟机、远程桌面服务器、只装微软基本显示驱动的电脑、驱动不带 Vulkan 的老核显（Intel 大致是 Skylake 以前）。mpv 退出码 `0xC0000135`（找不到 DLL）。本轮已在虚拟机复现。
- **System32 里有很旧的 1.0.x 运行库**：这种文件没有 `vkGetPhysicalDeviceProperties2`（Vulkan 1.1 才有的函数），mpv 会以 `0xC0000139`（找不到入口点）退出。早年一些游戏的 Vulkan Runtime 安装包会留下这种文件，shinchiro #842 里 Haswell 电脑的报错就是这个函数名。这一类本轮**没有实测**，结论来自导入表和 Windows 的加载规则。
- 有正常显卡驱动的电脑（包括这台开发电脑）不受影响，所以一直没发现。

### 4. Windows 先在哪里找 `vulkan-1.dll`

程序启动时，Windows 依次查：`mpv.exe` 所在文件夹 → `System32` → Windows 文件夹 → 当前目录 → `PATH` 里的各个文件夹。因此：

- 放在 `mpv.exe` 旁边：任何电脑都用我们这份，系统里那份（不管新旧）都被盖过。
- 放在单独的文件夹、只加到 mpv 的 `PATH` 末尾：System32 里有就用系统的；**只有系统里完全没有时**才用我们这份。系统里是旧 1.0.x 时，仍然用旧的，盖不过。

### 5. 程序里已经有一份 Khronos 运行库

Remotion 自带的 Chromium（`renderer/node_modules/.remotion/chrome-headless-shell/win64/chrome-headless-shell-win64/vulkan-1.dll`）就是 Khronos Vulkan-Loader 1.4.349，946,688 字节，没有数字签名；Chromium 的 `LICENSE.headless_shell` 里有“Vulkan Loader Components”一节。0.7.5 安装后的虚拟机里也有这份（SHA-256 `1eae6dcd…efcfc14`）。本轮虚拟机实测用的就是它的副本，所以**没有下载任何新文件**。这台电脑 NVIDIA 驱动里的那份（1.4.341）由微软 WHQL 签名，但它属于驱动包，不适合拿来再分发。

### 6. 许可与分发义务

- Khronos Vulkan-Loader 大部分文件是 Apache-2.0。Windows 版还编进了 `loader/cJSON.c`（MIT，Dave Gamble and cJSON contributors）和 `loader/dirent_on_windows.c`（HPND-Kevlin-Henney），见上游 `REUSE.toml`。上游仓库没有 NOTICE 文件，所以 Apache-2.0 第 4(d) 条不适用；要随包附上 Apache-2.0 全文、MIT 和 HPND 的版权与许可文字，并写明来源和版本。没有修改源码。Apache-2.0 不要求提供源码，但按本项目的做法，应在锁文件和声明里写清上游标签。
- 与 mpv（GPL）同包没有冲突：运行库是单独的 DLL，Apache-2.0 与 GPLv3 兼容，而 mpv 是 GPL-2.0-or-later。
- Khronos 的《Loader Application Interface》“强烈不建议”程序自带运行库，理由是“随包的运行库可能和以后的驱动不兼容”，并建议附带 Vulkan Runtime 安装程序（要管理员权限，本程序做不到）。这个顾虑针对真正用 Vulkan 的程序；Studio 不创建 Vulkan 实例（第 2 条）。而且只在系统没有时才用（下面的 a′），有驱动的电脑根本不会加载我们这份。
- 官方可再分发的来源：LunarG 的 Vulkan Runtime 组件包。最新 1.4.363.0 为 `https://sdk.lunarg.com/sdk/download/1.4.363.0/windows/VulkanRT-X64-1.4.363.0-Components.zip`，18,211,191 字节，只用其中的 x64 `vulkan-1.dll`。用同样的文件名模式请求 1.4.341.1 返回 404，锁定版本前要先核实旧版本的下载地址是否长期有效。**这个包还没有下载**：下载要用户同意，签名和包内文件也就还没核对。

### 7. 放的位置决定下一次更新多大

程序内更新按组件下载（`twobyteasr/app/update_manifest.py`）。`tools/` 下的任何文件都属于“媒体工具”组件：0.7.5 时 16 个文件、解压 421 MB，`packaging.md` 估计压缩后约 211 MB。0.7.5 那次更新只下了 77.7 MB，因为媒体工具没变。把运行库放进 `tools/mpv/`，每个用户下一次更新都要多下一整个媒体工具组件。如果放在属于“主程序”组件的文件夹（例如 `third_party/vulkan-loader/`，主程序每版都会变），只多约 1 MB。具体文件夹要用 `update_manifest` 的分组规则核实。

### 8. 另外发现的问题（与本问题无关，本轮没改）

- **锁定的 mpv 下载地址已失效**：`https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20260814/…7z` 现在返回 404（shinchiro 会删掉旧的 GitHub 发布），SourceForge 上也没有 20260814 这一版。`collect_tools.ps1` 在一台新的构建机上已经取不到 mpv，只能靠现有的 `tools/mpv` 副本。建议另开一轮：把现有 mpv 文件夹存档，并在 SOURCES / 分发状态里记下上游发布已删除。
  - **2026-10-17 晚已解决**：另一个会话从上游自动构建的附件取回了未改动的原包，存到本项目 v0.6.5 发布，GitCode 有镜像。`collect_tools.ps1` 和 `dependencies.lock.json` 改用这两个地址，并保留原哈希校验。分支 `claude/sad-feynman-78b52f`（`6c36d2e2`），已交回共享工作区；详见 `licenses/SOURCES.md` 的“随附 mpv 的上游原包已存档”一节。
- 工作台的 30 秒准备计时**包括了“发现未保存的自动恢复版本”对话框停留的时间**：本轮第一次虚拟机测试中，对话框停了约 20–25 秒，按“打开正式保存”后很快报“准备音频 / 恢复工作区失败，准备超时”。这一轮被我误打进程序窗口的按键污染了，结论要单独复现。
- 虚拟机里工作台标题栏显示“音频端点无响应”（第二轮，冷启动后），画面和播放正常。没有追查；上一轮 8 项实测时声音是正常的。

## 三种修法

| | (a) 放在 `mpv.exe` 旁边 | (a′) 单独文件夹，只加到 mpv 的 PATH 末尾 | (b) 换没有硬依赖的 mpv 构建 | (c) 识别缺 DLL，直接说明原因 |
| --- | --- | --- | --- | --- |
| 没有 Vulkan 驱动的电脑 | 修好 | 修好 | 修好 | 仍打不开，但马上说清原因 |
| System32 里是旧 1.0.x | 修好 | 修不好（交给 c 说明） | 修好 | 说明 |
| 有正常驱动的电脑 | mpv 改用我们这份（本机实测画面、解码不变） | 完全不变 | 整个播放器换了，要重做验收 | 不变 |
| 代码改动 | 只改打包 | 启动 mpv 时追加一个 PATH 项，加测试 | 只改打包 | 准备阶段识别退出码，加文案和翻译 |
| 下一次更新的体积 | 多下媒体工具组件（估计约 211 MB） | 约 1 MB | 多下媒体工具组件 | 无 |
| 许可工作 | Vulkan-Loader 一项 | 同左 | 新 mpv 构建的全部声明、对应源码材料 | 无 |
| 别人的做法 | 上游 mpv MSVC 版、Chrome | — | — | — |
| 本轮证据 | 虚拟机：`--version` 和播放通过；本机 NVIDIA：与原样相同 | 虚拟机：未改动的 0.7.5 工作台就绪并播放，mpv 加载的是兜底那份 | 只读了旧构建的导入表 | 复现了现状：约 1 秒内就知道退出码，却等满 30 秒 |

(b) 的几条路都不划算：
- 退回 shinchiro `20260607`（SourceForge 上改动前最后一版）：mpv 倒退两个多月；以后升级 mpv 又会碰到同样问题。
- 改用上游 mpv 官方 Windows 构建：MSVC 版本身就带 `vulkan-1.dll`，等于 (a)。滚动开发版的旧文件会被删掉，没法锁定；正式标签 v0.41.0 发布于 2025 年 12 月，比现在用的还旧。
- 自己用 `-Dvulkan=disabled` 编译：要搭整套 MinGW 工具链，GPL 对应源码材料全部重做。

## Decisions

**2026-10-17 晚，用户选定 (a′) + (c)，并同意下载 LunarG Runtime 组件包（1.4.363.0）锁定版本。** 下面是当时的理由。

- (a′) 的理由：
  - 修好了这次实际遇到的那一类电脑（虚拟机、远程桌面、基本显示驱动）。
  - 有驱动的电脑一个字节都不变。我们只在 NVIDIA 上看过，AMD / Intel 驱动下没法逐一试，“不变”比“实测过一台”稳。
  - 下一次更新不用重下 211 MB 的媒体工具组件，对国内下载慢的用户更友好。
  - 用到的机制已经在没改过的 0.7.5 上验证过：同一个文件夹加进 PATH 后，工作台的 mpv 加载的就是它。
- (c) 兜底的情况：System32 里是旧 1.0.x 运行库、杀毒软件删了文件、安装不完整，或者以后 mpv 又多一个系统里没有的 DLL。用户能看到原因，不再等 30 秒。
- 如果用户更看重“旧 1.0.x 运行库的电脑也能直接用”，可以改选 **(a) + (c)**：代码最少，上游 mpv 和 Chrome 都这么做，本机实测没有影响。代价是下一次更新多下媒体工具组件（除非那一版本来就要换 FFmpeg / mpv / Node），而且要接受覆盖系统运行库这一点。
- 运行库从哪来：建议锁定 LunarG 官方 Runtime 组件包的某个版本（下载约 18 MB，要用户同意），只取 x64 `vulkan-1.dll`，并核对签名。不用 Chromium 那份，因为它会随 Remotion 升级悄悄变版本，而且没有签名。也不用显卡驱动里的那份。
- 不选 (b)，理由见上。
- 以后如果 Studio 改用 `--gpu-api=vulkan` 或 Vulkan 解码，要重新评估：那时运行库真的会被用到，版本要跟着更新。

## 实现（2026-10-17 晚，源码）

1. **取文件**：
   - `scripts/collect_tools.ps1` 新增 `Install-VulkanLoader`：下载 LunarG `VulkanRT-X64-1.4.363.0-Components.zip`，校验包和包内 `x64/vulkan-1.dll` 两个 SHA-256（`$ExpectedHashes`），放到 `tools/vulkan-loader/`，并附 `VulkanRT-License.txt`。已存在时只复核哈希。
   - 两个调用位置都加了：工具已就绪的分支，和完整收集的分支。
   - `dependencies.lock.json` 的 `tools.vulkan_loader` 记录版本、来源、两个哈希、签名者、上游标签 `v1.4.363`（`9e9518d2`）和安装位置。
   - 组件包核对结果：`vulkan-1.dll` 1.4.363.0，1,729,464 字节，LunarG, Inc. Authenticode 签名有效（DigiCert 时间戳），只导入 `CFGMGR32`、`KERNEL32`、`ADVAPI32`；mpv 用到的 12 个函数都有导出。
2. **放置**：`packaging/2byteasr_main.spec` 把 `tools/vulkan-loader` 装到 `third_party/vulkan-loader`。
   - 不能留在 `tools/` 下：已安装的旧版本在程序内更新时，会用**自己的**分组规则检查下载的组件包，`tools/` 开头的路径不属于“主程序”，更新会被拒绝。
   - 用 0.7.4、0.7.5 的发布源码实际算过：`third_party/vulkan-loader/*` 都归“主程序”，`tools/vulkan-loader/*` 归“媒体工具”。
   - `scripts/build_release.py` 的发布暂存也带上 `tools/vulkan-loader`；`scripts/build_frozen_setup.ps1` 缺 `third_party\vulkan-loader\vulkan-1.dll` 就停止编译安装包。
3. **启动 mpv**（`twobyteasr/playback/studio_mpv.py`）：
   - `vulkan_loader_fallback_dir()` 先找安装目录的 `third_party/vulkan-loader`，再找源码树的 `tools/vulkan-loader`，要求文件夹里真有 `vulkan-1.dll`。
   - `mpv_environment()` 在 `sanitized_child_environment()` 的基础上，只在 Windows 上把这个文件夹追加到 PATH **末尾**，已在 PATH 里就不重复。
   - `MpvController.start` 用它作为 mpv 的环境。所有生产代码启动 mpv 都经过这里。
4. **识别失败（c）**：
   - `MpvController.exit_code` 给出已退出 mpv 的退出码。
   - `startup_failure_message()` 把四个 Windows 加载器错误码翻成说明，附错误码：
     - `0xC0000135`：缺 DLL。
     - `0xC0000139`：入口点不对，多半是旧 `vulkan-1.dll`。
     - `0xC000007B`、`0xC000012F`：文件损坏或不兼容。`0xC000012F` 是实测时用假 DLL 发现的，原计划没有。
   - `StudioReadiness._tick` 在“准备播放器”完成前，每一轮都检查当前 mpv 的退出码；是这四个之一就马上以这段说明失败。普通退出码仍走原来的恢复和 30 秒超时。
   - 三段文案已加 zh-Hant / en / ja / ko 翻译。
5. **声明**：
   - `THIRD_PARTY_NOTICES.md` 加一行。
   - `licenses/COMPONENTS.md` 第 624 条（0.7.5 发布线上已有第 623 条 pylatexenc，共享工作区的这个文件还没有收入），`licenses/component-index.json` 加 `runtime:vulkan-loader` 和三份原文的 SHA。
   - `licenses/SOURCES.md` 加一节。
   - 原文在 `licenses/materials/vulkan-loader/1.4.363.0/`：LunarG 包内许可（含两段 MIT）、上游 `LICENSE.txt`（Apache-2.0）、`HPND-Kevlin-Henney.txt`。LunarG 那份没有收 HPND，所以从上游标签补上。
6. **文档**：
   - `docs/architecture/platform-support.md` 的 Vulkan 段和版本表。
   - `RECENT_CHANGES`、`PROJECT_STATE`、`TASKS`。
7. **启动 mpv 时关掉系统错误框**（虚拟机验收时发现，提交 `293816ab`）：
   - Windows 的子进程继承父进程的“错误模式”。从资源管理器或快捷方式启动的程序会弹系统错误框，mpv 缺 DLL 时就弹“由于找不到 vulkan-1.dll，无法继续执行代码”，并一直等用户点确定，不会退出。所以第 4 条拿不到退出码，最后仍是 30 秒超时。
   - `MpvController.start` 只在创建 mpv 进程的那一刻给本进程的错误模式加上 `SEM_FAILCRITICALERRORS`，之后马上恢复原值。mpv 启动不了就直接退出，由工作台给出说明。
8. **失败标记**（`ccc79580`）：`StudioReadiness.fail()` 把 ✗ 标在传进来的那一步。以前标在第一个还没完成的步骤上，mpv 提前失败时 ✗ 会落在“读取工程”上。

## 怎么复现（给以后的验证）

- 虚拟机：`G:\2ByteASR-vm`，先 `qemu-img snapshot -a after-075-checks vm2019\disk.qcow2`，再 `tools\start_vm.ps1 -Name 2019`，`tools\ctl_server.py` 提供脚本。
- 本轮的虚拟机脚本 `s12-vk.ps1`（在 `tmp/vulkan-loader-20261017/harness/`，运行时放到 `G:\2ByteASR-vm\ctl\share\`）：
  - `baseline`：删掉测试补丁，记录 System32 / 注册表 / 显卡，运行 `mpv --version`。
  - `fallback`：用 Chromium 那份运行库，分别测“PATH 兜底”和“放在 mpv 旁边”。
  - `studio-normal` / `studio-fallback`：原样或带 PATH 兜底打开工程。
  - `probe`：列出 mpv 进程实际加载的 `vulkan-1.dll`。
- 在虚拟机控制台里输入：`& "$env:TEMP\r.ps1" s12-vk baseline`。
- 只把一个窗口放在最前面再输入：点任务栏上已经在前面的窗口会把它最小化，按键就会打进别的程序（本轮第一次就是这样）。
- 用完把磁盘恢复到原来的快照（本轮结束时恢复成了 `after-update-check`）。

## Blockers

- 没有换入日常程序，也没有发布。下一次编日常程序时，构建机要有 `tools/vulkan-loader/`（共享工作区已经放好）。
- 没有“System32 里是旧 1.0.x 运行库”的测试机器。要在虚拟机里造一台，需要管理员账户和一份旧版运行库。

## Tasks

- [x] 查清随包 mpv 的来源和硬依赖从哪来；确认以前没有随包过别的 mpv
- [x] 在没有显卡的虚拟机里复现（删掉测试补丁）
- [x] 实测 PATH 兜底和放在 mpv 旁边两种做法（虚拟机）；本机 NVIDIA 上对比放在旁边的影响
- [x] 比较三种修法，写下建议
- [x] 用户决定：(a′) + (c)（2026-10-17 晚）
- [x] 下载并核对 LunarG Runtime 组件包，锁定 1.4.363.0
- [x] 实现：取文件、放置、启动 mpv、识别失败、声明、文档
- [x] 本机验证：有系统运行库时不变；只有兜底能满足时加载兜底；四类错误码马上说明；真实工程 0.27 秒失败并显示说明
- [x] 验收：冻结程序候选在虚拟机开箱打开工作台；删掉兜底后马上看到说明；更新清单里媒体工具组件不变（2026-10-17 晚，候选 r2）
- [ ] 换入日常程序、随下一版发布
- [x] 另开：mpv 下载地址失效（另一个会话已存档原包，改了下载地址）
- [ ] 另开（侧边会话进行中）：准备计时包含恢复对话框的时间

## Progress

- 2026-10-17 晚（侧边会话，只读代码，只在虚拟机和临时文件夹里试；共享工作区里除了 `tmp/vulkan-loader-20261017/` 证据文件夹，什么都没改）：
  - **来源**：Git 历史里只锁过 shinchiro `20260814`（`00eeb1f7` 起）；0.7.4、0.7.5 和日常程序里的 `mpv.exe` 相同（SHA-256 `09dc5c35…`）。shinchiro 在 2026-08-04 合入 `5f773c91`，改成动态链接 Vulkan 运行库；旧构建 `20260201` 的导入表里没有 `vulkan-1.dll`。
  - **虚拟机环境**：Windows Server 2019（17763），快照 `after-075-checks`，微软基本显示适配器，没有 System32 / SysWOW64 的 `vulkan-1.dll`，没有 Khronos 驱动注册项。脚本先删掉上一轮留下的测试补丁 `tools\mpv\vulkan-1.dll`（NVIDIA 那份 1.4.341）。
  - **结果**：

    | 检查 | 结果 |
    | --- | --- |
    | `mpv.exe --version`，原样 | 退出码 `0xC0000135`，两轮都一样 |
    | 0.7.5 打开工程，原样 | 第 24 秒仍停在“准备播放器”，之后显示“准备播放器失败 / 准备超时；请检查素材和播放器状态。”。程序日志：mpv 启动后约 0.5 秒就以 3221225781（`0xC0000135`）退出，约 3 秒后重试一次，又同样退出，然后一直等到 30 秒 |
    | 单独运行 mpv，PATH 末尾加兜底文件夹（Chromium 那份 1.4.349） | `--version` 退出码 0。按 Studio 的参数播放 6 秒：D3D11 设备是 Microsoft Basic Render Driver，软件解码，`VO: [gpu-next] 640x360`，退出码 0；进程加载的是兜底文件夹里的 `vulkan-1.dll` |
    | 单独运行 mpv，运行库放在 `mpv.exe` 旁边 | 同上，加载的是 `tools\mpv\vulkan-1.dll`；测完已删掉 |
    | **未改动的 0.7.5，只给它的 PATH 末尾加兜底文件夹，打开工程**（重新回到快照的干净一轮） | 读取工程、建立时间轴、准备播放器、准备音频、首屏绘制都通过，工作台打开，画面和特效字幕都显示；播放从 0:54.000 走到 0:57.152，字幕切到下一条；mpv（pid 1836）加载的是 `C:\Users\tester\AppData\Local\vk-fallback-test\vulkan-1.dll` |
    | 本机 RTX 5070 Ti，`mpv.exe` 复制到临时文件夹，有和没有旁边那份运行库各跑两次 | 两种都用 `d3d11va` 硬件解码，`VO: [gpu-next] 640x360 d3d11[nv12]`，约 4.36 秒播完；不同的只是加载哪份 `vulkan-1.dll`。两种在最小化时播完后都不退出（与运行库无关，40 秒后结束了进程） |

  - **证据**：`tmp/vulkan-loader-20261017/`
    - `run1/`：第一轮。复现、单独运行的 mpv 详细日志、程序日志包；其中 Studio 兜底那一项被误按的按键污染，不作数。
    - `run2/`：干净的第二轮。baseline、studio-fallback、probe、程序日志包。
    - `shots/`：关键截图。
    - `harness/`：虚拟机脚本、PE 导入表读取脚本及结果、输入的命令。
  - **收尾**：虚拟机磁盘恢复到本轮开始时的状态（`after-update-check`），QEMU 和控制服务都已停。
  - **没有验证**：
    - LunarG 组件包本身（没下载）。
    - System32 里是旧 1.0.x 运行库的电脑。
    - AMD / Intel 显卡上“放在 mpv 旁边”的影响。
    - (c) 的实现。
- 2026-10-17 晚，实现与本机验证（用户选定 (a′) + (c)，同意下载 LunarG 组件包）：
  - **组件包**：`VulkanRT-X64-1.4.363.0-Components.zip`，18,211,191 字节，SHA-256 `a25a927a…5769a`。
    - 包内有 x86 / x64 的 `vulkan-1.dll`、`vulkaninfo.exe` 和 pdb，只用 x64 `vulkan-1.dll`（`e1fcfc94…314a3`）和 `VulkanRT-License.txt`。
    - `collect_tools.ps1` 的新步骤单独跑过：在临时目录里下载、校验、放好，第二次跳过；把文件改坏后，被哈希校验拦下。
  - **测试**：`tests/test_mpv_vulkan_loader_fallback.py` 6 项和 `tests/test_studio_mpv.py` 20 项通过，`tests/test_studio_audio_recovery_grace.py` 通过。
    - `tests/test_i18n_round.py` 有 1 项失败，是已有的：英文表里本来就有 18 条带中文的值，改前改后都是 18；本轮新增的英文没有中文。
    - 运行时 LOCALAPPDATA 和 2BYTEASR_USER_DATA_ROOT 都指向临时目录。
  - **真实启动**：在这台电脑（RTX 5070 Ti）上，用 `MpvController.start` 起真实 mpv 和改过的副本。临时安装根里放了兜底文件夹。

    | 情况 | 结果 |
    | --- | --- |
    | 原样 mpv | 运行中；加载 `C:\Windows\SYSTEM32\vulkan-1.dll`（系统的赢） |
    | 副本把导入名改成 `vulkan-7.dll`，只有兜底文件夹里有这个名字 | 运行中；加载兜底文件夹里的那份（等于没有显卡驱动的电脑） |
    | 副本把导入名改成 `vulkan-9.dll`，哪里都没有 | 0.06 秒退出 `0xC0000135`，说明对 |
    | 副本旁放一个不是 DLL 的 `vulkan-1.dll` | 0.07 秒退出 `0xC000012F`，补进映射后说明对 |
    | 副本旁放没有 vk 导出的真 DLL | 0.09 秒退出 `0xC0000139`，说明对 |

  - **工作台**：源码运行，隐藏窗口，打开一个真实工程（8 秒测试视频）。
    - 用缺 DLL 的副本：0.27 秒“准备播放器失败”，显示缺少运行库的说明和 `0xC0000135`。改之前这里要等 30 秒，只说“准备超时”。
    - 对照用原样 mpv：0.59 秒完成“准备播放器”，音频、字幕、时间轴都完成。“首屏绘制”因为窗口隐藏没有完成，是这个检查方式的限制。
  - **文案**：英、日、韩、繁四种语言都能渲染出带错误码的说明。
  - **没有验证**：
    - 冻结程序打包。spec 只做了语法检查。
    - 新代码在虚拟机里的表现。
    - 旧 1.0.x 运行库的真实电脑。
    - AMD / Intel 显卡（这条路径上，有驱动的电脑不会加载我们这份）。
  - **交回共享工作区（2026-10-17 晚，未提交、未打包）**：
    - 用本轮的交回脚本，以快照 `52fc62e3` 为基准逐个文件三方合并，保留每个文件原来的换行和 BOM，共 24 个文件。
      - `PROJECT_STATE` 和英、日、韩翻译表在快照后被别的会话改过，合并没有冲突。
      - `RECENT_CHANGES` 按锚点把本轮条目插到最新位置。
    - 逐个核对：共享工作区相对快照的改动行数，与本轮提交完全一致。
    - 共享工作区的 `tools/vulkan-loader/` 已放好校验过的 `vulkan-1.dll` 和许可文件，下一次构建会带上。
    - 目录已重建，`document_library.py check` 通过（0 个错误）。
    - 在共享工作区跑新测试 6 项、mpv 测试 20 项、音频宽限 1 项、繁体界面 6 项，全部通过。
    - 源码运行时，mpv 的 PATH 末尾是 `tools\vulkan-loader`。

- 2026-10-17 晚，冻结程序候选与虚拟机验收（用户要求：在暂存目录编一个候选，不换入日常程序、不发布）：
  - **候选怎么来的**：
    - 底子是当前日常程序 `daily-20261017-shortcut-page`（`tmp/daily-20261017-shortcut-page/build-r5`，它的 EXE 与 `dist/2ByteASR` 相同）。日常程序还是旧的平铺目录结构，所以用 0.7.5 的移植办法，只把本轮代码提交移植过去：导入改回平铺名，`git merge-file`，翻译表只加本轮的键。
    - 许可文件在发布线上已有第 623 条 pylatexenc，本轮那一条改编为第 624 条。
    - 只为测试另加两样：`tools/vulkan-loader`，以及共享工作区的安装脚本。日常快照里的安装脚本还写 `MinVersion` 19045，会拒绝 Server 2019。
    - 驱动脚本、日志和证据在 `tmp/vulkan-loader-20261017/candidate/`（`vk_candidate.py stage | check | freeze | finish | compare | setup`）。
  - **候选本身的检查**：
    - 与日常程序逐个对比打包后的模块和文件：只有 `studio_mpv`、`studio_readiness` 两个模块变了；新增的文件只有 `third_party/vulkan-loader/` 两个和三份许可原文。
    - 文件扫描和构建核对通过。
    - 更新组件：`third_party/vulkan-loader/*` 在“主程序”里，“媒体工具”的内容哈希与日常程序相同。
  - **r1**（EXE `dcd28a0d…`，安装包 `c924e539…`）：
    - 虚拟机回到 `after-075-checks`，删掉旧补丁，确认 `mpv --version` 退出码为 `0xC0000135`。然后静默装上候选（覆盖 0.7.5）。
    - 用资源管理器同样的方式（`Start-Process`）打开工程：工作台开箱打开并播放，mpv 加载的是 `…\Programs\2ByteASR\third_party\vulkan-loader\vulkan-1.dll`。
    - 删掉这份兜底后再打开：Windows 弹出“mpv.exe - 系统错误：由于找不到 vulkan-1.dll，无法继续执行代码”，mpv 一直等着不退出。工作台 30 秒后仍只显示“准备超时”，点了确定，mpv 才以 `0xC0000135` 退出。
    - 在虚拟机里查过原因：工作台各进程的系统错误框都是开着的（ShellExecute 启动的默认状态）。用 CreateProcess 启动 mpv 时，父进程错误模式为 0 就弹框卡住；加上 `SEM_FAILCRITICALERRORS` 就立刻以 `0xC0000135` 退出。于是加了上面第 7 条。
    - 这台开发电脑的 Python 进程本来就带这个标志（错误模式 3），所以在本机从没看到过这个框。
    - 上一轮 0.7.5 的虚拟机复现没有弹框，原因没查清。
  - **r2**（只多了第 7 条，EXE `496113ea…`，安装包 `6707076e…`，1,031,376,121 字节）：虚拟机重新回到 `after-075-checks`，同样的步骤：

    | 检查 | 结果 |
    | --- | --- |
    | 装好后 | `third_party\vulkan-loader\vulkan-1.dll` 在（`e1fcfc94…`，1.4.363.0），`tools\mpv` 和 System32 里都没有 `vulkan-1.dll` |
    | 开箱打开工程 | 读取工程、建立时间轴、准备播放器、准备音频、准备字幕、首屏绘制都完成，工作台打开并自动播放到 1:19.876，字幕正常；mpv 加载的是 `third_party\vulkan-loader\vulkan-1.dll` |
    | 删掉兜底后再打开 | 没有系统错误框。mpv 22:34:38.892 启动，0.28 秒后读到 `0xC0000135`。22:34:39.165 显示“准备播放器失败：播放器缺少需要的运行库（通常是显卡驱动带的 vulkan-1.dll），无法启动（0xC0000135）。请重新安装 2ByteASR，或安装显卡驱动。”。改之前要等 30 秒，只说“准备超时” |

    - 这一轮看到 ✗ 标在“读取工程”上，原因是旧的 `fail()` 标第一个没完成的步骤。之后修了（第 8 条），只用测试验过，没有再编 r3 进虚拟机。
  - **证据**：
    - `tmp/vulkan-loader-20261017/candidate/vm-r1/`：含系统错误框截图和错误模式实验 `vk-errmode*.txt`。
    - `tmp/vulkan-loader-20261017/candidate/vm-r2/`。
    - 候选在 `candidate/build-r2/payload` 与 `build-r2/setup`，只供测试。
  - **收尾**：虚拟机磁盘恢复到 `after-update-check`，QEMU 和控制服务已停，分享目录里的安装包副本已删。
  - **测试**：本轮测试文件现在 7 项（加了错误模式），在工作区和暂存的候选源码里都通过。
  - **没有验证**：
    - 用户自己双击桌面图标启动（这次用的是同样走 ShellExecute 的 `Start-Process`）。
    - 程序内更新到这个候选（分组已对照 0.7.4 / 0.7.5 的规则算过）。
    - r3（第 8 条）的冻结程序。
