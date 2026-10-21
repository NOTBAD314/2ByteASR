# 兔白字幕 / 2ByteASR：首次公开发行实际内容审计

日期：2026-09-30。审计结论是**当前选定 Setup 不宜按“整包及所有修改版禁止收费”的统一许可方案直接公开分发；当前开发分支也不宜原样转为公开发行源码**。这是发行内容与许可证据结论，不否定作者已确认的 Setup 可用性。

本轮没有改根 LICENSE、README、产品运行逻辑、依赖或打包配置，没有重打包、发布、推送、改变可见性、改写历史、删除旧包或操作外部账户。仅新增只读采集脚本和内部审计材料。自拟许可正文及第三方声明留给后续任务。

## 1. 审计对象及对应关系

下文 `<repo>` 指本次工作目录 `C:\Users\<user>\Desktop\2ByteASR`；账号部分脱敏，文件相对路径精确。机器清单见 [components.json](components.json)，实际文件与 SHA256 见 [payload-files.json](evidence/payload-files.json)。它是自定义审计 JSON，**不是声称通过 SPDX/CycloneDX 验证的 SBOM**。

| 对象 | 实际位置、身份 | 本轮判定 |
|---|---|---|
| **选定 Setup** | `<repo>/releases/brand-review-20260930/2ByteASR-Setup-0.2.6-test.2.exe`；993,146,272 bytes；SHA256 `0d2796a1a2e1de154aa8be02ec1a7b907a2f69386c9660dc81fe0a744c88878c` | 依据构建快照、原安装日志、实际内容和 SHA 选定，非按时间/文件名猜测；保留原文件 |
| 较早 Setup | `<repo>/releases/0.2.6-test.2/2ByteASR-Setup-0.2.6-test.2.exe`；993,126,546 bytes；SHA256 `9c64952be8f0540786c3919d82ac63a246ab08630f4e2dfa733366ba43c857b6` | 与当前 GitHub test.2 草稿附件摘要相同；不继承新品牌包内容结论 |
| 选定主程序 | `<repo>/dist/brand-review-20260930/2ByteASR/2ByteASR.exe`；14,108,442 bytes；SHA256 `d9533a8c54ee391469876b46a6d059d1db0a074b4cbabf3a557711e857eec7d1` | 包内版本 `0.2.6-test.2`，channel `brand-review-20260930`，构建时间 `2026-09-30T07:47:05Z` |
| 实际安装树 | `<repo>/tmp/brand-readme-20260930/installed/` | 原 Inno 安装日志记录成功；本轮重新逐SHA核对，16,578 个应用文件全同，仅多 `unins000.dat/.exe` |
| Setup直接解包 | `<repo>/tmp/public-distribution-audit-20260930/setup-extracted/` | 官方 SHA 核验的临时 InnoUnp 2.67.11 直接解包成功；16,578 应用文件与上列逐SHA全同，另6个安装器内部文件；内嵌 License.txt 为 Apache-2.0 |
| 日常 EXE | `<repo>/dist/2ByteASR/2ByteASR.exe` | 独立的后续 daily 产物，不是本次 Setup 的主程序；本轮不替换或继承其运行验收 |

主程序依赖 `python310.dll`、`PySide6/`、`av/`、`av.libs/`、`tools/{mpv,ffmpeg,node}/`、`renderer/node_modules/`、`third_party/`、`wheels/`、字体与其他资产，须按完整目录理解。选定应用树合计 **1,934,408,906 bytes**，不是“只有一个 EXE”。安装器无数字签名；这是渠道/信誉事项，不作为本次许可冲突的替代理由。

对应源码证据：

