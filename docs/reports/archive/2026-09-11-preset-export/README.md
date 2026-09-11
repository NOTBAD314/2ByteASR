# 预设、字体和生产压制回归：实测交付记录

本记录保存 2026-09-11 本机实测证据。当前任务仍有未收口项，事实源为 [活动计划](../../../exec-plans/active/2026-09-11-preset-export-regressions.md) 和 [PROJECT_STATE](../../../PROJECT_STATE.md)。旧 HTML 文件曾被可解码检查误判为成功；最终像素检查推翻了该结论，旧数据已保留并标为无效。

## 结论与证据边界

|问题|已证明的根因与修复|验收状态|
|---|---|---|
|字体/样式退化|第一个可重复的 recipe 变化发生在预设应用时：检查器用旧控件重建 shadow，0.5/13 变成 0.78/15。随后 graph 把 Heavy+bold=False 写为400，snapshot写为500。改为明确字段patch，真实字体face/weight贯穿解析和输出。|四范围、重复应用、保存重开、源/冻结样本通过。|
|字体像素不一致|Qt注册字体不等于独立FFmpeg可见。无fontsdir时libass实际选Arial/微软雅黑Bold；另ASS的90按REAL_DIM而CSS90按em，字形大小不等。生产显式加载同一bundled OTF，仅在ASS输出边界按真实font units换算。|真实libass字体选择日志、四文本像素、LIVE/Remotion对照通过。|
|七字自动换行|现有备份17 cue，当前工程20 cue，含split及另行编辑；旧/新同份15字重放均单行，未复现七字换行。发现并移除样式应用暗中拆cue、HTML自动缩字及预览双重缩放。|15字原90px单行通过；不能声称已证明用户七字现象的唯一根因。|
|57517ms: READY|57517ms合法。旧worker已返回raw PTS3451000，但预解码同时置EOF；合成器拿到有效帧后仍无条件因EOF抛错，拿state=READY当错误描述。|真实失败路径已重现。生产改独立顺序解码，退出预览的可替换单帧邮箱；普通及高级57秒全片成功。|
|完整HTML字幕消失|浏览器的`.wt-cue`只有absolute，没有舞台宽高。主题按零尺寸父容器定位到画面上方；旧ProRes四段采样alpha全0。恢复视频舞台默认inset，保留作者CSS覆盖。|源码和最终EXE全片像素可见；LIVE/Remotion真实像素及空层预检测试通过。|

实际字体：OTF family **Source Han Sans SC**，face **Heavy**，full name **Source Han Sans SC Heavy**，PostScript **SourceHanSansSC-Heavy**，OS/2 weight **900**；中文别名含“思源黑体 Heavy”。验证来自本机真实字体表与Qt数据库，未猜测英文名称。作者字号90、scale100%、spacing0、position960/1042保持。15 CJK advance1350px；白色墨迹ASS/CSS均宽1345px，纵向差1px。

旧Qt full-face别名即使requested weight=500，也可能实际匹配Heavy，因此单凭500不能证明宋体。另一个可重复宋体入口是右侧StylePreview直接QFont(缺失名称)：现接入共享解析、提示缺失名称和临时无衬线替代，原始选择不写回工程。只给真实字体表明确证明的旧full-face alias补缺失900/Heavy；显式weight、字号、位置及无法证明的split均不重置。

## 样式全链快照

完整JSON在[evidence](evidence/manifest.json)，没有用截断摘要代替快照：

1. [应用前](evidence/style-before/01-before.json)。
2. [原预设与第一处字段差异](evidence/before-style-diffs.json)、最终冻结读取的[完整预设](evidence/release-native/preset.json)。
3. [旧全部应用后](evidence/style-before/03-all.json)、[新全部应用后](evidence/release-native/all.json)。
4. [旧重开](evidence/style-before/05-reopened.json)、[新重开](evidence/release-native/reopened.json)。
5. [旧实际snapshot](evidence/style-before/06-snapshot.json)、新reopened文件内完整snapshot和resolved font receipt。
6. [旧Remotion props](evidence/style-before/07-composition.json)、[旧ASS](evidence/style-before/08-export.ass)、[新props](evidence/release-native/reopened-props.json)、[新ASS](evidence/release-native/reopened.ass)。
7. [修复后逐字段diff](evidence/after-style-field-diffs.json)：作者style在current→selected→speaker→all→reopened连续边界不变；recipe首次纠正与缓存代数变化单独保留。

