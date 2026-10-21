# 2026-10-12 全模型下载：隔离排查、修复与验收

## Goal

按用户完整要求追踪模型工坊 → 环境准备 → 权重下载 → 校验与登记 → 重启本地加载。查清“全部失败”的共用原因，逐版本真实下载并保留证据；只有通过相应条件才签收。当前未证明中国大陆直连。

## Non-goals

不发布 Release、不改公开附件、不买服务、不改系统网络、不接触真实模型/工程/配置；不恢复已移除模型，不修改用户数据契约。不丢失当前日语、双语、MOSS 加速和播放修复。

## Acceptance criteria

- [x] 从注册表/工坊/manifest 生成逐版本与附属资源清单，API 单列（12 张本地卡、15 项清单、6 张 API 卡）。
- [x] 记录实际源码、日常 EXE、Setup 身份及差异，保存共享工作区起点；独立索引分块提交。
- [x] 主子进程配置、SDK/凭据缓存、模型、临时目录全部隔离，路径守门；实际普通用户 token。
- [x] 分辨实际出口、代理与未知 TUN；大陆实测与现有网络、模拟故障分别签收（实际 JP，未签大陆）。
- [ ] 每项默认链路从零完整下载并离线可用：15 项最终权重完整，但 FireRed LLM/GLM 首次 AUTO 失败后显式官方恢复；Omni Windows 推理不支持。其余 13 项离线短音讯通过，tokenizer 随 Canary 验证。
- [x] 本机 HTTP 服务与文件系统故障注入验证切源、重定向、超时、断流、限流、假成功、Range/版本/坏片、取消、重启、磁盘/写入、worker 异常；不冒充真实运营商故障。
- [ ] 独立干净 Windows 新用户：已做真实 Setup + 同机空白 profile/净化 PATH/新缓存，主力 GUI 证据另列；没有独立干净系统/VM。
- [x] 轻量诊断入口可在 Windows 重跑，默认限流量且不上传；实际 R2 安装后 GUI 8 项检查通过。大陆入口已提供，但大陆执行未验。
- [x] 本机候选构建、主力 GUI 与原入口验收通过，按 10 月 13 日追加授权先接入日常，完整保留旧版；停止 Setup。大陆条件仍单列未验。

## Current state

2026-10-12 起点分支 `feature/subtitle-studio`，HEAD `75cfa335`；大量既有共享工作区改动，不能直接按 HEAD 重建或一并提交。日常为 `local-ja-bilingual-20261012` r2，源码指纹 `d4cc9ad0…`，暂存源码在 `build/ja-bilingual-r1/root`；公开 Setup 0.6.5 是另一构建线。初始 C 盘可用约 260 GB。

## Tasks

1. 身份、隔离、网络事实和模型全集；先复现共用 bootstrap/下载问题。
2. 最小修复并用本机服务验证异常链路。
3. 按空间与网络分批真实下载，补全 manifest/附属资源与离线加载。
4. 轻量诊断、候选 Setup/EXE、实际 GUI 验收、文档与分块提交。

## Verification strategy

普通 pytest 保持现有离线护栏；真实网络走单独显式 opt-in 入口，复用产品下载器。隔离根 `tmp/all-model-download-20261012`，不借用旧模型或 SDK 缓存。A 来源版本/B 配置/C 大权重探测/D 完整下载/E 校验安装/F 重启离线加载分开记录。备援与续传独立记录，未实测不填通过。

## Findings