- 元数据记录 `git_sha=3623f6f39ed2e8e8de3bd6bfd3b7a455a40f0b15`、`git_dirty=true`。该 SHA 是构建时的基础 HEAD，**不是包含全部实际构建源码的干净提交**。
- 原构建输入位于 `tmp/brand-readme-20260930/build-r1/source/`。14,831 项原 snapshot-manifest 本轮逐SHA无差异。由此可以对应到这一实际快照；不能对应为当前干净 commit。
- 从原快照运行现有只读 Build Truth：917 个源码指纹输入、906 个原文件、479 个编译模块、1 个 spec、7 个主题资源，差异0。SourceSHA256 为 `6a45095587f6ce6f1e26a125caa6d5af31fc4c1fa873e1e988834f6953dce4b1`。[复核记录](evidence/build-truth-recheck.json)
- 当前工作区相对该输入清单有3处变化：`twobyteasr/home_studio_entry.py`、`twobyteasr/product_brand_audit.py`、`twobyteasr/ui.py`。审计新增文件另计。本轮入口快照记录132个已有修改文件及大量未跟踪文件，未混入审计提交。
- 打包入口是 `scripts/build_release.py` → `packaging/2byteasr_main.spec` → `scripts/build_frozen_setup.ps1` → `installer/2ByteASR-frozen.iss`。约束/清单包括 `requirements-main.txt`、`dependencies.lock.json`、`packaging/model_wheels.json`、`renderer/package-lock.json`。原始构建脚本也在快照内。
- snapshot-manifest 生成顺序没有涵盖随后从构建环境生成的全部 `licenses/python/`；venv及完整传递构建环境没有等价的可复现锁。因此**尚未建立“一个源码 commit 可复现生成此 Setup”的关系**。[源码差异](evidence/source-comparison.json)、[解包比对](evidence/setup-comparison.json)、[安装比对](evidence/payload-comparison.json)

## 2. 源码公开与二进制分发须分开决定

**源码公开：**作者有权的自有代码、文档和原创资产原则上可以采用新的源码可见、修改再发行提供对应源码、禁止销售软件本体的条款；禁止销售使其不宜再无条件宣称为 OSI 意义的“开源”。应明确允许软件商业用途与禁止销售软件本体是不同约束。第三方原作、既有 GPL 插件、字体、模型、厂商标志及游戏素材不能统一改成作者自拟许可。

根 LICENSE、当前 Setup 的根 LICENSE 和安装器内嵌许可均为 Apache-2.0。本轮未撤销或覆盖。Apache-2.0 §2 的授权及 §4 的再分发条款，与新的禁止销售目标不同；不能通过覆盖文件消除此前有效授予接受者的权利。是否可为未来自有版本采用新许可，还要确认全部贡献和资产权利。README 当前主要链接 LICENSE/第三方声明，未发现需要重做产品页的理由；后续只需纠正许可说明及链接。

当前 `feature/subtitle-studio` HEAD 树为5,298文件、1,038,480,348 bytes，含3,169个 `docs/reports/archive/` 文件及619个媒体/工程类文件。它不是已经净化的公开源码包。`origin/main`（`cb44e9c…`）只有163文件、7,600,562 bytes，含最新README，但它不是选定Setup的完整匹配源码。二者不可混称。[树清单](evidence/source-tree-HEAD.json)、[远端main树](evidence/source-tree-origin_main.json)

**安装包分发：**需要解决下列二进制组合许可、对应源码、定制许可与资产再分发边界。仅补一句“第三方遵循各自许可”不够；也不能因为免费发布，就认为 GPL、GSAP、Remotion 条件全部满足。

远端只读核验确认仓库仍为 private，main及另一个分支的 tip 与本地对象相符；远端旧 `v0.1.5` tag 对象也已存在于本地扫描范围。现有 `v0.1.5` Release 是非草稿，另有旧 Setup/Lite/hotfix 附件；test.2 为草稿。**若将整个私有仓库转公开，旧附件也需要先作内容审计；本轮未下载并核验那些远端旧二进制。**本轮没有修改它们。[远端记录](evidence/remote-releases.json)

## 3. 敏感信息与内容边界

