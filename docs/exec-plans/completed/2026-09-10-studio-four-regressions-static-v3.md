# Studio四项回归与无角色V3静态候选

## Goal
修复冷启动孤立快捷键窗、说话人表格裁切/对齐、缩放感知真实缩略图、34.017秒跨主播伪重叠；通过后完成恰好三份无熊也成立的V3静态概念，评分后等待用户选择。

## Non-goals
不完整ASR、不长播放、不改正式主题、不清理无关文件。自动播放每场≤8秒且静音；仅用户试听可2–4秒。已知image_gen 404不再请求同路由；不调用外部设计模型。最多一次独立包，B不动画、不构建第二包。

## Acceptance criteria
- [x] 修改前记录当前源码、运行进程/EXE身份和SourceSHA；保留已有未跟踪目录。
- [x] 真实冷启3次，仅主Studio顶层窗口；点击才显示内嵌快捷键，关闭帧/状态/画布不变。
- [x] 当前DPI/100%/150%管理完整窗口，试听不裁字、用途居中、单行片段居中、多行左上自动换行且行高自适应；raw/display映射不变。
- [x] 31.8–35.6秒和30秒有界视口：离散LOD、真实新采样点、粗图立即保留、细图渐进、视口外取消、后台解码/缩放/磁盘、缩小缓存复用。
- [x] 两句交接精确证据账本；无独立真叠说证据的短交叉按帧/词/VAD收口；数据/预览/导出同可见区间，cue end硬隐藏；文字/样式/raw/Undo/保存保持。
- [x] 定向测试、实屏、提交、唯一包Build Truth与短测。
- [x] V3审计≤20分钟后实际生成3静态稿；透明资产改可选降级，无熊/无占位；同句/游戏底/安全区1920×1080，全图+1:1细节+HTML；渐变、多层边缘、局部承托、材质/层次/主题记忆点，逐项评分与风险，不应用正式工程。

## Current state
本轮完成并停在静态用户选择门：四项源码定向验收完成，新包187项入口短测与Build Truth完成，三份无角色静态稿/评分/风险已交付；未改正式主题，未制作动画。开始20:29，四项源码21:33完成（约64分钟），B静态21:53完成（约20分钟），唯一包及报告22:20前后收尾；未触及22:59总硬上限。

本轮开始2026-09-10 20:29 CST /12:29 UTC。P0目标截止21:59 CST /13:59 UTC；总硬截止22:59 CST /14:59 UTC。入口HEAD c8bfcf6，源码SHA358b52f5ef80f3cf8c5d537755a4bb2580a9200c633eb3490fe37a6b305e8b22/506输入，仅既有dist-prev未跟踪。进程查询无2ByteASR/Studio。最近交付磁盘包a037af4/source54321dfe025df5392b063357593deb0efede7f3dc754ee172d19ff090633d370；默认dist包是8f242df，不能把任一包冒称当前运行包。用户确认无需三张新截图，最新北极熊主题按当前文件定位。

## Tasks
1. 身份及四根因基线审计；记录真实34秒两句和缩略图采样。
2. 修P0-1/2，真实冷启/管理三DPI验证。
3. 修LOD与可见时间边界，定向短测、保存Undo/导出验证。
4. 一次独立包与证据；静态机制审计及三稿制作、审看评分。

## Verification strategy
配置/工程/证据全部隔离tmp/studio-four-regressions，源工程缓存只读及哈希守卫。Qt按文件进程；QWindow真实鼠标/键盘，屏幕截图校验Studio HWND归属。窗口枚举必须断言只有主窗口，不能只做前后数量相同。当前视口采样点、generation/cancel/cache计数和实图一起验证缩略图。所有播放硬定时静音≤8秒。新静态稿走有界本地浏览器，不视频渲染。

## Findings
旧keyboard图标QToolButton无parent且未加入布局，先hide却保留在_hub_toolbar_hidden；进入工程setVisible(true)会成为原生顶层小窗。前轮只对比前后窗口集合，漏掉启动已存在的孤儿窗。

