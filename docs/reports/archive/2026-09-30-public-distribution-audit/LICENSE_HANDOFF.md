# 给后续 Codex 的许可整理交接

本文件是执行入口，不是许可证正文。先读 [REPORT.md](REPORT.md)，再按 [components.json](components.json) 的实际范围处理。604条记录包含重叠层级及待核实条目，不代表604项均获放行。清单是自定义JSON，不是正式SPDX/CycloneDX SBOM。

## 锁定对象与工作边界

- 当前候选：`releases/brand-review-20260930/2ByteASR-Setup-0.2.6-test.2.exe`，993146272 bytes，SHA256 `0d2796a1a2e1de154aa8be02ec1a7b907a2f69386c9660dc81fe0a744c88878c`。
- 主程序SHA256 `d9533a8c54ee391469876b46a6d059d1db0a074b4cbabf3a557711e857eec7d1`；Setup直接解包、交付树和既有安装树的16578项载荷逐SHA一致。
- 构建基础HEAD为`3623f6f39ed2e8e8de3bd6bfd3b7a455a40f0b15`且dirty。匹配的是`tmp/brand-readme-20260930/build-r1/source/`实际快照，不能声称该commit能重现安装包。当前日常EXE是另一份产物。
- 本轮没有变更根LICENSE、README、运行逻辑、依赖、打包规则、模型或用户配置。不得把本轮审计完成解释为允许直接发布。
- 保留旧候选、旧授权与用户数据；不推送、不发布、不改仓库可见性、不改写历史。许可整理也不隐含这些外部操作授权。
- 若后续需要换库、补丁、打包排除或重打包，先说明具体理由、功能影响和验收范围。新候选另存，不覆盖旧包；不通过删除正常播放/导出功能消除问题。

## 先处理的决定

| 优先事项 | 已有证据 | 后续应交付的具体结果 |
|---|---|---|
| R01：PyAV内置GPL编码库 | av17.1.0官方wheel与当前25个DLL全同；FFmpeg8.1.1自报LGPLv3，PE却导入x264/x265；8.1.1-2上游补丁改了GPL检查表 | 向提供者核实此构建的完整授权链，或提出功能等价且许可确实匹配的构建方案。不能靠修改字符串、仅复制LGPL文本或动态DLL位置判定兼容 |
| R02：Qt GPL模块 | Qt6.9.2 DataVisualization、VirtualKeyboard及插件实际随包；对应源头GPL3-only/商业双许可 | 查实际依赖/加载用途、作者是否另有商业许可；若确认为冗余，再提交最小排除提案。若需要它们，明确可用授权路径及对组合程序的影响 |
| R03：编解码对应源码 | 三套FFmpeg库、独立CLI和mpv是不同构建；Remotion构建含GPL与FDK AAC | 各自匹配源码、全部补丁、静态/动态传递库、构建方式及必要安装信息，确认接收者可取得。GPL/FDK组合需提供者或法律判断，不仅补项目首页 |
| R04：产品集成授权 | Remotion4.0.513为产品运行时，GSAP3.15.0原代码随包及示例分发 | 明确桌面软件集成/下游再分发是否获准、资格限制如何适用；Studio是否属于GSAP所指竞争性可视化构建工具。必要时取得额外书面授权 |
| R05：素材原件 | Balatro参考图片、PSD/XCF中的录播截图实际在包内；现有说明未证明原件软件再分发权 | 作者提供明确范围的授权证据，或提出交付范围方案；不要擅删原件，不把做宣传视频的授权扩张为永久无限再分发 |
| R06：源码公开范围 | 当前开发HEAD约1GB且含内部报告；远端main不是对应源码；旧v0.1.5 Release附件未审 | 明确将公开的树、分支、tag、历史和附件，检查剩余媒体语义。不得擅自改历史或把旧附件也标为本轮已审 |

单独进程、动态链接、单独文件夹、第一次运行下载都只是集成事实，不能自行推出免责。GPL组件本身不能再附加禁止出售；若组合构成受GPL约束的整体，也不能写“GPL+禁止出售”解决。独立聚合与紧密组合需要结合真实接口判断。

