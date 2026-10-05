# 2026-10-05 完成页次级按钮对称与完整主体垂直平衡

## Goal
仅调整三个次级按钮的等宽等高稳定外框，以及完整摘要/折叠栏/主卡/次操作主体的垂直空间分配；明显减少底部空白。保持业务结构、摘要/折叠/导出/Studio/保存返回逻辑，更新实际日常EXE。

## Non-goals
不改识别、结果状态、缓存、重试、导出/保存/返回行为、用户数据契约、顶部导航、用户报告/工程/配置/词库/密钥/登录；不跑ASR/API/外部图审，不Setup或远端发布。agy审美skill继续保持已移除，不恢复。

## Acceptance criteria
- 默认三按钮共享272×50逻辑px或适配三语最长完整hint的更大统一值，共用8圆角/内边距，横距24；正常/最大化等宽等高三列，三语外框位置/尺寸稳定，更多操作不变窄，按钮组中心与三主卡中心偏差≤2逻辑px。
- 主次间隔至少56、目标64逻辑px；不插入巨大空白控件，只统一group spacing与主体外侧弹性。窄窗使用共同尺寸逐行居中；四可见动作分支保持所有原功能且用对称布局。
- 整体summary到secondary的可见主体center在非滚动常规/最大化视口的46%–50%，左右与内容同心，顶部/底部空白均可测；同尺寸/语言/DPI比较，正常底部空白至少减少30%，最大化至少减少25%，主体完整可见不靠裁切窗口达成。
- 正常、最大化、高DPI、中英日完整native Qt整窗及展开/收起验收；按钮完整文字/icon/menu indicator不截断，原radius/style、键盘、业务/保存/Studio/导出门保持。
- 原先仅主卡45%–58%中心门是上一轮视觉目标，按本轮用户要求替换为完整主体中心与底部空白对比门，不能把旧主卡门说成仍通过。审计等待从步骤动作完成后起算，保证截图不消费后续点击等待；该改动只在验收模块，不改实际UI行为。
- Source→候选→实际root完整整包与BuildTruth身份一致，旧daily完整保全、root与准确GUI自然exit0/provider0，5586本轮新基线原件严格保持/trace append0；dirty工作不全量提交。

## Current state
实现、真实Qt验收及日常整包交付均已完成。Source99cbef662fc3405e80eecef94497006c5070cf8253e8a57646eb7ab218720c34 /1027，EXEf359c940b48cec5c58dea3a44a61e023dd40ad2b85671def4472aee7265e4e73 /14650685B；六组source/候选/实际root均1225门通过、provider0/自然exit0，28项定向回归通过。主流程和原连接保持，原dirty工作继续保全。本plan与交付证据采用精确选择性提交，不全量提交旧dirty正文或产品文件。

### 保留的本轮before
本轮before Source4cb705226ca9d31d3bc303cb753cf331d20fbc45a2bdb08f42d2e5e4cc6e5e48 /1027，daily EXE7247493fcacd4a650a286f3cf3c1baa955197713eaf8424b55a4f3c7e31d397c。旧按钮ZH实际152×50、189×50、109×46；EN205/262/140宽。正常viewport720主体top22、secondary bottom558、底空162；最大化1064为top22、bottom702、底空362。现内部top stretch在fold/card间，不能推动完整主体。

## Tasks
- [x] 新任务保护/dirty与before几何保全，读当前代码/用户图/状态/活计划/相关架构。
- [x] 等尺寸次级组、三语稳定外框、全主体外侧弹性与64间距。
- [x] 定向行为回归和新的等框/主体中心/空白对比真实Qt验证。
- [x] 独立固定source构建，候选/root验收、完整旧包保全与daily提升。
- [x] 更新状态/架构/交付、选择性提交并完成计划。