## Decisions
本轮用户规则覆盖前轮透明熊硬门；角色省略属于明确降级，字体/底板/材质/构图继续。raw S03已由用户认定；跨度60%只作持续候选门。短MOSS跨标签交叉不能自动当独立真叠说证据。

## Progress
- 20:34 修改前身份与窗口候选链已输出，开始四项代码/数据审计。
- 21:16 P0-1删除孤立键盘按钮，别名指向唯一已入布局的顶部入口；三次真实冷启各31项通过，枚举只有主Studio HWND，点击才构造内嵌页，关闭非黑/实例/状态不变。
- P0-2按FontMetrics/minimumSizeHint和QSS cell padding计算列宽、控件外框及行高；用途与试听都居中，单行片段居中、多行完整左上换行。当前175%有效78项，主屏100%/150%各79项含归属检查。多屏DPI不同，初次跨屏校准失败及前台浏览器遮挡图保留为无效证据；最终显式绑定主屏32C1UF后按实际DPR断言。有效图在manager-owned-system、manager-primary-100、manager-primary-150。
- P0-3已改毫秒LOD与新缓存键/视口精确PTS/旧LOD即时保留；4项回归通过。真实30秒首轮slice解码未在20秒内补齐，记录lod-real-r1；改后台4线程AUTO解码后复验中，不以旧图拉伸冒充。
- P0-4已定位原MOSS100ms交叉无独立证据：raw S03 32560..34130，raw S02 34030..35160；cue S02起34033，尾35367。新策略该处收口34130→34033（数据重叠97ms→0），原声学记录不改；五项新边界/词/VAD/独立证据/Undo/SRT/ASS/Web硬退出单测通过，实屏验证进行中。+400ms Web活跃尾巴已移除，React cue end强制卸载并清理Motion context。
- 21:33 四项源码门完成（约64分钟）。P0-3最终lod-real-r5全部14门通过：30秒视图2s LOD→31.8–35.6视图250ms LOD，15个32000..35500ms不同请求/PTS完全对应；21个可见+预取任务范围31000..36000。高密度补齐等待394ms（就绪窗口/粗图已保留条件，不冒充应用冷启），18次真实滚轮事件max9.68ms，13个过期任务取消，zoom-out无解码，idle全片扫描0。
- LOD前四次失败保留。代表帧细化后置和重复解码迭代器已修，此外主要假长尾来自QTest.qWait循环未显式让出Python GIL；换为processEvents+Python短sleep（与正常Qt事件循环线程让出一致）后相同20秒门通过。没有放宽阈值，没有靠等待整片完成验收。
- P0-4真实handoff-real-r3共25项：旧数据在34050ms的mpv sub-text含两句；修后34017ms仅前句，34033/34050/34133ms仅“对倒霉体质”。观测视频PTS为34016.667/34033.333/34050/34133.333ms；这是原生ASS路径，无HTML DOM，ASS厘秒事件结束34.03对应首次34033.333ms可见帧清除。Web另由端点单测验证不再持有+400ms尾巴，React cue end卸载/清理通过tsc。Undo/Redo、真实自动保存、保存按钮和6份SRT/ASS验证通过，原证据/文字/样式不变。
- 当前修后轨统计：raw S02→display S01，32cue/60602ms；raw S03→display S02，17cue/23953ms。其它较长MOSS交叉标为unverified_long_overlap，保留待复核，不把它们声称为已证实真叠说；本轮修复的是无独立证据的短交接及显示尾巴。
- 21:33进入B；机制审计最晚21:53结束，静态工作目标截止22:33；总硬截止仍22:59。熊资产明确可省略，沿已知404零重试路径继续。
- 21:46首次三稿实际生成，机制审计和制作均在20分钟审计门前完成。收窄断点：legacy preview_theme将“透明”连同无框一起删除局部底板；V2只检DESIGN元数据存在、不检查图层落地；雪坡探看DESIGN明确单层石墨/无投影。已移除透明→删框规则、强化hero提示词实际消费、将V3缺角色转换为omitted，旧严格素材校验仍用于可选素材本身。
- 21:53三稿最终静态完成，12帧浏览器检查（游戏/透明/浅/深）与1:1裁切全部有证据、无JS错误、无动画、字体loaded，Alpha全部落在底部安全区。第一次舱窗窄字体被边缘挤空、票根渐变过浅，已一次定向修订；保留三方案数量不增加第四稿。32新旧V3/英雄帧/MotionSpec回归通过。评分与风险见examples/web-themes/polar-static-v3-no-character/README.md；未选定、未改正式工程。
- 图像工具事实：仅复用前轮image_gen.imagegen的HTTP404证据；真实HTTP URL/底层provider未暴露，尚未确认具体404原因；本轮请求0/重试0，状态image_provider_route_not_found→无角色方案。
- 22:20收尾：唯一c082108包174.416秒构建，509输入/497原文件/259归档模块Build Truth差异0，进程内身份一致，零Provider/CLI/cache请求；正常入口187项通过，最长短场景0.828秒且静音，watchdog未触发，可见顶层仅主窗口。计划完成于用户明确要求的静态选择门；后续动画属于用户选定后的下一任务。