使用本地只读规则扫描，没有上传源码、日志、二进制或疑似秘密到公共扫描服务；没有拿疑似凭据调用服务验证。检测内容只保存类别、位置、长度和SHA256短指纹，未保存匹配值。

| 实际范围 | 证据与限制 |
|---|---|
| 当前源码/未忽略资源 | 5,633文件；文本内容约580.7MB。包含当前公开意图资源与未跟踪网站/审计目录；不读取真实用户数据根 |
| 本地Git全部对象 | 18,176对象、11,274 blobs；840个可见提交；41个 refs，含12本地分支、3 remote refs、1 tag及内部refs。`--batch-all-objects`还覆盖无引用对象；3个大blob另行流式补扫；里程碑后另扫877个commit及1个tag的元数据 |
| 实际载荷 | 16,578文件，84 ZIP/wheel归档、41,732成员；逐文件哈希完整。初次大文件跳过项由匹配的stage二进制/归档流式补扫，结果单独保留 |
| 构建输入/中间目录 | stage 15,046文件及83归档、41,581成员，约2.14GB内容扫描流；work 16文件；原快照逐SHA核验，不只看脚本排除规则 |
| 冻结Python | CArchive/PYZ共2,323目录项；递归读取代码常量325,168流，无反序列化执行应用代码；另读base_library.zip |
| 安装器/安装后 | Setup直接解包6个额外内部文件也扫描；实际安装树按全量SHA映射到已扫描载荷 |
| 网页/演示归档 | 4个现成ZIP、378成员；README 15图像文件，5GIF首/中/末共25采样画面本地读图 |

计数是各层取证范围，有重复，不能相加当作独立文件覆盖总数。[扫描汇总](evidence/scan-summary.json)、[脱敏原始命中](evidence/redacted-findings.json)

分类结论：

- **确认的有效作者秘密：0项确认。**这表示本轮没有证据确认有效秘密，不能解释为“绝无秘密”。未发现把真实 `.env`、浏览器账户库、用户配置数据库、完整私钥或主模型目录放入选定包的证据。出厂配置的敏感字段均为空。
- **示例/解析器误报：**测试中合成 `api_key`、签名URL占位、Crypto/OpenSSH的私钥头识别常量、`sk-…@openssh.com`算法标识，不是已泄漏私钥。源码当前/历史命中经上下文分类，未把测试字符串算作作者泄漏。
- **上游公开凭据样字符串：**Remotion `@remotion/studio/dist/components/QuickSwitcher/algolia-search.js:5` 存搜索用 API key；Transformers 4.57.6 wheel 的 `testing_utils.py:209` 存上游标注为沙箱CI的token；若干上游README含Codecov badge参数。它们不属于已确认的作者生产凭据，权限/有效性未测试，列入第三方公开配置待核。不要擅自轮换作者账户或把它们计入“有效生产密钥”。
- **应清理公开范围的私人路径/内部材料：**源码扫描有378个含home路径的文件位置，主要在审计、测试脚本与内部档案；包内自有 `twobyteasr/runtime_fixes_audit.py:21` 及同名冻结常量带固定开发者工程路径。其他大量二进制路径来自Qt/Numpy等上游构建信息，不能全归为作者隐私泄露。[位置清单](evidence/privacy-locations.json)
- **真实素材/字幕授权仍待查：**`assets/cover-templates/README.md`明确PSD/XCF背景来自授权录播截图，但只说明本轮使用，不是无限软件原件再分发授权。历史报告含实测项目/字幕证据；未逐帧审查全部619个媒体文件或OCR所有图像，不能给整个开发历史隐私放行。
- 源码命中的邮箱主要是上游版权/支持地址及测试例子；另扫Git提交/tag元数据，仅命中作者/提交者邮箱，无凭据类命中。可见历史的两个作者/提交者地址均为noreply形式；公开历史仍会公开署名身份，本报告不输出邮箱值。[元数据扫描](evidence/git-metadata-scan.json)。README抽样未见明文密钥或个人聊天界面，不能扩展为全部历史截图已审。

