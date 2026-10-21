# ADR 0139：按实际请求记用量，按当次费率估算费用

2026-10-20。采用。以前只有成功响应进入进度统计，错误 JSON、失败重试与取消容易漏记，重启后也没有软件级明细。

实际 HTTP 派发前创建 UUID；预检查没有发出请求就不记账。`providers/usage_ledger.py` 在独立线程把请求写入用户数据根的 `api-usage.sqlite3`，以 UUID 幂等更新。正文、密钥、响应内容不进入账本；只留模型、服务主机、阶段、任务／工程关联、API 数值用量和费率快照。收到 usage 后，即使结果无法解析、操作撤销、取消或后续空回调到达，已知用量仍保留。没有 usage 显示未知，不记作零。

输入快取分项包含在输入总数中，reasoning 包含在输出中，不重复相加。金额用 Decimal 计算；只对已核实的 DeepSeek 官方 HTTPS 端点与模型应用价格。费率来源和核实日期随每次请求保存，历史记录不重算。第三方服务与未核实模型价格未知；工作日峰值窗口缺少已核实的中国节假日表时显示上下限。没有汇率转换，不混加币别。

2026-10-20 核对：[官方价格](https://api-docs.deepseek.com/quick_start/pricing/)、[usage 定义](https://api-docs.deepseek.com/api/create-chat-completion/)。Flash 非峰值每百万 token USD 0.003／0.15／0.6（命中／未命中／输出）。1000 输入（400 命中、600 未命中）+ 200 输出（包含 150 reasoning）是 USD 0.0002112。

软件／工程／任务界面读库也走后台线程。字幕编辑不等待磁盘记账。持续性能、供应商最终账单与未来价格变化需要分别验证；界面始终称“估算费用”。测试及候选证据见本轮[计划](../exec-plans/active/2026-10-20-settings-editing-translation-download.md)。