## Verification strategy
沿用保全真实31处理/32cue/6采纳/0回退终态，只正常入口回放。旧同窗口native PNG和geometry是before；新增实测等框、三语稳定、full-body与blank-ratio门，旧业务门保持。所有trace明确新tmp；offscreen28定向行为测试。所有GUI顺序运行，真实private desktop整窗PrintWindow；封存构建与actual root父PID/image/自然退出核对。四许可产品文件精准before→after保全，正式docs仅新段落选择性提交。

## Findings
原自然sizeHint使三按钮不等宽且QToolButton较矮；旧bottom stretch3造成普通大部分剩余空间聚于底部。最大化内部stretch把fold与卡拆散，与本轮完整主体要求冲突。前轮首轮highDPI收起矩形失败及静态tick起算风险保留，不假称已定位因果。

## Decisions
已采用共同272×50（必要时按所有三语最长完整hint统一调大，不能按当前语动态跳宽），常规3列、四动作2×2、窄窗单列。内部紧凑块距12，主次64；完整主体前后stretch4:5，接近中线而略偏上。复核以实际Qt内容/按钮矩形和真实截图为准。

## Progress
已并行分配独立基线/构建保护与只读布局分析；root负责生产组件/UI/新增视觉门。新before5586路径全部重SHA，startup-trace新基线35e6fe…/2502631B，当前实际GUI进程为空；不以任何上一轮append作本轮例外。

## Blockers
无。全部验收标准已完成，有真实整窗与运行回执。


### 组件里程碑
- 三次级按钮使用共同272×50固定外框、24横向/16垂直间距；通常3列864宽，4可见操作2×2，容不下时同尺寸单列；统一8圆角/10×20内边距。原隐藏retry和功能连接保持。
- 移除fold/card间stretch，主体summary前stretch4、secondary后stretch5，主次64；摘要/卡自身密度规则保持。验收改为full-body46%–50%与同before底部空白减少门，不伪称旧主卡45%–58%目标仍适用。
- 首次定向测试27过/1失败，发现未入layout的无parent按钮被误视为hidden；恢复原先先入layout再按可见性布局的流程，随后28全过（38既有QColor弃用warnings）。只修组件初始parenting，不改业务隐藏条件。窄/宽反复probe每次均同尺寸正确列数，原测试没有放宽。
- 审计post-step时间起算已限定验证模块；新增共同外框/三语稳定/主体中心/底空真实对比门，原业务门保持。source正常headed正在验证；尚未冻结/构建。


### 源码验收与冻结
- source-r1/source-scale150-r1分别DPR1.75/2.625，各1225门全通过、provider0、GUI自然exit0；28定向行为回归保持通过。Source99cbef662fc3405e80eecef94497006c5070cf8253e8a57646eb7ab218720c34 /1027冻结。
- 普通主体y74/h560、center49.1667%，底部162→86减少46.91%；最大化y213/h590、center47.7444%，底362→261减少27.90%。三次按钮全部272×50，常规3列864总宽，同行24间距，三语常规/最大化完整外框逐矩形相等；主次64、fold→card12。两倍率整页与重复折叠、三语、窄窗及4可见动作2×2、Studio/保存/导出门全部通过。
- 本轮新增106门及三项替代视觉要求按新用户目标核验，绝不把1225当独立业务用例或宣称旧主卡中心45–58仍成立。实际audit现在从动作完成后开始yield等待，不以此证明前轮失败因果。
- source四许可文件精确增量、UI AST仅_result_page、10处signal connect AST完整相同。两个原干净文件安全提交818d1ab0；既有dirty UI/audit不全量暂存，准确增量与固定源共同保全。root源码两GUI已结束，无并行GUI；开始独立封存构建及候选验收准备。


### 独立边界复核与封存进度
- 独立只读审查确认UI移除_result_page后整个模块AST相同；10connect及8菜单回调完整一致，业务方法未动。原audit88个check表达式85精确保留，3个替代均为新视觉要求；两source1225/0provider/自然0与精确补丁一致，EN/JA/高DPI/窄窗图文及菜单箭头已直接读图，无裁切或对称偏差。审查回执保存在本轮tmp。
- 源码封存完成，PyInstaller分析开始。产品source覆盖ZIP1027成员/51178702B，SHA6386f2a7e6c6abc4d6297fab86185784613621db1c226c45a81f81c176666b41；CRC/成员逐SHA/源原件保持全通过。14549非产品重建输入与既存完整依赖base全SHA相同；覆盖包不是独立完整依赖分发。
- source两倍率结束后5586新原件全部重核相同/append0；新用户图原件及副本SHA保持。daily仍旧724749…，不在候选验收前替换。


