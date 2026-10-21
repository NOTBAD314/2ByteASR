# 2026-10-17 随包 mpv 的上游下载地址已失效：把原包存进项目自己的发布

## 一句话

`scripts/collect_tools.ps1` 和 `dependencies.lock.json` 锁定的 mpv 压缩包 `mpv-x86_64-20260814-git-7b8915bc1d.7z` 现在下不到了：上游 shinchiro/mpv-winbuild-cmake 只保留最近 30 个 GitHub 发布，20260814 这一版已被自动删掉，SourceForge 也没有这一版。所以在一台没有 `tools/mpv` 的新构建机上，构建脚本会失败；现在能打包，只是因为这台电脑上还留着 `tools/mpv`。这台电脑上也找不到原来的 7z。**但原包还能取回**：上游当天的自动构建记录里还留着同一个文件，到 **2026-11-12** 过期。

**2026-10-17 晚更新（用户同意 A1 后已做）**：原包已从上游构建记录取回，哈希与锁定的相同，13 个文件与随包的逐字节相同。原包已原样追加到本项目 v0.6.5 发布（GitHub 和 GitCode），两边发布说明都写了对应源码位置。`collect_tools.ps1` 改从这里下载，哈希不变；锁文件和许可文档已同步。随包程序和已发布安装包都没有变。过程中 GitCode 两次把 v0.6.5 当成“最新”，都当场把 v0.7.5 标了回来。详见文末 Progress。

## Goal（用户同意后）

1. 在一台全新的构建机上，`collect_tools.ps1` 能取到 mpv。拿到的仍是同一个压缩包（SHA-256 `1bf3b029…e390f9` 不变），解出的文件与 0.7.4 / 0.7.5 安装包里的完全相同。
2. 下载地址放在项目自己能长期控制的地方（GitHub 发布和 GitCode 镜像），不再依赖会被上游删掉的地址。
3. 存档的 mpv 程序旁边写明对应源码在哪里，满足 GPL 的要求；许可文档写明上游发布已删除、项目存档在哪里、上游用的是哪个构建配方提交。
4. 程序内更新不受影响：GitHub 和 GitCode 上“最新版本”仍是 v0.7.5。

## Non-goals

- 不换 mpv 版本。换版本和 `vulkan-1.dll` 问题见 [2026-10-17-mpv-vulkan-loader.md](../active/2026-10-17-mpv-vulkan-loader.md)（2026-10-17 21:36 已交回共享工作区）。
- 不重新打包、不发布新版本、不换入日常程序。mpv 文件本身一个字节都不变。
- 不补 mpv 静态依赖库的全部精确源码。这是许可文档里早就记录的缺口，本轮只在相关处如实说明，不推定已满足。
- 不处理 FFmpeg、minGit、uv 的下载问题（见 Findings 7，另开一轮）。

## Acceptance criteria（实现后）

1. 删掉 `tools/mpv`，或用 `-ToolsDir` 指向一个空目录，运行 `collect_tools.ps1`：能下到 mpv 压缩包，SHA-256 校验通过；解出的 13 个文件与 `dist/2ByteASR/2byteasr_components.json` 里登记的 13 个 `tools/mpv/*` 哈希逐个相同。
2. 新地址在 GitHub 和 GitCode 都能匿名下载（不登录、不带 Cookie），两边文件的 SHA-256 都是 `1bf3b029…e390f9`。
3. 存档所在的发布页上写有一段说明：这是上游原包、没有修改、对应源码在哪里。
4. `https://github.com/NOTBAD314/2ByteASR/releases/latest` 仍指向 v0.7.5；GitCode 的 `releases/latest` 接口仍返回 v0.7.5；0.7.5 的程序内更新检查结果不变。
5. `dependencies.lock.json`、`licenses/SOURCES.md`、`licenses/DISTRIBUTION-STATUS.md`、`licenses/COMPONENTS.md` 第 409 项、`licenses/component-index.json` 写明：新地址、上游原地址已删除、上游构建配方提交 `cd1edc11`、上游构建记录编号。

## Current state（2026-10-17 动手前）

