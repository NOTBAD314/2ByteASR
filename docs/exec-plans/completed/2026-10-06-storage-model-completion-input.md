# 2026-10-06 存储生命周期、模型永久删除与完成页／词库输入

## Goal
在当前实际源码实现本轮四项需求，并交付一个包含全部修改的明确入口及真实验证证据。

## Non-goals
不调用云端模型、不重跑完整ASR、不下载大模型、不改真实用户词库／工程／配置、不按目录名称批量删除用户文件、不覆盖当前日常包。

## Acceptance criteria
1. 真实存储只读盘点：路径、数量、逻辑占用、归属、用途、使用／引用状态、重建与处理策略；未知内容列待确认。
2. 设置提供异步可取消的存储扫描、预计可清理／受保护／模型分类、选项确认及真实逐文件结果；自动维护限已登记归属、空闲执行、默认10GiB／7天／日志14天200MiB／续传期限。
3. 下载缓存、FLV中间媒体和mpv覆盖层修正生成／回收生命周期，工程证据和唯一媒体副本保护；不破坏音视频时间映射。
4. 模型删除明确永久删除、外部默认解除关联、共享／占用保护及失败重试；旧回收对象单独可见。
5. 开发维护默认只读计划，保护运行完整目录、用户资产、交付与当前证据；提供可见稳定位置迁移方案与待确认清单。
6. 完成页两个连贯面板包含正文，主卡图标／标题／说明增大并居中；三列、摘要、滚动、键盘、三语保持。
7. 原词库保存流程支持双字段正常添加与快捷／批量映射；箭头／Tab／空格／有空格短横线解析，合法名称不误拆；逐行预览冲突、大小写、草稿、重启／启用／替换验证。
8. 隔离真实文件的清理与模型测试、相关回归、headed整窗前后图及预览／媒体验证；一个完整新候选或明确可运行源码入口，身份与验证范围如实记录。

## Current state
现有工作区有大量此前改动，不回滚、不整体暂存。上轮最终r4与daily不同身份均保持。已阅读用户完整请求、AGENTS、项目状态、当前交付README及项目管理skill。真实目录先只读。

## Tasks
- [x] T1 存储清单／路径归属与统一安全清理器
- [x] T2 设置存储页／空闲自动维护／开发维护工具
- [x] T3 模型永久删除／历史残留／下载事务
- [x] T4 FLV与覆盖层生命周期
- [x] T5 完成页面板／大主卡／词库输入
- [x] T6 定向测试、headed视觉、完整入口与证据
- [x] T7 验收逐条签收、架构／状态更新及分块提交

## Verification strategy
复用现有.venv-main，Qt逐文件offscreen；GUI私有desktop和隔离用户root，trace写tmp。真实用户数据只读统计／指纹。清理与永久删除仅隔离受控文件。先源码测试，最多一个必要完整候选，避免重复大视频／模型。provider计数必须0。

## Findings
- 上轮README仍引用tmp工程和诊断证据，维护不能把tmp整体当可删。
- 现有源码出现FLV全量优化副本与每canvas独立mpv-overlays目录，需追踪实际消费者。

## Decisions
- 自动策略采用显式归属登记与删除前重校验；扫描不刷新last_used。
- 用户真实高占用目录本轮只读；开发清理计划需逐对象解释。

## Blockers
本轮授权实现及交付无阻塞。历史归属未知的80个对象保持人工待核；不是本轮必须自动删除的任务。

## Progress
- 2026-10-06：完整需求恢复，建立计划并划分并行任务。
- 首次真实只读盘点完成：uv下载缓存4.806GiB/35316文件，mpv-overlays1.406GiB/497，media7.534GiB/5，源码tmp108.516GiB/995284（含链接跳过，为部分统计），releases131.097GiB/337730。嵌套根不相加，逻辑大小不当物理释放。证据tmp/storage-round-20261006/inventory-before.json。
- 存储service与设置页已接入，9项隔离实际文件测试通过（占用租约、源丢失、身份变化、权限失败重试、链接、预算、取消、>4GiB稀疏统计）。Windows DirEntry inode=0与lstat差异已统一；不以首轮失败宣称成功。
- 模型／下载与媒体／overlay并行实施中，原r4同尺寸before整窗正在正常入口验收。
- 设置正常入口9项通过：异步扫描／真实22528逻辑B删除、原ASR28B保持、保存策略并重开；实际dialog整窗已复核。存储service新增AccessDenied租约保守存活、state junction防护、bounded真实counts、registry失效索引回收、DB不可写消费者保护；14项通过，维护工具16项通过。
- 模型／下载／UI维护9套91项通过；正常模型工坊63项通过，Win32占用910KiB删除+14KiB重试、旧残留60B、下载27B、unused env18文件、external默认detach0B与双确认66文件1056B；实际卷free变化另记，可能为负。
- 正常Studio6秒FLV直接原素材播放、seek、样式与关闭173项通过；关闭后所有RGBA=0且会话目录不存在，未生成完整MP4。媒体定向56项通过；multisource3既有失败精确HEAD隔离复现，Qt preview2个既有object fixture错误分列。
- 词库正常两进程保存／启用／替换通过；NoX7、SkY9等非提示词名字大小写保持，七分隔+冲突逐行编辑、Qt preedit/commit、关闭取消草稿均验证；非物理人手IME认证。完成页自然DPR1.75／受控1.5各9整窗通过，旧r4同尺寸before已留。
- 开发维护新增明确scope下钻与derived逐文件声明，执行前及归档后重查运行完整包／当前引用，流式ZIP校验与链接保护；旧155对象只读清单80review/75protected需新算法按scope再计划，不直接执行旧指纹。
- 正在补原素材失联缓存显式保存为工程资产入口及日志／音频／持久preview的实际producer生命周期；这些验收后冻结一次完整候选。
- 上述producer与显式另存补齐：preview/log/audio25项、存储媒体资产10项；普通日志持会话租约、PCM及memmap视图持双租约。正常设置含实际save chooser的12项通过，53484B中间媒体另存SHA一致、原cache保持。源码service出口释放log lease，service/waveform/filmstrip隔离33项通过。
- 原工程身份／堆叠／码率／当前词库budget及live recheck隔离73项通过。首轮未提前隔离的identity tests被sandbox阻止写真实settings，保留失败、不提权；正确早期isolation重跑通过。旧reproofread三个fixture缺timeout_policy在精确r4快照复现，3pass/3fail、provider/network0分列。
- 两安全组件里程碑提交b2d4b743/ad2420eb，仅27个新增自有文件，既有dirty修改未整包暂存。唯一完整build-r1成功，Source6fb7acaa…455f7/1080、EXE87ba5389…a4e6d；BuildTruth1063raw/570compiled/7inputs/8assets errors0。冻结存储正常入口12项通过，其他冻结GUI验证进行中。

