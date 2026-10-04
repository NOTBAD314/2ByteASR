# 2026-10-04 完成页中间操作组与公开资料核验

## Goal
将「按当前词库重新校对」「更多操作」作为紧凑一组，水平居中于「打开字幕工作台」卡片下方；核对本次 BerLIN、S0pp、Zhe 与 JDG/FUT 比赛的公开资料。

## Non-goals
不重核验原任务31条，不改变旧任务未核验状态；用户已明确只先核对选手ID/比赛。外部资料不能证明折/So原音。保留用户规范大小写、全部既存修改和数据；不换配置/调用模型、不发布远端。

## Acceptance criteria
- 正常三列中间两按钮组成的联合边界中心与中卡中心一致，左右操作宽度/显隐不使之偏移。
- 窄窗自然分行，中心组仍居中，返回右对齐；卡片/按钮无横向溢出，回调保留。
- 实际源码、冻结及日常根入口原生截图/几何证据；保留前包回退。
- 公开证据区分姓名/ID、站点大小写、比赛时间/地点及未知；每项有直接来源，不假称31条联网完成或听音确认。

## Current state
已完成并提升日常0.5.0/local-completion-centered-20261004，SourceSHAd4e3b6b5…f508。源码/冻结/放大/根入口真实原生中心偏差0、退出0，公开资料核验完成。上一轮日常local-completion-valorant-20261004完整保留previous-daily；本轮前精确脏基线副本仍在tmp/completion-webcheck-20261004/before。

## Tasks
- [x] 调整生产次级栏和几何验收。
- [x] 公开检索选手/比赛，结构化保存来源和核验限制。
- [x] 源码/冻结/日常原生验收，更新本地包及文档。

## Findings
两个不等宽嵌套HBox共享伸缩导致中心组位置随左右按钮宽度偏移。公开资料检索的Exa未配置、内置web入口返回404，保留错误并使用现有官方网页读取/浏览器备用，不安装或改网络配置。

## Decisions
UI与公开资料核验并行；左右等权区域配合紧凑中心组，窄窗分行。仅使用公开选手/赛事检索词，源字幕不外发。

## Blockers
暂无；来源无法取得时保留未知，不编造核验结果。

## Progress
2026-10-04：用户确认只先核对选手ID和比赛资料。已启动布局改动与公开检索，未作验证通过声明。

源码里程碑：CompletionSecondaryBar 独立左/中/右区域，左右等权、中心紧凑，窄窗分三行。11项Qt测试及正常quick_start保全真实终态回放51项通过，进程exit0、DPR1.75、供应商调用0。宽窗逻辑中心660/660，窄窗366/366，差0；原生01/02b截图已查看。证据tmp/completion-webcheck-20261004/ui-center-source-r1/result.json；准确before→current四文件增量manifest及patch保留increment-ui，patch SHA66ae2a586974cd5323b9c6647858226237d6b878f90f6054fc56ef5239b6ee0a。build-r1开始不可变冻结，尚未提升日常。

公开赛事里程碑：实际浏览官方B站无畏契约赛事回放BV1vcaY6YEQQ，标题9月27日JDG vs FUT，发布时间2026-09-27 19:38:46；分集图一亚海悬城42:36、图二天枢云阙57:55。Riot官方ChampionsShanghai overview及小组页可读JDG/FUT参赛与0–2。VLR已读s0pp个人页，数字0、真实姓名Efe Tur、代表FUT；网站小写s0pp不覆盖用户规范S0pp。其余身份交叉核对进行中。

公开核验完成：VLR玩家/队伍/准确比赛页确认BerLIN=張柏霖/JDG/7857、s0pp=Efe Tur/FUT/39357、zhe=牛哲/JDG/49476；另一个Zhe/50008不混用。人工规范S0pp/Zhe与资料站小写分开。赛事2026-09-27 A组首轮JDG0–2FUT，Ascent1–13/Summit10–13，与官方分集/日期一致。10直接来源、读取得到的正文/SHA/限制、未入库候选在tmp/completion-webcheck-20261004/web；官方原始俱乐部公告未独立读取，选手事实标为可信赛事记录，不假称官方mandatory typography。无新增别名、用户库写入/AI/ASR/31条状态变更。布局组件里程碑本地提交0bde6081。

冻结里程碑：build-r1成功，SourceSHAd4e3b6b5fd9946b4c20497a1843be4b3b2362823cf5f1104f879583a1fd8f508、EXE337030dc50158ccba91d4df8433b16c4f5146d103e46913b33d5df4c2581ad83。BuildTruth1002输入/985原文件/518编译模块零差异，源码与冻结身份一致；冻结正常/放大各51项原生检查通过、正常关闭exit0、中心delta0，原生截图已看。UI增量独立只读审阅无阻断。旧日常进程未运行，正在全包复制与保留前版提升，根入口仍待最终验收。

日常/完成里程碑：原日常完整移存releases/local-completion-centered-20261004/previous-daily/2ByteASR，前轮交付不覆盖；新pkg替换dist后根启动器实起准确daily GUI，各exit0，51项检查/宽窄中心delta0通过，原生01最终图已读。交付evidence/final-verification.json通过，源码/冻结/放大/日常回执、截图、准确增量/BuildTruth与公开10sources另存，root launcher SHA保持。验收4条均通过；PROJECT_STATE及recognition/packaging更新；plan移completed。零配置/用户库/工程改写、零新ASR/AI/31条重核验、零Setup/远端发布。
