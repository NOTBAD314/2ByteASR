# 2026-10-05 完成页组件统一与视觉平衡

## Goal
仅修正现有完成页的圆角、折叠栏宽度与主次操作间距；保持结果/状态和按钮逻辑。更新实际日常EXE，彻底移除agy审美skill及当前流程依赖。

## Non-goals
不重做状态/识别/缓存/重试/保存/导出逻辑；不跑ASR/API/外部图审，不移除agy普通Provider或CLI，不改用户工程/配置/密钥/词库/数据契约，不远端发布。

## Acceptance criteria
- 摘要、两accordion及三主卡共享唯一主圆角；次级按钮/状态标签等共享另一较小圆角，全部以同源token渲染。
- 两折叠入口各独占内容区整行，标题在左/箭头在右，默认收起；展开内容同体系，收起释放空间。
- 主卡到次级区有明显垂直留白（约32–40逻辑px），次按钮间距约20–24，整体居中；窄窗自然换行且可滚动，按钮可读。
- 三主卡仍为视觉重心，正常/最大化/窄窗、高DPI、中英日和重复展开不截断/漂移；保留真实业务检查。
- 实际source/candidate/root GUI整窗截图与BuildTruth/整包身份成立，根与准确GUI正常退出；原用户数据和之前dirty保持。
- agy审美skill的所有已发现安装副本移除，当前有效skill/active计划/架构规则不再指向agy图审；历史事实保留。

## Current state
终版已交付实际根入口与完整daily：Source4cb705226ca9d31d3bc303cb753cf331d20fbc45a2bdb08f42d2e5e4cc6e5e48 /1027，EXE7247493fcacd4a650a286f3cf3c1baa955197713eaf8424b55a4f3c7e31d397c /14648559 bytes。最终source/candidate/root各普通和额外倍率共六组1119原门通过、provider0/自然exit0，28行为回归通过；技能删除、原件保护和整页截图交付成立。首轮高DPI异常与审计时序风险保留为额外发现，未宣称因果修复。

### Before baseline
基线为上一轮已交付r2：Source6db8c2bb…/1027，EXE4d762ec1…，完成页31records/32cue/6edits/0fallback，所有业务逻辑保持。页面现有两短fold、主卡12圆角与原生近方toolbutton混用，主次仅12 gap。新tmp/baseline与当前日常/user SHA基线开始保全。

## Tasks
- [x] 统一Completion组件tokens和页面样式，通栏accordion、次级间距/换行。
- [x] 移除agy审美skill，精确修当前有效流程引用。
- [x] 定向行为回归与真实Qt整页/矩形/三语/DPI验证。
- [x] 独立封存构建、候选/根入口复验、旧整包和用户数据保全。
- [x] 更新状态/架构/交付、分块提交，完成计划。

## Verification strategy
复用已保全23:33:59真实终态/工程副本，通过正常入口回放，不重跑模型。真实private desktop全窗PrintWindow及实际矩形；新的style/radius/spacing检查加入既有audit，不放宽业务门。所有startup trace显式tmp，当前startup-trace完整字节/SHA作为本轮新baseline；前轮已有追加不充当本轮例外。独立build→candidate GUI→truth/tree→old whole preservation→daily→实际root接力/自然exit。原有dirty文档仅新增task段落分离提交。

## Findings
- 原生QToolButton视觉近方而主卡自绘12圆角，必须统一局部组件渲染token而非全局改肤。
- agy审美skill仅repo一份（global扫描无副本），若活动文档仍有未来agy要求需同期取消，CLI/provider保持。

## Decisions
采用主圆角12与小圆角8两层；完成页专用样式作用域，保留当前深葡萄紫/其它主题语义色。accordion仍是原按钮checkable/toggled驱动同一详情控件，只换外观与布局。

## Blockers
暂无；未验证内容不宣称完成。

## Progress
- 已读用户截图/明确四项版式及删除要求、当前状态、相关架构/验证；并行分配skill删除、验收及构建保护，生产UI由root修改。

### 组件与移除里程碑
- 主12/小8同源surface tokens、全宽46高accordion、40主次gap与24/16按钮spacing已落地；布局只改MainWindow._result_page，结果/操作方法AST未变，28行为回归全通过。
- agy唯一安装skill已删除，全球复扫62剩余skills无候选；当前未来要求/ADR及架构增量完成，历史记录保留，CLI/provider/user配置不动；clean10文档提交11173bff。
- source-r1实际常规center58.19%微超原参考，保留失败整窗；调整摘要vertical margin16→14，viewport实际高度导向compact，继续实景验证不放宽门。

- source-r2 1119门全通过；高DPI scale150-r1在636高viewport center58.33%微超，保留真实失败图/详细矩形。摘要待检chip与简短联网说明并排，所有文字与行为保持；极低高宽窗摘要vertical margin10→8，继续原门复验。