作者目标可以考虑用于权利完整的未来自有代码/原创资产；第三方、已有GPL插件及此前有效Apache授权必须分别处理。根LICENSE当前Apache-2.0，安装器嵌入相同文本。没有证据支持追溯撤销旧授权；禁止出售的方案应称“源码可见”并准确说明限制，不能自动称OSI意义的开源。贡献者/合作资产权利未确认前，不替作者作完整权属承诺。

## 对应版本原文与材料位置

[upstream-index.json](evidence/upstream-index.json) 保存本轮官方URL、成功/失败状态、原文SHA及取得位置。标有`archive_path`的关键原文已随本内部报告保留；其余临时缓存位于仓库`tmp/public-distribution-audit-20260930/upstream*/`。失败的404不是许可证不存在的充分证明。不同版本或可变main材料仅作线索，不能冒充匹配授权。

| 组件/实际版本 | 原文入口或实际文件 | 应补或保持的材料 |
|---|---|---|
| CPython3.10.11 | [v3.10.11 LICENSE](https://github.com/python/cpython/blob/v3.10.11/LICENSE)；`python310.dll` | 对应PSF历史许可和所含第三方；与C范围私有Python3.10.19/3.12.13分开 |
| PySide6/Shiboken/Qt6.9.2 | [PySide源码许可](https://github.com/pyside/pyside-setup/tree/v6.9.2/LICENSES)、[QtBase许可](https://github.com/qt/qtbase/tree/v6.9.2/LICENSES)；包内`licenses/python/PySide6*`目前只找到商业占位文本 | LGPL/GPL全文、版权、Qt各模块及第三方声明、精确源码/补丁；LGPLv3§4所需库替换与修改调试逆向例外。商业占位文件不证明已买商业许可 |
| QtDataVisualization/VirtualKeyboard6.9.2 | [DataVisualization头文件](https://github.com/qt/qtdatavis3d/blob/v6.9.2/src/datavisualization/data/qbardataitem.h)、[VirtualKeyboard头文件](https://github.com/qt/qtvirtualkeyboard/blob/v6.9.2/src/virtualkeyboard/qvirtualkeyboardinputcontext.h) | 不能列为全部LGPL。GPL3-only或有证据的商业路径；实际使用尚待判定 |
| FFmpeg/ffprobe9.0-essentials_build-www.gyan.dev | `tools/ffmpeg/bin/`；[buildconf](evidence/ffmpeg-buildconf.txt)与[版本](evidence/ffmpeg-version.txt) | GPLv3及实际构建的完整对应源码、编解码库版本、补丁、构建配置；已附GPL全文但源码链不完整 |
| mpv0.41.0-923-g7b8915bc1 | `tools/mpv/`；[版本](evidence/mpv-version.txt)、[构建](evidence/mpv-build.txt) | mpv、FFmpeg N-126125-g1d7b14f61、libplacebo dirty等对应源码。应用为HWND+JSON IPC，未发现libmpv绑定；法律组合边界仍待判断 |
| PyAV17.1.0 / FFmpeg8.1.1 | [PyAV许可](https://github.com/PyAV-Org/PyAV/blob/v17.1.0/LICENSE.txt)、[构建选择](https://github.com/PyAV-Org/PyAV/blob/v17.1.0/scripts/ffmpeg-latest.json)、[实际构建补丁](https://github.com/PyAV-Org/pyav-ffmpeg/blob/8.1.1-2/patches/ffmpeg.patch) | PyAV BSD不覆盖其编码库；x264固定commit已有GPL原文，x2654.2准确原文/额外授权仍缺。先解决R01，不能只增加NOTICE |
| Qt内FFmpeg | `PySide6/avcodec-61.dll`等；avcodec61.19.101、avformat61.7.100、avutil59.39.100 | 此套自报LGPL2.1+；Qt源码/第三方补丁及许可，不套用独立CLI或PyAV结论 |
| Remotion4.0.513/媒体库 | [对应版本LICENSE](https://github.com/remotion-dev/remotion/blob/v4.0.513/LICENSE.md)；`renderer/node_modules/@remotion/` | 原定制许可、资格/不允许用途的准确说明、确认再分发授权；compositor FFmpeg n7.1另列GPL/FDK问题 |
| GSAP3.15.0 | 包版权头、[标准许可](https://gsap.com/standard-license/)及固定版本包元数据 | 保留全文和版权；当前公开网页HTML含已注释旧条款，整理时只引用生效文本；竞争用途边界待确认 |
| React/ReactDOM19.2.8、Node24.13.0 | `renderer/node_modules/`、`tools/node/LICENSE`；[Node对应全文](https://github.com/nodejs/node/blob/v24.13.0/LICENSE) | 保持现有完整MIT和Node第三方材料，确认后续复制不裁掉 |
| Chromium Headless149.0.7790.0 | 实际`VERSION`及2006659字节`LICENSE.headless_shell` | 长第三方文本已经存在，不应报告成全部缺失；仍需复核精确来源、适用对应源码和传递组件 |
| Torch/Torchaudio2.11.0+cpu | `wheels/`80个离线包中包含cp310/cp312版本；[Torch v2.11.0](https://github.com/pytorch/pytorch/blob/v2.11.0/LICENSE) | B内CPU与C下载CUDA分开；依实际wheel逐项取全文/NOTICE。开发venv的cu128许可副本不能作为已附CUDA二进制证明 |
| MOSS代码 | [eda4b9f13f1574765a80438c9797780a9bd48112 LICENSE](https://github.com/OpenMOSS/MOSS-Transcribe-Diarize/blob/eda4b9f13f1574765a80438c9797780a9bd48112/LICENSE) | Apache全文、版权、适用NOTICE；代码和权重分列。当前文件与本地干净vendor commit对应 |
| FireRedASR2S代码 | [4e7d9aaf4482a47cec1724807026b9b151926eb5 LICENSE](https://github.com/FireRedTeam/FireRedASR2S/blob/4e7d9aaf4482a47cec1724807026b9b151926eb5/LICENSE)、[本地补丁](evidence/firered-local.patch) | 5处实质修改须按Apache§4(b)标明修改，不能称未修改；49处只有换行差异 |
| 正文字体 | `assets/fonts/`、`renderer/public/fonts/`及OFL；[实际字体表](evidence/fonts.json) | Cubic11 1.451、SourceHan2.005、ZCOOL2.001/1.000、SmileySans2.0.1原文/版权/来源；WOFF2转换与保留字体名规则 |
| QtAwesome1.4.0所带12个TTF | Codicon、Elusive、FA5/6、MDI5/6、Phosphor、Remixicon，精确版本见JSON | QtAwesome代码MIT不能替代每个字体/图标集许可；补对应版本全文及版权，不按“图标都免费”处理 |
| GIMP桥接插件、PSD bundle | `assets/gimp/2byte-cover-bridge.py`和GPL全文；ag-psd31.0.2、pako/base64-js bundle | 保持插件GPL；完整GIMP未在当前包。pako/base64-js精确版本仍待确定，已有许可保持 |

QtWebEngine、libmpv/Python-mpv、ONNX Runtime、HyperFrames运行时当前B未发现。不要根据历史文档或开发工具目录把它们写入“已附带”。QtPdf/PDFium及独立Chromium仍是实际组件。257份npm清单中包含开发工具，既然文件实际入包，就属于B；不能因package.json标dev而放进E。

## 模型及运行时下载材料

16个工坊资源的完整model ID、固定revision、运行文件路径、来源URL、许可状态已在JSON。不要下载用户模型来重做本审计，也不要为整理许可触发付费推理。

1. 将每个固定revision的模型卡、LICENSE/NOTICE、基础模型与词表许可分别保存为可追溯sidecar；若只有卡片明确声明，记录事实及待核权利范围。下载器目前通常不把这些文件列为`required_files`。
2. `Fun-ASR-Nano-2512@272c57b8…`固定卡为Apache-2.0，与本地lock的Research License不一致；修正需以固定证据为依据，不只改UI标签。`SenseVoiceSmall@3847d57b…`是指向可变FunASR MODEL_LICENSE的自定义条款，不能一并改Apache；要固定条款版本及保留名称等条件。
3. `canary-qwen-2.5b@b1469e1b…`为CC-BY4.0，保留LICENSES/署名/修改说明。Nemotron3 Diarization为OpenMDW1.1；不能合并成一个“全部Apache”的模型声明。
4. FireRedLLM内`Qwen2-7B-Instruct/LICENSE`和Canary的Qwen3 tokenizer许可也要随取得方式保留；本地tokenizer项缺license字段。主模型卡不自动覆盖所有基础资源。
5. C范围uv0.11.7、Python3.10.19/3.12.13、Torch2.11.0 CPU/cu126/cu128及传递下载分别列材料。CUDA依具体wheel核对可再分发文件和条件；未固定的传递版本保留未知，不能编造。
6. B虽没有16个工坊主权重，nagisa wheel确有约40MB词法模型；其附带资源也要查权利来源。

## 最小材料方案与打包注意

先形成可审阅的组件许可目录及冲突处理决定，再更改自有许可。可规划`licenses/components/<name>/<version>/`保存全文、版权、适用NOTICE、来源回执与本地补丁说明；自有授权明确排除第三方，并且不得限制它们已授予的权利。GPL组合冲突不能用排除句掩盖。

`scripts/build_release.py` → `packaging/2byteasr_main.spec` → Inno载荷递归复制，会收集`licenses/`以及根`LICENSE`、`THIRD_PARTY_NOTICES.md`。任意新增根`NOTICE`或同名txt不在固定根清单，不能假定入包。Python许可收集器前缀仅license/copying/notice，可能漏GPL-/LGPL-文件名；修正时保留已有成功构建环境，不顺手升级依赖。

第三方条目应包括：范围A/B/C/D/E、准确版本/revision、实际位置、权利人、原文/NOTICE、是否修改、集成方式、源码或安装资料取得方式、额外条件、兼容性判断及证据状态。不要把本报告整份塞入安装器，也不要把泛项目首页当作对应源码交付。

README最多改必须纠正的许可表述/链接，保留产品介绍、截图和演示。关于页面/安装器/打包元数据若要改，先与最终授权决定一致；现有Apache表达不在本轮被覆盖。

## 只读复查方法与验收

仓库`scripts/audit_public_distribution.py`提供`inventory`、`scan`、`git`、`frozen`、`packages`。输出必须是仓库`tmp/`内的新文件，不覆写证据；无网络、无应用导入，命中值不输出。

```powershell
$auditOut = 'tmp/public-distribution-review-new'
.venv-main/Scripts/python.exe scripts/audit_public_distribution.py inventory dist/brand-review-20260930/2ByteASR --output "$auditOut/payload.json"
.venv-main/Scripts/python.exe scripts/audit_public_distribution.py scan . --tracked --output "$auditOut/source.json"
.venv-main/Scripts/python.exe scripts/audit_public_distribution.py git . --output "$auditOut/git.json"
.venv-main/Scripts/python.exe scripts/audit_public_distribution.py packages dist/brand-review-20260930/2ByteASR --output "$auditOut/packages.json"
.venv-main/Scripts/python.exe scripts/audit_public_distribution.py frozen dist/brand-review-20260930/2ByteASR/2ByteASR.exe --output "$auditOut/frozen.json"
```

`frozen`须匹配Python3.10并有PyInstaller；工具读取归档/代码常量，不执行产品代码。`git`报告的oversized_blobs需另提取到tmp后流式扫描；这轮已补扫3项。不要把跳过、加密、图片、音频或未知文件当作通过。模式扫描不是人工语义/权限有效性证明；本次未验证任何凭据有效性，也未操作外部账户。

只补文件时验证原文、链接、字段及脱敏即可。凡变更入包内容，另建候选、记录新哈希，并验证启动/资源、导入/播放、受影响模型入口、短字幕/视频导出和用户配置/模型/工程保留。保留旧Setup。当前源码运行成功不能证明新安装包通过。

最终收尾仍应分别给“源码公开”和“该安装包分发”结论，逐项关闭R01–R09或明确留待决定；不要将未查明组件自动升级成已核实。旧Release附件、隐藏远端refs及全部历史素材语义是本轮明确未核实范围。
