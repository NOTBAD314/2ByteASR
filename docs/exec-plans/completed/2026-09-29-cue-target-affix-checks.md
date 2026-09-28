# 播放头字幕目标、命名历史与检查页移除（2026-09-29）

## Goal
按本轮附件替换旧E手选永久优先规则，恢复真正取消选择和固定编辑会话；升级前后缀可编辑历史下拉；移除整个检查页及专属工作。验证并更新日常根EXE入口。

## Non-goals
不修改正式工程/配置、系统显示/音频设备，不重建原工程，不重构无关模块。保留Q/W字幕边界和视频波纹、通用轨道/音频、分页、识别配置、MP3及数字重复保真。

## Acceptance criteria
- 同一会话A[10,12)、B[15,17)：10.5→12.4→15.1→17.3目标A/A/B/B；手选A不阻止B，follow开关不影响解析。
- seek按目的时间解析当前或前方最近有效cue；首条前为空；多轨优先活动轨及稳定显示层级，隐藏/锁对象不可编辑，使用cue_id并验证删除/撤销/换工程/过滤。
- 空白点击与非输入Esc真正取消；同目标下一帧不反选；下一目标或主动E恢复解析。编辑会话固定ID，跨cue/分页不替换输入/焦点，提交取消撤销仍属于原cue。
- 前后缀可编辑下拉，分别持久化MRU；确认才入历史、去重有界，空值有效、精确保留输入，旧当前值迁移；实时预览不叠加，字幕分轨标识及防覆盖保留。
- 检查整页/入口/专属扫描与回调移除，旧页配置回退；保留列表/文字编辑/共享验证及数据保护，不隐式批量修复。
- 真实键鼠、正常播放/seek及实际EXE/重启/字幕与视频落盘；Build Truth与根启动器身份一致，限制据实列明。

## Current state
完成：源码55/10、候选55、实际日常入口55/10及交叉37/28/29/20门通过，已提交c06aa34并更新日常包。251个既存未提交文件已归档且全部保留，正式20注册表偏好/3配置文件不变；旧包完整保留，Setup未更新。

## Tasks
- [x] M1 E目标/取消/编辑会话与连续回归。
- [x] M2 前后缀历史下拉与持久化/实际导出（重启验收并入M4）。
- [x] M3 检查页与专属依赖移除/旧配置回退。
- [x] M4 交叉回归、源码GUI、构建、日常EXE、文档/分块提交。

## Verification strategy
隔离根tmp/cue-affix-inspector-20260929；逐文件offscreen测试；正常启动入口私有桌面QWindow事件、播放器、原生截图；源码/构建/GUI串行。保留失败证据。仅本轮相关文件/增量提交，既存混合修改保留。

## Findings
- 本轮明确覆盖ADR0077及上一轮计划里的E手选永久优先；Q/W规则继续保留。

## Decisions
尽量复用cue_id、既有编辑锁和选择结构；历史加入既有导出偏好，不改工程契约。

## Blockers
尚无。

