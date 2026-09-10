# 说话人恢复、时间轴交互与临时倍速（限时）

2026-09-10后续用户已明确认定S03为第二位主播，替代下文旧的“身份待确认”结论。S06待确认阻断应用的问题、显示编号/60%跨度/可见吸附/内嵌快捷键已在[后续计划](2026-09-10-confirmed-speakers-shortcuts-static-v3.md)完成阶段A，独立a037af4新包验收通过；本文件保留上一轮历史证据，不代表最新阻塞。

## Goal
接手 a481460，恢复被 Stage 5 筛掉的 MOSS 候选，提供人工确认与无模型缓存重建，再依次修拉伸/吸附、顶部入口、L 临时倍速。

## Non-goals
禁止改 AI 主题、ProviderSnapshot、数字 boundaries、HTTP、字体、缓存身份、ASR 模型、音频引擎和视频性能；不完整 ASR、不长播放、不调用 Grok/Codex。原媒体/工程/缓存/EXE 只读，所有实测写 tmp。

## Acceptance criteria
- [x] AUTO 不隐式单人，持续候选不静默丢失；全部原始标签可持久保存与人工分类。
- [x] 现有说话人管理提供统计、分布、显式 2–4 秒试听、多主讲选择；缓存重建保留已有 S02，不猜第二位身份（采用用户允许的候选交付路径）。
- [x] 声学区间与显示尾巴分离，真实叠说保留；定向时序/两轨/撤销/保存重开测试。指定原10对清单缺失，单列待核实，不冒充已完成逐对认定。
- [x] resize 优先于 move/marquee，全高边缘内外 10 逻辑像素；鼠标/DPI/窄块/锁定/Undo/Redo 验证。
- [x] 吸附目标线、标签、双边高亮、hysteresis 与释放清理；截图。
- [x] 顶部批量替换/快捷键复用已有页面，原功能保留；截图。
- [ ] L 临时速率与持久手动倍率分离、暂停/停止/EOF清除已验证；多次源/冻结矩阵通过，但最后源复验一次V2普通重播在2秒门内仍缓冲，全部场景稳定闭环不宣称通过。
- [ ] Stage 9 定向回归、分块 commit、文档；全通过后至多一次独立 onedir。

## Current state
开始 2026-09-10 16:13 CST（08:13 UTC）；第一项 17:13 前未通过立即停止，其余总截止 17:43。
入口只有既有未跟踪 dist-prev-8f242df-prebuild/，不处理。
最终状态：本轮限时停止，保留active。当前源码90ae0de；唯一包c5f1470不含最终窄工具栏修正。源码入口和包均非“全部人工验收通过”；不得再自动构建或继续主题/音视频性能工作。

## Tasks
1. 只读审计报告、工程、MOSS 缓存；回答五问。
2. 保存候选、确认门与缓存重建服务，接现有管理 UI；验证第一项。
3. 声学/显示区间与定向分类。
4. 拉伸/吸附，顶部入口，L 状态机，按顺序实施。
5. 定向回归与 headed 短测、文档/提交；满足全部门才构建。

## Verification strategy
仅定向 pytest（Qt 分文件），真实 QTest 鼠标/键盘事件及 headed 截图。封禁外部模型请求，测试播放静音且每次不超过 15 秒。用户路径仅读，副本与证据在 tmp/speaker-recovery。

## Decisions
不凭标签时长认领真人；S03/S06 或标签拆分待人工试听。复用 generation_metadata/asr_evidence 可扩展字典，不升级工程 schema。

## Findings
AUTO 配置已有（自动/1…6），代码 requested=0 使用自动持续度门，而非字面 1；80% 全片跨度门可只留下 S02。旧管理仅枚举 project.speakers/cues，不能访问滤除标签。

S03虽然跨205.56秒、4个分钟窗，但17段低于 `ceil(39×0.45)=18`；S06的10段与148.69秒跨度（约67.7%）也不达门。随后host_priority要求非主讲标签有FireRed文字支持，本例无可用支持，因此消失发生在Stage 5，Stage 9只是消费筛后S02。只读MOSS/VAD、空FireRed支持的当前Stage 5纯CPU回放复现仅S02/38段（不等同完整原任务复跑），见regression/real-stage5-read-only.json。

S03的接话式原文可作为试听线索；不能靠文字或时长认领真人。S03、S06以及MOSS拆标签的可能性均保留给用户。尚无用户选择或声纹证据认定第二位真人。

