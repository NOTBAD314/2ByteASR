# 封面交互、Photopea、PSD 与模板工作流

## Goal
在现有日常版本上完成可直接鼠标构图的封面编辑、真实 Photopea 内嵌及可编辑 PSD、可复用模板与草稿恢复，并验证最终 EXE 后提升日常入口。

## Non-goals
不改识别、时间轴/字幕契约或原媒体/工程，不调用付费 ASR/生图；不删除旧 .2bytecover，不声称 Photopea 离线或 Photoshop 已验收。

## Acceptance criteria
- [ ] 本地新底图可拖动，旧锁状态保留；八柄、固定 DIP 命中、角点等比/边柄单轴、稳定锚点、一次拖动一步撤销。
- [ ] 紧凑编辑器布局、缩略图/显隐/锁/拖排、上下文属性、三 DPI/小窗口实际验证。
- [ ] 官方 Photopea 在 Qt WebEngine 实际加载，帧/字体/贴图桥接、中文可编辑文字、PSD 二进制收回原子落盘/重开；失败/取消/超时/关联无串写。
- [ ] PSD 保留独立图层与可编辑中文文字，软件→Photopea 修改→软件重开；复杂 PSD 原件保护及明确限制。
- [ ] PSD 模板缩略图库、搜索/收藏/最近/管理、稳定槽位、替换冻结帧/标题、母版保护、两种不同模板。
- [ ] 防抖草稿与重启恢复、取消/不可写重试、素材自包含。
- [ ] 最终 EXE 实际操作、100/125/150% DPI 与 25/50/100% 视图、必要 Studio 回归、耗时/资源证据、完整回退与交付指南。

## Current state
工作树基线 95e887b；日常包 e555197 / SourceSHA b84289f0d2c2ccd269cade186cd6d3588f8d457970a7130ff061ef1f25d2fc73。仅既有未跟踪 .v2c/。保留后续主题修订。现有 Qt 底图默认 locked=True，普通移动逻辑已经存在；画布仅四角柄。PySide6 6.9.2 QtWebEngine 可导入，但当前生产代码没有使用该模块（现有 HTML 渲染不是内嵌 QtWebEngine）。

## Tasks
1. 官方文档/实际内嵌贯通；建立窄桥接与操作状态机。
2. 本地八柄和锁定交互、紧凑布局；针对性单测及鼠标验收。
3. PSD 文档/主保存、模板库/槽位/草稿，旧工程导入。
4. 两种示例模板与真实往返、故障、DPI 验证。
5. 冻结构建、最终 EXE 验证、提升日常包，文档与交付。

## Verification strategy
所有配置/项目写入先设置 TWOBYTEASR_TEST_ROOT 至仓库 tmp；真实偏好只读前后快照。Qt 测试按文件独立运行。真实 Photopea 官方网络允许，不启动 Provider/ASR。保存回执要求当前操作数据与原子写入完成，不以 done 判定。UI 使用真实窗口/QTest 与截图；冻结构建后重复关键流程，Build Truth 核验。

## Decisions
- 本轮要求替代旧“仅 Qt、不接 Photopea”的阶段选择；保留 Qt 作为兼容/离线入口。
- Photopea 官方站点与广告/品牌按官方接口配置，不进行删改伪白标。

## Findings
- 官方 live 文档确认 ArrayBuffer 输入、saveToOE 二进制输出、echoToOE/source 关联、customIO；初始化和每条命令均发送同名 done，需单独关联。
- web 工具端点 404；通过直接 HTTPS curl 已取得官方页面，原始响应保存于 tmp/photopea-*.html。

## Progress
- 已核对实际代码/日常包，读取上一轮交接，建立本轮计划。
- 本地八柄（四角+四边）/20 DIP 命中/最近柄优先/固定拖拽语义/鼠标捕获/失焦收尾、默认底图解锁与紧凑侧栏已实施。原 9 项回归与新 26 项按文件分别退出 0；合并进程曾在全数显示通过后退出异常，仍按既有 Qt 分文件约定，不计合并运行通过。
- 实际 Qt WebEngine 官方 iframe 首轮约 3.2 秒 ready，原生中文文字、真实字体及 PSD 回传已贯通。完整旧封面底图/透明贴图/文字三层导入后，原生 saveToOE 返回 12,513,355 字节 PSD；证据 tmp/cover-photopea/bridge-effects-complete.log。仅源码探针，未替代最终 EXE/完整编辑往返。
- ag-psd 31.0.2 固定打包 286.5 KB；最初文字边界及效果描述不完整使 Photopea 重存报错，已补 bounds/boundingBox 与完整阴影轮廓/标志后实测回传。原始失败保留。不能仅因本库能读写就声称兼容。
- QWebChannel 仅父页注册、消息 origin+source 校验，脚本操作 token/id+文档 source，二进制分块长度/签名校验，done 不标记保存；宿主原子落盘。Photopea 页面广告和品牌保持官方行为。
- 模板版本文件+原子元数据索引、PSD 自包含、草稿双代存储及缩略图库已实施；产品壳/Studio接线与故障/重启/实际模板待验收。
- 真实偏好前快照为 13 个注册表值、3 个既存配置文件；所有验收设置指向 tmp。npm 初次自动审批误将对象存储 OSS 理解成开源禁令，提供原文证据后获批，仅下载依赖到 tmp，无素材上传。

