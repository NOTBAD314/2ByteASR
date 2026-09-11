# AI 字幕材质与语义动作重制

## Goal
落实用户对 Balatro A/B/C 的新反馈：先使无文字 HTML 装置成立，再让字幕参与纸牌、金币、16bit/CRT 的入场、持续材质与退场；改善 Cubic 字体与配色，并修正后续 AI 生成约束。

## Non-goals
不改 ASR、用户工程/配置/结果契约，不覆盖旧候选及旧 EXE，不替用户声称审美认可。旧 cue-boundary plan 的性能未决项独立保留。

## Acceptance criteria
- 三稿使用不同语义动作，非整块平移+显现；出场有明确回收/熄屏语义。
- 无字底稿与带字英雄帧在实际游戏、浅底、深底均检查；C 主体和字芯持续实体，簇外透明。
- 实测本地 Cubic 字体名称与中文字覆盖；像素字不使用伪粗体/倾斜破坏方格结构。
- 持续扫描/噪声/foil 至少一项作用在字面，文字阅读位置稳定，支持短 cue、反向 seek、硬结束。
- 正常 AI 请求接收字体候选及本轮反馈，不再依赖蓝字、红蓝大面板、无关计分等本地默认约束。
- 同源 HTML、Studio 静音短播/拖动/seek/保存重开与实际编码视频验证；修订源码定向回归与独立冻结包核对。

## 入口状态（历史记录）
入口 git 工作区仅既存未跟踪 dist-prev；前轮 A/B/C 的内部高分不能覆盖本次用户负评。原提示词有蓝筹码/红倍率，但生成稿把符号颜色扩大成正文与整块背景；C 主体中段 alpha=.12；当前 MotionSpec 不支持有限重复、阶梯采样、字面纹理平移。新请求未提供本地字体目录，附录只提到部分安全属性。

## Tasks
1. 定向调查字体、提示词与时间系统，保存新版 DESIGN 和负例依据。
2. 扩展有限材质动作（兼容旧字段），修正生成上下文，回归并提交。
3. 重作 A 纸牌翻发 / B 金币结算 / C 实体 CRT 16bit，先验静态再做动作。
4. 同源 runtime/视频/Studio/冻结验收，更新状态与文档，提交交付。

## Verification strategy
所有工程、配置、日志与临时文件位于 tmp；Python 回归隔离进程，GUI 静音短播≤8秒。真实 Chromium 关键帧＋字体 cmap＋字面 ROI/主体 alpha/安全区检验，真实 ProRes 解码比对，原生 Studio 实录与 placement 保存导出。HyperFrames check 保留真实结果，不以评分或 schema 代替看图。

## Findings
- 额外质量问题：固定 120×4=480 的大面积虚构计分抢占正文，又与实际口播无数据关联；改为小面积主题符号，避免伪装实时游戏计分。
- 原技能的统一冷白字、70%黑色和只能一个保持动作属于旧默认；本次用户要求优先，按主题角色判断，持续效果受可读性与确定性约束。

## Decisions
继续共用 paused GSAP；新增可选有限 repeat/yoyo 与 steps、纹理位置属性，interval 仍覆盖完整动作窗口，不引入第二时钟。三稿保存在新目录，旧样本作为负例保留。不请求普通工程决定确认。

## Progress
- 已阅读入口、当前状态、相关 plan/Studio/验证/技能并核对实现，开始有界材质运行时与字体调查。
- 字体/动作基础里程碑：新增有界repeat/yoyo、steps(2..32)、纹理坐标；短cue每循环≥120ms（单次短窗允许更短，不重复）。Cubic原文件2772864字节，源码/Remotion同字节，附官方完整授权。发现逗号字体栈中的Cubic 11未加引号导致整个CSS声明失效，已在两个输出路径按名字引用，不改持久化外观值。
- 22项字体/动作测试、11项创意流水线测试与tsc通过；A真实runtime21项通过，含六生产帧、长句、三种短cue、逆序与硬结束。初次Qt沙箱DLL拒绝、第二次pytest父目录缺失、一次字体fixture缺palette均保留为无效/失败尝试，修正后复验，不掩盖。
- 实屏首稿因Cubic声明失效退回Noto，明确作废；修正后A/B/C实际computed font为Cubic 11，99px，稳定正文ROI alpha最低255，字面前后变化23260/12769/12007像素。助手读过三稿无字装置、关键帧与实际1:1字形。Agy本轮外发命令被自动审批拒绝，执行0次，已告知用户，继续助手直接读图。