## Final acceptance — 2026-10-06

状态：Completed，仅对本轮授权本地四项及下列证据范围签收。新独立入口为 `releases/local-storage-model-completion-input-20261006/2ByteASR/2ByteASR.exe`，根日常与旧r4保持。

| AC | 签收证据与边界 |
|---|---|
| 1 | 真实只读inventory-before＋A–G策略说明；未知引用、last_used及部分统计明确标记，未删真实用户数据。 |
| 2 | 源码／冻结正常设置各12项；异步扫描／取消与策略定向107组合通过，22528逻辑B实际删除、28B原ASR保持，10GiB/7d/14d/200MiB默认及idle计划明确。 |
| 3 | preview/log/audio25、service/waveform/filmstrip33；source/frozen FLV各173项，最终RGBA0/session不存在；失联53484B另存实际chooser及SHA通过，原副本保持。现有relink可见流程保留，未迁移真实用户工程。 |
| 4 | 正常source模型63项、真实Win32占用后永久删除／重试、外部unlink0B及另确认66文件／1056B、旧残留和unused小环境；官方UV本地wheel460B实际清理且离线import成功。模型冻结模块与已验源码BuildTruth一致，未冒称再做冻结模型GUI。 |
| 5 | 维护16项、历史155对象75protected/80review/approved0；明确scope计划，稳定新完整包／配对源码／证据与任务只读副本已迁到release，最终目录正常启动73项。仅回收自有新work与重复短片，旧数据未删除。 |
| 6 | 旧r4同尺寸before自然／1.5各9张、新EXE相应各9张／73检查；实际默认、详情、收起、窄窗及动作下滚、最大化、中英日图复核。正文同框、主卡居中放大；旧局部中文和极窄顶栏截字仍属既有范围。 |
| 7 | frozen新进程32＋恢复11项，非提示词NoX7/SkY9大小写、七分隔／冲突表编辑、Qt preedit/commit、草稿关闭取消、启用／快照／可见试验替换通过。普通多词／连字符不拆，未写真实个人库，未物理IME认证。 |
| 8 | 工程身份／堆叠／码率／当前词库73、源码／编译／构建输入／资源BuildTruth零差；稳定EXE正常已有工程65及三个13秒导出243项，原样设计／60fps／实际目标／全解码保持。17360分发文件逐SHA新增/删改0，10原件SHA保持，provider0。 |

导出首轮3秒5000→4344.448kbps，差13.1%未过10%容差；原passed=false保留。改用既有代表范围15–28秒，5000/10000/20000→4753.178/9478.986/19046.510，243门通过；没有改容差或改产品。只保留一个代表成片，其他短片和自有原视频副本已精确删除，日志／probe／全解码证据保留。

完整包Source `6fb7acaa494bbaa22e38ad78451d51d315ba7af2e3b302170224ed1cc86455f7` /1080，EXE `87ba53890e240fa9a8b886d17fbcef259039870366595e2b31a289ccce0a4e6d`；0.5.0/channel local-storage-model-completion-input-20261006、git b2d4b743/dirty=true/build_time2026-10-06T08:24:54Z。1063raw/570compiled/7inputs/8assets。既有dirty源保全在配对source，不整体暂存旧变更。

空间：收尾实际20文件138408394逻辑B删除、整卷free观察+66105344/+72347648B；此前自有媒体fixture43375930B已删，常规总181784324B。常规保留约3.87GiB，新一套完整包＋固定源码／工具依赖＋约46MiB证据和约392MiB测试；同盘移动0释放。两个错误稀疏初轮明确单列、不计物理回收，36个此前拒删除字体16053168B仍保留。台账为明确自有根的时间快照，不扫描或删除历史未知对象。

旧断言与fixture失败已精确r4／HEAD／修改前源码复现并分列，不称全仓库green；设置滚动PrintWindow叠绘、物理系统DPI/IME、真人声学准确率及全编码兼容性未认证。初轮未早期隔离的测试写真实settings被sandbox阻止，未提权；正确隔离重跑73通过。此前source设置另存chooser文件名与media初始播放态审计失败保留，修订审计后真实normal入口通过。

归档索引：[正式README](../../../releases/local-storage-model-completion-input-20261006/README.zh-CN.md)含完整前后图、策略、基线、文件保护与空间台账；PROJECT_STATE、studio/packaging架构及ADR0091已更新。