- `scripts/collect_tools.ps1` 的 `Install-MpvTool` 只有一个下载地址：`https://github.com/shinchiro/mpv-winbuild-cmake/releases/download/20260814/mpv-x86_64-20260814-git-7b8915bc1d.7z`。下载后用 `Assert-ExpectedHash` 校验 `1bf3b029…e390f9`，再用 7-Zip 解压。`tools/mpv/mpv.exe` 已存在时整个步骤跳过。
- `dependencies.lock.json` 的 `tools.mpv.source` 是同一个地址。程序和测试都不读这一段，只有 `licenses/component-index.json` 照抄了它。
- 共享工作区的 `tools/mpv` 有 13 个文件，`mpv.exe` 的 SHA-256 是 `09dc5c35…0a0243`。2026-10-17 逐个核对：这 13 个文件与 0.7.5 组件清单（`dist/2ByteASR/2byteasr_components.json`）登记的哈希完全相同，没有多也没有少。
- 许可文档对这个 mpv 的现有说法：
  - `licenses/SOURCES.md` 的 0.6.5 对应源码表：mpv 和 FFmpeg 的精确提交源码（`mpv-7b8915bc1.tar.gz`、`ffmpeg-1d7b14f61.tar.gz`）在 v0.6.5 发布附件 `2ByteASR-0.5.0-ThirdParty-Sources.zip` 里；构建系统只写了仓库地址，**没有写是哪个提交**。
  - 同一文件的旧表（第 50 行）写的是“其余链接依赖及实际构建配方仍缺”，与 0.6.5 表的“未提供：无”说法不一致。
  - `licenses/COMPONENTS.md` 第 409 项写着“修改/补丁：未证明逐字节未修改”。

## Findings

### 1. 地址确实失效，SourceForge 也没有这一版（2026-10-17 实查）

- 锁定的地址返回 HTTP 404。GitHub 接口查 `releases/tags/20260814` 和 `git/refs/tags/20260814` 都是 404：发布和标签都删了。
- 上游自动构建流程最后一步写着“只保留最近 30 个标签和发布”。今天 GitHub 上一共 30 个，最旧的是 `20260831`，最新的是 `20261017`。按这个数量推算，20260814 大约在 9 月中下旬被自动删掉。
- SourceForge `mpv-player-windows/files/64bit` 一直保留到 2020 年的旧包，但只收上游每周手动选择上传的那一版。2026 年 8 月附近只有 `20260607`、`20260809`、`20260830`、`20260920`，没有 `20260814`。
- 结论：今天在一台新构建机上，`collect_tools.ps1` 一定在 mpv 这一步失败。

### 2. 这台电脑上找不到原包

- 2026-10-17 扫了 C 到 I 共 7 个盘，约 780 万个文件：
  - 按文件名找含 `20260814` 或 `7b8915bc1d` 的：只有无关的 QQ、剪映日志。
  - 对所有 5 MB 到 400 MB 之间的 `.7z` 文件和回收站里的文件（共 217 个）算 SHA-256：没有一个是 `1bf3b029…`。
  - 约 4,100 个没有权限进入的系统目录没有查。
- “下载”文件夹里只有更早的 `mpv-x86_64-20260201-git-40d2947.7z` 和两个 `mpv-dev` 包，与本项目随包的不是同一版。
- `collect_tools.ps1` 在成功后会删掉临时下载目录 `%TEMP%\2byteasr-tools`，所以当初下载的 7z 没有留下。
- 扫描结果在 shared notes 的 `mpv-archive-20261017/disk-search-result.json`。

### 3. 原包还能从上游的构建记录取回（期限 2026-11-12）