字体样式patch仅覆盖预设实际包含字段，缺失不清空；几何需要显式勾选应用。预设操作不使用控件临时fallback/选框宽度，不触发自动拆字幕。范围验证：当前1、选中2、当前说话人10、全部20（带第二说话人的审计复制品）；原内容交付品仍保留原20条文本/说话人/时间/transform。

## 像素证据

- [旧15字透明层](evidence/old-15cjk.png)、[新15字透明层](evidence/new-15cjk.png)：原字号，均单行，不能将它当作“七字已复现”的证据。
- [ASS实际字形](evidence/units-ass.png)、[CSS实际字形](evidence/units-css.png)：依据unitsPerEm1000 / WinAscent1160 / WinDescent288，把ASS渲染值适配为130.32，作者90不变；不能解释成用户字号调整。
- [旧HTML全透明](evidence/html-before-300.png)、[修复后HTML成片第300帧](evidence/html-frame-300.png)。
- [最终EXE原90px、15字Studio画布](evidence/release-native-reopened-video.png)、[字体缺失提示](evidence/release-native-missing-font-window.png)。mpv画面用实际视频抓取，普通窗口截图的黑视频平面不是导出画面。

## 媒体和解码事实

[完整ffprobe](evidence/ffprobe-input.json)、[3453帧实际PTS](evidence/decoded-pts.json)、[旧解码行为](evidence/decode-before.json)。样本H.264，1920×1080，yuv420p，r/avg_frame_rate均60/1，time_base1/60000，start_time0；容器及视频流57.550s。AAC，48kHz双声道，0:v:0 / 0:a:0。CFR；最后三帧PTS3450000/3451000/3452000，即57.500000/57.516667/57.533333s。

没有媒体损坏、worker重启或READY握手串帧的实证。READY来自错误兜底文本，不能把假设写成结论。原协议已有typed length-prefixed JSON/BGRA；本轮未替换预览协议。生产新job拥有独立generation/request身份的顺序PyAV容器，不接收旧预览worker消息。真实源PTS预检检查首中尾、trim边界、57517ms；只允许不超过一个实际末帧间隔的边界钳制，较大越界明确失败。Fraction映射保留ClipTimeMapper现有整数API语义。

原样V1通过严格图证明后直接连续FFmpeg，不走逐帧预览IPC/QPainter/FFV1中间片；多轨编辑仍保留独立顺序解码+QPainter路径，V2覆盖、隐藏V1、trim/移动有测试，未宣称复杂多轨达到普通样本同速。

## 硬件、架构与性能

FFmpeg 9.0 Gyan essentials、GCC16.1；RTX5070Ti 16303MiB、驱动616.56。[build信息](evidence/ffmpeg-version.txt)、[hwaccels](evidence/hwaccels.txt)、[encoders](evidence/encoders.txt)。实际NVENC与CUDA/NVDEC试编码/解码成功，不能仅从列表推断可用。

最终普通路径：CPU持续解码→libass→h264_nvenc→AAC copy→一次封装→完整解码校验→原子发布。h264_nvenc、p4、VBR/CQ20、b:v0、1920×1080、60fps、yuv420p。输入缺失色彩范围/矩阵/primaries/transfer标签，因此没有捏造“保留BT.709标签”。硬编不可用会记录具体原因并用兼容软件preset；HTML编码失败不再静默重做整条极慢软件编码。

同样本CPU解码+ASS6.603s；CUDA解码搬回CPU+ASS6.611s；CUDA无字幕对照6.498s。实测没有烧录收益，保留CPU解码；没有实现或冒充“GPU字幕合成”对照。静态高级样式使用复用的浏览器绘制20张真实透明图、裁掉空白并持续FFmpeg合成，临时PNG总837750字节。完整HTML保留原CSS/动画、两页有界并行、四段ProRes4444透明缓存，2GiB淘汰预算。

以下总耗时包含预检、完整解码校验和发布。CPU为进程树占全机比例，RSS为采样峰值。详细命令、阶段、资源见[benchmark汇总](evidence/benchmark-summary.json)。

|相同57.55秒样本|总耗时|折算总帧吞吐|平均摊销/帧|平均CPU|峰值RSS|
|---|---:|---:|---:|---:|---:|
|无字幕解码再编码|11.88s|290.7fps|3.44ms|12.25%|648MiB|
|普通静态ASS|11.69s|295.5fps|3.38ms|11.76%|659MiB|
|原工程静态高级阴影（附加对照）|29.17s，冷首轮40.10s|118.4fps|8.45ms|7.77%|1257MiB|
|完整HTML/Balatro动效（修复后）|221.48s|15.59fps|64.14ms|12.58%|3897MiB|

