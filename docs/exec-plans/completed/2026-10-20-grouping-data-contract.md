# 2026-10-20 上游断句数据契约

## Goal
在任务 A/B 整合修复中，拦截不一致 AI 断句候选，验证本地回退与缓存，保护源正文、说话人与可信时间。保留已验证修正，以离线失败样本复现后实施。

## Non-goals
不改 ASR 结果或工程持久格式；不回滚人工编辑；不换用户已选模型，不调用云服务；本子任务不修改 Studio、工程、导出、诊断或公共状态文件。完整应用 EXE 验收由主任务负责。

## Acceptance criteria
- boundaries 和 segmented_text 并存但矛盾时拒绝，不静默覆盖。
- 不完整 JSON、类型/边界错误、正文增删乱序、非法归属与无效时间均被拒绝或安全回退。
- 修复源正文后不沿用失效字级关系；纯断句规则不用于人工编辑。
- AI、拆批、本地回退、后处理和缓存接收都使用同一阶段契约。
- 请求绑定本地输入快照，过期/取消任务不可提交；重试有界共用。
- 模型推荐倾向现有 DeepSeek 入口，用户选择和 Qwen ASR 不变。
- 离线回归通过；真实用户失败工程和特定设备崩溃未取得时明确限制。

## Current state
2026-10-20：源码实现及新契约 56 项定向回归通过；私有 Windows 桌面推荐提示检查和离线回放 11 项通过。完整候选 EXE 与用户原始工程未在本子任务验收。共享工作区包含其他任务修改；本子任务仅触及自己负责文件，原文件改前保存到 tmp/editor-diagnostics-20261020/upstream-baseline，不操作共享索引或 HEAD。

## Tasks
- [x] 读取 grouping、grouping_request、asr_provider_snapshot、缓存与预算代码。
- [x] 保存并回放最小失败样本。
- [x] 接入纯断句阶段契约与快照；核实上游无既有 cue 字级映射，工程字级失效由公共接口任务处理。
- [x] 修正缓存接收和重试预算。
- [x] 调整推荐文字并保留配置。
- [x] 定向回归，向主任务交付精确文件清单和证据。

## Verification strategy
使用 .venv-main Python，测试不调用真实云服务；基于当前源码的离线响应注入。需要 Qt 的检查由主任务做真实窗口/冻结 EXE 验收。与已有基线区别记录，不能由新测试通过推导用户崩溃根因。

## Findings
- 当前协议已是本地数字边界重建，但 segmented_text 逐字匹配时直接覆盖同时返回的 boundaries，因此矛盾表示可绕过边界校验。
- restore_source_text 原本只写 cue.text。当前上游 SubtitleCue 是六字段 dataclass，没有字级索引/word_data；project_from_runtime_cues 之后才建立 StudioCue/evidence_refs。没有发现这里直接沿用 cue 旧字映射的必经路径，不能声称它导致用户编辑阻塞。现在先在私有候选事务性恢复源文字，再检查句级时间与来源。工程人工编辑的旧字级关系由另一子任务处理。
- grouped 批缓存校验以正文为主；grouped_local 分支没有执行传入 validator。
- 截断类别在 classify_request_error 中被合并为 format_mismatch，后面的截断拆批判断可能无法触发。
- 实际生产带 _timeout_policy/request_diagnostics，provider_service 和 asr_http_transport 已关闭内部重试；未把未走到的旧 HTTP 递归当作现有根因。已关闭 grouping 对兼容适配器的隐式结构化重试参数；失败后拆批的每次新提交和可选第二轮复核共用现有 RetryBudget。

## Decisions
沿用已有断句机制，不另建互相矛盾规则；公共工程一致性接口由主任务另行定义。源快照与纯断句验证属于本子任务，向公共接口提供明确语义。

## Blockers
尚无该用户 qwen3.7 原始失败响应或受影响工程；先用可独立回放的最小失败样本，不能将其称为真实用户原始样本。

## Progress
- 2026-10-20：建立子计划，完成代码入口阅读，开始离线复现。