## Progress
- 16:13 开始，Stage 9 交付与 HEAD 已核对。
- 16:29 第一项允许的降级交付门通过：15项 AUTO/恢复定向测试、旧管理1项回归；真实工程副本18项 headed（6标签、S03/S06分别模拟用户选择、S02逐字段复用、Undo/Redo、autosave重开、一次2–4秒静音试听与自动暂停）。`tmp/speaker-recovery/headed-r3`含截图/JSON/候选工程；SIMULATED 文件不是身份认定。原工程及全部缓存 JSON SHA256 不变。
- 原始标签：S01 1段/0.67秒；S02 39/56.12；S03 17/24.08；S04 1/1.03；S05 2/2.57；S06 10/25.74。原工程32cue/1轨；模拟分别恢复为2轨，真人身份仍待试听。
- 初次沙箱Qt/NumPy DLL拒绝加载，已由自动审批允许沙箱外定向运行。首轮新测试autosave参数错误已修。首张截图发现标签页白底浅字，修正后r2主题函数参数错误，r3完整复测通过；不复用失败截图为成功证据。
- 显示时间门：50ms接话不会制造150ms重叠；真实MOSS相交保留；未知/交错证据保留；同人连续句无负时长；FireRed degraded即使残留正置信度也只读MOSS。长段本地显示拆分保留完整原声学区间并标记估算。
- 100/125/150%实际DPR分别75/75通过，225次鼠标矩阵执行；另100% Alt清场/窄块定向2项。首次native测试混用QWidget按下与QWindow移动造成事件未送达，改为统一QWindow并记录实际事件；初始QT_SCALE_FACTOR=1实际DPR1.75，未计作100%通过。截图/实际DPR在resize-100/125/150。
- 真实工程最终20/20：1×试听结束恢复原手动4×，原工程与全部源缓存JSON哈希不变。候选工程保持1轨/32cue、needs_confirmation=true；SIMULATED-S03为2轨/49cue，SIMULATED-S06为2轨/44cue（长MOSS段仅本地显示拆分），两者均非真人认定。
- 归类证据：原任务工程是1轨，跨说话人cue重叠0；原始70段有9对跨标签声学相交。S02+S03模拟恢复：补偿1/声学6/不确定0，只有cue7尾点62933→62830ms；S02+S06模拟：补偿/帧量化1、声学0、不确定0，恢复末段201020→201017ms，文字不变。用户提到的原10对没有配对明细，未能在当前单轨工程对应；这10对均列为未核实，不编造0/10/0等确定分类，也不裁平。
- 真实正常入口最终105/105（workflow-rate-verified）：顶部两入口实际原页面、替换应用/Undo；字体/高度/焦点与邻钮同源，文字宽度128不裁切；V1/V1+V2五种L流程、实际2×/8×进入、暂停/EOF清临时、普通播放1×，手动2×/4×保留。每场约0.6–1秒且静音；控制器同步提交UI/视频Clock/音频请求，独立音频进程确认有异步延迟，前次源结果最高46ms，最终结果单独记录。不是FPS或音频性能验收。
- 相关回归：Stage9/配置89+Profile13=102通过；功能/兼容36项通过；不运行全仓pytest。旧L/K无工程fixture在a481460原始方法下同样因project=None的媒体预缓冲失败，基线日志保留；只隔离fixture的playback_prepare/playback_ready，未改阶梯断言，最终1通过。其他既有accuracy_consensus两项债未在本轮改动。
- 第一里程碑提交589e53b。源码受保护文件ProviderSnapshot、HTTP、grouping/cache、字体、音频引擎、视频canvas/compositor与a481460零差异。全程MOSS/FireRed/Qwen模型执行0、真实Provider请求0；下一步至多一次独立onedir。

## Blockers
真人身份尚未有声纹/人工证据；允许交付候选恢复与试听选择，不自动认领。

## 最终交付与未关闭验收

### 原始标签（来源：原moss.json，不作真人认领）

| 标签 | 段数 | 累计秒数 | 原Stage5状态 | 当前候选交付 |
|---|---:|---:|---|---|
| S01 | 1 | 0.67 | 过滤 | 原文与区间保留，待确认 |
| S02 | 39 | 56.12 | 保留 | 复用现有32cue与样式 |
| S03 | 17 | 24.08 | 过滤 | 待真人试听选择 |
| S04 | 1 | 1.03 | 过滤 | 原文与区间保留，待确认 |
| S05 | 2 | 2.57 | 过滤 | 原文与区间保留，待确认 |
| S06 | 10 | 25.74 | 过滤 | 待真人试听选择 |

