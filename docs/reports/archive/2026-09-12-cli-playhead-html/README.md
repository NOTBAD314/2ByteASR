# CLI、播放头与 HTML 压制交付记录

本轮承接 `428cd34`，保留此前预设/字体/PTS/独立生产解码成果。此记录同时保留已通过证据和未关闭门；当前状态仍以代码、实测和 `PROJECT_STATE.md` 为准。全部本轮夹具、配置、过程日志和成片位于 `tmp/cli-playhead-html-20260911/`，没有修改用户工程、用户配置或旧交付目录。

逐事件大数组保存在对应`.raw.json.gz`中，JSON摘要保留检查/分位数、数组计数及完整原记录的SHA256。压缩后逐字节解压校验通过；原始tmp证据未改。

## 交付范围与限制

CLI 类型边界、操作生命周期、seek 请求合并/观察延迟、HTML 常驻浏览器/字体等价/缓存、CSS 确定性 seek、完成页及静默编码取消已修改。没有替换 mpv，没有建立第二套播放时钟，没有更改识别或工程数据 schema。

**仍未关闭**：原用户约 200ms 边界冻结在当前夹具未重现；最终包双轨 HTML 112 边界 P95 8.112ms、移动paint最大66.212ms，8ms/50ms门均失败；HTML鼠标反馈max45.959ms、播放单点P95 71.459ms也未全满足一帧/69ms目标。新AI主题出现112ms非边界心跳停顿。最终包HTML冷110.590s未达90s；旧成片入场相位仍有差，严格视觉等价未全闭合。下文给出失败证据及下一步，不以“更流畅”替代验收。

最终包与冻结结果见本文后续“最终包复验”。r1–r5 是保留的中间包：r1 随后补了静默编码取消，r2 随后补了静态完成页 receipt 转交，r3 随后补了准备任务副本与原任务共享元数据，r4 复测发现 seeking=false 早于目标帧导致轮询退回150ms；r5又发现CSS提前退场，已修正，不能把中间包当最终交付。

## 两个历史 CLI 请求

安全摘要与本地重放证据：[request-forensics.json](request-forensics.json)。时间为北京时间，2026-09-11。

| 请求 | Provider | 时间线 | 已证明的根因与证据边界 |
|---|---|---|---|
| `369666ee561c4e519c12366767f17d69` | grok_oauth / grok-4.6 | PROVIDER 23:29:48.075316 → CANCELLED 23:31:17.490292，89.415s | 旧 creative pipeline 把 89s deadline 并入 cancel_check，自动到期会被错误解释为 CLI 取消。历史日志没有用户按钮事件，因此不能排除同时主动点击，也不能声称证明任务被新检测替换。 |
| `7e40c9f057be473684ef0240f2b5c5e9` | DeepSeek V4 Pro | PROVIDER 23:32:25.907 → FAILED 23:33:34.212，68.305s；dismiss draft 23:40:03.965 又覆盖为 CANCELLED | 保存响应可重放触发 `428cd34:twobyteasr/web_theme.py:704` 的 `appearance=dict(payload.get("appearance") or {})`。`candidates[0].generated_source.appearance` 是 19 字符描述字符串，非 Mapping/JSON 对象。 |

该字符串 SHA256 为 `dbdf7783a4685f48b88793ad48d5f428a95c945b6cd7e72f4913a1f2079b4b3b`。交付记录不复制私有字幕/完整 Provider 响应。其他候选亦有非法 MotionSpec 类型和数值，不能把自然语言自动改造成作者未指定的样式。

两个请求存在相同 creative cache key，但 Provider 不同，未发现共享原始结果证据。历史没有 worker/thread、token ID、完整 traceback/stdout/stderr/UI callback 日志，摘要中缺失项明确为空；重放 traceback 是本轮重放，不伪装成历史原始堆栈。

修复内容：

