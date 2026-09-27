# 2ByteASR Windows 安装版 QA 实测交付 · r9

> 2026-09-28 清理后状态：最终包、实际r9安装及有效模型/运行库保留；旧构建、重复下载与测试环境已按校验归档后删除，实测释放204.51GB。历史tmp证据路径请按[归档映射与清理记录](../../../../archive/2026-09-28-installer-models-qa/README.md)查找。360个占用字体（160.53MB）单独保留，未强制解锁。

**结论：13 个本地 UI 模型条目，12 个下载、依赖、真实加载、样本任务及重启复用 PASS；Omni 权重 PASS，原生 Windows 依赖/加载/推理 BLOCKED。16 个资源均完成独立 QA 冷下载和文件校验，共 78,766,011,396 bytes（73.357 GiB）。10 个云 API 条目不适用本地下载，未调用，不能加入通过数量。**

最终 r9 Setup 在没有预装 uv、Git、开发 Python 的 Windows 11 来宾中实际安装、首次启动，SenseVoice 冷准备 **183.453 秒 PASS**，正式 adapter 返回真实文本，退出重开复用 PASS。这里只代表 SenseVoice 在该 CPU 来宾的闭环；其余模型的适用加载和推理在宿主独立 QA 环境执行。

原 VMware 3638×1893 / 300%（Qt 可用逻辑区 1213×583）的设置窗口实际原生鼠标拖动、角落缩放、底部保存、Tab/Esc、点击外侧关闭 **PASS**。指定九种物理分辨率/缩放组合 **6 PASS、3 NOT VERIFIED**，不是全组合通过。最终有真实安装版截图和可点击性证据。

## 构建与安装位置

- Setup：[2ByteASR-QA-Setup-0.2.6-test.1.exe](../../../../dist/installer-models-qa-20260927-r9/setup/2ByteASR-QA-Setup-0.2.6-test.1.exe)，992,719,540 bytes。
- Setup SHA256：`f9e4a73038d49da01c141f8bdaffd46ff3215e597fff2fc6a49032db0b311728`。
- 实際 EXE SHA256：`2dbc669181c6ed6febd600b1949420695c797548d3eea95f844d114d446cc2d3`。
- 构建 SourceSHA256：`d419dbb89ea7b9fd7fb4a53bd2f42182e815c5009198cfd772ecf92f9692ccf8`，890 个输入。
- Git 构建身份：`d0e013ae9388827318ab15ed8cb7665076ac1349` / dirty=true；2026-09-27 14:49:05 UTC。最终文档提交不改变这个已验证构建身份。
- 宿主实际运行：`C:\Users\12\Desktop\2ByteASR\tmp\installer-models-qa-20260927/r9-installed/2ByteASR.exe`。
- 宿主模型/运行库/配置：`C:\Users\12\Desktop\2ByteASR\tmp\installer-models-qa-20260927/installed-r2-cold`，这是跨本轮构建复用的独立 QA profile，r2 名称不代表最终 EXE 版本。
- 来宾实际运行：`C:/2ByteASR-QA-20260927/installed-r9/2ByteASR.exe`；冷 profile `C:/2ByteASR-QA-20260927/tmp/cold-r9`。
- 安装后 Build Truth **PASS**：890 输入、879 原文件、464 编译模块、1 spec、7 主题资源，差异 0。没有手工往安装目录补代码。
- QA AppId 独立（ModelQA20260927），不会采用日常安装位置；不建快捷方式、不自动启动、不关闭其他版本。内置 QA marker 使直接打开 QA EXE 也使用安装根下独立 `tmp/qa-profile`；要查看本轮已准备的模型，用外层 `启动已安装QA.ps1` 复用上述已测 profile。

## 根因与修复