- 产品工坊调用 `scripts/download_models.ps1`，所有模型先经过 `setup_model_backend.ps1` → `setup_managed_backend.ps1`；这一步在任何权重请求前下载 uv、Python 和运行包，是优先复现的共用故障点（目前只是排查线索）。
- 权重实际后端是 `repository_download.py` → `download_file_fast.py`（requests），模块开头的 SDK 说明已过时，不能按说明推断运行链路。
- 22:40–22:52：实际 Setup 0.6.5 隔离安装（17438 文件、真实卸载注册保持）；GUI 正常点击 MOSS，uv/Python/Torch 从零获取。MOSS 国内 master 的 `modeling_moss_transcribe_diarize.py` 校验失败，镜像随后 tokenizer 配置超时，最后官方 HF 成功；MOSS/VAD/声纹实际样本加载通过。不能据此归因“全部失败”，但证实国内链路错误后依赖海外兜底。
- MOSS 国内历史提交 `5999c187e773f139040f1147df8446b1e600c520` 的全部 17 必需文件与锁定 SHA 一致；固定后新目录完整下载 1,833,149,086 字节，42.424 秒，ModelScope 成功。Fun-ASR Nano 国内 master 及有限历史候选权重不同，保持跳过，不能冒充国内可用。
- FireRed 官方 README 明确指向 xukaituo 的 ModelScope 发布，已核对；不凭个人名判断为非官方。29 组平台清单核对结果在 `tmp/all-model-download-20261012/source-manifests.json`。
- 用户说明大陆家用/办公、未开启代理；只读系统查询：系统代理关闭，Mihomo 虚拟网卡 Up 且有默认路由，HF_TOKEN 存在（未读取内容；隔离子进程移除）。因此当前流量是否经 TUN 仍未排除，不签“无代理大陆直连”。
- 普通沙箱网络 WinError 10013 与产品失败分账；经授权网络执行后 9 项真实权重 64 KiB 探测成功。Fun-ASR 镜像重定向 hf-mirror → huggingface.co → us.aws.cdn.hf.co。

## Decisions

- 不用语言/时区或人工故障冒充大陆实测；不关系统代理，先记录进程实际行为。
- 候选从已交付日常源码演进；共享改动按本轮差异保全提交，不覆盖其他工作。
- 来源内容身份、AUTO 顺序、安装完成标记与隔离证据约定见 [ADR 0107](../../adr/0107-model-source-identity-and-install-transaction.md)。

## Blockers

- 2026-10-12 23:20 左右：同一 requests 路径访问 Cloudflare trace，出口国家 JP / 节点 NRT；不保存 IP。结合 Mihomo Up/默认路由，本轮不能签“大陆无代理直连”，候选不可换入日常。
- 未有独立干净 Windows/VM；同机 profile 的开发 PATH、凭据、模型和可变缓存已隔离，不能进一步声称系统证书/驱动与开发机无关。
- Fun-ASR Nano 无匹配锁定版本的国内源；Omni 7B 的 Windows adapter 不可用。两款大模型首次 AUTO 失败与后续恢复保留，未重下数十 GB 去包装一次“全部默认首轮通过”。
- 收尾时发现并行新日常 `79da93ab…` 缺少下载脚本依赖的 `twobyteasr.download_diagnostics`：用本轮独立解释器执行其 `download_file_fast.py --help` 即出现 ModuleNotFoundError，尚未发网络请求。这是新构建混配导致的共用故障，不是回溯证明用户原始回报也由它造成。已增加包内外部 worker 依赖检查，并将最新日常源码合入 R3 候选构建；不直接改写并行日常目录。

## Progress