如果后续确认某命中是已提交/分发的有效凭据，处理必须包含**由账户所有者撤销或轮换**、确认历史和既有附件暴露范围；删除当前文件不能记为彻底解决。本轮没有执行这些外部操作。

尚未覆盖：未知远端refs/隐藏PR对象、远端旧Release附件内容、LFS外部对象（若存在）、加密/编码/隐写秘密、全部媒体语义与逐帧OCR、用户私人配置/模型/工程目录。审计没有为了“多查一些”读取这些真实用户数据。

## 4. 基于实际文件的第三方清单重点

完整机器清单含604条记录，分层/版本/位置可能重复，**不表示604个不同产品都已完成法律审查**。其中实际 npm package.json 257份、离线wheel 80个；另按实际PYZ、DLL、模型/运行库下载约束、字体和资产拆分。普通包的机器许可证字段一律标“有初步证据”，逐项保留原文文件位置/哈希及待查事项，没有把PyPI字段当作最终许可结论。

### 4.1 Python、Qt与媒体库

| 实际组件 | 证据及集成方式 | 发行问题/路径 |
|---|---|---|
| CPython 3.10.11 | `python310.dll` PE版本；内嵌解释器 | 应补精确Python全文和第三方材料；构建环境dist-info收集器本身不会覆盖CPython运行时许可证 |
| PySide6/Shiboken 6.9.2、Qt DLL | 实际PE及PYZ，库以独立DLL提供，但尚未做修改版库的替换运行试验 | LGPL路径须遵守§4：库许可/源码取得、修改调试逆向例外、适用重链接或共享库机制、必要安装信息。文件可见不等于条件已完成 |
| **Qt6DataVisualization / Qt6VirtualKeyboard** | `PySide6/Qt6DataVisualization.dll`、`QtDataVisualization.pyd`、`Qt6VirtualKeyboard.dll`、`plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll`实际存在；对应6.9.2源头为GPL-3.0-only或商业许可 | 不能套用“Qt全部LGPL”。未见商业授权。是否实际加载并形成组合的范围待查；即使未加载，分发该组件本身仍要履行GPL。提出匹配授权或经依赖证明移除未使用打包项，**不在本轮删功能** |
| QtWebEngine / QtPdf | 未发现QtWebEngine DLL/PYD；存在QtPdf及独立Chromium | 不能重复旧报告说现在捆绑QtWebEngine；QtPdf中的PDFium等第三方仍需清单 |
| FFmpeg/ffprobe 9.0 gyan | `tools/ffmpeg/bin/`；`--enable-gpl --enable-version3 --enable-static`，无`--enable-nonfree`；独立CLI | 至少GPLv3对应源码/所有静态库构建来源缺口；独立进程是否仅聚合需就接口判断，不能给GPL工具附加禁止销售 |
| mpv | `v0.41.0-923-g7b8915bc1`；GPL feature；内部FFmpeg `N-126125-g1d7b14f61`，libplacebo `v7.371.0`字符串带dirty | 应补此特定构建与依赖源码/补丁；`studio_mpv.py`是HWND+JSON IPC独立进程，未发现Python-mpv或libmpv DLL。紧密嵌入边界须法律判断 |
| **PyAV 17.1.0 / FFmpeg8.1.1** | 原wheel SHA与PyPI一致，25个 `av.libs` 与wheel全同；PE确认动态导入x264/x265；正常应用`import av` | 自报LGPLv3，但上游8.1.1-2补丁把x264/x265从GPL检查表挪走。这不改变x264原权利；未见额外编码库授权。GPL链与禁止销售目标有实质冲突风险，不能凭LGPL字符串批准 |
| Qt Multimedia FFmpeg | `PySide6/avcodec-61.dll`自报LGPL2.1+；avcodec61.19.101等 | 与PyAV、CLI各是不同构建；补Qt该版本源码/补丁和第三方声明 |
| **Remotion compositor FFmpeg n7.1** | `renderer/node_modules/@remotion/compositor-win32-x64-msvc/`及根目录DLL副本；自报GPL2+；配置同时含GPL、libfdk-aac、x264/x265 | GPL/FDK组合、补丁与额外许可来源未闭合。未见nonfree标志也不能直接放行；不能用Remotion JS许可代替这些库许可 |