1. 工坊冻结版通过 setup_model_backend.ps1 调用了开发者 setup_environment.ps1，统一检查 PATH 中的 uv/Git/FFmpeg，后续又假定安装根的 .venv-main 存在。现在先用应用管理的 uv 0.11.7（上游发布 SHA256），再准备私有 Python 3.10.19/3.12.13 和分角色环境；环境、下载缓存、锁与注册表均位于可写 QA/用户数据根。标准模型不再要求 Git；MOSS/FireRed 使用随包锁定源码。冻结 EXE 不被当作 Python。
2. 上层把非零退出统一写成下载源失败。现在保留工具、解释器、依赖、权重下载、校验、加载阶段及原始退出/异常，分别展示依赖、网络、权限/磁盘、文件、冲突、硬件/平台、取消原因。关闭工坊/进度界面与取消后台任务分开。
3. 多份模型清单 SHA 与固定 revision 不符，Qwen tokenizer 和 FireRed dict/BPE 缺失；按上游固定 Git/LFS 元数据补全。小 Git 文件先验证上游 blob SHA1 后记录本地 SHA256，其来源性质明确列在 resource-downloads.json，未冒充上游发布的 SHA256。Nano 的 ModelScope master 与锁定权重不兼容，AUTO 明确跳过并改用已验证来源。
4. 主运行库不再覆盖其他模型环境：MOSS、FireRed LLM、GLM、Canary、Nemotron 独立版本目录，原子注册和 OS 文件锁防并发损坏。80 个兼容 wheels 共 442,656,087 bytes 已按官方 PyPI/PyTorch 发布 SHA 验证并随包使用，缺失依赖按固定约束联网补齐。
5. 新增正式加载/样本回执，文件齐全、import 成功不再等于模型可用。GLM/Canary 的 Windows worker、Canary tokenizer、Nemotron 父子进程 UTF8 均经过安装版真实任务。半成品不写就绪回执，重试可复用校验有效的文件。
6. 原窗口最小尺寸和子布局把弹窗撑出可见区，共用容器缺父窗口约束。现在按所在屏幕工作区与父窗口客户区的 Qt 逻辑坐标限制尺寸，内容滚动、底部操作固定；提供 X、标题拖动、角落缩放，遮罩点击不穿透，未保存修改遵守保存/放弃/继续编辑。工程库、工坊卡片和工具栏随窄窗口调整，保留现有字体和视觉风格。

## 逐模型结果与速度

下表下载字节/吞吐取本轮每个必需文件的一次完整冷网络传输；MOSS 包括 VAD/ECAPA，Canary 包括 tokenizer。最后一列是**最终 r9 复用已下载资源、完成加载/样本验证的准备时间**，不是冷下载时间。首次准备和依赖阶段采样耗时、每文件 revision/来源/实际域名/重试/证据见 JSON；无法独立还原的阶段耗时保留 null（NOT VERIFIED），不凭总时长推算。

| UI 模型 | 下载 | 依赖 | 加载 | 推理/任务 | 重启复用 | 冷网络 bytes | MiB/s | r9 准备秒 |
|---|---|---|---|---|---|---:|---:|---:|
| Nemotron 3 Diarization | PASS | PASS | PASS | PASS | PASS | 396956673 | 23.64 | 16.062 |
| MOSS-Transcribe-Diarize | PASS | PASS | PASS | PASS | PASS | 1924501919 | 23.10 | 57.063 |
| FireRedASR2-AED | PASS | PASS | PASS | PASS | PASS | 4731890696 | 104.19 | 41.125 |
| Qwen3-ASR 1.7B | PASS | PASS | PASS | PASS | PASS | 4703055333 | 85.53 | 39.016 |
| FireRedASR2-LLM | PASS | PASS | PASS | PASS | PASS | 18870832417 | 90.12 | 119.438 |
| GLM-ASR-Nano-2512 | PASS | PASS | PASS | PASS | PASS | 4522615511 | 91.40 | 37.140 |
| Canary-Qwen-2.5B | PASS | PASS | PASS | PASS | PASS | 5135005043 | 70.01 | 69.156 |
| Omnilingual ASR LLM 7B | PASS | BLOCKED | BLOCKED | BLOCKED | PASS | 31205174710 | 77.01 | 28.031 |
| SenseVoice Small | PASS | PASS | PASS | PASS | PASS | 936682164 | 49.54 | 42.062 |
| Paraformer Large | PASS | PASS | PASS | PASS | PASS | 888897706 | 60.42 | 17.031 |
| Whisper large-v3-turbo | PASS | PASS | PASS | PASS | PASS | 1622443339 | 63.97 | 29.063 |
| Qwen3-ForcedAligner 0.6B | PASS | PASS | PASS | PASS | PASS | 1840013484 | 39.20 | 33.047 |
| Fun-ASR Nano 2512 | PASS | PASS | PASS | PASS | PASS | 1987942401 | 26.83 | 70.172 |