## Blockers
尚无已证实不可解阻碍。最终 EXE、完整鼠标/DPI/输入法/断网验证、两模板与交付尚未完成。

### 正常入口源码验收（2026-09-21）
`tmp/cover-photopea/source-workflow-100-r15/cover-workflow.json` 176 项通过、33.72s，来自 quick_start 正常 Studio 入口；真实窗口内向 Qt 视口派发鼠标事件，非直接调用变换函数。含底图/透明人物 8 柄 × 3 视图、悬停/单轴/等比/撤销、锁定、输入法提交中文、本地 PSD 和 PNG 像素一致、紧凑小窗口、两种 PSD 模板实际选择/换帧/改字/导出、另存取消/不可写重试/草稿和 Studio 原工程/播放头/撤销栈不变。37 项相关单测分 3 个独立进程再次通过。

验收修正：QTest QWidget.mouseMove 在本机可能只产生 Enter；QWindow 输入及真实视口 QMouseEvent 已验证鼠标事件路径。系统指针在并行使用桌面时会干扰悬停状态，因此自动化使用明确坐标的 Qt 输入事件，不宣称人工鼠标验收。多屏原生 DPI 不同导致 /175 换算失真，改以仅测试环境 `QT_ENABLE_HIGHDPI_SCALING=0 / QT_FONT_DPI=96 / QT_SCALE_FACTOR=目标比例` 固定基准，并断言实际 devicePixelRatioF。

模板替换原有 30ms 延迟会给宿主制造短暂“空闲”，用户快速改标题可能遇到操作被拒绝；已改为关联回调内启动替换，验收等待连续空闲后操作。两份不同布局的自包含 PSD 已打入 assets/cover-templates，使用独立稳定图层标识。当前仅源码验收，最终 EXE/125/150%、真实新进程恢复和原生 Photopea 鼠标流程仍待完成。

agy 图像外传被自动审批拒绝，未发送图片；已采用本地直接看图检查界面和两份示例，未把未发生的 agy 审美评审记作通过。

### 冻结与收尾验收
- e4d7060 候选 Build Truth：747 输入/736 原文件/398 编译模块/1 spec/4 主题资源零差异，`frozen-first-100` 199 项通过、51.26s，真实内嵌 Photopea 中文输入/八柄可见与边角变换、独立 PSD 层、模板、失败/恢复均在 EXE 发生。
- 源码 `source-workflow-125` 197 项/48.13s；`source-recovery` 在新进程、只复制自包含模板/草稿目录、150% DPI 下 9 项/14.34s 通过。原生 Photopea 宽高链条语义由其编辑器控制，不伪装为 Qt 的边柄单轴规则。
- `source-closeout` 加入实际打开编辑器耗时、失焦收尾、滚轮只改视图、缩小窗口后继续拖柄、Photopea 小窗口，以及返回 Studio 原像素取帧/播放/单次2.5s I/O成片。另补 PSD 非透明画布底色为独立锁定底层，避免只存在合成预览中；相关 PSD/交互测试现在27项通过（加旧9、库2，共38项）。最终包重建中，未提升旧日常包。

### 产品壳实测（源码，中间里程碑）
`tmp/cover-photopea/workbench-correlation.log` 实际窗口通过改中文→当前帧→模板保存→PSD 保存→PNG 导出→模板重开→换帧→草稿，`workbench-fixed.jpg` 直接取自最终 PNG，图层保持独立。冷 Photopea ready 2.810s，准备 PSD 1.100s，字体传入 0.390s，首次 PSD 打开 2.659s；PSD 回传约0.65s/26,843,610B + 原子写0.022s，PNG回传0.438s/2,053,443B，已加载模板打开0.448s。均为单轮本机数据，非全硬件/网络承诺。

失败过程保留：Photopea 跨文档 duplicate 报 getName/add 异常，改为官方 App.open(...,null,true) 的智能对象置入；素材 data URI 仅在客户端消息体内，不在地址栏/配置 URL，不上传 OSS。画布 width/height 为数字、图层 bounds 为 UnitValue，混用 parseFloat/width.value 曾把底图缩至零；现分别读取并明确正尺寸门，实际导出图已检查。该脚本解释器的异常实现不完整，文档来源校验改为显式 if/else 拒绝，保存开始与完成均核对当前 source；不能依赖 throw 停止执行。后续必须覆盖错文档拒绝与重复保存实测。

新增模板母版/草稿分离、版本索引失败保留、重启恢复及路径拒绝单测2项通过。仍需产品恢复/取消/不可写、复杂PSD/字体缺失和模板管理完整交互验证。
