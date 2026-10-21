# 打包 / 安装 / 运行环境架构

## 2026-10-21：开工程与双语修订进入日常0.8.2

以已验收开工程候选为基底，补回工坊服务测试必需的 assets/diagnostics/speech_en.wav，在独立源添加缺件检查后重建 daily-20261021-open-followup。运行库OpenSSL的PE区段与旧日常相同，Python基础库规范化代码相同；原始签名/构建元数据差异有回执。旧MOSS egg-info为安装生成元数据，按打包规则排除。

原根启动器保持不变，整体换入dist/2ByteASR；原0.8.1完整移动到本轮previous-daily，带路径/版本/清单保护的回退入口已用独立样本测试。外部桥接器等待真正GUI进程句柄结束；新包10次开启及原启动器完整工作流通过。[固定来源与回退](../../releases/local-daily-20261021-open-followup/README.zh-TW.md)。

## 2026-10-21：0.8.1 固定来源的日誌整合包

本次以实际 daily-stall 的固定源码 `787ab9db`／来源 `c7459783…` 为基底，在独立 Git 中三方合入日志，补齐已有任务遗漏，最终产品提交 `4d319028`／来源 `d349b96f…`，版本和 Windows 资源均为 0.8.1。1482 项输入与实际包、801 个编译模块相符；与原日常比对没有模块遗漏或非预期变化，1301 个原生依赖文件一致。完整来源与实际 EXE 使用同一份冻结快照。

固定源、测试包、独立配置启动器、Git 历史／差异和示例 ZIP 保存在 `releases/diagnostics-081-integrated-20261021`。旧固定源与日常保留；共享根目录的旧版本号不能替代本包来源。最新 MFA 补修按用户指示由另一任务处理。本机同包验证不代替其他机器或安装器验证。[使用与证据](../../releases/diagnostics-081-integrated-20261021/README.zh-TW.md)。

## 2026-10-20：旧交付文件实际清理后的边界

保留当前 `dist/2ByteASR` 与 `releases/local-daily-20261020-stall/previous-daily` 这一个最近完整回退。更早 22 套回退目录已删除，各自说明已标注不能再恢复。旧固定源码与证据保留；中间 payload/work、重复安装包及确认放弃的隔离验收环境按清单删除。Docker 保留已校验分卷，旧诊断保留可恢复 ZIP，最新独立诊断交付目录不变。当前与回退逐文件哈希、1475 项固定源码输入及原入口验收通过。[范围及证据](../../archive/disk-reclaim-20261020/README.zh-CN.md)。

## 2026-10-20：統一回報的獨立 Windows 測試包

`support-diagnostics-20261020` 使用新建 build-r3 固定快照與現有 PyInstaller 流程，版本沿用工作區0.7.1，來源57edaf92…，不以共享HEAD代替實際來源。從交付目錄執行20項診斷鏈，同一建置執行101項編輯鏈；17770個複製檔逐一SHA-256相符，38個相關凍結模組按spec的optimize=1與固定原始碼相符。首輪檢查錯用optimize=0產生的兩個assert差異另存，未改包掩蓋。

啟動器僅在自己的子程序設置旁邊profile資料根，不替換日常、不搬使用者資料。示例ZIP來自實際打包程式，版本／build與manifest均在包內；普通診斷不含字幕全文或dump。具體檔案、來源指紋和驗收見[交付說明](../../releases/support-diagnostics-20261020/README.zh-TW.md)。

## 2026-10-20：卡顿修正版已换入日常

当前日常是 `0.8.1 / daily-20261020-stall`。从上轮日常固定源码整合卡顿专项修正后重新构建，保留原有反馈修正和完整运行库；未直接使用正在变化的共享源码。换入前后分别检查候选和原启动入口，新旧文件清单完整核对。

旧日常完整保存在 `releases/local-daily-20261020-stall/previous-daily/2ByteASR`；带版本及完整性检查的恢复入口随包保留。固定源码与证据在同一交付目录，下一轮构建应以这个最新日常为比较基线。[使用、回退与详细范围](../../releases/local-daily-20261020-stall/README.zh-CN.md)。

## 2026-10-20 晚：开工程与双语修订的独立候选

本轮以实际 daily-20261020-integrated-feedback 的固定源为基础，三方合入共享目录较新的独立桌面验收脚本，在独立 Git 仓库分段提交。共享工作区及日常 dist 不被覆盖。候选版本和 Windows 资源版本都为 0.8.2，渠道 candidate-open-followup-20261021。最终来源另已三方合入随后交付的 daily-stall 改动和 daily-20261021-mfa-root 单模块补丁；保留新的日常程序。

首个冻结包的直接工程路径发现 AI 设置延迟初始化遗漏，已修订；构建隔离账户无法初始化 Tcl，正常账户可以，最终构建沿用完整打包流程并收录 Tcl/Tk。跨账户 Git 的 safe.directory 只在该构建进程对本轮来源目录生效，不改全局配置。每轮使用新暂存目录，最终只对固定成品执行完整进程退出后的开启矩阵，并比对来源摘要与编译内容。中间失败包不计入最终通过次数，也不换入日常。

## 2026-10-20：已完成反馈合入日常

最终日常从 C 的固定 1474 项输入构建，只有应用版号与 Windows 版本资源两项变动，渠道 daily-20261020-integrated-feedback、版本 0.8.1。全部编译模块与基础库代码仍和合流候选一致；不读取正在变动的共享源码。构建沙箱漏收 Tcl/Tk 的中间包未换入，正常构建账户下的 build-r3 已恢复依赖并完成冻结窗口／实际成片检查。

保留原根启动器，候选核对后整体换入 dist/2ByteASR，旧日常整体移动到独立备份；新旧文件清单、运行身份与恢复脚本随交付保存。恢复先查当前 EXE、完整备份与进程状态，再保留新版目录并恢复旧目录，不修改配置或工程。生成缓存不作为产品输入，source-manifest 与 source-delta 指明两个版本文件及对应固定源码。[本轮交付](../../releases/local-daily-20261020-integrated-feedback/README.zh-CN.md)。

## 2026-10-20：反馈候选的最终下载与构建证据

最终 EXE source SHA `164c8ffb9569389edbcd1a715e2a5d3dee3f5a4ab2b9d117e68bf82fd99c86c2`；1465 个原始文件、794 个编译模块匹配。完整下载 12.21 GiB 五个必要模型集合，所有 SHA、独立 main／MOSS 环境、候选载荷 worker 推理通过；冻结 CLI 49 个前缀探测通过。bootstrap 使用固定源码生产脚本，推理使用交付载荷，GUI 下载按钮从零链路与大陆直连仍未宣称通过。ZIP 18804 文件解压 SHA 与 46 项实际窗口复跑通过。产品二进制冻结后只修外部 B 验收器隔离路径，补丁随来源索引交付；日常不变。见[交付](../../releases/feedback-candidate-20261020/README.zh-CN.md)。

## 2026-10-20：字幕编辑诊断候选独立交付

诊断候选沿用 scripts/build_release.py：先固定源码和构建元数据，再PyInstaller冻结，最后用固定快照逐模块检查编译内容和资源。当前源码版本字段是0.7.1，而日常为0.8.1/daily-20261019-mfa；本轮不凭HEAD或版本号混称同一包，以diagnostic-editor-20261020渠道、完整source_sha256与EXE散列识别。日常载荷保持不变。

随包“启动诊断测试版.cmd”把LOCALAPPDATA/APPDATA及用户数据根设置到包旁profile，只作用于子进程。普通用户不使用验收环境变量；无播放器、暂停字幕预览、软件解码与gpu后端是单独诊断对照入口，可通过正常入口恢复。它们尚不是经证明的通用兼容模式。

ZIP不带测试工程、日志、草稿或dump；清单与构建材料分别保留。真实窗口验收在私有桌面串行执行，最终还需中文/空格解压目录的散列核对与运行。交付及剩余性能问题见[测试包说明](../../releases/editor-diagnostics-20261020/README.zh-CN.md)。

## 2026-10-20：独立字幕救援测试包

`scripts/build_subtitle_rescue.py --output tmp/<新目录>` 先复制固定 Python 源码、入口、spec 与默认字体，再由这个快照构建 `2ByteASR-Subtitle-Rescue.exe`。源码指纹在 `rescue-build.json`，不是用共享工作区 HEAD 冒充构建身份。工具使用最小 Qt 窗口，不带识别模型／播放器，不修改日常安装；字体与许可随包保留，避免源码有字体而冻结程序启动失败。

EXE 自带 `--self-test <新目录>` 和 `--ui-audit <新目录>`，在进程内生成合成四轨工程，验证全部文件、尾换行、空行数字、空字幕、空轨、隐藏轨、剪辑映射、旧输出保护与共用契约。验收守卫禁止子进程与网络请求，并记录实际 EXE 路径和散列。33 项冻结窗口检查及交付清单以[随包说明](../../releases/subtitle-rescue-20261020/README.zh-CN.md)的最终结果为准。

完整应用候选另用 `subtitle-export-rescue` 场景验证正常导出窗口，独立救援通过不能替代全应用集成验收。与编辑／AI 任务 A 的同一 EXE 测试身份单独记录，不覆盖正式安装。

## 2026-10-19：0.8.1 Docker 浏览器桌面版已交付并公开发布

Docker 分支固定在公开 v0.8.1 的平铺代码上，使用 Selkies 承载原 Qt / mpv 桌面；Python 3.10 遵守主环境预检，CPU PyTorch 与依赖已固定。仅容器启用 Linux 下载 QProcess、X11 mpv 嵌入、配置卷内的密钥加密和默认云端组合；不混入共享工作区的后续日常功能。

程序与依赖进入镜像，/config 保存设置、工程和缓存，/models 保存锁定版本并校验过的权重，/media 显式挂载素材与导出。新配置和首次引导均推荐 MOSS Pro 云端 + Qwen3 本地字级对齐；已有配置逐字保留。默认只绑定 127.0.0.1:3000。密文与 container-secrets.key 必须一起备份，不能用 Windows DPAPI 文件覆盖。

