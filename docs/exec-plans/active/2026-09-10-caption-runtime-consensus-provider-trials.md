# 字幕运行时、片段仲裁、审核响应与 Provider 静态试稿

## Goal
落实本轮用户交接：P0 样式稳定单行、候选片段共识与人工优先、审核 Enter 即时切行；随后受控 Provider DesignSpec 静态试稿与持久偏好。

## Non-goals
不重跑完整 ASR，不改已通过的说话人映射/34 秒交接/快捷键窗口/时间轴 LOD；不覆盖正式主题或用户数据。无位图需求，不调用 image_gen。静态选定前不做复杂动画。最多一次构建，源码门未过不构建。

## Acceptance criteria
- [ ] 入口 HEAD/工作区/实际进程/包内 BuildIdentity 与 SourceSHA256 核实。
- [ ] 应用预设、暂停、首播放帧、cue 更新、seek 返回、重播、保存关闭重开全链样式记录；不可变解析样式及优先级统一。5 预设各 5 秒，长句单行，预览/导出相同 hash/行数。
- [ ] 图二真实文案片段对齐回归，人工 Current 不被刷新/保存重开/重新仲裁覆盖；UI 显示选择理由，候选/来源/时间/对齐/置信来源持久保留。
- [ ] 30 次真实 Enter 不丢/重复/错跳；前后 median/P95 与子阶段耗时；目标 <50/<100ms；昂贵工作异步或合并，单次不重建整表/时间轴/ASS。
- [ ] 实际 Provider/模型/能力/连接状态脱敏清单；统一输入/schema/长度；并发 <=2、90 秒总超时、超时最多一次重试、失败切换、本地降级。
- [ ] 三个不同静态方向、深内描边/浅外描边/渐变/软阴影；统一游戏全图和 1:1；浏览器安全区/单行/字体/溢出/Alpha/脚本门；稳定性和审美分开，第一名最多一次改进。
- [ ] 版本化偏好记录及新进程回读；未获用户选稿/评分不伪造正面样本。
- [ ] 定向测试、运行视觉、文档/ADR、分块提交；逐项披露未通过项。

## Current state
入口 2026-09-10 15:00 UTC（23:00 CST），HEAD 9793a83bc057fcd0cbd94fe4645cfb7b91bc25af；仅既存未跟踪 dist-prev-8f242df-prebuild/。提升后 CIM 未发现运行中 2ByteASR.exe，Qt 6.9.2 可用。旧报告不是本轮运行证据。

## Tasks
1. 身份、代码路径与 before 证据，P0 逐项修复验证。
2. Provider 规范化试稿/本地编译/排行榜/偏好存储，三份静态交付。
3. 源码通过后决定唯一构建并做包内审计；交付清单。

## Verification strategy
所有输出与隔离设置放 tmp/caption-runtime-trials/。Qt 文件分进程 offscreen；headed 用正常入口和原生 mpv 截图，浏览器测真实 DOM，导出另取生产渲染证据。短场景 <=8 秒且静音。P0 截止 16:30 UTC，P1 单独 <=75 分钟，总截止 18:00 UTC，限时即停并保留未通过项。

## Decisions
- 当前入口未运行 EXE：只能报告待核实用户实际测试版本；可独立启动已知包核对身份，不将新测试冒充用户进程。
- 用户最新要求优先于旧 skill 的图片必经门；纯文字/框体走本地确定性编译。

## Findings
- 独立冷启旧包 31/31：进程内 git=c082108、SourceSHA256=eaa7c40211a0762b63ecc9c3b090332736e16e6db3831e60552511c321d2ce2f，身份在 tmp/caption-runtime-trials/entry-exe/local/2ByteASR/logs/build_identity.json。入口时无用户进程，不能据此确认用户此前打开哪份包。
- RenderCueDTO.capture/to_dict 缺 base_preset_id/appearance_generation；后台 ASS 和自动保存因此丢预设身份。ASS 另仅将 resolved_style 用于位置，却以原 style_id 输出外观，且 WrapStyle=0。已补字段，原生生成逐 cue 的解析样式；冻结 derived style 的布局也纳入解析。
- 原仲裁不是整句 exact-match：已有本地替换，但受等长/整块相同/语气词门限制。图二第一块“哦他→这还/啊还”块不同，后续“他→还”被粒子门阻止。新字符证据保留首字争议，采纳两处主体共识，不引入新字符。
- 小工程 30 次 Enter baseline median=5.6362ms/P95=6.4787ms，after-r1=2.0906/3.0068ms，30/30正确。此基线未复现用户明显停顿，不冒称长工程/编辑提交路径已验收。
- before-r3 五预设 30 状态 glyph hash 各自一致，未复现原字体消失；缺字段由定向派生样式回归确认。before-r3 因审计未 setClean 在退出被保存弹窗挡住，外层150秒超时；截图有效，整体退出失败。after-r1 修正审计关闭纪律后正常exit0。
- 新契约7、既有review7、p67样式21、shadow2、p64 ASS/持久化2通过；tsc通过。p64整文件Qt退出崩溃（保留日志，未计为通过）。round19旧测试期待setInterval但实现已setTimeout，另旧Harness缺position_overlay，均保留未通过，不顺手重写旧夹具。

## Progress
- 15:00 UTC 开始，读交接、AGENTS、项目状态/活跃计划索引、Studio/recognition/验证相关文档；建立本计划承载所有验收门。
- 完成第一轮源运行短证据；继续补派生预设状态链、编辑 Enter 分阶段与生产导出，再进入 Provider 静态试稿。
- 实屏拦下after-final的VisualGraph三行（其初始passed仅键盘门，不是视觉通过）；改max-content/nowrap后after-visual-r2五预设各5.03秒、31状态含真实重开与Alpha高度通过。最终默认style hash=9fd11a81c33313a22a34ae7db8af21aa0c2bebb4bbf09cfe743fb812cf64e13c，生产3秒导出一致、1行。
- Web字体ready过早导致LIVE/Remotion字体不同，显式fonts.load后web-runtime-r2共21门通过；首轮六帧失败保留。
- 编辑Enter基线8.72/11.05ms但0/30前进；修正普通Enter路由后review-edit-r2=5.2088/6.8735ms、30/30，键内整表/ASS重建均0。非编辑确认after-r1=2.09/3.01ms。未增加下一视频帧预解码，不宣称完整满足该子项。
- 最终定向contract7/review7/export2与tsc通过。尚未做完整分阶段耗时统计、任意用户长工程/所有旧Web主题验证；保持范围真实。

## Blockers
- 无运行中的用户 EXE，实际用户测试版本暂不能确认。