平均摊销不是每帧实测延迟，不能据此算P95。普通首个进度约3.50s，编码段6.568s（解码/ASS/编码共同持续执行，约525.7fps）；静态高级绘图16.255s、合成编码7.021s、校验1.731s；HTML逐帧渲染202.631s（2575活动帧约12.71fps，约91.5%总耗时）、合成9.038s、校验1.869s。HTML自身主题是66px微软雅黑外观，与普通90px Heavy效果不同；未降分辨率、帧率或删字幕求速。

旧约五分钟失败来自用户记录，未把它伪装成受控成功基线。普通达成60s目标；HTML没有达成该目标。旧205.11s HTML虽然可解码却无字幕，**不是有效“修复前效果相同”benchmark**；与221.48s的差值不能宣传为提速。真正瓶颈是逐帧浏览器绘制，后续需单独优化并保持图像/动画等价。

未测量项如实留空：严格逐帧P95、独立decode/subtitle/composite/encode时间（FFmpeg内部为流水并行）、各阶段首帧延迟、实际队列瞬时深度、独占GPU3D、物理磁盘吞吐。nvidia-smi为全卡采样而非独占本任务：普通mean Encode26.48%、Decode2.09%，HTML Encode1.42%、Decode0%；VRAM受其他应用影响。进程I/O仅是采样时仍存活进程的逻辑counter，不能当作全任务物理读写。`benchmark_all`解析在[操作时序](evidence/ffmpeg-operation-timings.json)，部分CUDA编码行出现无符号时钟回绕，已标无效，未伪造成P95帧耗时。

## 可靠性和测试

[可靠性实测](evidence/reliability.json)：截断真实媒体副本2.616s在MEDIA_DECODE预检失败；编码器已启动后取消3.430s收口、PID释放、既有目标哨兵文件保留；同job新PID重试11.053s成功。验证临时文件后才原子替换最终MP4，失败不发布伪成功文件。压制进度增加真实视频合成阶段，编码百分比单调。未声称已自动点击冻结UI的取消/重试按钮，也未全面测完所有错误页组合。

定向测试126项通过，逐文件结果与数量见[清单](evidence/targeted-tests.json)。运行环境`.venv-main`；Qt offscreen且配置隔离，真实headed使用正常Studio入口。主要命令：

```powershell
$env:QT_QPA_PLATFORM='offscreen'
# LOCALAPPDATA / APPDATA 指向仓库 tmp 下独立目录
.venv-main/Scripts/python.exe -m pytest tests/test_preset_font_contract.py -q
.venv-main/Scripts/python.exe -m pytest tests/test_ass_font_units.py -q
.venv-main/Scripts/python.exe -m pytest tests/test_web_caption_pixels.py -q
.venv-main/Scripts/python.exe -m pytest tests/test_export_pts_contract.py -q
.venv-main/Scripts/python.exe -m pytest tests/test_video_graph_export.py -q
# 其余逐文件命令与结果以清单为准；renderer目录执行 tsc --noEmit
```

覆盖900存储/稀疏patch/幂等/缺字/保守迁移、四文本实际像素、CFR30/60、30000/1001和60000/1001、VFR、非零start、trim/移动/覆盖/隐藏V1、尾帧和边界。新生产路径不使用可重启预览worker，旧generation不会进入它；未新增假worker重启测试冒充真实IPC重启验证。

扩展回归并非全绿：`test_style_recipe`直接unsafe dict保存、`test_studio_project`3项、`test_effect_dsl`1项、`test_export_field_layout`2项均在48f1f31隔离基线复验到同类失败；`test_p64_studio_runtime_style`3项及Qt原生退出仍未收口，基线尝试因依赖缺失不完整，不能称已证明全部是旧问题。高级编译测试曾硬编码无QApplication时SimHei fallback，现指定真实bundled Heavy输入，保持face/900/size/graph结构断言，4项通过。

## 公开资料与实现取舍

这些资料仅支持公开架构原则，没有声称获得商业剪辑软件内部源码。

