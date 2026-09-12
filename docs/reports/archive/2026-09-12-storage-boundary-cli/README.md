# 临时空间与字幕边界/CLI取证

本目录保存续接任务的不可替代取证；当前实施状态见PROJECT_STATE及活动计划。清理完成不代表字幕、AI或冻结验收完成。

CLI与聚合修复证据：[df50之前](evidence/budget/df50-budget-before.json) / [生产路径离线重放之后](evidence/budget/df50-budget-after.json) / [本机官方文件协议验证](evidence/budget/protocol.json) / [60项JUnit](evidence/budget/repair-unit-r6.xml)。原图1920×1080/311,221B变960×540/68,982B；输入文件110,648B，argv44,358→10,671 UTF16单位。输出预留14,000，实际发送文本/图片的保守输入估计11,242；这不是远端计费tokens。完整schema及禁止工具约束保留，临时payload已删除。

用户直接授权目标DeepSeek域名后，历史安全派生完整技术契约通过，原件与配置未改：

| 父请求 | 实际子请求 / HTTP ID | 秒 | 服务tokens | 结果 |
|---|---|---:|---:|---|
| cfd03cec… | 2723c074… / f80848f3-e741-4206-bc58-11f16e3a26c8 | 3.375 | 1707 | 一次7字段通过 |
| fbbc674b…首次 | e4c8709d… / 6bac5952-e44b-4caa-915f-16aaa1bce210 | 5.187 | 2589 | schema对象冒充值，严格拒收 |
| fbbc674b…第二次 | 394595ee… / cf832857-4ac4-4963-b6ec-eaebe14f8fa8 | 1.656 | 625 | 精确本地元数据转换后，仅2数字通过 |

三次总4,921tokens；服务未返回美元费用。无历史图片外发、未应用工程、不声称视觉或用户验收。[cfd完整记录](evidence/budget/history-cfd-real-r2/ledger.json)、[fbbc拒收记录](evidence/budget/history-fbbc-real-r1/ledger.json)、[fbbc完成记录](evidence/budget/history-fbbc-real-r2/ledger.json)含路径、前后hash、原始子返回和完整重验。

字幕边界首个里程碑：真实WGC录制合成视频，解码画面内嵌帧号，按60fps有理时间得到实际媒体PTS；字幕正文像素和稳定暂停A/B参考作身份匹配。修前HTML第60/61帧旧A，第62/63帧正文像素为0，第64帧B；事件同时证明A画布REMOVE和前景NONE。修后三路native/static/HTML各第54–59帧A、第60–66帧B，39帧正确、帧号解码100%；已直接读图确认。42局部回归通过，其他矩阵/导出/性能/冻结仍未完成。

- [修前HTML逐帧与计数](evidence/boundary/boundary-html-before-r2/boundary-pixels.json) / [修前contact sheet](evidence/boundary/boundary-html-before-r2/html-boundary-contact.jpg)
- [修后三路逐帧](evidence/boundary/boundary-three-r1/boundary-pixels.json) / [HTML首个媒体帧B](evidence/boundary/boundary-three-r1/html-boundary-contact.jpg) / [静态](evidence/boundary/boundary-three-r1/static-boundary-contact.jpg) / [普通](evidence/boundary/boundary-three-r1/native-boundary-contact.jpg)
- 以上子目录含压缩事件、Clock/controller/published身份采样、worker开始/结束数据和原始录屏SHA；[42项JUnit](evidence/boundary/unit-r4.xml)。WGC捕获时钟与perf起点未精密同步，媒体PTS仅来自画面帧号，不拿Clock值代替。

清理前根tmp：238,468文件，逻辑103,240,340,943bytes，实际103,551,725,944bytes。只删除审核集合中的普通文件，逐批检查路径与进程，独占同一文件句柄完成SHA和删除，拒绝reparse。共删除131,226文件、逻辑77,840,252,495bytes、实际77,967,066,552bytes；卷可用空间净增77,869,457,408bytes（还受用户其他工作影响）。

复查107,438文件、逻辑25,584,574,803bytes、实际25,774,365,632bytes；after包含本轮新增压缩证据和日志，仅排除正在写入的inventory输出。1,464个字体文件因Windows占用跳过，未强删或终止用户进程；507个reparse保留。保留模型权重8.886GB、旧包备份/来源未证实媒体5.707GB、小型日志/JSON3.433GB、审计/作者源码3.152GB、代表/失败图2.758GB，以及Git/虚拟环境等。大型日志175份先无损压缩并验证SHA后清理原件，压缩副本留在tmp/storage-boundary-cli-20260912/preserved-large-evidence，映射见清单。

- [总量、分类、各目录、保留原因](evidence/cleanup/summary.json)
- [逐文件删除SHA压缩manifest](evidence/cleanup/deleted-files.jsonl.gz)
- [一二级目录、实际空间、mtime、类型、文档引用的清理前清单](evidence/cleanup/inventory.json) / [清理后清单](evidence/cleanup/inventory-after.json)
- [占用跳过及各批结果](evidence/cleanup/cleanup-result.json) / [保留文件](evidence/cleanup/keep-files.jsonl.gz)
- [大型证据压缩映射](evidence/cleanup/preserved-large-evidence.json) / [归档文件SHA](evidence/cleanup/files.json)
- [df50原始payload预算](evidence/cleanup/df50-budget-before.json) / [cfd与fbbc安全摘要来源](evidence/cleanup/history-preservation.json)

df50使用GrokCLIProvider / grok_oauth / grok-4.6，首次完整三稿在PROVIDER阶段0.113394秒失败，没有启动模型。prompt26,750UTF8bytes，适配后26,757bytes；schema8,793bytes同时嵌入prompt和--json-schema。单张原图1920×1080 JPEG311,221bytes（base64414,964），旧压缩后256×144 JPEG6,001bytes（base648,004）。--prompt-json36,824UTF8bytes；29个参数，应用计数39,686UTF16单位超过31,500，Windows实际转义后44,358含NUL，超过32,767。文本估计8,917tokens；未调用对应tokenizer，不将估算当实际模型计费。没有发送三稿源码、15帧或全工程字幕。后续预算与边界证据随实际实施追加。