- 2026-10-20 首个里程碑：tests/fixtures/grouping_contract/invalid_responses.json 固定合成失败样本；改前 10 failed（tmp/editor-diagnostics-20261020/upstream-before.log），改后同十项通过。后续扩展覆盖完整响应、重复字段、合法但矛盾双表示、来源/时间、取消/迟到、重叠说话人、旧缓存、Unicode、截断拆批和后处理。
- 2026-10-20 第二个里程碑：grouping_source_contract 在接收/回退/整合/缓存边界验证，不在每个 GUI 按键上执行。source_seconds 有限、起讫有序；只保留已有最短展示时长和 50ms 浮点/边界余量，旧字级时间不能把句级来源范围无限撑大。来源文本、说话人、句级时间与全部词证据指纹绑定；同一个 RuntimeContext 被下一份素材复用也拒绝迟到提交。
- 2026-10-20 第三个里程碑：strict_group cache 的新版本为 snapshot-validated-grouped-v6-source-contract；grouped_local 单独加入 source_contract 版本。旧缓存保留原文件，但不能依赖 producer/validated 标记跳过数据检查。安全本地结果 data_validated=True，origin=local/fallback；validated 仍保留原有 AI/本地 fast-path 缓存资格语义，不用它表示数据损坏。
- 2026-10-20 验证：upstream-final-contract.log 为 56 passed。20 个相关测试文件逐一隔离的首轮结果在 upstream-suite-r1/summary.json；有一项断句错误分类由笼统 format_mismatch 改为 boundary_range，测试已更新。另一项百炼搜索用量 reported_usage=None 在原字节副本加载下同样失败，证据 upstream-baseline-http.log；不在本任务顺手修改。
- 2026-10-20 UI：upstream-recommendation-headed-r1/result.json，Qt windows、私有桌面不切换用户屏幕、exit 0；新增推荐提示完整显示，百炼/qwen3.7 和 settings 不变。recommendation-warm.png 已人工看图。连接测试按钮说明它不证明断句结果合格。未调用用户 API。
- 2026-10-20 整合入口：twobyteasr/acceptance/grouping_contract_audit.py::run_offline() 要求显式 acceptance 环境，返回 11 项 checks、安全 fallback runtime_cues 与 source_segments，供主任务在同一候选 EXE 串联编辑/撤销/保存重开/导出。源码离线 11/11；本子任务不宣称 EXE 通过。

## Interface and compatibility
- subtitle_rules/grouping_contract.py：capture_grouping_source、GroupingSourceSnapshot（frozen rows + fingerprint/identity/require_current）、parse_grouping_response、validate_grouping_result、grouped_result_is_valid、GroupingContractError.category。
- 仅纯断句入库可调用逐原文保真规则；人工修改、术语替换、简繁转写和导出所选范围不能套用它。
- 当前 indexed_content 为既有 content_exact 可计数字符序列（不是 UTF-16 或原字符串长度）。模型只交边界；标点、emoji、组合附标和内部空白从本地原文恢复。仅 cue 边缘排版空白按既有 strip_boundary_space 规则处理。
- 明确保留完整数字数组、完整 fenced JSON、segmented_text-only 旧协议；若同时给两种表示必须一致。任意解释/HTML/尾随第二个 JSON/重复字段不再提取或掩盖。
- 可选第二轮在 subtitle_core.py 中，默认 SECOND_PASS_GROUP_VALIDATION=False；它的弱校验是潜在兼容分支，不能当成当前必经根因。

## Owned files
- subtitle_core.py：仅 validate_grouping_boundaries_with_llm 函数。
- twobyteasr/subtitle_rules/grouping.py、grouping_request.py、新 grouping_contract.py。
- twobyteasr/providers/asr_provider_snapshot.py、endpoint_editor_ui.py。
- twobyteasr/recognition/cache.py。
- twobyteasr/acceptance/grouping_contract_audit.py。
- tests/test_grouping_contract_regressions.py、fixtures/grouping_contract/invalid_responses.json。
- tests/test_stage9_cache_and_budget.py、test_stage9_production_path.py、test_grouped_producers_cache.py、test_endpoint_service_switch_models.py：新契约预期与完整来源 fixture。
- 本 plan。所有已有文件改前原字节在 upstream-baseline 对应路径；未提交共享索引/HEAD。

## Remaining limits
未取得问题用户的原始 qwen3.7 回应或异常工程，样本明确为 synthetic。已证明的漏检能放行错误候选，不能由此推导已复现该用户闪退、输入阻塞或 SRT 表示失败。主任务负责工程公共接口、旧工程恢复与同一最终候选 EXE 的完整验收，再统一更新共享状态/架构文档及提交。

