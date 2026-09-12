# MotionSpec 定点修复与字幕选框交接

本轮已修改生产代码并执行真实Provider、headed与回归验证。**正常AI三稿闭环仍未通过**，不能以合成修复或几何通过替代。完整独立包及冻结验证已执行，下文分别列出通过、失败和未验证项。

## 1. 根因

MotionSpec：原validator只抛含修复建议的ValueError；名称恢复入口先做完整WebTheme校验，越界在这里中止。程序没有执行“只修该字段”的协议。新typed range error提供validator判定的精确路径、原值、类型及范围，rotationY仍为±80。

选框：Qt代理按基础style/布尔粗体估算并按viewport软换行，实际高级/HTML采用解析外观及最终变换。另一个实证根因是mpv未接收随包fonts目录，日志显示Heavy回退Arial/微软雅黑；Qt注册字体不代表mpv已加载。无选择handles来自只看播放头cue。新增拖动实测还发现普通字幕临时提升LIVE、多行文本被渲染器规范化后误选测量源，均已修正。

现在选框消费实际显示光栅：普通使用同ASS编译器/字体/libass，高级和拖动使用最终display raster，HTML使用同worker浏览器fonts.ready及两次布局帧后的语义主体/局部装饰范围和真实暂停alpha。光栅viewport→video contentRect→一次DPR，外加4逻辑像素padding。

## 2. 生产文件

| 文件 | 职责 |
|---|---|
| theme_motion.py | 类型化数值越界，保留严格范围 |
| motion_spec_repair.py | 私有验证witness、一次同Providerpatch、有限数值/白名单/完整diff/重验/receipt |
| caption_creative_pipeline.py | 正常作者输入接入事务，保存实发prompt/hash/schema/client类型 |
| studio_theme_draft.py、studio_ai_flow.py | operation/generation/stage/项目/取消/关闭守卫 |
| selection_geometry.py | 渲染器测量、事件合并、坐标链、过期拒绝、可控诊断 |
| studio_position_overlay.py | 消费测量框、清除旧框与未测量handles |
| studio_advanced_flow.py、studio_cue_controller.py | 人工selected和暂停可见性、失效入口 |
| studio_mpv.py | sub-fonts-dir加载真实随包字体 |
| live_web_preview.py、renderer/service.mjs | 同页字体/布局/主体测量，按暂停事件执行，排除全屏装饰 |

selection_geometry_audit.py、studio_acceptance_audit.py与verify脚本为隔离审计。未改ASR、用户工程/settings schema、播放时钟、输出协议及默认入口。见[ADR-0029](../../../adr/0029-numeric-patch-and-rendered-selection.md)。

## 3. 真实修复diff

DeepSeek/deepseek-v4-pro，同一生产request_motion_patch和现有客户端。合成父请求 `c1564f73294c4971a9cfae255d52db88`，repair `3198d5f184644ad9b17e2a87566addfd`，2.234秒、调用一次：

```diff
 candidates[0].generated_source.motionSpec.tracks[0].from.rotationY
-121
+80
```

完整类型敏感结构diff只有这一条，完整三稿契约重验通过；原输入对象、name/id/HTML/CSS/appearance/其他track不变。[receipt](evidence/synthetic-real-repair-r2/result.json)、[真实返回patch](evidence/synthetic-real-repair-r2/ledger/repair-3198d5f184644ad9b17e2a87566addfd.json)。

第一次独立合成请求返回根数组，被严格拒绝，原始记录保存在tmp/motion-selection-20260912/synthetic-real-repair。统一显式对象包装后，新独立请求才成功；不是一次生成内循环。此项是合成真实修复集成检查，不是正常UI创作闭环。

## 4. 历史取证与本地重放

两原稿均存在、未修改，ledger保存DeepSeek/deepseek-v4-pro文本输入，按当时代码映射为OpenAI compatible json_object路径。历史没有持久化effective prompt/HTTP正文；只能核对当时代码及堆栈中的共享schema/提示构造，不能补写为历史实发证据。新三轮prompt真实保存完整schema和rotationY minimum=-80/maximum=80。DeepSeek json_object不等于strict schema；Responses仍传真实schema，所有输出继续经过本地严格边界。

