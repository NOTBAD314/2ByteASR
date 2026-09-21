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
尚无已证实阻碍；实际GIMP运行时、通信与保存接口仍需贯通。

## Progress
- 已读取仓库规则/事实源/上一轮交付，核对实际HEAD与入口，保留后续主题等修改；创建本轮计划与真实配置快照。
- 官方Inno安装器含ARM64/x64双架构，通过innounp 2.71.1提取，再按安装脚本的组件及DestName部署x64到tools/gimp-3.2.6（8174文件/470617881字节），未运行安装器、注册关联或覆盖个人GIMP配置。部署脚本与来源/许可仍需纳入正式交付。
- GIMP自带Python/GI最小链路成功：中文文字+透明人物+可编辑描边/GEGL阴影→XCF→重开检查文字和效果→再次改字保存、PNG导出。证据tmp/cover-gimp/probe.json及最小链路*.xcf/png；这是运行时验证，尚非最终EXE验收。
- 第一版本地持久插件/宿主串行文件队列已创建。真实GUI六层样例来自可信旧PSD元数据，保留可编辑中文/字体/描边/阴影、透明贴图。两份连续活文档XCF快照字节一致，导出成功：tmp/cover-gimp/bridge-probe.json；当前尚未接日常入口/模板迁移/保存确认/恢复。
- 查明两项部署差异：3.2不接受旧prefer-dark-theme键，改用theme-color-scheme；开发环境LC_ALL=C.UTF-8覆盖中文语言，子进程需移除此覆盖。GLib用户数据通过XDG目录隔离，第二次探针没有写个人recently-used.xbel警告。
- computer-use窗口截图接口两次报SetIsBorderRequired接口不支持；原生窗口控制/控件读取可用，视觉改用仅GIMP窗口的本地只读截图，未将此工具故障冒充视觉通过。