- 2026-10-20 最后边界核对：U+0130（İ）的小写化会从一个码点变成两个，旧 display_length/content_only 与 indexed_content 不一致。未扩大为全局文字规则改写；实际 AI 派发前拒绝该不明确索引并安全保留原语音段，测试确认零请求。普通中日、emoji、组合附标路径通过。极大数值时间也作为 invalid_time 拒绝而不抛 OverflowError。

- 2026-10-20 收尾：最终逐文件回归共 20 文件、245 passed、1 个已在改前副本复现的 HTTP 搜索统计失败；新增最后两个 Unicode/极大数边界后，四个核心文件再次 56 passed。最终文件及 SHA256 见 tmp/editor-diagnostics-20261020/upstream-handoff.json。本子任务源码已可整合，active plan 留给主任务候选 EXE 验收后统一归档。

- 2026-10-20 追加完整流程验收：新 editor_workflow_audit.py 与 verify_editor_workflow_headed.py 共用正常 source/--exe 入口及私有 Windows 桌面。用 run_offline 的真实安全 fallback 接 project_from_runtime_cues，记录中文/日文/多行编辑、确认、撤销重做、手动保存、重载、SRT/JSON 生产导出与回读。全部运行时校验使用 require，不受 PyInstaller optimize=1 移除。
- 首轮 workflow-source-r1 被并行编辑中的 diagnostics 启动语法阻断；主任务已修正。workflow-source-r2 到第 25 项在 synthetic IME 输入时停住；补充卡片 queued focus 稳定等待及精确失败细节，待桌面串行时段继续。此阶段尚未宣称完整流程通过。
- workflow-source-r2 的 IME Enter 失败已定位到真实事件路由：studio_ui.eventFilter 在 _SubtitleEditCardEditor.keyPressEvent 之前消费 Return/Escape，绕过编辑框已有 _preediting 保护。已交主代理负责其 production 修复；本验收保留该门，不跳过失败。截图 failure.png 与 result.json 保留。

- 2026-10-20 完整流程源码验收完成：workflow-source-r3/result.json，exit 0 / passed=true / platform=windows / shutdown=true / gui_shutdown=true，101 checks 全过。中文、日文、多行（含数字行和末尾换行）分别通过真实 edit card preedit/Enter/Shift+Enter、确认、工程 undo/redo、page.save、正常入口重开及生产 SRT/JSON 导出回读，共 6 个导出文件。
- 每轮确认 cue id=1、0–2000ms、speaker_id=S01 不变，原始证据不被人工文字覆盖。初始有效的 synthetic cue-align:1 在人工改文后明确报告 source_word_alignment_stale；JSON word_timing.pieces=[] 并给 unavailable:source_word_alignment_stale，不伪造字级时间。SRT 不自带 speaker ID，通过分轨 artifact scope 核对 S01；显示名 S00 是既有命名策略。
- offline replay 为合成 FakeProvider 安全 fallback，并非真实模型调用。未访问网络、未启动播放器、未读取用户工程。已验证 Qt preedit/commit 事件，不代表安装于用户电脑的原生 IME 候选窗硬件输入；导出走实际 production service 与 parser 回读，不覆盖文件选择器交互。
- 截图已检查：fallback-open.png、saved-reopened.png；multiline-editing.png 因末尾空行导致输入框滚动到底部，不单独以其声称多行像素显示完整。最终保存重开截图能看到全部正文的列表/时间轴概览及“部分字级时间待更新”；换行保真以工程和SRT/JSON逐值回读为证，未声称无播放器画布验证了字幕换行像素。两份新验收文件冻结待主代理候选 EXE 复跑；主代理拥有原生事件过滤器修复与新增回归测试。

## 主任务最终冻结验收（2026-10-20）

A+B候选EXE7d59cf25…、source47b740c0…：完整工作流101项、正常导出9项、数据契约/救援27项通过。源码与冻结截图均已检查；共同接口保持兼容。对应 tmp/editor-diagnostics-20261020/workflow-exe-r2、b-export-exe-r3、consistency-exe-r2。原始用户失败工程/真实模型质量仍未取得，不据合成回归宣称已解释用户所有问题。本子计划范围已完成；播放长尾/真实用户异常仍由主active计划跟进。