| 请求ID | 只改获准字段的离线副本diff | 完整重验 |
|---|---|---|
| cfd03cec2bc546fe9dd13dd5acd1589a | A tracks[0].from.rotationY 180→70 | 仍拒绝A tracks[4].to.rotationY=180；另有B rotation=360和B/C backgroundPositionX字符串 |
| fbbc674ba397498e8d0d0c91ba017d81 | A tracks[1].to.rotationY 180→70；tracks[2].from.rotationY −180→−70 | 数值通过后仍拒绝GSAP stageHtml非空 |

这两份明确是离线patch夹具，未应用工程，70不是模型返回。历史派生数据外发被自动审批拒绝，理由是未认可具体历史响应派生数据的外发授权；请求没有执行、没有绕过。真实边界另由上述合成请求验证。[安全取证](evidence/historical-safe.json)、[逐路径重放](evidence/history-offline/result.json)。

cfd磁盘SHA `690064024e7c103e377419337bc7e8fa18640e9ca69d8fb2df641592db41b69d`。fbbc磁盘CRLF SHA `fd1b3e7bee2a9814a2aefde2a82754f6ae09f8fb5376092382ab0d8a466471e1`，ledger规范化文本SHA `dd24838abc058226d3a315e8415333554d214ceb2e63765690c00552d8ff0a63`；换行差异不是原稿丢失或篡改。

## 5. 正常窗口真实API结果