### 候选验收与日常整包提升
- 候选正常/额外150%两倍率各1225门全过，provider0、GUI自然exit0；BuildTruth1010原文件/532编译模块/7构建输入/8资源零差异，Source99cb…0c34 /1027、EXE f359c940…4e73 /14650685B闭合。
- 候选17305文件/1946018858B审计前后全SHA相同，5586保护全相同/append0；源覆盖ZIP与14549依赖输入SHA复核保持通过。
- 提升前旧daily17305全树零差异并已整个移动至releases/local-completion-symmetry-20261005/previous-daily/2ByteASR；复制完整候选到dist后17305文件全树零差异，旧整包保全全树零差异。actual daily BuildTruth亦1010/532/7/8零差异、EXE f359一致；根启动器53772f…0525保持。
- 开始实际根入口正常/额外倍率验收；全部验收门完成后才写正式交付、关闭plan。


### 最终实际根入口与逐条验收闭合
- root-r1与root-scale150-r1分别DPR1.75/2.625，各1225门全过、provider0、GUI自然exit0；root launcher均自然0，父PID及准确daily image证明运行的是本轮实际日常EXE。真实普通/最大化/窄窗、中英日、展开/重复折叠、菜单/保存/Studio/导出完整覆盖。
- 三次级按钮严格272×50、相同8圆角/10×20内边距、横距24、三列总宽864，中心与三主卡中心完全对齐；三语矩形逐项相等。更多操作保留共同尺寸与完整菜单指示，窄窗单列、4可见动作2×2或共同尺寸单列，功能条件不变。
- 主卡到次级组64，内部块距12。整块包含摘要+两折叠+主卡+次级组，外侧弹性4:5；无内部巨大空白控件或裁切。普通body y74/h560/center49.1667%、top74/bottom162→86（46.91%减少）；最大化y213/h590/center47.7444%、top213/bottom362→261（27.90%减少）。高DPI普通center49.6069%/top46/bottom99→51（48.48%），最大化center49.3243%/top59/bottom129→68（47.29%）；全部完整可见。
- 最终daily17305文件全相对路径/bytes/SHA与封存候选完全一致；旧17305整包保全全树零差异。两个BuildTruth1010原文件/532模块/7构建输入/8资源errors0，Source/EXE闭合；Source未在冻结后改动。
- 5586本轮固定保护项：5584原件字节相同、仅daily EXE与metadata两预期更新；diagnostic append0、原图与before副本SHA保持。用户原报告/工程/人工字幕/词库/配置/登录/密钥、既有dirty工作均保持。agy审美skill维持前轮已移除，本轮删除0，无新外部图审/ASR/API。
- PROJECT_STATE与recognition/packaging仅追加本轮事实并保留旧正文；新README及24张实际root原生整窗图、before原图与最小验证摘要已落盘。源码干净组件里程碑818d1ab0；原dirty UI/audit的精确产品增量与1027成员源覆盖ZIP、完整依赖base、sealed source保全，不伪称已全量提交dirty产品。
- 选择性提交清单为51个新交付文件+3篇本轮文档前缀，共54路径；不提交EXE/ZIP/旧整包/tmp/用户原输入。已有dirty文档只提交新段落，工作原字节保持。

证据：[交付/完整截图/身份/回退](../../../releases/local-completion-symmetry-20261005/README.zh-CN.md)，[最终实测](../../../releases/local-completion-symmetry-20261005/evidence/actual-root-layout-summary.json)，[严格保护](../../../releases/local-completion-symmetry-20261005/evidence/protection-after-summary.json)。