## Blockers
本轮交付无阻塞。静态稿停在用户选择门，不开始动画。较长、不具独立验证的MOSS交叉仍需单独复核；没有将短交接修复包装为全片叠说裁定成功。

## 最终报告

### 1. 当前源码与运行包身份

开始时HEAD为c8bfcf6，SourceSHA256为358b52f5ef80f3cf8c5d537755a4bb2580a9200c633eb3490fe37a6b305e8b22（506输入）；工作区仅既有未跟踪dist-prev-8f242df-prebuild/。当时没有2ByteASR/Studio进程，不能认领“用户当前运行包”。最近交付磁盘包经EXE进程内自检为a037af4/54321dfe025df5392b063357593deb0efede7f3dc754ee172d19ff090633d370；默认dist/2ByteASR目录仍是8f242df，不作当前事实替身。

本轮生产代码提交：6846a06（快捷键/表格）、f9cf641（LOD/交接）、c082108（无角色V3）。唯一新包为[2ByteASR.exe](../../../dist/studio-four-regressions-20260910/2ByteASR/2ByteASR.exe)，运行c0821083debbaaa40855395ca80ea0611944c69f，12,177,582字节，构建174.416秒。

- EXE SHA256：`b3fe309956570d2348f437f94900fe5c4ff1bb61b1760f7d28f7a514ad351bde`
- SourceSHA256：`eaa7c40211a0762b63ecc9c3b090332736e16e6db3831e60552511c321d2ce2f`
- Build Truth：509输入、497原文件、259归档模块差异0；新包包含本轮全部生产源码。后续文档收尾提交不改变这个源码指纹。
- 包内身份和离线自检：[frozen-identity/result.json](../../../tmp/studio-four-regressions/frozen-identity/result.json)，Provider/CLI/cache replay请求均0。
- 正常入口187项通过，最长单个播放场景0.828秒，全部静音，7.8秒硬停止保护未触发。旧包没有覆盖，没有第二次构建。

### 2. 四项回归的根因、修改和测试

| 回归 | 根因与主要修改文件 | 验证 |
|---|---|---|
| 启动键盘小窗 | studio_workspace.py中无parent、未入布局的旧QToolButton仍在_hub_toolbar_hidden里，入工程setVisible(true)生成原生孤儿窗；删除并将别名指向唯一正式入口 | 三次独立正常冷启各31项，仅主HWND；包内187项含冷启/完整快捷键编辑/关闭视频不黑 |
| 管理裁字/错位 | studio_speaker_manager.py的固定行高与ResizeToContents漏算QSS外部padding；改FontMetrics/minimumSizeHint、居中wrapper和完整QTextLayout测高 | 当前175% 78项，主屏100%/150%各79项；试听完整、用途居中、单行居中/多行左上；真实PNG |
| 放大只拉宽 | video_filmstrip.py采样与key都整秒化，NONKEY粗图细化又后置；studio_timeline.py改离散LOD与有界需求；后台按时间顺序取实际PTS，旧图保留/新图替换 | 14项真实视口门，15个不同细采样PTS，原回归4项；18次滚轮max9.68ms |
| 34秒伪重叠 | display_timing.py把MOSS短交叉直接当真叠说；增加帧/词/VAD误差窗；studio_commands.py与project_controller.py可撤销自动收口；studio_advanced_flow.py删除+400ms，WebThemeSubtitle.tsx在end卸载节点/context | 指定真实工程25项，五项新边界门，相关换绑/缓存/边界12项及tsc通过；保存、生产自动保存、SRT/ASS通过 |

