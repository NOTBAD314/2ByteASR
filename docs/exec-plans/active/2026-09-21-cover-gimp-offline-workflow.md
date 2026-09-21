# GIMP 本地封面、XCF 模板与文档桥接

## Goal
把默认封面工作流从Photopea迁移到真实本地GIMP，完成冻结帧→可编辑中文/独立贴图→XCF/图片/PSD、非破坏模板迁移、每文档恢复，并交付可从日常入口运行的最终EXE。

## Non-goals
不改识别、字幕/视频工程契约或原媒体，不新增ASR/生图/在线转换。保留既有PSD、模板/收藏/最近、草稿和.2bytecover，不强改个人GIMP配置，不把仅启动外部编辑器当联动完成，不承诺PSD所有结构无损。

## Acceptance criteria
- [ ] 核验官方稳定Windows运行时，隔离部署/配置/字体/插件，许可与来源随交付；不依赖开发机GI。
- [ ] 最小链路在真实GIMP完成冻结帧、中文文字、透明图层、XCF保存、PNG导出、重开改字。
- [ ] 会话/文档/请求关联、本地受限通信、真实活文档保存、原生Ctrl+S/另存/关闭与宿主一致，取消/不可写/插件异常无假成功。
- [ ] 中文单窗口成熟编辑布局，原生移动/比例与独立轴变换/撤销，在三DPI/小窗口实测。
- [ ] 自包含XCF模板库、稳定槽位、旧库备份迁移、收藏/最近保留、两模板逐个看图，换帧/改标题/导出，母版与草稿分开。
- [ ] 每文档草稿安全空闲保存、至少两文档切换/保存/恢复/另存/关闭取消，清理测试原素材后可重开。
- [ ] XCF文字/层/组/效果实测；PSD逐项兼容矩阵与导出提示，保留XCF母本；本机Photoshop实测。
- [ ] 默认无Photopea路径，审查共用WebEngine后谨慎移除依赖；最终包应用出站隔离验证整条链路与Studio短片回归。
- [ ] 日常包提升、完整888d610回退、真实版本/耗时/内存/体积、XCF/PNG/PSD证据、说明及事实源/架构更新。

## Current state
入场HEAD fed2ea5（888d610后的文档提交），仅既存未跟踪.v2c/。日常EXE888d610/0.2.0，SourceSHA f2d16da7a9c8b7d8ec5de8b37f622011b987ce401b7b3e61cf9b100d8bc406a9。只读配置基线13注册表值/3既存文件已保存到tmp/cover-gimp/before.json。

## Tasks
1. 官方运行时/PDB/插件与最小真实贯通。
2. 会话桥、文档身份/原生保存/空闲点、宿主管理窗口。
3. XCF模板与旧库迁移、每文档恢复、兼容提示。
4. 源码真实离线/交互/多文档/故障/字体与Photoshop验证。
5. 冻结EXE、网络隔离、DPI/Studio回归、提升与交付。

## Verification strategy
先设置TWOBYTEASR_TEST_ROOT再导入应用；真实配置仅只读快照。独立GIMP配置与会话目录；仅操作自己的测试文档和运行时。冻结版重复核心链路，真实窗口与文件结构共同验收，不能用文件mtime或进程出现充当保存成功。每个里程碑提交，失败证据保留tmp。

## Findings
- 官方downloads页面2026-09-10公布稳定3.2.6；Windows安装包SHA256 `9337cccbc01d4098ee7a3dab215b3afbe6ece99c5287c92441d6f12cf541ebca` 与官网一致，Authenticode有效。官方源代码归档SHA256 `40b15e90ad0c0c631b76da3c467ea9847fa5c24f37413ac5b492804860a28cd8`。
- Web工具404；agent-reach/Jina成功读取官方页面，原始资料在tmp/cover-gimp。
- 当前代码QtWebEngine仅出现在cover_photopea.py及其专用审计；仍需核查构建自动依赖与其他HTML渲染器。

## Decisions
- 默认选择受管理独立GIMP单窗口，优先稳定的原生焦点/中文输入/弹窗/生命周期；不做未验证的SetParent嵌入。
- 原生XCF为编辑/模板母本，PSD为明确兼容边界的交换格式；不再调用Photopea转换。

## Blockers
自动化工具无法定位 GIMP 的 GTK 保存子窗口；一次原生另存由用户协助完成，已收到匹配文档回执和有效文件。原生输入、DPI和日常入口提升仍需继续，不能以此工具限制省略验收或伪称通过。

