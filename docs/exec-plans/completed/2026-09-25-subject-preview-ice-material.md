# 2026-09-25 字幕本体预览、首帧路由与冰川材质

## Goal
按本轮粘贴请求，默认审查字幕本体；消除 Web 特效字幕等待期间普通字幕闪帧；先研究公开字幕/字效项目，再落实冰的材质、字面和主题动作。

## Non-goals
不动用户 reports、工程库、LOCALAPPDATA 配置，不改变工程/识别/settings 契约。不把本地作者重做冒充供应商新作，不自动覆盖原稿，不以技术通过代替用户审美认可。

## Acceptance criteria
- 候选卡、详情、正常速度动画默认中性底字幕主体，视频叠加可选；透明原图保留。
- Web cue 在冷启动、play/resume、seek、换句、失败等待时不走普通 ASS/Qt 字幕占位；相邻普通 cue 正常显示。
- 冰川框有可见厚边、切面、折射/内部层次、霜与局部裂纹；字面清晰且有冰刻质感。
- 凝结/结晶入场、克制持续冰光、冰壳裂散退场；6 秒及 1.5 秒连续动画、长短文案验证。
- 在线项目研究及经验进入正式提示/组件，保留自动一次补完与独立采用/重建预览。
- 相关测试、真实运行画面与采用/保存重开/导出验证；交付可运行的独立包和作品。

## Current state
最终r3已完成源码/冻结一致身份的真实UI及导出验证。候选默认主体，Web等待不占普通字；相邻普通句实际像素恢复。代码、材料指导、可导入新作品与同文旧稿对照已交付。
接手已有大量未提交工作；修改前源码/文档/测试快照在 tmp/ice-caption-20260925/baseline，保留其他任务内容。22个实施文件的本轮增量在task-increment.patch/json，并通过git apply --reverse --check（仅检查，不回滚）。

## Tasks
- [x] 读取需求、当前导航与相关计划，检查用户主题与截图。
- [x] 搜索 animated captions / kinetic typography；已找到 captioneer、Codrops 两个项目、textillate。
- [x] 获取实现证据并形成材料/动作经验转译。
- [x] 实施纯字幕预览与辅助叠加。
- [x] 关闭原生ASS、Qt镜像、异步提交和多cue失败占位路径；回归边界通过，真实运行继续验收。
- [x] 实现冰川组件v6和通用材质指导，实际源码/透明主题已输出。
- [x] 测试、连续动画和真实 Studio 闭环；打包与 Build Truth。
- [x] 更新状态/架构、记录增量、提交可独立里程碑、验收归档。

## Verification strategy
隔离 tmp 配置，Qt 测试按文件 offscreen；运行验证用现有独立桌面 runner 和实际 renderer/mpv，分别记录源码与冻结行为。像素、动画、来源哈希与技术结果分列。

## Findings
- web 搜索工具返回 404；agent-reach Exa 未配置。按其 GitHub CLI 路径已成功联网检索并读取作者 README，后续记录实际来源。
- agy 本次返回 Authentication required，按技能不重试，改由当前助手直接看图。

## Decisions
- 新预览使用相同透明渲染帧衍生主体和视频叠加，采用主题字节不改变；统一动画包络裁剪避免每帧变焦。
- 对 Web 特效等待允许暂时隐藏 cue，不出现普通字；提前缓存仍保留。
- 用户否定的旧稿保留，仅作同文同尺度对照。

## Progress
2026-09-25：取证与公开项目初搜完成，进入实施。

22:50阶段：新旧同文完整6秒/1.5秒产物及27项真实浏览器检查通过（初末透明、连续入退/阅读变化、正反seek、长短/换行、生产像素一致）。直接读图修正了雪沿被动画遮罩覆盖后形成白条的问题。字体为已打包思源黑体Heavy，文字保持实心。9条新增主体/镜像/ASS/失败路径测试通过。

12份相关测试逐文件运行，除 test_authored_delivery_contract 中旧提示逐字断言外均通过；其“不得自行创建宿主”缺失在修改前完整快照中独立复现。第一次真实Studio入口主体卡和电影推进通过，但固定6.6秒等待只观测到69/72帧，未宣称闭环完成；现改为100%速度有界等待真正最后帧，r2正在验证。此处没有调快电影或删验收门。

参考实际读取：Captioneer Karaoke.tsx、Codrops typeTransition.js、Textillate源码、Codrops Three.js README、MDN mix-blend-mode正文（200）。Adobe官方页面403，未声称已读。无第三方代码复制/依赖新增；经验写入caption_reference_catalog和随包material-caption.md，正常生成及自动方向补完均可选冰材质词汇。

## Blockers
无剩余技术阻塞；agy登录不可用，已用当前助手直接读真实输出替代。用户审美未代签；没有外部供应商新生成的质量结论。