有效窗口图：[175%](../../../tmp/studio-four-regressions/manager-owned-system/manager-1040.png)、[100%](../../../tmp/studio-four-regressions/manager-primary-100/manager-1040.png)、[150%](../../../tmp/studio-four-regressions/manager-primary-150/manager-1040.png)。多屏DPI不一致导致的校准失败与被前台浏览器遮挡的图均保留为无效证据；最终截图校验HWND归属，未把它们算作通过。

### 3. 34.017秒附近交接的精确时间

| 文本 | raw→display | 原始声学 | 修改前cue/display | 修改后cue/display |
|---|---|---|---|---|
| 属于天然那种倒霉体质 | S03→S02 | 32.560–34.130 | 32.560–34.130 | 32.560–34.033 |
| 对倒霉体质 | S02→S01 | 34.030–35.160 | 34.033–35.367 | 34.033–35.367 |

原始MOSS交叉100ms、数据交叉97ms→0；前句原声学字段仍34.130不改。后句已有207ms阅读尾巴尚未碰到下一说话人，不无故删除。该处无独立词级/分声道叠说证据，VAD只有29.950–37.520的连续语音，不能证明双人同时发声。误差窗由帧/局部词长及短句比例计算，不是固定200ms；本例无邻近词/VAD断点，采用下一cue的60fps帧边界34.033。

此处是普通原生ASS，不存在HTML DOM节点。真实mpv sub-text：修前34.050含两句；修后34.017（视频PTS34.016667）仅前句；34.033（PTS34.033333）、34.050、34.133仅后句。ASS格式的事件结束为34.030厘秒量化，首次观察到前句清除的呈现帧为34.033333；不虚构亚帧销毁测量。Web路径另由end边界单测与tsc核验，不再容许end之后淡出/迟到帧复活。

[修前数据实屏](../../../tmp/studio-four-regressions/handoff-real-r3/before-data-repair-34.050.png) · [修后34.033实屏](../../../tmp/studio-four-regressions/handoff-real-r3/after-34033.png) · [精确日志](../../../tmp/studio-four-regressions/handoff-real-r3/result.json)

### 4. raw/display轨道统计

| 原始MOSS标签 | 显示编号 | 原MOSS段/声学累计 | 当前cue数/显示累计 |
|---|---|---|---|
| S02 | S01 | 39段 / 56.120s | 32 cue / 60.602s |
| S03 | S02 | 17段 / 24.080s | 17 cue / 23.953s |

S03是用户已认定的第二主播；60%只用于自动持续跨度候选，不作声纹阈值、不阻断人工选择。原始标签、文字、样式、证据保持；显示与声学累计是不同口径。已修正且实际保存/重开的显式工程副本：[handoff-current.2byteproj](../../../tmp/studio-four-regressions/handoff-real-r3/handoff-current.2byteproj)。用户原工程和源缓存只读。

### 5. 缩略图LOD、视口任务与缓存

离散LOD包含125/250/500ms、1/2/5/10秒及更稀疏概览级，按源时间pixelsPerSecond与图片目标纵横比选择；裁切/变速仍线性映射源时间。本例30秒窗口LOD=2s，31.8–35.6秒LOD=250ms；32000、32250…35500共15个请求均有同值真实PTS，并非同一图机械复用。

当前视口加±15%少量预取，21任务范围31.000–36.000秒；新视口generation取消过期工作（短测13次取消）。key含媒体path/mtime/size、精确ms、128×72尺寸、LOD与颜色版本；JPEG和元数据IO、解码/缩放都在后台。旧LOD内存粗图即时保留，细图逐块替换，缩小复用低密度缓存，idle全片爬取为0。