| 轮次 / 请求ID | 秒 | 技术拒绝原因 |
|---|---:|---|
| 1 / 87a3399cfe9c427289bade9ed6d90b31 | 43.906 | 三稿DOM同构 |
| 2 / 70a3d711bcb545f89692ac0cc47ebd8f | 51.031 | backgroundPositionX字符串，非有限数字，不属于数值修复 |
| 3 / 9ece66884ccb43b6abdbd05c9d28332a | 44.640 | data:image/svg+xml违反既有url(#内部引用)安全门 |

每轮从正常quick_start窗口点击生成按钮，断言实际配置服务/模型和Provider worker；素材及配置隔离，real_user_click=false。三轮上限已用完，未发第四轮。**未进入完整15帧视觉审核、未评分/选择/应用/保存主题与工程/退出后新进程重开**。没有虚填selected_id，也没有改HTML安全门。旧稿碎笔画/左上偏置不能宣称闭环关闭。[三轮摘要](evidence/normal-ai-summary.json)，同目录保存原稿、实发prompt与ledger。

## 6. Headed几何与本人视觉

同句、短句、超长单行、多行输入×普通/静态/HTML×思源Heavy/Cubic11×125/150/175/200%DPI，96组，每档512项，合计2048通过/0失败。覆盖宽窗/resize、字号/粗细/字距/描边、拖动scale、切cue、播放/暂停/取消选择。实际DPR逐例断言，四档同SourceSHA `0908e32bc15144b0e3f7e6009305a6a373283fa94b0699a1f54fa3e1319eacae`。

同句普通字幕宽窗数据，bbox与选框均x,y,w,h：

| DPI | 光栅viewport | 字幕及描边bbox | Qt选框逻辑像素 | 截图 |
|---|---|---|---|---|
|125%|850×478|216,368,419,45|168.80,335.23,343.20,44.01|[图](evidence/geometry-source-matrix2/125-native-0-heavy-wide-native.png)|
|150%|1020×574|259,442,503,54|168.67,335.29,343.33,43.98|[图](evidence/geometry-source-matrix2/150-native-0-heavy-wide-native.png)|
|175%|1190×669|303,515,586,63|169.14,335.20,342.86,44.02|[图](evidence/geometry-source-matrix2/175-native-0-heavy-wide-native.png)|
|200%|1360×765|346,589,669,72|169.00,335.25,342.50,44.00|[图](evidence/geometry-source-matrix2/200-native-0-heavy-wide-native.png)|

上述contentRect均0,44.75,680,382.5，预览倍率0.53125；resize另测约0.30倍，实际值逐例保存。每边4逻辑像素，DPR不会重复放大。独立mpv像素门同时包含白字与黑描边，不只比较setter自身输出。[全几何数据](evidence/geometry-summary.json)。

额外HTML：scaleX=1.15、字距3px、行高1.35、全宽扫描线；18项通过。viewport960×540，主体bbox193,443,572,58，扫描线在框外。[本人已查看截图](evidence/geometry-special-source/html-0-heavy-wide-native.png)、[DOM/字体/transform与alpha](evidence/geometry-special-source/result.json)。

Astra直接看了多档普通/静态/HTML、拖动和全屏装饰图，未调用外部视觉审核。正常select_cue(None)会规范化为空字符串，handles确实隐藏，不伪称内部仍存JSON null。每例1.1秒播放期间测量计数不增长、框不显示；这不替代严格连续播放性能门。

限制：超长单行原排版越画布，部分路径将多行输入合成一行；包住可见像素不能冒充不裁切/换行保持通过。旧色条亮点干扰、未比较实际像素的首轮、拖动源/多行匹配失败全部保留在tmp，没有覆盖失败证据。

## 7. 测试命令与数量

`.venv-main/Scripts/python.exe tmp/motion-selection-20260912/run_regressions.py`：16文件逐进程offscreen/配置隔离，**200 passed / 4 failed / 0 skipped**。4项在入口459a4b2必要资源副本同样失败：p24b旧桩缺resolved_caption两项；round19旧setInterval期望及缺position_overlay各一项。[逐文件清单](evidence/regressions/result.json)，同目录有日志。

`run_tests.bat`，PYTEST_ADDOPTS=--maxfail=5：编译/compileall通过；**232 passed / 5 failed / 0 skipped**后停止，共42.610秒，不是全仓跑完。[日志](evidence/root-entry.log)。五项在入口HEAD对应三文件也失败，22过5败，[基线](evidence/baseline-root-r3.log)。发布卫生独立失败，旧备份/既有成片等原样保留，[日志](evidence/release-hygiene.log)。Node语法、git diff --check通过。

源码P6.2正常入口22/22；三路真实输出普通11.288246秒、静态29.811348秒、HTML107.203971秒。完整独立解码每份3453帧/1920×1080/60fps，全部PTS严格递增且在60fps网格、同源音频SHA、三张唯一尾帧、20cue保持段有实际烧录像素。正常窗口取消27/27，513.3885ms，旧成片副本SHA不变、所属子进程清理通过。[源码回归](evidence/source-checks.json)、[全解码](evidence/full-decode-source/result.json)、[取消](evidence/source-cancel/result.json)。冻结结果见下表与构建节；全部请求/录像/工程均为隔离验证，不是USER VERIFIED。

## 8. 尚未通过

- 正常AI三稿视觉/应用/保存/新进程重开：三次均技术拒绝。
- 历史整组响应：仅数字patch后仍有其他契约错误，历史真实外发修复未执行。
- 超长单行不裁切、多行保持、旧AI碎笔画精确光栅根因。
- 严格连续播放四门、mpv实际视频帧PTS、旧HTML严格像素等价沿用原未过状态。
- 全仓测试和发布卫生未过；旧失败不是通过。
- 离线自检源/新包/旧包均12过1败：180px夹具实测2343.06px超过1814px，字体已加载。没有改字号或断言换取通过。
- 新EXE没有另发真实Provider数值修复请求，包内代码一致性不冒充冻结真实API执行。

## 9. 提交与完整包

入口HEAD `459a4b2d9f0c666e6e0e95813e8c65f866eae9c9`。

- a294482：validator白名单与一次完整修复事务。
- e07455f：统一生产patch请求及真实合成Provider验证。
- 13197b6：当前显示光栅/共享字体选框、诊断、headed审计。
- 6333101：源码真实验证与四DPI证据归档，也是构建基线。
- 最终交接提交仅文档/证据，最终HEAD在交付回复及仓库git log中记录；它与上述构建提交分开。

用户已有上轮README修改及dist-prev-8f242df-prebuild保留。不push、不替换根默认启动器、不覆盖旧包。新的完整包已构建并复验：

- 目录：`dist/motion-selection-20260912-r1/2ByteASR`，16,270文件，1,769,279,149bytes（约1.65GiB）。
- 启动：保留整个目录，在其中双击 `2ByteASR.exe`；根默认启动器仍指向旧默认包。
- 构建提交：`6333101fafe442cd44d32c4c79a1a8f46d1bccc7`；其后仅交接文档/证据变动，无生产源码修改。
- SourceSHA：`0908e32bc15144b0e3f7e6009305a6a373283fa94b0699a1f54fa3e1319eacae`。
- EXE：12,364,332bytes；SHA256 `ac782e40ba8c6323bfb7fab71a126f4119fc50a691aa9cff5638b72930302c76`。
- 新dist/work/cache构建86.723秒；575输入/563原文件/296编译模块/4资源Build Truth零差异。
- git_dirty=true包含保留的用户修改；不能写成clean构建。受保护根EXE、默认包EXE和用户README SHA前后相同。

[Build Truth](evidence/build-truth.json)、[完整目录清单](evidence/package-files.json)、[包与保护文件摘要](evidence/package-summary.json)。证据目录按字节存储，防止Git换行转换改变原始响应/日志的SHA。

完整清单含16,266个COLLECT构建文件及冻结验收生成的4个文件：启动日志、startup-trace及两个Remotion webpack缓存。它们原样保留并单独列出来源，不算作构建源码；未发现其他额外文件。[最终逐文件核对](evidence/delivery-verification.json)同时检查包内现存字节、构建输入、保护文件和本地链接。初次核对因这4个运行产物被严格拒绝，原失败日志在tmp保留，复验只允许这4个已核实路径。

## 10. 分层结论

源码契约、合成真实Provider修复、源码headed、最终EXE、Astra本人读图、真人使用分别记录。USER VERIFIED未获得；合成修复不是正常三稿闭环，源码通过也不是冻结通过。


## 冻结复验收口

| 项目 | 源码 | 最终EXE |
|---|---|---|
| 四DPI真实几何 | 96组/2048过 | 每档三路同句Heavy代表组，共12组/256过 |
| HTML scale1.15/字距行高/全屏装饰 | 18过 | 18过 |
| P6.2正常入口 | 22过 | 22过 |
| 正常取消 | 27过，513.3885ms | 27过，398.4746ms |
| 普通导出 | 11.288246s | 11.474272s |
| 静态高级导出 | 29.811348s | 28.194022s |
| HTML导出 | 107.203971s | 107.128808s |
| 全片解码/PTS/音频/三尾帧/20cue保持像素 | 三份通过 | 三份通过，与本轮源码各文件SHA一致 |
| 离线caption自检（零网络） | 12过1败 | 12过1败，旧包也同败 |
| 真实Provider数值patch | 合成真实请求通过 | 未独立外发 |
| 正常AI15帧/选择/应用/保存/新进程重开 | 三轮技术拒绝 | 未执行，未追加第四次生成 |

新EXE普通/静态相对旧9683056同条件实测11.349356/29.392647秒，变化+1.10%/−4.08%，本次≤10%回归门通过；单次串行样本不代表严格连续播放一帧性能通过。最终HTML相对112.386545秒为−4.68%，旧严格像素等价仍不通过。本人直接查看新EXE普通/静态/HTML选框、无选择截图及实际成片解码帧，成片无编辑handles；没有将旧HTML主题的构图质量评成新AI三稿通过。

[包内步骤/命令](evidence/package-steps.json)、[导出](evidence/package-checks.json)、[完整解码](evidence/full-decode-package/result.json)、[取消](evidence/package-cancel/result.json)、[四DPI](evidence/geometry-package-summary.json)、[特殊HTML](evidence/geometry-special-package/result.json)、[离线新包](evidence/package-self-test/result.json)、[离线旧包对照](evidence/old-package-self-test/result.json)。

所有临时调用与失败在 `tmp/motion-selection-20260912` 保留；[脚本快照](evidence/script-snapshots/run_package_checks.py)保留原调用内容，需按记录放回原tmp目录运行，其parents路径约定不适用于直接在归档目录启动。活动计划保持开放，不将未通过项移动到completed。