没有用户或声纹证据认领第二人；也未断言同一真人是否被拆标签。原“10对”无配对清单，在当前1轨工程找不到对应集合：这10对保持未核实，人工补偿/声学真实数量不能可靠给出。实际可重现的S03模拟为1/6/0，S06模拟为1/0/0（补偿/按MOSS区间相交/不确定），不能把这些不同集合凑成10对。

### 构建与代码

- commits：589e53b候选保留/恢复；9aa0680声学与显示边界；c5f1470拉伸/吸附/顶部/L；90ae0de最终窄工具栏间距修正。
- 唯一构建：200.493秒；`dist/speaker-recovery-20260910/2ByteASR/2ByteASR.exe`，12,148,116字节。
- EXE SHA256：`2ae26d5384d802599a4f809dab8e857ff2d2dcd0335c36a73e95bec416de2191`。
- 包运行源码：c5f1470；SourceSHA256：`b4ffc425f943db7ba5a3433cf1cae73c73cb442cd9f87f95cf070e3fff405ac8`；504输入/492原文件/258编译模块，与c5f1470差异0。不是与最终90ae0de匹配的声明。
- 包内Stage9自检：frozen=true、同HTTP快照、原文守恒、cache_replay_requests=0、真实Provider/CLI=0，exit0。
- 独立候选工程：`tmp/speaker-recovery/delivery/candidate-recovery.2byteproj`，使用独立项目ID，1轨/32cue、70原始段、待确认；不与原工程或模拟工程共用ID。

### 最后实屏发现（覆盖先前乐观结论）

构建后亲看`workflow-frozen/toolbar.png`发现新按钮128px虽容纳文字，却在约1320逻辑宽窗口挤压相邻按钮；原自动门只检查自身尺寸，漏检相邻几何。此项冻结视觉验收失败。90ae0de把两个新按钮恢复为96×38，保留同字号/焦点/图标角色，并增加相邻边界断言；`workflow-spacing-final/toolbar.png`已亲看无重叠、完整文字，相关顶部门通过。**没有第二次构建，唯一包仍有旧顶部问题，不能称最终完整交付包。**

最后只改顶部的源码复验附带走完整流程，83项通过后在V2/repeat_L普通重播2秒门失败。失败快照：paused=true、shuttle=null、effective/UI/video/audio request/audio engine均1.0、READY、buffered=true、buffer_ready=false、source_dead=false。倍率复位已成功，但起播仍在等待；保留`workflow-spacing-final/result.json`，不追视频/音频性能、不靠重复重跑隐藏它。先前源105/105最长0.859秒、音频确认最高62ms；冻结105/105最长0.891秒、音频确认最高47ms，均为静音短场景。这些通过记录不覆盖最后失败。

### 证据与使用

- 源候选窗口20门与哈希：`tmp/speaker-recovery/headed-final/result.json`、`speaker-candidates.png`。
- 吸附：`tmp/speaker-recovery/resize-150/snap-feedback.png`；各DPR目录有矩阵记录，100%另存final-snap与dpi.json。进入阈值沿用原公式，脱离为1.75倍；内外10逻辑像素、全块高、nearest-edge、Alt、锁定及Undo/Redo/保存均有真实QWindow鼠标事件证据。
- 最终顶部源码截图：`tmp/speaker-recovery/workflow-spacing-final/toolbar.png`；旧包缺陷图：`workflow-frozen/toolbar.png`。
- L矩阵：`workflow-rate-verified/result.json`、`workflow-frozen/result.json`；最新失败单列上段。
- 102项Stage9/配置、36项相关功能与兼容、三DPR各75次鼠标门；详细日志`tmp/speaker-recovery/regression/`。没有全仓pytest、没有整段ASR、没有真实模型请求、没有长播放。
- 原工程及全部缓存JSON哈希前后相同；旧Stage9 EXE哈希仍为e7b3e5bf95fb384ce9518a7d720fefc7664f1d100460ba5f57db1b8ac2ca9026。
- 可在最终源码启动Studio后打开独立候选工程，经“…”→“说话人管理”试听和选择。正常源码入口：`.venv-main/Scripts/python.exe quick_start.py`。新包仅供带上述限制的验证；须保留整个onedir目录。

尚未完成：第二真人认定、原10对旧清单逐对对应、最后源码的重新冻结（受一次构建上限限制）、V2重播缓冲偶发等待的进一步定位。用户要求停止并等待验证，本plan不伪造completed状态。