[粗图立即保留](../../../tmp/studio-four-regressions/lod-real-r5/zoom-coarse-retained.png) · [真实细图](../../../tmp/studio-four-regressions/lod-real-r5/zoom-31.8-35.6-exact.png) · [采样/PTS/取消记录](../../../tmp/studio-four-regressions/lod-real-r5/result.json)

细化等待394ms是在就绪窗口/已有粗图条件下，不是应用冷启动数字。前四轮失败包含解码排队问题和QTest.qWait持有GIL造成的假长尾；最终使用processEvents+Python短sleep让出解码线程，验收时限未放宽，未等待整片生成。

### 6. 图像404事实与降级

已知调用入口为内置工具`image_gen.imagegen`，可见HTTP状态404，原错误`http 404 Not Found: Some("")`。工具未暴露实际HTTP URL和底层provider，**尚未确认具体404原因**。本轮请求0、重试0，不再探测同一路由。

`image_provider_route_not_found`转换为角色omitted：省略熊，完整制作字体/框体/材质/主题元素。不使用emoji或抽象熊占位。[诊断JSON](../../../tmp/studio-four-regressions/static-v3/request-diagnostics.json)

### 7. 三份静态概念、评分与风险

同句“啊感觉他就是你看”、同一真实游戏帧、1920×1080、同一底部安全区。12帧浏览器检查无脚本错误、无动画，字体loaded；真实Alpha范围均在安全区内，checked=12。32项新旧静态/英雄帧/动作契约测试通过。评分为本次Astra助手的主观比较，不是自动应用或用户认可。

| 稿 | 美感/主题 | 字体/底板 | 层级 | 游戏融合 | 缩小辨识 | 动画潜力 | 风险 | 排序 |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| 冰川舱窗 | 8.1 | 8.3 | 8.4 | 8.0 | 8.6 | 8.4 | 低；细网纹应保持静止 | 2 |
| 雪脊切面 | 8.4 | 8.6 | 8.5 | 8.2 | 8.5 | 8.8 | 中低；限制动态滤镜，长句另测 | 1 |
| 霜印票根 | 7.8 | 7.9 | 8.0 | 7.7 | 7.9 | 8.1 | 低；浅底边缘/压缩细节较弱 | 3 |

冰川舱窗：[HTML](../../../tmp/studio-four-regressions/static-v3/glacier-window.html) · [全图](../../../tmp/studio-four-regressions/static-v3/glacier-window-game.png) · [1:1细节](../../../tmp/studio-four-regressions/static-v3/glacier-window-detail-1to1.png)

雪脊切面：[HTML](../../../tmp/studio-four-regressions/static-v3/snow-ridge.html) · [全图](../../../tmp/studio-four-regressions/static-v3/snow-ridge-game.png) · [1:1细节](../../../tmp/studio-four-regressions/static-v3/snow-ridge-detail-1to1.png)

霜印票根：[HTML](../../../tmp/studio-four-regressions/static-v3/frost-ticket.html) · [全图](../../../tmp/studio-four-regressions/static-v3/frost-ticket-game.png) · [1:1细节](../../../tmp/studio-four-regressions/static-v3/frost-ticket-detail-1to1.png)

![三稿1:1细节对照，顺序为舱窗、雪脊、票根](../../../tmp/studio-four-regressions/static-v3/details-contact-sheet.png)

### 8. 未通过项目与下一步

- 指定短交接通过；其它较长MOSS交叉缺少独立真叠说证据，仍保留review，不声称全片已裁定，也没有完整ASR重跑。
- 静态候选尚未被用户选择，没有替换正式主题、没有编写动画/压制完整视频。当前HTML成功不等于未来Studio应用、MotionSpec和最终动画导出生产链已验收；用户选定后才继续这些步骤。
- 管理三DPI、LOD/PTS与指定交接的细粒度矩阵在源码真实窗口执行；新包由Build Truth逐文件/PYZ一致性与187项正常入口短测核验，不冒称逐一重跑全部冻结矩阵。
- `theme(2).html`字面路径未找到；用户澄清后按实际标题定位最新北极熊“雪坡探看”，并与已确认正面“Balatro CRT Mult”比较。404真实URL/底层provider仍未暴露，未猜原因。