- `structured_output.py` 仅直接复制 Mapping；JSON/fenced JSON 先解析；显式键值序列逐项验长；拒绝 list-of-dict/list-of-string/单元素序列。错误含字段路径、类型、长度等安全摘要。
- JSONL progress/warning 与唯一最终对象分流，支持 Codex `agent_message`，不把进度合并进最终对象。
- 检测、登录/账号、模型发现、连接测试、生成使用独立 operation/request/generation/token；每次回调同时核对身份与 generation，迟到/重复回调被丢弃，取消任务等待唯一终态后回收。
- deadline 单独抛超时；真实 cancel 后不继续解析；忽略草稿不覆盖原 FAILED 原因；新请求不复用旧错误。

真实 CLI 源码最小请求：第一次夹具遗漏字体变量，13.314s 被 schema 拒收，保留于 `codex-source/`；修正夹具后一次请求 **10.856s 成功**，`codex-source-corrected/`。r1/r2 包内各一次请求分别 10.759/11.569s 成功。发送内容只有合成“字幕测试”，没有私有工程字幕。最终 r6 的真实请求与 Studio 渲染见后文；CLI 请求通过包内审计入口调用生产 Provider，不冒充人工点击整个创作对话框。

## 播放头分层测量

诊断默认关闭，开启后内存有界记录（100,000 条），不在普通播放热路径落盘。记录 mpv time-pos、Clock observation/sample、Qt position、目标 playhead、paint、active cue、highlight、advanced prepare、输入、seek T0–T6，另有 5ms GUI 心跳。夹具是本地 1080p60、30s 视频，112 条相邻 225ms cue；双轨 HTML 使用完整 GSAP 主题。普通播放仍由 Project PlaybackClock 驱动。

| 环境/探针 | 边界样本 | handler P50 / P95 / P99，ms | handler 最大 | 移动 paint 最大 | GUI 心跳最大 |
|---|---:|---:|---:|---:|---:|
| 修改前 native，详细探针 | 112 | 2.751 / 4.496 / 4.925 | 19.039 | 35.097 | 详见 JSON |
| 修改前双轨 HTML，详细探针 | 112 | 4.894 / 9.619 / 10.646 | 23.824 | 详见 JSON | 72.375 |
| 修改前双轨 HTML，低开销探针 | 112 | 2.131 / 8.033 / 12.794 | 19.060 | 66.746 | 49.780 |
| 优化阶段源码 native，低开销+真实验证工程元数据 | 112 | 1.397 / 2.916 / 3.240 | 3.253 | **50.814** | 34.704 |
| 优化阶段源码双轨 HTML，同探针+元数据 | 112 | 2.428 / 6.913 / 8.782 | 9.031 | **74.705** | 58.292 |

详细探针与低开销探针开销不同，不能直接把两者差值全部归因于实现。严格比较保留同探针 HTML 基线。最终 native 移动 paint P50/P95/P99=16.028/19.833/36.043ms；HTML=16.019/30.038/45.115ms。

![最差绘制间隔的分层调用时序](playhead-timing.png)

上述时序来自最大 74.705ms 间隔附近的原始事件：部分时间 GUI/Clock 回调整体没有执行，并非某个已测边界函数独占 200ms。没有得到“200ms debounce 就是根因”的证据。已测模块没有出现边界同步整表重建/项目保存的长调用；未被探针覆盖的 native 绘制或系统调度仍可能造成长尾。各阶段分位数、到达间隔、16/33/50/100/200ms 心跳计数在 [boundary-web-production.json](boundary-web-production.json) 和压缩原始事件中。

实现调整限于单次 tick 几何复用、局部播放头更新、Windows 可见 Studio 的 1ms Python 线程交接租约。租约在隐藏/销毁时恢复，尊重外部策略。0.5ms 试验更差；普通播放强制同步 paint 使边界 P95 达 11.060ms，已撤回。同步局部反馈只保留在指针交互路径。

**不能关闭原用户现象**：受控原生/HTML 测试没有重现 200ms，但源码严格 50ms 门仍失败。下一步需以用户发生问题的运行状态做 Windows ETW/GIL/Qt native paint 关联，定位上述未执行窗口；不应用第二个假时钟掩盖它。

## 真实鼠标 seek 与拖动

