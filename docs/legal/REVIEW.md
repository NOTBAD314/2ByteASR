# GPL-3.0-only 采用后的发行审阅

> 2026-10-01最新状态：两封Remotion/GSAP请求已实际发送；作者批准的原生AAC隔离构建/能力比较完成，未采用进产品。前轮未发送/未批准文字以末节状态更新；完整Setup仍未放行。

2026-09-30：作者已正式选择标准 GPL-3.0-only，自有代码从 **0.2.6-test.3** 为界采用；不附加商业限制。根 LICENSE 为 GNU 官方英文原文 SHA256 `3972dc9744f6499f0f9b2dbf76696f2ae7ad8af9b23dde66d6af86c9dfb36986`，项目 only 授权见 [PROJECT_LICENSE.md](../../PROJECT_LICENSE.md)。这项采用已完成，不再征求 S/H/D 条款选择。整个组合的公开发行尚未放行。

[前轮审阅](REVIEW.pre-gpl-20260930.md)、[旧证据](blocker-evidence.json)保留历史身份；其中禁售、待选许可、根文件不改等结论不再作为本轮条件。新工作见[执行计划](../exec-plans/active/2026-09-30-gpl3-migration.md)。

## A：原冲突理由撤销，不等于依赖全面合规

- GPL 覆盖组合无法附加禁止销售这一冲突原因已经撤销。GPL §4 允许收费，§5/§6 规定修改及源码交付，§10 禁止进一步限制。保留当前 PyAV17.1.0、FFmpeg、CPU x264/x265、mpv 和渲染功能；仅为旧禁售目标设计的去 GPL wheel、去编码器和购买授权路径暂停。
- QtDataVisualization/VirtualKeyboard 的 GPL3-only 不再因主项目禁售而不相容；仍保留已证明冗余的四文件排除。其他 Qt 模块按原 GPL/LGPL 路线和例外分别履行，不能统一改标签。
- `opaque=True` 实验的功能证据保留；它不是 GPL 迁移需要的业务改动，本轮不改重封装调用。

## B：可独立完成的处理

- 标准 GPL 原文、独立 only 范围声明、三语 README 许可段、贡献规则及自有 npm 元数据同步；第三方全文、版权和 or-later 声明保留。
- 历史自定义草案保留带醒目标记的原文和旧路径指针，退出当前许可入口。贡献者不转让版权，不授予作者任意闭源重新授权。
- 安装器 LicenseFile 绑定载荷 LICENSE；主界面与 Studio 共用设置中的三个本地入口，离线显示 GPL、第三方声明与本版本源码交付说明。
- FireRed 五文件修改标记和组件权利人纠正继续保留。实际新包状态以最终安装验收回执为准，旧 Setup 不会被这些源码修改自动更新。

## C：对应源码的当前关闭范围（2026-10-01更新）

新补充源码的原始URL、官方/配方校验值、文件大小及归档校验见 [supplement-20261001.json](../../licenses/source-materials/supplement-20261001.json)。实际归档另存 `releases/gpl3-20261001-source-supplement/source-materials/`；没有覆盖 test.3 的旧三个附件。Qt 1.1GB 源码作为发行附件输入保存，不塞进 Git 或安装目录。

| 对象 | 实际证据与本轮结果 | 还缺什么；满足即关闭 |
|---|---|---|
| PyAV17.1.0 / FFmpeg8.1.1 | 固定8.1.1-2 Windows构建归档的libx264-165.dll与wheel DLL同SHA `71900781…3580d`，其固定配方输入b35605ace3ddf7c1a5d67a2eb553f034aef41d55；关闭README32c3b801造成的版本怀疑。x265原4.2归档的x265Version.txt写明4.2+1-e444744；与完整commit e444744c03978c1fb4e037168967020cf2648427 的408文件除版本元数据外相同。关闭x265源包版本失配怀疑。11项其余Windows配方源码全部SHA匹配，Opus改从官方Xiph取得相同SHA | 尚缺随wheel分发的MSYS2 libgcc/libstdc++/winpthread/libiconv/zlib等运行库的准确包版本、适用例外/原文和需要的源码。固定构建脚本、FFmpeg补丁已提供；不再要求为旧禁售目标改LGPL或购买编码许可。取得实际包身份及其对应材料即可关闭，不要求逐个重编译或字节一致重建 |
| Gyan FFmpeg/ffprobe9.0 | 已采实际--enable-gpl/--enable-version3/--enable-static配置，无nonfree；补9.0官方基础源码 | 该Gyan构建的静态依赖版本/源码、补丁与构建脚本仍缺。具体涉及配置启用的gnutls/gmp/libass/freetype/fribidi/harfbuzz/x264/x265/xvid/aom/vpx/vidstab/rubberband等及其传递输入。9.0基础包不是整个静态程序的对应源码。需构建方提供准确输入清单和材料，或经批准另建同能力版本；后者需字幕、CPU x264/x265、音频、透明合成和现有硬件入口比较 |
| mpv0.41.0-923-g7b8915bc1 | 补mpv完整commit 7b8915bc1d04c7e1b61184e00c7fbfaab1911e75及嵌入FFmpeg 1d7b14f61d66fdf18f15204c613df9d65396c319源码，实际版本串一一对应 | 仍缺构建配方、完整链接依赖及libplacebo v7.371.0 / v7.360.0-111-g22ee762-dirty的dirty修改。需该构建者的revision/补丁及必要构建材料，不能用最新libplacebo替代。未更换播放器 |
| Qt/PySide/Shiboken6.9.2、QtPdf/PDFium及Qt媒体FFmpeg | 官方Qt完整归档SHA `643f1fe3…279c`与PySide/Shiboken源码SHA `9ec08746…922d`均已验证；Qt归档含qtwebengine/PDFium，不能因运行时裁掉WebEngine就忽略QtPdf依赖 | 不再将“尚未下载对应版本源包”列为阻断。需要把实际wheel构建配置/补丁、QtMultimedia所附FFmpeg构建输入与此源码对应；选择适用GPL/LGPL路径并提供必要替换/调试说明。没有实际修改证据时，不凭空假定存在未公开补丁；未做库替换试验只是验证范围，不单独等同许可证违规 |
| Remotion compositor4.0.513 / FFmpeg n7.1 | 保留16媒体文件固定来源链、x264 b35605a及x265419182243源码。补fdk-aac-free2.0.0归档，匹配Fedora f33 sources的完整SHA512；原NOTICE已附。它与固定构建配方名称/版本相同，但配方未给原下载哈希，未冒称整套可复现构建 | Windows预编译x265库的构建参数/本地补丁、其余静态库及Rust helper组合适用授权仍缺。接续轮已补准确Rust helper、构建文件和锁定Cargo源输入，源文件缺失关闭（见后述增补），不再重复列缺。FDK的GPL组合问题见下节；源码补齐不能代替组合许可 |
| Chromium149.0.7790.0及其他原生运行库 | 原实际身份/完整通知证据继续保留，没有重新归为MIT | 按各个内含组件实际许可确认应交付的源码/补丁及构建来源；BSD/MIT/Apache本身并不一律要求第三方重编译或提供整个工具链。MSVC系统组件的再分发权与GPL系统库例外分开判断。仍未完成的版本对应列在SOURCES，不以“所有工具链未重建”笼统拦截 |

GNU GPLv3 §1 的 Corresponding Source 包含控制编译/安装及修改所需源码和脚本，同时排除未修改通用工具及符合定义的System Libraries；§6的源码交付不要求重建哈希相同。这里的缺口是实际构建输入、补丁或交付缺失，不是未做第三方全量重编译。

## D：GPL 组合兼容性和第三方权利仍阻断

### Remotion 运行时（独立于 compositor 媒体库）

