# 2026-09-12 存储、字幕边界与 CLI 输入预算交接

本轮已实施并提交源码、真实 API 重放和多项本地验收；**未达到新包交付条件**。高级短 cue/重叠、双说话人 native 播放重影、严格连续播放和 AI 三稿闭环仍未全部通过，遵守先验收后构建的约束，本轮没有新建完整包。下面区分真实像素、源码测试、真实 Provider 与未执行项，不包含用户验收声明。

## 1. 存储清理

初轮只处理仓库根 `tmp` 的确认集合，逐文件独占句柄读取 SHA、拒绝 reparse、再删除；Git、模型、虚拟环境、原片、用户工程、现有 dist 保留。

| 项目 | 文件数 | 逻辑字节 | 分配空间字节 |
|---|---:|---:|---:|
| 清理前 | 238,468 | 103,240,340,943 | 103,551,725,944 |
| 删除集合 | 131,226 | 77,840,252,495 | 77,967,066,552 |
| 初轮复查 | 107,438 | 25,584,574,803 | 25,774,365,632 |

当时卷可用空间净增 77,869,457,408 字节，亦受其他进程写入影响。删除类别包括已完成的测试视频/音频/光栅、重复矩阵、临时字体副本、可重建渲染/打包缓存及已无损压缩的175份大日志。1,464个占用文件跳过、507个reparse未触碰。保留约8.886GB权重、5.707GB旧包/来源未确认媒体，以及源码、环境与必要证据。

[总量与分类](evidence/cleanup/summary.json)、[逐文件 SHA 删除清单](evidence/cleanup/deleted-files.jsonl.gz)、[保留原因](evidence/cleanup/keep-files.jsonl.gz)、[占用跳过](evidence/cleanup/cleanup-result.json)。

收尾另删除37,585文件/10,938,347,056分配字节，4,146个占用文件跳过；两次累计删除88,905,413,608分配字节。最终tmp为44,022,965,312分配字节，较初始净减59,528,760,632字节。37个本轮测试venv约14.80GB依原禁删指令保留，额外删除询问尚未收到回复。[收尾清单与保护检查](evidence/teardown/summary.json)。

## 2. 相邻字幕空白的根因和实现

修前无动画 HTML 的媒体帧60/61仍为A，62/63为零正文像素，64才为B。流程先撤销A，再等待B的PNG/解码/GUI发布；75ms事件排空、150ms同步及重复16ms排队放大空窗。1000条 native 的另一根因是同次事务内混用平滑播头和离散视频帧，导致可见性与cue选择不同步。

已实现32MiB真实首帧缓存、后台解码/预打包BGRA、内容复用与严格项目/样式/viewport身份、单次离散帧事务，以及由现有mpv观察线程发布已准备且不重叠的区间。没有延长A、提前B或加epsilon。短无缝场景三路39个边界帧通过，单说话人60fps native1000条全部采样且零失败。

残留：观察事件和overlay IPC尚未绑定同一次视频呈现；命令排队通常小于1ms，部分确认跨越16ms刷新。最新1000条静态27/HTML39个采样仍为旧cue，不能把“没有空白”替代“首帧正确”。入口为 `CaptionBoundaryPublisher`、`MpvController` 和 `StudioAdvancedFlowMixin._prepare_caption_pixels`。

## 3. 真实帧与矩阵

[修前证据](evidence/boundary/boundary-html-before-r2/boundary-pixels.json)、[首次修后三路证据](evidence/boundary/boundary-three-r1/boundary-pixels.json)、[1000条及四DPI证据](evidence/source-acceptance/manifest.json)、[本轮最终本地证据](evidence/local-final/manifest.json)。PTS来自合成媒体画面内嵌帧号，按源帧率还原有理时间，独立于Clock；通用mpv `video-frame-info.pts` 仍未取得，日志里的映射时间不能冒充解码帧PTS。

| 新增实屏场景（双说话人） | native | 高级静态 | HTML |
|---|---|---|---|
| 24fps，20条，无间隙 | B存在但播放重影，严格mask失败 | 首1s交界通过，后续2个旧cue采样 | 连续、seek、scrub通过 |
| 30fps，100ms空隙 | B播放重影，严格mask失败 | 连续、seek、scrub通过 | 连续、seek、scrub通过 |
| 60fps，1ms空隙 | 空隙正确，B播放重影 | 连续、seek、scrub通过 | 连续、seek、scrub通过 |
| 59.94fps，100ms重叠 | 严格mask失败 | 6个重叠采样未显示全部cue | 6个重叠采样未显示全部cue |