程序直接读取了每套可访问FFmpeg库的`av*_configuration`/`av*_license`，没有靠系统PATH中的另一个FFmpeg判断。[二进制探针](evidence/dll-probes.json)、[PE导入](evidence/pe-imports.json)。实际静态外部库的全部精确revision仍未闭合，清单明确保留未知。

主要上游证据：[Qt6.9.2 DataVisualization源头](https://github.com/qt/qtdatavis3d/blob/v6.9.2/src/datavisualization/data/qbardataitem.h)、[VirtualKeyboard源头](https://github.com/qt/qtvirtualkeyboard/blob/v6.9.2/src/virtualkeyboard/qvirtualkeyboardinputcontext.h)、[LGPLv3 §4](https://www.gnu.org/licenses/lgpl-3.0.html)、[GPLv3 §§5–6、10](https://www.gnu.org/licenses/gpl-3.0.html)、[FFmpeg官方许可说明](https://ffmpeg.org/legal.html)、[PyAV构建补丁8.1.1-2](https://github.com/PyAV-Org/pyav-ffmpeg/blob/8.1.1-2/patches/ffmpeg.patch)。

### 4.2 运行库与模型

**B：**80个实际wheel均匹配随包manifest哈希，包括两种Python ABI的 `torch/torchaudio 2.11.0+cpu`。CUDA版Torch只在构建环境许可副本中出现，不能据此说CUDA二进制已附带。未在实际文件/PYZ/wheel中发现ONNX Runtime，当前直接lock也无它的固定版本；不虚构其版本或分发状态。注意 `nagisa` wheel内确实有约40MB词法模型，因此只能说“16个工坊主模型权重不在包内”，不能说“包内没有任何模型资源”。

**C：**工坊→`download_models.ps1`及`install_managed_backend.py`；uv0.11.7、私有Python3.10.19/3.12.13、Torch/Torchaudio2.11.0的CPU/cu126/cu128分支及其依赖按需准备。直接版本已记录，但缺完整传递安装锁；没有用本机venv宣称每台用户首次下载都会完全相同。CUDA12.8许可原文已读取，具体wheel内的NVIDIA组件仍应以实际下载包逐项判断。[CUDA原文](https://docs.nvidia.com/cuda/archive/12.8.0/eula/index.html)

16项锁定模型资源如下，**完整revision、文件列表和原文URL均在JSON**；代码、权重、配置/词表需保留各自来源：

| 模型资源 | 固定revision前缀 | 固定模型卡/许可取证 |
|---|---|---|
| OpenMOSS-Team/MOSS-Transcribe-Diarize | e6d68cdf | Apache-2.0模型卡；模型卡中代码与权重边界仍需保留 |
| FireRedTeam/FireRedVAD | 7990aacc | Apache-2.0模型卡 |
| FireRedTeam/FireRedASR2-AED | 2304afed | Apache-2.0模型卡 |
| Qwen/Qwen3-ASR-1.7B | 7278e1e7 | Apache-2.0模型卡 |
| Qwen/Qwen3-ForcedAligner-0.6B | c7cbfc20 | Apache-2.0模型卡 |
| openai/whisper-large-v3-turbo | 41f01f3f | MIT模型卡 |
| FunAudioLLM/SenseVoiceSmall | 3847d57b | other，指向FunASR MODEL_LICENSE；读取到v1.1，含署名/保留名称、行为终止和条款更新条件，不是标准Apache/MIT |
| funasr/paraformer-zh | d7811ee3 | MIT模型卡 |
| FunAudioLLM/Fun-ASR-Nano-2512 | 272c57b8 | **固定模型卡为Apache-2.0，与本地lock的Research License不一致**；基础Qwen资源还需分别核对 |
| FireRedTeam/FireRedASR2-LLM | 2c5e0f41 | Apache-2.0模型卡；子目录Qwen2-7B-Instruct/LICENSE已取得 |
| zai-org/GLM-ASR-Nano-2512 | 61ba4e0b | MIT模型卡 |
| nvidia/canary-qwen-2.5b | b1469e1b | CC-BY-4.0及LICENSES；须署名、链接、修改说明 |
| facebook/omniASR-LLM-7B | 4b0bada2 | Apache-2.0模型卡；不能把训练数据CC-BY条款混为模型本身条款 |
| speechbrain/spkrec-ecapa-voxceleb | 0f99f2d0 | Apache-2.0模型卡 |
| nvidia/Nemotron-3-Diarization | f667ed73 | OpenMDW-1.1模型卡及原文 |
| Qwen/Qwen3-1.7B tokenizer | 70d244cc | 实际LICENSE为Apache-2.0；本地lock漏license字段 |

很多固定revision不含独立LICENSE文件，只有模型卡的明确许可声明；报告不把“LICENSE返回404”误写成禁止使用，也不把模型卡标签冒充全部权重/基础资源已法律核验。SenseVoice模型卡指向可变main条款，应补固定的许可证据。[SenseVoice固定卡](https://huggingface.co/FunAudioLLM/SenseVoiceSmall/blob/3847d57b6bdf2dd8875cb1508d2af43d80a16bf7/README.md)、[Fun-ASR-Nano固定卡](https://huggingface.co/FunAudioLLM/Fun-ASR-Nano-2512/blob/272c57b82523ada6fd87095e955f8e29100979ab/README.md)、[OpenMDW1.1](https://openmdw.ai/license/1-1/)

下载器的`required_files`通常只下载运行文件，未列模型卡/许可，FireRedLLM的基础Qwen许可和Canary LICENSES也未列入。建议后续建立匹配revision的许可sidecar、下载回执和可见说明；“首次运行用户自己下载”不消除通知/条件核查。

随包MOSS源码固定 `eda4b9f…`，本地该repo工作区干净；FireRed固定 `4e7d9aaf…`，实际5处补丁涉及安全checkpoint读取、CTC dtype/失败诊断等。补丁全文在 [firered-local.patch](evidence/firered-local.patch)，不是重写运行逻辑。Apache-2.0 §4(b)的修改标识/说明应由后续许可整理补齐，不能只列上游commit后称“未修改”。

### 4.3 渲染、字体与素材

- **Remotion4.0.513是B产品运行时，非MIT、非只开发用、非仅成片。**确切版本原文与包内一致。Free License有使用者资格，且限制用于销售/出租/许可/再许可Remotion衍生品的复制修改。个人使用适用并不自动证明可把该运行时无限制分发给所有下游组织；应取得桌面应用集成再分发边界的明确结论/必要授权。[对应版本原文](https://github.com/remotion-dev/remotion/blob/v4.0.513/LICENSE.md)
- **GSAP3.15.0：A/B。**原JS和版权头随示例、网站和renderer分发。现行标准许可对竞争性可视化动画构建工具有禁止用途；本项目Studio/AI字效的具体能力是否落入该定义须确认，不能因免费就排除。当前包无独立GSAP许可全文，只有包字段/版权链接。[标准许可](https://gsap.com/standard-license/)
- **React/ReactDOM19.2.8、Node24.13.0：**对应MIT/完整通知已在实际包或网站交付树定位。Chromium Headless Shell149.0.7790.0带2,006,659字节`LICENSE.headless_shell`，确实保留大量第三方原文；但未逐项还原其所有子组件版本/源码交付，不能笼统说浏览器部分全部过关。
- **HyperFrames：**当前Setup无其npm运行时；`examples/.../hyperframes/`是作品目录，内含HTML/GSAP等，并非据目录名证明安装了HyperFrames。`assets/design-skills/material-caption.md`引用固定HyperFrames提交；参考文本和直接复制代码/技能须分别核对。根`.agents`只有两份字幕技能被Git跟踪，其他本机设计技能主要是E；如未来源码ZIP额外纳入隐藏目录则重新归A。
- **正文/像素字体：**实测Cubic11 1.451、SourceHanSans2.005、ZCOOLKuaiLe2.001、ZCOOLQingKeHuangYou1.000；SmileySans2.0.1依据本地来源记录。正文/renderer的OFL文件实际存在。SourceHan WOFF2为本地格式转换，需保留修改/保留字体名规则。不能将“用于成片”替代“原字体文件再分发”。
- **QtAwesome字体实际不止Font Awesome。**有Codicon0.0.36、Elusive2.0、FontAwesome5.15.4/6.7.2、MDI5.9.55/6.9.96、Phosphor1.3.0、Remixicon2.5.0。只找到了QtAwesome代码MIT；逐字体原文/版权未完整提供。具体TTF表/版本见 [fonts.json](evidence/fonts.json)。
- **游戏资产：**Balatro目录含press-kit截图、来源为媒体网站的`legendary-canio.jpg`和裁切图册；PSDs/XCFs含蓝色星原录播截图。来源可访问或曾授权做演示不等于准许作为软件素材原件随包免费再发行。应取得书面范围或由作者决定适当的另行交付方式；本轮不删除或改图。
- **GIMP：**完整GIMP不在当前B，但`assets/gimp/2byte-cover-bridge.py`源码和GPL-3.0-or-later声明仍在A/B；保留其既有GPL权利。ag-psd31.0.2压缩bundle及pako/base64-js许可已在B/A，后两者精确版本和构建锁仍待查。
- `speech_en.wav`来源说明为Windows System.Speech合成诊断音频，不是私人录音证据；应补所用语音输出的使用条件，而非误报成真实语音泄漏。README/网页25画面抽样及4ZIP扫描不等于全部历史游戏素材获权。

## 5. 许可材料是否真的随包

**存在：**根Apache-2.0、THIRD_PARTY_NOTICES、`licenses/DISTRIBUTION-STATUS.md`、FFmpeg GPLv3、mpv Copyright、Node全文、MOSS/FireRed LICENSE、部分Python分发许可、80wheel内原文、多数npm许可、正文OFL、Chromium长通知、GIMP插件GPL全文。没有以“缺少所有声明”夸大问题。

**缺口：**PySide6/Addons/Essentials/Shiboken的提取目录只含`LicenseRef-Qt-Commercial.txt`，本机构建wheel的相应目录也只有该文件；它不是已购买商业许可的证明。构建收集器只匹配license/copying/notice前缀，将来遇到GPL-/LGPL-文件名也会漏收。Qt LGPL原文、模块细分/第三方通知与对应源码取得方案需要补；一个泛GPL文本或首页链接不能代替它们。Python运行时、图标字体、GSAP、复杂编解码传递库、模型许可下载材料同样待补。

**自动打包路径：**当前`build_release.py`枚举`licenses/`、spec收集`licenses/`及根`LICENSE/THIRD_PARTY_NOTICES.md`，Inno从payload递归复制，因此新建在`licenses/`下的材料原则上能进入新候选。根目录任意新`NOTICE`/`THIRD_PARTY_NOTICES.txt`不在现有固定根文件列表，不可假定自动进入。`docs/reports/archive/`不在这条打包路径；本审计正文不会自动入包。新的`scripts/audit_public_distribution.py`属于当前脚本目录的宽泛收集范围，后续可把发行无关审计脚本列入明确排除；本轮未改打包规则。

GPL/LGPL所需源码不能仅指向上游main：必须匹配实际版本/补丁/静态库及构建、必要安装资料，让接受者实际取得。公开GitHub程序源码只含自有Python层，不能替代FFmpeg/mpv/Qt/编码库的对应源码义务。

## 6. 分级问题与最小后续路径

| 编号 | 级别 | 具体事项与可行处理 |
|---|---|---|
| R01 | 阻止按当前方案直接公开Setup | PyAV/编码库许可链：保存官方wheel及补丁证据，确认额外授权，或提出匹配LGPL构建并证明播放/导出能力不退化；禁止直接换播放器/删编码能力 |
| R02 | 阻止按当前方案直接公开Setup | GPL专属Qt模块与统一禁止销售条款不相容；先确认实际使用/商业授权。确认纯冗余后可提出最小打包排除，必须做受影响验证；本轮不实施 |
| R03 | 阻止直接公开Setup | FFmpeg/mpv/Remotion媒体库完整对应源码及授权链缺口；具体GPL/FDK链待法律/权利人确认。材料充分时优先补材料，不重构架构 |
| R04 | 阻止无条件许可承诺 | Remotion与GSAP对本项目运行时/下游的适用性未闭合；需明确书面边界或取得额外授权，不能宣称免费即无条件可再分发 |
| R05 | 阻止含这些原件的直接发行 | Balatro/媒体网站参考图、录播PSDs/XCFs等原件再分发权未证明；确认授权范围或提出资产范围调整，保留原文件 |
| R06 | 阻止原样公开整个开发仓库 | 公开源范围未确定，内部档案/真实素材尚未全审；干净commit与Setup未建立一一关系；旧Release附件未审。先确定发布源码树/历史暴露范围及对应源码交付，不擅自改历史 |
| R07 | 发布前材料/小范围修正 | LGPL/Python/图标字体/GSAP许可缺失；保留版权/NOTICE、修改标识；根NOTICE收集路径需明确 |
| R08 | 发布前材料/小范围修正 | Fun-ASR-Nano、Canary tokenizer等许可字段修正；模型许可sidecar和下载回执；MOSS/FireRed代码与权重分列 |
| R09 | 发布前材料/小范围修正 | 清楚限定新的自有授权；Apache旧授权不能追溯撤销；自有GPL桥接插件另行核权。README只修改必要许可语句/链接 |
| R10 | 后续改进 | 清点冗余开发npm工具/测试源、去无必要开发路径、形成可重复组件/SBOM流程；签名和干净VM是独立工程/渠道任务，本轮未扩张验收 |

确定的是文件存在、字节对应、原文内容与当前材料缺口。GPL组合边界、额外商业许可、GSAP竞争用途和素材授权的最终判断不能由本地扫描代替。所有未核实项保留在机器清单的pending/evidence_status中。

## 7. 验证与后续任务范围

[两份原Setup前后哈希一致](evidence/candidate-preservation.json)，[打包入口/锁文件哈希](evidence/build-input-files.json)已保存。本轮重新验证了Setup直接解包/安装树/交付树逐SHA一致、构建快照及479冻结模块、80wheel哈希、PyAV官方wheel及25DLL对应、各二进制版本/configuration/PE链接、扫描与JSON字段/唯一ID。未重跑完整识别/UI/导出测试，也没有把“源码可运行”说成“新Setup已验收”；本轮不存在新Setup。

后续若只补审计/许可文档，检查链接/条款/清单即可。若改入包内容或库，须先给理由与影响，另存新候选并重新SHA，验证启动资源、媒体导入播放、受影响模型入口、短字幕/视频导出和用户配置/模型/工程保留。原候选保留。

[交付校验记录](evidence/final-validation.json)包括JSON、关键原文SHA、本地链接、扫描器防泄漏与防覆盖检查。

后续执行说明见 [LICENSE_HANDOFF.md](LICENSE_HANDOFF.md)。本报告和清单是有边界的发行证据，**不是“绝对安全”“全部合法”或当前公开发布已通过的证明**。