## Progress
- 已读取仓库规则/事实源/上一轮交付，核对实际HEAD与入口，保留后续主题等修改；创建本轮计划与真实配置快照。
- 官方Inno安装器含ARM64/x64双架构，通过innounp 2.71.1提取，再按安装脚本的组件及DestName部署x64到tools/gimp-3.2.6（8174文件/470617881字节），未运行安装器、注册关联或覆盖个人GIMP配置。部署脚本与来源/许可仍需纳入正式交付。
- GIMP自带Python/GI最小链路成功：中文文字+透明人物+可编辑描边/GEGL阴影→XCF→重开检查文字和效果→再次改字保存、PNG导出。证据tmp/cover-gimp/probe.json及最小链路*.xcf/png；这是运行时验证，尚非最终EXE验收。
- 第一版本地持久插件/宿主串行文件队列已创建。真实GUI六层样例来自可信旧PSD元数据，保留可编辑中文/字体/描边/阴影、透明贴图。两份连续活文档XCF快照字节一致，导出成功：tmp/cover-gimp/bridge-probe.json；当前尚未接日常入口/模板迁移/保存确认/恢复。
- 查明两项部署差异：3.2不接受旧prefer-dark-theme键，改用theme-color-scheme；开发环境LC_ALL=C.UTF-8覆盖中文语言，子进程需移除此覆盖。GLib用户数据通过XDG目录隔离，第二次探针没有写个人recently-used.xbel警告。
- computer-use窗口截图接口两次报SetIsBorderRequired接口不支持；原生窗口控制/控件读取可用，视觉改用仅GIMP窗口的本地只读截图，未将此工具故障冒充视觉通过。
- 源码正常Studio入口贯通21项相关检查，source-r2 61.99秒/source-r3 62.38秒（后一轮验证槽位写入XCF、桥接哈希、中文字体别名等实际变动）：冻结高清帧→可编辑中文/透明层→原子XCF并匹配活文档后clean→不可写失败/原件保留/重试→PNG/JPEG尺寸→两模板迁移、收藏/旧资源保留、母版不变→XCF重开改字→Studio工程字典不变。结果tmp/cover-gimp/source-r3/cover-gimp.json；原生鼠标/IME/DPI/最终EXE尚未验收。
- 新默认入口为GIMP工作台；旧轻量编辑保持可开。模板库迁移前分文件哈希备份，XCF与缩略图使用同一快照代次，角色存入XCF持久parasite，外部变更无法通过原始元数据指纹时保留PSD、提示人工检查。首次采用的两份XCF/sample-*-gimp.png已逐个看图并加入assets/cover-templates/gimp-index.json，旧PSD/PNG仍保留。
- 每文档独立草稿由GIMP实际活文档复制后保存/重开；8秒输入空闲且非鼠标拖拽/IME组合时尝试，最多30秒一次，每文档保留两代；源码运行期间观察到真实草稿写入。完整崩溃/重启/原生另存及失焦交互仍待后续验收。
- GIMP 3.2.6→PSD已证实文字栅格化。Photoshop27.4打开本轮PSD为3个普通图层，文字数0；透明人物可单独移动24×12px并另存。证据tmp/cover-gimp/photoshop-check.json及photoshop-moved.psd。本机Photoshop未安装SourceHanSansSC-Heavy；未安装系统字体。PSD导出界面已明确损失，并先留独立XCF母本。
- QtWebEngine只被旧Photopea及其旧审计引用；字幕HTML继续走独立Remotion/Chromium，spec仅排除QtWebEngine三模块，仍需最终Studio短片验证。尚未提升日常包；当前日常生产仍为888d610。
- 外部 Photopea 旧 PSD 真实文字记录迁移已通过：3 个原生中文文字层+3 个隐藏原外观参考层，9 层 XCF 保存/PNG导出23.775秒。发现 GIMP duplicate 会重编号 tattoo，已在复制前保留 PSD 数值ID；重建仅依据实际文字记录和ID，不猜层名。证据tmp/cover-gimp/psd-rebuild-probe.json、旧PSD迁移.xcf/png，已本地看图。
- Windows 零网络能力 AppContainer 已成功运行官方运行时 Python：TokenIsAppContainer=1，对两个正常环境可达IP均WinError10013；开发环境禁网标志本身不拦出站，明确不算离线证明。接下来用同机制验证冻结应用和子GIMP全链路。临时测试容器ACL仅授予测试目录与运行时，只读运行时/可写测试目录，不更改全机防火墙。
- 固定运行时部署脚本、官方源归档/版本/许可证、每文件SHA清单已准备。移除 --console-messages，避免 GIMP 为插件拉起额外控制台。候选版本0.2.1；日常包仍888d610，未提前提升。
- 原生保存检查发现草稿事件重复 time 参数导致通知失败（文件与恢复指针已有效落盘），已修正事件合并。初轮候选构建完成但不交付，下一候选包含此修复。多显示器原生保存对话框几何需继续检查。
- 第一冻结候选正常入口21项通过（61.865秒），含新增草稿通知修复。严格AppContainer额外阻断旧单实例管道：普通名称CreateNamedPipe错误5，官方LOCAL名称成功；为容器进程添加LOCAL命名，普通桌面端点保持不变。原生文件对话框在混合DPI出现过大默认几何，新增仅首次专用配置的880×560初始尺寸，待新候选实测。
- XCF/PSD格式矩阵已实测：XCF重开保留组内中文文字、独立层、可编辑描边/GEGL阴影、层组、位置、显隐和透明度；PSD中文均栅格化，描边/阴影烘焙入像素，层组/独立贴图/Multiply模式保留，透明度按8位量化（73%→72.941%）。证据tmp/cover-gimp/format-matrix.json。容器Qt探针进一步证实LOCAL+NoOptions成功，UserAccessOption显式桌面用户DACL会拒绝；仅容器使用默认私有DACL。正常桌面7项IPC和3项隔离测试通过，旧本地封面38项通过。
- 严格离线候选发现媒体探测 multiprocessing 普通命名管道也被 AppContainer 拒绝。以私有函数作用域复用标准库管道实现，仅容器名称增加 LOCAL，未改进程/探测逻辑或全局标准库；真实容器父子进程收发成功，正常桌面单实例回归6项通过。初次隔离测试未设置隔离根而在写入前断言失败，补设独立目录后重跑。
- 容器工程读取已通过；播放器诊断输出遭 NUL 设备限制。验收专用入口现在只把 DEVNULL 句柄换成私有、关闭即删除的临时文件，并为容器 mpv IPC 使用 LOCAL 命名。没有跳过媒体解码/播放器/取帧，没有开放网络；此诊断重定向将在离线证据中明确列出，正常启动不安装该钩子。
- R6 冻结候选（92eca27，SourceSHA eb6305b93b479d448d49424a2562c772bb658b7c4ad5f706a7c387478f9b6d80）真实零网络能力 AppContainer 22 项通过，59.789 秒；宿主及 GIMP 插件均 TokenIsAppContainer=1，出站固定 IP 连接均 10013。冻结帧到可编辑 22.763 秒，GIMP ready 15.984 秒。证据 tmp/cover-gimp/offline-final/tmp/run7/cover-gimp.json，尚未提升日常入口。
- R6 原生鼠标实测：底图移动 (0,0)→(315,130)，一次撤销/重做恢复；人物右边柄 600×800→810×800、下边柄→810×905，对侧锚点 (980,320) 不变；原生文字工具改为两行中文且保持 TextLayer。用户协助原生另存到 run7/home/中文路径封面.xcf，文件 6291758 字节、文档 ID 392246bded374ca5ac957bec7eebe98d、宿主目标/已保存状态一致。文本输入是自动化文字输入，不宣称已实测 IME 组合过程。native-evidence 记录对应状态/截图。
- 运行中的 R6 两文档分别编辑、空闲草稿、恢复为不同新 ID 并保存；删除会话内测试 PNG 输入后两份 XCF 模板重开，母版哈希不变，8 项通过（lifecycle-probe.json）。这是活进程桥接验证，仍需实际 EXE 重启入口验证。
- Photoshop 27.4 实际 PSD 往返：文字均为像素；独立人物移动 24×12 后在 GIMP 重开，隔离图层 PNG 的非透明边界也偏移 24×12，排除 PSD 裁剪透明边缘导致的偏移误判。XCF/PSD 能力矩阵与使用说明已准备。
- 工作台新增按文档暂存快捷标题输入：原生文字更新可同步，尚未应用输入不会被轮询覆盖或切文档丢失。最终候选将实际验证；新增只读状态同步后 5 项迁移/隔离回归通过。增加返回 Studio 取帧/播放及 2.5 秒 HTML 字幕范围导出验收入口。