1ms空隙的实际媒体帧54–59为A；60=1000ms为空；61=3050/3ms为B，之后保持B。三路正式短导出各完整解码240帧、各13个边界帧通过：[输出和计数](evidence/local-final/boundary-gap1-exports/result.json)。

原暂停分类错误地混入随后scrub的过渡帧；按绿色播放标记对齐记录阶段、限定稳定窗口后，12路精确seek与scrub均通过。原结果与独立 `analysis-calibrated` 结果同时保留，IoU阈值仍0.4。该时间对齐另有未测点击/显示延迟，不宣称其总误差只有一帧：[测量限制](evidence/local-final/measurement-limits.json)。

双说话人native重影已由**播放中的mpv内部截图**复现，Qt窗口截图没有字幕覆盖层，排除只由WGC采集产生。暂停白字4287像素/bbox283×34，播放4934/bbox289×38；未把Unknown重标成通过。[原生播放图](evidence/local-final/native-ghost-probe/native-playing-mpv.png)、[对照与计数](evidence/local-final/native24-reference-diagnostic.json)。下一入口是动态ASS的mpv装载/呈现；单说话人1000条的通过不能泛化到此场景。

## 4. df50输入预算

原请求 `df50dee3b9534e348cdfb5949401ec12` 是Grok首次三稿，并非局部修复。旧请求0.113394秒在启动模型前失败。

| 项目 | 旧适配 | 新生产路径安全重放 |
|---|---:|---:|
| 原始prompt UTF-8 | 26,750B（适配26,757B） | 原prompt SHA不变 |
| schema | 8,793B，prompt/参数重复 | 保留完整schema，去掉重复内联副本 |
| 截图数 | 1 | 1 |
| 图片 | 原1920×1080/311,221B；旧压缩256×144/6,001B | 960×540 JPEG/68,982B |
| 实际Windows argv UTF-16 | 44,358，超过32,767及内部31,500 | 10,671 |
| 输入传输 | prompt-json 36,824B直接塞argv | 官方ACP JSON prompt-file 110,648B |
| token | 旧输入预算估算14,152 | 输入估算11,242，输出预留14,000 |

估算不是模型计费。原prompt SHA `3aa5e16286a77a6c0d4d4ad0b64ce7428be16c1d86c8a08a29b717784ccfb9f0`。本机Grok1.0.5官方help、公开实现与空数组负向解析确认.json文件协议，不猜图片格式；临时payload在finally清理。[前后数据与协议](evidence/budget/files.json)。

五类操作分别设预算；单局部默认1张裁图、对比才2张，纯数值无图；严格路径/必要局部源码与完整结构diff，DOM冲突仅重做对应候选。超预算在CLI/API启动前失败。真实正常请求均越过原argv问题，但不能因此称三稿生成成功。

## 5. 真实调用、次数和费用

DeepSeek原稿不修改。cfd父 `cfd03cec2bc546fe9dd13dd5acd1589a`，fbbc父 `fbbc674ba397498e8d0d0c91ba017d81`。

| 子请求 | HTTP响应ID | 秒 | tokens | 结果 |
|---|---|---:|---:|---|
| 2723c074078746fc8f5d278de9cf632c | f80848f3-e741-4206-bc58-11f16e3a26c8 | 3.375 | 1707 | cfd 7字段通过 |
| e4c8709d46f244d5ada5120540a3089a | 6bac5952-e44b-4caa-915f-16aaa1bce210 | 5.187 | 2589 | fbbc把schema当字段值，拒收 |
| 394595ee744a48b49a1d7a86b03bd7f9 | cf832857-4ac4-4963-b6ec-eaebe14f8fa8 | 1.656 | 625 | 确定性元数据本地转换后，仅2个数值通过 |

合计3次HTTP、4921tokens；美元费用未返回。[原始回执、diff与重验](evidence/budget/files.json)。这是技术修复重放，不是历史主题视觉验收或应用。

Grok三轮正常生成，共4次CLI调用：