23:03阶段：源码Studio本地fixture完整55项UI检查通过，候选纯字幕/完整电影/叠加切换/采用/3秒播放/保存重开/1080p90帧导出通过。每次native可见性请求均未给Web cue开普通占位；ASS轨排除Web cue。候选、动画、上下文对话框分别直接抓图审查。第一次电影检查等待不足已改为100%速度等待末帧；第二次准备音频超时伴随video decoder PREPARING，独立同文件NVDEC 0.328s出帧成功，CPU隔离验证完成；最终包还将复验默认解码，不把暂时成功当硬解码根因修复。新源材料和守卫9项/14项再次通过。分块提交92ecf88、8ddd9e2；既有重叠未提交文件暂留工作区，基线副本保留，后续输出本轮增量补丁。

独立包构建已启动，channel=ice-subject-candidate，SourceSHA=db9df1d6a8b71f1430b64fa27e32e13c776ec52c56a0629eff4d3329148bb86f，850项输入。此记录是构建输入，不提前宣称冻结验收通过。

23:16补充像素门：首包静态Build Truth与55项UI逻辑门通过，但外部mpv实际截图（188次请求，183成功，5次重开未载入失败）发现后续普通句无像素。sub-text/GUI visible不等于实际sub-visibility：边界线程清像素后remove_compositor_overlay提前return，未清本地active集合，150ms防闪计时器永久认为旧特效仍存在。本轮新增回归先失败，修复后通过；保留对新cue的迟到remove保护。审计加入mpv真实sub-visibility与直接合成面截图门，不再用逻辑55门签整体通过。最终另建r2；首包不是最终交付。源码新增10项、原防闪7项、快通道11项、参考恢复19项通过。

23:27：r2源码运行已看到mpv sub-visibility=true；新审计在pause触发精确seek期间立即读取sub-text，遇到property unavailable，不能据此判定普通字缺失。审计改为最多5秒等待实际属性就绪再签同一门；不去掉实际可见性条件。交付包因此递增到r3，SourceSHA83a95d8ea5646f9ed66156ebc9067f6d186ea6b9bd0698c35600c1e0de058fd6，正在构建。图层生命周期原2项也通过，本轮不同定向用例累计192通过/1个基线既有断言失败。

23:33：source-final-r2默认解码、采用/后续普通句实际属性与像素、保存重开/1080p90帧导出57项通过。已直接看到普通句“接下来继续向前走”确实出现在实际mpv截图。r3构建metadata曾以带-r3文件名进入包而非标准文件名；已将同一构建JSON原字节放到2byteasr_build.json，静态850输入/839原文件/449编译模块差异0。metadata补正前启动的进程身份缓存为not-built，故其结果不用于最终包身份签收，另起全新隔离验收。

最终验收：`tmp/ice-caption-20260925/frozen-verified/result.json`为passed=true，生成44项/新进程重开13项全部通过、两进程exit0，182.578秒，隔离settings原字节未变。两阶段都报告SourceSHA83a95d8e…；源码`source-final-r2`相同身份57项通过。最终EXE SHA383cfbbcda8dad5bb484ea8b8ca422041130d5ac73b5b67f18abf63b74d1cb65，build-truth-r3.json差异0。3秒1920×1080/30fps/90帧导出经ffmpeg完整解码exit0。直接读了最终candidate-subject-dialog、applied-mpv、playback-end-generated-mpv及主体/入读退多帧；后续普通句实际可见。界面由脚本在独立Windows桌面操作，不冒称真人验收。

验收对应：
- 主体：候选、详情、缩放、完整/短电影中性底；context切换截图和movie末帧记录齐全。
- 闪帧：定时ASS排除特效、Qt同步/迟到镜像拒绝、失败图层隐藏；实际生成与重开播放记录没有authored原生占位，下一句mpv真实可见。
- 材质/动作：新旧同文6秒/1.5秒、27项真实渲染检查及长短换行、生产像素/反向seek、持续动效验证；主体已直接看图，审美交由用户。
- 学习：四个主项目转译已入产品；补搜Nautilus（AE按变换独立关键帧）、CapCut Mate（入/出/loop分类）、Premiere MCP（工具接入，未当材质参考），作者README均读取并保存在tmp；完整链接与应用范围见交付“使用与来源.md”。
- 恢复：一次自动补完、完整稿独立采用、保存源/预览重建保持；相关恢复测试最终通过19/34/6等各门。最终作品是Codex原创v6重做，不是外部模型新响应，不覆盖用户旧稿。

交付：`dist/2ByteASR 冰川材质与纯字幕预览 20260925-r3/`，包含EXE、作品档案、纯字幕长短电影、旧稿同文对照、Studio实际导出、最终UI/Build Truth/源码增量证据。首包/r2标记被r3替代。分块提交92ecf88、8ddd9e2、c28151d，文档归档单独提交；没有推送、更新用户配置或提升日常入口。