- Adobe：H.264/HEVC硬编取决于配置与支持条件；[编码设置](https://helpx.adobe.com/premiere/desktop/render-and-export/export-files/video-encoding-settings.html)。[Smart rendering](https://helpx.adobe.com/premiere/desktop/render-and-export/render-sequences-for-playback/smart-rendering-supported-formats.html)只在支持格式及匹配条件下复用，烧录字幕改变像素，不能整条copy；[Use Previews](https://helpx.adobe.com/premiere/desktop/render-and-export/render-sequences-for-playback/use-preview-files-when-rendering.html)需要有效且合适质量的已有预览。本轮只缓存未变的字幕像素，不复用不匹配画面。
- Blackmagic：[Resolve20 Editor Guide](https://documents.blackmagicdesign.com/UserManuals/DaVinci-Resolve-20-Editors-Guide.pdf?_v=1757574010000) PDF362、431页讨论proxy和缓存Off/Smart/User；[Beginner Guide](https://documents.blackmagicdesign.com/UserManuals/DaVinci-Resolve-20-Beginners-Guide.pdf?_v=1757574013000) PDF591–610页说明Deliver范围、设置、队列与成片核对；[官方codec表](https://documents.blackmagicdesign.com/SupportNotes/DaVinci_Resolve_20_Supported_Codec_List.pdf?_v=1751871610000) Windows7–8页限定H.264/HEVC OS/Studio/GPU支持。代理用于工作流，不能无条件代替全质量交付源。
- CapCut：[公开导出故障说明](https://www.capcut.com/help/export-stuck-at-the-begin)将GPU驱动、硬件编码冲突、空间和源素材列为排查方向；无法由此推断其私有缓存或解码器实现。
- [FFmpeg官方文档](https://ffmpeg.org/ffmpeg.html)：filter graph位于解码和编码之间；GPU帧回传CPU有成本，`-hwaccels`不证明实际设备可用；`-progress`、`-benchmark`、`-benchmark_all`用于观测。本轮做了实际CPU/CUDA对照后选择。libass单位差异由[官方源文件](https://github.com/libass/libass/blob/master/libass/ass_font.c)的set_font_metrics/ass_face_set_size（REAL_DIM）与真实字体表共同确认。

## 提交、产物与尚未关闭的风险

代码分阶段提交：d68c1b9（预设与生产解码）、3ab91f6（交易/冻结审计/可靠发布）、4dbf0c4（ASS真实字体像素）、721a51e（缺字提示与预览）、c482ab2（HTML舞台/尺寸/透明层预检）。[修改文件清单](evidence/changed-files.txt)。最终文档提交在任务最终回复列出。全部本地提交，无push。

最终独立包：`dist/preset-export-release-20260911/2ByteASR/2ByteASR.exe`，commit c482ab2，12,271,084字节，SHA256 `73410368c4cde6369f4c4873cca3fe3d364f5bd0f00a525e68bfb4b7b5ab9c57`；SourceSHA `43b30f04bf04782caf81b580c14c30b3765ce6cc44624b10836d8102e0581f80`。548输入/536原文件/277编译模块/4额外主题资源核对零差异：[Build Truth](evidence/build-truth-release.json)。这是完整onedir包，不能只拷单个EXE。

生产样本位于仓库`tmp/preset-export-20260911/`，源码`native.mp4`、`advanced.mp4`、`html.mp4`；冻结普通`release-native/verified.mp4`；原内容高级交付`release-original/verified.mp4`与`saved.2byteproj`；冻结HTML`release-html/verified.mp4`。最终EXE各生产耗时12.121/31.373/228.746秒，包含界面正常运行，不能替代受控源码基准。完整编码帧数3453、r/avg60、视频音频57.55s；[校验](evidence/output-validation.json)、[最终冻结校验](evidence/final-output-validation.json)。三份冻结成片逐cue核对20个保持段均有烧录像素，首/中/尾观察见[逐cue像素记录](evidence/caption-presence.json)，这证明图层烧录而不是OCR文字验收。源与各输出音频解码SHA256均`373563a9f63657a01d60a343aa9f261d13b10154ed0e566bf6743cd1b82726be`，输入/输出AAC packet count差异是padding处理，不是音轨偏移。

仍未关闭：七字换行首次变化缺少可复现状态；HTML未达一分钟；严格逐帧P95与独立GPU/队列遥测缺失；复杂多轨没有同规模性能基准；预览worker真实重启/迟到响应专项及全部错误页点击未覆盖；扩展历史套件仍有失败。已询问更早失败项目/具体cue时间，未收到补充，保留活动计划，不自动合并用户编辑后的split字幕。用户原工程/配置、识别链、数据schema及默认启动器均未改动。