测量路径为真实 QTest 鼠标输入 → 坐标映射 → Clock seek → mpv 提交 → ack → 已观察目标视频帧 T5 → playhead/字幕 T6。T5来自mpv近似frame info/time-pos观察，**不是显示器物理扫描时间**。最终代际必须匹配；Clock暂停落点误差 ≤1 帧、用户原播放/暂停状态保持，各模式各 56 次终态通过；该字段不等于真实视频PTS。双向、跨/不跨边界均混合在样本中，分组原始操作保留。

| 操作 | 修改前 native P50/P95/P99，ms | 优化阶段源码 native | 优化阶段源码双轨 HTML |
|---|---:|---:|---:|
| 暂停单点，n=16 | 98.359 / 110.031 / 110.031 | 20.000 / 24.836 / 24.836 | 22.342 / 57.049 / 57.049 |
| 播放单点，n=16 | 99.300 / 251.219 / 251.219 | 21.587 / 61.988 / 61.988 | 34.314 / 65.225 / 65.225 |
| 暂停连续点，n=6 | 旧代际探针无效，不比较 | 38.893 / 53.643 / 53.643 | 38.092 / 55.692 / 55.692 |
| 播放连续点，n=6 | 同上 | 38.897 / 55.939 / 55.939 | 37.874 / 54.828 / 54.828 |
| 暂停拖动，n=6 | 160.875 / 172.030 / 172.030 | 19.977 / 25.876 / 25.876 | 18.877 / 37.196 / 37.196 |
| 播放拖动，n=6 | 163.589 / 164.594 / 164.594 | 18.355 / 19.632 / 19.632 | 18.916 / 33.863 / 33.863 |

小样本 P95/P99 按排序后 floor(N×p) 索引 会等于最大值，不代表大规模线上分布。seek 是热进程测试，没有清空 OS 文件缓存，不能称物理冷缓存；上轮 215ms 冷首帧没有本轮同条件复验。