- 2026-10-12：读完整用户要求、工作规则、现状与相关前轮计划；初步确认下载链路及日常/发布版本差异。
- 第一里程碑：固定 MOSS 国内版本；AUTO 移除未经用户显式选择的 HF 第三方镜像（显式选项保留）；来源不能降低产品文件/哈希合同；增加安装未完成标记与持久传输回执；范围/错误页/授权重试/日志脱敏修订；轻量诊断按钮与显式全量入口。定向旧回归 49 项通过，新故障注入连同传输/恢复/暂存 35 项通过，扩大回归继续。
- 全量从零验证在 `full-profile` 串行执行；当前 MOSS、FireRed VAD、FireRed AED、Qwen3-ASR 1.7B 完整下载及锁定哈希通过，加载另验。未完成条件保持未勾选。
- 第二里程碑：共用 uv/Python 与所有角色依赖在空白隔离根安装成功；五个角色的真实 Winsock 外网连接均得到 10013，产品实际 loader 在这项限制下逐项推理。当前 MOSS、VAD、AED、Qwen ASR/Aligner、Whisper、SenseVoice、Paraformer、Fun-ASR 已通过；仍在完成剩余项。
- 实际故障：FireRed LLM 国内大权重断流、官方 tokenizer 超时；保留暂存后官方恢复成功，未重下已校验的大文件。GLM 国内和官方大权重多次中断，仍单列未完成，不把大文件前缀通过当作完整下载。
- 受控 HTTP 的范围、错误页、授权、限流、超时、重新导向后切源、worker 异常、缺解释器、坏分片、同大小版本变化等 19 项通过；下载/恢复/来源回归 60 项通过。P18 三条历史断言已用本轮入场原文件复现相同失败；旧 optional bootstrap 套件仍调用已删除模型的旧入口，另记，不恢复退役模型。
- 候选 R1 基于日常源码 `d4cc9ad0…`，构建指纹 `a24818a8…`；原生 Windows 私有桌面中，640/900 宽度自检、受限流量、复制诊断 8 项通过并截图。后续错误日志收敛需要重建 R2。
- 第三里程碑：GLM 和 FireRed LLM 官方来源恢复完成；15 项权重全部完整校验与新进程识别，13 项生产加载器离线短音讯通过。核心回归最终 68 项通过（不是早期 60 项）；Qwen R1 真实 GUI 暂停/重复点击/中文路径/重试均通过，暂停后 owned 子进程全部结束。
- 最终 R2 指纹 `4ffa30cf…`（1205 输入），与实际编译模块及文件对应无差异。与日常仅本轮 6 个已有模块变化、2 个新模块，日语/双语/MOSS 加速/播放保持。Setup SHA `f3b6bb83…`，普通用户隔离安装 57.985 秒、17320 文件，真实卸载注册不变；安装后 EXE/lock/下载脚本与候选 SHA 完全相同。轻量诊断再次在安装版 640/900 宽度通过 8 项检查，175% 实际系统缩放。
- R2 冷 MOSS 482.344 秒完成，重启同 profile 9 秒通过；其数据留作冷安装证据。并行最新日常出现上述缺模块后，改为构建 R3：以 `build/roles-mcp-r4/root` 为基线，原有本轮模块均与入场基线一致，叠加下载修订无冲突，保留其最新双语、角色分组与 MCP。新增外部 worker 依赖检查在新日常准确失败、R2 准确通过，3 项回归通过。

## Final evidence

本轮总体状态：**本机日常接入完成，大陆条件部分验收，计划保持 active**。实际大陆直连条件缺失；日常按 10 月 13 日追加授权先接入。候选与完整证据在 [本地交付目录](../../../releases/local-model-download-20261012/README.zh-CN.md)。后续大陆专项签收仍需在真实大陆、无海外代理的普通 Windows 入口复验；本机日常已按追加授权先接入，无需为此重复现有全量字节校验。

### 完整清单与分层结果

网络统一为 JP 出口。同机空白 profile 里首次全量排程覆盖 15 项，初始文件清单为空；没有使用旧模型、全局 SDK 缓存或模型 junction。最终每项配置、全部必需文件、可信 SHA-256、安装以及新进程注册识别均通过。FireRed LLM/GLM 的首次 AUTO 是失败，后续官方恢复才完成，不计为默认首轮通过。Canary tokenizer 为资源项；Omni 权重通过但 Windows 加载/推理不支持；其他 13 个模型/组件通过实际 loader 离线短音讯。

| 模型/资源 ID | 锁定版本 / 本次来源 | 完整文件字节 | 消费响应字节 | 下载秒数 | 离线加载/短音讯 |
| --- | --- | ---: | ---: | ---: | --- |
| moss | `5999c187e773` / MS | 1,833,149,086 | 1,833,149,086 | 42.424 | 通过 |
| firered_vad | `master` / MS | 2,369,360 | 2,369,360 | 1.753 | 通过 |
| firered_aed | `master` / MS | 4,731,890,696 | 4,731,890,696 | 74.592 | 通过 |
| qwen_asr | `master` / MS | 4,703,055,333 | 4,703,055,333 | 76.290 | 通过 |
| qwen_aligner | `master` / MS | 1,840,013,484 | 1,840,013,484 | 36.922 | 通过 |
| whisper_turbo | `master` / MS | 1,622,443,339 | 1,622,443,339 | 32.415 | 通过 |
| sensevoice | `master` / MS | 936,682,164 | 936,682,164 | 16.056 | 通过 |
| paraformer | `master` / MS | 888,897,706 | 888,897,706 | 16.858 | 通过 |
| funasr_nano | `272c57b82523` / HF | 1,987,942,401 | 1,987,942,401 | 69.559 | 通过 |
| firered_llm | `2c5e0f415b9a` / HF，失败后恢复 | 18,870,832,417 | 21,611,032,376 | 603.108 | 通过 |
| glm_asr_nano | `61ba4e0b3309` / HF，失败后恢复 | 4,522,615,511 | 7,174,770,893 | 435.227 | 通过 |
| canary_qwen | `master` / MS | 5,119,123,006 | 5,119,123,006 | 131.353 | 通过 |
| omni_asr_llm_7b | `master` / MS | 31,205,174,710 | 31,205,174,710 | 731.795 | Windows 不支持 |
| speaker_embedding | `master` / MS | 88,983,473 | 88,983,473 | 6.637 | 通过 |
| canary_qwen_tokenizer | `70d244cc86cc` / HF | 15,882,037 | 15,882,037 | 11.186 | 随 Canary 加载 |