| 正常父请求/子请求 | 耗时 | 结果 |
|---|---:|---|
| 1c41e1a98159487a8ab6bc91b1e4ff7c | 89.391s | 无有效正文超时 |
| f155db1789384511ab6efffa30274252 | 300.187s | 无有效正文超时 |
| 93bb28c142df46b8b0d7b053e2cf9700 主调用 | CLI receipt496.332s，应用约498s | 返回三JSON但缺实际HTML/CSS，严格拒收 |
| 34c0ab9525714094bbf78975e7cc9714 子调用 | 65.203s | 单候选再生成超时 |

第三轮主CLI内部请求 `22c3c913801d40819665e30681f06df7`，session `01a09547-a364-7f83-88b3-4cb22ef4f6bd`，receipt UUID `a9e2b562-3b97-4352-bca5-98bbf590bf9b`。实际输入16868/输出33368tokens，已知费用 **$0.07956272**；其他超时调用费用未知，不能将其视为零。应用层总计7次真实生成/修复尝试（3次HTTP、4次CLI执行），额度已用完，之后无外发。[详细原始证据](evidence/refinements/manifest.json)。

## 6. AI完整闭环实际状态

三轮均未得到合格三稿，因此没有合格15帧，没有评分或selected_id，没有选择、应用、主题/工程保存和新进程重开。未伪填USER VERIFIED，也未调用外部视觉评审。第三轮隔离配置允许更长窗口，用户原300秒设置保持；供应商原始结果在修改前保留。不能追加第四轮，也不能以离线fixture替代真实闭环。

## 7. 旧失败状态

| 项目 | 当前结论 |
|---|---|
| 超长单行/180px 2343.06px超过1814px | 稳定软换行，保留字号和全部文字；源码实屏通过 |
| 显式多行被合并 | 保留换行，ASS/Qt/HTML/导出相关验证通过 |
| 长句和选框四DPI | 125/150/175/200%各128，总512通过；Astra已亲看六张175%图 |
| 旧空心/碎笔画 | Cubic11细字被居中描边覆盖填充；默认stroke→fill修正。相同alpha下A白字994→6510，其他两稿2566→6790、2565→6805 |
| p24b missing resolved_caption两项 | 兼容无该元数据的轻量snapshot，相关测试通过 |
| round19旧setInterval/position_overlay | fixture按当前setTimeout、overlay与Clock契约修正，相关测试通过 |
| 其他旧测试 | 完整主跑2699通过/1跳过/1文件崩溃；两个夹具修正后15项复测通过，按文件最新覆盖2702通过，无剩余失败/错误/跳过 |
| P6.2 | 正常入口22门通过 |
| 57.55秒三路成片 | 正常导出通过；每路3453帧/PTS/音频/尾帧/20句正文通过 |
| 取消导出 | 27门通过，932.554ms，旧输出不变、无成功回执、临时目录和子进程清理 |
| 高级首帧/重叠、native双说话人 | 仍有上述真实失败 |
| 严格连续播放四门 | light仅心跳通过；其他三门失败 |
| mpv原生视频帧PTS | 通用路径未取得；仅受控barcode夹具可还原真实帧PTS |
| 旧HTML严格像素等价 | 未重新完成。初轮清理中删除了原95,582,880B参考视频，SHA与历史68点记录保留，不能以新输出替代它 |

旧HTML参考SHA `5d72570184234cf4716907ae0189d28d309f1354c337a464e3a98ba6a2f053c1`。历史最大MAE4.6264134565是旧记录，不是本轮重新测得。此次删除使按原文件重新比较受限，明确保留未通过。

连续播放light实测：边界P99 **43.3909ms**（门20）、移动max **50.1382ms**（门33.4）、心跳max **36.9174ms**（门50）、边界-普通P95 **13.1607ms**（门4）。有效详细诊断r2仍失败并有探针开销：prepare_window P99 19.3749、html_prepare_gui14.3279、apply_playhead17.5534。最差70.5998ms窗GUI同步信号链与后台MotionSpec重复验证/快照hash重合，GC仅0.79ms。后续入口 `caption_playback_cache._work` / `resolved_caption_style.resolve_caption_style` / GUI位置更新；不拿粗CPU计数为0断言已证明原生等待。

## 8. 修改与测试

核心职责：`caption_pixel_cache`/`caption_playback_cache`准备首帧，`caption_boundary_publisher`/mpv在严格身份下发布，`caption_frame_time`统一单帧事务；`provider_input_budget`/`ai_providers`管理预算与官方文件传输；creative pipeline与technical repair聚合独立错误并限制patch；caption_text_layout/HTML driver/Remotion保留换行和描边顺序。后续回归修复包括窗口回调生命期、HTTP收尾/截断分类、startup自检模块与导入顺序、空选框命中、显式项目库根、候选卡片布局，以及原落在return后的recipe校验。