## Progress
- 完整附件已读取，完成入口归档和初步调用定位。
- M1 首批26项目标/QW命令测试通过；新增真实Esc、选择域、移除页迁移等11项通过。E只按当前播放头/目的时间解析，session保留target与observed identity用于取消抑制，编辑继续复用review_edit_lock。工程关闭明确取消编辑并停止共享QC旧任务。
- M2 新增3项历史/命名/独立字幕导出测试通过，原export文件8项通过。render/affixes_v1分别保存精确当前值与各20条MRU，缺失才迁移旧值，空字符串不回退。字幕导出共用basename并保留说话人标识消歧和原保护。
- M3 检查页构建、专属计数/字体扫描、安全修复预览/应用/撤销UI及其调用已删除；共享列表审核QC保留，去掉每次QC扫描顺便构建安全修复计划。旧tab 1回退style，旧其它数字保留原身份，新存context_tab_id与兼容旧数字。review7项、结构1项、页布局1项通过。
- 源码GUI r1受限私有桌面在Python前无输出，已只结束该轮自有进程。获准隔离执行的r2已实证连续A/A/B/B、空白点击/Esc清除、跨cue分页固定编辑焦点/文本、过滤/提交/撤销重做；Q/W夹具误用会定位到cue起点的既有列表点击，r3改为时间轴点击，不修改产品单击行为。
- 扩展回归共188 passed/2 failed（另一个不存在的测试文件调用exit4，不计产品失败）；最终受影响回归55 passed/2 failed。重叠用例不累加为独立总数。6个不同失败已在入口旧包源码复现：cue_controller单调用AST、10k选择100ms门、runtime validate次数/旧V1默认锁假设、1024/1280导出预览横滚条。baseline-tests-r2.log与baseline-layout.log保留；不降低断言、不重构旁支，记录KNOWN_ISSUES。
- 源码GUI实测发现独立字幕导出会把用户前缀空格改成下划线，改为共用output_basename；说话人消歧规则保持。r4夹具错误赋只读in_ms/out_ms，改走既有project_range.set_range与范围控件。
- source-gui-final在完整解码的JPEG完成图步骤失败：MJPEG不支持限幅YUV；export_validation只对JPEG指定yuvj420p，新增真实限幅/全幅视频验证2项均通过。source-verified已真实完成2秒成片及预览/落盘同名；最后清空夹具的空IME提交并不删除选中文本，现修为真实Backspace，不改产品以迎合夹具。
- source-pass 55/55与source-restart 10/10通过。两个真实2秒MP4与六个字幕文件均落盘，重启保留空前后缀及各自MRU。上下文tab布局/旧恢复2项、真实60/59.94fps剪切重复源/字幕边界/音画同步2项通过（首次受限命名管道WinError5，隔离提权复跑通过，日志render-sync.log）。
- agy视觉调用明确未登录，未重试；直接查看affix-dropdown、editor-paged-filtered及后续冻结截图，紫色布局、两下拉、五个工具页及保留A的qwe文本均可见；Qt图不代替mpv原生图。
- M4 候选55/55通过后完整保留旧包到dist/previous-cue-affix-checks-20260929/2ByteASR，候选提升dist/2ByteASR。根启动器本身SHA保持E7160C12…9708664；实际子进程PID128084、路径dist/2ByteASR/2ByteASR.exe，日常55/55和新进程重启10/10通过。最终SourceSHA 4410a3909ffbeec705c80294190bd714efa1ec6da588e1d7648199e9ed7629de，EXE SHA 0dc701baf6b2e034f3e1b02305cec1a6cf4c019debe788da7a2d5481934e54f0，910输入/899原文件/476编译模块/7主题资产Build Truth零差异；Setup未重做。
- decoded-outputs.json独立验证源码/源码重启/候选/日常/日常重启共5份MP4（各2秒60帧含AAC）和15份字幕，完整解码成功、预览与落盘同名，合并文件保留原文数字与重复。正式命名记录未预塞测试值。
- 最终交叉回归daily-tracks 37/37、daily-held 28/28、daily-config初次29/29及重启20/20全部通过（daily-cross.json）。旧runner先于子进程读取JSON返回1，原错误保留于*-runner.log，wrapper继续等待实际EXE内部回执；绝不将启动器结束当作验收成功。MP3真实目标音频PID16420回采1x RMS0.000700887、2x RMS0.000300996，双向seek/继续/切工程/重开均有效，无系统设备设置操作。
- automated-latest.json：JUnit按用例身份取本轮最新结果209 passed/6既有失败；早期collection error后续已修且11门通过，历史错误记录保留不算当前错误。另有上下文布局/保存恢复2项与真实剪切音画同步2项通过。20注册表值和3正式配置文件SHA/偏好前后完全一致（preferences-comparison.json），入口251文件无丢失，混合文件仅本轮增量进入提交。

## Acceptance evidence
以下路径均相对tmp/cue-affix-inspector-20260929。

| 要求 | 证据 |
| --- | --- |
| 连续A/A/B/B与旧手选不永久占据E | source-pass、candidate、daily/result.json，QWindow真实E及自然播放 |
| 空白/Esc清有效选择、不反选、下一目标/E恢复 | 同上；tests/test_playhead_edit_target与test_removed_checks_and_clock_ui |
| 暂停seek/反向gap/首条前空、多轨稳定/锁隐藏 | GUI反向seek及首条前；14项目标单测含重排/锁/隐藏/序列投影 |
| A编辑跨B分页、过滤、qwe输入、提交/撤销/重做 | daily/editor-paged-filtered.png与-native.png：输入A，原生播放器B；GUI checks与删除目标禁止错写单测 |
| follow关闭不影响目标/越界分页 | 同一GUI会话follow=false，14秒新页保留编辑焦点 |
| 旧NOTBAD迁移、20条独立MRU、空值不回退 | 3项历史测试、daily 55门、daily-restart 10门 |
| 紫色布局与完整名不叠加、字幕单独导出/同名角色消歧 | 真实下拉选择、重复输入、返回/重启，5份MP4/15份字幕独立回读 |
| 删除整检查页/专属扫描修复、其余五页/旧索引 | 11项UI/迁移/不改数据回归，真实旧tab1打开样式；代码无_checks_panel/_refresh_checks/_apply_safe_fixes调用 |
| 保留底层保存、参数/锁/撤销、发布保护 | review 7、QC16、发布所有权10及字幕/视频导出回读；未将安全修复改为自动执行 |
| 原有Q/W、通用轨道、MP3、任务配置、数字重复 | 定向Q/W12、多素材18、通用预览12、手势11、配置8、MOSS9、保真44；日常额外交叉37/28/29/20，目标EXE MP3进程1x/2x回采有效 |

## Limitations
- 6项旧失败已按入口旧包复现，细目见KNOWN_ISSUES；源码发布卫生原有2项问题仍开放，不称全仓库全绿。
- 本轮没有重新调用MOSS/Nemotron模型或云端。既有MOSS/单轨策略、任务快照及数字保真测试通过，7个相关随包模块与入口旧包字节一致；不外推新的真人身份准确率。
- 合成2秒导出证明命名/发布/媒体有效性，不代表长4K编码性能。独立源/EXE音频回采与人工听感区分；Setup未更新。