MS=ModelScope，HF=官方 Hugging Face。共 78,369,054,723 安装字节；保留失败尝试后，测得已消费响应正文 83,761,410,064 字节（排除 TLS/HTTP 头、未消费 socket 缓冲、运行库和额外 GUI 冷下载）。耗时排除两轮调度之间的空闲。完整 repo/revision、必要文件、逐文件 SHA/字节、传输和恢复记录见 `releases/local-model-download-20261012/evidence/acceptance-summary.json`；不把前缀探测或自算散列冒充全量/官方哈希。

12 张本地卡的对应关系由 `inventory-initial.json` 生成。Qwen ASR 仅当前提供的 1.7B，Aligner 为 0.6B；API 六项 spark_asr_v2、qwen31_filetrans、groq_api、openai_api、mai_latest、custom_asr_api 不涉及本地权重，不算通过/失败。模型清单在锁定文件本地，无首次在线拉取 manifest 的前置条件。

### 实际入口与隔离证据

- 原 Setup 0.6.5：真实安装、冷运行库、MOSS/VAD/声纹下载与加载均从空 profile 执行；MOSS 国内校验失败后回退是可重复的原问题。`setup-baseline/root/result.json` 与 `moss-prepare.log` 保留。
- 最终 R2 Setup：安装 57.985 秒，17320 文件，真实注册项不变，安装后 EXE/锁定文件/脚本与候选完全相同。MOSS 正常 GUI 从 uv/Python/两套运行库开始，MOSS/VAD/声纹全由 ModelScope 完成，实际样本通过，共 482.344 秒；冷安装原始证据保留为 `candidate-cold-moss/`，同 profile 重启单列。
- R1 Qwen：全新中文空格模型目录、真实按钮重复点击、暂停后 owned 子进程全部退出且已有片段、再试到实际样本通过。`gui-qwen-first/` 保留；不误称 R2 重做了完整 Qwen 下载。
- R2 安装后的 FireRed：重启 GUI 复用本轮已下载并校验的权重，43.078 秒真实加载/样本通过（不是第二次从零下载）。`full-profile/result.json` 与 `firered-after.png`。
- R2 轻量诊断：640/900 宽度、实际 175% Windows 缩放，8 项检查通过；最多 64 KiB/请求，没有启动安装器/上传，复制内容与脱敏 JSON 一致。截图已目视核对。
- 离线阶段：五个独立解释器的外部 Winsock 连接均报 10013；实际模型 loader 在同一执行限制下加载/推理，另设离线变量。证据 `full-profile/offline-network-proof.json`、`offline-load-results.json` 和每模型日志；没有改系统防火墙。
- Windows IO：任务目录临时写拒绝，实际 worker 返回 permission，未发布权重；恢复 ACL 后可写。持锁进程异常退出 17 后，残留锁文件无需删除即可立即重新取锁。`windows-io-results.json` 通过；未改其他目录权限。

### 检查、构建与提交