首轮执行器的QSettings隔离、进程入口和退出清理不完整，相关失败不能单独判断产品现状；最终执行器已改为每文件独立INI目录。旧P5.2/P5.3测试还曾在根目录创建并清理自己的 `.phase-4b-test-state`，现已移入隔离tmp。文件哈希保护检查只覆盖明确列出的文件，不能当作所有用户偏好的全量审计。

过期fixture只按明确当前契约更新：播放不夺取编辑选择、Undo恢复旧选择、左拖ruler为scrub/Shift为pan、暂停保留倍率、28px输入框、溢出菜单、ASS字体单位换算、独立解码器读原媒体、流式Web/MotionSpec、三稿失败不回退与严格generation。完整原始失败记录保留，没有删除测试或提高门槛。

`run_tests.bat --output tmp/storage-boundary-cli-20260912/full-regression-final`：逐文件独立进程、offscreen、隔离QSettings/TEMP、禁真实Provider，compile与发布卫生一起执行，不设maxfail。完整309文件主跑：2699 passed / 0 failed / 0 JUnit errors / 1 skipped，另1文件退出码3221225477且无JUnit；整体主跑exit=1。唯一跳过是缺少旧p53媒体，现自生成真实1秒视频并执行concat+ffprobe；崩溃为诊断测试局部QApplication生命期，现模块持有。两完整文件最后15 passed/0 failed/0 errors/0 skipped。按文件最新结果合并覆盖2702 passed/0 failed/0 errors/0 skipped，明确来自主跑加补测，不能宣称一次全仓全绿。所有10轮原始输出/JUnit共2134份、压缩约1.70MB：[运行汇总](evidence/regression/summary.json)、[最新覆盖及来源](evidence/regression/current-test-coverage.json)、[源码前后相同](evidence/regression/final-regression-source-after.json)。

## 9. 提交、源码与运行方式

本轮已提交：`e84dfc1`清理、`782d478`边界、`03f3de7`预算与历史重放、`43fc10b`光栅/换行/超时、`6ea254f`帧事务与观察线程发布、`e9e4ada`完整回归执行器与缺陷修复、`9cc8544`阶段隔离与原生诊断、`898c223`自生成拼接夹具与Qt测试生命期。

冻结源码HEAD `9cc8544aa49b155aacef0e927390a12b3c955019`；SourceSHA **`93ca5591bc92d82eeeaea492459093ad1f76516279a53e3e85fcfc9084797f8b`**，590个输入。当前源码运行：在仓库执行 `.venv-main\Scripts\python.exe quick_start.py`。

本轮新包路径、EXE SHA、冻结矩阵均为**未生成/未执行**。既有默认启动器与dist保留，不能把源码结果写成EXE通过。最新既有motion-selection包来源6333101，EXE SHA `ac782e40ba8c6323bfb7fab71a126f4119fc50a691aa9cff5638b72930302c76`，并非本轮新实现。

## 10. 结束时空间与保护检查

最终复查660,837个文件，逻辑42,684,896,688字节、分配空间 **44,022,965,312字节（44.02GB，约41.00GiB）**，扫描错误0，3849个reparse保持未触碰。收尾删除10.94GB，卷可用空间净增10,923,384,832字节；4,146个占用文件约1.80GB继续保留，没有停止系统字体服务或强删。

本轮run保留18,433,460,352分配字节，其中37个测试venv14,796,990,512字节，其他证据/成片与占用文件约3.64GB。相较初轮清理后25.77GB，最终增加18.25GB，主要为受原禁删规则保护的测试环境；不能声称回到25.77GB。删除这些37个环境的额外询问尚未收到授权，所以当前没有删除。

[逐文件SHA删除manifest](evidence/teardown/deleted-files.jsonl.gz)、[分批/占用结果](evidence/teardown/teardown-v3-result.json)、[最终体积与保留原因](evidence/teardown/summary.json)、[保护文件及源码hash](evidence/teardown/protected-hashes-after.json)。根启动器、默认EXE、既有motion-selection EXE、用户修改报告和cfd/fbbc原稿六项hash均保持；生产SourceSHA与完整测试开始前相同。所有阶段原证据仍保留，未生成新包，活动计划因未过严格门保持active。