最终镜像从正常入口完成真实识别、字级对齐、音画、编辑、保存重开和导出检查，重建后设置与工程恢复；首次引导和工坊另有实际窗口证据。CPU 包不含 FireRed / NVIDIA / MLX / MFA。详细边界见 [ADR 0136](../adr/0136-docker-browser-desktop-and-container-data.md)，启动见 [随包说明](../../releases/0.8.1-docker/README.md)。源码与 Dockerfile / Compose 已合入 main，固定标签 [v0.8.1-docker.1](https://github.com/NOTBAD314/2ByteASR/releases/tag/v0.8.1-docker.1) 提供两个镜像分片、启动包、对应源码和 SHA-256；导入器验证分片和完整归档后再导入，原桌面版 Latest 保持。

## 2026-10-18 晚：识别与双语导出修正进日常

日常 `daily-20261018-language-bilingual-export` 基于已交付的 `daily-20261018-preview-clock` 固定源码，只移植七个产品文件；共享工作区的其他未交付代码不进入包。模块移植沿用当前日常平铺布局，源提交 `f070c1fa`；既有运行库和 updater 保留，版本为 0.8.0。候选经离线归档/源指纹及完整文件哈希比较后，旧目录整体保留，新目录换入 `dist/2ByteASR`，根启动器不改。

用户明确要求打包后不实测，本轮没有启动候选或换入后的程序。该例外只适用于本次交付，静态文件核对不等于运行验收。[交付与回退](../../releases/local-daily-20261018-language-bilingual-export/README.zh-CN.md)。


## 2026-10-18：预览持续倍速修正进入本机日常

日常 `daily-20261018-preview-clock` 从重新发布的 0.8.0 固定快照构建，保留旧平铺模块布局。基底 1370 个源输入与旧日常一致，加入修正和验收后 1372 项；编译模块只改 studio_mpv、验收路由并新增验收模块。保留旧 OpenSSL，不带额外 CRT 和运行后生成的 Python 缓存。18520 个新载荷文件在换入前后逐一核对，旧目录完整移动到回退位置。

源码指纹、Build Truth、载荷扫描和正常入口复验都有证据。冻结运行中的持续倍速修正通过；首次播放约 0.18 秒字幕峰值未通过严格瞬时门槛，单独保留失败，不能把速度通过写成所有时刻严格同步通过。[交付计划](../exec-plans/completed/2026-10-18-preview-clock-daily-delivery.md)。

## 2026-10-17：MOSS 修订已进入本机日常

2026-10-17 20:10 已换入 `daily-20261017-moss-long-audio`（0.7.5，未公开发布）。长录播先计算输入容量再自动分段，避免在分段前触发 131072 上限；失败时优先显示原始原因和处理建议，不再只看到一段状态 JSON。保留此前连续字效、动效页、翻译日志、模型/CTC等功能。 候选和日常的外部 worker、完成页与启动已验证；构建保持旧平铺布局和已验运行库。[检查与恢复](../exec-plans/completed/2026-10-17-moss-long-audio-daily.md)。

## 2026-10-17：0.7.5 MOSS 长录播单文件修订

打包版从 `workers/moss_worker.py` 启动独立 `-I` Python，所以这次输入超限修订可只替换该文件。`build_moss_long_audio_hotfix.py` 必须输入原始发布 worker 和本轮隔离修订，反向比对拒绝其他改动；不使用通用旧 hotfix 全量清单。生成约 23 KB ZIP，含 install/restore CMD、PowerShell、worker 与 SHA256 清单。

安装器只接受 0.7.5 与原 worker 哈希，要求退出程序；先备份、校验临时副本，再原子替换。默认定位用户安装目录，自定义位置拖入真实 EXE；恢复同样校验当前文件和备份。最终 ZIP 已在 tmp 中基于真实发布文件的最小副本验证安装/重复/恢复，并用隔离 worker 实际识别短语音。没有重建 GUI EXE、没有修改日常程序，也未公开发布新版。[证据与交付](../exec-plans/completed/2026-10-17-moss-context-overflow-before-windowing.md)。

## 2026-10-17：翻译修复进入日常

2026-10-17 19:22 换入 `daily-20261017-translation-logs`（0.7.5）。以已验 timeline-ctc 固定快照定向移植翻译分支，保留原功能和运行库；固定源码 1329 项、模块 3226→3230，仅本轮 6 个模块变化与 4 个新增。候选翻译/空白工程/模型 CTC、日常路径翻译/空白工程及源码一致性检查通过。旧日常完整保留；[证据与回退](../../releases/local-daily-20261017-translation-logs/README.zh-CN.md)。

## 先读这段

这篇解释“怎样把开发中的程序交给另一台电脑使用”。程序、配套工具和识别模型不是同一件东西：安装包带什么、模型是否需要另下、更新是否保留设置，都要按具体版本说明。

本机更新成功，只证明这台电脑的日常入口接入了那次交付。公开安装包还要核对第三方使用条件与分发资料。新安装的模型和运行环境都放在程序文件夹旁；已有的原地继续用，「应用设置 → 存储与缓存 → 移到其他位置…」可以把两者一起搬到别的磁盘（2026-10-17，源码）。

下方是构建与环境的精确记录；其中较早构建指纹只代表当时版本，最新日常程序看[当前状态](../PROJECT_STATE.md)，操作方法从[文档首页](../README.md)找。

## 实现与历次调整

## 2026-10-17 随附 mpv 改从本项目 v0.6.5 发布下载（构建脚本，未打包）

白话：`scripts/collect_tools.ps1` 以前从 shinchiro/mpv-winbuild-cmake 的 GitHub 发布下载 mpv 原包。上游只保留最近 30 个发布，`20260814` 已被删掉，新构建机会在这一步失败。现在同一个原包（未改动，SHA-256 `1bf3b029…` 不变）存在本项目 v0.6.5 发布和 GitCode 同名发布。脚本依次试 GitHub、GitCode、gh-proxy.com，每个地址下载后都校验哈希，不对就换下一个。随包文件不变，「tools」元件也不变，下一次更新不会因此重下媒体工具。

- 原包来源与核对：`licenses/source-materials/build-records/mpv-upstream-run.txt`（上游运行 31755832255，构建配方提交 `cd1edc11`，13 个文件与随包逐字节相同）。
- 以后换 mpv 构建：定下版本的当天，把上游原包原样传到本项目发布（GitHub + GitCode），再改脚本地址和 `dependencies.lock.json`。能选 SourceForge 每周版时优先选它，因为 SourceForge 长期保留。
- 往旧发布追加附件或改说明后，GitCode 会把那个旧发布变成“最新”。要立刻用 `scripts/gitcode_release.py` 的 `mark_latest` 把最新版本标回来，并匿名检查 `releases/latest`。
- 构建机仍需 7-Zip（原包是 7z）。

## 2026-10-17 连续字幕动效日常交付

19:38 换入 `daily-20261017-continuous-motion`，以此前翻译日志日常为基底，保留翻译修复，再定向移植五轮字幕动效提交，保持日常平铺布局和 0.7.5 版本。源码指纹 `c3fa0363b6863c8c3261e2c55465ae1f416d9990b8c63682e5702e0e7b7b589a`，1344 个源码文件。打包模块 3230→3238：新增 9 个、修改 13 个；旧 Web 主题对话框因错误的 Motion Library 入口被替换而失去唯一静态导入，其松散源码仍完整保留。18450→18466 个载荷文件，无删除，差异均在本轮范围。

构建时限定信任自有临时源码以避免跨账户 Git 返回空清单；首轮空指纹构建未交付。沿用上一日常两份 OpenSSL 文件，额外收集的 45 个 CRT DLL 移到任务备份后，重建组件清单、扫描和源码一致性检查；最终本机交付不生成 Setup。最终候选与日常实际路径各完成动效 47、空白工程 36、模型/CTC 26 项、翻译 24 项。换入前核对旧 EXE 哈希与进程退出状态，暂存和最终目录逐文件一致；旧目录保留，未结束用户进程。详见[交付说明](../../releases/local-daily-20261017-continuous-motion/README.zh-CN.md)与[计划](../exec-plans/completed/2026-10-17-continuous-caption-motion-daily.md)。


## 2026-10-17 模型平台与日语 CTC 日常交付

2026-10-17 18:43 已换入日常 `daily-20261017-timeline-ctc`（版本仍为 0.7.5，未公开发布）。从上一版固定源码定向移植 `f04a2a8f` 与 `fe508c6c`，保持日常平铺布局；新验收模块显式加入反向导入映射。源码指纹 `c690da41…`，只变更三个已有打包模块并增加一个验收模块。首轮受限环境漏收 Tcl/Tk，未交付；最终完整环境重建，保留旧日常的 OpenSSL、撤回多收的 45 个 CRT DLL，重新生成清单并通过依赖差异、源码一致性、真实窗口与日常路径复验。原库选择保存在 tmp，附哈希记录。换入前确认旧 EXE 哈希和进程退出状态，完整备份旧目录、逐文件校验。详见[打包计划](../exec-plans/completed/2026-10-17-daily-timeline-models.md)。

## 2026-10-17 运行环境跟随程序文件夹；模型和运行环境可在应用里移到其他磁盘（源码，未打包；决定 0129）

白话：用户反馈 C 盘被占满。以前运行环境（每个约 5 GB）固定在 `%LOCALAPPDATA%\2ByteASR\runtimes`，没法改；Setup 默认装在 C 盘，模型也跟着在 C 盘。现在新安装把运行环境和模型都放在程序文件夹旁；老用户的运行环境原地继续用；「应用设置 → 存储与缓存 → 移到其他位置…」可以把两者一起搬到别的磁盘。

- **运行环境根只有一个来源** `runtime_paths.managed_runtime_root(data_root=None)`（`RuntimePaths.runtime_root`／`managed_runtime_root` 属性）。顺序：环境变量 `2BYTEASR_RUNTIME_ROOT` → `runtime_paths.json` 的 `runtime_root`（来源 `runtime_root_source`；用户移过去的位置即使磁盘暂时不在也保留，自动选的位置不存在时重选）→ `%LOCALAPPDATA%\2ByteASR\runtimes` 已有 `registry.json`／`tools`／`python`／角色目录 → `<程序文件夹>\runtimes`（仅 Windows 打包版、非 `TWOBYTEASR_TEST_ROOT`、不在源码检出的 `dist` 里、实际可写）→ `%LOCALAPPDATA%\2ByteASR\runtimes`。隔离测试根里，指到根外的环境变量或登记值一律不用。
- 用到它的地方：`system/runtime_registry.runtimes_root()`（因此 `registry.json`、`stable_runtime_root` 都在新根下）、`system/runtime_download_cache.runtime_cache_path`、`local_models/model_runtime_cleanup`、`storage/storage_service`（下载缓存根、实际占用统计）、`storage/storage_ui`（维护标记）、`scripts/install_managed_backend.py`。`setup_managed_backend.ps1` 用 `$env:2BYTEASR_RUNTIME_ROOT`，没有时读 `runtime_paths.json` 的 `runtime_root`，再没有用旧位置，并把结果传给子进程；模型工坊启动下载时把它放进环境变量。macOS 不变（`macos_model_prepare` 仍用用户数据目录，两者在 Mac 上相同）。
- **移动**（`storage/storage_relocation.py` + `storage_relocation_ui.py`，按钮在 `StoragePanel` 顶部，只在 Windows 显示）：目标文件夹下 `runtimes`、`models`。模型只搬依赖清单里的模型文件夹、`.twobyteasr-models.json`、`.downloads`，其余留在原处并列出。同一磁盘逐项改名；不同磁盘逐文件复制（8 MB 分块可取消，保留硬链接——运行环境与 uv 缓存共用的文件只占一次空间——与内部目录连接点，连接点在文件都复制完后再建，因为 Windows 要求目标已存在）。之后只改新位置里的 `pyvenv.cfg`、各 venv `Scripts` 里的文本脚本、uv 启动器资源（见下）与 `site-packages/*.pth`、`registry.json`；改名模式记下原内容以便写回。验证：每个登记在旧根里的解释器先在旧位置、再在新位置跑启动检查（`sys.prefix` 在新根；`sys.base_prefix`、实际程序文件、Python DLL 若原在旧根则必须在新根——旧副本还在时，没改好的路径也能启动，删旧副本后才坏）；有部署契约的角色再跑 `deep_preflight`，移动前通过的移动后也要通过。通过后 `set_runtime_root`／`set_model_root` 原子写 `runtime_paths.json`，再改 `model-readiness/*.json` 与 `model-associations.json` 里的路径，最后删旧副本（只在旧根内删，链接只删链接本身）；删不掉的列在结果里。失败或取消：删掉新位置创建的东西、配置不动、旧副本原样。运行环境与模型分别提交。
- 开始前拒绝：识别／下载／安装／导出进行中（`app_busy`）、有进程从旧运行环境运行（psutil）、模型准备锁被占、目标或旧位置路径经过链接、目标不是本机 NTFS、目标子文件夹已有内容、新旧位置互相包含、未开长路径时新路径加最深文件超过 259 字符、空间不足（不同磁盘时按去重后的实际占用加 1 GiB）。移动期间 `relocation_running()` 让空闲维护等待，并持有旧根的 `bootstrap.lock`（复制时跳过这个文件，在新根建空文件）。
- Setup 目录页（`installer/2ByteASR-frozen.iss` 的 `InitializeWizard`／`UpdateStorageHint`）：说明模型和运行环境放在所选文件夹、几 GB 到几十 GB、装好后可移动；所选磁盘是系统盘且剩余少于 40 GB，或任何磁盘少于 20 GB 时在前面加一行提醒。改文件夹时即时更新。`PrivilegesRequired=lowest` 不变。
- **uv 启动器**（2026-10-17 晚更正）：uv 0.11 建的 venv 里 `Scripts\python.exe`／`pythonw.exe` 和控制台脚本都是 uv 启动器，要启动的解释器写在 PE 资源 `RT_RCDATA`／`UV_PYTHON_PATH`（UTF-8，语言 0；`python.exe` 指基础 Python，控制台脚本指本 venv 的 `python.exe`），不看 `pyvenv.cfg`。移动用 `BeginUpdateResourceW`／`UpdateResourceW`／`EndUpdateResourceW` 在副本上改写指向旧根的值，再整体替换（`storage_relocation._relinked_launcher`）。移动后的启动检查让子进程报告 `GetModuleFileNameW` 得到的程序文件与 `python3xx.dll`，原来在旧根的必须到了新根——只看 `sys.prefix`／`base_prefix` 不够，它们按 `pyvenv.cfg` 算，旧副本还在时没改好的启动器会悄悄启动旧的 python.exe（最初版本就是这样在打包检查里移动后坏掉的）。`.pyc` 里的源路径由 Python 导入时按实际位置修正，不用改。
- **MFA 的 conda 环境**（2026-10-19，[ADR 0133 补充](../adr/0133-mfa-experimental-timeline-conda-runtime.md)）：`mfa` 与 `mfa-install` 是运行库目录里的普通条目，跟着移动；里面记着旧路径的文件（`conda-meta/*.json`、激活脚本、pip 控制台启动器）不改，应用只直接启动 `python.exe`、PATH 由 worker 自己给。环境完整时 `_registered_runtimes` 加一项 `mfa`：`_probe_interpreter` 用 `mfa_aligner.runtime_environment`（worker 的激活环境）跑启动检查，再导入 `mfa_aligner.CHECK_IMPORTS` 当作环境检查（约 3 秒；工作目录是环境文件夹，`MFA_ROOT_DIR` 指向用完即删的临时文件夹——不设时 MFA 一导入就在“文档”里建 `MFA`）；移动前通过、移动后不通过就还原。
- 测试：`tests/test_storage_relocation.py`、`tests/test_mfa_runtime_storage.py`；真实窗口与真实运行环境的检查见[计划](../exec-plans/active/2026-10-17-runtime-and-model-location.md)，MFA 环境的真实移动见[这份计划](../exec-plans/completed/2026-10-19-mfa-runtime-storage.md)。

## 2026-10-16 运行环境文件夹自动清理（源码，未打包；决定 0125）

白话：用户反馈 `runtimes` 占 17 GB。两套 CUDA 运行环境各约 5 GB 是必需的；多出来的是装完保留的 PyTorch 安装包（每个 Python 版本约 2.4–3 GB）、升级后留下的旧版本运行环境，以及资源管理器把硬链接重复相加的数字。现在旧版本与安装包都自动清，存储页显示实际占用。

- **空闲维护**（`storage_ui.maintain_registered_storage`，启动约 1 分钟后、之后最多 6 小时一次、应用空闲且“自动清理”开着时）：先 `run_runtime_maintenance` → `model_runtime_cleanup.remove_superseded_runtimes`（只删 `scan_unused_model_runtimes` 里没有保护原因的旧版本，每项经 `remove_unused_model_runtime` 在安装锁内重扫、离线 `uv pip check` 当前环境、按清单删除；记录 `storage/last-runtime-cleanup.json`），再维护下载缓存。顺序有意：旧版本删掉后，只有它链接的缓存文件才能被维护释放。
- **MFA 运行环境**（2026-10-19）：不在 `registry.json`，不进上面的旧版本扫描与空闲维护，只由用户删除。模型工坊 → 存储管理单列一行（`model_runtime_cleanup.plan_mfa_runtime_removal`：大小、文件数、`mfa-install` 大小、不能删的原因），「删除运行环境」确认后在后台跑 `remove_mfa_runtime`（重扫、查进程、先写 `mfa.install-pending.json`、`conda-meta` 最后删、空文件夹一起删、全删完才去掉标记）；卸载 MFA 卡时日语模型一起删，确认框勾选项决定是否同删运行环境。归属规则见 ADR 0133 补充。
- **下载缓存标记**：空闲维护对 `ready`、`installing`、`paused`、`failed` 都调用 `prune_runtime_download_cache`；后三种在续传保留天数内由它跳过。`prune` 在安装锁内看到 `installing` 时改记为 `paused`（保留原时间）：`setup_managed_backend.ps1` 整个安装期间持有 `bootstrap.lock`，拿得到锁就说明没有安装在跑，而暂停用 `taskkill /T /F` 结束进程树，安装脚本来不及自己改标记。
- **装完立刻维护**：`ModelWorkshopPage._download_completed` 成功时调用主窗口 `_storage_maintenance.request_soon()`（清掉 6 小时节流，5 秒后检查；应用忙时由 15 分钟计时器重试）。安装脚本自己不能维护，因为维护要拿它正持有的锁。
- **实际占用**：`storage/runtime_usage.runtime_disk_usage` 逐个 `lstat`（Windows 的目录项不带文件号），按 `(st_dev, st_ino)` 去重，跳过符号链接与目录连接点（`runtimes/python` 下有连接点）；`StorageService.scan(include_models=True)` 写入 `ScanResult.runtime_usage`，存储页摘要第二行显示。本机 59,803 个文件约 7 秒。
- 测试 `tests/test_runtime_storage_auto_cleanup.py`；真实窗口检查与数字见[计划](../exec-plans/completed/2026-10-16-runtime-storage-auto-cleanup.md)。

## 2026-10-14（深夜）程序内更新与发布脚本接上 GitCode（源码分支，未打包；决定 0120）

- `updater.py`：稳定通道 `_stable_manifest()` 用两个守护线程同时取 GitHub `releases/latest/download/2ByteASR-update.json` 与 GitCode（`api.gitcode.com/api/v5/repos/Notbad314/2ByteASR/releases/latest` 取标签后下载同名清单）；每个回答先过 Ed25519 签名，先到的有效回答保留，`SOURCE_GRACE_SECONDS`（3 秒）内另一边给出更新版本则改用它。`UpdateCheck.from_gitcode` 决定 `download_asset(prefer_gitcode=)` 的顺序（GitCode → GitHub → ghfast → ghproxy → gh-proxy.org，或 GitHub → GitCode → …），以及发布页/安装包链接。第三方代理按 `GITHUB_MIRRORS` 的顺序逐个试；gh-proxy.org 是 2026-10-17 加在最后的（源码分支 `claude/gh-proxy-mirror-20261017`，下一版生效），它有时不认 Range，`_download_once` 收到 200 会从头重下。GitCode 地址由 `gitcode_url()` 按 `releases/download/<标签>/<文件>` 换算，清单本身不变。
- `scripts/gitcode_release.py` + `release_pipeline.py gitcode --tag vX.Y.Z --assets releases/X.Y.Z`：只接受已 Publish 的 GitHub 发布；推送 `+origin/main:main` 与相关标签（令牌经 GIT_ASKPASS）；建发布、上传缺少的附件（取上传地址 → PUT 到华为云 OBS）；按清单补齐旧标签的组件包（从 GitHub 下载并按清单 SHA-256 核对，缓存在 `tmp/gitcode-referenced/`）；`PATCH release_status=latest`；匿名核对写 `gitcode-verification-*.json`（小文件全量哈希，大文件用 1 字节范围请求读总大小，`--full` 全部哈希，`--verify-proxy` 走大陆线路）。
- 下载窗口日志（`ModelDownloadDialog._read_output`）：读滚动条后再处理新行，只有原本在底部才跟随并钉左；用独立 `QTextCursor` 追加，读者选区不变。

## 2026-10-14（晚）CUDA 版 PyTorch 由应用下载：进度、续传、中途换源；下载源也管运行环境（源码，未打包；决定 0118）

白话：0.7.1 用户在 `Downloading torch (2.4GiB)` 停了几分钟没有任何输出，暂停重试又从头下。现在 PyTorch 安装包由安装脚本自己下载，看得到进度、能续传、官方慢了会中途换镜像；uv 只从本地文件安装。

- **`install_managed_backend.WheelDownload`**（只用标准库，因为它跑在还没有任何包的私有 Python 里）：对锁表 `runtime_package_hashes.json` 里有 SHA-256 的 CUDA 版 torch/torchaudio，写 `runtimes/download-cache/2byteasr-pytorch-wheels/<文件名>.partial`（旁边 `.partial.json` 记总大小），按 HTTP Range 续传；所有来源是同一个文件，换源时在同一位置接着下；完成后按锁定 SHA-256 核对，不符丢弃重下一次，再不符报错。来源顺序 `pytorch_sources()`：官方 `download.pytorch.org/whl/<tag>` 在前，`runtime_sources.json` 的上交、南大在后；`2BYTEASR_RUNTIME_SOURCE=mirror` 时官方放最后。
- **换源规则**：开始 20 秒后，每 30 秒看最近 30 秒速度；低于 8 MB/s 且剩余时间超过 2 分钟时，从当前位置向另一个来源试下 8 秒（数据保留；多次试用按顺序轮换来源，`_trial_candidate()`），试下速度至少是当前 2 倍才换，否则回到原来源、检查间隔加倍。HTTP 401/403/404/410/416、不支持 Range、返回网页、大小与其他来源不一致时直接换下一个来源；没有进展的失败同一来源重试 3 次，有进展的中断从断点继续（最多 20 次）。全部失败抛 `SourcesExhausted`（退出码 75）。
- **安装**：官方路径命令与 0.7.1 相同，只多 `--find-links <wheelhouse>`（uv 0.11.7 实测在官方索引与本地目录都有同名文件时用本地文件，`pip freeze` 仍是 `torch==…`）。PyTorch 因官方慢或失败用了镜像、或选了国内下载源时，整套环境走已有的带哈希镜像路径（PyTorch 已在本地，所以不再需要 PyTorch 镜像的 `--find-links`）；本次后面的环境（如 MOSS 的 Python 3.12 环境）也先用国内来源。取代 0.7.1 的开始前 8 MB 测速（`slow_official_pytorch` 已删除）。
- **进度协议**：约每秒一行 `[2BYTEASR_RUNTIME_DOWNLOAD] {file, package, index, count, downloaded, total, speed, source, host, phase: download|verify|done, event?}`；`event` 为 `{kind: switched|failed, from, to, from_rate?, to_rate?, offset}`，由界面按当前语言组句。另有每 10% 一行 `[PyTorch] …` 文字。模型工坊 `ModelDownloadDialog._show_runtime_download()` 据此显示进度条、剩余时间、来源和换源原因，这些行不写进原始日志（仍计入“最后日志”）；校验和下载完成后进度条转为忙碌（uv 还在安装）。
- **心跳**：`install_managed_backend.run()` 读取 uv 输出的同时，30 秒没有新行就打印 `[运行库] 仍在<步骤>（已 X 分 Y 秒；uv 在这一步不逐行报告进度）`。PowerShell 里的 uv（下载 uv 本身之后的私有 Python 安装）没有心跳，由窗口活动行补充说明：运行环境阶段 20 秒没有新日志时显示“下载运行环境时这一步不逐行报告进度，进程仍在工作”。
- **下载源与运行环境**：`download_models.ps1` 在下载源为 MODELSCOPE / HF_MIRROR 时设 `2BYTEASR_RUNTIME_SOURCE=mirror`，否则 `auto`。`setup_managed_backend.ps1` 的 `Get-PreferredOrder` 让 uv 与私有 Python 的来源在 `mirror` 时把官方放最后；`install_managed_backend.py` 对 Python、PyTorch、PyPI 同样处理。
- **磁盘**：安装包装完不删，新建运行环境（再装一个模型）时直接复用；每个 Python 版本多占一份安装包大小（约 2.4–3 GB）。`uv cache prune` 会删除它不认识的顶层文件夹（实测），所以存储页的运行库下载缓存维护与清理对它和 uv 自己的下载一视同仁；安装未完成时维护保留 14 天。
- **验收工具**：`workshop_download_audit.py` 可选 `source`（下载前选来源）与 `pause_on_runtime_percent`（PyTorch 下载到该百分比时点暂停）。

## 2026-10-14（晚上）随附 FFmpeg 换为 BtbN 固定构建（开发树；决定 0117）

白话：Windows 包里的 `tools/ffmpeg/bin/ffmpeg.exe`、`ffprobe.exe` 以前来自 gyan.dev，构建脚本不公开；现在来自 BtbN/FFmpeg-Builds 的月末 autobuild，脚本与依赖提交全公开。只换这两个文件，路径、调用方式不变；日常 `dist/2ByteASR` 与已发布版本未换。

- 固定：Release `autobuild-2026-09-30-13-08`，`ffmpeg-n9.0.2-17-g2a571b6068-win64-gpl-9.0.zip`（SHA-256 `a0e45723…a58d278`），构建仓库 `6c9aec5f…`，FFmpeg `release/9.0` `2a571b60…`。`ffplay.exe`、文档、预设不放进 `tools/`。下载件与证据在 `tmp/ffmpeg-btbn-20261014/`。
- 对应源码材料：`licenses/source-materials/btbn-ffmpeg-builds-6c9aec5f/`（构建仓库源码包、`dependencies.json`、说明）。
- 体积：两个 exe 共 330 MB（原 205 MB）。程序内更新的「tools」元件（ffmpeg + mpv + node）内容哈希会变，下一版须重新打包上传，按 `release_pipeline._zip_component` 的 deflate 估算约 211 MB（原 0.6.5 起沿用的 158 MB 附件不再适用）。
- 编码器能力缓存按 ffmpeg.exe 路径+大小+修改时间失效，换文件后首次导出会后台重扫。
- 新构建多出 libsvtav1，它只接受数字预设：导出窗口把速度档直接映射为数字，其他来源的名称由 `studio_render.encoder_preset()` 在生成导出命令时换算（2026-10-14 晚修，计划 Findings 9）。
- 以后升级 FFmpeg：按决定 0117 第 5 条做全量能力对比、同命令输出对比、相关测试新旧对照与有界面导出审计，再征得同意替换。

## 2026-10-14（下午）新安装的模型默认放在程序文件夹（日常 r10；决定 0115）

`runtime_paths._program_model_root`：Windows、非隔离测试根、不在源码检出的 `dist` 里、程序文件夹可写时，新安装的默认模型目录为 `<程序文件夹>\models`；否则仍是 `%LOCALAPPDATA%\2ByteASR\Models`。登记为旧默认且完全为空的目录会被重新选择；有任何文件就保持。安装器与程序内更新都保留程序文件夹里后来生成的文件。运行环境目录不变。


## 2026-10-14 大陆无代理下载：模型来源清单、AUTO 第三备用、换源与续传（源码，未打包）

白话：大陆用户不开代理时，`huggingface.co` 连不上（DNS 污染）。以前 Canary-Qwen 的 tokenizer 与 Fun-ASR Nano 只有 Hugging Face 来源，必然失败；其余模型的 ModelScope 来源跟随可变的 `master`。现在：

- **来源清单** `scripts/model_download_sources.json`：每个模型可补一条“ModelScope 仓库 + 固定提交”，只说“哪里也能下载到同样的文件”，不能增删文件或改哈希。`repository_download.effective_spec()` 在 `download_model()` 入口合并它；锁里已固定的提交、已声明不兼容的来源优先，仓库不同的条目被忽略。不进 `dependencies.lock.json`，因为 `update_manifest.model_contracts` 对整段 `models.<key>` 求摘要，改锁会让更新对话框误报“模型有新版本”。复核：`python scripts/verify_model_download_sources.py --allow-network`（读 ModelScope 公开元数据，逐文件比 SHA-256）。
- **AUTO 顺序** `SOURCE_ORDER = (MODELSCOPE, HF_OFFICIAL, HF_MIRROR)`：hf-mirror.com 是第三方镜像，最后才用；文件仍须等于锁定 SHA-256（[决定 0113](../adr/0113-mainland-auto-sources-and-third-party-mirror-fallback.md)，修订 0107 的“镜像只能手动选”）。显式来源仍只用该来源。
- **换源不重下**：`reuse_verified_from_other_sources()` 在换到下一来源前，把其他来源暂存里哈希等于锁定值的完整文件硬链接（失败则复制）过来；半截文件不跨来源拼接。
- **被挡 vs 不稳**：`download_file_fast` 没有进展的失败仍只重试一次；已写入数据后中断则从断点续传最多 8 次（指数退避，429/503 按 `Retry-After` ≤30 秒）。`download_source()` 中，同一来源已成功给过文件后，后续文件的超时/断线/限流在源内退避重试 3 次；AUTO 全部来源失败后，网络类失败的来源再试一轮（`[自动]` 行）。
- **HF 小文件**：Hugging Face / hf-mirror 对 git 存储的小文件先 307（带 `Content-Range: bytes 0-0/N`），再给没有长度、不支持范围的正文；探测大小时采用转址链给出的大小并改单流下载。
- **大文件分片**：分片数为连接数的 8 倍（每片 ≥64 MiB），连接领完一片再领下一片；`PIECE_LAYOUT=2` 进入续传身份，旧布局的分片不会被套用。
- **转址沿用**：探测大小时记下转址后的签名 CDN 地址（`_resolved_urls`），分片与续传直接请求它；对方回 401/403/404/410 时回到原地址重新转址一次。同一文件已有分片收到数据后，单片“没有进展”的重试上限 2 → 5。
- **部分来源** `modelscope_partial`：某模型在 ModelScope 上只有部分文件与锁定相同时（Fun-ASR Nano：除 `model.pt` 外 9 个），AUTO 先从 ModelScope 取这些文件（`prefetch_partial_source()`），之后的完整来源靠“换源不重下”沿用它们。
- **运行环境测速选源**（2026-10-14 晚起被“边下边测、中途换源”取代，见上方同日“晚”一节；以下为 0.7.1 的做法）（`install_managed_backend.slow_official_pytorch()`）：CUDA 运行环境开始前从 `download.pytorch.org` 取 8 MiB；低于 2 MB/s 时再测第一个 PyTorch 镜像，镜像快 3 倍以上就整套环境直接走带哈希的镜像路径（与官方失败后的路径相同）。官方够快时不测镜像。`runtime_sources.json` 的镜像条目可带 `concurrent_downloads`（中科大为 4，默认并发会被回 429）。
- **锁表 extras**：`build_runtime_package_hashes.py` 的依赖保留 extras（`nemo_toolkit[asr]`），约束用无 extras 的 pins；`--roles` 只重算指定角色并沿用原表截止时间。2026-10-14 重算 canary：90 → 142 个包。
- **下载窗口**（`ModelDownloadDialog`）：进度条按整个模型（锁定 `download_bytes` 之和）计算并估剩余时间；常驻来源行（来源、第几个来源、换源原因、续传/重试次数、“全部文件已通过 SHA-256 校验”）；AUTO 全部来源因网络失败时给可操作的白话说明。
- **macOS**：`download_sources.bootstrap_urls()`（uv：GitHub → releases.astral.sh；python-build-standalone：GitHub → releases.astral.sh → npmmirror → 中科大；PyPI 文件：官方 → 阿里云/清华/腾讯/中科大）与 `pip_index_urls()`，由 `macos_model_prepare.py` 的启动文件下载与带 `--require-hashes` 的 pip 安装使用（“macOS 与无 CUDA”会话接入，未在 Mac 实机与大陆网络验证）。

实测（真实大陆宽带、无代理）与限制见[本轮计划](../exec-plans/active/2026-10-14-mainland-download-reliability.md)。

## 2026-10-13（夜）云端 worker 用程序自身；“申请与设置 API”教程随包；Mac 的 MLX 运行环境（源码，未打包）

**以前**：云端识别的子进程借用 main 运行环境的 Python；Mac 上只有 SenseVoice CPU 一种本地准备流程；密钥在 Mac 上只留本次会话。

**现在**：
- 冻结版的云端子进程是程序自己：Windows `2ByteASR.exe --asr-api-worker`（`quick_start.py` 最先分派，窗口版没有标准输入输出时由 `cloud_api_worker._ensure_stdio` 接回父进程给的管道），Mac `.app` 经 `scripts/macos_launch.py` 同样分派。
- `docs/api-setup/` 随 Windows 与 Mac 包带上（对话框读取）；`release_public_tree.py` 把它算进公开源码范围。
- Mac 新增 `--macos-prepare-mlx`（`macos_model_prepare.prepare_mlx`）：复用 SenseVoice 流程的 uv 与 CPython 3.10 arm64 引导，建 `runtimes/mlx/macos-mlx-<签名>`，`pip install --require-hashes --only-binary :all:` 装 `packaging/macos/requirements-mlx.txt`（39 个 wheel，macOS 14 以上 arm64），用 `mlx_worker.py --mode probe` 核对，再按锁定哈希下载 MLX 模型（Hugging Face 与 ModelScope 同哈希），用自带样本实际推理成功后才登记运行环境。模型工坊三张 MLX 卡只在 Apple Silicon 可下载，其他平台显示“仅限 Apple Silicon Mac”。
- macOS 钥匙串：`twobyteasr/providers/macos_keychain.py`，项目名按数据目录区分。
- Mac CI（`.github/workflows/macos-experimental.yml`）新增可选输入 `run_cloud_mlx_smoke`：安装版云端 worker、真钥匙串、MLX 准备与计时、云端 + MLX 对齐；工作时限 24 → 60 分钟（只限挂住的运行）。

**检查**：Windows 冻结候选（只建在 `tmp/`，没有换入日常）上 `--asr-api-worker` 队列流程与真实窗口 32/32 通过；Mac 部分只有离线测试，CI 分支 `ci/macos-no-cuda-20261013` 已在本机建好、待你推送。

## 2026-10-13（晚）运行环境下载的国内备用来源（源码，未打包）

为什么：模型权重之前的运行环境四步原来只有海外来源——uv 从 github.com，私有 Python 由 uv 从 releases.astral.sh / github.com，CUDA 版 PyTorch 从 download.pytorch.org（CPU 版随包），其他包从 pypi.org。大陆无代理用户第一步就失败（0.7.0 用户日志）。

怎么做：官方来源始终先试；失败才换备用来源，备用来源从不降低校验。
- 来源清单在 `scripts/runtime_sources.json`（随包，可人工维护）：uv 的同版本备用下载（Astral 下载站 ZIP 与官方 ZIP 同一 SHA；四个国内 PyPI 镜像与 PyPI 官方的 `uv-0.11.7-py3-none-win_amd64.whl`，另一个 SHA）、uv.exe/uvw.exe 的 SHA（两种包里逐字节相同）、Python 镜像、PyPI 与 PyTorch 镜像。uv 版本与 `dependencies.lock.json` 不一致时只用官方来源。官方 URL/SHA 仍只在 `dependencies.lock.json` 的 `managed_bootstrap`；备用来源不写进那里，因为那一段计入更新清单的环境摘要，改动会让更新对话框误报“运行环境需求有变化”。
- `setup_managed_backend.ps1`：`Get-UvArchive` 逐个来源下载，SHA 不符即丢弃；解压兼容 ZIP 根目录与 wheel 的 `uv-<版本>.data/scripts/`；工具回执接受任一已列 SHA，旧回执继续有效。`Install-ManagedPython` 默认失败后用 `uv python install --mirror`，uv 按内置 SHA 拒绝错误文件。`Use-SystemProxy` 在用户没设任何 `*_PROXY` 时读取 Windows 代理（连不上则不用）交给 curl/uv。全部失败时 `[2BYTEASR_INSTALL_ERROR]` 带 `category: runtime_network`；`install_managed_backend.py` 的来源耗尽用退出码 75 传回。
- `install_managed_backend.py`：某一步官方失败后，整个环境（PyTorch + 包 + MOSS 依赖）改从镜像一次解析安装：`--constraint mirror-constraints.txt` 把该环境闭包里每个包钉到锁表版本并带官方 SHA（uv 默认校验约束里的哈希），PyTorch 只从镜像的 `torch/`、`torchaudio/` 页面作为 find-links 取（2026-10-14 晚起 CUDA 版 PyTorch 先由应用下载到本地，镜像路径不再需要这一项）；有 wheel 的包锁表只列 wheel 哈希，镜像换成源码包也过不了；只有源码包的 6 个（FunASR 依赖 jieba 等）用 `--build-constraint` 钉住带哈希的 setuptools 80.9.0 / wheel 0.45.1 构建。装完 `pip freeze` 必须全在锁表内，否则不登记环境。MOSS 源码在镜像路径上同样带两份约束构建。官方路径的命令与以前完全相同。
- 锁表 `scripts/runtime_package_hashes.json` 由 `scripts/build_runtime_package_hashes.py`（Python 3.11+、uv 0.11.7、能访问官方源）生成：每个“角色 × Python × cpu/cu126/cu128”取该角色所有模型的并集，用 `uv lock`（torch/torchaudio 指定 PyTorch 官方索引）解出单一版本闭包，只记录 Windows x86-64 可用文件的 SHA。没有固定版本的依赖只选发布满 7 天的版本（`--exclude-newer`），因为国内镜像同步有滞后：2026-10-13 生成时 starlette 1.8.0 当天发布，阿里云还没有，清华/腾讯/中科大已有。改了 `dependencies.lock.json` 的环境、`install_managed_backend.py` 的角色包规则或 MOSS 源码后要重跑；`tests/test_runtime_download_fallback.py` 会在锁表过期时失败。
- PyTorch 镜像：CPU 版随安装包附带（`wheels/`），镜像路径不再依赖 PyTorch 镜像；CUDA 版先试上交（下载重定向到 `s3.jcloud.sjtu.edu.cn`，本机实测约 47 MB/s），再试南大。南大对没缓存过的文件（CPU 版、cu126 的 torchaudio 元数据）多次超时，cu128 常用文件则很快。
- uv 0.11.7 下载私有 Python 时先试 releases.astral.sh、再试 github.com，两个都不通才轮到 `--mirror`。
- 为什么不用 `--require-hashes`：uv 在该模式下要求把整个闭包都列成需求，只装所选模型子集时做不到，且本地目录（MOSS 源码）不能进入该模式。
- uv 0.11.7 的实测细节：`uv pip` 遵守 `NO_PROXY`，`uv python install` 不遵守；约束文件里的 `--hash` 会被校验，普通约束不作用于构建依赖，`--build-constraint` 的哈希会被校验。

## 2026-10-13（中午）0.7.0 r2 换入日常；第三方声明；macOS 打包移植

- 第三方声明的增补方法：比较上一版发布主程序与新主程序的 PYZ 模块（`CArchiveReader`）和载荷文件，新增的第三方顶层包按发行包 RECORD 对回发行包名与版本，原许可文件取自构建载荷的 `licenses/python/<包>-<版本>/`（由 `build_release.py` 从构建环境元数据复制），放入 `licenses/materials/frozen/` 并在 `component-index.json` 写逐文件 SHA。只用于登记，不改变证据等级。
- 0.7.0 r2 只因声明重建：与 r1 逐模块零差异；`dist/2ByteASR` 换为 r2 载荷的副本，换下的日常在 `releases/0.7.0-local/previous-daily`。
- macOS：当前源码自 10 月 3 日 0.5.0 后没构建过。移植了 `10e26156` 的 Mac 专用部分（DMG 打包与安装回读、DMG 安装后新建空工程检查、工作流程步骤与收集/状态门），`macos_build.py`/`macos_package_dmg.py`/Mac spec 的版本改读 `2byteasr_version.json`，Mac GUI 依赖加 `mcp==2.3.0`、spec 补 MCP 模块。构建输入以 `release_public_tree.py` 在公开主线上做的构建分支提供（只放程序源码、扫描密钥与个人路径）；本轮推送被本机权限规则拦下，未在 macOS 实际构建。

## 2026-10-13（凌晨，后）CTC 模型的工坊下载入口；0.7.0 安装包

- 模型工坊“字幕时间轴”页新增 `ja_ctc_aligner` 卡（`WorkshopModel.auto_stage`：没有可选的后端角色，装好显示“已安装 · 日语识别时自动使用”，卡上按钮“自动使用”不可点；readiness 回执失败时显示加载未通过）。下载走与其他模型相同的 `download_models.ps1 -Only ja_ctc_aligner`（白名单与 `setup_model_backend.ps1` 的 `ValidateSet` 已加）：主运行库按锁定版本补齐（不需要新包，但运行库身份含模型清单，会新建一份），权重由 `repository_download` 下载并按锁定 SHA-256 校验，最后 `validate_prepared_model.py` 用内置样本实际跑一次 CTC worker。
- 来源：锁里加了 `modelscope_repository` 与固定提交 `modelscope_revision = 18a6b597…`（该提交 5 个文件与锁定 SHA-256 逐个相同）。AUTO = ModelScope → HF 官方；HF 镜像只能手动选（决定 0107）。本机实测 ModelScope 23 秒下载完并校验通过；三种来源 64 KiB 探测都通过（出口日本，不代表大陆直连）。
- `ctc_alignment.model_dir()` 跳过带 `.2byteasr-install-pending.json` 的目录（安装未完成）。
- 0.7.0 Setup 用 `release_pipeline.py freeze` 从当前工作区快照构建（不再用暂存根），版本资源、renderer/website 包版本同步为 0.7.0；没有生成更新清单与签名，也没有上传。

## 2026-10-13 CTC 对齐 worker 与模型；暂存构建的数据目录教训

- `ctc_aligner_worker.py` 与 Qwen 对齐 worker 一样放在包根目录与 `workers/`（spec 的 worker 列表）并计入源码指纹（`build_identity`）。模型锁 `models.ja_ctc_aligner`：仓库、版本、5 个文件的 SHA-256 与上游来源说明、许可 Apache-2.0、下载 1,271,563,035 字节；（当时）模型工坊还没有它的下载入口，同日稍后已加入（见上节）。
- 教训（10 月 12 日 r4）：暂存根里 `scripts`、`assets`、`third_party`、`renderer/src` 等若是指向共享工作区的 junction，打进去的是**当下**工作区的文件，可能与 `twobyteasr` 的日常副本不配套（r4 因此带了引用 `download_diagnostics` 的新下载脚本却缺模块）。PYZ 比对看不到这类数据文件；之后的候选对日常做逐文件（路径、大小、SHA-256）比对，差异必须都在预期清单内。

## 2026-10-15 模型位置与下载前的显卡检查（源码，未打包）

用户把模型位置选成整个磁盘（`E:\`）后下载失败；6 GB 显卡装本机模型前没有提醒。

- **模型位置怎么传**：工坊把 `get_runtime_paths().model_root` 放进环境变量 `2BYTEASR_MODEL_ROOT` 交给 `download_models.ps1`，不经命令行。脚本里所有建文件夹都走 `New-ModelDirectory`（`[IO.Directory]::CreateDirectory`）：`New-Item -Path` 不接受磁盘根目录，会报“路径的形式不合法”。清单 `.twobyteasr-models.json` 的读写用 `-LiteralPath`，文件夹名里的 `[ ]` 不当通配符。相对路径按程序文件夹补全。建不了时先输出一行 `[2BYTEASR_MODEL_ROOT_ERROR] {path, detail}`，下载窗口据此说“模型存储位置不可用”，不再归为运行环境失败。
- **保存位置**：“应用设置”和“存储管理 → 更改”都用 `local_models/model_root_settings.save_model_download_root`：绝对路径、当场建文件夹并写一个临时文件试写、识别或下载进行中不改。已存的位置（包括磁盘根）不迁移，旧位置仍按 `runtime_paths.json` 的已发现位置找模型。
- **显卡检查**：`system/vram_check.py`。`read_gpu_inventory()` 用 `nvidia-smi --query-gpu=name,memory.total`（多卡取显存最大的，成功结果本次运行内沿用）；首次设置直接用已在后台跑的 `detect_cuda_runtime()` 结果。`assess(下载键, 显卡)` 按各模型“最低 / 建议”总显存给出 `ok`、`tight`、`insufficient`、`no_nvidia`、`cpu_only`、`unknown`；组合按最大的模型算。工坊在点卡片下载（`_download` → `_confirm_vram`）时提醒，`download_combination` 本身不问（首次设置自己问过；“校验并修复”不问）。按钮“改用 MOSS Pro 云端”走 MOSS Pro 卡片同一个 `api_preset_requested('mosi_moss_pro')`。macOS 不做这项检查（Apple 芯片用共享内存，另有说明）。门槛与出处写在模块开头。

## 2026-10-12—13 全模型下载修订（日常已接入，大陆条件未验）

模型工坊仍经 `download_models.ps1` → `setup_model_backend.ps1` → `setup_managed_backend.ps1` 准备环境；uv、独立 Python、PyTorch 与 PyPI 包是模型权重之前的共用依赖。权重实际由 `repository_download.py` 调用 `download_file_fast.py` 的 requests 传输，不是 SDK 的隐式 snapshot 下载。

AUTO 顺序为兼容的 ModelScope → Hugging Face 官方；第三方镜像只供显式选择。MOSS 国内版本固定到与锁定文件相符的历史提交；Fun-ASR Nano 国内版本不兼容，继续跳过。来源清单不可弱化产品必需文件或 SHA；分片索引、路径、范围与续传身份均检查。每个模型持有进程锁，正式发布目录带待完成标记，写入逐文件来源回执并完成校验才移除；注册扫描不把待完成状态当已安装。完整可校验文件可用于恢复，不混拼不同来源半文件。下载事务约定见[决定 0107](../adr/0107-model-source-identity-and-install-transaction.md)。

现有下载对话框新增“检查模型下载”和“复制诊断”。检查配置与最多 64 KiB/请求的权重前缀、写入权限、空间以及共用环境来源，后台执行、不安装模型、不上传。失败提示区分模型、来源、阶段及下一步；详细回执存隔离/用户数据目录。诊断只检查 requests 路径，不能代替 curl/uv 的完整环境安装，也不能自行证明没有 TUN。`scripts/check_model_download.py --allow-network` 是命令入口；`scripts/verify_all_model_downloads.py --allow-full-download` 才触发完整下载，已有文件必须显式 `--resume`。

本轮同机隔离 profile 中完成 15 项权重和 13 项离线短音讯加载；最终候选沿用日语/双语日常源码。出口实际为 JP，普通用户 token、隔离 PATH 与空缓存不等于另一台干净 Windows 虚拟机。大陆直连仍未签收；10 月 13 日按追加授权停止 Setup，R3 `9e894d62…` / 1220 输入在主力 GUI/整包/原入口检查后已接日常，原 MCP 日常整包保留。逐版本与真实失败记录见[专项计划](../exec-plans/active/2026-10-12-all-model-download-audit.md)。

收尾并行新日常将新版外部下载脚本与缺少其辅助模块的旧 Python 模块组合打包，实际 `--help` 即报 ModuleNotFoundError。R3 因此重新基于最新角色/MCP 日常整合。`scripts/verify_model_download_bundle.py --bundle <payload>` 检查两个外部下载入口启动时的项目依赖及相对导入闭包；独立解释器不能借用 EXE 的 PYZ 模块，必需源码必须实际存在。该静态检查不代替运行库安装与 GUI 验收。候选脚本目录必须复制为快照，不能以工作区 junction 让后续修改改变已验包。

## 2026-10-12（深夜）本机 MCP 服务入口与新增依赖

- `2ByteASR.exe --mcp-stdio`（源码：`python -B quick_start.py --mcp-stdio`）在 `quick_start.main()` 最前面分支，只跑官方 MCP Python SDK（`mcp==2.3.0`，`mcp.server.mcpserver.MCPServer`）的 stdio 服务：不建窗口、不写日志与用户数据，stdout 只有协议消息（SDK 在服务期间把 fd 1 转到 stderr）。打包版是窗口程序，若客户端的管道没有挂到 `sys.stdout`，`mcp_stdio._ensure_stdio` 从继承的标准句柄重建。客户端配置由设置页“复制客户端配置”给出（打包版指向当前 EXE）。
- `packaging/2byteasr_main.spec` 把 `mcp`（不含 `mcp.cli`、已移除的 `mcp.server.fastmcp`）与 `mcp_types` 的子模块加入隐藏导入（协议版本模块按名载入）。主运行环境新增 `mcp 2.3.0`、`mcp-types`、`pywin32 312`、`sse-starlette`、`httpx2`/`httpcore2`、`PyJWT`、`truststore`、`opentelemetry-api`（只新增，没有升级已有包；安装前后 `pip freeze` 在本轮计划证据中）。打包版因此多带这些模块以及 `starlette`、`uvicorn`、`pydantic`、`cryptography`、`rich` 等；**正式发布前须补进第三方声明**。

## 2026-10-12 界面翻译目录与性能审计候选

- `packaging/2byteasr_main.spec` 把 `twobyteasr/locales/*.json`（英日界面翻译，原 7 个 `i18n_round_*`/`i18n_catalog` Python 模块合并而来）放到包内 `twobyteasr/locales/`，`twobyteasr.i18n` 在自己的模块目录旁读取；这些 JSON 也在源码指纹里（`build_identity` 的 `twobyteasr/` + `.json`）。
- 8 个不再被任何代码、脚本、测试、场景表或 spec 引用的旧阶段审计模块（`p8a/p8b/p8c_runtime_audit`、`p9a_r2/p9a_r6_packaged_audit`、`model_workshop_daily_audit`、`unified_workshop_audit`、`caption_art_guidance`，共约 3900 行）已删除；它们原本也只以散装源码随包。对应的旧 `scripts/verify_p8a*/p9a_r2*` 只设置早已无人读取的环境变量，保留未动。
- 性能审计候选沿用“暂存根目录”构建：工作区副本 + 日常包的 `updater.py`、版本文件与 `renderer/package*.json`（0.6.5 更新程序不进日常线），`ui.py` 取日常版再加本轮改动；候选与日常包按打包模块逐个比对，只差本轮模块。2026-10-12 换入日常的是 r3（`local-perf-audit-20261012`，源码指纹 `08f5fc0a…`/1187，EXE `803CACC2…`）。见[本轮计划](../exec-plans/active/2026-10-11-performance-audit.md)。
- `scripts/verify_studio_build_truth.py` 用脚本所在仓库的 `git ls-files` 列源码；暂存根目录不是 git 检出，本轮用 `tmp/perf-audit-claude-20261011/build_truth_stage.py` 把仓库清单映射进暂存根（与构建时 `stage_identity.py` 同规则）再核对：1187 输入、1170 原文件、612 编译模块零差异。
- 启动日志的 `PACKAGED_RUNTIME_FINGERPRINT` 段现在在窗口可操作约 2.5 秒后才写入（内容不变）；读启动日志排查“跑的是哪份代码”时往后找，启动后立刻退出的进程（`TWOBYTEASR_STARTUP_EXIT_AFTER_INTERACTIVE`）可能没有这一段。

## 2026-10-11 0.6.5：元件级程序内更新、签名更新清单与可重复发布流程

**安装与下载的分工**：Setup（Inno，约 962 MB）装入完整冷冻程序（约 1.9 GB、约 17,430 个文件）到 `%LOCALAPPDATA%\Programs\2ByteASR`；第一次使用时程序内的模型工坊按所选组合下载运行环境（`%LOCALAPPDATA%\2ByteASR\runtimes\<角色>\<按依赖内容算的签名>`，uv 缓存在 `runtimes\download-cache`）和模型（默认 `%LOCALAPPDATA%\2ByteASR\Models`，按锁文件 revision/SHA 校验）。两者都不在安装目录，应用版本变化不会让它们重下；环境目录名来自依赖集合的哈希，模型由锁文件契约决定。

**元件**：`twobyteasr/app/update_manifest.py` 把载荷分成 app / python-runtime / assets（字体）/ renderer（node_modules 与 public）/ tools / wheels / licenses；元件身份=规范化文件清单的 SHA-256，与版本号无关。连续三次发布构建只有 app 变化，其余六个元件的内容哈希和 zip 字节完全相同。载荷带 `2byteasr_components.json`（全部程序文件清单），三份出厂配置不属于任何元件。

**更新清单与签名**：每个 Release 附 `2ByteASR-update.json` 与 `.sig`（Ed25519，key id `21f1cb35659cfffd`，公钥内置；私钥 DPAPI 加密存于建置机 `%USERPROFILE%\.2byteasr-release`）。清单列 Setup、各元件内容哈希和元件包（内容不变时引用更早版本的固定附件 URL）、环境/模型契约摘要。stable 读 `releases/latest/download/`，prerelease 读 Releases API；地址全部带 tag，下载中途不再查 latest。

**客户端**（`twobyteasr/app/updater.py`、`ui.py`）：后台线程检查，自动检查在首页可交互 30 秒后、每天最多一次、失败指数退避，测试/验收环境默认不联网；对话框列出实际下载量与沿用部分；下载支持续传、服务器不支持 Range 时从头重下、每个文件 SHA-256 校验；暂存在 `%LOCALAPPDATA%\2ByteASR\updates\s\<清单哈希前 12 位>`（短路径避开 260 字符限制）。识别、导出、模型下载或其他后台任务进行中拒绝开始；未保存工程走原保存提示；用户取消退出则保留已下载的更新。

**替换**：`launcher/2ByteASRUpdater.cs`（.NET Framework 4，`scripts/build_updater.ps1` 编译进载荷）从安装目录外的副本运行，执行显式计划：等待退出→检查仍在运行的安装目录进程、文件占用、只读、写权限、空间→逐个把旧文件改名进 `.update-backup` 并写日志→放入新文件→最后换清单→启动新版并等确认；任一步失败或新版未确认就退出都按日志恢复。`--prune`（Setup 覆盖后按旧清单删退役文件，要求大小+SHA 完全一致）和 `--remove-listed`（卸载时删除更新程序后来加入的清单内文件）只按清单动作。Setup 覆盖前丢弃未完成的更新日志与备份。

**发布流程**：`scripts/release_pipeline.py`（freeze/finish/feed/sources/sums/upload/verify-draft/verify-public），`scripts/release_public_tree.py`（以公开线 `origin/main` 为父、只更新程序源码路径并扫描），`scripts/release_history_scan.py`（公开前扫描远端全部 ref），`scripts/verify_release_install.py`、`scripts/verify_update_flow.py`、`scripts/qa_update_feed.py`（隔离 profile 的 AUDIT 安装、升级、卸载、本机 QA feed 与故障注入）。`release.yml` 改为手动、无凭据的匿名下载校验。决定见 [ADR 0103](../adr/0103-component-updates-and-signed-feed.md)，验证记录见[本轮计划](../exec-plans/active/2026-10-11-release-0.6.5-component-updates.md)。

## 2026-10-11 本地资料第三轮清理

日常 dist、根 launcher、`releases/local-proofread-open-search-20261010`（含上一版 previous-daily）、`releases/0.6.5` 与 `releases/0.6.0` 保持原路径。其余 6 个旧日常交付只移走 `previous-daily/` 旧程序，README、证据和恢复脚本留原处（脚本已无程序可回退）。`build/` 全部、tmp 下 0.6.5 发布准备与 10 月 10 日各项检查目录移入 `archive/local-cleanup-20261011/_pending-delete`：证据按 SHA 去重 ZIP + SQLite 归档；QA 环境中下载的模型与运行环境、安装后的程序、候选 Setup/元件包（SHA 见 `packages.json`；`build-r9` 的 Setup 与发布附件同 SHA）不归档。tmp 中 `studio-workflow-20261004/moss-real-r1`、`visual-refresh-20261007/fixtures`、`isolated-tests`、`pytest-user-data`、`website-redesign-20261009` 保留原位。QA 隔离环境里被测试登记的 `local/Microsoft/Windows/Fonts` 字体被 Windows 占用，168 个字体文件与空文件夹留到注销后再删。同日删除，实测释放 246.6GB。索引与恢复见[归档说明](../../archive/local-cleanup-20261011/README.zh-CN.md)。

## 2026-10-10 本地资料第二轮清理

日常 dist、根 launcher、`releases/local-perf-daily-r4-20261010`（含上一版 previous-daily）与 `releases/0.6.0` 保持原路径。其余旧 releases 交付只删 `2ByteASR/`、`previous-daily/`、`superseded/` 完整程序和 `source-fixed/`（源码快照去掉 node_modules/tools/wheels 后归档）；README、证据和 Git 跟踪文件留原位，历史恢复脚本因此不再可用。10 月 8 日移入 `archive/local-cleanup-20261008/releases` 的旧候选整体处理：小文件与源码快照归档，0.2.6-test.3 / test.4 安装包、源码与第三方材料移到 `archive/local-cleanup-20261010/kept-releases`，其余中间候选安装包、完整程序和 macOS CI 产物删除（SHA 及是否在 GitHub 草稿上见该目录 `packages.json`）。tmp 证据由 SHA 去重 ZIP + SQLite 按原路径恢复；播放代理、构建目录、配置缓存、字体与已核对的模型副本不归档。`tmp/studio-workflow-20261004/moss-real-r1` 与 `tmp/visual-refresh-20261007/fixtures` 是脚本输入，保留原位。删除前先同盘移入待删目录，测试 junction 只删链接本身。索引与恢复见[归档说明](../../archive/local-cleanup-20261010/README.zh-CN.md)；资料恢复机制不是发布或用户数据格式协议。

## 2026-10-09 窗口、校对与前轮修订进入原日常入口

根`2ByteASR.exe`保持，原入口继续调用`dist/2ByteASR/2ByteASR.exe`。本轮新包从完整固定输入构建，包含窗口留边、当前工程AI校对、前轮封面/性能和紧凑重叠/交接规则。固定源码1a5aad52…493011e/1163，EXE4f67e8e2…7f239caf；1144原文件/601编译模块核对零差异。`releases/local-window-proofread-20261009/source-fixed`保存完整构建输入，不能用后来共享工作区变化代替该身份。

候选全目录先复制暂存并核对17,443文件；无运行中的日常EXE才同盘移动旧目录到`previous-daily/2ByteASR`并安装新完整目录，失败移动会恢复旧目录。旧17,426文件与原launcher逐SHA核对，用户工程/模型/配置不迁移。恢复脚本默认只读，显式-Restore且日常GUI关闭才交换目录。原根入口验收经bridge等待EARLY_INSTANCE_OWNER实际GUI自然退出；本机更新不等于网上安装包发布。证据见[交付说明](../../releases/local-window-proofread-20261009/README.zh-CN.md)。

## 2026-10-08 模型下载目录设置

本机日常完整包已由固定1130输入构建提升；source8149fb8c…728fec、EXEb907db7e…4e2da，17416文件。原入口不变、前版同盘保留；提升后BuildTruth与原根实际GUI24门/exit0通过。相同构建环境的Python许可证按build_release.py规则补齐，运行指纹保持。见[交付与恢复](../../releases/local-user-feedback-20261008/README.zh-CN.md)。

应用设置→存储与缓存增加模型下载目录文本与浏览入口。save_model_download_root要求绝对路径、实际写探针和无占用任务后复用set_model_root；沿用runtime_paths.json v1的model_root/discovered_model_roots，没有新schema或搬迁协议。新模型与`.downloads`均沿当前根；既有PowerShell/QProcess环境传入MODEL_ROOT_ENV。保存后刷新工坊发现，重启读取持久根；发现列表合并历史明确根，旧自定义目录中的现有权重继续可用，不自动复制或删除。无效路径/活动任务保持原配置，取消走既有Save/Discard/Cancel。

## 2026-10-08 当前日常交付移除两家族

原根launcher/shortcut继续指向完整dist，当前固定源f9dc601a…f01a/1125、EXEe4d79e9b…48c3/17405文件，0.5.0 / local-remove-optional-models-20261008 / c4096067 dirty。build_identity、build_release与spec共用精确退役输入排除策略；两家族worker/vendor/requirements/prepare及专属PYZ模块缺席，旧许可证材料保留并加入CURRENT_STATUS。旧Vibe/Diari runtime role退役，模型登记四key删除，直接准备/下载接口拒绝。正式模型、明确QA硬链接与专属env清理，共享Python/cache/其他模型不动。完整程序同盘移动提升，原visual-refresh r6单份恢复树保留，不复制权重，不混旧资源；真实原根main/restart正常退出且配置保持。首R1验证动作错误、最终R2新固定输入与失败留存见[交付](../../releases/local-remove-optional-models-20261008/README.zh-CN.md)。下方历史交付/可选集成状态不代表当前模型可用性。

## 2026-10-08 本地交付资料归档

日常 dist、根 launcher、local-visual-refresh-20261007 与 local-model-workshop-daily-20261007 两份直接交付及恢复树保持原路径。其余旧 releases 目录/大文件同盘移入 `archive/local-cleanup-20261008/releases`，逐文件大小/mtime核对；原路径映射和恢复步骤见[归档索引](../../archive/local-cleanup-20261008/README.zh-CN.md)。Git跟踪的README/证据部分留原位置，历史条目中的EXE或source-fixed路径可能已冷存放，应先恢复原目录再执行依赖相对层级的旧恢复脚本。临时原件由SHA去重ZIP+SQLite按原路径恢复，生成的环境/缓存及正式模型的已核对临时副本不重复归档；用户数据、当前运行环境及已归档许可证材料保持。资料恢复机制不是新的发布或用户数据格式协议。

## 2026-10-07 模型工坊本机日常接入

原根C#launcher和两条StartMenu shortcut不变，日常实际dist/2ByteASR完整树由固定R2提升；原旧树单份同盘移动到releases/local-model-workshop-daily-20261007/previous-daily/2ByteASR，不合并旧DLL/worker/resources、不复制权重/cache。BuildID P9A-R7 2026-10-07 08:16:08 UTC gitb77d1dd+，Source66a4d9…84db/1391，固定source-fixed与17153项manifest配对，BuildTruth1374raw/590compiled/7inputs/8assets errors0。后续README/验收材料在交付外层，固定输入内保留当时状态。恢复脚本默认read-only，显式-Restore且无GUI时两次原生Move-Item，失败还原新程序，不触用户配置或模型。

ModelCard直接共用旧MOSS/FireRed组件；Vibe仅单家族key，ModelVersionDialog动作期间选择1.5B/7B，取消不写配置，下载不改主稿，安装/权重/检查/卸载/实际backend各用variant key。技术资料由optional_model_details映射现有technical profile，版本条件和分层许可列入技术页，无虚构性能条、空章或新反复许可弹窗。Diari独立speaker_source，与主稿相互独立，首次权重许可确认原机制继续。

optional Runtime通过正式pinned uv0.11.7/受管Python3.12.13和hash锁准备在LOCALAPPDATA/2ByteASR/runtimes/vibevoice或diarizen，保留既有有效main/MOSS注册；固定pyannote fork位于稳定Diari env/fixed-source。ROOT/models四optional目录42清单成员完整核SHA后逐文件hardlink，源临时目录清理不影响硬链接成员。冻结实际worker脚本位于日常bundle/workers，解释器/stdlib/weights不引用临时测试env、旧候选env或源码worker。7B权重完整与就绪BLOCKED分别记录，不能用小版receipt换7B状态。

原根实际无hook用户启动使用原MOSS/local Fire/Qwen；bootstrap只将install_root/renderer_asset_root及发现列表同步到新稳定日常程序，用户models/project/storage选择保留。隔离profile同一原根的main72和restart50门与当前PID/job绑定，真实小版识别及Studio显式SRT回读通过；重启不算新推理。日常升级只为本机使用，原R3/Setup/封存许可不重写，Remotion和其他公开组合权利未清，不声称发行许可已解决。

## 2026-10-07 R3 最终交付与独立运行边界

唯一新onedir入口releases/local-unified-candidate-20261007-r3/2ByteASR/2ByteASR.exe，BuildID P9A-R7 2026-10-07 05:31:13 UTC git152e712+；运行源17e367…f680/1389、完整输入17149，与同源源码ZIP4ca08…3b48a和canonical增补4ab39…b3d5e实物配对。构建输入开始后冻结不变，后续验收文档/证据在交付外层新增，不假称重新编入源码ZIP。50路径本轮显式差异和2729进入非本轮文件独立记录，未把全部共享dirty提交为本轮。

独立profile正式准备四角色managed底层解释器/stdlib并逐SHA定位模型，默认不包Diari权重；正常冻结GUI运行期间外置源码副本原路径缺席，18628完整文件恢复不变。实际source比较产生80pyc与Git index元数据变化单列，不伪称完整副本从prepare起没有生成文件。识别当前worker命令/基座不引用源码ROOT、旧dist或其他候选env；取消补充桥接走固定源，结论范围明确。866验收文件不包含原视频/权重/private profile/凭据，原指针保留另加相对索引。

Remotion实物19包/锁/自动安装/模板/原生/源码材料审计只签内容身份：请求豁免拒绝、精确原生材料及组合权利未解决。旧材料不删除，新最小非Remotion证明不能签全候选许可已清。日常/Setup/旧A/B/C均保持，不发布Release或推送；最新分项结论见新README。

## 2026-10-07 统一候选及配对材料

optional正式准备固定项目管理的uv0.11.7与Python3.12.13，绝对base创建`runtimes/<role>/python-3.12.13`，旧系统base环境保留。复用前核pyvenv.cfg及实际version/base/prefix/stdlib/typing，不接受PATH Python或异源stdlib。每个uv/worker进程边界清理父PYTHONHOME等字段；PowerShell需真正删除Env字段并分别恢复存在性/值，空UV_SYSTEM_PYTHON不能冒充不存在。main模型环境声明SpeechBrain1.0.3供源码兼容门/CPU身份后处理使用；完整MOSS worker环境不增加无用依赖。Mac对应准备未执行，Windows获取合同不冒用到其他平台。

新候选从逐文件集成后的完整固定输入构建，开始构建后输入不变。旧MOSS/可选候选、日常dist、Setup和封存A/B/C保持。当前完整dirty源码指纹与进入基线分别记录，不把全部共享修改算成本轮贡献。全新onedir唯一入口、Build ID和source SHA由交付回执绑定；不是最终安装器或公开Release。

源附件另从不可变输入制作交付副本，新增的BUILD_ENVIRONMENT/SOURCE_SNAPSHOT只属于附件元数据，不回写已构建的固定输入。Node/浏览器/npm/native/wheels是实际预编译构建输入，不能冒充完整对应源码。新第三方材料保留基础材料全部字节，并配套原`2ByteASR-test4-Source-Addendum-20261001.zip`（SHA24ba2ff4…3776da）及386个展开成员，包括25个Remotion4.0.513 Rust helper源、93个锁定crate、三个Cargo git树和原声明；独立provenance绑定实际候选及新配对ZIP。旧包和旧记录不被改写。

交付补充只关闭新B未包含既有helper/crates的缺项，精确Windows x265参数/补丁、其他native静态输入和组合权利仍未解决。Remotion特殊GPL下游豁免请求已拒绝；准确原生构建材料及额外组合权利分别未提供。GSAP、Chromium149、FFmpeg9、Qt/PyAV/mpv和字体各自条件继续开放。实际依赖/自动安装路径见`licenses/REMOTION_DEPENDENCY_AUDIT.md`；单作品纯CDP证明不替代生产迁移或许可放行。

独立验证根通过正式bootstrap创建main/MOSS/可选worker运行时，模型仅校验后在独立路径定位，不默认将DiariZen权重打包。实际执行的解释器、模块路径、输入指纹、当前workerPID与缓存0调用分列。本机Windows边界隔离证明不冒称干净虚拟机或Mac执行。

## 2026-10-06 可选模型环境与交付边界

DiariZen/VibeVoice各有独立Py3.12环境及哈希锁；DiariZen从固定官方pyannote fork构建。显式准备脚本沿现有续传/SHA/原子下载器，GUI不升级主环境。冻结包附fixed source、完整分层许可及pyd隔离worker入口；权重默认不入包。回执绑定revision、worker/环境锁和模型元数据；7B的真实资源阻塞独立于小版通过状态。Windows本机实测与Mac未验证分列。

新候选完整入口为`releases/local-optional-models-20261007/2ByteASR/2ByteASR.exe`；Source7966a7bf…/1386、EXE490d53b7…080cec。固定内部A在`tmp/optional-models-20261006/build-final-r3/source`；B实际配对源码/材料ZIP已解包16891文件核对，固定源码文档保留构建时状态，后续验证见候选目录BUILD_VALIDATION.md；C从最新快照按既有r2理由独立增量选2885文件，不作为永久2431路径白名单，也不能替代B。所有固定MIT上游文件（含被通用models/.wav规则忽略的源码/公开样例）显式纳入指纹与包，新增集成测试防止漏入；权重不在默认包/源码包。

新包运行前后BuildTruth1369raw/586compiled/7inputs/8assets errors0；源码、完整源码输入与真实EXE身份互配，不混旧DLL。标准构建两次拒绝并行工作区变动，保留失败快照；最终从已验证材料与最新固定完整源码执行原spec/PyInstaller完整构建，输入清单/恢复脚本可追溯，不伪称首次标准流程成功。旧日常、封存Setup/test.4/r2/A/B/C、用户模型和实际配置不覆盖；现存旧Setup/B/C按原清单SHA只读复核。DiariZen的正式组合许可及既有原生输入对应源码缺口保持开放；提示、MIT代码或独立进程不抹去权重条款。无本轮Setup/Mac/远端Release。

## 2026-10-06 MOSS 整段上下文独立本地候选

完整新入口为 `releases/local-moss-full-context-20261006/2ByteASR-final/2ByteASR.exe`，当前根启动器/dist日常保留，不能把独立候选冒称日常已更新。固定源码与完整payload同盘移入该目录，不混旧DLL或仅覆盖worker。0.5.0/local-moss-full-context-20261006，Source 1e652727…4269d/1101，EXE8e29cfb6…a9db1；初次BuildTruth1084raw/583compiled/7inputs/8assets errors0。源码、bundle根及workers目录的 `moss_worker.py` SHA均B2F220BA…54AC，真实冻结调用路径还由推理报告确认。

最终1e652727…源码的完整标准 `build_release.py` 流程成功，无手工续行；114项回归和最终EXE的冷推理、缓存重用、正常窗口、前后BuildTruth均已核验。下段113项与手工续行仅描述保留的中间候选，不是最终产物。

标准快照两次因其他并行工作改变输入被拒绝，原日志保留。固定副本的11项任务文件逐SHA相同，pipeline差异为其他optional-model分支，10个MOSS函数AST相同；固定/二级源码指纹一致，113项回归绑定同一固定输入。嵌套标准流程因已有generated licenses/python目录停止后，保留同环境许可和目录，从已一致的完整源码续行相同spec/PyInstaller flags，未修改产品构建脚本。封存源码无原Git历史，因此构建metadata诚实记git_sha=unknown/dirty=true；原快照git1c3d302a…与恢复原因另在fixed-source-manifest保留，不伪造commit身份。

本轮无Setup、Release或远端发布。真实素材与正常窗口验证进度和最终签收以[交付](../../releases/local-moss-full-context-20261006/README.zh-CN.md)与[计划](../exec-plans/completed/2026-10-06-moss-full-context.md)为准；旧日常仍承接下面既有签收。

## 2026-10-06 真实修复完整候选提升日常

用户授权后，新候选全树逐SHA及当前构建源核对→fresh确认daily和候选无活动消费者→旧完整daily同盘保全→新完整候选从release同盘移入dist。根稳定launcher不变；当前EXE3eb60e…/Source746f2a…/1093沿用已签收channel/git，不重建、不混DLL、不复制另一新整包。release固定source/evidence保持，旧17374文件/1948009658B逐SHA保全，指定87ba与用户r4会话保持。

真实根224388→dist GUI112552父image/创建时刻及两自然exit0，正常UI195/provider0通过且宽窄原图已查看；运行后17373文件/1950400255B逐SHA零增删改，BuildTruth1076raw/577compiled/7inputs/8assets errors0。8项用户原件SHA/mtime保持，RuntimePaths未改、无Setup/发布或新ASR/API/编码。前轮真实清理、名称、整片及UV未执行/主题整窗抓图/短片码率等边界沿用，不能靠路径提升增加验证结论。[日常签收/整包回退](../../releases/local-daily-real-repair-20261006/README.zh-CN.md)、[完成计划](../exec-plans/completed/2026-10-06-daily-real-repair-promotion.md)。下方独立候选未提升陈述属于之前阶段。

## 2026-10-06 真实维护与唯一最终候选边界

应用专用 uv 缓存手动维护用固定 uv 官方 `cache clean`，空闲自动用 `cache prune --ci`；均不 force、不手工删 blob，不扩展到全局缓存。安装事务 OS 锁、活动安装检查、链接证明及固定解释器离线健康约束共同生效。真实4.81GiB工具范围尚未取得单独确认，本轮未执行；小型隔离官方流程通过不替代真实范围清理。

开发维护只在明确项目根生成只读计划；完整包按 PE、source／channel／PythonDLL／Qt 身份及逐叶 fresh 核查，保留个人配置契约、源码、模型、强工程资产与明确恢复依赖。用户批准35份载荷后实际删除69,361,675,067逻辑B，并保留小型追溯索引；日常 dist、指定87ba回退、正在使用的r4保持。四根 after 盘点非原子且 tmp 有读取错误／链接跳过，不能代表296GB整根完整统计；整卷free差值不作独占物理释放。

独立最终完整程序与固定源码在 `releases/local-real-storage-glossary-toolbar-20261006/`；EXE3eb60e…、Source746f2a…／1093、构建git4d9a15bb…、dirty=true。前后BuildTruth1076raw／577compiled／7inputs／8assets errors0；17,373文件／1,950,400,255 B运行前后全树逐SHA无新增／删改。旧e6为被替代对象，保留证据和两个源码差异且证明固定输入仅这两产品文件变动＋一个新测试，随后回收本轮自有旧完整副本及work；不能用旧回执的同名入口路径冒充新身份。当前日常未提升，无Setup或发布。

真实模型175文件总15,131,368,427B与大项元数据／小项SHA保持，Main／MOSS最小offline导入成功；不代表完整推理健康，已登记FireRedLLM11B非PE、Nemotron缺解释器均未运行或修复。[实际交付／身份／限制](../../releases/local-real-storage-glossary-toolbar-20261006/README.zh-CN.md)、[完成计划](../exec-plans/completed/2026-10-06-real-storage-glossary-toolbar-repair.md)。下方同日 uv 仅 prune 及旧候选存续说明属于此前阶段。

## 2026-10-06 模型与下载存储边界

模型工坊明确永久删除实际归属文件，不再把权重长期移入内部bin；外部默认仅解除关联，外部永久删除另确认，模型共享权重／硬链接／正在准备任务与未知文件保护。历史回收与明确receipt残片单独列出，部分失败保持可重试。unused运行环境独立确认：当前registry、完整清单、健康替代环境及OS进程核验，基底／共享环境不随权重偷偷删除。

uv缓存保持应用专属 `runtimes/download-cache`，固定bootstrap版本使用官方 `cache prune --ci`，不force、不手工删除内部blob、不接触全局缓存。先核链接和离线健康，安装事务OS锁与成功marker控制空闲维护；paused下载保留14天。状态receipt为有界单文件。开发维护仅明确project-root默认只读，scope下钻及derived声明不能绕过运行完整包／当前引用／源码／工程保护；归档逐SHA后才删源，逻辑字节和卷free变化分列。

本轮只构建独立完整候选，日常／根launcher与旧包保持。源指纹及配套Build Truth明确验证包含新增模块，未生成Setup或远端发布。

本轮最终独立入口、实际正常GUI和源码／冻结验证范围见[交付说明](../../releases/local-storage-model-completion-input-20261006/README.zh-CN.md)及[完成计划](../exec-plans/completed/2026-10-06-storage-model-completion-input.md)。分发17360文件运行后逐SHA保持；此前日常和r4作为独立身份保留。

## 2026-10-06 两轮候选完整提升至日常

根稳定launcher保持53772f41…c525，实际正常接力到完整dist/2ByteASR。完成页/目标码率候选9b280f95…与本轮识别候选3100be73…封存源码对比确认前轮17关键文件及5共享方法字节保持，当前1047输入完全匹配后者；本次未改产品/混合DLL/重建不必要的二进制。日常版本0.5.0/local-recognition-correctness-20261006、EXE7f22a024…208d；Build Truth1030raw/546compiled/7inputs/8assets errors0。最终正常root识别117/完成1382/取消重试263门，parent PID和确切image绑定、launcher/GUI自然0，provider0。完整159.4s目标10000实测10327.760753kbps，与前候选成片SHA一致。

提升采用owned ready整包SHA核对→无活动用户会话→旧whole onedir保全→新whole onedir移动；旧17361文件/1952634916bytes保全到releases/local-daily-integration-20261006/previous-daily/2ByteASR，新17325文件/1947793987bytes在root运行后全树保持。原件25/launcher SHA保持；没有Setup/注册表/远端发布或新推理。既有Grok4.7/听审/物理IME/DPI/GPU/并行/stream-copy限制继续保留。见[日常签收/回退](../../releases/local-daily-integration-20261006/README.zh-CN.md)。

## 2026-10-05 五项修订随完成页／码率组合候选验收

原五项最终使用 `tmp/completion-bitrate-20261005/build-r1/payload/2ByteASR/2ByteASR.exe` 完整 onedir，版本0.5.0、channel `local-completion-bitrate-20261005`。Source SHA256为 `9b280f95f950fcc328c2ec5d6e596a7c4ee0eb7252afbc57402e0b0415db981e` /1039产品输入，EXE SHA256为 `0fc95ae2cb5d01d234d36ec71841ec5263ec2def0bae8354fdbe28270547c760`；Build Truth核对1022原文件、541编译模块、7构建输入及8资源，errors0。旧 `five-fixes-20261005` 的r4/r5/r6保留为中间证据，旧r7未作为最终候选执行；不得与本次新命名空间的build-r1混用。最终组合16驱动组及运行后BuildTruth/独立质量/混音/材料保护均通过。实际Native/static AV图copy请求均转AAC既有行为，stream-copy未签收；物理DPI/IME、GPU/分段并行单列，不称所有测试环境通过。

[原五项最终矩阵](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/matrix.json) 六组均在上述同一EXE中通过：受控实际DPR1.0/1.25/1.5各67主门及3来源面板门；GE43保留术语提案30门；持久布局279门、两份生产x264短视频全片解码；NEW48为67主门及3实际审核面板门，包含末词文字范围缺口与禁止假0置信度。各组正常入口、provider计数0、自然exit0及gui_shutdown均有回执。源码置信度窄修后115定向及37交叉离屏全部重跑；源码NEW48-r3正常61主门及3面板门另行通过。50处理记录／48cue及48×3原模型文字记录保留，实际截图为三个审核案例，不是144张面板截图。正常timeline统计仍为MOSS48/FireRed47/Qwen48可投影观察、partial44/unknown7/missing0、可信全文三源重叠0；当前43工程独立为5条(3,3)/37条(0,3)/1条(0,2)。原模型全文有“情况”，缺口发生在当前时间范围投影，Current不作ASR票。

术语使用已测service-r9的63门回执和gui输入r5，重放保留模型提案，未发起新推理或ASR。首轮组合QA因 `source_receipt` 不在输出owned namespace而拒绝，失败保持；续跑仅将service-r9回执字节同一复制到suite/provenance，并派生plan重绑该路径，43提案与其余内容SHA不变，[重绑证明](../../tmp/completion-bitrate-20261005/preserved-five-candidate-r1b/provenance/rebinding-proof.json)与失败分开保存。产品、scripts及候选EXE未因此修改，未执行的service-r10或gui输入6不列为证据。

更新后的完成页同一候选JDG受控三倍率各1382门、洛克DPR1.0及自然DPR1.75各1418门通过：约88% viewport宽、导航下28逻辑像素、三主次操作共列、三语／宽窄／滚动及真实报告事务保持。受控Qt倍率不等于切换物理Windows 100/125/150设置；IME仅真实QLineEdit的preedit/commit协议，未操作物理Windows IME。保持最新symmetry日常与根launcher，不提升日常、不改Setup或远端Release。既有49项保护为48项SHA原样及1项外部人工pending journal更新；confirmed词库与GE输入保持，另将早期仓库 `reports/startup-trace.jsonl` 诊断追加列为例外，不能声称整个reports树不变。组合自然退出后保护最终新16逐SHA保持、旧49为48原样+1已分类外部更新/unexplained0。见[原五项交付说明](../../releases/local-five-fixes-20261005/README.zh-CN.md)及[组合任务交付说明](../../releases/local-completion-bitrate-20261005/README.zh-CN.md)。

## 2026-10-05 当前完成页对称平衡日常整包

0.5.0/local-completion-symmetry-20261005，SourceSHA `99cbef662fc3405e80eecef94497006c5070cf8253e8a57646eb7ab218720c34` /1027、日常EXE `f359c940b48cec5c58dea3a44a61e023dd40ad2b85671def4472aee7265e4e73`。source/候选/实际root普通及额外倍率六组各1225门，28行为回归通过；完整主体而非旧主卡center验收，按钮272×50/864/24与主次64、三语矩形精确稳定。实际root父PID/image确认自有GUI与launcher均自然0、provider0；两BuildTruth 1010原文件/532模块/7构建输入/8资源 errors0、17305候选/daily全树SHA一致、旧17305整包完整保全。

5586本轮基线5584保持/2预期产品更新/诊断append0，全部用户原件与登录保持。产品覆盖ZIP1027成员CRC/逐SHA及封存源保持通过，完整依赖复建采用保留的完整source ZIP；此覆盖包不是独立完整依赖分发。audit仅after_step等待起算修正，不把前轮收起异常当因果定位；无新ASR/API/外部图审、Setup或远端发布。agy审美skill保持已移除而非本轮再删除，普通CLI/provider保持。见[本轮交付与回退](../../releases/local-completion-symmetry-20261005/README.zh-CN.md)。


## 2026-10-05 当前完成页版式日常整包

0.5.0/local-completion-layout-20261005，SourceSHA `4cb705226ca9d31d3bc303cb753cf331d20fbc45a2bdb08f42d2e5e4cc6e5e48` /1027，日常EXE `7247493fcacd4a650a286f3cf3c1baa955197713eaf8424b55a4f3c7e31d397c`。独立封存build-r1→候选普通/放大各1119→整包保全旧daily→整体提升→实际root普通/放大各1119，自有GUI父PID/image/自然exit0均核对，启动器单独exit0不代替GUI。候选/日常Build Truth 1010原文件/532模块/7构建输入/8资源 errors0，17305文件全相对路径/bytes/SHA一致，旧17305文件previous-daily完整保全。5586本轮新保护基线严格无append或用户数据变化，仅2预期产品更新。

产品源码覆盖ZIP1027成员CRC/逐SHA及封存源保持通过；完整复建复用已保全上轮完整source依赖ZIP，覆盖包不冒充独立完整分发。无新ASR/API/外部图审/Setup/远端发布；只改完成页，普通Provider/CLI不卸载。见[本轮交付与回退](../../releases/local-completion-layout-20261005/README.zh-CN.md)。


## 2026-10-05 完成页修订与最终 r2 日常整包

0.5.0/local-completion-status-20261005，SourceSHA6db8c2bb3968e52571116ca85b6c62d97f22c56228e1a59e88205209fa5dd36c/1027，日常EXE4d762ec19bdc904cfc7489760ddbab8582cc341c75cf714b83bf01dbf65cb943。独立封存source→PyInstaller整包→候选真实Qt→whole-tree比对→保全旧整包→完整提升→实际根launcher与准确GUI接力，自有child父PID/image/OSexit必须核对；根启动器0不能代替GUI自然退出。源码与候选、实际根普通DPR1.75/额外DPR2.625均371门通过，最终root+GUI均0且Source/EXE身份一致。

候选及SEALEDsource验证daily BuildTruth1010 raw/532 compiled/7 build inputs/8 assets零差异；17305文件/1945975515bytes候选→daily全相对路径/bytes/SHA一致。旧17350文件完整previous-daily与r1中间17305文件分别保全逐SHA，不混合DLL。构建时git f77e6d02/dirty=true，完整sourceSHA固定实际dirty代码，后续文档提交不代替该封存身份。原用户数据、launcher及配置保护，前期startup-trace只追加诊断221行/原前缀保持，严格originals_unchanged=false单列；后续所有审计显式tmp trace。未修改Setup、注册表关联或远端发布。见[交付](../../releases/local-completion-status-20261005/README.zh-CN.md)与[完成计划](../exec-plans/completed/2026-10-04-completion-status-search.md)。


## 2026-10-04 稳定启动器、工程关联与最终r5本地分发

根稳定C#启动器优先相邻完整dist/2ByteASR/2ByteASR.exe，UseShellExecute=false，Windows反斜杠/引号argv编码，调用者cwd经TWOBYTEASR_INVOKER_CWD传递，开发回退同样使用。4组/16门中文/空格/括号/&/空参数/长路径与退出通过，argv stub只在tmp，不收入日常包。根已提升为launcher SHA53772f41…c525；真正r5 GUI SHA275ee603…5d79/Source1ed7e508…4789d/1008输入，候选和日常BuildTruth991原文件/524模块/7输入/8资源零差异。根先退出不等于接收完成，必须核匹配路径receiver与准确GUI自然exit。

当前UserChoice只读查询指向根入口，本轮实际ShellExecuteExW执行当前关联、进入正常GUI44门通过，根/GUI均0，UserChoice与command前后SHA相同/注册表0写。专有UUID class ShellExecute桥的前轮证据单列。它们都不是Explorer鼠标双击。cold/running/starting/拖放共用工程/媒体/字幕router与readiness队列，dirty Save/Discard/Cancel和失败保留经真实36cue副本核验。

应用关联修复与Inno都注册2ByteASR.Project、图标、带引号open、OpenWithProgids、Applications支持类型；开发日常用稳定root，独立安装用安装EXE。已有默认程序保留，不写UserChoice；卸载仅清仍归属本安装的命令。源码/fake-reg回归和编译通过，但真实全局安装关联注册/升级/归属卸载未执行，不能借AUDIT结果关闭。

最终Setup3f892335…f53c实际AUDIT隔离安装54.047s/覆盖升级63.906s/卸载2.953s均0，安装GUI及升级GUI正常0；17286shipping文件与实际daily全SHA一致，4安装内配置/词库/user-note及外部哨兵保留，自有AUDITkey清空，真实Uninstall/UserChoice/ProgID不变。首个sandbox HKCU AUDITkey写入失败导致正常rollback，已保留；批准范围只含owned AUDIT安装，不改真实默认/快捷方式。不是干净VM或向导布局验收。

源ZIP4622a8b0…9a/第三方材料608916da…7ab独立解压16562成员CRC/16561文件/1008输入逐SHA通过，正常源码GUI44门/0，GUI后源码和ZIP再验一致；封存来自dirty当前工作区，base Git非本轮提交。材料仍有历史完整对应源码缺口，未公开发布或宣称原生第三方重建通过。

日常提升17286文件/1945655605bytes前后逐SHA守恒，旧daily完整保留intermediate-r1/daily/2ByteASR；最初原程序/根在previous-daily。首WinError32发现真实旧app仍导出，用户本人关闭后只读确认树0再重命名，未kill。临时helper已存在parent.mkdir异常同样保留，无目录移动；最终从关闭后的完整前清单再核两边全SHA。运行后2个webpack.cache文件单列，不删除、不算安装缺失。用户数据不随分发目录搬移；真实settings历史SHA变化保留调查限制，最终current-root前后SHA相同。见[最终交付](../../releases/local-real-use-20261004/README.zh-CN.md)。

以下为前轮分发历史，旧日常身份不替代本轮r5。

2026-10-04 最新日常续验：当前完整onedir为0.5.0/local-completion-current-20261004，SourceSHA a583d48f…b6c615、EXE a5dc9e8d…c4628。不可变build-r1的1004输入/987原文件/519编译模块及真实worker来源BuildTruth零差异；先验候选DPR2.625，整体换入dist/2ByteASR，完整旧包保存在releases/local-completion-current-20261004/previous-daily/2ByteASR，不混复制单模块。根启动器不改，真实rootPID56088→GUI17204双exit0，当前35cue终态/宽窄/状态/生产操作原生验收通过；独立两处校对副本另由root39344→GUI45756双exit0验证五SRT。新日常词库输入/编辑/保存与新进程恢复通过，无新ASR或额外模型调用。用户数据/凭据保持，未重建Setup或发布远端；UI/core已有dirty依赖不整体暂存，本轮精确增量和不可变源另保全。[当前交付](../../releases/local-completion-current-20261004/README.zh-CN.md)

2026-10-04 完成页居中日常补充：不可变build-r1冻结0.5.0/local-completion-centered-20261004，SourceSHAd4e3b6b5…f508、EXE337030dc…ad83。BuildTruth1002输入/985原文件/518编译模块零差异，冻结正常/放大原生完成页各51项通过后全包换入dist/2ByteASR；上一完整日常另保留releases/local-completion-centered-20261004/previous-daily/2ByteASR，前一交付及其备份不覆盖。根启动器保持原SHA，实际根与准确daily GUIexit0、51项通过、宽窄中心delta0。只回放保全真实任务终态，不调用ASR/模型；没有重建Setup或发布远端。[交付与回退](../../releases/local-completion-centered-20261004/README.zh-CN.md)

2026-10-04 完成页/真实规范词修复：当前工作区不可变build-r3冻结为0.5.0/local-completion-valorant-20261004，SourceSHA0b242a9f698f1258331b9e492811471731ec1decf0e9de51b50d16d02782b771，EXEf78e4474…5ece。985原文件/518编译模块及真实worker文件与source一致；未启动新ASR worker。候选正常/放大原生完成页、词库两进程恢复、真实回复Studio回放通过后整体复制换入dist/2ByteASR，旧整包保留releases/local-completion-valorant-20261004/previous-daily/2ByteASR。根C#启动器不重建，实际root与daily GUI各exit0、同SourceSHA；完整已实测模型回复在冻结与根入口离线回放，不追加API。build-r1源在并行准备中变化而中止，r2因最终省略视觉修正主动终止，均保留；未生成Setup/发布远端。见[本地交付](../../releases/local-completion-valorant-20261004/README.zh-CN.md)。

2026-10-03 本地术语/CLI 修复版：当前脏源码构建 metadata channel local-terminology-cli-fix-20261003，SourceSHA a5f3e52796e819243260dc8edf38530d6a81a18874d0e43fae4d827aa01cab9e、EXE SHA 41b2b4893e0575ba6da1f7ff581145524b6b22f4e132dc400ad1c0446029b58b；PyInstaller onedir、原文件与编译代码 Build Truth 零差异。完整候选逐文件 SHA 核验后替换 dist/2ByteASR，根 EXE 不重建；旧完整程序保存在 releases/local-terminology-cli-fix-20261003/previous-daily/2ByteASR。候选与根日常入口分别真实 GUI/新进程恢复通过，用户数据不随载荷替换。未生成 Setup 或发布远端。见[完成计划](../exec-plans/completed/2026-10-03-terminology-cli-effective-chain.md)。

2026-10-03安装包远端分发：本地验收文件不重建，原private/draft/prerelease401637986新增Windows日期修复名（981d62c8…cdf1ea/1,004,739,914bytes）、Mac原DMG名（2c3d8a19…3aeaf/520,628,566bytes）和独立校验表；避免clobber旧Windows同名附件，原5附件完整保持。正文首表指向新安装包，旧源码ZIP和旧SHA256SUMS保持原配对边界，不自动成为新二进制对应源码。GitHub服务端digest/size与小型校验表实际下载通过；main仅README追加e17d415d，skip ci，无工作流派发或可见性变化。实际远端分发与“公开发布”分别记录，当前仍为原私有草稿。见[完成计划](../exec-plans/completed/2026-10-03-setup-release-readme.md)。

2026-10-03安装包链：Windows按已验日常清单复制17,067准确载荷，不将后生webpack/pyc缓存收入Setup；实际AUDIT隔离安装/36项GUI/BuildTruth及卸载通过。Mac准确私有源10e26156新增真实UDZO DMG，只读挂载后ditto到隔离Unicode安装目录，逐18,739条内容/权限/链接/身份/签名回读并finally正常卸载；安装副本36项空工程GUI通过。同一built.app的ZIP解压搬移副本独立验证CPU/Home/Studio/重启/导出；不把该入口写成DMG安装目录执行。DMG、空工程、搬移启动和请求CPU主流程均为最终强制门，实际CI37109978524全部通过。只上传DMG与浅层诊断，不回退上传应用ZIP；workflow/collector硬限600MiB/1天，实际135选入文件541,260,253bytes，两官方ZIP/137成员CRC/SHA及最终DMG通过。完整私有源bundle与传输/失败证据本地保全，日常/用户数据/预算/远端发布保持。[完成计划](../exec-plans/completed/2026-10-03-blank-project-windows-macos-setup.md)

2026-10-03 空工程修复日常包：dist/2ByteASR 已提升为0.5.0/local-blank-project-fix-20261003，EXE SHAac814b9e…4b5ff，SourceSHA75f9d61c…42e73。根EXE/BAT路径不改；根启动器实际子进程36项GUI/正常exit0通过。17,067固定载荷文件提升前后全SHA相同，Build Truth981/964/502/7及8资源零差异；不可变身份标准文件为2byteasr_build.json。上一日常完整目录保存在releases/0.5.0-blank-project-fix-20261003/previous-daily/2ByteASR，不改用户数据。旧Setup仍是其原配对版本，本轮未更新安装包。见[交付与回退](../../releases/0.5.0-blank-project-fix-20261003/README.zh-CN.md)。

2026-10-02 日常入口与清理：用户明确授权后，已验工程36修复载荷整体提升到 dist/2ByteASR（0.5.0/local-project36-repair-20261002，EXE SHA6f649ff1…d659，SourceSHA41a637d6…ba79d）。根C#启动器及BAT不重建，两个开始菜单链接均指向根启动器；临时安装的三个过期卸载登记先导出再清除。17,260文件提升前后/旧目录清理后全SHA一致，Build Truth零差异；根入口清理前后各17项真实GUI检查通过。原dist/tmp旧路径的有用材料统一进入[本地归档](../../releases/local-archives/2026-10-02-dist-tmp/README.zh-CN.md)，原路径索引/内容SHA/恢复工具及外部发行依赖清单齐全；旧安装通用依赖、测试缓存及可丢弃VM删除。完整旧日常包和原VM备份直接保留，被Windows字体缓存占用的少量残留移动归档。下方历史tmp/dist路径按此次清单查询恢复，历史日期的版本和验收结论不改写成当前默认身份。现有Setup和用户数据契约不变。

2026-10-02首次公开准备：最新有限C准确文件范围实际同步到原private main f8053faf；main是普通追加，不清除旧历史、不合并Mac完整私有分支。2489path/blob与独立树一致，程序/锁/GPL/真实演示保持，9产品文档更新；.gitattributes保持原字节。旧ci/release YAML为私有main额外记录，拟公开无父C根b9368835/2487文件排除这两项。原C冻结SOURCE_SCOPE_MANIFEST/决策表保留其身份，当前差异在SOURCE_UPDATE及当前SHA清单分别说明，不为文案重打封存包。0.5.0草稿401637986保持draft/prerelease，无正式tag；Windows实际Setup7355387e与配对B、Mac643070ba与准确cfe9b13d可编辑构建输入、C e61ac5f9和完整外部CS区分，私有上传不放行公开权利。暂停会误触发的旧pushCI并恢复，零新run；About/Topics/真实文档URL已应用。旧refs/87Actions/31产物准确身份及长期私有备份在[本轮清单](../../releases/first-public-0.5.0-20261002/SATURDAY_CHECKLIST.zh-CN.md)，后续改写/删除/转公开须准确对象授权，本轮未执行。Windows与MacCPU验收均结项，签名/未覆盖测试和许可问题分列。


2026-10-02 Mac媒体取得边界：native lock保持9.0.2_0/0.41.0_10归档SHA，绑定官方core0211e9c2与公式SHA；安装消费该快照并由Homebrew倒入/重定位，分别验证keg/pkg_version、receipt、PATH解析路径/执行SHA/lipo/运行输出，builder仅重验sealed准确路径，不读取滚动公式元数据。runner原core可含镜像预置改动；独立取得/临时切换/完整恢复原tap保留它们及无关工具，五次新增运行已实际原生通过；最新36893768101/61ccea07两路搬移启动正常退出通过，GUI权重/依赖准备后worker加载失败，Home/Studio未执行，d41的旧前门失败保留。媒体先于昂贵runtime；app先归档/搬移，再以最小PATH和独立profile执行搬移后二进制与LaunchServices两路正常入口，捕获启动失败不删除真实ZIP。诊断先上传，实际应用上传按当次额度与大小控制（2GiB防护上限不代表免费账户容量）。模型工坊unsupported状态需安全呈现；Qt没有Mac Replace标准绑定时仅用Command-Option-F回退，其他保存/撤销等保留Qt标准绑定。最新源的原生结果见[真实状态](../deployment/macos-validation.zh-CN.md)。

2026-10-01 桌面路线更新：Docker 产品入口、13件专用配方/脚本/教程从当前发行选择移除，逐SHA内部归档；第三方原始Dockerfile与必要媒体配方保留，Windows封存Setup7355387e…ba01f9不重打。Mac沿用原PyInstaller与固定原生输入，工坊通过应用自有子进程自举锁定uv/Python/pip、校验CPU wheel及固定SenseVoice文件，登记用户runtime；bundle资源只读，写入Application Support。应用先生成真实ZIP，再解压到Unicode新目录核对内容/权限/链接/签名并用LaunchServices最小PATH启动，后续验收失败不丢弃已构建包。专用私有准确源码分支和默认分支单文件手动工作流已登记，最初只授权一次；随后两次加三次追加已分别执行，全部免费边界内macos-15 arm64单job/60分钟且attempt1；原生结果见[Mac分层状态](../deployment/macos-validation.zh-CN.md)。有限C不包含内部样本、日志、运行库、模型、归档或原品牌素材，不自动覆盖完整Mac载荷材料和旧远端历史的范围。见[ADR0081](../adr/0081-macos-video-sink-and-managed-runtime.md)。

2026-10-01最新完整开发源码0.5.0：build-r2独立固定载荷及附件输入，再fresh PyInstaller/Remotion bundle/Inno Setup；产品版本统一现有2byteasr_version.json，scripts/sync_product_version.py只同步自有包根与Windows固定资源（0.5.0.0），Python__version__读取同源。scripts/build_release.py在冻结前固定README/必要测试/演示/网站/launcher附件，scripts/package_source_attachments.py验证这一固定清单，不晚读live工作区。最终Setup/source/部分材料在releases/0.5.0-20261001-r2；944身份输入和展开B对照安装EXE零差异，17227载荷全SHA对应。安装AppId/应用身份、工程与settings schema1、既有存储约定及媒体链保持；AUDIT隔离后缀仅用于QA，未升级依赖或采用tmp AAC实验。实际流程及失败边界见BUILD_VALIDATION.md和[完成计划](../exec-plans/completed/2026-10-01-latest-0.5.0-build-and-v0.1.5-retirement.md)。

最新首次公开候选改为tmp/release-0.5.0-20261001/public-source-0.5.0：2432文件/local root commit0bb38709/tree81b75c60，从相同最新快照按来源角色增量取入，不把旧2431路径固定成永久白名单。C继承已允许排除理由且非完整Setup对应源码；旧0c950f13树不可覆盖新版。v0.1.5六附件项目/tmp外长期复制后仅Release367206612已按明确授权删除，test.2草稿/2附件保持；v0.1.5 tag、旧分支/76提交/Actions仍在，未自动历史改写/公开。最新待批准范围与备份影响见[HANDOFF](../../tmp/release-0.5.0-20261001/HANDOFF.md)；下方旧准备条目为阶段历史。

2026-10-01原仓库首次公开准备：tmp/original-public-20261001/public-source只继承已允许Source-Only r2的2431路径；9说明文档与清单增量统一三语“尚无公开安装包”/非完整Setup对应源码，功能、GPL及第三方声明保持。独立本地单根提交0c950f13仅作原仓库拟公开树，无remote；不是新建远端仓库或完整出包。远端两个分支/v0.1.5标签仍有76提交及r2未提供的品牌原件；v0.1.5非草稿/test.2草稿、70 Actions运行与0现存产物分开记。公开前旧refs/Release/Actions及服务器旧SHA需按用户确认处理、逐项回验；追加删除提交或强推均不自动保证旧历史不可访问。旧原件和8附件/Git/日志备份均私有保留，本轮无任何远端写入。范围、处置影响与证据见[完成计划](../exec-plans/completed/2026-10-01-original-repository-public-preparation.md)。

2026-10-01原生AAC隔离实验完成：仅tmp内固定输入/断网交叉编译及整套新媒体目录API比较；源码/dist AAC映射补丁只在副本。Remotion/GSAP外部请求已发送、待权利/材料回复；不是产品采用。封存test.4、原Source-Only r2和GPL/README不变，不生成test.5；未来采用还需授权、质量和最终新包流程验证。

2026-10-01定点更正：test.4实际mpv集成为独立mpv.exe/--wid/JSON命名管道，封存代码与实际运行回执闭合，不存在此前误写的libmpv绑定。独立纯源码r2保留自有接口，splitter20件从明确GPL固定副本附原文；9件旧差异文件/4件非必要Remotion复制资料不在本范围。该范围可独立提供但缺全功能构建外部输入，非完整Setup对应源码。旧载荷/四附件不变、不出test.5；仅后续经批准采用的运行/材料变化才需新身份完整候选。

2026-10-01接续：封存test.4保持原四附件。独立Source-Only范围候选另存，明确不是完整Setup对应源码；原版C#构建源作为增量补齐，运行依赖/品牌未确认原件不在范围树。审计预期由独立release-artifacts.json提供，旧嵌入审计不能因环境变量存在就自动通过；外部冻结组件补验不等同完整EXE/VM流程。新源码增补只补对应输入、不重建媒体链，不自动改变旧Setup许可内容。

2026-10-01 test.4按配对test.3源码快照加限定增量构建，未混入其他日常工作区修改。新增原创SVG/渲染图片、PSD/XCF及FDK原NOTICE沿用现有递归收集；1.2GB精确上游源码补充ZIP作为独立配对附件，不进入安装目录。正式根GPL、主README、冻结框架和媒体依赖未改；已从新展开源码树实际构建，VM安装17199文件逐SHA一致；test.3→test.4升级34个数据文件、卸载37个文件保持原SHA。生成/核对事实见releases/gpl3-20261001-r3及当前定向计划。

> 2026-09-30 GPL迁移：正式项目GPL-3.0-only从test.3起，installer LicenseFile直接绑定PayloadDir/LICENSE。打包根文件新增PROJECT_LICENSE、SOURCE_DELIVERY、BUILD_FROM_SOURCE、CONTRIBUTING；LICENSE和Windows版本资源等纳入BuildIdentity，内部docs/legal/草案不收集。共享设置的离线浏览器仅读取安装内许可文本，不联网。scripts/package_source_attachments.py产生准确源快照/第三方材料附件，scripts/rebuild_source_attachment.py在新展开目录验证全部输入后构建。最终Setup/源包SHA与事实见releases/gpl3-20260930-r2；不得使用同版本其他channel代替。Inno在深路径260字符失败，已用完整同SHA短路径载荷成功构建；未替换媒体依赖。四Qt排除继续有效；公开C/D门仍见docs/legal/REVIEW.md，源包中的预编译输入不等于其对应源码。

2026-09-30 许可阻断处理：spec排除qtpy/PySide6的QtDataVisualization模块，并从a.binaries仅剔除QtDataVisualization.pyd、Qt6DataVisualization.dll、Qt6VirtualKeyboard.dll、qtvirtualkeyboardplugin.dll四个准确目标。依据xref/QtGui hook/PE导入及独立载荷副本验证；保留原生Windows输入法相关QtGui/Widgets。没有重建Setup；旧品牌/旧test.2及并行i18n包不因源码规则变化自动裁剪。FireRed五处修改标识将按现有third_party源码收集入下次快照；licenses中新补对应源码/声明沿用原递归收集，docs/legal草案/内部策略继续不入包。正式采用及阻断闭合后须新身份候选并核对实际安装内容、完整受影响流程。见[逐项许可处理](../legal/REVIEW.md)、[源码缺口](../../licenses/SOURCES.md)。

2026-09-30 本地化交付覆盖前述日常版本：根 `2ByteASR.exe` 启动器仍委派 `dist/2ByteASR/2ByteASR.exe`，新包test.2/channel `i18n-20260930`、SourceSHA `29936054d3d38d80b8f6ce8e36ebc34174acbd8b3a8d9a54a27de6396f54a799`。继续使用现有 PyInstaller spec 与工厂设置，包含 Qt qtbase 英/日/简中资源；无新的翻译加载通路。Setup在 `releases/i18n-20260930`，实际AUDIT模式安装到tmp中文路径，16950载荷文件逐SHA一致；候选、日常启动器子进程、安装EXE均90＋2检查通过，Build Truth零差异。六图/verification.json提供同包证据。旧日常备份在 `dist/previous-i18n-20260930/2ByteASR`，未覆盖用户配置或已有安装。此为本地验证产物，不代表公开发布、签名或干净VM验收。 构建完成后另一项并行工作修改了 Qt 裁剪 spec；最终复核的应用原文件与484编译模块仍零差异，仅当前构建清单不同。本包构建时 spec 原件及 SHA 已留存于 releases/i18n-20260930/2byteasr_main.build.spec 与 build-input-snapshot.json，使用该快照重算源码指纹仍为29936054…f54a799；未改动或回滚并行修改。

2026-09-30 许可材料整理未改变构建规则。现有licenses递归收集路径可包含新补的553份原文/部分源码/构建信息，根THIRD_PARTY_NOTICES.md仍在白名单；docs/legal的自有许可草案、内部审阅、事实回执和只读校验脚本不属于source_snapshot/spec输入。licenses/materials和source-materials用局部.gitattributes保留上游原始字节。静态路径/1640本地链接及全文SHA检查通过；没有重建Setup，原品牌候选0d2796a1…c88878c不会自动包含新增材料。正式采用后需另存版本可区分的新候选并核对实际安装内容；此前GPL组合/完整源码/定制许可与素材授权门仍开放。见[许可审阅](../legal/REVIEW.md)、[源码材料状态](../../licenses/SOURCES.md)。

2026-09-30 发行内容审计锁定品牌Setup SHA256 `0d2796a1a2e1de154aa8be02ec1a7b907a2f69386c9660dc81fe0a744c88878c`，非下述daily EXE。解包/安装/交付树16578项全同；快照14831输入全同，metadata的3623f6f+dirty不能代替完整源码提交。实际含257份npm清单、80个离线wheel、CPU Torch、PyAV带x264/x265、QtDataVisualization/VirtualKeyboard和独立Chromium；未发现QtWebEngine/libmpv绑定/ONNX Runtime/HyperFrames运行时。Qt GPL专属模块、媒体许可链、对应源码及定制渲染再分发边界仍待闭合。现有规则递归收集`licenses/`及根LICENSE/THIRD_PARTY_NOTICES.md，不自动收任意根NOTICE；Python许可收集器前缀可能漏GPL-/LGPL-文件。此次只记录，不改打包规则或正常功能。见[实际内容报告](../reports/archive/2026-09-30-public-distribution-audit/REPORT.md)、[机器清单](../reports/archive/2026-09-30-public-distribution-audit/components.json)。

2026-09-30 按用户授权提升 `daily-20260930` 到 `dist/2ByteASR`，根2ByteASR.exe及开始菜单路径不变，原目录完整移到 `dist/previous-daily-20260930/2ByteASR`。移动前确认应用已退出，无强停；候选/提升后EXE同SHA `c09bd8c13885be545d3a9093af8e68047a3b601e3cdc89f10548dc6a8c962183`，SourceSHA `db7b10437783c01c2c9354c817c4f3684d744b7e66de7dce3e61b436cc6fae04`。917输入、906原文件、479编译模块、7主题资源Build Truth零差异；候选与根启动器实际子进程分别144项通过，后者warm/150%配置隔离验证。待子进程回执和退出后才结束启动器验收。版本仍test.2，本次未重建Setup，先前品牌Setup不含最新封面同步，不替换远端附件。

2026-09-30 品牌独立构建沿用 build_release.py + frozen Setup，新增可选 --channel 只标识构建，不改打包体系。交付 dist/brand-review-20260930/2ByteASR 与 releases/brand-review-20260930/2ByteASR-Setup-0.2.6-test.2.exe；旧日常包仍运行，不替换。新品牌 opt-in product-brand 审计使用既有 cwd/tmp、TEST_ROOT、隔离APPDATA守卫，从正常EXE运行。Build Truth917输入/906原文件/479模块零差异；16578安装/交付文件双目录逐SHA一致。实际Setup安装及3次冻结品牌路径通过，具体标识见本轮计划。版本号沿用test.2，必须同时核对channel brand-review-20260930与SHA，不能混同远端旧草稿。

2026-09-29 数据根纠偏：源码与冻结版settings统一遵循RuntimePaths.user_data_root；Studio配置/索引也遵循相同用户根。模型目录优先选必需文件非空的候选，登记损坏/失联不自动覆盖为空目录；写登记使用原子替换。QSettings测试替身按TEST_ROOT重绑定且保留原类型，演示窗口显式标记隔离。独立data-roots-local-20260929-r3已打包并做只读根检查，尚未提升日常或制作新Setup；test.2附件保持原SHA。

2026-09-29发布准备保留PyInstaller+冻结Inno方案。`scripts/build_release.py --output <新的tmp目录>`从当前工作区建立全文件SHA快照及独立work/payload，保留80个校验wheels，排除个人设置/工程/模型；spec随包保留licenses。`check_release_payload.py`检查实际载荷，`build_frozen_setup.ps1`只接受指定载荷及新输出。最终test.2 Setup位于`releases/0.2.6-test.2/`，SHA `9c64952be8f0540786c3919d82ac63a246ab08630f4e2dfa733366ba43c857b6`；日常入口和旧dist保持不变。冻结GUI及外部worker的启动追踪改写user_data_root/logs；managed uv约束参数相对于固定cwd传递；FunASR worker在Windows以Python Unicode IO读SentencePiece protobuf。这3项只处理实证安装阻断，没有修改模型/工程契约。完整14826输入manifest和SenseVoice worker补充SHA弥补历史SourceSHA漏项，不能仅凭历史SourceSHA区分r4/r5。宿主实际安装、升级卸载、核心GUI、SenseVoice/MOSS冷准备已验；用户确认干净VM未验，普通只读安装树全流程仍未验。第三方对应源码/Remotion分发条件和渠道仍阻断对外发布，不触发旧源码式tag/CI流程。详见[完成计划](../exec-plans/active/2026-09-29-windows-release-preparation.md)。

2026-09-29 cue/affix/checks包已提升`dist/2ByteASR`，根启动器SHA E7160C12…9708664未变、实际子进程PID128084路径和Build Identity已确认。SourceSHA `4410a3909ffbeec705c80294190bd714efa1ec6da588e1d7648199e9ed7629de`、EXE SHA `0dc701baf6b2e034f3e1b02305cec1a6cf4c019debe788da7a2d5481934e54f0`；Git c06aa34/dirty（原未提交工作保留），910输入/899原文件/476编译模块/7主题资源零差异。候选55、日常55及重启10、交叉37/28/29/20门通过。旧包完整在`dist/previous-cue-affix-checks-20260929/2ByteASR`；Setup未更新。旧multisource/config runner因启动器先退出而提前读取结果exit1，tmp wrapper等待真实子进程receipt并保留原退出码，不把启动器或早退错误当作产品结论。详见[完成计划](../exec-plans/completed/2026-09-29-cue-target-affix-checks.md)。

2026-09-28 MOSS/QWE/分页包已提升`dist/2ByteASR`，根启动器实际子进程PID120760完成62项验收。SourceSHA `070075948ca91ee37492683c66297c63a23564a422c1a41d2ace7a570894619f`、EXE SHA `332ec033df7872f9edc87102d8ed4c128713bbfe1c90e4dead9df2da6d173589`，906输入/895原文件/473编译模块/7主题资源Build Truth零差异，构建Git99ce499/dirty。旧包完整保留于`dist/previous-moss-cue-paging-20260928/2ByteASR`，根启动器与Setup未改。新`verify_moss_cue_paging.py`等待根启动器的实际子进程回执，不以启动器提前退出充当通过。最终EXE其它防回退37/28/29/20项通过。源码发布卫生仍有既有诊断WAV/旧审计绝对路径两条问题，不宣称全仓库检查全绿。见[完成计划](../exec-plans/completed/2026-09-28-moss-cue-edit-paging.md)。

2026-09-28 通用片段/说话人展示名包现已提升`dist/2ByteASR`，根启动器未改且实际子进程路径已验证。SourceSHA `10160b2d9c5f8777b06668cb4d1877e13ad2f3a79774c1ec99ab35fe0a218edb`，EXE SHA `a50ed96c0c1ada177a46129c33941e9f5b8529aaf50c05a2434a8434149c1027`，903输入/892原文件/472编译模块/7主题资源Build Truth零差异。旧日常目录完整保留于`dist/previous-universal-20260928/2ByteASR`；Setup仍旧版。正常日常入口隔离GUI28/37/29/20/4项分组通过（非独立总覆盖数），目标EXE音频进程1x/2x回采有效。启动器先退出、子进程继续运行，验收必须等待子进程结果，旧runner过早读JSON的返回1在wrapper回执中保留；不得把启动器退出当作GUI验收结束。证据见[完成计划](../exec-plans/active/2026-09-28-universal-tracks-speaker-quality.md)。

2026-09-28 配置/音频保真最终包已提升`dist/2ByteASR`，根`2ByteASR.exe`正常创建该目录真实子进程（启动器自身会先退出，验收等待子进程退出）。SourceSHA `19816ec77e27a5c3462e979b39287b5f6e024a18b5b44d760cea6c3780d4120f`，EXE SHA `2ea747fa0ce6fc2326f630efd1f38825fb38e4ec9b885990fa06942d1f85b715`，900输入/889原文件/471编译模块/7主题资源Build Truth零差异。原日常包完整保存在`tmp/config-audio-fidelity/previous-daily-20260928`。`verify_config_audio_fidelity.py`经正常quick_start/EXE入口、独立Windows desktop和配置/工程副本验收；本地编译`capture_process_loopback.cpp`只捕获目标音频PID子树，不设置设备/静音/音量。此次更新日常onedir，未重做Setup安装包。

2026-09-27 模型首次准备改为 `setup_managed_backend.ps1` → 固定 uv 0.11.7/私有 Python 3.10.19或3.12.13 → `install_managed_backend.py` → 版本化角色环境及原子registry；运行库根为可写user_data_root，不用安装目录或冻结EXE当解释器。80个内置wheels清单记录官方发布SHA，构建/运行均验证，缺失项按约束从官方源补齐。MOSS/FireRed使用锁定随包源码，不依赖用户Git。独立QA安装有ModelQA20260927 AppId/marker，直接启动也隔离TEST_ROOT，关闭默认快捷方式、自启动、旧位置沿用及其他应用关闭。r9已实际安装到宿主和无开发工具Windows11来宾；Build Truth890输入/879原文件/464编译模块零差异，SenseVoice来宾冷准备/推理PASS。此QA包未提升日常。见[ADR0073](../adr/0073-managed-model-preparation-and-bounded-dialogs.md)及[实测档案](../reports/archive/2026-09-27-installer-models-small-screen-qa/README.md)。

2026-09-27日常与Setup历史交付为0.2.6-test.1：EXE `6d94dae4cac0dbc0668a699f00ab15c37d5b1fd8a238edd970196113a16d06a3`，Setup `4935816f0f7d7a2ec5d427354d6c19baff86bd4feb27b145ac5395e0269dd31a`；16262载荷文件逐SHA核对，安装、覆盖升级和卸载实测通过。9月28日日常EXE已被上段产物替代，Setup仍为此旧版本。工程/模型/配置保留，详情见[完成计划](../exec-plans/completed/2026-09-27-project-isolation-daily-setup.md)。

2026-09-27 测试版分发改为 `scripts/build_frozen_setup.ps1 -PayloadDir <已验证冻结目录>` → `installer/2ByteASR-frozen.iss`。只从净化完整包安装，保留 Python GUI/mpv/FFmpeg/Node/Chromium/renderer，模型按需安装；spec 从 DEFAULT_SETTINGS 生成出厂设置并排除 Git、缓存、日志与工程。安装不自动配置模型，当前用户权限；升级保留配置/词库，卸载不递归删除模型/工程/用户配置。`/AUDIT=1` 使用独立卸载标识、不创建快捷方式，供 tmp 安装验收。旧源码式 installer 仅作历史兼容入口，不用于本次测试包。见[ADR0072](../adr/0072-project-pixel-lifetime-and-frozen-setup.md)。

2026-09-27 主题采用/缩放独立候选：标准spec冻结新增`theme_application_ui`、`theme_local_polish`、`theme_usability_audit`，源与编译审计均覆盖。入口`dist/candidate-theme-usability-20260927/2ByteASR/2ByteASR.exe`，EXE SHA `4961d17987175946a13cac697985bda14459cfcee09b5e699570e40acb432eb5`，SourceSHA `e457fdbb4f38891750b83a1e29b110b257bb875a983779eb79e63ca063f13fa0`；873输入/862原文件/461编译模块/1spec/7主题资源Build Truth零差异。最终同一EXE两个真实进程共67项采用、精修、直接缩放、seek、保存重开、播放与720p生产导出通过，媒体全解码。外层交付含修订主题、真实时间更新对照、透明MOV成本对照与关键证据；实际来源是已保存候选的明确本地修订，0新模型调用。独立包未替换根日常入口，详见[完成计划](../exec-plans/completed/2026-09-27-theme-adoption-preview-scale.md)。

2026-09-25 纯字幕/冰川最终独立r3：标准spec包含新增`caption_ice`/`caption_reference_catalog`与`material-caption.md`；后者纳入源指纹。入口`dist/2ByteASR 冰川材质与纯字幕预览 20260925-r3/2ByteASR/2ByteASR.exe`，SourceSHA `83a95d8ea5646f9ed66156ebc9067f6d186ea6b9bd0698c35600c1e0de058fd6`，EXE SHA `383cfbbcda8dad5bb484ea8b8ca422041130d5ac73b5b67f18abf63b74d1cb65`。850输入/839原文件/449编译模块核对差异0，最终新进程身份与源/静态检查一致，57项真实UI及1080p90帧导出全解码通过。metadata生成文件在独立tmp中，入包必须使用规范名`2byteasr_build.json`；带-r3文件名曾导致首个测试进程身份回退，已原字节补正并另起全新进程重验。作品档案目录/6秒和1.5秒动画/旧稿对照随外层交付，未提升日常。首包像素门发现后续普通句缺失，r2/r3修复与等待实际seek就绪过程保留于完成计划；不得把中间55逻辑门作为最终验收。

2026-09-25 持续动效/自救独立候选：仍用标准spec和完整renderer资源，冻结新增caption_living_motion/design_recovery模块；Build Truth检查846输入/447编译模块/835原文件无差异。最终EXE内三条本地HTTP故障恢复路径已完成真实Studio采用、保存重开与生产导出；脚本为verify_living_caption_entry.py，调用来源明确为local-caption-fixture。真实DeepSeek的一次新生成和本地故障验收分列，主题档案与6秒/1.5秒样片随独立交付目录，不写用户配置或日常包。详情见本轮完成计划。

2026-09-25：独立作品/说话人候选r2，EXE SHA `a9621d066bf065487a17218f273aec9799a0aefe4ce029f8afa2cefcde5c3427`，SourceSHA `b54f7d41fc651492d1afb1db9c41e2ab47787682870e643cb859a7a0386fa34b`，825输入/814原文件/437编译模块Build Truth零差异。元数据以固定名`2byteasr_build.json`打包；最终身份下真实本地识别、已生成新稿续用及旧主题兼容性均正常退出。验收脚本等待应用close_ready完成媒体清理，避免提前退出Qt。日常与旧候选不替换。交付目录含摘要/证据索引、主题档案、可编辑示例工程、6秒成片及分层回执。

2026-09-24 本轮候选新增原生Nemotron自举资源：固定uv SHA256、私有managed Python与版本化venv，冻结私有worker从pyd-free workers目录执行。安装器向sys.path追加源码根，避免GUI cp310扩展污染cp312；环境探测把第三方导入输出隔离到stderr，保持stdout单JSON协议。健康已登记环境不重新pip安装，新依赖契约使用新目录，成功后原子登记；attempt证据独立保留。独立中文/空格目录 `dist/2ByteASR 实施候选 20260924/2ByteASR` 的最终SourceSHA为b42759dc…eb048d0b，821/810/434 Build Truth零差异；普通工坊v6从缺失到安装、人声CUDA推理和关闭重开已通过。未提升日常入口；AI两次实际调用均超时，交付摘要明确未完成的生成验收。

2026-09-24 新后端独立候选r2已构建（SourceSHA ec0a246d…66b5b3eb，Build Truth零差异）：新增Nemotron worker原文件随包，`dependencies.lock.json`包含可选nemotron角色的Python3.12、固定Transformers提交和3个权重资源SHA256；安装走独立环境原子修复，不进入标准main环境安装集合。主GUI仅使用现有websockets16.1.1执行原生Spark WSS。source fingerprint纳入Nemotron worker和requirements-main；没有下载/安装Nemotron或提升日常包。最终证据与入口记录于[完成计划](../exec-plans/active/2026-09-24-glossary-budget-asr-backends.md)。

2026-09-24 r5后续候选：`dist/r5-repair-20260924-candidate/2ByteASR`，SourceSHA `1c879497…06beb2`，0.2.5/r5-repair-candidate。spec显式收集certifi；HTTP运行路径以包内CA或显式CA配置解析，不依赖cwd。源码/编译/metadata最终805输入零差异。隔离正常入口 `r5-repair-live` 在最终EXE验证新模型列表、好/坏证书及限额2请求；`normal-ai`另限4请求，修稿0。生产默认不执行这些审计；全程沿用tmp/QSettings/APPDATA隔离，凭据仅经只读应用接口认证。报告明确冻结包未带依赖版本metadata，不把“不可用”冒充版本；Requests/urllib3/certifi版本另以PYZ常量核对。目录外层README只给一个入口，证据/报告单列新稿失败与物理听感未验收，未提升默认包。

2026-09-23 发布阻断候选：仅启动已有本地 Chromium，系统 Chrome 字体参考可缺省，缺所有浏览器明确失败、不自动下载。`resource-boundary.mjs` 纳入 Build Truth。此轮以独立 distpath/workpath/metadata 构建，禁止覆盖日常包/根启动器；固定 `release-blockers` 进程内场景要求 cwd/tmp 工程与隔离配置，不执行任意脚本。候选身份及源码/自动化/冻结/真实桌面四类门见 [修复计划](../exec-plans/active/2026-09-23-release-blocker-fixes.md)。

已构建 `dist/release-blockers-20260923 candidate/2ByteASR`（0.2.5/3b4cc68，SourceSHA bffe036b…991db6a，EXE c9a17ee8…12f0a13）。787输入/776原文件/412编译模块零差异，EXE内15门离屏通过；含空格目录的候选自带渲染工具链实际导出通过。真实桌面与系统Chrome特殊隔离profile复核开放，未提升日常包。

2026-09-23 工坊/播放头/提醒包已按用户“换到日常入口吧”提升至日常 `dist/2ByteASR`：0.2.5 / bc9b98a，保留原构建 channel=workshop-playhead-20260923，独立目录 `dist/workshop-playhead-20260923/2ByteASR` 仍保留。SourceSHA14974506…9ff97；EXE13,192,338 bytes/SHA7fff6357…a9e77b4；780输入、769原文件、409编译模块、1spec、4主题资源安装后 Build Truth 无差异。16,463 文件暂存副本逐项 SHA256 一致后整体换入，旧 0.2.4 整体保留到 `dist/before-workshop-playhead-20260923-2ba8ea4/2ByteASR`；根启动器 SHA e7160c12…8664 不变。原根入口正常启动后，实际子程序身份、42项UI检查、6秒成片完整解码及一次完成提醒通过，压制0.829秒；本轮测试配置/工程均隔离至tmp，所有测试子进程自然退出。证据随独立包外层 `evidence/daily-root` 保留。完整onedir不得拆分。见[完成计划](../exec-plans/completed/2026-09-23-workshop-playhead-completion.md)。

2026-09-22 日常提升：用户明确要求“改好后接入到日常入口”，0.2.4/2ba8ea4在独立目录构建并验证后整体换入 `dist/2ByteASR`，旧0.2.0完整移动至 `dist/before-local-cover-fonts-20260922-888d610/2ByteASR`。根启动器字节不变，沙箱外根入口实际子程序的offscreen字体自检通过；沙箱内启动器未返回的单次试验单列记录，不当作成功。安装后Build Truth零差异，23份字体/模板资源匹配。SourceSHA3f9a022d…808ff0，EXE SHA7530d72e…3d9aeb；不包含完整GIMP。未终止用户既有进程或改配置/工程，实际屏幕交互未新增验收。以下均为历史。

2026-09-22 最新：0.2.3 / 3fec45e 本地封面候选位于 `dist/local-cover-20260922/2ByteASR`，渠道 local-cover-candidate。封面入口仅用 Qt，本地模板模块随主包；历史桥接源码/资源保留但无产品启动入口，继续不捆绑完整 GIMP。静态 Build Truth 无差异，21 项封面素材/字体/模块资源哈希一致，新模块已编译；根启动器及日常 0.2.0/888d610 的 EXE/metadata 哈希未变。SourceSHA 548706eb…ad1b4d；实际候选图形入口未运行，仅定向 offscreen 检查。见 [ADR0053](../adr/0053-local-only-cover-templates.md)。以下均为历史包说明。

2026-09-22：主 spec 不再纳入 `tools/gimp-3.2.6`。桥接插件、`assets/gimp/cover-sessionrc`、应用字体、XCF/PSD 模板仍随主包；工作区配置纳入构建指纹。GIMP 由用户自行安装/选择，现有仓库测试部署保留。0.2.2 独立候选输出到 `dist/gimp-optional-20260922/2ByteASR`，不得通过构建或后续脚本覆盖根日常 `dist/2ByteASR`。实际图形未在本轮验收，静态 Build Truth 与定向无界面检查分开记录。见 [ADR0052](../adr/0052-optional-gimp-cover-runtime.md)。

该候选实际构建为 d904a71，SourceSHA ef6b3e72…e2fc63，静态 Build Truth 无差异，桥接/工作区/字体/模板15资源哈希一致，未包含完整 GIMP。根启动器、旧日常 EXE 与 metadata 的前后哈希相同。构建渠道 gimp-optional-candidate；dirty 仅既存 .v2c/，不是待提交生产代码。

2026-09-21 GIMP 候选 **bdb2560 / 0.2.1** 已构建并运行，位置 `dist/gimp-candidate-r7/2ByteASR`，尚未提升日常 `dist/2ByteASR`（仍888d610）。固定官方 GIMP3.2.6 x64 及自带 Python/GI 随 `tools/gimp-3.2.6` 部署；专用 profile/字体/插件位于封面工作区，不写个人 GIMP 设置或系统字体。`scripts/deploy_gimp_runtime.py` 校验官方安装器/源码后提取；来源、原许可、桥接 GPL 源码、GIMP 对应源归档与逐文件清单保留。此为同机部署，不声称已完成公共第三方重打包分发的全部依赖源码合规。

候选 spec 排除只被旧 Photopea 使用的 QtWebEngine Core/Widgets/Quick；既有字幕 Remotion/Chromium 保留。旧 Photopea 源码仅作历史兼容参考，不是新默认或在线转换路径。SourceSHA `d2e9ff45…534c03c`，763输入/752原文件/404编译模块与包一致。候选总计约2.282GB；旧回退包约2.069GB，不能宣称迁移后更轻。完整888d610回退位于 `dist/before-cover-gimp-20260921-888d610/2ByteASR`。用户停止后续验收；自动审批拒绝生产切换，保留候选和原入口。详细版本、验收边界及材料见 [GIMP说明](../integrations/GIMP_COVER.md)。

2026-09-21 封面第二轮已交付888d610：新增 Qt WebEngine 官方 Photopea 运行时、`third_party/cover-psd.cjs`（固定 ag-psd 31.0.2，相关许可证随包）和 `assets/cover-templates` 两份自包含 PSD/缩略图。Node 继续复用应用自带版本，无在线 npm 安装和原生 canvas 依赖。封面 PSD bundle、许可证及模板均纳入 Build Truth 源指纹；官方网页仍需联网，不把打包 WebEngine 解释成 Photopea 离线化。

实际日常包747输入/736原文件/398编译模块/1spec/4主题资源零差异，SourceSHA f2d16da7a9c8b7d8ec5de8b37f622011b987ce401b7b3e61cf9b100d8bc406a9；EXE13,169,386B/SHA ce517c6a7bf360d2124acdb980f61c7476c6a4004f770961b1f44ee6af81a56b。整包19,039文件/2,069,074,329B，旧e555197完整保存在dist/before-cover-photopea-20260921-e555197/2ByteASR；根启动器未改且实际子进程恢复/模板/导出通过。Photopea联网、缺字体与PSD兼容范围随交付说明保留。

**2026-09-21 当前日常包e555197**：本轮沿用最新437977d封面/隔离功能，新增真实时间材质节奏与主题事件指导20260921.3。独立staged构建后核验727输入/716原文件/391嵌入模块/1spec/4资源零差异；SourceSHA b84289f0d2c2ccd269cade186cd6d3588f8d457970a7130ff061ef1f25d2fc73，EXE13,110,208B/SHA ce06107c230e4e8c68a5feffd7f551acc3691be7fe9a52511eb8bd04e310c513。日常根入口实际子进程分别通过CRT6s/木刻1.5s各23门并完成导出。原437977d完整包在dist/before-theme-event-20260921-437977d，根启动器哈希未改；中间a55a4f6在before-theme-event-final-20260921-a55a4f6。源码dirty只有既存.v2c未跟踪，不含入包。作品及证据见dist/ai-theme-event-delivery-20260921，模型两次截断与实时起播交接边界必须随报告保留，不称生成稳定或播放零时延。

2026-09-21封面包沿用单一onedir规格，`cover_*`/`theme_visual_bounds` 与所有原始Python随包，静态编辑使用既有Qt/Pillow/字体资源，无额外模型运行时。构建候选使用独立dist/work路径；验证实际EXE后才将完整旧包移入回退目录并提升日常 `dist/2ByteASR`。根启动器不需修改。`TWOBYTEASR_TEST_ROOT` 在包首次导入即安装，正常根启动器保留该绝对路径，保证冻结验收不写用户QSettings及配置；普通启动不设置此变量。

**2026-09-21 历史日常包：fb88d10**。字面材质指导20260921.2与完整主体长短动效图证据进入实际日常包；SourceSHA `c36f065fc91da21b8faa2b70959c088e9a990b482783b95709755fa2f68187c8`，EXE13,046,293B/SHA `bc2ee2451e338adeeed6e35e1e8ef45d683eff984e17a2e9b141f5ad232d1560`。715输入/704原文件/382模块/1spec/4资源Build Truth零差异。独立staged构建，关闭实例检查后整目录保留99e4810至`dist/before-material-detail-20260921-99e4810`，根启动器不变。CRT v3/木刻v5是明确人工精修档案；最终根入口分别完成23项导入验证、采用、完整播放、存库/存工程、新进程重开/播放与实际成片，无新增模型生成请求或用户配置改动。交付`dist/ai-material-delivery-20260921`，包含旧/当前/精修正常速度长短对照与来源/规范化hash映射；源JSON与导入规范化hash分别记录。

**2026-09-21 前轮日常包：99e4810（已替换，历史记录）**。主题框体/认可动作保护与重开时钟修复已进入 `dist/2ByteASR`，根启动器不变。SourceSHA `beb0e296b9e46c167cf40454b30db65ccfc911a42dff25c3cf4858f62c1f958e`，EXE 13,042,206B / SHA `e80e2ca9d5e3f4cd73f2b215288865986ced1a230f6c6e5fb77da833260dae7f`。714输入、703原文件、381嵌入模块、1spec、4资源 Build Truth 零差异。安装后16391文件清单无缺失或改动，额外项仅启动日志与实际导出产生的两个webpack缓存；dirty仅既有.v2c。回退目录 `dist/before-framed-theme-20260921-ceb71a4` 及 `dist/before-framed-reopen-20260921-9c991c5`。实际生成生产者是9c991c5（新纸牌三稿均有框但美术/裁切拒绝）；99e4810仅追加时钟修复与审计诊断，真实采用/播放/保存重开/短片导出分列验证，不伪称最终包重新生成成功。作品、来源、完整长短动画与独立记录见 `dist/ai-framed-delivery-20260921`。

**2026-09-21上一轮日常包（已被本轮替代）**：生产`ceb71a442c42c7306b9221ae92862ac8e33a3839`，SourceSHA`e4add02a0ce70464df26c95a80500704413971fa69d5d4ab616f12398d80127e`；EXE13,036,174B/SHA`ff5ffea793bfc672e0d4df9fd73261815dca814d1a280f046036651a8fa14504`。沿用spec独立staged构建后保留旧整包换入，根启动器未改；713输入/702原文件/380嵌入模块/1spec/4资源安装后核对零差异。dirty=true仅既有.v2c。COLLECT对照16391实际文件零缺失零改动，2个启动日志+2个webpack缓存作为验收产生项留在最终manifest。回退`dist/before-ai-art-20260921-a59d5e6`与`dist/before-ai-art-final-20260921-0c77a4c`。最终包根入口实际全新DeepSeek生成/预览/采用/播放/保存；同包重开后真实9秒导出及独立mpv画面有证据，两个旧审计辅助错误、一次准备遮罩和美术质量限制单列，不能称全部通过。详见[本轮活动计划](../exec-plans/active/2026-09-20-ai-typography-art-direction.md)。下面有日期条目为历史包记录。

2026-09-20本轮日常包：`dist/2ByteASR/2ByteASR.exe`生产4c107c5，SourceSHA f9bfa234…73752b8e，13,013,823B，707输入/696原文件/377嵌入模块/1spec/4资源核对零差异。原启动器SHA未变且实际子进程确认此身份；旧935b15a整包保留在`dist/before-single-track-4c107c5/2ByteASR`。metadata dirty=true仅构建前既有未跟踪`.v2c/`。冻结连续51门、真实12秒阿里识别及同进程6门、根入口重启3门分列；封包后依据COLLECT清单移出93个本次生成的日志/pyc至tmp证据目录。详见[完成计划](../exec-plans/completed/2026-09-20-single-track-cut-range-frame.md)。

2026-09-20：快速分离的 `speaker_embed_worker.py` 同时纳入构建指纹、根目录原文件与 `workers/` 隔离副本；运行优先选择 workers 副本。交付 a64db1e 的688输入/677原文件/363嵌入模块核对通过，日常启动器对子进程身份单独验证。

**2026-09-20 · 时间轴识别与完成页日常包**：`dist/2ByteASR/2ByteASR.exe` 已更新，生产提交 `7ae24c038ef7f9a155d383376e062a23defb6c82`，dirty=false，674 个固定输入，SourceSHA `86808bfea2e8340f48060e636041b470c9b39536efd787b1962e4851e002a2ae`。EXE 12,905,000 字节，SHA256 `51ea7522c182b758bbd8afdd7c6b399caa8f231383a6306ecbb410d12609c4ee`；Build Truth 663 原文件 / 355 编译模块 / 1 spec / 4 主题资源零差异。根目录 `2ByteASR.exe` 实际启动后，子进程自报 packaged=true、相同提交和 SourceSHA、executable_path 指向本包；100% 的播放/拖入/完成页/直接导出通过。日常启动器会把 cwd 切到包目录，因此该次隔离验收证据位于 `dist/2ByteASR/tmp/timeline-daily-entry/`，用户配置与原工程未写入；直接包验收放仓库 tmp。上一日常包完整保留于 `dist/before-timeline-20260920/2ByteASR/`。真实模型全流程由源码入口执行，冻结 UI 回放其实际 QueueResult，不将该回放声称为 EXE 中又一次付费识别。三缩放最终状态与未完性能/人工门见 [本轮计划](../exec-plans/active/2026-09-19-timeline-recognition-speakers-delivery.md)。

**2026-09-18 · 三问题轮默认包重建入位**：staged 流程 205s（.venv-main/PyInstaller 6.22.2，dist-staging → swap）。`dist/2ByteASR/2ByteASR.exe` 生产 `a1c3577e865175b1bc0c932c9ee3e7bf3bfecae7`（**工作区全净，dirty=false**）/ SourceSHA `48f9169115dbd2664af752028637f46f408b6d542ef079507710b27f48e27d48`，644 输入；Build Truth 632 原文件/335 编译模块/1 spec/4 主题资源零差异（`tmp/flv-build-20260918/build-truth/`）。EXE 12,622,004 bytes / SHA256 `98168290c42962c41ae13673b692771f7f9399897b348bfe94babb59708a1cb7`，包 16,297 文件 / 1,624,435,970 字节。冻结验收升级为**带洞 FLV 全链**：合成 3min 单洞（150s 处 2s 联合洞）工程 → 冻结形态内 remux(MP4)→AVSyncCheck→continuous proxy（`continuous_proxy_ready` 1.2s，产物逐字节在缓存）→渐进波形（coarse/outline/partial/full）→无残留 ffmpeg→优雅退出，staged 与默认路径两跑全绿；`StudioPlaybackSource` 换绑 trace 在首个 transport tick（播放/seek）出现，暂停空转无 tick 属预期。`verify_flv_frozen_smoke` 波形完成阈值改为按工程时长推导（旧 700s 硬编码只适配 12min 模板）。旧默认包 68a328f 备份 `dist-prev-68a328f-prebuild`（16,298 文件）。

**2026-09-17 · FLV 优化副本轮默认包重建入位**：正式 staged 流程（`.venv-main`/PyInstaller 6.22.2，188 秒，`--distpath dist-staging` → `swap_staged_build.ps1`）。`dist/2ByteASR/2ByteASR.exe` 生产 `68a328f6850e62ced3a52ed8bf33251cd1b342a0` / SourceSHA `4d06643778090692edcb0a2880552b0bee0f57c741a886aa880d5984b17aed9a`，642 输入；Build Truth 630 原文件/334 编译模块/1 spec/4 主题资源零差异（`tmp/flv-build-20260917/build-truth/`），dirty=true 仅既有用户 README 修改。EXE 12,602,659 bytes / SHA256 `5ab0597a061d979209f25d0617763d05f96c90042a5a916e39fda4fa2fad663d`，包 16,295 文件/1,624,350,296 字节，ffmpeg/mpv/renderer 资产齐。冻结验收 `scripts/verify_flv_frozen_smoke.py` 三跑（staged×2+默认路径，argv 开 12min FLV 工程、LOCALAPPDATA/APPDATA 隔离）：包内 remux 0.53–0.58s（h264+aac→MP4）、全量波形 1.42–1.47s、trace 事件在 `studio-open.log`、无残留 ffmpeg、优雅退出；该脚本运行会让包目录重生 `2byteasr-startup.log/2byteasr_settings.json`（应用既有 cwd 行为，旧包同有），交付前已清回构建原貌。旧默认包 8cd1730 备份 `dist-prev-8cd1730-prebuild`（16658 文件，EXE SHA `a5ea8c7d9832…`）。注意：Git Bash 下 robocopy 参数被吞（备份出空目录），整包复制用 Python `shutil.copytree` 重做；Build Truth 需 `.venv-main`（含 PyInstaller）。

**2026-09-16 · 识别与设计独立包**：`dist/recognition-design-20260916-r1/2ByteASR/2ByteASR.exe`，0.2.0 / 生产0108cca99a10e253d3bc09c5b08eb81b9450a60a / 渠道recognition-design-acceptance。SourceSHA `464d95a79f8c2bbc9e4486820060b4d719fd90c6cd9963977726d4bd1251c690`；EXE12,589,453字节，SHA `c2bc3c78b194a444090e2e9729949682c9f8434de5377d5b837603fd2bd167bb`。640构建输入、628原文件/334模块/1spec/4主题资源一致。dirty仅用户原有历史README，默认入口未改。最终EXE1127条恢复编辑保存重开播放及普通按钮两主题新生成通过技术检查；定向重做A已应用保存重开及真实视频导出，视觉自检非用户确认。随包恢复工程、新作示例/九秒媒体、主题HTML、六秒成片、图文验收与SHA清单；整目录交付。短输入稳定性/API实际重叠/Grok实际外部取消与缺稿恢复保持未验，继承stage9旧模拟契约自检失败保留。详见[完成计划](../exec-plans/active/2026-09-16-recognition-delivery-and-design-workflow.md)。

**2026-09-16 · AI质量r5独立完整包**：`dist/user-acceptance-20260916-r5/2ByteASR/2ByteASR.exe`，0.2.0，生产75399bcc2a02d67cb738c4a036d71eb598ceb9cd，SourceSHA `efeb82ce9516259ab285b6056204fa5083ed87517f1d3e68c3da9d5596944401`。619固定输入、607原文件/322模块/1spec/4主题资源Build Truth零差异；EXE 12,541,629 bytes / SHA256 `187dbea65137137f040c7f549da76ae6c037482d21aafee1aa57cd2d203706f5`。独立dist/work构建85.651秒，dirty仅既有用户README。metadata渠道字段仍stable，不代表提升默认包。r4初次流程成功后发现长句宽度遗漏，已在r5修复重建并真实新生成（f1ce…）完成41+7项保存重开导出；不复用旧响应。随包README、Build Truth、全量比较、有限关键帧与3秒样片，默认包/启动器/用户配置不变。详见[完成计划](../exec-plans/completed/2026-09-16-ai-design-quality-and-reliability.md)。

**2026-09-16 · r3反馈修复独立包**：`dist/user-acceptance-20260916-r3/2ByteASR/2ByteASR.exe`，生产提交`eff720b45085a9513c4cede30a12ee2fbb6342fe` / SourceSHA `b615b5c372bc6077c3c77d42999810b3da28a18bc24c4658b19b70ae37f4a757`，607固定输入；595原文件/317编译模块/1spec/4主题资源Build Truth零差异。EXE12,520,328字节，SHA256 `cd676a783c9b0bc9d37ed148fe37d0f2054dfc94bbd2d69371f9854777c2e204`，复用现有环境独立构建110.140秒。metadata dirty=true仅原有用户文档修改；cac223b/f887c1e中间构建作废。完整onedir、README、verification一并保留，默认入口及r2未变。

最终eff720b进程实际点击新生成、离线片段菜单真实文件框、最后片段删除成对空行及撤销均已走通；正常UI27+4项、11组PCM、三/四字幕及4秒导出通过。新请求`40930336a41d469db7a8b5cbf0d917c7`的三稿15图被Astra全部拒绝，AI应用保存重开闭环未过；不得把新请求有返回表述成AI全功能验收通过。24文件最新复测汇总321通过，历史短cue/严格性能门未改。身份与证据见[本轮计划](../exec-plans/completed/2026-09-16-r3-user-feedback.md)。

**2026-09-16 · 用户故障独立包**：`dist/user-acceptance-20260916-r2/2ByteASR/2ByteASR.exe`，版本0.2.0，渠道`user-acceptance-20260916-r2`；生产提交`39f5249e122446d75411c6a293dfa09529ddb89e` / SourceSHA `50c4b73be4eb3ed49764271492535a3a7d6a64b103c446c0d1dc2dacc2247e94`，604输入。48文件390项相关回归通过后固定输入构建；最终包592原文件/315编译模块/1spec/4主题资源Build Truth零差异。EXE 12,507,087字节、SHA256 `160d231c1fb08581b5bf70a1880744f07ec615025a3fcebe8012faace5d75a5c`；完整目录16,278文件 / 1,460,185,637字节。构建metadata的dirty=true来自原有用户文档修改，不是未固定的生产源码。

复用现有`.venv-main`和本轮构建缓存，r2构建87.045秒；`TWOBYTEASR_BUILD_METADATA`指向的文件须命名为`2byteasr_build.json`，spec按basename复制，应用只读取该固定名字。首次误用带r2后缀名称已在首次Build Truth暴露，修正为同份metadata后才执行最终`package-*-final`验收，不把此前中止运行计为通过。各独立正常UI实例记录packaged/提交/SourceSHA，配置及单实例命名空间隔离到tmp，避免转交旧应用。

包内六门通过：三/四轨实际字幕、脱机/重链接、真实PCM Solo混音、焦点Delete与撤销重开、真实AI草稿继续应用保存、三轨实际导出。AI额外冷启动观察15秒确认完整HTML接管，最初近似LIVE预览另列限制。严格50ms连续字幕与性能四门仍失败，按用户明确授权交付独立包；默认启动器/默认包/9月15日旧验收包均保持，不push。完整onedir必须整目录保留；外层README与verification清单随包提供，详细证据见9月16日completed plan。

**2026-09-15 · 用户追加授权的独立验收包**：`dist/cli-acceptance-20260915/2ByteASR/2ByteASR.exe`，e63252812c0724c4e4a435f1106eafb53c6b0fbd / SourceSHA `f4207a1c16a207df89bf1efbad670ca75da2c3f3dbfc1752a82bb64ee755c58a`（597输入）。现有spec独立dist/work/cache构建107.105秒；585原文件/309编译模块/1spec/4主题资源Build Truth零差异。EXE 12,449,874字节，SHA `eb256d0a134fbd5add78f702d28ac2c502d36267a7191e0489d3c81738a68fd3`。包内正常UI6批96条、保存新进程重开通过，新增模型调用0；字幕离线15门及删除构建缓存后复验通过。ASR旧离线夹具缺checked_ids导致模拟次数断言失败，源/包一致，见KNOWN_ISSUES。此包按用户新指令提供人工验收，短cue/重叠/严格播放/AI旧门仍未通过；随包验收说明明确列出，默认包不提升。完整onedir必须整目录保留。

**2026-09-15 · 桌面入口与完整包**：正式根 `2ByteASR.exe` 转交默认完整 `dist/2ByteASR`，本轮最终包8cd1730，SourceSHA `10e750e46b296a0f9546a30972d04d66cb06664ffb6d727430b26f0eb37bb110`，597构建输入/585原文件/309编译模块，Build Truth零差异。新增轻量CLI、现有single-instance多文件转交及统一异步媒体入口；23项相关测试通过。此包包含构建时其他并行任务代码，**不代表旧字幕/播放/AI严格门已通过**。默认旧包和启动器可从 `tmp/windows-file-workflow/default-backup/` 恢复。原生DOpus Everything Local/Global已验证范围；Listary动作配置已保存，实际菜单点击受桌面工具接口限制，计划仍active。详见 [Windows工作流](../integrations/windows-file-workflow.md)、ADR0034和活动计划。

**2026-09-12 MotionSpec/选框独立包**：`dist/motion-selection-20260912-r1/2ByteASR/2ByteASR.exe`，构建6333101，SourceSHA `0908e32bc15144b0e3f7e6009305a6a373283fa94b0699a1f54fa3e1319eacae`，575输入/563原文件/296编译模块/4主题资源Build Truth零差异。新dist/work/cache构建86.723秒；EXE12,364,332bytes，SHA256 `ac782e40ba8c6323bfb7fab71a126f4119fc50a691aa9cff5638b72930302c76`。mpv通过sub-fonts-dir使用包内同份字体，新测量和审计模块已编入。包内四DPI代表矩阵256门、全屏装饰18门通过；离线自检12过1败（2343.06px长句超过1814px，源码和旧包同失败），不能称全绿。三路/取消/完整清单最终证据见[交接](../reports/archive/2026-09-12-motion-selection/README.md)。默认入口、旧包和用户修改保持；独立包必须整目录交付。

**2026-09-12 名称/播放头/receipt 独立包，部分严格门未通过**：`dist/name-playhead-receipt-20260912-r1/2ByteASR/2ByteASR.exe`，9683056，SourceSHA `be435c60a9d3b5ae9c7c637956629c71bc21a271e02a3ef61d58bba21c483bdd`。570 输入、558 原文件、293 编译模块与 4 项主题资源核对零差异；完整 PyInstaller onedir 从当前代码构建，保留 Node、浏览器、字体、FFmpeg/mpv 等资源。EXE 12,348,697 bytes，SHA256 `f0265a0f1612bda6b61056162f7e3fe1dac482fd6fdc3920e06e2bc56b8ee43d`。构建216.722秒；包内三DPI完成页、三条导出/独立完整解码、P6.2及正常取消通过，普通/静态相对r6耗时−2.33%/+2.75%，均在10%门内。实际六场景及1000段性能未全过；真实AI三稿15帧技术通过但视觉拒绝，未走应用/保存/重开。默认根启动器/默认包/用户修改的上轮README保留；不能只复制EXE。逐文件清单、SHA及失败门见[本轮交付](../reports/archive/2026-09-12-name-playhead-receipt/README.md)。

**2026-09-12 独立回归包**：`dist/cli-playhead-html-20260912-r6/2ByteASR/2ByteASR.exe`，22dce5c，SourceSHA`f8eab2f40831e90c2d3e54aa5c7ddd19d8a74222698efe594b8e9844b342e274`；557输入/545原文件/284编译模块/4资源Build Truth无差异，真实CLI、三条完整压制与完成页复验。严格性能/相位/视频PTS限制见[交付](../reports/archive/2026-09-12-cli-playhead-html/README.md)，不能称全部验收。r1–r5保留为中间包，r5的HTML提前退场判定已撤销。默认入口仍99df3e1，完整onedir不可拆分。

2026-09-12新增HTML批处理入口`renderer/render-overlays.mjs`及字体兼容层`renderer/export-browser.mjs`，均纳入Build Truth源指纹；完整renderer目录必须包含随包Chrome Headless Shell。`--caption-cli-audit <cwd/tmp目录>`在GUI前运行一次真实Codex合成字幕生成并记录包内身份，不访问私人字幕。正常入口的preset-export接受html夹具，先验预设再打开HTML工程执行完整压制与完成页截图；所有配置隔离在本轮tmp。该入口不改变分发默认目标，独立包仍须整目录保留。

**2026-09-11 预设/导出独立修复包**：`dist/preset-export-release-20260911/2ByteASR/2ByteASR.exe`对应c482ab2，SourceSHA43b30f04bf04782caf81b580c14c30b3765ce6cc44624b10836d8102e0581f80。548构建输入、536原文件、277编译模块与4额外主题资源核对零差异；正常Studio入口真实57.55秒普通/静态高级/HTML全片均通过。字体需同时随Qt和renderer/public/fonts提供，独立FFmpeg显式fontsdir不能依赖Qt注册。根默认包仍99df3e1，完整onedir目录不能只复制EXE。详见[实测交付](../reports/archive/2026-09-11-preset-export/README.md)。

**2026-09-11 当前默认入口**：根目录 `2ByteASR.exe` 是 C# 启动器，优先启动完整 `dist/2ByteASR/2ByteASR.exe`，并将子进程工作目录设为该包目录。用户已明确授权将 `caption-object-motion-20260911` 独立包提升为默认包；当前运行 99df3e1，主 EXE 12,241,924 字节，SHA256=`fa02b3b91a6e21dc623f0acadbff0b58960cef1feb3df47bda656637c0f80d60`，SourceSHA=`6300cf30ea5491fd06dc940722bb1c7f617beae7d91a488cefe779b61aa43b6e`。16,225 文件完整复制及逐文件哈希相同；默认路径 Build Truth、根入口离线 13 门及三稿真实 Studio 导入短播通过。旧默认 8f242df 与根启动器备份在 `tmp/default-exe-20260911/`。启动器不能代替 onedir 资源，移动分发仍需保留完整目录结构。下面有日期的独立包记录为历史交付，不代表当前默认版本。

2026-09-10四回归轮最新独立包为`dist/studio-four-regressions-20260910/2ByteASR/2ByteASR.exe`，运行c082108，12,177,582字节，SHA256=`b3fe309956570d2348f437f94900fe5c4ff1bb61b1760f7d28f7a514ad351bde`，SourceSHA=`eaa7c40211a0762b63ecc9c3b090332736e16e6db3831e60552511c321d2ce2f`。仅一次174.416秒构建，509输入/497原文件/259归档模块一致；包内离线自检0请求，正常入口187门通过，最长场景0.828秒静音，新增7.8秒播放硬保护。当前源码与旧默认dist/2ByteASR的8f242df不可混称；不覆盖旧目录，具体运行身份来自新EXE进程内自检与Build Truth。

2026-09-10人工确认追加的唯一独立A验收包为`dist/confirmed-speakers-20260910/2ByteASR/2ByteASR.exe`，运行a037af4，12,158,938字节，SHA256=`23f1f78fd84164f7d66dd42cd790637da3f032ce57d84f43a68fc842d088c21a`。89.839秒构建，505输入/493原始文件/258归档模块与源码一致，包内无网络Stage9自检及正常入口183项通过。此包包含内嵌快捷键与人工S03恢复，后续V3静态设计源码单独提交，不构建第二包。旧包未覆盖。

2026-09-10说话人恢复轮仅构建一次`dist/speaker-recovery-20260910/2ByteASR/2ByteASR.exe`（c5f1470）。Build Truth对该提交504输入/492原文件/258归档模块零差异，Stage9离线自检通过；正常入口105门通过不等于像素验收全过，随后确认其窄工具栏重叠。最终源码90ae0de已修正，受用户一次构建上限约束未重建，故该包不是最终HEAD全匹配交付。新`TWOBYTEASR_ACCEPTANCE_SCENARIO=speaker-workflow`沿用tmp/配置隔离守卫，经正常主窗口验证本地工具和静音短倍率状态；不会运行ASR或外部Provider。

2026-09-10新增`--asr-provider-self-test <cwd/tmp目录>`固定入口：在GUI、音视频和用户配置迁移之前运行包内离线ASR快照/缓存夹具，网络及CLI被禁用。结果写`result.json`，含包内BuildIdentity、Stage8/9实际适配器身份和cache复用。只验证本轮ASR修复，不代替完整ASR或真人验收。

> 深入安装器、冻结运行时、模型下载、环境修复时读本文。

## 分发形态（三选一，行为一致）

| 形态 | 体积量级 | 模型 | 启动路径 |
|---|---|---|---|
| Setup | ~1 GB | 否（配置窗口按需下载） | 安装到用户目录，快捷方式 |
| Lite | ~1.2 GB | 否 | 解压后 `setup_2byteasr.bat`，依赖可离线装，模型走国内镜像 |
| Portable | ~10 GB | 是 | 解压即用 |

## 关键脚本与模块

2026-09-08当前独立人工测试包为 `dist/studio-reliability-20260908-r3/2ByteASR/`（runtime `ad3dc5c97b1fbac51bdc57bc28b12484f7685e12`，442源码输入），使用独立work/dist目录保留旧包。EXE为9,533,249字节，SHA256=`6c6a8294f5faf465d13ee1843f78d1d18dceb5c0c80a5c380738e848f05b78d3`；source SHA256=`11fd6e76d97dd9ba931e9f97f6920dca277068f88881d4dfe91b4d388e6444e9`。这是含配套运行库的onedir包，不能只复制EXE。

`scripts/verify_studio_build_truth.py`对比430原始文件、226个PYZ/CArchive模块递归code object（忽略机器路径）、1个构建spec，以及2个Balatro资源，均一致；包内metadata与实际EXE进程BuildIdentity/source hash相同。原始与归档模块对比存在重叠，不把二者相加冒充输入总数。当前source指纹不含所有普通assets，完整发布仍需资源清单门。固定`--studio-audio-worker`从同一冻结EXE启动隐藏单音频端点，入口先于GUI/配置/认证初始化。冻结reliability129、feedback27（含五种实际成片音频图）、providers23、live-edit102、web-clock9功能检查通过；数值门与人工gate见PROJECT_STATE和[本轮报告](../reports/archive/2026-09-studio-startup-audio-login.md)。

- `scripts/bootstrap_install.ps1` — 首装/修复主流程；`environment-lock.ps1` 锁定 Python 依赖版本；
  `repair_environment*.ps1` 配置或修复两套 GPU 环境（主流程 + MOSS）。
- `scripts/build_launcher.ps1` / `launcher/2ByteASRLauncher.cs` — C# 启动器（安装期引导、断点续装）。
- `scripts/build_desktop_exe.ps1` + `packaging/` — PyInstaller 冻结；产物 `dist/2ByteASR/`（扁平布局，
  含 PySide6、内置 Python 3.10 运行时、`renderer/` Remotion 资产、`2byteasr_build.json` 构建指纹）。
- `twobyteasr/diagnostics/build_identity.py` — 构建 ID；与根四文件横幅互验（详见 recognition.md 的 schema 契约节）。
- `twobyteasr/local_models/model_storage.py` / `repository_download.py` / `download_sources.py` — 模型存储与下载源
  （专项候选 AUTO 使用兼容的 ModelScope / HF 官方顺序回退，HF 镜像仅显式选择；分片断点续传、可信 SHA-256 校验和安装事务。旧日常策略以其构建为准）。
- `twobyteasr/environment*.py`（probe/repair）+ `hardware.py` — 运行时环境探测与自修复
  （torch/cu 版本与 NVIDIA 驱动匹配检测等）。
- `twobyteasr/app/updater.py` — 应用内小型增量更新（代码/UI；不携带大体积 torch wheels）。
- API 密钥：Windows DPAPI 加密存储，绝不明文落盘、绝不入库（`.gitignore` 已封堵 secrets/密钥模式）。

## 运行时目录契约（`runtime_paths.json`，用户级）

```text
install_root   = dist/2ByteASR（冻结应用，开发机即此路径）
user_data_root = %LOCALAPPDATA%\2ByteASR（settings、Projects、SubtitleStudio、logs、cache、tmp）
model_root     = 开发机仓库内 models/（persisted；新安装在 <程序文件夹>\models，老安装沿用已登记位置）
runtime_root   = 运行环境：新安装 <程序文件夹>\runtimes；老安装与源码运行 %LOCALAPPDATA%\2ByteASR\runtimes；用户移动后为所选文件夹\runtimes（2026-10-17）
```

`reports/`（仓库根）与 `%LOCALAPPDATA%\2ByteASR\Projects` 是**用户任务数据**，治理/清理任务一律不碰。

## 打包验收模式（P9A 起固化）

- 2026-09-08人工反馈新增`feedback`固定验收场景，覆盖主题窗口刷新、真实适配/G操作、逐轨增益存储与成片、多轨首尾PCM和传输生命周期。由`verify_theme_track_playback_headed.py --exe ...`设置隔离环境；首次向导跳过与自动打开fixture只作用于验收子进程。
- 本轮独立包目录`dist/feedback-20260908/2ByteASR/`，旧pipeline与原包保留。仍以`2byteasr_build.json`和冻结进程内BuildIdentity核对420个源码文件指纹；不要用源码窗口结果代替包内结果。

- 2026-09-08新增固定`pipeline`验收场景，检查三轨进程解码、主时钟seek确认、性能页排版/复制、恢复图和实际成片/关停回收。继承现有临时目录与设置隔离守卫，普通启动不触发。
- 旧EXE占用时使用独立dist/work构建，不直接清理原包。本轮新包独立位于`dist/2ByteASR-pipeline/`；install_root仍由实际可执行文件位置确定。构建元数据必须名为`2byteasr_build.json`，自定义临时路径不得改变最终文件名；以EXE进程内身份与源码SHA互验。

- 打包后的问题必须在**打包 EXE 内**验证（frozen 识别有五层阻断链：DLL 冲突、ffprobe 探测、依赖门等，
  开发环境复现不了）。方式：EXE 进程内审计模块（`twobyteasr/p9a_r*_packaged_audit.py` 等）+
  EXE argv 自动开跑（带参启动直接执行指定流程，无 GUI 阻塞）。
- 历史教训：frozen 环境里 Qwen finally-torch 吞结果、路径断裂（editable 安装路径）等只存在于打包形态。
- UI/V2 可用 `studio_acceptance_audit.py` 进入正常 `QApplication.exec` 内审计。
  仅显式设置 `TWOBYTEASR_ACCEPTANCE_DIR` 时启用；输出必须位于 `cwd/tmp`，启动工程副本、
  APPDATA 和 LOCALAPPDATA 必须位于此次输出目录。启动前重定向 QSettings 与应用设置，普通启动无此行为。
  保存冷首帧/双向seek/暂停恢复/入场的PTS与音频时钟差、不同帧和实际mpv提交率，以及原生/真屏/UI截图。
- 字体资产随主包包含思源黑体 `SourceHanSansSC-Medium.otf` 和 `SourceHanSansSC-Heavy.otf`；
  正文与普通控件默认Medium，标题及主要动作Heavy，启动时注册真实字面，不依赖系统安装。

## 已知技术债

- `p64/p73b/p74*/p8*/p9a_*` 共 15 个阶段审计模块驻留 `twobyteasr/` 包内（当年为打包验收内嵌），
  应逐步收敛到单一审计框架或移入 scripts。见 `docs/KNOWN_ISSUES.md`。
- `dist-r7/`、`dist-r7b/` 是历史构建快照（已 gitignore，物理保留供对照）。

2026-09-24独立工作流r5：`dist/workflow-feedback-20260924 candidate-r5/2ByteASR` 是完整onedir目录，未替换默认包/根启动器/r3/r4。HEAD `4d142e08…63f7`，按用户要求不提交，dirty=true；SourceSHA `2f2f60bb…11f77a`，EXE SHA `b9b34c8b…830da`。798输入/787原文件/416编译模块/1spec/4主题资源零差异。r4→r5仅两个验收模块变动，全部生产原文件/编译内容相同。r4真实新AI调用与r5零调用恢复、本地AI稿局部修正后普通导入闭环分别记账。`isolated_windows_desktop.py` 创建独立Windows桌面而不执行SwitchDesktop；r5长时PCM、1200候选事件、跨工程回归和AI采用/重开/导出均从正常EXE入口进入。隔离默认主题与用户主题、Qt窗口grab与原生画布、运行事件与真人听感分开标识。授权账本仍4生成+1局修；未外发参考媒体。持续音质/同步、完整词库覆盖和真人签收仍开放，完整身份及少量同源试听见候选外层README和evidence索引。


## 2026-09-20 渐变/字词修复日常包

日常dist/2ByteASR生产86ada35，SourceSHA80e7a35a…445957dc，692源输入/681原文件/366编译模块/1spec/4资源零差异；根启动器子进程、包内身份与正常退出验证通过。旧包在dist-prev-a64db1e-before-gradient-20260920。最终三档DPI、真实剃刀四秒成片、普通/渐变短导出均由冻结包完成。六分钟唯一综合导出由25730f9产生，最终仅补进度UI，九个编码模块编译代码相同，不重复长导出。详见本轮完成plan。

冻结优化级别1会移除assert；本轮验收改显式require，并由外部脚本独立核验逐条checks和子审计。审计关闭必须走应用异步清理链；不得紧接QApplication.quit。失败候选与记录保留，不能以汇总passed替代全部明细和实际GPU像素。

## 2026-09-20 AI设计包与根入口审计

本轮最终换入dist/2ByteASR，生产935b15a，SourceSHA 8248e726…574f35a，EXE SHA e919d107…72f31e80。旧86ada35与中间d83265c整包保存在dist/before-ai-design-20260920-86ada35和dist/before-ai-design-20260920-d83265c。698源码输入、687原文件、370嵌入模块、1spec、4资源零差异；安装后哈希及两次实际进程内身份均通过。新增authored_generation/authored_preview/theme_persistence/saved_theme_tasks随常规模块收集，研究项目代码与资产不入包。

根C#启动器异步启动payload并退出，child工作目录是安装目录；隔离验收通过TWOBYTEASR_INVOKER_CWD找回仓库tmp，仍核验所有写入位于隔离数据根。verify_normal_ai_entry等待实际子进程的completed结果及aboutToQuit标记，不能以启动器exit0或中间结果代替验收。窗口提前关闭视为未完成并保留已有记录。d83265c完成第三轮真实生成，但审查期间选择失败；935b15a从根入口零模型调用恢复第三轮已保存稿，完整动画/采用/保存重开/六秒导出45+7门通过。最终构建没有重新从空需求生成三稿；这一证据边界和原失败保留在活动计划。1bbbf38候选构建期输入变化导致Build Truth失败，未部署。


### 2026-09-25 字幕机制日常交付
使用现有spec和独立构建目录，先核验832输入/821原文件/440编译模块后，用户关闭程序再提升至dist/2ByteASR。最终r4 SourceSHA ddb5618b…、EXE44a3ae64…；根启动器路径不变。完整旧包保留在dist/2ByteASR-rollback-20260925-before-caption，现存reports复制校验，AppData配置不改。更新回执和821文件指纹在dist/字幕机制修复-20260925。Grok单稿真实调用在r3验证，r4仅补接口语义，二者版本与模型质量证据不得混用。


## 2026-09-26 Noita r3 日常提升

日常根启动器保持原路由，整体运行包为 `dist/2ByteASR`（`noita-focus-daily-20260926`）。从工作区实际源构建，保留 dirty/source SHA 身份，不能只根据提交SHA推断包内容。Build Truth覆盖863输入/852原文件/456编译模块/7主题资源且零差异；候选包及根启动器各两进程51项通过，3候选真实采用、保存重开与生产导出可用。旧运行包完整移至 `archive/2026-09-26-daily-noita-cleanup/daily-before-20260926`；原reports内容复制校验后保留在原日常路径。

历史dist/tmp清理采用内容去重ZIP卷和路径/哈希SQLite清单；独立解压SHA校验后才删除原件。重解析点只记录/解除链接，不进入目标。用户配置实际引用的GIMP工具和当前示例保留；历史文档中旧dist/tmp路径可通过归档README按原前缀恢复。

最终清理：451个计划项移除，dist/tmp保留4.26GiB；归档5卷14.24GiB，137,552份唯一内容，完整CRC/SHA及原件集合核验无差异。首轮因字体锁导致的剩余目录经逐文件继续清理，13个锁定字体残余目录移至归档locked-residue，不改变Windows字体服务。用户配置中的所有现存引用继续可达。清理后原根入口43项UI、生产成片全解码及Build Truth再次通过。回退与历史路径恢复见归档README，原清理失败/续作记录不覆盖。

### 2026-10-02：Mac SenseVoice 解释器身份修订（原生验证进行中）

执行保留 venv/bin/python 入口，真实链接目标只用于边界和证据。正式 worker 在 FunASR 导入前后保留 stdlib 身份、允许列表环境差异和完整异常；工坊使用同入口探测并在真实模型就绪后登记。准备子进程禁用自动登记，失败保留旧环境与已校验权重。CI 先跑真实双 venv 回归，真实 app 先归档，再验收 GUI 与同 profile 重启第二任务。本轮新原生结果待记录，不沿用旧 CI 成功。

Mac冻结pipeline脚本根通过runtime_paths.pipeline_script_root消费启动器预先确定的资源root；Contents/MacOS仅为主可执行目录。Windows仍保留原exe目录契约。真实Home审计必须走正常返回设置动作以刷新冷准备后的模型选项；准备probe和Home worker路径均分别取证。


### 2026-10-02 Mac worker身份原生边界

最新ce3f9ff5/36960889684已证明外部模型运行库从保留的venv入口执行，安装/登记/readiness/实际Home argv一致。Python真实目标与cfg摘要用于来源和边界校验，执行路径不再替换成resolve目标；冻结.app子进程走原分流，清理仅限外部Python子环境。Mac冻结worker根取可信launcher资源目录（Frameworks/Resources），Windows仍exe同目录。原生冷模型ready及Home非缓存CPU推理已通过。Studio就绪等待失败，具体准备子阶段缺证据，编辑/导出未执行；重启同profile任务命中ASR缓存，不能当第二次新推理。ad hoc签名与搬移启动证据属于归档验收阶段，未声称模型流程后重新签名验收。两次授权已结束，保留真实包，后续Studio修复仍开放。


### 2026-10-02 当前Mac媒体/子进程与真实验收边界

Mac launcher在GUI audit建立QApplication之前分发冻结音视频worker，避免Qt单例冲突；正式模型worker仍保留外部venv入口身份与独立Functor导入证据。StudioExportWorkspace消费platform_media.ffmpeg_tool的可信资源根和平台工具名。视频传输在stdout背压时保留待发送像素，心跳不能覆盖最后暂停栅格；真实CPU管道回归及第四场原生就绪通过。

媒体逻辑键ffmpeg映射固定官方ffmpeg-full9.0.2_0 keg-only formula/bottle，mpv0.41.0_10不变；Homebrew在固定core元数据中处理依赖和重定位，工具路径/归档/keg/receipt/架构/文件SHA分别封存。显式选定full keg dylib在PyInstaller首目的名去重前提供，不能靠执行文件顺序保证。真实ZIP先归档、搬移后在最小PATH核对包内滤镜；后续检查失败保留归档。第五场因自有滤镜解析器误拒绝两列标志停止，full应用尚未原生生成；本地兼容两/三列及实际日志回放通过，未推送不冒充已验包。

当前最佳第四份.app搬移/工坊/Home/Studio编辑保存/四格式字幕和新媒体重启推理通过，短视频因标准FFmpeg缺ass而失败。实际Studio截图主预览黑色，独立QVideoSink真帧测试不能覆盖真实产品显示验收；完整音画/视频流程仍开放。第五场无app，源码与工作流6bab5e71、run36971433917单列；五次新授权已结束，诊断与原始私有输入保留，公共C只含允许自有源码增量。

- 2026-10-02续测本地窄修订：Mac Qt controller启动以0句柄避免共用winId将画布提升native；Windows仍使用原native句柄。正式GUI审计以原有彩色视频fixture分别保存/检查decoded与composed画布，在ready/剪切两侧/reopen取证，黑色即严格失败，不以字幕变换框或缓冲READY代替真帧。89定向通过/1平台跳过，原生证据待续测。


### 2026-10-02 当前Mac原生CPU与实际画面验收

最终准确私有source/workflow cfe9b13d / run36975908980原生89pass2平台skip，完整媒体、真实.app、Unicode搬移最小PATH启动、冷工坊/正式SenseVoice非缓存Home、Studio中文编辑两剪切undo-redo/save-reopen、四格式实际按钮和parser、12s360帧含中文H.264/AAC全解码、重启另一媒体新模型推理且runtime/model不变均通过。前两场原始结果和包保留，真实归档先于昂贵验收。

Qt视频surface和SubtitlePositionOverlay共享backing store。变换层的CompositionMode_Source透明填充会擦除下方视频；qt-video-sink分支跳过此清空，SourceOver绘制变换框，Windows原native mpv清空继续保持。避开winId不是独立充分修复，第二场原生非native/decoded有色/composed黑反例保留；第三场四处decoded和composed彩色像素、整窗截图证明真实产品显示。手柄移动/隐藏的真实Qt回归验证不残影，未把彩色阈值放宽为手柄即可通过。四处可见画布比例约0.617–0.649，字幕视频实际帧保留。

媒体仍消费固定官方core0211e9c2的full bottle/keg-only receipt，归档和执行摘要不可混用；准确路径供PyInstaller，搬移包自己的FFmpeg滤镜/路径另验。此原生CPU成功不包含整模型MPS、物理IME、人工听感和长任务，不声明Developer ID/公证。受限C仅源码，不含完整品牌/私有样本/环境/模型/应用/私有Git历史。

本轮私有准备完成：草稿401637986的26附件/4078888257bytes全上传，服务端SHA/大小逐件通过；test.2两附件保持、v0.5.0正式ref不存在。完整二进制公开条件没有因上传关闭，来源/分层声明以最终清单和evidence/final-verification.json为准。


## 2026-10-03 本地语境、数字与建库修复交付

本地修复从当前已脏源码逐SHA隔离；只回写本轮增量，保留原文件备份与任务补丁，不把全部脏工作区提交或公开。冻结候选使用原项目打包环境与真实BuildIdentity；Build Truth核验实际原文件和优化后的编译模块。候选/日常实际根启动器使用隔离Qt桌面验收，根启动器早退出不等于子GUI完成，必须等待准确子进程正常退出。正常工程副本验收仅消费已真实测得的13条模型结果，不另发请求；完整建库最终失败计数/零应用GUI回放明确0网络，不能冒充新增真实模型成功。日常提升先全包复制验证，旧日常整个目录保留；未重建Setup、未改远端。

## 2026-10-02 0.5.0草稿附件整合（覆盖上方26附件快照）

实际草稿401637986现5附件：Windows/Mac两软件原ID/URL/字节/SHA不动；Application-Sources保存Windows配对B、Mac实际cfe9b13d、有限C三个原ZIP；ThirdParty-Sources保存原材料ZIP/Rust-Cargo增补/17固定归档/原映射和旧校验21项，并保留来源表。外层ZIP_STORED、内层原字节、不去重、各<2GiB；INDEX记录26项出处，DEVELOPER_NOTES保留不完整对应源码和权利状态。新SHA256SUMS校验两软件及两源码包。26原件私有备份、24替代成员SHA/CRC、新服务端digest通过后仅删除24被替代资产；校验临时新资产改名，无静默覆盖。private/draft保持，test.2/其他Release/refs不动，不表示许可缺口已解决。最终证据在releases/0.5.0-draft-consolidated-20261002/evidence/final-verification.json。
## 2026-10-04 模型文件永久卸载与历史残留范围

模型工坊的卸载由后台 worker 执行，确认单列出解析后的绝对目录、归属文件、预计逻辑字节、可独占释放字节、保留文件和重新下载提示。归属仅来自本机模型锁定清单的 required_files/sha256；未知文件、同目录其他模型共享文件不删除。Windows junction/symlink 只移除已确认模型目录自身的链接，不递归进入目标；祖先路径含链接则拒绝删除。硬链接的逻辑大小和可独占释放大小分列，完成单另记实际磁盘可用空间变化，不能把逻辑大小冒充释放空间。

先释放应用自己的空闲模型缓存，不终止无关进程。占用或权限失败逐文件保留错误和剩余文件，模型卡保持可重试卸载；部分成功不声明全部完成。当前流程不把权重移动到回收站。历史清理仅提供已知模型桶在安装目录 model_trash、安装目录 .bin 和配置模型目录 .bin 的明确列表，确认后永久删除归属残留；不扫描其他目录，也不自动删除用户现存模型。已退役的独立说话人模型只保留历史残留归属，不再注册下载、环境或运行入口。

本轮实际 headed 验证使用临时模型沙箱及真实 Win32 文件占用：后台删除、界面事件继续运行、部分失败保留按钮、释放句柄后重试永久删除均有回执。原用户模型未用于破坏性验收。证据：tmp/model-removal-headed-20261004/run-1791110559962723900/result.json（19 项通过）。
## 2026-10-04 Setup 隔离安装、升级与卸载实测

本轮实际编译的 2ByteASR-Setup-0.5.0.exe（SHA256 dfde116135ce0496f63e7ae8aabe77104a4c726ae7214e45699e2ee8a73e0175）使用 /AUDIT=1 安装到全新仓库 tmp 目录，先确认专有 HKCU Uninstall AppId 不存在。安装内容与已提升的 dist/2ByteASR 逐文件对照：17285 个 payload 文件的大小及 SHA 全匹配，额外文件仅 Inno 的 unins000.dat/exe。安装后的 BuildIdentity 对应 source_sha256 bea2d42b002c1ae497fd67372c0d099628942d9638ab6f68317decb64409daad，channel local-real-use-20261004。

同目录实际升级保留有效 JSON 设置、game_profiles、glossary 和用户文件的独立字节哨兵；其余程序文件继续匹配新日常包。安装目录自身的 EXE 在私有 Windows desktop 正常启动 Home，原生 HWND 截图可见界面，实际 GUI 与桥接进程正常退出 0。随后仅该明确归属安装目录的 unins000.exe 执行 /AUDIT=1 卸载，最后保留三个配置文件及后来创建的用户文件，不递归删安装目录。安装目录外的哨兵原样保留。Inno 卸载 stub 在返回后自行删除，审计观察完成，不以手动删除或杀进程制造清理结果。

安装、升级、卸载均退出 0（分别 58.922 / 61.750 / 3.484 秒；属本机本次耗时）。专有 AUDIT 卸载键双 registry 视图均清理；真实 UserChoice、共享 ProgID 和真实 Uninstall 的前后快照一致。AUDIT 模式明确跳过共享关联注册、关联卸载逻辑、快捷方式和安装后自动启动，因此这份实测不覆盖真实全局关联注册/删除或交互安装向导布局。正式包含对应生产逻辑，不应把隔离审计宣称成已经全局安装。完整日志、manifest、注册表对照和 GUI 回执：releases/local-real-use-20261004/evidence/setup-isolated-audit/。


2026-10-04 Studio本轮候选与根入口验收：四个normal-entry audit仅在私有test_isolation目录与Windows desktop运行，真实工程复制，不使用用户配置或进行模型下载。scripts.audit_launch_bridge由EARLY_INSTANCE_OWNER获得实际GUI进程handle，等待OS退出、检查GUIreceipt，再判断entry/root exit；根launcher早退0不等同GUI成功。startuptrace也位于该audit目录。
新daily只在fresh tmp build_release候选BuildTruth与四工作流验收后提升；旧dist整包移到本轮release previous-daily保全，源和分发完整清单逐SHA核对。root launcher本身保持字节一致，必须最终重新跑root正常入口。全source快照包括既存dirty，git提交仅本轮可隔离增量；依赖baseline上下文无法安全套HEAD的变更另存准确increment patch，不整包stage用户改动。


本轮最终提升完成：build-r4/source固定SourceSHA deb63de…5614d3/1023、EXE b648bca7…591833，候选和实际daily BuildTruth raw1006/compiled529/inputs7/assets8零差异。新17301与旧17288文件全部提升前后SHA一致，旧整包保全previous-daily，root launcher保持；四正常root场景各28/43/36/43项及entry+actualGUI各exit0。source ZIP CRC/16580文件解包SHA通过，源码仍dirty，现有第三方对应源码缺口不改。此次不重建Setup或公开发布；[身份、回执与保全](../../releases/local-studio-workflow-20261004/README.zh-CN.md)。
## 2026-10-06 完成页与词库候选冻结边界

本轮最终独立完整包入口为 [`releases/local-completion-glossary-context-20261006/2ByteASR-r4/2ByteASR.exe`](../../releases/local-completion-glossary-context-20261006/2ByteASR-r4/2ByteASR.exe)，不改根launcher或现有日常dist。0.5.0/local-completion-glossary-context-20261006；Source `36a1a6d72f3b0f96dd2bba94aa0b1230fc2763de0bce82efc44a3882c04138b1` /1062、EXE `12a410f082dcaab08fb17c90c1bd141bcb0fc3bb1bf7651dba1b7537da27511c` /16127216bytes，git3b0086eb/dirty=true/build_time2026-10-06T06:14:09Z。运行前后Build Truth1045raw/556compiled/7inputs/8assets errors0；迁移及全部运行后17340文件、1948139624bytes逐SHA完全一致，新增/删改0（candidate-r4-runtime-tree-analysis.json）。完整包17340文件在迁移前完成SHA，随后才启动验收。身份、准确入口和限制见[随包README](../../releases/local-completion-glossary-context-20261006/README.zh-CN.md)与[本轮计划](../exec-plans/completed/2026-10-06-completion-summary-glossary-context.md)。本轮没有Setup或远端发布，日常仍为3100be73…/7f22a024…完整dist。

r1在metadata→copy之间验收文件late变化，冻结SHA门停止且未产生EXE，不能由此推断日常旧版或混合DLL。r2 Source2a3cda96…aa6b3/1060、EXE7ed6c54c…24ff，前后Build Truth1043raw/555compiled/7inputs/8assets errors0；17338原payload逐SHA保持，仅实际ASR产生49个__pycache__/*.pyc，严格全树相等=false单列。r3生产v13可选疑似词元数据修订使用全量新包，r3 Sourcea359e87c…ca0a4/1062、EXE4ff8b8c3…71f47，1045raw/556compiled/7inputs/8assets零差异；17340文件迁移及运行后逐SHA一致。r2、r3保留为中间包，没有用r4单模块覆盖它们。

r3正常Studio审计零发送失败来自验收LiveGuard重复解析已有typed ProviderSnapshot，不是生产设置失效。r4重建封存全部1062输入，逐文件对比r3唯一改变为 `twobyteasr/acceptance/glossary_live_recheck_audit.py` 的审计身份守卫与截图等待；provider/model/transport/profile身份及请求硬上限检查保留，生产resolver、Studio、协议和其他产品源码均与r3相同。仍完整运行PyInstaller，不覆盖PYZ/raw module/DLL或迁移DLL混包。继承dirty/source指纹、构建清单及本轮exact before/after增量封存，只提交可隔离的自有增量。

r4冻结正常入口两组18整窗与词库保存/启用/关闭/第二进程重开通过。正常Studio新增两次Grok4.7请求已用完：一次total_timeout，第二次v13文字复核57cue完整覆盖/0fallback，引用50原ASR证据，9cue待审、2建议拒绝、AI采纳0；0ASR/断句/联网。原全程审计因随后点击隐藏导出文件夹控件而passed=false，保留原失败；独立离线delivery117、四格式/13秒视频/保存与正文连续性已验证，不篡改云端失败记录。第三人工样本在最终r4正常Studio差异/应用/undo/redo/保存/四导出49项通过、provider0，原副本工程/词库保持；首次沙箱启动停在单实例错误对话框，正常权限新输出重验通过，失败保留。最终10个指定原文件SHA保持，BuildTruth和全树核验均在全部GUI退出后完成；完整证据与69文件初始清单位于release/evidence/r4。

正常保存、词库、ASR和云端验收均写入独立tmp；既有模型环境、实际个人库/设置/登录材料只读借用逐SHA，缓存、日志、工程和截图归隔离根。真实个人词库仍revision51缺两目标映射，只有不同拼写CHICHOO；可见关联预览及确认通过正常接口保存只发生在隔离副本，不能说已修写用户个人库。每个自有GUI退出后复核原件保护，新增运行缓存与已分发原文件保持分别统计；零建议复核回执只存在dialog/审计文件，不人为注入工程元数据。