## 验证里程碑：真实导入与保存导出
- A/B/C 已完成各 21 项真实浏览器动作检查及 3 秒 ProRes 4444 编码，六个解码帧对照 LIVE；B 最终小字对比度修订重验位于 `tmp/balatro-material/release/B`，A 为 `final/A`，C 为 `runtime-final2/C`。
- 额外发现 Studio 档案校验仅接受 CSS 动画，并把有意隐藏的残影副本当成正文，导致三稿技术检查通过但真实导入失败。现以实际 GSAP 目标与 semantic_text_runs 判定，同时保留像素变化、正文可见、安全区和旧 CSS 校验。失败原证据 `studio-source` 保留；修复后 `studio-import-final/result.json` 三稿经真实入口 APPLIED，各静音播放 3.157–3.162 秒通过。
- C 的位置拖动/Undo/Redo/保存重开 14 门通过：`tmp/visible-playback-v2/runs/20260911-152416-4x-web-none`；同工程实际生产导出 3 秒，LIVE 与编码字幕 bbox 均 `[167,176,799,313]`。
- 25 项材质/动作/校验定向测试与 36 项主题兼容/身份/创意回归通过，tsc 通过。旧 pipeline 测试仍模拟已停用的 provider_for_stage，最初失败；已改为当前 client_for_stage 模拟并将 ledger 显式隔离 tmp 后复验，无真实模型请求。
- 正在完成最终预览检查与独立冻结包。源码和审美判断不等于已获用户认可。

## Blockers
暂无。Agy 如不可用则助手直接读图，不能冒称外部审核；实际看图结果会如实记录。


## 完成状态与验收对照
本轮代码、样稿与独立包已完成；用户未给新稿审美评分。未调用新模型创作请求，不把本地作者稿冒充Provider端到端结果。

| 验收项 | 最终证据 |
| --- | --- |
| 三种语义入出场、持续字面材质 | examples/web-themes/balatro-material-20260911：A翻牌、B金币压印、C开关机，真实编码关键帧和直接读图 |
| 无字装置、三背景、实体C | 各surface-game、hero-game/light/dark、review-sheet；正文ROI最低alpha255 |
| Cubic覆盖与两渲染路径 | 实测Cubic 11/99px；字体栈修复、同字节字体和官方许可；535输入包内核对含字体 |
| 短句/反向seek/硬结束/导出 | A/B/C各21门；各3秒90帧ProRes，六帧最大可见MAE 0.114/0.054/0.139；100/300/500ms阅读窗口≥65% |
| 生成上下文 | 新request含revision_feedback、bundled_fonts、系统字体、MATERIAL_DIRECTION，11创意测试与冻结13门0请求；未对真实Provider追加创作 |
| Studio/保存导出/冻结 | studio-import-final、studio-frozen三稿实际档案APPLIED及3.157秒静音短播；C位置14门与实际生产导出bbox相同 |
| 实际视觉/布局 | 三稿完整HyperFrames check均ok（含contrast，无禁用检测）；助手直接读最终多背景/长句/原生截图；预览页实际浏览器切换与播放通过 |

冻结唯一新EXE为 `dist/caption-material-20260911/2ByteASR/2ByteASR.exe`，12,241,506字节，SHA256 `34b443c1f71b5f7a851b0b682d04d1c314253b5372d0919b04972a563f80a71f`；bf6173f，SourceSHA `0a665e3632ba74db3f86f269629c0bcb128a89e02cf64c946b1d5fdea5cf884e`。Build Truth 535输入/523原文件/269编译模块一致。构建后只更新交付示例与文档。

保留边界：Studio LIVE本次约16fps，不称30fps；编辑框为原生选中控件，实际导出不含该框。旧cue-boundary计划性能项独立开放。Agy发送被自动审批拒绝，未执行外部审核；助手直接读图为本次视觉验收来源，不声称用户认可。