鼠标到目标 paint 共 520 个输入/模式；若目标已经完成绘制，重复 release 的视觉反馈记 0，不错误等待下一次 paint。原 source `result.json` 保存的是旧统计口径，修正口径单独导出，不改原始证据：native P50/P95/P99/max=0.914/1.638/3.420/7.868ms；HTML=0.932/1.601/5.966/**26.343**ms（3 个超过一帧）。因此 HTML 的“每次输入低于一帧”严格门仍未全过。

上述是首轮源码优化结果。随后 r4 冻结发现原生暂停单点 **172.372ms**、HTML **189.452ms** 的偶发长尾，不能只选源码好结果。原生异常不是模式首点：T0 2.766ms、T3 4.742ms、T4 7.374ms、T6 19.820ms、T8 29.218ms，T5 到172.372ms才记录；GUI没有>50ms心跳停顿。根因是T6先到时，16ms观察提前恢复150ms。可控事件序列测试精确复现150!=16；修为T5与T6都已观察到才恢复。修后源码单点暂停/播放 P95：native **32.416/38.708ms**、HTML **57.283/39.404ms**；各56终态通过。native输入max8.089ms，HTML16.910ms仍稍超一帧。冻结最终结果在后文，原始r4失败样本也归档。

策略：单击仅在 release 提交一次 exact；press 不先执行多余 pause/coarse。开始拖动后有界 16ms 合并 keyframe 预览，只保留最新目标；release 做最终 exact，并保留原播放意图。mpv actor seek 后 350ms 窗口以 8ms 观察，canvas 以 16ms 等待 **T5目标帧与T6 seeking=false两者**，结束后恢复普通频率；不在 GUI 同步等 ack、不 reloadfile、不重建 mpv。选择依据为 [mpv 官方 seek 语义](https://mpv.io/manual/master/)，没有将 SSD 当默认根因。最终冻结审计尝试读取video-frame-info/pts，但本机mpv始终返回null，视频PTS一帧门记为未通过/不可验证，不能用Clock目标替代。

## HTML 全片生产压制

同一实际视频 57.55s、1920×1080、60fps、3453 输出帧；2575 活动透明帧。冷指应用透明层缓存为空，不是清空 Windows 磁盘缓存。每次基准顺序运行，不与构建/其他媒体基准并行。

| 路径 | 上轮源码 | 本轮源码 | 差异/结论 |
|---|---:|---:|---|
| 普通 ASS | 11.69s | 11.391s | 在不退化 10% 门内 |
| 静态高级，应用冷/热 | 29.17s，首次40.10s | 28.145 / 28.411s | 在门内；其后 receipt 转交修复另做完整 headed 复验 |
| 完整 HTML，应用冷 | 221.48s | **107.045s** | 约 2.07×，仍未达 90s |
| 完整 HTML，应用热 | 单列未测 | **18.189s** | 透明层缓存命中，不当作首次提速 |

修正后的冷/热源数据：[source-exports-tail-fixed.json](source-exports-tail-fixed.json)。冷 HTML：bundle 0.850s；参考 Chrome+Headless Shell 启动 0.974s；composition 0.467s；页面/PNG阶段合计 **65.439s**；每段最后PNG后的ProRes编码合计 **20.309s**（1.442/12.855/2.290/3.723）；Remotion总调用89.374s，最终合成8.860s，mux/验证约1.800s。上轮HTML逐帧202.631s，占整片91.5%。这是一组有完整字幕保持段的重新测量。

早期源码103.571/17.816s与r5冷104.821s的数据保存在[source-exports.json](source-exports.json)及r5中间证据中。那些输出能完整解码，但存在提前退场，**已撤销HTML视觉通过判定，不作为最终有效提速依据**。普通/静态路径未受该CSS问题影响。

### 内部并发实测

同一240帧任务，最终字体配置与最终代码，顺序采样；CPU 是进程树占整机百分比，RAM 是进程树峰值。GPU/VRAM 来自整块 GPU 的 CSV，不能说是独占本进程。

| 页面数 | render秒 | 总FPS | 每页平均FPS | CPU整机均值 | RAM峰值 |
|---:|---:|---:|---:|---:|---:|
| 2 | 9.702 | 24.74 | 12.37 | 2.69% | 1.05GiB |
| 3 | 6.905 | 34.76 | 11.59 | 4.28% | 1.20GiB |
| 4 | 5.354 | 44.83 | 11.21 | 5.33% | 1.31GiB |
详细 browser/page/navigation/fonts/mount/capture/CDP command 计数与 Performance Script/Layout 数据：[renderer-profiles-tail-fixed.json](renderer-profiles-tail-fixed.json)。GPU 文件为 `profile-tail-{2,3,4}-gpu.csv`。对照系统 Chrome 2/3/4页19.208/18.750/18.479s；增加页面在旧浏览器路径几乎没有收益。

整块GPU在2/3/4页运行的平均使用率分别2.00%/2.07%/2.11%，峰值分别3.0/3.0/4.0%，VRAM峰值分别2156.0/2160.0/2160.0MiB。包含桌面其他进程，[GPU摘要](gpu-summary-tail-fixed.json)与原CSV同时保留。第一次尾段profile与离线像素差计算重叠，仅保存在tmp；本表采用二者结束后独立顺序运行的profile-tail-isolated数据。

生产采用一次 bundle、一个常驻 browser、一次 composition、顺序分段调用官方 renderMedia，每段最多4页；页面内每帧确定性 seek，不每帧导航/挂载。headless shell 使用已有打包资源。`BrowserContext.newPage` 导航前应用通用字体配置，参考值来自全新合成中文页面，无用户 Chrome profile 读取。只对比 browser.newPage 不够，因为 renderMedia worker 从 context 开页。

缓存 key 包含代码/主题/文字/样式/位置/duration/分辨率/fonts/browser版本文件信息；浏览器列表先排序避免随机失效。overlay 及校验 sidecar 原子发布，使用前验证 SHA256，损坏为 miss。最终压缩 overlay cache 自动淘汰至 2GiB；**临时全尺寸 PNG 峰值尚未纳入全局 2GiB 上限**，不能宣称所有中间文件均满足用户预算。

没有裁剪全画布、没有冻结保持段持续材质、没有降分辨率/FPS/透明层质量、没有删动画。短路部分准备流程只提升约6.5%且增加反向生命周期风险，已撤回。自制无背压帧管线没有采用：本机安装的 Remotion ProRes 路径不支持 parallel encoding，仍先 PNG 后 ProRes；这是剩余约20.3s的明确串行瓶颈。下一步应以有界原始帧/编码流水实验争取至少18s，并先完成alpha等价；不能直接无界管道替换。参考：[官方 renderFrames](https://www.remotion.dev/docs/renderer/render-frames)、[Headless Shell](https://www.remotion.dev/docs/miscellaneous/chrome-headless-shell)，并核对本地已安装源码。

## CSS、GSAP 与透明像素验证

100/300/500ms、1.5/3/6s 六类 cue，每类覆盖开始前、入场10/50/90%、保持前中后、出场10/50/90%、结束后，共73采样帧，含正向与倒序。同尺寸全 alpha，不裁剪。CSS 首次测试发现 pending pause 覆盖 currentTime，新 animation 对象的 fitted cache 也未失效；修前 CSS 浏览器最大误差58.64/255、倒序84.65/255，不能接受。

修复 CSS pause→ready→检查当前对象身份→拟合→seek，有限重试；拟合缓存按动画实例失效。另发现中文 Chrome monospace 为 NSimSun，shell 为 Courier New，已通过 CDP 映射六种通用族对齐。作者字体栈保持原样。

| 检查 | CSS | 完整 GSAP |
|---|---:|---:|
| Chrome与Shell最大可见区域 premultiplied RGBA MAE /255 | 1.1498 | 0.4750 |
| 可见/全透明状态不一致帧 | 0 | 0 |
| 同浏览器正向/倒序73帧最大像素差 | **0.0310** | **0** |

源数据：[最终CSS](alpha-equivalence-css-tail-fixed.json)、[最终GSAP](alpha-equivalence-gsap-tail-fixed.json)。跨浏览器仍有极小 Skia/filter 抗锯齿差，不是逐像素完全一致。最终矩阵的“before”指系统 Chrome + 修正后的共同 runtime；旧 CSS runtime 本身不确定性另列，不能把坏相位当作视觉基准。

| CSS 系统Chrome | CSS Headless Shell |
|---|---|
| ![CSS before](css-before.png) | ![CSS after](css-after.png) |

| GSAP 系统Chrome | GSAP Headless Shell |
|---|---|
| ![GSAP before](gsap-before.png) | ![GSAP after](gsap-after.png) |

最终检查发现一个跨浏览器比较本身无法发现的错误：两边都把作者 `wt-dealer-retrieve` / `wt-claw-grab` 错计作入场，导致已对齐cue尾的动画再次压缩，r5在frame60已缩走而旧片还在保持。修正按“有限、延迟、结束时间对齐cue尾”识别尾段。新增实际浏览器七时长100/300/500/1150/1500/3000/6000ms回归：旧实现7失败，修后7通过，保持段opacity/transform及作者退场delay均断言。[七时长明细](cue-tail-regression.json)。

旧有效成片与修正源码68时刻对照：bottom530px RGB MAE均值0.800/255，最大4.626/255出现在新cue入场首帧1517。frame60保持已恢复，frame1517仍有入场相位差，**不能全部解释成编码噪声，也不能宣称与旧成片严格视觉等价已全过**。旧pending-pause运行时存在非确定性；当前同浏览器正反方向差极小，但无法倒推出旧视频每帧原始浏览器时间。冻结成片的独立解码结果在后文。

| 旧成片入场frame1517 | 修正后相同frame1517 |
|---|---|
| ![旧入场](entry-before-1517.png) | ![新入场](entry-after-1517.png) |

矩阵主题作者外观与原生 Heavy90 预设是不同夹具；不把这组像素矩阵冒充字体 Heavy900/15字单行证明。后者来自字体专项测试与真实 preset-export 四范围、幂等、保存重开及作者值断言。

## 完成页与取消

![源码 Slate 主题真实完成页](completion-source.png)

960逻辑宽结果面板，左16:9成片，右小成功状态、单行省略文件名/完整 tooltip、真实参数与实际耗时、复制路径。Coral“播放成片”为主，其余为中性按钮；窄窗口上下排列，允许纵向滚动到操作区。缩略图在原有完整 FFmpeg 解码校验中同时取一张640px JPEG，GUI 不再开重型取帧进程。

`co mpletion-{125,150,200}.json` 记录真实 DPR1.25/1.5/2.0，不把桌面基准1.75再乘 QT_SCALE_FACTOR 的实验误报为150/200%。每种宽1600、中1050、窄710逻辑窗口，8项交互通过：Enter、Esc、复制、tooltip、文件移动错误、播放器启动错误、Explorer select 参数等。Explorer 测的是调用参数与故障提示，不宣称外部 Explorer 窗口实际选中文件已人工验收。

![200% 窄窗口操作区](completion-narrow-200.png)

设计先截真实应用再微调：修正16:9缩略图高度、setup页最小宽度干扰、主题刷新丢失14px基线。r2再次发现静态出口没转交receipt，已补齐并将缩略图存在性作为审计硬门；源码静态真实全片复验通过，完成页 GUI 5.895ms。

取消也做了真实进程验证：旧 stdout.readline 在静默编码期间阻塞 cancel；独立50ms watchdog 不依赖输出，复用既有 process-tree 停止。测试先失败（约3.36s由救援定时器结束），修后通过。真实 HTML 渲染中取消 **359.723ms** 返回，预先存在MP4 SHA不变，记录的 Node/Chrome 后代存活数0，临时render目录0。详见最终归档 `html-cancel-source.json`。job 上 completion receipt 是临时运行数据，不进入持久 queue/settings/project schema。

自动审批拒绝向 agy/Gemini 外传截图，理由是画面/文件名属于未明确授权外传的本地资料；未重试或绕过，改为本地直接看图完成检查。

## 最终包复验

最终独立完整onedir包：`dist/cli-playhead-html-20260912-r6/2ByteASR/2ByteASR.exe`，实现 **22dce5c**，构建106.316s。请保留整个`2ByteASR`目录，不能只复制EXE。根默认启动器仍为此前用户选定版本，本轮未替换。

- EXE：12,292,896 bytes，SHA256 `2f9338226c34869fc32a5638f0f2eb61e13ae6d3e741241e1f9a94608e29e180`。
- SourceSHA `f8eab2f40831e90c2d3e54aa5c7ddd19d8a74222698efe594b8e9844b342e274`；557输入/545原文件/284编译模块/4主题资源零差异。[Build Truth](build-truth.json)。git_dirty=true来自旧未追踪备份及本轮交付文档，不以dirty字段代替实际源码比对。
- 包内真实Codex一次最小请求 **11.194s成功**，原生成主题随后在正常Studio入口打开、播放32cue并人工编辑路径验证。测试内容为合成字幕。

| 最终包完整57.55秒压制 | 耗时 | 完成页GUI处理 | 封面/60fps/1080p参数 |
|---|---:|---:|---|
| 普通ASS | 11.620s | 7.286ms | 通过 |
| 静态高级 | 28.606s | 6.259ms | 通过 |
| 完整HTML，应用冷缓存 | 110.590s | 5.830ms | 通过 |

普通/静态相对上轮源码11.69/29.17秒均在10%回归门内；HTML相对上一轮冻结228.746秒为2.07倍速度，仍未达90秒。热缓存18.189秒来自单独源码测试，不冒称冻结热缓存。三份成片各3453帧、1920×1080/60fps/57.55秒，完整独立PyAV解码、最后三帧各不相同、PTS=57.500/57.516667/57.533333秒；音频独立解码SHA均为`373563a9f63657a01d60a343aa9f261d13b10154ed0e566bf6743cd1b82726be`。各20cue保持段有烧录像素，四范围/幂等/保存重开及Heavy900/90px断言通过。[完整成片数据](final-media.json)。修正后的源码HTML与最终冻结HTML整文件SHA相同：`3ab893d3edb60f65a8bfeb27243bc3a3936e3690f5aea0b6eb4d08d0d351ec51`；说明源码与冻结输出逐字节一致。这不替代相对旧成片的动画相位限制。

![最终EXE真实完成页](completion-frozen.png)

| 最终包112边界 | handler P50/P95/P99，ms | handler最大 | paint P50/P95/P99，ms | paint最大 | 严格50ms门 |
|---|---:|---:|---:|---:|---|
| 原生 | 1.430 / 2.897 / 16.544 | 31.457 | 16.037 / 19.788 / 39.916 | 49.736 | 通过 |
| 双轨HTML | 2.484 / 8.112 / 8.916 | 34.570 | 16.032 / 29.012 / 44.596 | 66.212 | 未通过 |

| 最终包真实鼠标，ms | 原生P50/P95/P99 | 双轨HTML P50/P95/P99 |
|---|---:|---:|
| 暂停单点 n=16 | 20.729 / 49.617 / 49.617 | 27.249 / 53.154 / 53.154 |
| 播放单点 n=16 | 35.337 / 37.418 / 37.418 | 35.313 / 71.459 / 71.459 |
| 暂停连续点击 n=6 | 36.695 / 53.186 / 53.186 | 38.304 / 54.668 / 54.668 |
| 播放连续点击 n=6 | 40.615 / 79.268 / 79.268 | 40.393 / 52.557 / 52.557 |
| 暂停拖动 n=6 | 19.253 / 19.768 / 19.768 | 19.514 / 30.734 / 30.734 |
| 播放拖动 n=6 | 19.067 / 20.238 / 20.238 | 19.028 / 27.267 / 27.267 |

| 鼠标到paint，520输入 | P50/P95/P99，ms | 最大，ms | 每次低于一帧 |
|---|---:|---:|---|
| 原生 | 0.872 / 1.418 / 2.983 | 7.393 | 通过 |
| 双轨HTML | 0.940 / 1.649 / 6.362 | 45.959 | 未通过 |

各56个操作终态、Clock暂停落点与用户原播放状态检查通过。mpv `video-frame-info/pts` 全为空，所以额外视频PTS一帧检查为false；原始result的总体passed仍保留false，未改写成通过。T5基于近似frame-info/time-pos，不能充当物理扫描时间或精确视频PTS。

| 双轨HTML分层到达间隔 | P50/P95/P99，ms | 最大，ms |
|---|---:|---:|
| mpv_time_pos | 0.011 / 50.058 / 75.121 | 90.844 |
| clock_observe | 151.561 / 161.584 / 167.804 | 168.143 |
| clock_sample | 7.510 / 18.212 / 25.585 | 43.055 |
| playhead_target | 16.059 / 23.288 / 34.090 | 49.387 |
| playhead_paint | 16.032 / 29.012 / 44.596 | 66.212 |

clock_observe为正常校正频率，clock_sample是同一权威Clock的展示采样；不能把约150ms观察间隔误称播放头150ms冻结。mpv重复property事件也不是视频帧率。

实际生成主题的详细探针：7/7项通过；未通过项：无。[原始检查](frozen-ai-theme.json)。32cue的详细探针不同于112cue低开销探针，不能混用P95。

实际生成主题的边界handler P50/P95/P99=5.815 / 7.243 / 24.127ms；普通帧间隔最大112.783ms，GUI心跳最大112.112ms。7项边界/编辑检查通过不代表全部非边界UI长尾通过，100ms以上非边界停顿仍保留。

![新生成主题的mpv实际合成画面](ai-video-frozen.png)

多轨正常入口共22/22项通过：V1-only、V2-only、双轨选择、A1/A2混音、4×暂停/恢复/seek、隐藏及恢复V2、回1×。[多轨记录](multitrack-frozen.json)。本轮未完整headed复验隐藏V1及trim/移动，后两者有ClipTimeMapper与multitrack回归；设备PCM/音轨证据不能替代扬声器物理同步测量。

补充截图落帧实验保留为失败取证：57次同步截图平均138.451ms、最大351.283ms，干扰高频操作，只有3个时间窗口匹配且capture时的time-pos与目标不一致。没有满足目标对齐前提，不能用它判断真实最终落帧，更不能作为性能通过证据。[实验原记录](seek-pixels-frozen.json)。

最终冻结HTML对旧成片68时刻bottom530px RGB MAE均值0.800、最大4.626/255。保持段提前退场已修，入场相位的严格旧片等价仍保留为未关闭项。r5的104.821秒HTML输出与失败像素证据保存于`r5-intermediate/`，未混入最终成片结论。


## 验证命令与提交

从仓库根目录执行；运行参数中的 `BASE` 指 `tmp/cli-playhead-html-20260911`。所有写入保持在本轮隔离目录。测试逐文件启动，Qt offscreen；headed采用正常入口，不能用合成单元测试替代。

```powershell
& .venv-main/Scripts/python.exe tmp/cli-playhead-html-20260911/run_tests.py
& .venv-main/Scripts/python.exe tmp/cli-playhead-html-20260911/run_tests.py test_preset_font_contract test_ass_font_units test_studio_fonts test_material_font_stack test_gui_thread_handoff test_advanced_export_cancellation test_seek_observation_settlement
& .venv-main/Scripts/python.exe scripts/verify_studio_build_truth.py dist/cli-playhead-html-20260912-r6/2ByteASR/2ByteASR.exe --output tmp/cli-playhead-html-20260911/build-truth-r6.json
& .venv-main/Scripts/python.exe tmp/cli-playhead-html-20260911/final_suite.py cli native static html
& .venv-main/Scripts/python.exe tmp/cli-playhead-html-20260911/final_suite.py seek-native seek-web boundary-native boundary-web ai-theme
& .venv-main/Scripts/python.exe tmp/cli-playhead-html-20260911/dual_track_final.py
```

构建采用 `packaging/2byteasr_main.spec` 的完整 onedir，独立 `--distpath dist/cli-playhead-html-20260912-r6` 和本轮 tmp workpath；没有替换根目录默认启动器。

测试失败历史保留：CSS相位/字体不一致、普通播放同步paint退化、CSS/GSAP测试页字体server寿命问题、重用pytest临时目录导致Windows锁文件清理失败、静默取消、r2静态缩略图缺失。每项的修正/弃用已说明；不把旧失败日志删除后称从未失败。

本地里程碑：`2ebc77c` 类型/取消；`462a8a8` 回调身份/真实CLI；`cea7c11` seek/Clock诊断；`ecb54bc` HTML/字体/runtime/完成页；`7ebeafc` 静默编码取消；`c0e5477` 静态receipt；`1c1f0ba` 准备任务共享receipt。修改文件清单见最终归档，最终文档提交独立追加。未 push。

播放实现提交 `6fa3f8c`：等待目标帧后再恢复idle轮询，新增确定性先失败后通过的事件顺序测试。动画提交 `22dce5c`：按作者cue尾识别有限退场，实际浏览器七时长先失败后通过。累计151项Python定向/相关回归通过、0失败/错误/跳过，明细 [tests.json](tests.json)。这不是全仓库所有测试通过的声明。

## 未解决问题与下一步

1. 原用户200ms冻结未重现；最终HTML边界P958.112ms超8ms、paint最大66.212ms，新AI夹具非边界GUI心跳112.112ms，需针对实际发生窗口做native调度/Qt paint/GIL关联，活动计划保持开放。
2. 最终EXE HTML冷110.590s（源码107.045s）未达90s/理想60s；65.439s页面/PNG和20.309s串行ProRes为量化瓶颈，下一实验必须有界背压并保持alpha与正反seek等价。
3. 完整临时PNG峰值未纳入2GiB全局预算；现2GiB保证只覆盖最终压缩overlay缓存。
4. HTML输入反馈有超过一帧长尾；物理显示scanout、物理冷缓存首帧和完整真人创作对话框交互不在本轮已证明范围。
5. 历史请求没有完整线程/token/UI操作日志，不能补造第一条取消的唯一历史来源；已修正可重现的deadline误分类和状态覆盖路径。

6. 与旧成片的入场相位仍有可见差；七时长保持/退场断言及当前浏览器正反复现通过，不等于旧成片全帧视觉等价。

冻结未通过项见“最终包复验”；不据源码通过推断冻结通过。
