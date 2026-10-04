# 2026-10-04 瓦罗兰特31条逐条重核验

## Goal
对保全真实任务全部31条ASR处理记录重新做公开资料/术语与文本校对，用户已确认本段so指S0pp；产出31条对照及32cue工程/合并与四轨SRT副本。

## Non-goals
不把31处理记录变成31最终字幕，不重新ASR或虚构听音；不切换原配置DeepSeek供应商，不修改原工程、词库、配置/缓存。so对应只限定本任务，不做全局普通So别名。不重做UI、Setup或发布。

## Acceptance criteria
- 原31条ID逐一覆盖，公开来源、模型文本校对、用户确认与仍需原音分别记录，不把回退/未处理称核验成功。
- 用户so确认应用到cue8，规范S0pp/0保持，普通文本/时间/说话人边界受保护。
- 现有provider最多2真实校对请求、完整输入/回复/采纳拒绝证据；如来源/能力不可用明确剩余限制，不伪造native web成功。
- 单独工程与全部合并/四轨SRT保存重开、解析逐项一致，原工程/用户库/配置不写。

## Current state
全部验收通过。当前deepseek-v4-pro两次真实HTTP 200/SSE覆盖全部31 ID，零回退，前轮5处BerLIN/S0pp修正重新采纳。公开14网页及本片40秒画面已读；native search仍如实为unsupported_search 31。人工整句8与独立公开专名审阅层已应用到独立32cue工程，实际日常入口32检查/保存重开/五SRT及逐项原结构核验通过。本地交付releases/local-valorant-all31-20261004，原数据与当前日常程序保持。

## Tasks
- [x] 固定31条及准确cue文本lineage，补齐本轮公开资料。
- [x] 限定当前provider逐条文本复核并保全31条结果，加入用户so确认。
- [x] 生成、保存重开及导出任务副本，逐条阶段对照与交付。
- [x] 完成验收，更新PROJECT_STATE与计划。

## Verification strategy
复用真实文件、来源SHA和现有生产数据读写/导出/解析函数。媒体事件/普通措辞无法仅凭公开知识确证的保留待音。31段重新校对与32cue派生输出分别计数，不将已保存原ASR视作新推理。

## Findings
So唯一命中：segment8 → cue8，12417–13817ms，内部S02/导出S01第4条；evidence_refs含segment9邻接不是文本归属，必须按原文确定lineage。新公开核验疑点含万事打卡/万事达卡、高效火力栏目及队伍写法；回合/汇合与劣势/猎手需要区分普通措辞与专名。

## Decisions
人工实际检索的证据作为输入提供当前DeepSeek，外部检索核验与provider原生搜索状态分别保留。用户So确认允许本任务修正，不推广其他工程。无凭据/来源内容输出。

保留模型对segment8删除了、segment20万事达卡的两处安全拒绝原记录。最终副本的segment8用用户整句确认；segment20规范品牌名、segment12 FUT/JDG大小写用独立agent_reviewed_public_proper_name层，依据已读品牌官网/本片标志/FireRed及同场公开赛事，不能记为模型采纳、用户逐句确认或听音。

## Blockers
原配置没有原生搜索，不能简单点旧任务网络重试制造成功；继续通过公开来源读取和当前文本校对完成有据核验。

该能力限制已独立记录，不阻断本轮副本核验交付；普通措辞与发音疑点仍需后续原音确认，不计已核实。

## Progress
用户明确授权重核验全部31条并确认so=S0pp。已并行提取lineage、公开逐条检查和配置能力审计。

用户进一步明确整句为“S0pp还在往里走（去掉多出的了）”，以human USER_EDIT单列，不用模型返回/听音声明替代授权。原请求只复用现有供应商的限制保持；不切Grok/agy。已实际读取Mastercard中文官网标题/正文，确证万事达卡中文名，合作身份另待Riot来源，普通措辞不能由联网存在性替代声学确认。任务only临时公开背景提供load_content_context→call_correction_api，参与新cache依赖；最多2请求，全量记录。

真实运行证据在tmp/valorant-all31-20261004/fresh-real：prepared先核对31-ID/2请求预算且零HTTP，actual保持原deepseek/deepseek-v4-pro/URL，两个HTTP200/SSE保留完整wire及SHA、消息、响应和逐条accepted/rejected。31条结构/时间/说话人保留，source_unchanged=true；未做新ASR/听音。正例5条及两处拒绝均审阅，剩余普通措辞保留原稿待音，不因checked_ids就宣称正确。

里程碑718545b1提交计划与真实复核摘要。独立33项请求审计通过：两份wire都有stop/[DONE]、31checked逐一且只覆盖一次、公开事实/human对象实际传入两批；token19410，费用未提供，鉴权头/凭据扫描无命中。并行采集编号交叉（HTTP001↔answer002、HTTP002↔answer001），仅记录关联盲点，按实际body IDs/wire SHA/message结构产生派生correlation，不改原文件或追加调用。

生产离线准备r3验证人工/agent两宏undo/redo/remap/save/reopen，前两次准备断言失败副本保留，均0网络。实际根日常studio-daily-root-r1通过32原生检查（后台/取消/过期/五AI差异/一次撤销重做/人工保护/保存重开/五SRT），SourceSHA d4e3b6b5…f508、root/gui exit0。最终只读final-artifact-verification-r1核对32cue/31owner拼接与9changed：AI5、human1、agent3cue；所有非文字结构/schema/原ASR保持，4manual保护与9词映射存续，两拒绝原detail保持，分轨32/16/8/4/4精确解析通过。本轮无新ASR、无native search恢复、无声学精度声明。

交付包含原生保存工程与5份原生导出SRT的逐SHA副本、完整31段对照及32cue清单/分层来源/关联完整请求回复/实际帧与原生截图。第一装配因请求证据子目录断言暂停，部分产物移入任务tmp/delivery-incomplete-r1；改为递归白名单复制后53件交付完整，原文件不变。原11用户工程/报告/SRT与日常EXE校验保持，provider调用前后配置/加密凭据/用户词库校验保持。PROJECT_STATE与recognition/studio记录本轮验证，无源码/打包/契约改动或远端操作。