- 最终核心测试 68 项通过；工坊17、目录4、下拉2、扫描3、身份8、隔离14、MOSS readiness1、实际隔离3项另通过。
- P18 三条过时断言在本轮入场源文件上仍同样失败（GLM/Canary 已启用、下载入口已改 wrapper、安装状态与 readiness 已分开）；optional bootstrap 10 条断言仍引用已删除模型/函数。没有把旧失败涂成通过，也未恢复退役模型。普通 pytest 网络护栏保留。
- 故障注入覆盖真实子进程配置成功但权重重定向403再切源、429、416、超时、HTML/LFS、忽略/错 Range、可信哈希失败、同大小版本变化、坏片、发布中断、缺解释器与 worker 退出。磁盘不足为受控注入；目录权限和遗留锁另有上述 Windows 实测。
- R2 Build Truth 1205 输入零差异。冻结主 Python 3.10.11，嵌入 Requests 2.33.0 / urllib3 2.7.0 / certifi 2026.07.22；冻结 distribution metadata 缺省，版本来自 PYZ 常量，诊断的空版本字段不冒充查到。模型运行库为 uv 0.11.7、Python 3.10.19 / 3.12.13、Torch 2.11.0+cu128、Requests 2.33.0 / urllib3 2.8.0；各角色 Transformers/HF 等版本和完整 installed.lock.txt 单列在 `dependency-versions.json` 及 evidence。
- 包扫描原始失败三条：两份 dotenv README 是既有精确哈希示例白名单；Remotion 自带 beep.wav 与当时日常同 SHA，源码 routes.js 提供该资源，候选特定人工复核确认非用户媒体。保留原扫描与复核，不扩大全局白名单。
- 本地私有索引分支 `codex/all-model-download-20261012`：起点保全 `3e892642`，实现 `02c84d7d`、最终产品 `b9627640`；后续文档证据提交见 `commits.json`。共享 HEAD 未切换，原有脏修改不整库提交；未 push、未发布。

### 并行工作与清理边界

最后复核发现另一会话在本轮 R2 构建之后更新日常：构建时间 2026-10-12T15:36:59Z，源码 `79da93abd2cb0c31f64556454c892beae18758760752040bacfd62f546a4073c` / 1218 输入。本轮未执行这个替换。候选基线是任务启动时确认的 `d4cc9ad0…`，不能覆盖较新的并行交付。新日常三份下载脚本与本轮相同，但模型锁定文件及八个相关 Python 模块并非整个候选的一致组合；它不继承本轮 R2 验收结论。后续提升需先整合其最新修改并重建核验，不能把本候选直接覆盖过去。只读身份对照见 `daily-concurrent-identity.json`。

用户真实模型/工程/输出/配置不作可变测试材料；隔离参数在 SDK 初始化前设定并传入子进程，路径越界中止，真实安装注册项对比保留。`resource-inventory.json` 只清点本轮 tmp、候选构建和本地交付目录，跳过目录重解析点。逻辑体积含 uv 硬链接重复，不能当物理可释放量。保留测试资源用于后续复验；清理列表与绝对路径在交付说明，未触碰真实数据。

## 2026-10-13 追加授权与日常接入

用户明确指示“不要打包和制造 Setup，确认可以后先输出文档和简要说明，再先接入日常”。因此停止 R3 Setup 制作；大陆条件保留为未验，不再把它作为本轮日常接入的前置门。原先“不可提升”的决定被此项新指示替代，未改写先前网络事实。

R3 已基于并行最新 `79da93ab…` 构建，源码 `9e894d62…` / 1220 输入、EXE `45068183…`；Build Truth 零差异，仅本轮六个已有模块/两个新模块不同，最新角色、双语、MCP 等代码保持。主力 GUI MOSS 49.093 秒、FireRed 39.157 秒、Qwen 36.141 秒实际加载/样本通过。新增共用缺模块在 R3 的静态检查及实际 worker `--help` 已消除；旧日常的失败证据保留，不说它解释了最初回报。

已先更新交付说明，接着复制、整包核对并替换日常，原 `79da93ab…` 全包保留，原启动器不变。实际替换回执和根入口结果待下方记录。没有继续生成新 Setup 或发布。

最终日常接入：新版 17977 文件整包验证，旧 `79da93ab…` 原样移动到本轮 previous-daily 后再验证，根启动器 SHA 未变。原根 `2ByteASR.exe` 经 bridge 启动实际 `dist/2ByteASR/2ByteASR.exe`，实报 `9e894d62…`，实际轻量诊断 8 项通过，入口与 GUI 均正常退出（非仅启动器退出推断）。回退脚本 UTF-8 BOM、默认只读运行通过，未实际回退。`promotion.json` / `daily-entry/launch-result.json` / 截图完整保留。

本轮开发期间还曾引入 `category` 局部变量遮蔽导致失败报告异常，已在最终代码修复并加入 CLI 回归；它是本轮临时缺陷，不归因于用户原始回报。