`renderer/service.mjs` import `@remotion/renderer` 并 `renderStill`；生产 `render-overlays.mjs` 的 `renderMedia` 输出 ProRes4444透明字幕层；`advanced_renderer.py`启动该入口。React/TS组件与Remotion API共同构成运行时，不是仅分发渲染输出。固定[4.0.513原文](https://github.com/remotion-dev/remotion/blob/v4.0.513/LICENSE.md)及[本地全文](../../licenses/materials/remotion/4.0.513/LICENSE.md)的 Free License 有实体/员工数资格，Disallowed use cases 限制其衍生品销售/出租/许可，Company License 延续用途条件。

这些条件不能同时当作 GPL §5(c)/§10 所要求的、对整个覆盖组合所有接收者均可行使的无额外限制权利。**明确：现有Remotion条款本身不是GPL相容授权；是否这一整体依法构成单一派生/组合程序仍需具体法律判断，当前不按“独立子进程”放行。** 最小路径是取得覆盖此真实集成和下游GPL再分发的相容授权，或另行批准有法律及技术依据的边界/实现方案。普通Company订阅不当然解决。影响预览和透明字效导出；验收需授权覆盖下游及最终代码组合，保持同作品透明度、字幕完整性及合成能力。本轮未联系/购买/加链接例外。

### GSAP3.15.0

`renderer/src/components/WebThemeSubtitle.tsx` 与 `webThemeMotion.js` import/执行 GSAP，另有网站/示例内嵌。固定[官网条款与FAQ](https://gsap.com/standard-license/)及[本地原文](../../licenses/materials/gsap/3.15.0/standard-license.txt)明确允许AI产码和商用；垂直字幕工具可能属于允许用途，这点不改为禁止。条款 I–III 仍限制特定无代码竞争工具用途和相关逆向，VI纳入Webflow服务条款。**现有用途也许允许，不代表该许可授予所有GPL下游修改/用途权利。** 与GPL覆盖JS紧密结合后，额外用途/逆向限制与GPL §10权利不相容；具体组合派生范围、独立网站与应用的范围须分别审阅。最低处理为取得覆盖此组合及下游权利的相容授权或经另行批准调整实现边界；不能只让作者“接受风险”。本轮不删除字效或改变下载时机，不擅设例外。

### 可直接交给权利人或法律顾问的问题（无需再次全面审计）

**Remotion 4.0.513：** “AI生成/个人免费制作视频即违法”关闭：Free License允许符合资格者制作商业视频。但这不是允许全部GPL下游再分发运行时的依据。给Remotion权利人的具体问题：本项目复制未修改的4.0.513 npm运行时和compositor，React组件直接调用API，经本地Node进程预览并导出透明字幕；接收者可以修改项目、收费分发且可能超过3名员工。是否可授予覆盖这些接收者的复制、修改、组合、商业再分发和必要再许可权，且不附Free License资格/Disallowed use cases限制？仅购买作者自己的Company License是否覆盖这种下游分发，若是，请指出具体条款。给法律顾问的问题：这些同一bundle的React/Remotion代码、Node服务协议及Python宿主中，GPL §5(c)覆盖的组合边界具体到哪些文件？请据实际导入链判断，不能仅以进程分离认定聚合。

**GSAP3.15.0：** 官网明确允许AI产码；垂直工具不因“AI”标签自动成为Prohibited Use，这项旧疑虑关闭。原文I–III的竞争产品用途/相关逆向限制仍不能当作GPL §10无进一步限制的权利。给Webflow/GSAP的问题：本地字幕编辑器仅用于视频中文字动效，用户可导入/编辑生成HTML，GSAP经WebThemeSubtitle.tsx→webThemeMotion.js执行；这是否属于禁止的可视化动画构建工具，还是FAQ所述允许的垂直工具？若允许，其许可是否同时授权项目以GPL对外分发这套紧密组合，并允许下游GPL修改/收费分发及原文限制的用途；能否提供明确书面授权范围？给法律顾问的问题：仅独立网站嵌入、生成输出、及应用中共同JS bundle三种情况分别落在哪个GPL覆盖边界。标准条款不相容与具体组合边界判断是不同问题。无需给已生成输出额外套GPL。

**compositor编码库另列：** 已实际读到[fdk-aac-free2.0.0原NOTICE](../../licenses/materials/remotion/4.0.513/fdk-aac-free-2.0.0-NOTICE.txt)，不是从包名推定普通FDK。§2要求完整通知、免费取得完整源码并限制版权许可收费，§3未授予专利权且有相应使用条件；[GNU对FDK许可的官方判断](https://www.gnu.org/licenses/license-list.html#fdk)为与各版GPL不相容。固定FFmpeg配置同时包含GPL x264/x265与libfdk_aac；移除configure的nonfree检查不改变许可。因此当前媒体混合构建不能凭现有条款按GPL组合放行，需权利人提供覆盖具体组合的额外权利，或另建保持能力的相容媒体构建。

最小技术备选已经收窄：保留ProRes4444、PNG/RGBA透明帧与x264/x265；以FFmpeg原生AAC取代该构建中的libfdk_aac，并同步 `@remotion/renderer/dist/options/audio-codec.js` 的aac→libfdk_aac映射及源码补丁。只有编解码表、透明首尾帧/alpha、时长/音画同步、音轨布局、同样本AAC质量及主流程导出比较通过后才可采用。当前未实施这个替换，不删除整套特效。即使媒体构建解决，也不能自动解决上面的Remotion JS运行时授权。

### 素材、贡献及模型

2026-10-01作者明确答复两组原件**没有再分发授权**，同意替换图像并保留功能。实际test.3中 `assets/design-references/balatro/reference-atlas.jpg` 是含六个外部来源的拼图，manifest列六来源不代表六张原文件均随包；本轮实查该目录只有manifest和atlas。`caption_style_reference.load_reference`将其用于真实字效参考，不能当纯开发素材删除功能。已新写 `original-material-study.svg`并重出atlas，保留七类别/路由/哈希校验，来源字段标识为原创示意，未使用旧图采样。

`assets/cover-templates/sample-{1,2}.psd/.xcf/.png`、`sample-{1,2}-gimp.png`原含蓝色星原录播帧；一次录播授权不足以覆盖原件分发。新 `original-valley.svg/.png`替换实际背景，PSD及XCF各保留6图层、模板ID、背景/标题/副标题槽位、画布尺寸及可编辑文字。真实GIMP3.2.6写入、保存重开及PNG预览已验证。旧素材副本仅在tmp和旧发行包，未覆盖旧包。新test.4配对源码及实际安装树均包含替换件；17199个安装载荷逐SHA一致，因此这两组原图的当前候选分发问题已关闭，旧包/旧历史仍不在准入范围。

既有OFL字体、FireRed/MOSS和已验证声明不重审。接续轮作者确认无外包或主动复制代码；记录为无已知外部代码贡献，撤下原笼统待确认问题，不把AI来源不确定当作已发现复制。最新品牌事实为朋友绘制并允许商用，作者不反对下游使用；此前购买说法撤回。纯源码范围延续排除独立原件，正式资源保持；仅朋友对下游原件复制/修改/转发范围缺具体证据。单一Git作者不作为独立权利证明。

模型代码、权重、词表原条件见 [MODELS](../../licenses/MODELS.md)。FunASR/SenseVoice条款归属和部分卡片/锁字段错误保持待查；首次下载不自动免义务。GIMP桥接原GPL3-or-later、字体OFL、FireRed/MOSS Apache2等继续保留各自原文。

## 历史范围与放行条件

作者表示未向第三方交付旧Apache/MIT版本；不据此抹去历史文本或推定所有历史远端资产已审查。旧 test.2、brand、i18n 三种二进制分别保留身份，不能拿新版GPL声明追溯重标。首次公开策略已记录正式GPL摘要，阻断理由改为上述 C/D 和可见历史/素材范围；不再要求作者重新选许可或另建仓库。

前轮导出失败原样保留，但不再把它当作本轮未查根因事项；本轮验证见下表。未覆盖长时播放、全模型矩阵或第三方全部重编译；这些范围本身不自动构成首次公开的阻断。正式许可证入口完成与公开发行放行是不同结论。

## test.3 迁移轮交付记录（历史；新增结论以下节为准）

最终配对附件位于 `releases/gpl3-20260930-r2/`，完整哈希和脱敏结果见 [迁移证据](gpl3-migration-evidence.json)及该目录 `release-artifacts.json` / `SHA256SUMS.txt`。版本0.2.6-test.3/channel gpl3-internal-20260930-r2；基础HEAD9e2e632a且dirty，SOURCE_SNAPSHOT逐文件保留实际修改，不能只用该commit重建。源码指纹e2de2a8d…6be929b，EXE b7570d9d…dce4ab。

主源包与第三方材料包已实际生成、解压至全新目录并逐SHA检查，从该目录实际运行PyInstaller成功。复用现成Python构建环境，未完成所有第三方源码重编译。深目录的Inno编译在260字符路径失败；完整载荷复制至较短路径并逐SHA一致后，源包中的安装脚本成功生成新Setup。失败产物和第一批预检源包保留且明确不属最终附件。

真实新Setup安装至中文临时目录退出0，17194载荷文件逐SHA一致，仅多安装器卸载文件。安装器内部嵌入License.txt、安装目录LICENSE和GNU官方文本完全同SHA。四个Qt目标文件确实不在新包，Windows平台插件保留；FireRed五文件标识、全部所列原许可材料实际入包，历史草案不入包。主界面/Studio共用离线入口在源码、冻结EXE和安装EXE分别通过28项同场景验证，不相加为独立覆盖。构建核对940输入、927原文件、489编译模块零差异。

安装后工坊UI通过，未下载/推理模型；真实媒体/字幕导入、保存与进程重启恢复通过，四种字幕格式回读通过。实际mpv在1.2/2.7秒取得正确字幕。UI生成4秒100帧960×540 H.264视频，完整解码及两段中文字幕截图通过；随包CLI另生成1秒25帧CPU HEVC并完整解码。**导出UI整套未通过：processed_preview_changed失败；对哈希锁定的旧i18n EXE用同一4秒输入也在同一断言失败、同样成功生成视频。** 未改门槛或把失败算通过；断言后的输出播放器/返回流程没有执行到，不声称已验收。

选定媒体/Qt运行二进制与i18n基线比较107项相同，仅缺已批准的四项Qt文件，没有替换播放器/编码库。实际Windows系统IME未实按，只验证Qt中文提交事件；长时播放、真人听感、全模型推理、全新机器依赖重建和新的透明Remotion效果比较未完成。渲染运行时未更换。

旧brand/test.2/i18n三份Setup本轮末SHA均保持。另一任务在本轮更新日常EXE为support-daily-20260930（也显示test.3），本轮不覆盖、不混认；对照使用其保留的原i18n目录并先验f4247c68…哈希。最终GPL候选以此处完整SHA和channel识别，不能仅看版本号。

源码附件扫描及变更文件复扫未确认有效作者秘密；上游公开搜索key/沙箱token权限未测试，开发验收代码中的固定个人路径尚需公开范围清理，媒体语义未全审。第一轮原始扫描与脱敏分级回执在tmp/gpl3-migration-20260930。未上传公共扫描服务、未撤销账户凭据。公开放行仍被本文件C/D及历史/素材范围阻止；不是GPL尚待作者确认。


## 2026-10-01 定向处理结果：test.4 已配对、未放行

保留test.3三个附件并复验原SHA；GPL原文及三语README也未改。仅将这轮素材和必要许可材料增量覆盖到哈希锁定的test.3源码树，再生成独立 `releases/gpl3-20261001-r3/`。新主源ZIP全新展开后真实构建，Build Truth核对948输入、935原文件、489编译模块及8主题资源零差异；基础HEAD仍是9e2e632a且dirty，不能称干净commit或可复现第三方构建。新Setup为 **0.2.6-test.4 / gpl3-internal-20261001-r3**，SHA256 `f7ae11dd70097b810d1ba573c86e710144c4825decac43f47f37119cfec0ccbf`。四个附件的完整身份见[发行清单](../../releases/gpl3-20261001-r3/release-artifacts.json)，脱敏检查值见[本轮证据](test3-public-gates-evidence.json)。第三方源码补充ZIP是17个准确来源归档，明确仍是部分对应源码，不冒充全部履约。

| 剩余问题 | 实际证据与处理结果 | 还缺什么；关闭条件 |
|---|---|---|
| 两组无授权图像 | 原创SVG/atlas及PSD/XCF背景替换实际入test.4；模板6层、槽位、可编辑文字保留，真实GIMP保存重开。相关12测试通过。原Balatro指导语额外测试18通过、6个既有逐字断言失败保留 | **本候选这两组原图问题已解决**。旧素材/附件/历史不因此获准公开；未据此批准其余品牌或第三方内容 |
| `processed_preview_changed` | 4秒场景8个时间点约53ms集中交付，80ms最新帧UI定时器合并显示，原“>2个可见时间点”断言仍失败。外部诊断明确保留整体false，同时独立执行完成页、100%、音频输出、返回编辑、字幕恢复。test.3安装EXE和test.4最终EXE用12秒场景执行**未改的原断言**均通过 | **根因和后续遗漏验证已解决**；不声称原4秒用例通过。12秒成片300帧H264/AAC完整解码，1.2/2.7秒字幕正确，新旧两帧逐像素一致；音轨相关系数0.99999907。mpv音频设备实际非静音输出且记录同步值；未冒称人工听感 |
| 独立Windows首次模型流程 | Windows11 Home，无Git/Node/uv/FFmpeg开发安装，仅系统PATH；有VC++运行库和旧test.2，因此是无开发依赖独立机而非刚装OS。test.3正常工坊从空模型配置冷下载/建Python3.10.19+Torch2.11.0CPU+FunASR1.4.1，SenseVoice真实读取5.974秒随包语音并返回文字。系统微软拼音候选/提交“中文测试”、保存、正常进程重开、SRT和6秒150帧视频导出完成，音轨相关0.99999529 | 已验证该模型准备与真实推理及后续编辑输出；**识别来自工坊真实自检音频，精确返回文字导入为编辑夹具，尚未证明从首页批量识别按钮到工程的完整串联**。test.4重复模型GUI审计在按钮命中断言失败、模型步骤未执行，不能计通过；当桌面可交互时补首页单文件识别串联及新包模型入口即可关闭此剩余范围。深路径曾触发ANTLR WinError206，正常深度成功；不推广为任意路径支持 |
| 升级/卸载保留 | test.3→test.4实际Setup退出0，安装17199文件全部同SHA。升级前34个真实隔离数据文件不变；卸载退出0、主EXE消失，扩大记录的37文件全部不变，涵盖模型/下载回执、配置、工程、SRT/视频、managed Python/锁文件及安装目录用户自建文件 | **本次隔离数据保留验证已解决**；非所有可能自选路径/旧版本矩阵。验证后恢复同一test.4 QA安装，未操作日常安装或真实用户目录 |
| 新许可入口复查 | GPL原文/第三方入口与页面标签实际打开；现有审计24/26检查true，两个源码文档断言仍写死test.3，实际文档已是test.4 | 保留失败，不能写“28项全部通过”。属于审计期望版本过时；下一次变更审计时应按构建身份取期望版本，补其断言后未执行的离线源码文档检查，不改已封存包来伪造通过 |
| 组合权利及对应源码 | C/D节逐项证据继续有效；PyAV两项错误版本怀疑、Qt/PySide基础源码缺失已关闭；FDK原文及精确源包已补，反而确认混合构建冲突 | **仍阻断**：Remotion/GSAP具体组合授权或明确法律边界；FDK额外权利或另行批准的同能力构建；C节列明的准确剩余输入/补丁。无需再选项目许可，也不以未逐库重编译为阻断 |

### 本轮敏感信息覆盖及明确边界

test.4主源ZIP共16167文件，与已扫描test.3相比16140同SHA；27个变化文件及快照索引重新扫描，新增图像/PSD/XCF的元数据也检查，两项文本命中均为上游署名邮箱。冻结EXE解包2333成员、无读取跳过；61条命中为署名、解析私钥头的常量、示例URL/报错文字和上游构建路径等，`runtime_fixes_audit.py`路径是“测试用户”示例。实际安装17199文件与已检查载荷逐SHA对应。没有检出可确认有效的作者秘密，也没有联网验证密钥、撤销账户或向公共扫描服务上传。

新增17个上游源码归档扫描288557文本流；17326条规则命中多数为版权邮箱、TLS/Chromium/BoringSSL测试密钥、示例/解析常量，**不是17326个有效泄漏**。官方/固定配方SHA相同证明未掺入作者本地数据；240个嵌套归档未递归展开、非文本/编码隐藏内容和所有上游公开token权限未逐项确认。保留分类统计和原件哈希，不把规则命中自动列“安全通过”。

准备公开范围仍需定点处理：`licenses/source-materials/build-records/dll-probes.json`、`pyav-avutil.json`保留本地路径；`tests/data/p9a_r2_deepseek_raw_responses.json`、`tests/fixtures/p14_real_task_report.json`仍有历史任务/开发路径，建议从公开快照排除无构建必要的原始任务记录或做可审阅脱敏，不能把删除当前文件当作历史清理。Remotion Algolia、Transformers CI沙箱token及Codecov参数为上游公开配置线索，权限未测试，不能归为作者泄露。此前Git本地历史审计继承；本轮没有新增授权公开任何旧refs/Release附件，也没有宣称远端全部历史可见。

贡献事实已由接续轮作者答复更新：无外包/已知复制，AI来源未核实；此前“品牌购买”说法已被作者最新答复更正为朋友绘制并允许商用；作者不反对下游使用。纯源码副本暂不提供这些独立原件，正式Setup不改图标；朋友允许下游复制/转发原件的范围尚无具体证据，仅保留这一资产问题。

**公开判断分开：** 本轮这个完整源码ZIP含预编译npm/原生运行组件，受C/D及上述公开范围约束，**尚不能整体放行**；这不否认作者自有、权属已确认的纯源码可按现行GPL公开。完整Setup也因C/D尚未放行。下一步是这些具体缺口，非再次全面审计。未推送、发布、改变可见性或重写历史。


## test.4接续：渲染路线决定稿（仅分析，未采用例外）

当前有效授权仍为GPL-3.0-only，无链接例外。依据[GPLv3 §7](https://www.gnu.org/licenses/gpl-3.0.en.html#section7)、[GNU GPL-incompatible libraries FAQ](https://www.gnu.org/licenses/gpl-faq.html#GPLIncompatibleLibs)及[插件/紧密通信说明](https://www.gnu.org/licenses/gpl-faq.html#GPLPlugins)；本轮通过官方网页读取副本，既有Remotion/GSAP版本原文不重复采集。以下是具体代码关系上的可行性分析，不是法律审查通过。

| 路线 | 可以决定的实施方向 | 仍然需要的事实/权利 | 对功能和下游的影响 |
|---|---|---|---|
| A1：无例外GPL＋额外第三方权利 | 保持现有API/渲染链，向Remotion/Webflow请求覆盖此组合及GPL下游的额外授权 | 需有权人明确覆盖复制、修改、分发、接收者收费改版/大于3人企业及必要再许可；作者自身Company订阅不足。FDK另行处理 | 功能变化最小；授权须实际可传给下游，不能只给作者账户使用权 |
| A2：无例外GPL＋真正独立作品边界 | 请法律顾问按实际进程协议、JS bundle和数据结构确定哪些确是独立聚合；若需要技术调整先提出变更再批准 | `renderer/service.mjs`、`render-overlays.mjs`直接调用Remotion，React共享API；`WebThemeSubtitle.tsx`/`webThemeMotion.js`与GSAP处于相同JS执行链。Python启动Node并不自动证明独立；尚无确认边界 | 若仅改变文件夹/下载时机，不解决问题。合法独立组件仍要满足自己的分发条款；下游不可误认为所有内容GPL |
| A3：无例外GPL＋相容实现 | 经作者批准后，以可按GPL组合的渲染实现承接现有作品协议；可评估Chromium逐帧捕获＋相容FFmpeg与标准Web Animations/CSS/自有时间轴，保留原编辑/特效能力 | 需精确许可证与技术验证，不能因技术名称推定相容；Remotion API驱动组件、GSAP时间/seek/入退场须有等价实现 | 改动最大；旧作品加载、逐帧seek、字体/透明层/混合、视频音频导出逐项比较。当前未删除或改造特效 |
| B：GPLv3 §7窄链接例外，仅备选 | 只可能对作者拥有相应版权的自有文件增加有限的组合许可，明确库名/版本范围、边界文件及例外涵盖行为；主GPL全文保持 | 必须先确认其他GPL作品参与范围及其权利人是否已给同类许可；并取得Remotion/GSAP自身允许当前产品/再分发的依据。**作者的例外不是第三方授权** | 自有源码仍GPL；第三方保留各自限制，接收者可能需Company许可。§7允许接收者移除额外许可，修改贡献者不自动必须授予同样例外；不能承诺所有改版均能继续捆绑这些组件 |

**B的实际权限边界：** 作者本轮声明自有代码没有外包或主动复制，故其确实拥有版权的自有代码可作为例外候选；声明不取得第三方权利，也不证明每段AI输出具有独创性。不得将 `third_party/`、vendor、外部库或朋友绘制的第三方图标纳入“作者授权全部内容”。候选范围需按实际涉及的 `renderer/src/`、Node入口及Python渲染接口文件清单界定，不能写“所有依赖均可链接”的总括条款。本轮未起草成有效许可、未修改PROJECT_LICENSE，也未选择B。

**其他GPL代码参与：** `av` Python绑定实际加载启用GPL的FFmpeg/x264/x265，test.4实际为独立`mpv.exe`通过HWND/JSON命名管道嵌入，**没有libmpv/Python-mpv绑定**（前轮动态加载说法缺少依据，已更正；下节有载荷/冻结代码/运行回执）；其GNU许可来自各自权利人，作者不能为它们加例外。已证实的库链接链为Python/PyAV→FFmpeg/x264/x265；若该链与Node渲染被认定为同一GPL覆盖组合，自有接口例外不足以解除第三方GPL要求。独立mpv.exe是否参与这个覆盖组合须按实际通信另判断，不再作为Python内部libmpv已链接的事实前提。Qt/PySide可适用LGPL的部分须履行其条件；不能假设整个Qt都可任选，也不能把保留的GPL-only部分视为已获作者例外。独立GIMP进程中的GPL桥接不因同目录自动属于JS渲染组合，但它的原GPL不可覆盖；FFmpeg独立CLI与其内部静态组合分别分析。compositor内部FFmpeg+x264/x265+FDK冲突无论A/B都保持，作者没有相应媒体库版权。

**提交外部确认的最小证据包：** 固定Remotion4.0.513/GSAP3.15.0原文、本地导入/调用文件及各入口用途、当前二进制配置和来源链、拟分发结构与GPL3-only声明。权利人问题沿用D节，追加：“如果项目仅对其自有部分授予§7窄例外，您是否允许按原许可捆绑这些版本、向所有接收者交付其源/运行文件，并允许他们转发完整产品？具体哪些接收者需单独签约？例外不能授予的权利应逐项列出。”法律顾问问题追加：“请分别判断Python/PyAV链接链、独立mpv.exe的HWND＋JSON IPC关系、以及Node/Remotion/GSAP的覆盖边界，列出需另获授权的GPL权利人；不是仅审一份自有例外文字。”未自动联系、购买、接受合同。

### 媒体构建准备方案：尚未批准实施

现有媒体输入固定 `rust-ffmpeg-splitter` commit `39ddfbb2283857327c5f31635059c399eaab7b4c`，由`rust-ffmpeg-sys` `e20f3b7d15db0386e1ab62cb107ca6bab0cd79ae`来源记录和16文件SHA对应；不要拿PyAV/系统FFmpeg同名DLL替换。仅在作者明确批准所选渲染路线及媒体技术方案后开始构建。

1. 从该配方复制到独立构建目录；移除 `compile-ffmpeg.mjs` 的 `enableFdkAac` import/调用、`--enable-libfdk-aac`及`--enable-encoder=libfdk_aac`，不应用绕过nonfree检查的FDK补丁。保留已有原生 `--enable-encoder=aac`、GPL x264/x265、ProRes4444 `prores_ks`、PNG/RGBA、PCM/Opus和其他原有启用能力；不直接编辑安装包DLL。
2. 若保留Remotion运行时，应在对应4.0.513**可编辑源**的音频codec映射处修正aac→libfdk_aac逻辑，重新生成其发布JS，并记录源补丁和构建过程；实际现包位置为`@remotion/renderer/dist/options/audio-codec.js:33–34`。不能只改dist文件而漏给源码，也不能在Remotion授权未解决时宣称该修改能分发。若选A3弃用Remotion，避免先重建将被弃用的compositor链。
3. 输入冻结清单：FFmpeg n7.1；x264 b35605a；x265419182243的**实际预编译构建信息或经批准源码构建**；zimg/dav1d/aom/vpx/Opus/LAME/zlib及其配方下载revision和SHA；MinGW交叉工具链版本、Rust target/toolchain、Cargo.lock内3个git依赖及crate校验值。当前未闭合的输入不得默默改成latest。新构建产物按新路径/标识整体部署到隔离候选，记录导出符号/PE依赖和构建配置；与旧16文件集合及调用者ABI匹配。
4. 采用验收：保留旧包作对照，比较编解码/格式/filter清单（仅预期移除FDK实现名；AAC输出能力保留）；同一实际模板完成透明ProRes4444首/中/尾帧alpha、透明/不透明边缘、PNG/RGBA通路；H264/H265 CPU输出、AV1/VP8/VP9/Opus及实际启用硬件入口分别记录能力/实测范围；有硬件才可标硬件通过。
5. 字幕完整性、seek/帧时序、输出时长、全文件解码、音轨数/声道布局/采样率、静音区、音画同步必须与原能力比较。原生AAC与FDK不是字节同一编码器，需预定码率档的语音/音乐/瞬态样本与听感或客观质量依据；不能只看编码成功，也不要求哈希相同。启动/预览/模型入口及受影响短字幕/视频导出随新候选复核，保存用户数据。任一能力退化先报告，不以删除功能解决。

### C节剩余材料的准确外部请求（未发送）

可直接将以下各行作为给该构建者的请求正文，附所指回执与二进制SHA，不附作者私有工程/日志。请求已有构建材料，不要求对方提供不存在的本地补丁或保证位相同重建。

| 对象/收件方 | 请求正文的具体内容 | 本轮已处理/关闭范围 |
|---|---|---|
| PyAV-Org Windows FFmpeg8.1.1-2 | 请提供release `8.1.1-2` commit `b84838a003b1626152ef530750d5c3e0022c3db9`、Actions `26719662502` / Windows job `78744345635`的 `pacman -Q`/`.PKGINFO`、libgcc_s_seh-1/libstdc++-6/libwinpthread-1/libiconv-2/zlib1对应的MSYS2包文件与SHA、PKGBUILD/补丁/源URL及源码。请确认是否除wheel修复DLL导入名外有修改。 | Windows DLL来源及x264/x265已闭合不重问；本轮锁定CI，但日志API返回410过期，不能从今天的软件仓库猜当时包。GCC Runtime Exception须按实际库/构建条件保留，不把它理解为无需库自身许可/源码 |
| Gyan FFmpeg9.0 full/static构建提供方 | 请根据附件`ffmpeg-version.txt`/`ffmpeg-buildconf.txt`的精确程序提供完整构建脚本/输入锁和补丁清单，逐项覆盖gnutls/gmp/cairo/fontconfig/iconv/libass/freetype/fribidi/harfbuzz、x264/x265/xvid/aom/vpx/vidstab/rubberband等实际启用静态库及传递依赖；如无修改请确认无修改。 | FFmpeg9.0基础源码已提供；缺静态组合输入，非缺泛项目首页。程序实际SHA随原组件目录提供 |
| 当前mpv Windows构建提供方 | 请提供mpv `7b8915bc1d04c7e1b61184e00c7fbfaab1911e75`、FFmpeg `1d7b14f61d66fdf18f15204c613df9d65396c319`、libplacebo版本串`v7.360.0-111-g22ee762-dirty`（同时见v7.371.0）的构建脚本/依赖锁、`22ee762`完整commit和dirty diff、实际配置及本地补丁；若dirty只为生成元数据，请给可核验说明。 | mpv及嵌入FFmpeg源码已齐，不重收。不能拿干净上游libplacebo替代dirty修改 |
| Qt/PySide6.9.2 wheel提供方 | 请提供所分发Windows wheel的Qt/PySide configure/build记录、QtMultimedia FFmpeg的准确版本/源码/配置/补丁及二进制对应；确认Qt基源是否原6.9.2或存在厂商修改。 | Qt/PySide/Shiboken完整官方基源已取得；不假定存在补丁。可适用LGPL模块的动态替换说明还需形成安装目录操作指引，不能混成必须重新编译 |
| Remotion compositor4.0.513构建方 | 请提供Windows `libx265.a`对应419182243的构建参数、源补丁与来源；固定splitter构建其余静态库的准确下载SHA、不可变revision、工具链和修复脚本；确认Rust helper及其媒体链接的适用权利，尤其GPL/FDK混合构建的额外授权依据。 | 本轮补齐25个Rust helper源文件且逐Git blob等于v4.0.513；Cargo.toml/lock及根Remotion许可已配套。**源文件缺失关闭，适用许可不能归MIT，标准Remotion与GPL媒体库组合问题仍开放** |
| Chromium149.0.7790.0发行构建方 | 请按现有chrome-headless-shell真实版本/通知提供准确Chromium源revision、DEPS锁、GN args/本地patch，以及内含需要对应源码的组件映射；区分BSD/Apache通知义务与LGPL/GPL源码义务。 | 只要求许可实际需要的材料，不要求全部Chromium第三方工具链重编译 |
| 其他Windows原生运行库提供方 | 请对组件目录尚未定位的MSVC运行库确认产品/版本、取得渠道及当时适用的再分发条款/组件清单；无需向作者提供Microsoft专有源码。 | 源码义务与系统库例外/合法再分发资格分别处理，不把父包MIT套用到运行库 |

**作者事实更新：** 2026-10-01作者明确“没有外包或复制代码（AI是否上网复制未知）”；因此“存在未确认外部贡献者”的笼统问题撤下，记录为作者自述无已知外部代码贡献。没有具体复制证据，不要求作者为所有AI输出反复证明，也不作绝对原创保证。品牌图标以最新事实为准：朋友绘制且允许商用，作者不反对下游使用。此前购买/卖方说法撤回；朋友对软件接收者复制、转发及修改图像的授权尚未取得具体证据。正式图标原件及Setup保持不变。纯源码候选暂排除这些图标和同源ICO派生件，保留完整内部原件；两组已替换素材不重新审查。


## test.4 接续交付与关闭条件（2026-10-01）

原四份配对附件本轮末逐 SHA 复验未变；未生成 test.5、未改 GPL/PROJECT_LICENSE 或三语 README，也未发布。下面的源码增补和源码范围候选是附件外新文件，不谎称已进入旧 Setup。

| 事项 | 实际证据和处理结果 | 还缺什么；何时关闭 |
|---|---|---|
| 最终包首页真实识别串联 | 用户正常重启并登录后，VMware 日志仍出现 Tools heartbeat stopped / RPC timeout；用户进一步确认来宾桌面也卡住。小文件传输/进程读取未完成，本次未启动 test.4，模型步骤未执行。未强制断电，旧准备/IME/导出/升级卸载证据继续有效 | **环境阻塞、未执行，不作产品失败或通过。** 恢复可交互桌面与来宾通信后，用独立清单 EXE SHA 核对，首页导入单媒体、点击识别、实际结果进入工程，再编辑保存重开及两类导出；不能导入工坊转录代替 |
| 许可入口的旧版本预期 | verify_gpl_migration / gpl_migration_audit 源码改读独立发行清单，并拒绝不匹配EXE或未回报清单哈希的旧嵌入审计；4项身份测试通过。另从哈希锁定EXE读取未修改的 license_documents 字节码，以相同Python3.10/PySide6 6.9.2执行实际共享查看器，显示test.4文档，原中断后的openLinks/openExternalLinks及本地跳转/外部资源拒绝检查通过；图像已查看 | **旧预期及遗漏的共享查看器检查已解决。** 原24/26回执仍保留；新增是宿主冻结组件验证，不写成整个最终EXE GUI或VM流程全通过。首轮offscreen缺字体的方框图保留，控制器补载同包字体后文本可读；产品未改 |
| 准确Rust源码输入 | 新增独立Source-Addendum ZIP；compositor v4.0.513原Rust helper及Cargo/build/toolchain文件逐Git blob匹配；Cargo.lock的3个git源与93个registry原包校验通过，版权/许可原文留在对应源内。预编译媒体及无关演示文件明确排除，原树/排除SHA保留 | **这些源文件缺失关闭。** 不关闭C节的Windows x265实际预编译参数/补丁、其他静态输入及Remotion/GPL/FDK权利。ffmpeg-sys固定树仅有Cargo的WTFPL声明、无独立原文，来源证据明确记录，未替它编造MIT |
| 作者贡献及品牌 | 作者无外包/已知复制的答复已记入；没有具体复制证据，不再列“全部贡献者待确认”。五个品牌原件及同源assets/2byteasr.ico在纯源码副本排除，原件/Setup不动 | **笼统贡献事实问题关闭。** 完整Setup仅剩朋友的图标授权是否包含接收者复制、转发及修改原件这一具体范围；作者自己的意愿不能代朋友授予版权；不会重复询问已替换两组图像 |
| 纯源码范围及定点隐私处理 | 新Source-Only ZIP不含预编译node_modules/tools/wheels、旧附件、品牌原件与两份历史原始任务；两份探针JSON仅副本脱敏。保留FireRed/MOSS/GIMP/字体/PSD适配器声明、构建锁及依赖获取说明。另发现原源快照漏收launcher/*.cs，已将现有三个可编辑C#源作为明确增量补入，并排除旧ShortcutIdentity.exe；没有宣称该旧helper与新增C#已建立二进制对应 | **这是前轮范围判断，已由下述逐文件结果收敛。** 自有API接口独立公开不再统一拦截；旧复制材料的精确提供/暂缓清单见下节。不是现有完整Setup的完整对应源码；构建仍需有权图标及已锁外部输入，未假称裁剪树可直接出包 |

源范围 ZIP 保留根 LICENSE、PROJECT_LICENSE 与三语 README 的基线原字节；只更新审计脚本/测试、补C#构建源及独立范围说明。压缩包完整解压校验与每成员SHA匹配。最终ZIP再次扫描；API字面量/签名URL命中为已核对的mock/脱敏夹具或动态格式字符串，无新增可确认的作者密钥；原始规则命中未删除。增补的93个crate展开扫描，regex测试中的两处私钥头为正则常量，无密钥正文。上游固定构建模板路径与作者私人路径分开。文本扫描不能证明所有媒体/编码隐蔽内容安全，3896个非文本crate成员未做内容扫描；不声称全部Git历史已清理。完整Setup及原配对源的扫描覆盖继续继承先前同SHA证据，不把新版源码扫描冒充新的安装包检查。

**作者方向已确认：** 优先保留现有Remotion实现，当前继续无例外GPL，不重开路线投票。B不能单独解除其他GPL代码或FDK限制。原生AAC媒体构建方案已有准确改动/输入/验收，仍须作者明确同意后实施。本轮不联系权利人、不购买授权、不接受合同、不重建待弃用链路。

**前轮范围判断（由下述r2结果更新）：** 原Source-Only曾保留尚未分清的复制构建资料；本轮逐文件处理后，不再把自有API接口或整个Setup二进制CS缺口作为独立自有源码的统一阻断。封存完整源ZIP仍含原生运行组件，未整体放行。完整Setup仍待组合权利/FDK路线、C节准确材料、品牌原件权利和首页真实串联；仅仅准备源码范围不能替代这些条件。

新附件：`releases/source-only-test4-20261001/2ByteASR-Source-Only-test4-review-20261001.zip`，SHA256 `67d1d11c8298f5910978983eddbe9a75c093732f9aa231a7faa8096da339546e`；`releases/2ByteASR-test4-Source-Addendum-20261001.zip`，SHA256 `24ba2ff4ffea3d10d6e77ceefedbf2494eab834dcd2cb2801f9cb3e2c53776da`。精确文件/上游URL/Git blob/校验见各自 SOURCE_SCOPE_MANIFEST、selection.json、source-receipts.json；已有组件目录不重新生成。


## test.4 定点事实纠正与独立源码结论（2026-10-01，本轮）

### mpv矛盾已关闭，法律边界没有被进程名代替

锁定应用EXE SHA256 `7482d3f3…f53c`；`twobyteasr/studio_mpv.py` SHA256 `a8741b0e…cfec2`与配对快照一致，其编译代码与EXE内PYZ按既有Build Truth规范比较一致。实际载荷`tools/mpv/mpv.exe` SHA256 `09dc5c350a70b536cc91015e7a856f77c933fa9d7f4c41563666e51c998a0243`，版本0.41.0-923-g7b8915bc1；没有libmpv DLL/Python-mpv，冻结mpv模块只有本项目studio_mpv。

该源77–116行生成`--wid`/`--input-ipc-server`，717–737行启动独立子进程；ctypes用于Win32命名管道和计时，不加载libmpv。既有test.4导出回执`processes-13292.jsonl`两次记录实际该mpv.exe、HWND及JSON管道，未用开发环境或其他候选替代。COMPONENTS第409项正确；前轮REVIEW的动态libmpv说法无证据，现明确撤回，§7及顾问问题同步纠正。材料见现有test3-public-gates-evidence.json中的test4_fact_correction_20261001.mpv。

仍需顾问回答的是**这些实际通信是否使独立mpv程序参与同一覆盖组合**；不能从不存在的Python-mpv绑定推演，也不能仅因它是子进程就判定法律独立。mpv内部GPL/静态库对应源码义务另行保留；Python/PyAV已证实的实际链接不因本次更正消失。

### 逐文件源码边界

以下4件按“作者自行编写的API调用与接口代码”保留，适用本项目GPL-3.0-only：

| 文件 | 来源及实际内容 | 处理/关闭条件 |
|---|---|---|
| renderer/service.mjs | 配对test.4；本项目JSON任务协议、资源/作业边界，调用@remotion/renderer | 可独立提供；未发现复制库实现的具体证据，不因import继续待查 |
| renderer/render-overlays.mjs | 配对test.4；manifest驱动bundle/selectComposition/renderMedia，生产字幕层 | 可独立提供；依赖下载/组装的Remotion授权仍是另一事项 |
| renderer/src/components/WebThemeSubtitle.tsx | 配对test.4；本项目字幕token/HTML/MotionSpec及__2byte接口 | 可独立提供；不是Remotion或GSAP库本体副本 |
| renderer/src/webThemeMotion.js | 配对test.4；本项目MotionSpec编译及cue相对时间/seek，调用GSAP | 可独立提供；正确路径不在components目录，不把函数调用判成复制实现 |

依据包括实际文件、配对SHA、API使用位置及作者无外包/已知复制的声明；不是仅凭Git单一作者或AI标签保证全部原创。没有新增具体复制线索，不再要求作者证明全部AI输出；完整运行组合仍按D节处理。

实际复制的Remotion4.0.513文件分别是`licenses/source-materials/remotion-4.0.513/remotion-compositor-build.ts`（构建实现）、`remotion-Cargo.toml`（配置）、`remotion-Cargo.lock`（依赖记录）及`remotion-ffmpeg-license.mdx`（上游解释文档）。保留内部原件、根Remotion许可与已补Rust源证据；本独立公开副本不携带这4件。它们不是自有API代码，也不改为GPL；独立自有源码无需携带它们。并非断言这些资料绝对不能按Remotion条款提供，但其复制/全功能组合交付不能由主项目GPL授予下游无条件使用权。FDK文档观点不当作法定许可。

原`sys-SOURCE.md`只是固定构建/CI事实，公开副本以自写`MEDIA_PROVENANCE.md`保留commit、原始来源及SHA链，不转载成未知许可的实现；准确原件仍内部保留。Rust helper25文件/Cargo输入已取得的关闭结果不重开，完整运行/增补材料的Remotion适用权利仍依D节。

### splitter准确版本许可与构建产出分开

固定39ddfbb2283857327c5f31635059c399eaab7b4c的完整归档及非截断Git树**没有LICENSE/COPYING**；该版README和已收29件文件头没有整体GPL声明。之前独立采集的LICENSE/带GPL说明的README实际来自50b6a0c0e7e3076e33044254b560f466b67cd245，不能冒称39ddfbb的原文或套Remotion主仓库许可。

明确GPL-2.0-or-later的[50b6a0c0 LICENSE](https://github.com/remotion-dev/rust-ffmpeg-splitter/blob/50b6a0c0e7e3076e33044254b560f466b67cd245/LICENSE)与原README已按Git blob取得；20个文件与39ddfbb逐blob/字节相同。因此本轮从这个**明确授权的固定源码副本**提供这20件，标出Jonny Burger版权、GPL全文、原始来源和双revision映射，位于`licenses/source-materials/remotion-4.0.513/splitter-licensed/`。没有本地上游代码修改。名单/每件SHA见PROVENANCE.json，不将整个旧commit追溯标成GPL。

| 暂不提供的39ddfbb文件 | 具体未闭合事实/对应影响 |
|---|---|
| Cargo.toml | 旧版无整体授权证据，和明确GPL版不同；缺该版Cargo配置 |
| clean.mjs | 同上；缺旧构建清理步骤，不影响阅读/修改自有字幕代码 |
| compile-av1.mjs | 同上；缺该原生AV1构建步骤 |
| compile-ffmpeg.mjs | 同上；缺该精确FFmpeg组合构建入口；FDK移除方案未获批准实施 |
| compile-x265.mjs | 同上；缺该旧x265取得/构建步骤；预编译x265参数缺口另列 |
| const.mjs | 同上；缺旧交叉构建常量/配置 |
| Dockerfile | 同上；缺该精确构建容器配方 |
| Dockerfile-aws | 同上；缺旧AWS构建容器配方 |
| README.md | 旧说明没有GPL声明，与新版不同；纯源码只提供明确GPL版README，注明不同revision |

这9件原始字节及取证归档内部保留；关闭只需要有权人明确授权这些旧文件/39ddfbb范围，或经批准采用另一相容且能力经验证的配方，不再等泛“Remotion授权”。新增精确问题为：“50b6a0c0的GPL授权是否也覆盖39ddfbb中这9件不同的文件；若是，请指定适用旧字节/revision及授权条款。”这是文件材料问题，既有其他外部请求正文不改、全部尚未发送。

脚本可依GPL提供与**产出FFmpeg+x264/x265+FDK混合二进制**能否分发是两个结论；`fdk-aac-free.patch`绕过nonfree检查不授予FDK权利。标准FDK组合问题未关闭，作者自己的§7例外亦不能解决。原生AAC方案继续仅为准备方案。

### 三个状态及实际交付

- **许可/对应源码：** 自有4接口文件的独立公开边界及20件splitter许可材料已关闭；纯源码r2只按明列文件范围提供，不含上述9+4原件、npm实现/预编译环境、六个品牌原件、旧附件及私人任务夹具。必要第三方FireRed/MOSS/PSD桥/GIMP/OFL原文和已核实图像保留，不重复重审。完整Setup仍有D节Remotion/GSAP组合、FDK以及C节精确外部输入缺口。
- **产品验证：** 4项身份、8项冻结查看器补验、Rust/Cargo源输入、图像替换、12秒导出和升级/卸载保留原结果继承。冻结VM为环境阻塞；本轮停止重复超时尝试，首页→真实识别→工程→编辑保存重开→两类导出**未执行**，不算版权阻断或产品失败。新r2只验证文件范围与完整性，不冒充独立机器完整EXE测试。
- **尚未批准实施/外部操作：** 作者已选择优先保留现有Remotion；并未批准AAC构建、采用§7例外、替换渲染、联系权利人、购买/签约。全部未做；原请求稿尚未发送。

品牌事实更正为朋友绘制、朋友明确允许商用，作者不反对下游使用；不再追问购买平台、不推定图标非法，也不删除/替换正式资源。纯源码副本延续排除独立原件；完整附件只保留朋友是否允许下游复制/修改/转发原文件这一精确范围。无需作者重新确认已替换两组图像或代码贡献。

**独立纯源码结论：** 本轮r2明列的自有可编辑代码与按各自许可附声明的第三方材料，可以作为独立源码范围提供；不再等待整个Setup的二进制源码缺口。暂不提供文件与原因逐件记录于SOURCE_FILE_DECISIONS.json，获取依赖和构建缺件在SOURCE_ONLY_SCOPE.md。排除了构建所需外部预编译环境、原品牌资源和旧媒体完整配方，故未声称裁剪树即可全功能打包。launcher/*.cs只证明可编辑源已提供，未证明旧ShortcutIdentity.exe的对应关系。此候选不是现有Setup的完整对应源码，不是对远端全部Git历史/全部版权的保证。

**完整附件结论：** 封存完整源码ZIP含运行时，完整Setup依旧未放行；缺口如上，不把新纯源码结论转移为组合合规。原四附件不改、不产生test.5、不发布。


r2实际交付：`releases/source-only-test4-20261001-r2/2ByteASR-Source-Only-test4-scope-r2-20261001.zip`，SHA256 `b785ef47032ce42be336402926082fe8cbc9fe60f67ca5630b3f8826b27de83c`。每个成员与范围树SHA一致，GPL/PROJECT_LICENSE/三语README及4自有接口原字节不变；原r1和test.4配对四附件保留。文件许可原文来自明确固定版本，不重新生成604组件清单。本轮没有应用载荷变化，不生成test.5。

仅余作者操作决定：① 如要推进现有实现的完整发行，授权将**既有尚未发送**的Remotion/GSAP权利及构建材料请求提交给权利人/顾问（涉及预览/透明字效的分发资格，不改功能；发送不可撤回，不能代为签约）；② 是否明确批准独立“原生AAC替代FDK”技术构建与能力比较（保留AAC输出和所有特效；旧包保持，候选可回退，批准前不实施）。朋友图标下游原件授权是一个准确事实补充，无需重问代码贡献或已替换素材。VM正常恢复登录后再补首页串联；本轮未强制重启/关机，也未重复超时尝试。


## 2026-10-01 已发送外部请求及原生AAC隔离比较

本节更新前轮“尚未批准/未发送/仅准备”的状态；不采用新许可、例外或产品载荷。作者批准**仅隔离构建与比较**，并精确批准下述两封邮件。第一次发送被自动审批拒绝且未发出；收到正文/收件人的明确授权后，Gmail正式发送均返回SENT。不附私有源码、安装包、日志或凭据，不购买或接受合同。详细回执及脱敏构建证据在[test3-public-gates-evidence.json](test3-public-gates-evidence.json)的`external_requests_and_isolated_aac_20261001`。

| 已实际发送 | 官方目标与内容 | 当前关闭条件 |
|---|---|---|
| Remotion 4.0.513 | [官网许可联系](https://www.remotion.dev/contact)的`hi@remotion.dev`；既有GPL下游范围、compositor构建输入及9件旧splitter文件范围请求；正文SHA `4a5c663be75530f69592b6c4205e5acabe1f0a3da6195da457c556f72d2e1157` | **2026-10-07作者提供回复：所请求GPL下游特殊豁免已拒绝**；Rust/FFmpeg按各自许可。准确原生构建材料未提供、额外组合权利未提供，分别未解决；SENT及回复都不是组合放行 |
| GSAP 3.15.0 | [Webflow官方条款联系](https://webflow.com/legal/terms)的`contact@webflow.com`，请转GSAP许可团队；既有垂直字幕工具用途及GPL下游权利请求；正文SHA `3f5815ebd7f4302ab665cc41df607fa67b2e34c6d91a4c0017bcb59f018872c0` | **发送完成，授权未取得**。需确认用途与下游复制/修改/收费分发的实际权利，不能只答商用输出允许 |

C节其他构建方请求继续保留原稿，**未发送**：PyAV Windows运行库包身份、Gyan9.0静态输入、mpv/Shinchiro构建参数、Qt wheel/Multimedia输入及剩余Chromium/原生库材料。未指定可准确投递的官方构建者渠道；不猜个人邮箱或将内部事实自动公开到GitHub issue。没有法律顾问收件人，也未聘用顾问。

### 实际构建与修改边界

`tmp/native-aac-20261001/`内独立构建，Ubuntu22.04镜像ID `sha256:1f2d04ee4aa30316e229e9e52a591840deb3410a1379341b61b484e596b17fba`、MinGW GCC10-win32/Node18.12.1，编译阶段断网；实际退出0，耗时188.7秒。固定FFmpeg7.1官方归档SHA `40973d44…7abe6`、原x264 b35605a及原splitter归档；新增dav1d1.2.1=`8a6f054e…`、aom3.9.1=`8ad484f8…`、zimg2.9.3=`527dd55f…`、NV headers12.2.72.0=`c6927834…`，官方tag/commit与完整归档SHA在`input-lock.json`。这标识**实验构建**，不追溯声称旧二进制可复现。

可审阅补丁移除FDK import/调用/启用项及绕过nonfree的补丁；保留原AAC、x264/x265、ProRes4444、PNG/RGBA、PCM/Opus、AV1、VP8/VP9及其余原能力。三件非FDK FFmpeg补丁严格应用；可变git pull替换为离线锁定输入。准确v4.0.513 `audio-codec.tsx`（Git blob `49317c2fca960fa4a4a7868e359d37a40de50deb`）与对应npm dist/声明各做最小aac映射改动，仅在副本；未声称重新编译整个npm包。`config.h/config_components.h`实值：LIBFDK_AAC=0、LIBFDK_AAC_ENCODER=0、AAC_ENCODER=1、GPL=1、NONFREE=0；生成注册表没有FDK编码器。

17件独立运行文件保存SHA/PE依赖，AV/SW DLL主版本与原版一致且原导出符号无缺失。Windows x265.a/vpx输入、libvpx-1.dll/msvcr100.dll/Rust helper仍用原SHA材料；它们的旧来源/授权缺口不因此关闭。实验未放入封存安装目录或任何新Setup。

### 能力比较结果及实际限制

| 检查 | 实际结果 | 还缺什么/范围 |
|---|---|---|
| 编码/解码/filter/format清单 | 仅移除`libfdk_aac`实现名；其他清单无增删，AAC输出保留 | 是准确实际程序的比较，不是requirements推断 |
| CLI透明ProRes与PNG输入 | 3秒75帧，首尾透明、中部含软/不透明边缘；新旧RGBA/alpha最大差0，完整解码 | 原rawvideo输入及自动.m4a选型被旧裁剪构建拒绝，失败留在attempts；改用实际支持的PNG/image2及显式mp4，未改能力或跳断言 |
| CPU H264/H265、AV1、VP8/VP9+Opus | 新旧全部实际编码、完整解码、seek，75帧/480×270/25fps；同步脉冲误差最大0.230ms，48k立体声 | 代表样本；非全部格式/长度/设备矩阵 |
| NVENC H264/HEVC | 原/新均在本机RTX5070Ti实际编码并全解码 | 仅该宿主和驱动32.0.16.1692；不借此宣称VM或其他显卡通过 |
| 原有组件+GSAP+木刻模板 | 不改test.4 `SubtitleComposition/WebThemeSubtitle`，分别真实Remotion渲染透明ProRes、H264+AAC；4成片均解码，640×360/25fps/75帧；透明输出SHA相同，新旧画面逐像素相同 | 这是宿主隔离API比较，**不是独立Windows完整EXE首页流程**。首次沙箱esbuild EPERM另存失败，获本地进程权限后实际运行 |
| 实际AAC调用 | 原进程记录使用libfdk_aac，新记录使用aac；新ffmpeg路径均指向实验整套媒体目录 | 没有回落到原FFmpeg；不是只测映射函数 |
| AAC语音/音乐/瞬态 | 64/128/192k各新旧编码及独立解码成功；有客观质量差异，如128k语音SNR原41.48/新32.39dB，192k音乐原46.67/新35.33dB；默认320k+18k cutoff语音原41.84/新46.64，音乐46.67/52.47，瞬态17.98/17.16dB，无新增削波 | SNR不是听感判定，不写全音质等同。采用前需按真实预设进行听感/质量评估；未擅自提高产品码率 |
| Remotion带音频时序 | 原起音42.875ms、新21.563ms；3秒视频音轨原3.050667s、新3.029333s。新满足预设40ms门限，**旧失败保留**；原始ADTS独立编码/解码复现，分别额外约2/1个1024采样AAC帧，说明中间ADTS的编码预延迟 | 后续采用验收继续检查短段拼接/静音/尾长；本轮不更改产品时序逻辑，不把原失败说通过，不影响已封存12秒导出结论 |
| HE/HEv2负例 | 原FDK拒绝AOT；原生AAC虽接受CLI profile请求但输出不能由独立解码器读取，均未得到有效HE文件 | **只验证AAC-LC**；不能宣称或新增HE能力，正式集成应保持现有不暴露HE选项 |

初次完整验证因旧音频42.875ms超过40ms停止，随后独立执行全部剩余输出/像素/派发检查，最终JSON明确保留`timing_failures=[old-h264-aac]`；不以旧失败自动放行。新音轨独立满足同一门限。实际图片已读图确认中文字幕，未作人工听感宣称。

### 三个状态与后续关闭条件

- **许可/对应源码：** 无FDK的FFmpeg媒体路线已完成隔离技术验证；所请求覆盖GPL下游的特殊豁免已被拒绝；完整Remotion Rust helper/runtime的组合权利、原9文件准确授权及Windows预编译构建材料分别未解决，不能把未提供材料写成全部被拒绝。旧Setup仍含原FDK组合，不能因新实验放行。C节其余准确缺口保留，不要求逐库重编译或哈希一致。
- **产品验证：** 4身份/8查看器、Rust/Cargo、图像替换、12秒导出与升级卸载结果继承。本轮只新增宿主隔离媒体/API验证；冻结VM零重试，独立机器首页识别到保存重开/导出仍NOT_EXECUTED，不归为产品失败或版权问题。
- **作者批准/外部操作：** 两封精确邮件已发、仅隔离构建/比较已做；未批准或实施产品采用、旧载荷替换、新Setup、GPL例外、购买/签约。Remotion保持原实现。未来采用须先满足实际权利/构建输入、质量及最终新包流程条件，另取得明确同意。

**可公开范围不混写：** 原独立Source-Only r2及其文件决策/哈希保持，可按已记录范围提供；本轮实验代码、依赖和日志未混入它，它仍不是Setup完整对应源码。封存完整源ZIP/Setup仍不整体放行。原四配对附件、GPL和三语README哈希保持；没有test.5、覆盖旧候选、推送/发布/可见性变更。Webpack仅新生成的5件非封存缓存已原样移入实验目录，后续测试缓存固定在实验目录；既有载荷字节校验另有准确回执。

## 2026-10-01 后续最新0.5.0本地构建与原仓库交接

作者明确授权后，最新完整dirty工作区实际固定、fresh构建、安装验证并生成0.5.0配对Source/部分材料，最终目录releases/0.5.0-20261001-r2，Setup SHA635c28e0…23b5c0a。现有Remotion/GSAP与原FDK媒体链保持，原生AAC仍只是隔离实验；本节不重做全面审计、不改变GPL或追问已确认贡献/素材事实。完整Setup/B的组合权利、准确对应材料及品牌原件下游门继续按上节未决状态。17份既有准确源归档本轮回读SHA后列入新THIRD_PARTY_MATERIALS_INDEX.json，不改旧证据版本，也不称完整对应源码。

从同一最新快照增量准备独立Source-Only 0.5.0候选，2432文件/ZIP SHA0754b26b…bce3e7c；沿用r2已允许文件类别、排除理由和必要声明，新功能源码不受旧2431白名单限制。20演示资源/全部成员及855应用Python与前端输入来源核对，150相对链接/48图片通过。本地独立root0bb38709仅为当前C拟公开树，无remote；C不是完整Setup配对源码，不扩大为所有远端历史获准。旧r2单根推送方案已过时。

真实首页SenseVoice串联与同工程保存重开/视频成功，但润色degraded_success、默认无密钥Home校验和剪切严格断言失败保留；普通字幕生产函数回读与GUI视频分列，VM仍未执行，见BUILD_VALIDATION。六旧v0.1.5附件长期私有归档复验后，获准仅删除Release367206612且已成功；tag/旧历史/Actions没有删除，test.2草稿两附件及private保持。最新具体历史对象/备份影响/待批准步骤在tmp/release-0.5.0-20261001/HANDOFF.md；不自动转公开或发布新Release。
## 2026-10-07授权回复与实际依赖更新

Remotion4.0.513已回复：**所请求覆盖GPL下游的特殊豁免已拒绝**；Rust/FFmpeg按各自许可。原请求的准确原生构建材料未提供，额外组合权利未提供，两项**分别未解决**；没有将所有项写成拒绝或已获许可。个人免费资格、非商用声明、Company订阅及独立进程不能代替这些权利。

当前生产高级字幕仍保留；直接/传递npm包、真实API、compositor/Rust/媒体DLL、Chromium、自动npm安装/备用CLI、两个独立onedir及配对B内部材料已分别核对。现有HTML档案可独立求值，正常Studio宿主仍调用Remotion；最小纯CDP验证不会偷偷替换全部AI功能。原封存Setup/候选/A/B/C声明与自有GPL-3.0-only、0.2.6-test.3分界保持。

[组件、实际材料及发布门](../../licenses/REMOTION_DEPENDENCY_AUDIT.md)。新统一候选保留既有实现并继续标公开发布阻塞；纯源码C不代替内部B及原生对应材料。
