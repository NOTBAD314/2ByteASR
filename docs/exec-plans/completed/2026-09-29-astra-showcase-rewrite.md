# 2026-09-29 附件基线产品展示重写

## Goal
按用户附件ASTRA_REWRITE.md，以同包README与HTML为内容/设计起点，交付能独立说明定位、8项能力、模型/输入输出/使用条件的README和完整HTML目录、单文件离线审阅版。
## Non-goals
不改业务代码、用户数据、安装包、Tag、许可或可见性；不翻译、不发布、不生成演示状态、不新跑模型/安装测试。
## Acceptance criteria
无旧slogan/六卡片/编号按钮截图；两张真实图；四层使用流程且辅助输入按需；真实模型/格式/AI与硬件条件；独立README；HTML桌面/窄屏/无JS可读/键盘大图/资源链接；GitHub真实渲染；仅现有私有审核分支。
## Current state
沿用docs/release-0.2.6-test.2-zh（a146fd2）工作树，入口干净。本地业务工作区已有修改不触碰。附件解压至tmp/astra-rewrite-20260929/input，仅作为起稿，不作为安装包能力证据。
## Tasks
- [x] 读取附件、现有页面及官方参考文档
- [x] 只读核对当前源码/最终r5快照与同版已有记录
- [x] 重写README/使用说明与网页、四层流程资源
- [x] 输出完整网页与内嵌单文件
- [x] 浏览器、GitHub检查与分块提交
## Verification strategy
核对相对资源/锚点、禁用旧文案、源图原样复用；本地HTTP桌面与390px视口、图片放大/关闭/焦点、无JS静态可读；GitHub私有分支实际渲染。不得宣称新一轮安装包验证。
## Findings
素材输入来自media_intake/media_pool：MP4/MKV/MOV/WebM/FLV/AVI及WAV/MP3/M4A/FLAC/AAC；Studio字幕导入SRT/ASS，输出SRT/ASS/TXT/JSON并可合并/按说话人；导出UI容器MP4/MKV/MOV，编码H264/HEVC/AV1按容器，NVENC/QSV/AMF探测后提供。以上关键文件与r5源快照逐字节相同。

术语polishing.py弱参考/上下文匹配及纠错，不强制注入Qwen3-ASR。studio_danmaku只解析d节点p属性的B站格式XML。caption_reference_catalog含HyperFrames固定参考；当前预览/导出不是独立HyperFrames引擎。模型工坊代表MOSS/FireRedAED/Qwen3-ASR/QwenForcedAligner需本版CUDA，SenseVoice可CPU；模型角色实际adapter_bindings优先，不能照抄早期主力待接入旧描述。

官方参考已经gh读取SmartSub README、pyvideotrans docs/README_CN、SubtitleEdit docs/overview。只借鉴定位→能力→条件分层，不移植翻译/配音/跨平台等功能。
## Decisions
附件静态HTML/CSS为起点，系统字体/轻分隔/两张干净WebP，补现有品牌图。README功能表8项，模型/格式/条件独立节；HTML相同事实更适合浏览，不作为README缺失信息的出口。无新增第三方前端依赖。设计参数5/2/5，尊重附件结构优先。
## Progress
README主体约1618汉字，8项能力+6行模型/方式+4类输入输出+安装条件。附件两WebP逐字节复用；旧4张圈按钮衍生图移除，原图保留；辅助工程库/日志折叠到图文说明。网页沿用附件结构，补品牌、模型/格式/条件，独立CSS/JS与约1.1MB单文件输出。静态资源与锚点/JS语法检查通过；1440×1080、390×844均无横向溢出，键盘打开Studio大图、原尺寸、关闭/Esc和焦点回归通过。原标签页旧URL的扩展消息通道错误与本页脚本分开记录。

关键能力文件对照r5源快照相同；model_workshop差异仅为上一轮模型路径状态修复，模型目录条目与角色绑定未变。内部比对文件与证据保留tmp，不进公开正文。截图具体构建身份未知，仍按真实使用示例，不当候选包独立测试。

私有审核分支提交并推送200807d，仅15项展示文件变更。GitHub真实页面已显示新定位、8项功能与四层流程，品牌/流程SVG/两WebP均加载成功。独立内嵌版经浏览器HTTP加载及资源检查，没有页面外部CSS/JS/图片依赖；正文与图像为静态HTML，JS仅增强放大查看。file协议双击打开未作自动化实测。桌面、窄屏和GitHub截图保存在tmp/astra-rewrite-20260929；Release仍Draft+Pre-release，原两附件ID、大小及SHA不变。完整目录与单文件交付，中文等待用户审阅。
## Blockers
无本轮执行阻断。此前数据入口和再分发许可门仍开放，草稿及原附件保留；本轮不宣称解除。agy既往外传图片自动审批拒绝，本轮不重试，使用本地视觉检查。