### 最终源码验证与冻结
- source-r3（DPR1.75）与 source-scale150-r2（DPR2.625）各1119/1119通过、provider0/自然退出0；正常/最大化/窄窗、中英日、三轮折叠与真实导出/Studio/保存返回保持。28定向回归最终重跑通过。
- Source SHA 4cb705226ca9d31d3bc303cb753cf331d20fbc45a2bdb08f42d2e5e4cc6e5e48 /1027，仅四许可产品文件变更；ui AST仅_result_page变化。两原干净文件安全提交9df3ca0b，既有dirty ui/audit精确增量另存。
- 已开始独立build-r1，产品源码冻结；候选与实际根EXE验证、用户保护和文档交付尚待完成。

### 候选与日常整包里程碑
- build-r1独立封存Source4cb705226…/1027，git9df3ca0b/dirty=true；EXE7247493f…/14648559B。候选普通/放大各1119通过，provider0/自然exit0；GUI后17305文件/1946010751B全树无变化。
- 两Build Truth1010 raw/532 compiled/7 build inputs/8 assets errors0；产品source overlay ZIP1027成员/51176979B逐SHA/CRC正确，14549非产品构建输入与前轮完整依赖source ZIP保持。
- 上轮日常17305文件完整保全至本轮release/previous-daily，逐SHA与新任务before一致；新版整个onedir已提升dist/2ByteASR，候选→daily全树相同，根launcher保持。
- 实际根普通Qt1119通过、launcher/准确自有GUI双自然exit0。最终根高DPI、最终全树保护与正式文档尚待收尾。

### 高DPI最终复验与审计时序发现
- root-scale150-r1在英文详情收起后旧viewport相对矩形门失败：竖scrollbar仍占宽而内容整体左移，保留失败result/整窗PNG；不忽略或改宽任何门。
- 同一未改EXE/Source的fresh root-scale150-r2完整1119全通过、provider0、root+GUI自然exit0。发现audit.tick使用next(generator)前now计算yield等待；当步骤先有较慢全窗PNG再点击收起，0.2秒可能在点击前耗尽。此为额外验收时序缺陷，暂记本plan；只用tmp source observer测量，不顺手改产品/业务或rebuild。
- 最终日常17305文件再compare全SHA相同，scope仍4许可产品文件/UI AST仅_result_page。source observer诊断与最终5586保护、文档提交待收尾。


### 完成与逐条验收
- 统一圆角：主12/小8来自唯一tokens；实际native Qt surface/文字矩形门通过，常规整窗图显示摘要、两折叠栏和三主卡同体系。圆角和间距均为逻辑像素，DPI实际核对1.75/2.625。
- 折叠栏：两独立通栏入口紧随摘要，标题左/箭头右，默认关闭；重复三个展开/关闭周期与三语展开门通过；正文同主圆角，关闭释放区域。
- 主次分组：主卡保持视觉重心，主次40留白、次级24横距/16换行距、逐行居中；窄窗原生滚动上下整窗均交付，允许更窄自然换行。
- 文字与几何：常规、最大化、窄窗，中英日正文/主次按钮/折叠标题实际字体度量与native整窗通过；文件名保留既有省略与完整tooltip，全文日志保留其内部滚动行为，全局顶栏不属于本轮改动。
- 行为边界：ui AST只_result_page变化，其余业务方法保持；28定向行为回归与1119门包含真实Studio、导出、失败保存不能返回及正常保存返回；31records/32cue/6accepted/0fallback和error0 warning1 review10保持。未新增ASR/API/外部图审请求。
- 每一源码/候选/实际root普通和额外倍率最终1119均通过；准确root→GUI父PID/image及双自然exit0核对，根launcher字节保持。BuildTruth1010原文件/532模块/7构建输入/8资源，两errors0。整包17305文件候选到daily全SHA相同，旧17305完整保全；1027成员产品覆盖source ZIP完整逐SHA/CRC，完整重建依赖上轮完整source ZIP，不能称独立完整依赖分发。
- 新任务5586固定保护终核5584相同/2预期产品更新，用户报告/工程/人工字幕/词库/设置/密钥/登录保持，startup-trace append0；保留原有dirty，不全量暂存既有UI/audit或文档。
- agy审美skill唯一repo安装已移除，两个全局目录无副本，62剩余skills扫描无候选；取消当前流程要求，保留历史与普通CLI/provider。流程文档11173bff与组件9df3ca0b已分块提交；本轮状态/架构只新增段落，原dirty正文保持，最后交付段落与本计划单独提交。
- 项目状态、recognition/packaging已新增终版说明；交付README、六组摘要、正常/最大化/窄窗顶部底部/三语/展开整页PNG及严格保护证据在`releases/local-completion-layout-20261005/`。本计划移至completed，无本轮验收阻塞。

### 额外发现的边界
首轮root-scale150-r1 288门后的英文详情收起坐标门失败及整窗图保留。同一未改daily EXE的r2完整1119原门通过；没有放宽门，没有用复验当作因果修复。audit.tick在next(generator)前抓now，较慢截图会消耗yield等待，静态时序风险成立，因果和持续布局缺陷未证明。临时observer r1参数解析退出2，r2早期单实例阶段超时，均未进入完成页或取得额外折叠证据；精确自有PID核对并清理完毕，四冻结产品文件SHA保持。本轮不改审计时序/单实例业务，未来需要另行运行时复核。