辅助资源 FireRed VAD（实际语音区间）、ECAPA（192 维有限且归一化的嵌入）、Canary tokenizer（正式 Canary worker 消费）另列在 resource-downloads.json。ASR 有真实文本，Qwen Aligner 有逐词时间戳，MOSS/Nemotron 有说话人或分段结果。使用约 5.97 秒离线合成英文语音完成最小任务，GLM另有中文诊断；**不代表中文游戏实况准确率、复杂多人分离质量或长时稳定性基准**。

冷下载发生在本轮 r2–r9 各安装构建中；最终 r9 全条目重验和重启复用。初次中断的 Qwen/Omni 网络计量不完整，额外用 r9 从空模型/下载目录重下：Qwen 4,703,055,333 bytes / 52.439 秒网络，总准备 81.109 秒；Omni 31,205,174,710 bytes / 386.421 秒网络，总准备 582.765 秒，其中校验/复制不能算网络吞吐。全部 16 个资源的完整冷记录复用量为 0，成功传输记录的重试计数均 0；早期失败、取消、切源和重跑另记 model-attempts.json 与原始日志，不能从这些 0 推导从未失败。

速度口径：MiB/s = 消费到的 HTTP 响应正文 bytes ÷ 1,048,576 ÷ 网络阶段墙钟秒；多文件按顺序阶段相加，包含该次网络重试流量，排除文件复制、哈希、解压、依赖安装及 TLS/HTTP framing。AUTO 实际主要选择 ModelScope（modelscope.cn、cdn-lfs-cn-1.modelscope.cn）；部分文件选择 HF_MIRROR/HF_OFFICIAL，重定向实际域名 huggingface.co、us.aws.cdn.hf.co，不能把源标签当最终文件服务器。

共享生产下载器公网基线：同一 SenseVoice model.pt 936,291,369 bytes，HF 官方实际 us.aws.cdn.hf.co：单连接 102.937 秒 / **8.674 MiB/s**，4 连接 28.766 秒 / **31.041 MiB/s**，均零复用、零重试、SHA 校验成功。该 r8 下载器与最终 r9 文件 SHA 相同，报告明确保留测试构建标签。没有逐模型对所有镜像重复下载；未列来源组合 **NOT VERIFIED**。

## 故障恢复

| 用例 | 结果 | 实际证据及边界 |
|---|---|---|
| r9 下载中暂停→退出→重启重试 | PASS | SenseVoice 原生 QA 按钮暂停；不误标就绪，重试复用 427,819,008 bytes，最终正式任务通过 |
| 强制中断已确认 QA 进程后恢复 | PASS | r2/r3 Qwen，复用 4,140,416,298 bytes；保留原始中断记录 |
| 关闭进度/工坊后后台继续、重开查看 | PASS | r3/r4 Omni 真实大文件；关闭与暂停行为分开记录 |
| 缺少/损坏配置、无 staging | PASS | r7 安装版对 QA 副本破坏，只重下小配置，936,291,369-byte 健康权重校验复用；共享恢复代码在 r9 保持一致 |
| 临时网络失败、切源、Range/无 Range、错误分片 | PASS | r9 正式下载器的 7 项本机 HTTP 服务/进程范围故障注入，包含 503；与公网表现分账 |
| 磁盘不足、不可写目录提示 | PASS | r9 进程范围注入；没有填满真实磁盘或修改宿主网络 |
| 全模型重复准备、应用重启复用 | PASS | r9 宿主 13 个入口；Omni 仅重启后权重状态 PASS。干净 VM SenseVoice 重启另有回执 |

原失败日志未覆盖：旧包 uv/git 缺失、错误哈希/缺文件、GLM/Canary 依赖、r8 Nemotron GBK 解码异常、锁屏/错误桌面导致原生验收失败等均与修复后证据分开保留。定向回归有 50 PASS（27 条既有 Qt 删除对象信号告警）、下载/恢复 37 PASS、工坊错误分类 15 PASS；不冒称全仓库测试通过。

## 小屏与 DPI 实机矩阵

| 物理分辨率 | 100% | 125% | 150% |
|---|---|---|---|
| 1920×1080 | PASS（1920×1032） | PASS（1536×816） | PASS（1280×672） |
| 1366×768 | PASS（1366×720） | PASS（1093×566） | NOT VERIFIED |
| 1280×720 | PASS（1280×672） | NOT VERIFIED | NOT VERIFIED |