- 20260814 这一版来自上游 GitHub Actions 的运行 [31755832255](https://github.com/shinchiro/mpv-winbuild-cmake/actions/runs/31755832255)（“mpv clang”，2026-08-14 00:00 UTC 开始，结果成功），构建配方提交是 `cd1edc11dc6887a50f705717619d879f5a93a488`（2026-08-06 “libsrt: disable pthread_atfork”）。这个提交在上游仓库里仍然存在。
- 这次运行的“Upload releases”步骤日志里，逐条记下了上传到 20260814 发布的文件。其中 `mpv-x86_64-20260814-git-7b8915bc1d.7z` 是 33,583,248 字节，GitHub 服务端摘要 `sha256:1bf3b029da2c98e605e00e85f21ee3142f22a1dcc4ceb5c827b5c51e36e390f9`，**与我们锁定的完全相同**。所以锁定的就是这次运行的产物。
- 同一次运行的 x86_64 构建步骤还把这个 7z 存成了一个 Actions 附件：
  - 名称 `mpv-x86_64`，编号 9203486021，33,592,967 字节；上传时记录的附件 SHA-256 是 `24dac5b7…1eef09`。
  - 附件里装的是 `release_x86_64/mpv-x86_64*`，也就是后来上传到发布页的同一个 7z（发布步骤从缓存取的就是这个目录）。
  - **2026-11-12 00:00 UTC 过期**，过期后就再也取不回原包了。
  - 下载要登录 GitHub（这台电脑的 `gh` 已登录），约 33.6 MB。**本轮还没有下载**：下载要用户同意。
- 这次运行的日志（构建 x86_64 的那一步、上传发布的那一步）和当时的流程文件 `mpv_clang.yml` 已存到 shared notes 的 `mpv-archive-20261017/upstream-logs/`。日志也会在大约同一时间过期；上游发布页原来写的“Workflow run”链接已经跟着发布一起删了，所以这几份日志是“这个 7z 来自配方 `cd1edc11`”的唯一公开证据。

### 4. 项目自己的发布里其实已经有这 13 个文件

- 0.7.5 签名更新清单里的“媒体工具”组件（`content_sha256` `be218e59…`）仍然指向 v0.6.5 发布附件 `2ByteASR-0.6.5-tools-be218e599469.zip`（158,327,144 字节，SHA-256 `ebf40c3f…`）。这个组件包含全部 13 个 mpv 文件，另外还有 FFmpeg（gyan 9.0）和 `node.exe`。
- mpv 的对应源码 `2ByteASR-0.5.0-ThirdParty-Sources.zip` 也在 v0.6.5 发布里。
- 所以就算原包取不回来，构建也不至于断：可以从这个组件包里取出 `tools/mpv`。代价是：要下载 158 MB，而 mpv 本身只有 33 MB；构建依赖于一个旧版本的内部更新包；而且不是上游原包，没法证明“与上游逐字节相同”。

### 5. 放在哪里会不会碰到程序内更新

- 稳定通道读 `releases/latest/download/2ByteASR-update.json`（`twobyteasr/app/updater.py` 的 `STABLE_FEED`）。如果新建一个普通发布，GitHub 可能把它当成“最新”，稳定通道就会找不到更新清单。新建发布必须标成预发布，并且加 `--latest=false`。
- 预发布通道列出最近 20 个发布，跳过标签不是版本号的（`_prerelease_feed` 里 `parse_version` 失败就跳过），所以 `deps-…` 这样的标签不会被误用。
- GitCode 上**最后创建的发布自动成为“最新”**，除非再把 v0.7.5 标回最新（`release_pipeline.py` 已有 `mark_latest`）。在 GitCode 新建发布的那一段时间里，程序走 GitCode 线路检查更新会拿到一个不是版本号的标签。
- **往已有的 v0.6.5 发布追加一个附件**，GitHub 的“最新”不变；更新程序只按文件名找清单，不受多一个附件的影响。
  - **更正（实做时发现）**：GitCode 不是这样。往 v0.6.5 传一个附件、或只改它的说明（不带 `release_status`），GitCode 都会把 v0.6.5 变成“最新”。两次都在一分钟内用 `mark_latest` 把 v0.7.5 标了回来（标题和说明逐字不变），匿名查询确认。以后改旧发布都要这样补一步。v0.6.5 的签名 `SHA256SUMS.txt` 不会包含这个新附件。这没有关系，因为构建脚本用锁定的 SHA-256 自己校验。

### 6. GPL 方面要注意什么

- 这个 mpv 构建开启了 `gpl` 功能，静态链接了 FFmpeg 等 GPL 库，按 GPL 处理（mpv 本身是 GPL-2.0-or-later，本项目走 GPLv3 路线，见 `licenses/GPL3_ROUTE.md`）。
- **上游删掉二进制发布，本身不产生新的源码缺口**。我们的义务来自我们自己分发的安装包，而对应源码从来不是那个 7z：
  - mpv、FFmpeg 的精确提交源码：在 v0.6.5 发布附件里。
  - 构建配方：在上游仓库里，提交 `cd1edc11` 仍然公开可取。
- **会受影响的是“指向”**：
  - `SOURCES.md` 只写了构建系统的仓库地址，没写提交。原来要从上游发布页的“Workflow run”链接才能找到是哪个提交，这个链接已经随发布删了。应补上 `cd1edc11` 和运行编号。
  - GPLv3 §6(d) 要求对应源码在需要的期间一直能取到；放在第三方服务器上的部分，责任仍在我们。上游仓库提交目前没有删除的迹象，但应把配方提交写死。是否像 BtbN FFmpeg 那样把构建仓库在该提交的快照也存进 `licenses/source-materials/`，作为可选项（Decisions）。
- **我们自己再放一份 mpv 7z，也算分发 GPL 程序**（虽然同样的文件早已随安装包和 v0.6.5 的组件包分发过）。按 GPLv3 §6(d)，要在程序旁边写清楚对应源码在哪里。放在 v0.6.5 时，对应源码就在同一个发布页，最直接。
- 缺口照旧：上游每次构建时取各依赖库的最新 git 版本，构建日志里不记录各库的提交，所以“其余静态依赖库的精确源码”仍然缺。本轮在新增的说明里照实写，不说已满足。
- **能顺带关闭一个旧问题**：取回原包后，把它解开，与随包的 13 个文件逐个比对。如果全部相同，就能把 `COMPONENTS.md` 第 409 项的“未证明逐字节未修改”改成“与上游原包逐字节相同（附核对记录）”。

### 7. 另外发现的问题（与本轮无关，本轮没改）

- `collect_tools.ps1` 的 FFmpeg 一步下载的是 gyan 的 `ffmpeg-release-essentials.zip`：这是一个会随时变化的“最新版”地址，没有锁版本，也没有哈希校验。而开发树从 2026-10-14 起已改用 BtbN 月末构建（`licenses/DISTRIBUTION-STATUS.md`）。也就是说，在新构建机上跑这个脚本，得到的 FFmpeg 和许可文档说的不是同一个。`dependencies.lock.json` 的 `tools` 下也只有 mpv 一项。
- minGit 和 uv 的压缩包没有哈希校验（只校验了解出来的 `uv.exe`）。
- 建议另开一轮，把 `tools/` 下每个文件的来源都锁定版本和哈希，并把 BtbN 的取法写进脚本。

## 几种做法

| | (A) 取回上游原包，存到项目发布 | (B) 从随包文件重新打一个包 | (C) 从 v0.6.5 的“媒体工具”组件包里取 | (D) 换成 SourceForge 上长期保留的新构建 |
| --- | --- | --- | --- | --- |
| 拿到的文件 | 上游原包，逐字节相同 | 13 个文件相同，压缩包是我们自己打的 | 13 个文件相同 | 新的 mpv，要重新验收 |
| 锁定的 SHA-256 | 不变（`1bf3b029…`） | 改成新包的；另外校验解出的文件 | 改成组件包的 `ebf40c3f…`；另外校验解出的文件 | 全部重来 |
| 要上传 | 一个 33.6 MB 的文件（GitHub + GitCode） | 一个约 35 MB 的文件 | 不用（已经在 v0.6.5 上） | 不用（但最好照样存档） |
| 构建机每次下载 | 33.6 MB | 约 35 MB | 158 MB | 约 33 MB |
| 能否证明与上游相同 | 能，还能顺带关闭 `COMPONENTS.md` 的旧问题 | 不能 | 不能 | — |
| 期限 | **2026-11-12 前必须下载** | 无 | 无 | 无 |
| 其他 | 构建机仍要装 7-Zip | 可以打成 zip，构建机不再需要 7-Zip | 构建依赖一个旧版本的内部更新包；v0.6.5 若被清理就断 | 与 Vulkan 计划一起考虑；8 月以后的构建都要 `vulkan-1.dll` |

### (A) 放在哪里

- **(A1) 追加到已有的 v0.6.5 发布**（GitHub 和 GitCode 各一份）：
  - 不新建标签，两边的“最新”都不变。
  - mpv 的对应源码 `2ByteASR-0.5.0-ThirdParty-Sources.zip` 和“媒体工具”组件包都在这个发布里，程序和源码放在同一个地方。
  - 要在 v0.6.5 的发布说明末尾加一段话。按已知的坑：编辑发布说明时要同时传 `tag_name` 和 `target_commitish`，GitCode 的说明要同步。
- **(A2) 新建一个专门的发布**，例如标签 `deps-mpv-20260814`：
  - 更清楚，以后其他构建输入也能放进来。
  - GitHub 上要标成预发布并加 `--latest=false`。
  - GitCode 上新建后要立刻把 v0.7.5 标回“最新”。
  - 新标签会进到公开仓库和 GitCode 镜像。

## Decisions

**建议：(A1)，并在 2026-11-12 之前完成下载。(B) 作为取回失败时的备用。** 用户 2026-10-17 选定 (A1)，同意下载、上传、改脚本和许可文档；取回成功，没有用到 (B)。

- 理由：
  - 只有 (A) 能保持锁定的哈希不变，并证明随包文件与上游逐字节相同。
  - (A1) 不碰任何“最新版本”标记，所以程序内更新零风险；程序和对应源码放在同一个发布页。
  - 上传量只有 33.6 MB。
- 如果附件下载失败，或者解出的 7z 哈希不是 `1bf3b029…`，就改用 (B)：
  - 用固定的文件顺序和时间戳，把共享工作区的 `tools/mpv`（已核对与 0.7.5 相同）打成 zip，同样放到 v0.6.5。
  - `collect_tools.ps1` 改为校验新 zip 的哈希，并在解压后逐个校验 13 个文件。
  - 许可文档照实写“上游原包已无法取得，存档是项目从已分发文件重新打的包”。
- 不选 (C) 作主地址：多下 120 MB，而且构建会依赖旧版本的内部包。可以在文档里写成“两个地址都失效时，手动从 v0.6.5 组件包取出 `tools/mpv`”的应急办法。
- 不在本轮做 (D)。以后换 mpv 构建时（Vulkan 计划里也可能涉及），定下版本的当天就把上游原包传到项目发布，不要等上游删除。能选 SourceForge 每周版时优先选它，因为 SourceForge 长期保留。
- 构建仓库快照（可选，建议做）：参照 BtbN FFmpeg 的做法，把 `shinchiro/mpv-winbuild-cmake` 在 `cd1edc11` 的源码快照（估计几百 KB，未下载）存进 `licenses/source-materials/`。这样即使上游以后删库，构建配方仍可取得。这一步也要下载，要用户同意。

## Tasks（同意后）

1. **取回原包**（需同意下载，约 33.6 MB）：在 `tmp/mpv-archive-20261017/` 下新建空目录。用 `gh api repos/shinchiro/mpv-winbuild-cmake/actions/artifacts/9203486021/zip` 取附件压缩包，先核对它的 SHA-256 是不是 `24dac5b7…1eef09`（不同也继续，以里层为准）；再解出里面的 7z，核对 `1bf3b029…e390f9` 和 33,583,248 字节。下载的文件和解压结果都当作不可信数据处理，不在解压目录里运行任何东西。
2. **核对内容**：用 7-Zip 把 7z 解到另一个空目录，13 个文件与 `2byteasr_components.json` 的哈希逐个比对；把比对结果存成核对记录。
3. **上传**（需同意；按用户选的 A1 或 A2）：
   - GitHub：`gh release upload v0.6.5 <7z> -R NOTBAD314/2ByteASR`。
   - GitCode：用已有的 GitCode 发布脚本传到同名发布。
   - 两边都匿名下载一次，核对 SHA-256。
   - 在发布说明里加一段：上游原包、未修改、上游构建运行编号和配方提交、对应源码在本页的哪个附件、仍缺什么。
4. **改构建脚本** `scripts/collect_tools.ps1`：
   - `Install-MpvTool` 改成依次尝试三个地址：项目 GitHub 发布、GitCode 发布、`https://gh-proxy.com/` 加 GitHub 地址。
   - 压缩包名和 `ExpectedHashes` 里的 SHA-256 都不变。
   - 加一行注释，说明上游只保留 30 个发布。
5. **改锁文件** `dependencies.lock.json` 的 `tools.mpv`：
   - `source` 改成项目的 GitHub 地址。
   - 新增 `mirrors`（GitCode 地址）、`upstream_source`（原地址，注明已于 2026-09 被上游删除）、`build_recipe_commit`（`cd1edc11…`）、`build_run`（运行地址）。
   - 同步 `licenses/component-index.json` 里照抄的那一段。
6. **改许可文档**：
   - `licenses/SOURCES.md`：加一节带日期的说明；0.6.5 表里的构建系统补上提交号；指出第 50 行与 0.6.5 表说法不一致，以 0.6.5 表加本节为准。
   - `licenses/DISTRIBUTION-STATUS.md`：加一节带日期的说明（已发布的安装包不变；构建输入改存项目发布）。
   - `licenses/COMPONENTS.md` 第 409 项：按第 2 步的结果更新“修改/补丁”。
   - `licenses/source-materials/build-records/`：加 `mpv-upstream-run.txt`，摘录运行编号、配方提交、发布附件大小和摘要、Actions 附件摘要；日志全文按需要一起存。
7. **验证**：
   - 在空目录跑一遍 `collect_tools.ps1 -ToolsDir <空目录>`。它会把 FFmpeg 等全部重新下一遍；也可以先放入其他工具只删 mpv，走“只补 mpv”的那条路。两条路至少各跑一次。
   - 匿名检查 GitHub 和 GitCode 的“最新”仍是 v0.7.5。
   - 跑 `python -X utf8 scripts/document_library.py build` 和 `check`。
8. **记录**：`docs/PROJECT_STATE.md` 和 `docs/RECENT_CHANGES.md` 各加一句；在打包说明里写上规矩：“以后换 mpv 构建时，当天把上游原包传到项目发布”。

## Blockers

- ~~下载上游附件、选 A1/A2、改脚本和锁文件要用户同意~~：用户 2026-10-17 选了 A1 并同意下载、上传和修改，已完成（见 Progress）。
- ~~构建仓库快照是否存档~~：用户同意，已下载并整理（见 Progress）。
- ~~配方源码包要不要随包~~：2026-10-17 用户决定只作内部证据，留在共享工作区 `tmp/mpv-archive-20261017/recipe/`；`licenses/` 只放 README 和 `packages.json`，配方指向上游公开提交。原先的考虑如下：配方仓库没有许可文件，源码包要不要放进会随安装包分发的 `licenses/source-materials/`。目前只存在共享工作区 `tmp/`，`licenses/` 里只放本项目写的说明和清单。可选做法：照放（理由是 GPL 对应源码包含构建脚本，上游公开发布了这些脚本和 GPL 程序）；或者保持现状；或者先请上游补一个许可（要对外发 issue，需用户同意）。
- ~~从空文件夹跑整个脚本的检查~~：21:52 跑完，通过（见 Progress）。

## Progress

- 2026-10-17 21:52–21:56：**验收全部通过，计划移入 completed。**
  - 从空文件夹跑整个 `collect_tools.ps1`（合并 Vulkan 之前的版本）：FFmpeg、minGit、uv、两个 Python 安装器、mpv 依次下载完成，退出码 0。大部分时间花在 gyan.dev 的 FFmpeg 下载上（约 75 KB/s）。mpv 的 13 个文件与 0.7.5 组件清单逐个相同。
  - 用这个完整的工具文件夹删掉 `mpv`，放入共享工作区现有的 `tools/vulkan-loader`（避免重下），再跑共享工作区里合并后的脚本。走“只缺 mpv”那条路，输出“已就绪（含 mpv 与 Vulkan 运行库兜底）”，退出码 0，13 个文件同样逐个相同。
  - 两次运行结束后，临时下载目录 `%TEMP%byteasr-tools` 都已被脚本删掉。
- 2026-10-17 21:50 后（用户同意存档配方快照）：
  - 用 `gh api …/tarball/cd1edc11…` 取得配方源码包：81,599 字节，SHA-256 `d82f5f06…c4c2c`，171 个文件（与上游该提交的文件数相同），包头注释是提交号。
  - 发现配方仓库没有许可文件。整个 `licenses/` 会随安装包分发，所以源码包没有放进去，存在 `tmp/mpv-archive-20261017/recipe/`，等用户决定。
  - 新增 `licenses/source-materials/shinchiro-mpv-winbuild-cmake-cd1edc11/`：
    - `README.md`：来源、对应源码组成、许可问题、已知限制。
    - `packages.json`：113 个包的来源和固定方式；按构建日志的下载目标，标出这次用到的 90 个。用到的包里，52 个取默认分支、32 个取指定分支，5 个是带哈希的固定压缩包。另有 9 个配方补丁。
    - 生成脚本在 scratchpad 的 `recipe_sources.py`，只读源码包、不解压。
  - 更新了 `SOURCES.md` 2026-10-17 节和 `PROJECT_STATE.md`。
  - 从空文件夹跑整个 `collect_tools.ps1` 的检查仍卡在 gyan.dev 的 FFmpeg 下载。
- 2026-10-17 21:30–21:50（用户同意 A1 后）：
  - **取回**：用 `gh api …/actions/artifacts/9203486021/zip` 下载附件，SHA-256 `24dac5b7…` 与上游记录相同；附件里只有一个文件，取出后 33,583,248 字节、`1bf3b029…`，与锁定的相同。文件在 worktree 的 `tmp/mpv-archive-20261017/`（被 gitignore）。
  - **核对**：用 7-Zip 解到空目录，13 个文件与 0.7.5 组件清单、共享工作区 `tools/mpv` 三方逐字节相同（`compare-13-files.json`，摘要进了构建记录）。0.6.5 至 0.7.5 每一版更新清单的“媒体工具”组件都是同一个 `be218e59…`。
  - **上传**：GitHub `gh release upload v0.6.5`，服务端摘要和匿名下载都是 `1bf3b029…`；GitCode 用 `scripts/gitcode_release.py` 的 `upload` 传到同名发布，匿名下载核对通过。
  - **发布说明**：GitHub v0.6.5 在“源码与校验”里加了一条中文说明，英文摘要加了一句（标签、目标提交、19 个附件不变）；GitCode v0.6.5 加了一句，指向 GitHub 页面。改前的说明存在 scratchpad。
  - **GitCode“最新”**：上传和改说明各让 v0.6.5 变成一次“最新”，两次都立刻把 v0.7.5 标回（标题、说明逐字不变）。GitHub 的“最新”一直是 v0.7.5。记忆里补了这条。
  - **改文件**：`collect_tools.ps1`（三个镜像逐个校验）、`dependencies.lock.json`、`licenses/component-index.json`、`COMPONENTS.md` 第 409 项、`SOURCES.md` 新节、`DISTRIBUTION-STATUS.md` 新节、`source-materials/build-records/mpv-upstream-run.txt`、`docs/architecture/packaging.md`、`PROJECT_STATE.md`、`RECENT_CHANGES.md`。
  - **合并**：21:36 另一个会话把 Vulkan 运行库兜底交回了共享工作区，也改了 `collect_tools.ps1`、锁文件和许可文档。重新快照后合并：脚本和 JSON 自动合并（两边改的位置不同），`SOURCES.md` 两节都保留（Vulkan 一节在前）。
  - **测试**：从合并前的脚本取出 `Install-MpvTool` 等函数，在空文件夹实跑：正常时从 GitHub 拿到 13 个文件，哈希全对；把 GitHub 地址换成不存在的文件时，退到 GitCode，同样拿到 13 个相同文件。合并后的脚本 PowerShell 语法检查 0 错误。本机 `tools/` 没有 uv 和 Python 安装器，所以“只缺 mpv”那条路没法直接跑。
- 2026-10-17 21:20 起：核实 404 和 SourceForge；扫完这台电脑的 7 个盘，没有找到原包；在上游 Actions 找到原包的构建记录和仍未过期的附件，从发布日志核对到哈希相同；确认共享工作区 `tools/mpv` 与 0.7.5 组件清单逐个相同；确认 v0.6.5 发布已有“媒体工具”组件包和 mpv 对应源码；核对了更新程序选择“最新版本”的方式。没有下载二进制、没有上传、没有改脚本和锁文件。
