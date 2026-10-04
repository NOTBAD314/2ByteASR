# ADR 0086：识别结果的三层状态与独立可选搜索

状态：Accepted，2026-10-05。

## 背景
真实 DeepSeek 任务文字31记录成功/0回退、最终32cue，unsupported_search 可选事件却被历史页面升级为质量error，缓存也将该子状态当作文字fallback。报告原字节是证据，不应为修展示重写。

## 决策
- recognition_outcome 是完成页、报告摘要、识别记录与详情、通知的共享只读归一化边界。核心交付、内容检查、搜索执行分离；质量问题是项数，处理记录与最终cue分列。
- Runtime/RunOptions 的本次 enable_term_search 独立于本地术语库，默认关闭；不改变持久settings/工程schema。搜索实际执行器能力在请求前检查，不用JSON Mode或HTTP可达性替代检索能力。
- polished缓存只证明成功文字处理，不继承搜索成功。optional搜索单独身份/缓存/范围；有实际检索回执及HTTPS来源才计核验。
- 失败文字/搜索重试使用原processing record ID与原服务快照，直接生成Studio预览，不重跑队列/ASR、不自动应用/保存、人工与模糊投影保护。
- 记录派生缓存按模型版本失效；原报告原诊断保持。原件后来移动/损坏是artifact access问题，不伪造历史保存失败。
- 恢复副本必须真实保存/重载/校验后，由typed RecognitionDeliveryWitness供当前页面证明可用交付。原raw_status与历史诊断分列；无见证的旧历史仍按原证据显示，不以任意payload字典伪造成功。

## 后果
普通字幕不需要联网完成。未配能力只留下一个配置事实和未执行范围，不扩成逐cue错误。必要保存失败仍显式失败；返回主菜单先确认磁盘工程和Studio待保存内容；当前输入与历史状态不能相互覆盖。

证据和验收在活动计划2026-10-04-completion-status-search及其完成版，不把历史报告字符串批量改绿。