括号为 Qt 实际可用逻辑区。三个未验证组合经过重试仍未应用：1366×768 的系统缩放列表没有 150%；1280×720 的缩放控件禁用，实际保持 100%。实际 DPR 与请求值不符即不通过该组合，不能用模拟缩放冒充。补充：原 VMware 3638×1893 / 300%，Qt1213×583，原生操作 PASS；宿主物理3840×2160 /175%未变，1200×680、900×540、720×460、640×400逻辑窗口共337项UI检查 PASS。

设置和进度每个关键尺寸连续开关10次，包含交叉弹窗、未保存修改三个分支、焦点/遮罩/按钮命中；工程导入样本 WAV/SRT、真实保存、退出重开、字幕和媒体恢复 PASS。应用内 Qt 检查与 VM 原生鼠标输入分别存证。宿主早期原生操作因输入桌面不同失败，没有计入通过。

![原 VMware 300% 下的设置窗口，保存/取消固定可见](../../../../dist/installer-models-qa-20260927-r9/screenshots/vm-original-dark-settings.png)

## 隔离、机器与保留状态

宿主 Ryzen 9 7950X / 64 GiB / RTX 5070 Ti 16 GiB；来宾 Windows 11 Home 10.0.26200 /4 vCPU/8 GiB/VMware SVGA 256 MiB，无可用 CUDA。来宾预检的 session0 WinForms1024×768不是交互桌面实况，以 Qt交互记录+CIM原生分辨率为准。

QA同时隔离安装目录、AppData、TEMP、模型/cache、USERPROFILE、工程、QSettings INI、runtime registry、锁及单实例IPC；禁用开发环境回退。安装产品ID独立，无日常快捷方式/卸载项覆盖。没有改宿主缩放/分辨率/PATH/代理/Python/默认Provider，没有外部收费调用。VM原3638×1893/300%已恢复，临时进程防休眠已结束；取回证据时虚拟机停运导致 Tools 不可用，恢复该专用VM后归档取回成功，未重置VM。

冷权重总量73.36 GiB量级，分批顺序准备；额外Qwen/Omni重测前可用172,236,709,888 bytes，按两份文件+30 GiB预留检查，结束可用约98.5 GB。QA原权重、故障副本、旧构建和原始日志保留在 tmp；未清理正式缓存或用户工程。

## 仍开放的项目

- **BLOCKED：Omni 原生 Windows 推理。** 上游 fairseq2 没有原生Windows安装支持，当前生产UI明确“仅权重，Windows推理适配不可用”。需要上游提供兼容运行库或独立设计并验收WSL/Linux执行后端；本轮没有将未知兼容性包装成支持。宿主16 GiB显存也不满足其约17 GiB BF16建议。上游依据：https://github.com/facebookresearch/fairseq2#installing-on-windows 。
- **NOT VERIFIED：上述3个物理DPI组合。** 需要能够实际应用这些显示模式的Windows/驱动环境；模拟测试不能替代。
- **NOT VERIFIED：部分最初依赖安装阶段的独立精确耗时。** 旧阶段采样未覆盖的字段为null；已保存实际安装日志，不把准备总时长填作依赖安装耗时。
- **NOT VERIFIED：额外未抽测镜像组合、复杂语音质量、长时间压力运行、GPU模型在无CUDA来宾的推理。** 这些不包含在12个最小可用闭环PASS的外推范围。

## 证据索引

- `model-results.csv/json`：逐UI条目状态、来源、时间、revision及证据路径；`resource-downloads.json`：16资源/逐文件/校验来源/HTTP度量/实际任务回执。
- `model-attempts.json`：本轮各构建尝试，失败与最终通过分开；`http-file-observations.json`：原始下载测量。
- `acceptance-summary.json`：机器、构建、安装、VM首次/重启、正式下载器基线、工程验证；`display-results.json`、`recovery-results.json`：分项结果。
- `evidence.zip`：原始/复测日志、实际安装版回执、构建审计、VM和应用截图。历史原生失败的宿主其他应用全屏图不随包分发。
- `delivery-hashes.json`：安装包、证据及结果文件SHA256。所有相对证据路径以 `tmp/installer-models-qa-20260927` 为根，压缩包内对应 host/ 或 vm/。
